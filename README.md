# Esports Reservation System

A Flask app for booking esports lounge stations in fixed 2-hour blocks (10:00–22:00), with optional headsets and controllers. The prototype has no sign-in. On AWS, the pages are served from an S3 bucket, and the API runs on 1 to 3 EC2 instances behind an Application Load Balancer, sharing one RDS PostgreSQL database. CloudFormation creates the API side as one stack, `esports-api`; the website bucket is a separate stack, `esports-site`.

```text
browser ──HTTP──▶ S3 website: the four pages, app.js, config.js, styles.css                    [esports-site]
   └─ fetch() in app.js ──HTTP :80──▶ ALB ──:5000──▶ 1-3 × gunicorn + Flask ──:5432──▶ RDS PostgreSQL   [esports-api]
```

## Quick start (local)

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
pip install -e .                # installs the esports package
docker compose up -d           # local PostgreSQL 16 (needs Docker Desktop)
python scripts/seed.py          # creates the tables and loads the demo data
flask --app esports.app run     # the API on http://127.0.0.1:5000 (it serves no pages)
# In a second terminal (with .venv activated):
open src/esports/static/01-overview.html   # the pages, calling the local API (macOS)
pytest                          # unit tests with coverage
```

## Quick start (AWS)

### Set your credentials (every time you start the lab)

Learner Lab credentials expire when the session ends, so repeat these steps each time you select **Start Lab**:

1. In the Learner Lab page, select **AWS Details**, then **Show** next to **AWS CLI**.
2. Copy the whole block. It starts with `[default]` and has `aws_access_key_id`, `aws_secret_access_key`, and `aws_session_token`.
3. Paste it into `~/.aws/credentials`, replacing everything already there:

   ```bash
   mkdir -p ~/.aws
   nano ~/.aws/credentials   # paste, then save
   ```

4. Make sure the CLI uses the lab's region. `~/.aws/config` should contain:

   ```ini
   [default]
   region = us-east-1
   ```

5. Check that the CLI can reach your account:

   ```bash
   aws sts get-caller-identity
   ```

   An `ExpiredToken` or `InvalidClientTokenId` error means the credentials are from an earlier session. Copy them again from **AWS Details**.

While you're in **AWS Details**, also select **Download PEM** and save the key as `~/.ssh/labsuser.pem` (`chmod 400 ~/.ssh/labsuser.pem`). You need it only to SSH into an instance, for example to reset the demo data. You only need to do this once.

### Deploy

```bash
git push                  # instances download deploy/userdata-flask.sh from main at boot
deploy/deploy_api.sh      # create or update the esports-api stack; prints the load balancer address
deploy/deploy_site.sh     # create the esports-site bucket and upload the pages; prints the site address
deploy/upload_site.sh     # upload changed pages, or point them at a new load balancer
deploy/teardown_site.sh   # empty the bucket and delete the esports-site stack
deploy/teardown_api.sh    # delete the API stack (load balancer, instances, RDS, security groups)
```

Deploy the API before the website: the upload writes the load balancer address into `config.js`. See [docs/deploy.md](docs/deploy.md) for details, resetting the data on RDS, and troubleshooting.

## What's in the repo

| Path                                                                 | Purpose                                                                                                                          |
| -------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------- |
| `src/esports/app.py`                                                 | Flask server: every endpoint in `openapi.yaml`                                                                                   |
| `src/esports/database.py`                                            | Connect to PostgreSQL (env vars locally, Secrets Manager on AWS); create, seed, and clear the database                           |
| `src/esports/static/`                                                | The four pages, `app.js` (calls the API with `fetch()`), `config.js` (the API address), and `styles.css`                         |
| `src/esports/sql/schema.sql`                                         | Creates the five tables                                                                                                          |
| `src/esports/sql/sampledata.sql`                                     | Demo data, dated relative to today                                                                                               |
| `src/esports/sql/overwatch.sql`                                      | Overwatch match scenario: every desk booked for the current block                                                                |
| `tests/`                                                             | pytest unit tests for the API, the database helpers, and the scripts                                                             |
| `scripts/init_db.py`                                                 | Drop and recreate empty tables                                                                                                   |
| `scripts/seed.py`                                                    | Load the demo data (`--reset` to replace existing rows, `--dataset overwatch` for the match scenario)                            |
| `scripts/clear.py`                                                   | Delete every row, or only bookings with `--reservations`                                                                         |
| `setup.py`, `requirements.txt`                                       | Package definition and the libraries to install (app, server, and dev tools)                                                     |
| `compose.yaml`                                                       | Local PostgreSQL 16 container for development and tests (`docker compose up -d`)                                                 |
| `pytest.ini`, `ruff.toml`                                            | Test settings (90% coverage minimum) and lint/format settings                                                                    |
| `.github/workflows/ci.yml`                                           | Runs ruff and pytest on every push to `main` and every pull request                                                              |
| `deploy/cloudformation.yaml`                                         | The `esports-api` stack: security groups, RDS and its secret, launch template, load balancer, Auto Scaling group, scaling policy |
| `deploy/userdata-flask.sh`                                           | EC2 user data: installs the app, seeds an empty database, starts gunicorn (downloaded from GitHub by the launch template)        |
| `deploy/esports.service`                                             | systemd unit that runs gunicorn on each instance                                                                                 |
| `deploy/deploy_api.sh`, `deploy/teardown_api.sh`                     | Create or update, and delete, the `esports-api` stack                                                                            |
| `deploy/site.yaml`                                                   | The `esports-site` stack: the S3 website bucket and its public-read policy                                                       |
| `deploy/deploy_site.sh`, `deploy/teardown_site.sh`                   | Create or update, and delete, the `esports-site` stack (deploy also uploads the pages)                                           |
| `deploy/upload_site.sh`                                              | Upload `src/esports/static/` to the bucket, with the load balancer address written into `config.js`                              |
| `openapi.yaml`                                                       | The HTTP contract between the browser and the server                                                                             |
| `docs/`                                                              | [Use cases](docs/use_cases.md), [data model](docs/db.md), [local development](docs/development.md), [deployment](docs/deploy.md) |

## Contributors

- Isaac Nunez
- Mael Tshiyonga
- Sean Creveling
