#!/usr/bin/env python3
"""Generate a sensitive team and admin login credentials CSV."""

import argparse
import csv
import hashlib
import os
from pathlib import Path


def generate_token(seed: str, team_id: str) -> str:
    return hashlib.sha256(f"{seed}:{team_id}".encode()).hexdigest()[:32]


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Generate login_credentials.csv from the configured team roster."
    )
    parser.add_argument(
        '--teams',
        default=os.getenv('VYRON_TEAMS', 'config/teams.csv'),
        help='Team roster CSV path'
    )
    parser.add_argument(
        '--output',
        default='config/login_credentials.csv',
        help='Credential CSV output path'
    )
    parser.add_argument(
        '--base-url',
        default='http://localhost:8000',
        help='Public service URL used for login links'
    )
    args = parser.parse_args()

    seed = os.getenv('VYRON_SEED')
    admin_token = os.getenv('VYRON_ADMIN_TOKEN')
    missing = [
        name for name, value in (
            ('VYRON_SEED', seed),
            ('VYRON_ADMIN_TOKEN', admin_token),
        )
        if not value
    ]
    if missing:
        raise SystemExit(
            f"Missing required environment variable(s): {', '.join(missing)}"
        )

    teams_path = Path(args.teams)
    output_path = Path(args.output)
    if not teams_path.is_file():
        raise SystemExit(f"Teams file not found: {teams_path}")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with teams_path.open(newline='', encoding='utf-8') as source:
        reader = csv.DictReader(source)
        required = {'team_id', 'team_name', 'track'}
        if not reader.fieldnames or not required.issubset(reader.fieldnames):
            raise SystemExit(
                "Teams CSV must contain team_id, team_name, and track columns"
            )
        teams = list(reader)

    base_url = args.base_url.rstrip('/')
    with output_path.open('w', newline='', encoding='utf-8') as output:
        writer = csv.writer(output, lineterminator='\n')
        writer.writerow([
            'role', 'team_id', 'team_name', 'track', 'login_token', 'login_link'
        ])
        for team in teams:
            team_id = team['team_id'].strip()
            token = generate_token(seed, team_id)
            writer.writerow([
                'team',
                team_id,
                team['team_name'].strip(),
                team['track'].strip(),
                token,
                f"{base_url}/#t={token}"
            ])
        writer.writerow([
            'admin',
            'ADMIN',
            'Administrator',
            '',
            admin_token,
            f"{base_url}/admin"
        ])

    output_path.chmod(0o600)
    print(f"Wrote credentials to {output_path}")
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
