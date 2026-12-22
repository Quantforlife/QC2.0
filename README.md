# VYRON Exchange 2.0

VYRON Exchange is a real-time quantitative finance competition server built with
Python and `aiohttp`. It serves the team trading console, admin console,
leaderboard, WebSocket APIs, and market health endpoint.

## Production requirements

- Python 3.12
- A persistent Railway service
- A team roster in `config/teams.csv`
- Three required environment variables:
  - `VYRON_ADMIN_TOKEN`: long, random admin password
  - `VYRON_SEED`: stable, random seed used to generate team tokens
  - `VYRON_TEAMS`: roster path (`config/teams.csv` in the repository)
- Railway-provided `PORT`

`HOST` is optional and defaults to `0.0.0.0`. Do not set `PORT` manually on
Railway; Railway injects it.

## Local setup

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

cp .env.example .env
# Replace every change-me value in .env.

set -a
source .env
set +a
python -m server.app
```

The server listens on `http://localhost:8000` by default.

## Environment variables

| Variable | Required | Default | Purpose |
| --- | --- | --- | --- |
| `VYRON_ADMIN_TOKEN` | Yes | None | Authenticates the admin WebSocket |
| `VYRON_SEED` | Yes | None | Deterministically derives team tokens |
| `VYRON_TEAMS` | Yes | None | CSV roster path |
| `HOST` | No | `0.0.0.0` | Bind address |
| `PORT` | No | `8000` | HTTP/WebSocket listen port |

The application exits at startup if a required variable is missing or the team
roster cannot be found. Never commit real secrets or a `.env` file.

## Team roster

The CSV must contain `team_id`, `team_name`, and `track` columns:

```csv
team_id,team_name,track
T001,Alpha Traders,advanced
T002,Beta Bulls,beginner
```

Team tokens are SHA-256-derived from `VYRON_SEED` and `team_id`. Keep
`VYRON_SEED` stable for the entire event; changing it invalidates every team
token.

## Routes

| Route | Purpose |
| --- | --- |
| `/health` | JSON health/status response; use for Railway health checks |
| `/` | Team trading interface |
| `/admin` | Admin control interface |
| `/board` | Public leaderboard |
| `/ws/team?token=...` | Team WebSocket |
| `/ws/admin?token=...` | Admin WebSocket |
| `/ws/board` | Board WebSocket |

The browser interfaces automatically switch between `ws://` and `wss://`
according to the page protocol.

## Validation

```bash
python -m py_compile server/app.py engine/*.py client/vyron_client.py
VYRON_ADMIN_TOKEN=test-admin \
VYRON_SEED=test-seed \
VYRON_TEAMS=config/teams.csv \
PORT=8000 \
python -m server.app
```

In another terminal:

```bash
curl http://localhost:8000/health
```

## Railway

See [RAILWAY_DEPLOYMENT.md](RAILWAY_DEPLOYMENT.md) for the complete deployment
and operational checklist.
