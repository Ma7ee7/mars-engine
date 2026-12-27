# Account setup (once)

## 1. Create a new account

1. Sign out of your personal account (or use a private window) and open https://lichess.org/signup
2. Username `MarsEngine` (unused when checked on 2026-12-18).
3. Confirm the email if asked.
4. **Do not play any game with it.** Only an account with zero games can become a bot.

## 2. Create a token

While signed in as the new account, open:

https://lichess.org/account/oauth/token/create?scopes[]=bot:play&description=Mars+Engine

Check that only "Play games with the bot API" (`bot:play`) is ticked, create it, and copy it.
Lichess shows it once.

## 3. Store the token

Run `scripts\Set-Token.cmd` and paste. Nothing appears while you paste. The token is checked with
Lichess and saved to `config\token.dpapi`, encrypted so only your Windows user can read it. It is
never written to the configuration file, logs or games.

Never paste it into a chat, an email or a commit. If it leaks, delete it at
https://lichess.org/account/oauth/token and make a new one.

## 4. Upgrade to BOT (permanent)

Run `scripts\Upgrade-To-Bot.cmd`. It shows the account and asks you to type its name.
This cannot be undone: the account will only be able to play through the API, cannot join pools or
tournaments, and carries the BOT title.

## 5. First real game

1. Run `scripts\Start-Mars.cmd`. The dashboard should show "Online on Lichess".
2. From your **personal** account open https://lichess.org/@/MarsEngine and challenge it:
   standard, 3+2, casual.
3. Watch it to the end. Then check that the dashboard counts it and `games\` has its PGN.

The bot is only proven to work after this game completes.
