"""
Honest Notes Telegram Bot
--------------------------
Handles registration, credit checks, and file delivery for the Honest Notes
system. Reads/writes users.txt via a Google Apps Script Web App (no OAuth
needed on this side). Reads filenames.txt via a plain public Drive link.
Downloads note files via plain public Drive links, stamps them with the
requester's name + the HONEST-LOCK marker, and sends them back as .honest
Telegram document attachments.

Environment variables required (set these in Railway, never hardcode them):
  BOT_TOKEN          - Telegram bot token from @BotFather
  APPS_SCRIPT_URL    - Google Apps Script Web App /exec URL (users.txt read/write)
  USERS_FILE_ID       - Drive file ID of users.txt (passed to Apps Script)
  FILENAMES_FILE_ID   - Drive file ID of filenames.txt (public, read-only link)
  ADMIN_CONTACT       - free text shown in error/help messages, e.g. "@yourhandle"
  RECHARGE_LINK       - free text/link shown when a user is out of credits
"""

import os
import time
import logging
import requests

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    CallbackQueryHandler,
    ContextTypes,
    ConversationHandler,
    filters,
)

# --- Config from environment ---
BOT_TOKEN = os.environ["BOT_TOKEN"]
APPS_SCRIPT_URL = os.environ["APPS_SCRIPT_URL"]
USERS_FILE_ID = os.environ["USERS_FILE_ID"]
FILENAMES_FILE_ID = os.environ["FILENAMES_FILE_ID"]
ADMIN_CONTACT = os.environ.get("ADMIN_CONTACT", "the admin")
RECHARGE_LINK = os.environ.get("RECHARGE_LINK", "contact the admin")

FILENAMES_DOWNLOAD_URL = f"https://drive.google.com/uc?export=download&id={FILENAMES_FILE_ID}"

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("honest_bot")

# In-memory duplicate-request guard: {(telegram_id, filename_lower): last_request_ts}
_last_request = {}
DUPLICATE_WINDOW_SECONDS = 5

# Conversation states for /start
ASK_NAME, CONFIRM_NAME, ASK_CHANGE, ASK_NEW_NAME, CONFIRM_NEW_NAME = range(5)


# ---------------------------------------------------------------------------
# users.txt access (via Apps Script Web App)
# ---------------------------------------------------------------------------

def read_users_raw() -> str:
    """Fetch the current raw contents of users.txt via Apps Script."""
    resp = requests.post(
        APPS_SCRIPT_URL,
        data={"action": "read", "fileId": USERS_FILE_ID},
        timeout=20,
    )
    resp.raise_for_status()
    return resp.text


def write_users_raw(content: str) -> None:
    """Overwrite users.txt via Apps Script."""
    resp = requests.post(
        APPS_SCRIPT_URL,
        data={"action": "write", "fileId": USERS_FILE_ID, "content": content},
        timeout=20,
    )
    resp.raise_for_status()


def parse_users(raw: str) -> dict:
    """
    Parse users.txt into {telegram_id_str: {"name": str, "credits": int}}.
    Format per line: telegram_id, name, credits
    Blank lines and lines starting with # are ignored.
    """
    users = {}
    for line in raw.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = [p.strip() for p in line.split(",")]
        if len(parts) < 3:
            continue
        tid, name, credits_str = parts[0], parts[1], parts[2]
        try:
            credits = int(credits_str)
        except ValueError:
            continue
        users[tid] = {"name": name, "credits": credits}
    return users


def serialize_users(users: dict) -> str:
    lines = []
    for tid, info in users.items():
        lines.append(f"{tid}, {info['name']}, {info['credits']}")
    return "\n".join(lines) + ("\n" if lines else "")


def get_user(telegram_id: int):
    users = parse_users(read_users_raw())
    return users.get(str(telegram_id))


def upsert_user(telegram_id: int, name: str, credits: int = None):
    """Create or update a user's name (and optionally credits)."""
    raw = read_users_raw()
    users = parse_users(raw)
    tid = str(telegram_id)
    if tid in users:
        users[tid]["name"] = name
        if credits is not None:
            users[tid]["credits"] = credits
    else:
        users[tid] = {"name": name, "credits": credits if credits is not None else 0}
    write_users_raw(serialize_users(users))


def decrement_credit(telegram_id: int) -> int:
    """Decrement the user's credit count by 1 and return the new balance."""
    raw = read_users_raw()
    users = parse_users(raw)
    tid = str(telegram_id)
    if tid in users:
        users[tid]["credits"] = max(0, users[tid]["credits"] - 1)
        write_users_raw(serialize_users(users))
        return users[tid]["credits"]
    return 0


# ---------------------------------------------------------------------------
# filenames.txt access (plain public Drive link)
# ---------------------------------------------------------------------------

def lookup_file_id(requested_name: str):
    """
    Fetch filenames.txt fresh and look up requested_name (case-insensitive
    exact match) against the 'name = drive_file_id' mapping.
    """
    resp = requests.get(FILENAMES_DOWNLOAD_URL, timeout=20)
    resp.raise_for_status()
    target = requested_name.strip().lower()

    for line in resp.text.splitlines():
        line = line.strip()
        if not line or "=" not in line:
            continue
        name_part, id_part = line.split("=", 1)
        if name_part.strip().lower() == target:
            return id_part.strip()
    return None


def download_note_file(drive_file_id: str) -> str:
    """Download the raw HTML text of a note file from Drive."""
    url = f"https://drive.google.com/uc?export=download&id={drive_file_id}"
    resp = requests.get(url, timeout=30)
    resp.raise_for_status()
    return resp.text


# ---------------------------------------------------------------------------
# .honest file construction
# ---------------------------------------------------------------------------

def make_honest_file(html_text: str, arabic_name: str) -> str:
    safe_name = arabic_name.replace('"', "&quot;")
    if "<head>" in html_text:
        html_text = html_text.replace(
            "<head>",
            f'<head>\n<meta name="honest-owner" content="{safe_name}">',
            1,
        )
    else:
        html_text = html_text.replace(
            "<html",
            f'<head><meta name="honest-owner" content="{safe_name}"></head>\n<html',
            1,
        )
    return "<!--HONEST-LOCK\n" + html_text


# ---------------------------------------------------------------------------
# /start — registration / re-registration conversation
# ---------------------------------------------------------------------------

def yes_no_keyboard(yes_data: str, no_data: str):
    return InlineKeyboardMarkup(
        [[InlineKeyboardButton("Yes", callback_data=yes_data),
          InlineKeyboardButton("No", callback_data=no_data)]]
    )


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    telegram_id = update.effective_user.id
    existing = get_user(telegram_id)

    if existing is None:
        await update.message.reply_text("What is your triple name in Arabic?")
        return ASK_NAME
    else:
        context.user_data["existing_name"] = existing["name"]
        await update.message.reply_text(
            f"You're already registered as {existing['name']}. Is this you?",
            reply_markup=yes_no_keyboard("existing_yes", "existing_no"),
        )
        return CONFIRM_NAME


async def ask_name_received(update: Update, context: ContextTypes.DEFAULT_TYPE):
    name = update.message.text.strip()
    context.user_data["pending_name"] = name
    await update.message.reply_text(
        f"You entered: {name} — is this correct?",
        reply_markup=yes_no_keyboard("newuser_yes", "newuser_no"),
    )
    return CONFIRM_NAME


async def confirm_name_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    telegram_id = query.from_user.id
    choice = query.data

    if choice == "newuser_yes":
        name = context.user_data.get("pending_name", "")
        upsert_user(telegram_id, name, credits=0)
        await query.edit_message_text("Saved. Message the admin to get credits.")
        return ConversationHandler.END

    if choice == "newuser_no":
        await query.edit_message_text("What is your triple name in Arabic?")
        return ASK_NAME

    if choice == "existing_yes":
        await query.edit_message_text("Welcome back.")
        return ConversationHandler.END

    if choice == "existing_no":
        await query.edit_message_text(
            "Do you want to change your name?",
            reply_markup=yes_no_keyboard("changename_yes", "changename_no"),
        )
        return ASK_CHANGE

    return ConversationHandler.END


async def ask_change_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    choice = query.data

    if choice == "changename_yes":
        await query.edit_message_text("Please send your new triple name in Arabic.")
        return ASK_NEW_NAME
    else:
        await query.edit_message_text("Okay, no changes made.")
        return ConversationHandler.END


async def ask_new_name_received(update: Update, context: ContextTypes.DEFAULT_TYPE):
    name = update.message.text.strip()
    context.user_data["pending_name"] = name
    await update.message.reply_text(
        f"You entered: {name} — is this correct?",
        reply_markup=yes_no_keyboard("changeconfirm_yes", "changeconfirm_no"),
    )
    return CONFIRM_NEW_NAME


async def confirm_new_name_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    telegram_id = query.from_user.id
    choice = query.data

    if choice == "changeconfirm_yes":
        name = context.user_data.get("pending_name", "")
        upsert_user(telegram_id, name)  # credits untouched — upsert_user only
                                         # overwrites credits if explicitly passed
        await query.edit_message_text("Name updated.")
        return ConversationHandler.END
    else:
        await query.edit_message_text("Please send your new triple name in Arabic.")
        return ASK_NEW_NAME


async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("Cancelled.")
    return ConversationHandler.END


# ---------------------------------------------------------------------------
# /help /name /credits /support
# ---------------------------------------------------------------------------

async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = (
        "Available commands:\n"
        "/start — register or update your name\n"
        "/name — show your saved name\n"
        "/credits — show your credit balance\n"
        "/support — get admin contact info\n\n"
        "To request a note, just send its exact filename as a text message."
    )
    await update.message.reply_text(text)


async def name_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = get_user(update.effective_user.id)
    if not user:
        await update.message.reply_text("You're not registered. Please use /start.")
        return
    await update.message.reply_text(f"Your saved name: {user['name']}")


async def credits_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = get_user(update.effective_user.id)
    if not user:
        await update.message.reply_text("You're not registered. Please use /start.")
        return
    await update.message.reply_text(f"Your credit balance: {user['credits']}")


async def support_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(f"If anything goes wrong, please message {ADMIN_CONTACT}.")


# ---------------------------------------------------------------------------
# Plain text filename requests
# ---------------------------------------------------------------------------

async def handle_filename_request(update: Update, context: ContextTypes.DEFAULT_TYPE):
    telegram_id = update.effective_user.id
    requested_name = update.message.text.strip()

    # Duplicate protection: same user + same filename within the window -> ignore silently
    key = (telegram_id, requested_name.lower())
    now = time.time()
    last = _last_request.get(key)
    _last_request[key] = now
    if last is not None and (now - last) < DUPLICATE_WINDOW_SECONDS:
        return  # no reply, no reprocessing

    user = get_user(telegram_id)
    if not user:
        await update.message.reply_text("You're not registered. Please use /start.")
        return

    if user["credits"] <= 0:
        await update.message.reply_text(
            f"You have 0 credits left. To recharge, see: {RECHARGE_LINK}."
        )
        return

    try:
        drive_file_id = lookup_file_id(requested_name)
    except Exception:
        logger.exception("Error fetching filenames.txt")
        await update.message.reply_text("There was a network error, please try again.")
        return

    if not drive_file_id:
        await update.message.reply_text("This file does not exist.")
        return

    try:
        html_text = download_note_file(drive_file_id)
    except Exception:
        logger.exception("Error downloading note file %s", drive_file_id)
        await update.message.reply_text("There was a network error, please try again.")
        return

    honest_content = make_honest_file(html_text, user["name"])
    safe_filename = requested_name.replace("/", "_").replace("\\", "_")
    file_bytes = honest_content.encode("utf-8")

    try:
        await update.message.reply_document(
            document=file_bytes,
            filename=f"{safe_filename}.honest",
        )
    except Exception:
        logger.exception("Error sending document to user %s", telegram_id)
        await update.message.reply_text("There was a network error, please try again.")
        return

    # Only decrement credit after confirmed successful send
    try:
        new_balance = decrement_credit(telegram_id)
        await update.message.reply_text(f"1 credit used. Remaining balance: {new_balance}.")
    except Exception:
        # File was already sent successfully; log but don't alarm the user.
        logger.exception("Failed to decrement credit for user %s after successful send", telegram_id)


# ---------------------------------------------------------------------------
# App wiring
# ---------------------------------------------------------------------------

def main():
    app = Application.builder().token(BOT_TOKEN).build()

    start_conv = ConversationHandler(
        entry_points=[CommandHandler("start", start)],
        states={
            ASK_NAME: [MessageHandler(filters.TEXT & ~filters.COMMAND, ask_name_received)],
            CONFIRM_NAME: [CallbackQueryHandler(confirm_name_callback)],
            ASK_CHANGE: [CallbackQueryHandler(ask_change_callback)],
            ASK_NEW_NAME: [MessageHandler(filters.TEXT & ~filters.COMMAND, ask_new_name_received)],
            CONFIRM_NEW_NAME: [CallbackQueryHandler(confirm_new_name_callback)],
        },
        fallbacks=[CommandHandler("cancel", cancel)],
    )

    app.add_handler(start_conv)
    app.add_handler(CommandHandler("help", help_command))
    app.add_handler(CommandHandler("name", name_command))
    app.add_handler(CommandHandler("credits", credits_command))
    app.add_handler(CommandHandler("support", support_command))

    # Any plain text that isn't a command and isn't caught by the conversation
    # above is treated as a filename request.
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_filename_request))

    logger.info("Bot starting (polling mode)...")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
