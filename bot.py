import os
import re
import sqlite3
from typing import Optional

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
ADMIN_IDS = {int(x) for x in os.getenv("ADMIN_IDS", "").split(",") if x.isdigit()}
DB_PATH = "bot.db"

# ================= DATABASE =================
def init_db():
    with sqlite3.connect(DB_PATH) as db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                channel TEXT,
                joins INTEGER DEFAULT 0,
                hours REAL DEFAULT 0,
                balance REAL DEFAULT 0
            )
        """)
        db.execute("""
            CREATE TABLE IF NOT EXISTS invites (
                invite_link TEXT PRIMARY KEY,
                owner_id INTEGER
            )
        """)

def ensure_user(user_id: int):
    with sqlite3.connect(DB_PATH) as db:
        db.execute(
            "INSERT OR IGNORE INTO users (user_id, joins, hours, balance) VALUES (?, 0, 0, 0)",
            (user_id,)
        )

def get_user(user_id: int):
    with sqlite3.connect(DB_PATH) as db:
        return db.execute(
            "SELECT channel, joins, hours, balance FROM users WHERE user_id=?",
            (user_id,)
        ).fetchone()

def set_channel(user_id: int, channel: str):
    with sqlite3.connect(DB_PATH) as db:
        db.execute("UPDATE users SET channel=? WHERE user_id=?", (channel, user_id))

def add_join(user_id: int):
    with sqlite3.connect(DB_PATH) as db:
        db.execute("UPDATE users SET joins = joins + 1 WHERE user_id=?", (user_id,))

def save_invite(link: str, owner: int):
    with sqlite3.connect(DB_PATH) as db:
        db.execute("INSERT OR REPLACE INTO invites VALUES (?, ?)", (link, owner))

def get_invite_owner(link: str) -> Optional[int]:
    with sqlite3.connect(DB_PATH) as db:
        row = db.execute("SELECT owner_id FROM invites WHERE invite_link=?", (link,)).fetchone()
        return row[0] if row else None

def top_leaderboard():
    with sqlite3.connect(DB_PATH) as db:
        return db.execute(
            "SELECT user_id, joins FROM users ORDER BY joins DESC LIMIT 10"
        ).fetchall()

# ================= HELPERS =================
def is_admin(user_id: int) -> bool:
    return user_id in ADMIN_IDS

def menu():
    return ReplyKeyboardMarkup(
        [
            [KeyboardButton("🖥 Dashboard")],
            [KeyboardButton("👥 Joins"), KeyboardButton("⏱ Streaming Hours")],
            [KeyboardButton("📊 Tier System"), KeyboardButton("🏅 Leaderboard")],
            [KeyboardButton("💰 Balance"), KeyboardButton("📩 Support")]
        ],
        resize_keyboard=True
    )

CHANNEL_RE = re.compile(r"^(?:https?://)?(?:t\.me/)?@?([A-Za-z0-9_]{5,})$")

# ================= BOT =================
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    ensure_user(uid)
    user = get_user(uid)

    if not user[0]:
        context.user_data["awaiting_channel"] = True
        await update.message.reply_text(
            "👋 Welcome!\n\n"
            "Please send your channel link or username:\n"
            "Example: @mychannel"
        )
        return

    await update.message.reply_text("✅ Welcome back!", reply_markup=menu())

async def newlink(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    ensure_user(uid)

    invite = await context.bot.create_chat_invite_link(
        chat_id=GROUP_CHAT,
        name=f"ref_{uid}"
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

    if cm.old_chat_member.status in ("left", "kicked") and cm.new_chat_member.status == "member":
        invite = getattr(cm, "invite_link", None)
        if invite:
            owner = get_invite_owner(invite.invite_link)
            if owner:
                add_join(owner)
                try:
                    await context.bot.send_message(owner, "🎉 New join recorded!")
                except:
                    pass

async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    ensure_user(uid)
    text = update.message.text.strip()

    # Channel linking
    if context.user_data.get("awaiting_channel"):
        match = CHANNEL_RE.match(text)
        if not match:
            await update.message.reply_text("❌ Invalid channel. Send like @mychannel")
            return
        set_channel(uid, f"@{match.group(1)}")
        context.user_data["awaiting_channel"] = False
        await update.message.reply_text("✅ Channel linked!", reply_markup=menu())
        return

    channel, joins, hours, balance = get_user(uid)

    if text == "🖥 Dashboard":
        await update.message.reply_text(
            f"🖥 Dashboard\n\n"
            f"Channel: {channel}\n"
            f"Joins: {joins}\n"
            f"Streaming Hours: {hours}\n"
            f"Balance: €{balance:.2f}"
        )

    elif text == "👥 Joins":
        await update.message.reply_text(f"👥 Joins: {joins}")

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
            "Tier 3 — Trial Senior Partner\n"
            "• €1400 base\n"
            "• €80 per hour\n"
            "• €30 per join\n\n"
            "Tier 4 — Senior Partner\n"
            "• €100 per hour\n"
            "• €50 per join\n\n"
            "ℹ️ All hours & balances are added manually by admin."
        )

    elif text == "🏅 Leaderboard":
        board = top_leaderboard()
        if not board:
            await update.message.reply_text("No data yet.")
            return

        msg = "🏅 Leaderboard (Top Joins)\n\n"
        for i, (u, j) in enumerate(board, 1):
            msg += f"{i}. User {u} — {j} joins\n"
        await update.message.reply_text(msg)

    elif text == "📩 Support":
        await update.message.reply_text("📩 Contact support here.")

# ================= ADMIN =================
async def setbalance(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        return

    uid = int(context.args[0])
    amount = float(context.args[1])
    ensure_user(uid)

    with sqlite3.connect(DB_PATH) as db:
        db.execute("UPDATE users SET balance=? WHERE user_id=?", (amount, uid))

    await update.message.reply_text(f"✅ Balance set to €{amount:.2f} for {uid}")

# ================= MAIN =================
def main():
    init_db()
    app = Application.builder().token(TOKEN).build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("newlink", newlink))
    app.add_handler(CommandHandler("setbalance", setbalance))

    app.add_handler(ChatMemberHandler(track_joins, ChatMemberHandler.CHAT_MEMBER))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text))

    app.run_polling()

if __name__ == "__main__":
    main()
