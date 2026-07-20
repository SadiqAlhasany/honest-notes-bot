# Honest Notes Telegram Bot

## Environment variables (set these in Railway → Variables tab)

| Variable | Description |
|---|---|
| `BOT_TOKEN` | Telegram bot token from @BotFather |
| `APPS_SCRIPT_URL` | Google Apps Script Web App /exec URL (users.txt read/write) |
| `USERS_FILE_ID` | Drive file ID of users.txt |
| `FILENAMES_FILE_ID` | Drive file ID of filenames.txt |
| `ADMIN_CONTACT` | Text shown in /support, e.g. `@yourhandle` |
| `RECHARGE_LINK` | Text/link shown when a user has 0 credits |

## Local test run (optional, before deploying)

```bash
export BOT_TOKEN="..."
export APPS_SCRIPT_URL="..."
export USERS_FILE_ID="..."
export FILENAMES_FILE_ID="..."
export ADMIN_CONTACT="@yourhandle"
export RECHARGE_LINK="see admin"
python bot.py
```

## Deploy

See project chat history for full Railway walkthrough. Short version:
1. Push this folder to a GitHub repo.
2. Railway → New Project → Deploy from GitHub repo.
3. Set the environment variables above in Railway's Variables tab.
4. Railway auto-detects `Procfile` and runs `python bot.py` as a worker.
