"""Store your Lichess API token, encrypted for your Windows account. Input is hidden."""
from __future__ import annotations

import getpass
import sys
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common  # noqa: E402

# A token saved by hand in config\\token.txt is picked up, encrypted and the plain file removed.
PLAIN = common.TOKEN_FILE.with_name("token.txt")

if PLAIN.exists():
    print(f"Found {PLAIN}; checking it with Lichess.")
    token = PLAIN.read_text(encoding="utf-8-sig", errors="replace").strip()
else:
    print("Create a token (scope bot:play only) while signed in as the BOT account:")
    print("  https://lichess.org/account/oauth/token/create?scopes[]=bot:play&description=Mars+Engine\n")
    print("Pasting: right-click in this window (Ctrl+V may not work here).")
    token = getpass.getpass("Paste the token (nothing will be shown), then press Enter: ").strip()
if not token:
    sys.exit("Nothing entered.")
if not common.TOKEN_PATTERN.fullmatch(token):
    sys.exit(f"That is not a Lichess token ({len(token)} characters; a token starts with 'lip_'). Nothing was saved.")

response = requests.post("https://lichess.org/api/token/test", data=token, timeout=15)
response.raise_for_status()
info = response.json().get(token)
if not info:
    sys.exit("Lichess does not recognise that token. Nothing was saved.")
scopes = info.get("scopes", "").split(",")
if "bot:play" not in scopes:
    sys.exit(f"That token lacks the bot:play scope (it has: {','.join(scopes) or 'none'}). Nothing was saved.")

common.save_token(token)
if PLAIN.exists():
    PLAIN.unlink()
    print(f"Deleted the unencrypted file {PLAIN}.")
print(f"\nSaved for account '{info.get('userId')}' in {common.TOKEN_FILE} (encrypted).")
extra = [s for s in scopes if s != "bot:play"]
if extra:
    print(f"Note: the token also has {', '.join(extra)}. A token with only bot:play is safer.")
