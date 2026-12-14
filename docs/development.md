# Local Development

Run every command from the repo root. To put the site on AWS, see [deploy.md](deploy.md).

## Prerequisites

- Git
- Python 3.9 or newer (`python3 --version`)
- Docker Desktop, to run PostgreSQL locally (`docker --version`)

## 1. Create the virtual environment

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
pip install -e .
```

`requirements.txt` installs Flask, flask-cors, gunicorn, psycopg (the PostgreSQL driver), boto3 (reads the database secret on AWS), and the dev tools (pytest, pytest-cov, ruff). `pip install -e .` installs this repo as the `esports` package in editable mode, so code changes take effect without reinstalling.

Activate the environment again in each new terminal. When you add a library the app needs, add it to `requirements.txt` (so the EC2 instance gets it) and to `install_requires` in `setup.py`.

## 2. Start PostgreSQL and load the database

```bash
docker compose up -d          # PostgreSQL 16 on 127.0.0.1:5432, same major version as RDS
python scripts/seed.py
```

`compose.yaml` starts a `postgres:16` container with user, password, and database all set to `esports`; its data lives in the `pgdata` volume, so it survives restarts. `docker compose down` stops it, and `docker compose down -v` also deletes the data. `seed.py` creates the tables (from `src/esports/sql/schema.sql`) and loads `src/esports/sql/sampledata.sql`.

The server, the scripts, and the tests read the connection from environment variables. The defaults match `compose.yaml`, so locally you don't set any:

| Variable | Default | Notes |
| --- | --- | --- |
| `ESPORTS_DB_HOST` | `127.0.0.1` | |
| `ESPORTS_DB_PORT` | `5432` | Set it (here and for `docker compose`) if 5432 is taken |
| `ESPORTS_DB_USER` | `esports` | |
| `ESPORTS_DB_PASSWORD` | `esports` | |
| `ESPORTS_DB_NAME` | `esports` | Tests set it to a throwaway database |
| `ESPORTS_DB_SECRET_ARN` | unset | On AWS only: when set, host, port, user, password, and database come from this Secrets Manager secret instead |

To look at the data directly: `docker compose exec postgres psql -U esports`.

| Command | What it does |
| --- | --- |
| `python scripts/seed.py` | Create tables if missing, then load the demo data. Refuses if data is already there. |
| `python scripts/seed.py --if-empty` | Safe first-boot setup: takes a PostgreSQL advisory lock, creates missing tables, and seeds only if empty (exits `0` without changing existing data). Use this in EC2 user data. |
| `python scripts/seed.py --reset` | Delete every row, then load the demo data. Use this before a demo. |
| `python scripts/seed.py --reset --dataset overwatch` | Demo data plus an Overwatch match: every desk booked for the current block (or the next one when the lounge is closed). |
| `python scripts/clear.py` | Delete every row, keep the tables. Add `-y` to skip the prompt. |
| `python scripts/clear.py --reservations` | Delete only bookings; keep stations and equipment. |
| `python scripts/init_db.py` | Drop and recreate empty tables (use after changing `schema.sql`). |

On AWS, EC2 user data can safely run this on every instance boot (including simultaneous launches and Auto Scaling scale-out) once `ESPORTS_DB_SECRET_ARN` and `AWS_DEFAULT_REGION` are set:

```bash
ESPORTS_DB_SECRET_ARN="$ESPORTS_DB_SECRET_ARN" AWS_DEFAULT_REGION=us-east-1 \
  .venv/bin/python scripts/seed.py --if-empty
```

The demo data's reservations are dated relative to today, so reseed on the day of a demo. Every block today has at least one confirmed booking, Station 06 is inactive, and one headset is in maintenance. The Overwatch dataset brings Station 06 back online so all six desks are in the match.

## 3. Run the API and open the pages

Flask serves only the API; the pages are static files (served from S3 on AWS). Start the API in one terminal:

```bash
flask --app esports.app run --debug     # API on http://127.0.0.1:5000
```

Then open the pages in a browser, either straight from disk or through a small local web server:

```bash
open src/esports/static/01-overview.html            # macOS; on Windows: start src\esports\static\01-overview.html
python -m http.server 8000 -d src/esports/static    # or serve them, then open http://localhost:8000/01-overview.html
```

`config.js` sends the pages' API calls to `http://127.0.0.1:5000` when a page is opened from a file, `localhost`, or `127.0.0.1`, and to the deployed load balancer otherwise. The API allows cross-origin requests (flask-cors), so these pages can call it. `http://127.0.0.1:5000/` itself returns 404, because Flask serves no pages.

To run the API the way EC2 does:

```bash
gunicorn --workers 3 --bind 127.0.0.1:5000 esports.app:app
```

Check the API directly:

```bash
curl -s http://127.0.0.1:5000/health
curl -s http://127.0.0.1:5000/inventory
curl -s "http://127.0.0.1:5000/availability?date=$(date +%F)"
```

## 4. Run the tests

```bash
pytest
```

`pytest.ini` adds coverage for the `esports` package and fails the run if coverage drops below 90%. Each test creates its own throwaway database on the same server (`esports_test_<pid>`) and drops it afterwards, so tests never touch your `esports` data. Postgres must be running (`docker compose up -d`).

| File | What it covers |
| --- | --- |
| `tests/conftest.py` | Shared fixtures: a throwaway database, a frozen clock (2030-01-15 13:00), a Flask test client, and a `book()` helper |
| `tests/test_inventory.py` | `/health`, `/inventory`, the list endpoints, and that Flask serves no pages |
| `tests/test_updates.py` | `PATCH` for spaces, computers, and equipment, including every error code |
| `tests/test_availability.py` | Time blocks, free spaces and equipment, and invalid queries |
| `tests/test_reservations.py` | Booking, conflicts, parallel bookings for one slot, filters, cancelling, and the 500 path |
| `tests/test_database.py` | Connection settings (including the Secrets Manager path), creating, seeding, and clearing |
| `tests/test_scripts.py` | Runs `scripts/*.py` as a user would |

Useful options:

```bash
pytest tests/test_reservations.py              # one file
pytest -k cancel                               # tests whose names contain "cancel"
pytest --no-cov -x                             # skip coverage, stop at the first failure
pytest --cov-report=html && open htmlcov/index.html   # line-by-line coverage report
```

## 5. Lint and format

```bash
ruff check .          # lint
ruff check --fix .    # fix what can be fixed automatically
ruff format .         # format the code
```

Settings are in `ruff.toml`.

## Continuous integration

`.github/workflows/ci.yml` runs on every push to `main` and every pull request: it starts a `postgres:16` service, installs the package on Python 3.12 (the version on EC2), then runs `ruff check`, `ruff format --check`, and `pytest`. Run the same three commands locally before pushing. Results are in the repo's **Actions** tab, and you can rerun the workflow from there.

## Troubleshooting

| Symptom | Likely cause | Fix |
| --- | --- | --- |
| `ModuleNotFoundError: No module named 'flask'` | The virtual environment is not active | `source .venv/bin/activate` |
| `ModuleNotFoundError: No module named 'esports'` | The package is not installed in this environment | `pip install -e .` |
| `FAIL Required test coverage of 90% not reached` | New code has no tests | Add tests, or run `pytest --cov-report=term-missing` to see the uncovered lines |
| `connection refused` / `Connection timed out` on 127.0.0.1:5432 | PostgreSQL isn't running | Start Docker Desktop, then `docker compose up -d` |
| "The lounge database could not be reached." in the UI, or `relation "spaces" does not exist` | The tables were never created | `python scripts/seed.py` |
| No reservations show as booked | The demo data was seeded on an earlier day | `python scripts/seed.py --reset` |
| `Address already in use` | Port 5000 is taken (on macOS, often AirPlay Receiver) | Turn off AirPlay Receiver in macOS System Settings, or run `flask --app esports.app run --port 5001` and update `http://127.0.0.1:5000` in `src/esports/static/config.js` to match |
