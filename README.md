# Honest Notes Telegram Bot

## Note file workflow

Each entry in `filenames.txt` must point to a publicly downloadable PDF file in
Google Drive. When a student requests a note, the bot:

1. Downloads the PDF bytes from Drive.
2. Rejects the download if it does not contain a PDF header.
3. Creates a version 2 `.honest` ZIP container in memory.
4. Sends the `.honest` file to the student.
5. Deducts one credit only after Telegram confirms a successful send.

The `.honest` container has exactly two entries:

```text
manifest.json
document.pdf
```

`manifest.json` is UTF-8 JSON with this contract:

```json
{
  "format": "honest-notes",
  "version": 2,
  "owner": "Student's saved Arabic name",
  "title": "Requested note name",
  "contentType": "application/pdf",
  "document": "document.pdf",
  "sha256": "SHA-256 hash of document.pdf"
}
```

The web app must verify `owner` before rendering `document.pdf`. The container
prevents ordinary PDF readers from opening the `.honest` file directly, but it
is only a lightweight sharing deterrent: a technical user can still inspect a
ZIP container and extract its contents.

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

## Tests

```bash
python -m unittest discover -s tests
python -m py_compile bot.py honest_package.py
```
