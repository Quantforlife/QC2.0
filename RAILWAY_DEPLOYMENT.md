# Railway deployment

This repository is configured for Railway with Nixpacks and a `/health`
health check. The production entry point is `python -m server.app`.

## 1. Create the service

1. Create a new Railway project.
2. Deploy from this GitHub repository.
3. Choose the repository root as the service root.
4. Confirm Railway detects `railway.toml`.

Railway will install `requirements.txt`, select Python from `runtime.txt`, and
run the start command in `railway.toml`.

## 2. Set variables

In the Railway service, open **Variables** and add:

| Variable | Value |
| --- | --- |
| `VYRON_ADMIN_TOKEN` | A unique long random password |
| `VYRON_SEED` | A unique long random seed that remains stable for the event |
| `VYRON_TEAMS` | `config/teams.csv` |
| `HOST` | `0.0.0.0` |

Do not add `PORT`. Railway injects it automatically.

Generate secrets outside the repository:

```bash
openssl rand -hex 32
```

Run it twice and use the outputs for `VYRON_ADMIN_TOKEN` and `VYRON_SEED`.
Store them in Railway only. Never commit them.

The seed is the source of all deterministic team tokens. Save it in a secure
event operator record and do not change it after teams receive their links.

## 3. Configure the roster

The repository includes `config/teams.csv`. Update it before deployment with
the final roster:

```csv
team_id,team_name,track
T001,Alpha Traders,advanced
T002,Beta Bulls,beginner
```

`team_id` must be unique. `track` should be `beginner` or `advanced`.
Commit the roster, then redeploy.

To use a roster outside the repository, set `VYRON_TEAMS` to an absolute
path available in the container. The default repository-relative path is
resolved from the repository root.

## 4. Deploy and verify

Trigger a deployment. The build should install:

```text
aiohttp==3.14.5
websockets==17.4
```

After deployment:

1. Open the generated Railway domain.
2. Check `https://YOUR-DOMAIN/health`.
3. Confirm the response contains `"ok": true` and the expected team count.
4. Open `/admin` and authenticate with `VYRON_ADMIN_TOKEN`.
5. Open `/board`.
6. Test a team link using the token derived from `VYRON_SEED` and that team's ID.

Expected health response shape:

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

The server derives each token as:

```text
SHA256(VYRON_SEED + ":" + team_id), first 32 hexadecimal characters
```

For example:

```bash
python - <<'PY'
import hashlib
seed = "YOUR_STABLE_SEED"
team_id = "T001"
token = hashlib.sha256(f"{seed}:{team_id}".encode()).hexdigest()[:32]
print(f"https://YOUR-DOMAIN/?t={token}")
PY
```

Use the exact deployed `VYRON_SEED`. Do not print or commit real team links.

## 6. Operational checklist

- Keep `VYRON_SEED` unchanged throughout the event.
- Keep `VYRON_ADMIN_TOKEN` private.
- Keep `VYRON_TEAMS` pointed to the intended roster.
- Confirm `/health` is healthy before opening the event.
- Use the Railway logs for startup or roster errors.
- Use a Railway volume only if the application is later changed to persist
  state; the current server holds round state in memory.

## Troubleshooting

### Missing required environment variable

The process exits and logs the exact missing variable. Add it under Railway
**Variables**, then redeploy.

### Teams file not found

Confirm `VYRON_TEAMS` is `config/teams.csv` for the repository roster or that
an absolute custom path exists in the container.

### Health check fails

Check the deployment logs, confirm `PORT` is supplied by Railway, and verify
the service is listening on `0.0.0.0`.

### Team token rejected

Confirm the team ID is present in `config/teams.csv`, the token was generated
from the deployed seed, and the seed has not changed since the link was
distributed.
