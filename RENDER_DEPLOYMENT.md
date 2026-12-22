# Render deployment

This repository includes a Render Blueprint in `render.yaml`. It creates a
Python web service, installs `requirements.txt`, starts the application, and
checks `/health`.

## 1. Create the service

1. Open the Render Dashboard.
2. Select **Blueprints** and create a new Blueprint.
3. Connect the `Quantforlife/QC2.0` GitHub repository.
4. Select the `main` branch and repository root.
5. Confirm Render detects `render.yaml`.

The Blueprint creates a free web service named `vyron-exchange`.

## 2. Set secrets

Render asks for values for the two secret variables:

| Variable | Value |
| --- | --- |
| `VYRON_ADMIN_TOKEN` | A unique long random admin password |
| `VYRON_SEED` | A unique long random seed that remains stable for the event |

Generate values outside the repository:

```bash
openssl rand -hex 32
```

Run it twice. Store the outputs only in Render. Never commit real secrets.

The Blueprint sets `VYRON_TEAMS=config/teams.csv` and
`VYRON_LIVE_MARKETS=true`. Render supplies `PORT` automatically; do not add it
as a variable.

## 3. Configure the roster

The repository includes `config/teams.csv`. Update it before deployment with
the final roster:

```csv
team_id,team_name,track,login_code
T001,Alpha Traders,advanced,T001
T002,Beta Bulls,beginner,T002
```

`team_id` must be unique. `track` should be `beginner` or `advanced`.
Commit the roster and redeploy.

## 4. Deploy and verify

After the first deployment:

1. Open the generated Render service URL.
2. Check `https://YOUR-SERVICE.onrender.com/health`.
3. Confirm the response contains `"ok": true` and the expected team count.
4. Open `/admin` and authenticate with `VYRON_ADMIN_TOKEN`.
5. Use **Download Login CSV** to retrieve every team token and the admin login.
6. Open `/board`.
7. Test a team link generated from `VYRON_SEED` and the team's ID.

Expected health response:

```json
{
  "ok": true,
  "seed_fingerprint": "16-character-fingerprint",
  "teams_loaded": 5,
  "round": null,
  "state": "IDLE"
}
```

The seed fingerprint is safe to publish. It verifies which seed is active
without exposing the seed.

## 5. Generate team links

Use the admin console's **Download Login CSV** button. It generates the
credentials directly from `config/teams.csv`, including the easy `login_code`
for each team. The team link is:

```text
https://YOUR-SERVICE.onrender.com/#t=T001
```

For a team with `login_code=T001`, the team can enter `T001` directly on the
login page. The server verifies it against the roster before creating a
session.

The fragment (`#t=...`) is handled by the browser and is not sent to Render.
The team interface validates the token through a login endpoint, sets an
HttpOnly session cookie, and removes the credential from the address bar.

The credentials CSV is generated only after admin authentication. It contains
the admin token and every team token, so store and share it through a secure
channel. The file is not committed to Git.

## 6. Operational checklist

- Keep `VYRON_SEED` unchanged throughout the event.
- Keep `VYRON_ADMIN_TOKEN` private.
- Keep `VYRON_TEAMS` pointed to the intended roster.
- Confirm `/health` is healthy before opening the event.
- Use Render logs for startup or roster errors.
- The current server holds round state in memory. A Render free instance may
  sleep when idle and may lose in-memory state when restarted.

## Troubleshooting

### Missing required environment variable

The process exits and logs the exact missing variable. Add it in Render
**Environment**, then redeploy.

### Teams file not found

Confirm `VYRON_TEAMS` is `config/teams.csv` for the repository roster.

### Health check fails

Check the deployment logs, confirm Render supplied `PORT`, and verify the
service is listening on `0.0.0.0`.

### Team token rejected

Confirm the team ID is present in `config/teams.csv`, the token was generated
from the deployed seed, and the seed has not changed since links were shared.
