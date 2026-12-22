#!/usr/bin/env python3
"""Generate a sensitive Markdown file containing admin login credentials."""

import argparse
import os
import secrets
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Generate ADMIN_LOGIN.md with a new or configured admin token."
    )
    parser.add_argument(
        '--url',
        default='https://qc2-0.onrender.com/admin',
        help='Admin dashboard URL'
    )
    parser.add_argument(
        '--output',
        default='ADMIN_LOGIN.md',
        help='Markdown output path'
    )
    args = parser.parse_args()

    admin_token = os.getenv('VYRON_ADMIN_TOKEN') or secrets.token_hex(32)
    output_path = Path(args.output)
    output_path.write_text(
        "# Admin Login Credentials\n\n"
        f"- **Admin dashboard:** {args.url}\n"
        f"- **Admin token:** `{admin_token}`\n\n"
        "Use the admin token on the admin dashboard login form.\n"
        "If this token was newly generated, set it as `VYRON_ADMIN_TOKEN` in "
        "Render and redeploy before using it.\n",
        encoding='utf-8'
    )
    output_path.chmod(0o600)
    print(f"Wrote admin login credentials to {output_path}")
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
