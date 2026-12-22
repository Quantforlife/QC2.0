# VYRON Exchange 2.0

VYRON Exchange is a real-time quantitative finance competition server built with
Python and `aiohttp`. It serves the team trading console, admin console,
leaderboard, WebSocket APIs, and market health endpoint.

## Production requirements

- Python 3.12
- A persistent Render web service
- A team roster in `config/teams.csv`
- Three required environment variables:
  - `VYRON_ADMIN_TOKEN`: long, random admin password
  - `VYRON_SEED`: stable, random seed used to generate team tokens
  - `VYRON_TEAMS`: roster path (`config/teams.csv` in the repository)
- Render-provided `PORT`

`HOST` is optional and defaults to `0.0.0.0`. Do not set `PORT` manually on
Render; Render injects it.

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
| `VYRON_SEED` | No | None | Derives fallback tokens when login_code is omitted |
| `VYRON_TEAMS` | Yes | None | CSV roster path |
| `VYRON_LIVE_MARKETS` | No | `true` | Use live Binance prices for A-D |
| `HOST` | No | `0.0.0.0` | Bind address |
| `PORT` | No | `8000` | HTTP/WebSocket listen port |

The application exits at startup if a required variable is missing or the team
roster cannot be found. Never commit real secrets or a `.env` file.

## Team roster

The CSV must contain `team_id`, `team_name`, `track`, and `login_code` columns:

```csv
team_id,team_name,track,login_code
T001,Alpha Traders,advanced,T001
T002,Beta Bulls,beginner,T002
```

Team login codes are read from `config/teams.csv` and validated against the
server's roster. If `login_code` is omitted, the server falls back to the
SHA-256-derived token from `VYRON_SEED` and `team_id`.

## Routes

| Route | Purpose |
| --- | --- |
| `/health` | JSON health/status response; use for Railway health checks |
| `/` | Team trading interface |
| `/terminal` | Team terminal alias |
| `/admin` | Admin control interface |
| `/board` | Public leaderboard |
| `/api/login/team` | Verify a team token and create a session |
| `/api/login/admin` | Verify the admin token and create a session |
| `/api/admin/credentials.csv` | Download login credentials after admin login |
| `/ws/team` | Team WebSocket |
| `/ws/admin` | Admin WebSocket |
| `/ws/board` | Board WebSocket |

The browser interfaces automatically switch between `ws://` and `wss://`
according to the page protocol.

Team credentials are exchanged through a same-origin login endpoint and stored
in an HttpOnly session cookie. Team links use a URL fragment, so the token is
not sent to the server or included in server access logs.

## Generate login credentials

The admin console includes a **Download Login CSV** button after admin login.
The download contains one row for every team plus one admin row. It is
sensitive and should be shared through a secure channel.

To generate the same CSV locally:

```bash
VYRON_ADMIN_TOKEN="..." \
VYRON_SEED="..." \
VYRON_TEAMS=config/teams.csv \
python scripts/generate_credentials.py \
  --base-url https://YOUR-SERVICE.onrender.com
```

The generated `config/login_credentials.csv` is ignored by Git. The CSV
contains `role`, `team_id`, `team_name`, `track`, `login_token`, and
`login_link`. The admin row uses `VYRON_ADMIN_TOKEN`.

The generated `ADMIN_LOGIN.md` is also ignored by Git. It contains the admin
dashboard URL and admin token. Use the admin dashboard login form to access
the control center.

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

## Render

See [RENDER_DEPLOYMENT.md](RENDER_DEPLOYMENT.md) for the complete deployment
and operational checklist.
