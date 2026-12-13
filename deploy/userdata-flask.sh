#!/bin/bash
# EC2 user-data script to install the esports API and start gunicorn
# (Amazon Linux 2023). The database is RDS PostgreSQL, created by the same
# CloudFormation stack. This script creates its tables and demo data only
# when the database is empty.
#
# The launch template in deploy/cloudformation.yaml downloads this file from
# GitHub and runs it once as root on first boot of each instance, so push
# changes to main before deploying. It passes two values only the stack knows:
#   ESPORTS_DB_SECRET_ARN  Secrets Manager secret with the RDS host, user, password
#   AWS_DEFAULT_REGION     region of that secret
#
# All output is saved to /var/log/cloud-init-output.log.

# Exit on error, undefined variable, or failure in a pipeline.
set -euo pipefail

REPO_URL="https://github.com/cs390f26/esports-reservation-phase2.git"
APP_DIR=/home/ec2-user/esports-reservation-phase2

# Fail early, with a clear message, if the launch template didn't pass them.
: "${ESPORTS_DB_SECRET_ARN:?set by the launch template}"
: "${AWS_DEFAULT_REGION:?set by the launch template}"

# Time blocks (10:00-22:00) are in the lounge's local time, and the app uses
# the server clock to decide which block is in progress.
timedatectl set-timezone America/New_York

dnf install -y python3.12 git

git clone --depth 1 "$REPO_URL" "$APP_DIR"
cd "$APP_DIR"

# Use python3.12 instead of python3 to ensure we use the correct version of Python
python3.12 -m venv .venv
.venv/bin/pip install --upgrade pip
.venv/bin/pip install -r requirements.txt
.venv/bin/pip install -e .

# This script runs as root, but the app runs as ec2-user. Change ownership
# to ec2-user for all files created in the previous steps.
chown -R ec2-user:ec2-user "$APP_DIR"

# Save the database settings for the service (esports.service reads this file).
cat > /etc/esports.env <<EOF
ESPORTS_DB_SECRET_ARN=$ESPORTS_DB_SECRET_ARN
AWS_DEFAULT_REGION=$AWS_DEFAULT_REGION
EOF

# Create the tables and load the demo data if the database is empty. Instances
# launched later (scale-out) find data already there; seed.py then refuses,
# which is fine, so its error is ignored.
# TODO (A2): switch to the advisory-lock `--if-empty` command once it exists.
.venv/bin/python scripts/seed.py || echo "Database already has data; not seeding."

cp deploy/esports.service /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now esports.service
