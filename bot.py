import os
import re
import sqlite3
from typing import Optional, List, Tuple

from telegram import Update, ReplyKeyboardMarkup, KeyboardButton
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    ChatMemberHandler,
    ContextTypes,
    filters,
)

# ================= CONFIG =================
TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
GROUP_CHAT = os.getenv("GROUP_CHAT", "@datagraphicsoffical")

# Comma-separated numeric IDs: "123,456"
ADMIN_IDS = {int(x.strip()) for x in os.getenv("ADMIN_IDS", "").split(",") if x.strip().isdigit()}

# Optional: where support messages are sent (your user ID or an admin group chat ID)
SUPPORT_CHAT_ID = int(os.getenv("SUPPORT_CHAT_ID", "0"))

DB_PATH = "bot.db"

if not TOKEN:
    raise SystemExit("Missing TELEGRAM_BOT_TOKEN env var")


# ================= DATABASE =================
def init_db():
    with sqlite3.connect(DB_PATH) as db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                channel TEXT,
                joins INTEGER NOT NULL DEFAULT 0,
                hours REAL NOT NULL DEFAULT 0,
                balance REAL NOT NULL DEFAULT 0
            )
        """)
        db.execute("""
            CREATE TABLE IF NOT EXISTS invites (
                invite_link TEXT PRIMARY KEY,
                owner_id INTEGER NOT NULL
            )
        """)

def ensure_user(user_id: int):
    with sqlite3.connect(DB_PATH) as db:
        db.execute(
            "INSERT OR IGNORE INTO users (user_id, joins, hours, balance) VALUES (?, 0, 0, 0)",
            (user_id,)
        )

def get_user(user_id: int) -> Tuple[Optional[str], int, float, float]:
    with sqlite3.connect(DB_PATH) as db:
        row = db.execute(
            "SELECT channel, joins, hours, balance FROM users WHERE user_id=?",
            (user_id,)
        ).fetchone()
        if not row:
            return (None, 0, 0.0, 0.0)
        return row[0], int(row[1]), float(row[2]), float(row[3])

def set_channel(user_id: int, channel: str):
    with sqlite3.connect(DB_PATH) as db:
        db.execute("UPDATE users SET channel=? WHERE user_id=?", (channel, user_id))

def add_join(user_id: int, delta: int = 1):
    with sqlite3.connect(DB_PATH) as db:
        db.execute("UPDATE users SET joins = joins + ? WHERE user_id=?", (delta, user_id))

def set_joins(user_id: int, joins: int):
    with sqlite3.connect(DB_PATH) as db:
        db.execute("UPDATE users SET joins=? WHERE user_id=?", (joins, user_id))

def set_hours(user_id: int, hours: float):
    with sqlite3.connect(DB_PATH) as db:
        db.execute("UPDATE users SET hours=? WHERE user_id=?", (hours, user_id))

def add_hours(user_id: int, delta: float):
    with sqlite3.connect(DB_PATH) as db:
        db.execute("UPDATE users SET hours = hours + ? WHERE user_id=?", (delta, user_id))

def set_balance(user_id: int, amount: float):
    with sqlite3.connect(DB_PATH) as db:
        db.execute("UPDATE users SET balance=? WHERE user_id=?", (amount, user_id))

def add_balance(user_id: int, delta: float):
    with sqlite3.connect(DB_PATH) as db:
        db.execute("UPDATE users SET balance = balance + ? WHERE user_id=?", (delta, user_id))

def save_invite(link: str, owner: int):
    with sqlite3.connect(DB_PATH) as db:
        db.execute("INSERT OR REPLACE INTO invites (invite_link, owner_id) VALUES (?, ?)", (link, owner))

def get_invite_owner(link: str) -> Optional[int]:
    with sqlite3.connect(DB_PATH) as db:
        row = db.execute("SELECT owner_id FROM invites WHERE invite_link=?", (link,)).fetchone()
        return int(row[0]) if row else None

def top_leaderboard(limit: int = 10) -> List[Tuple[int, int]]:
    with sqlite3.connect(DB_PATH) as db:
        rows = db.execute(
            "SELECT user_id, joins FROM users ORDER BY joins DESC, user_id ASC LIMIT ?",
            (limit,)
        ).fetchall()
        return [(int(r[0]), int(r[1])) for r in rows]


# ================= HELPERS =================
def is_admin(user_id: int) -> bool:
    return user_id in ADMIN_IDS

def require_admin(update: Update) -> bool:
    uid = update.effective_user.id
    return is_admin(uid)

def menu():
    return ReplyKeyboardMarkup(
        [
            [KeyboardButton("🖥 Dashboard")],
            [KeyboardButton("👥 Joins"), KeyboardButton("⏱ Streaming Hours")],
            [KeyboardButton("📊 Tier System"), KeyboardButton("🏅 Leaderboard")],
            [KeyboardButton("💰 Balance"), KeyboardButton("📩 Support")],
        ],
        resize_keyboard=True,
        is_persistent=True,
    )

CHANNEL_RE = re.compile(r"^(?:https?://)?(?:t\.me/)?@?([A-Za-z0-9_]{5,})$")

def parse_channel(text: str) -> Optional[str]:
    m = CHANNEL_RE.match(text.strip())
    if not m:
        return None
    return f"@{m.group(1)}"

def parse_float(s: str) -> float:
    return float(s.strip())


# ================= BOT =================
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    ensure_user(uid)
    channel, _, _, _ = get_user(uid)

    if not channel:
        context.user_data["awaiting_channel"] = True
        await update.message.reply_text(
            "👋 Welcome!\n\n"
            "Before using the bot, link your channel.\n"
            "Send your channel username or link like:\n"
            "• @mychannel\n"
            "• https://t.me/mychannel"
        )
        return

    await update.message.reply_text("✅ Welcome back!", reply_markup=menu())

async def myid(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    await update.message.reply_text(f"🆔 Your Telegram ID: {uid}")

async def newlink(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    ensure_user(uid)

    channel, _, _, _ = get_user(uid)
    if not channel:
        context.user_data["awaiting_channel"] = True
        await update.message.reply_text("Please link your channel first. Send @mychannel or https://t.me/mychannel")
        return

    invite = await context.bot.create_chat_invite_link(
        chat_id=GROUP_CHAT,
        name=f"ref_{uid}",
        creates_join_request=False
    )

    save_invite(invite.invite_link, uid)

    await update.message.reply_text(
        "🔗 Your personal invite link:\n"
        f"{invite.invite_link}\n\n"
        "Joins from this link are tracked automatically."
    )

async def track_joins(update: Update, context: ContextTypes.DEFAULT_TYPE):
    cm = update.chat_member
    if not cm:
        return

    old_status = cm.old_chat_member.status
    new_status = cm.new_chat_member.status

    joined_now = (old_status in ("left", "kicked")) and (new_status in ("member", "restricted"))
    if not joined_now:
        return

    invite = getattr(cm, "invite_link", None)
    if not invite or not getattr(invite, "invite_link", None):
        return

    owner = get_invite_owner(invite.invite_link)
    if not owner:
        return

    ensure_user(owner)
    add_join(owner, 1)

    try:
        await context.bot.send_message(owner, "🎉 New join recorded! (+1)")
    except Exception:
        pass

async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    ensure_user(uid)
    text = (update.message.text or "").strip()

    # Channel linking
    if context.user_data.get("awaiting_channel"):
        ch = parse_channel(text)
        if not ch:
            await update.message.reply_text("❌ Invalid channel. Send like @mychannel or https://t.me/mychannel")
            return
        set_channel(uid, ch)
        context.user_data["awaiting_channel"] = False
        await update.message.reply_text("✅ Channel linked!", reply_markup=menu())
        return

    # Support flow
    if context.user_data.get("awaiting_support"):
        context.user_data["awaiting_support"] = False
        channel, joins, hours, balance = get_user(uid)

        if SUPPORT_CHAT_ID != 0:
            username = update.effective_user.username
            user_line = f"User ID: {uid}\nUsername: @{username}\n" if username else f"User ID: {uid}\n"

            support_text = (
                "📩 NEW SUPPORT MESSAGE\n\n"
                f"{user_line}"
                f"Channel: {channel}\n"
                f"Joins: {joins}\n"
                f"Hours: {hours}\n"
                f"Balance: €{balance:.2f}\n\n"
                f"Message:\n{text}"
            )

            try:
                await context.bot.send_message(SUPPORT_CHAT_ID, support_text)
            except Exception:
                pass

        await update.message.reply_text("✅ Sent to support. Thanks!")
        return

    channel, joins, hours, balance = get_user(uid)

    if text == "🖥 Dashboard":
        await update.message.reply_text(
            "🖥 Dashboard\n\n"
            f"Channel: {channel}\n"
            f"Joins: {joins}\n"
            f"Streaming Hours: {hours}\n"
            f"Balance: €{balance:.2f}\n\n"
            "Use /newlink to generate your join-tracking invite link."
        )

    elif text == "👥 Joins":
        await update.message.reply_text(f"👥 Joins: {joins}\nUse /newlink to create your tracking link.")

    elif text == "⏱ Streaming Hours":
        await update.message.reply_text(f"⏱ Streaming Hours: {hours}")

    elif text == "💰 Balance":
        await update.message.reply_text(f"💰 Balance: €{balance:.2f}")

    elif text == "📊 Tier System":
        await update.message.reply_text(
            "📊 Tier System INFO\n\n"
            "Tier 1 — Young Partner\n"
            "• €800 base\n"
            "• €50 per hour\n"
            "• €20 per join\n\n"
            "Tier 2 — Partner (100 Hours)\n"
            "• €1200 base\n"
            "• €70 per hour\n"
            "• €30 per join\n\n"
            "Tier 3 — Trial Senior Partner (Ask support)\n"
            "• €1400 base\n"
            "• €80 per hour\n"
            "• €30 per join\n\n"
            "Tier 4 — Senior Partner (Pass Trial + 300 Hours)\n"
            "• €100 per hour (no minimum base)\n"
            "• €50 per join\n\n"
            "ℹ️ Streaming hours and balance are added manually by admin."
        )

    elif text == "🏅 Leaderboard":
        board = top_leaderboard(10)
        if not board:
            await update.message.reply_text("🏅 Leaderboard is empty (no users yet).")
            return

        msg = "🏅 Leaderboard (Top Joins)\n\n"
        for i, (u, j) in enumerate(board, 1):
            msg += f"{i}. User {u} — {j} joins\n"
        await update.message.reply_text(msg)

    elif text == "📩 Support":
        context.user_data["awaiting_support"] = True
        await update.message.reply_text(
            "📩 Support\n\n"
            "Type your message and send it. It will be sent to admin."
        )

    else:
        await update.message.reply_text("Use the menu or type /start. Use /newlink to create your invite link.")


# ================= ADMIN COMMANDS =================
async def userinfo(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not require_admin(update):
        await update.message.reply_text("❌ Not allowed. (ADMIN_IDS not matching your /myid)")
        return

    if len(context.args) != 1:
        await update.message.reply_text("Usage: /userinfo <user_id>")
        return

    target = int(context.args[0])
    ensure_user(target)
    channel, joins, hours, balance = get_user(target)
    await update.message.reply_text(
        f"User {target}\n"
        f"Channel: {channel}\n"
        f"Joins: {joins}\n"
        f"Hours: {hours}\n"
        f"Balance: €{balance:.2f}"
    )

async def setbalance_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not require_admin(update):
        await update.message.reply_text("❌ Not allowed.")
        return

    if len(context.args) != 2:
        await update.message.reply_text("Usage: /setbalance <user_id> <amount>\nExample: /setbalance 123 50")
        return

    target = int(context.args[0])
    amount = parse_float(context.args[1])
    ensure_user(target)
    set_balance(target, amount)
    await update.message.reply_text(f"✅ Balance set to €{amount:.2f} for {target}")

async def addbalance_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not require_admin(update):
        await update.message.reply_text("❌ Not allowed.")
        return

    if len(context.args) != 2:
        await update.message.reply_text("Usage: /addbalance <user_id> <amount>\nExample: /addbalance 123 10.5")
        return

    target = int(context.args[0])
    delta = parse_float(context.args[1])
    ensure_user(target)
    add_balance(target, delta)
    _, _, _, balance = get_user(target)
    await update.message.reply_text(f"✅ Added. New balance for {target}: €{balance:.2f}")

async def sethours_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not require_admin(update):
        await update.message.reply_text("❌ Not allowed.")
        return

    if len(context.args) != 2:
        await update.message.reply_text("Usage: /sethours <user_id> <hours>\nExample: /sethours 123 10.5")
        return

    target = int(context.args[0])
    hours = parse_float(context.args[1])
    ensure_user(target)
    set_hours(target, hours)
    await update.message.reply_text(f"✅ Hours set to {hours} for {target}")

async def addhours_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not require_admin(update):
        await update.message.reply_text("❌ Not allowed.")
        return

    if len(context.args) != 2:
        await update.message.reply_text("Usage: /addhours <user_id> <hours>\nExample: /addhours 123 2.5")
        return

    target = int(context.args[0])
    delta = parse_float(context.args[1])
    ensure_user(target)
    add_hours(target, delta)
    _, _, hours, _ = get_user(target)
    await update.message.reply_text(f"✅ Added. New hours for {target}: {hours}")

async def resetjoins_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not require_admin(update):
        await update.message.reply_text("❌ Not allowed.")
        return

    if len(context.args) != 1:
        await update.message.reply_text("Usage: /resetjoins <user_id>")
        return

    target = int(context.args[0])
    ensure_user(target)
    set_joins(target, 0)
    await update.message.reply_text(f"✅ Joins reset for {target}")

# ✅ FIXED: /send is now properly defined and will be registered in main()
async def send_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not require_admin(update):
        await update.message.reply_text("❌ Not allowed.")
        return

    if len(context.args) < 2:
        await update.message.reply_text("Usage: /send <user_id> <message>")
        return

    target = int(context.args[0])
    message = " ".join(context.args[1:])

    try:
        await context.bot.send_message(chat_id=target, text=message)
        await update.message.reply_text("✅ Message sent.")
    except Exception as e:
        await update.message.reply_text(f"❌ Failed to send message: {e}")


# ================= MAIN =================
def main():
    init_db()

    app = Application.builder().token(TOKEN).build()

    # user commands
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("newlink", newlink))
    app.add_handler(CommandHandler("myid", myid))

    # admin commands
    app.add_handler(CommandHandler("userinfo", userinfo))
    app.add_handler(CommandHandler("setbalance", setbalance_cmd))
    app.add_handler(CommandHandler("addbalance", addbalance_cmd))
    app.add_handler(CommandHandler("sethours", sethours_cmd))
    app.add_handler(CommandHandler("addhours", addhours_cmd))
    app.add_handler(CommandHandler("resetjoins", resetjoins_cmd))
    app.add_handler(CommandHandler("send", send_cmd))  # ✅ ADDED

    # join tracking
    app.add_handler(ChatMemberHandler(track_joins, ChatMemberHandler.CHAT_MEMBER))

    # text / menu handling
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text))

    app.run_polling(allowed_updates=Update.ALL_TYPES)

if __name__ == "__main__":
    main()
