"""PERMANENTLY turn the account that owns the stored token into a Lichess BOT account."""
from __future__ import annotations

import sys
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402

API = "https://lichess.org"
session = requests.Session()
session.headers.update({"Authorization": f"Bearer {common.load_token()}", "User-Agent": "mars-engine-setup"})

response = session.get(f"{API}/api/account", timeout=15)
response.raise_for_status()
account = response.json()
name = account["username"]
games = account.get("count", {}).get("all", 0)

print(f"Account: {name}   title: {account.get('title') or 'none'}   games played: {games}")
if account.get("title") == "BOT":
    sys.exit("This account is already a BOT. Nothing to do.")
if games:
    sys.exit("Lichess only upgrades accounts that have never played a game. Use a brand new account.")

print(f"""
Upgrading '{name}' to BOT is PERMANENT. It can never be turned back into a normal account:
it will only be able to play through the API, cannot join tournaments, and shows the BOT title.
""")
if input(f"To confirm, type the account name exactly ({name}): ").strip() != name:
    sys.exit("Not confirmed. Nothing was changed.")

response = session.post(f"{API}/api/bot/account/upgrade", timeout=15)
if not response.ok:
    sys.exit(f"Upgrade failed: HTTP {response.status_code} {response.text}")
print(f"Done. {name} is now a BOT account: {API}/@/{name}")
