import os
import re
import sqlite3
from dataclasses import dataclass
from typing import Optional, Dict, Tuple

from telegram import (
    Update,
    ReplyKeyboardMarkup,
    KeyboardButton,
    InlineKeyboardMarkup,
    InlineKeyboardButton,
)
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    CallbackQueryHandler,
    ChatMemberHandler,
    ContextTypes,
    filters,
)

TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
DB_PATH = "bot.db"

# You can set GROUP_CHAT as:
# - numeric chat id: -1001234567890
# - or a public supergroup username: @datagraphicsoffical
GROUP_CHAT = os.getenv("GROUP_CHAT", "@datagraphicsoffical")

# Admin user IDs (comma-separated), e.g. "123,456"
ADMIN_IDS = {int(x) for x in os.getenv("ADMIN_IDS", "").split(",") if x.strip().isdigit()}

# -------------------- Tiers --------------------
@dataclass(frozen=True)
class Tier:
    key: str
    title: str
    base_eur: int
    per_hour_eur: int
    per_join_eur: int
    note: str = ""

TIERS: Dict[str, Tier] = {
    "young": Tier("young", "Young partner", 800, 50, 20),
    "partner": Tier("partner", "Partner (100 Hours)", 1200, 70, 30),
    "trial_senior": Tier("trial_senior", "Trial Senior Partner (Ask support)", 1400, 80, 30, note="Ask support to activate."),
    "senior": Tier("senior", "Senior Partner (Pass Trial + 300 Hours)", 0, 100, 50, note="No minimum base. Requires approval."),
}
DEFAULT_TIER_KEY = "young"

# -------------------- DB --------------------
def init_db():
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                channel TEXT,
                tier_key TEXT NOT NULL DEFAULT 'young',
                joins INTEGER NOT NULL DEFAULT 0,
                stream_minutes INTEGER NOT NULL DEFAULT 0,
                balance_cents INTEGER NOT NULL DEFAULT 0
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS invite_links (
                invite_link TEXT PRIMARY KEY,
                owner_user_id INTEGER NOT NULL,
                created_at_ts INTEGER NOT NULL DEFAULT (strftime('%s','now'))
            )
        """)

def ensure_user(user_id: int):
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            "INSERT OR IGNORE INTO users (user_id, channel, tier_key, joins, stream_minutes, balance_cents) "
            "VALUES (?, NULL, ?, 0, 0, 0)",
            (user_id, DEFAULT_TIER_KEY),
        )

def get_user(user_id: int) -> Tuple[int, Optional[str], str, int, int, int]:
    with sqlite3.connect(DB_PATH) as conn:
        row = conn.execute(
            "SELECT user_id, channel, tier_key, joins, stream_minutes, balance_cents FROM users WHERE user_id=?",
            (user_id,),
        ).fetchone()
        return row

def set_user_channel(user_id: int, channel: str):
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute("UPDATE users SET channel=? WHERE user_id=?", (channel, user_id))

def set_user_tier(user_id: int, tier_key: str):
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute("UPDATE users SET tier_key=? WHERE user_id=?", (tier_key, user_id))

def add_joins(user_id: int, delta: int):
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute("UPDATE users SET joins = joins + ? WHERE user_id=?", (delta, user_id))

def set_stream_minutes(user_id: int, minutes: int):
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute("UPDATE users SET stream_minutes=? WHERE user_id=?", (minutes, user_id))

def add_stream_minutes(user_id: int, delta: int):
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute("UPDATE users SET stream_minutes = stream_minutes + ? WHERE user_id=?", (delta, user_id))

def set_balance_cents(user_id: int, cents: int):
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute("UPDATE users SET balance_cents=? WHERE user_id=?", (cents, user_id))

def add_balance_cents(user_id: int, delta: int):
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute("UPDATE users SET balance_cents = balance_cents + ? WHERE user_id=?", (delta, user_id))

def save_invite(invite_link: str, owner_user_id: int):
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            "INSERT OR REPLACE INTO invite_links (invite_link, owner_user_id) VALUES (?, ?)",
            (invite_link, owner_user_id),
        )

def get_invite_owner(invite_link: str) -> Optional[int]:
    with sqlite3.connect(DB_PATH) as conn:
        row = conn.execute(
            "SELECT owner_user_id FROM invite_links WHERE invite_link=?",
            (invite_link,),
        ).fetchone()
        return row[0] if row else None

def top_users_by_joins(limit: int = 10):
    with sqlite3.connect(DB_PATH) as conn:
        rows = conn.execute(
            "SELECT user_id, joins, tier_key, stream_minutes FROM users ORDER BY joins DESC, user_id ASC LIMIT ?",
            (limit,),
        ).fetchall()
        return rows

# -------------------- Helpers --------------------
def is_admin(user_id: int) -> bool:
    return user_id in ADMIN_IDS

def minutes_to_hours(minutes: int) -> float:
    return minutes / 60.0

def compute_estimated_earnings(tier: Tier, joins: int, stream_minutes: int) -> float:
    hours = minutes_to_hours(stream_minutes)
    return float(tier.base_eur + tier.per_hour_eur * hours + tier.per_join_eur * joins)

def menu_keyboard():
    return ReplyKeyboardMarkup(
        [
            [KeyboardButton("🖥️ Your dashboard")],
            [KeyboardButton("👥 Joins"), KeyboardButton("⏱ Streaming Hours")],
            [KeyboardButton("📊 Tier System"), KeyboardButton("🏅 Leaderboard")],
            [KeyboardButton("💰 Balance"), KeyboardButton("📩 Support")],
        ],
        resize_keyboard=True,
        is_persistent=True,
    )

CHANNEL_RE = re.compile(r"^(?:https?://)?(?:t\.me/|telegram\.me/)?@?([A-Za-z0-9_]{5,})$")

def normalize_channel(text: str) -> Optional[str]:
    m = CHANNEL_RE.match(text.strip())
    if not m:
        return None
    return f"@{m.group(1)}"

def tier_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("Young partner", callback_data="tier:young")],
        [InlineKeyboardButton("Partner (100 Hours)", callback_data="tier:partner")],
        [InlineKeyboardButton("Trial Senior Partner (Ask support)", callback_data="tier:trial_senior")],
        [InlineKeyboardButton("Senior Partner", callback_data="tier:senior")],
    ])

def parse_chat_id(value: str):
    v = value.strip()
    # allow @username OR numeric
    if v.startswith("@"):
        return v
    try:
        return int(v)
    except ValueError:
        return v  # fallback (Telegram accepts string chat identifiers)

GROUP_CHAT_ID_OR_USERNAME = parse_chat_id(GROUP_CHAT)

# -------------------- Bot logic --------------------
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    ensure_user(user_id)
    _, channel, *_ = get_user(user_id)

    if not channel:
        context.user_data["awaiting_channel"] = True
        await update.message.reply_text(
            "👋 Welcome!\n\n"
            "Before we continue, please link your channel.\n"
            "Send your channel username or link like:\n"
            "• @mychannel\n"
            "• https://t.me/mychannel"
        )
        return

    await update.message.reply_text("✅ Linked. Choose an option:", reply_markup=menu_keyboard())

async def chatid(update: Update, context: ContextTypes.DEFAULT_TYPE):
    # Helpful command: send /chatid in the group to see numeric id
    if not is_admin(update.effective_user.id):
        await update.message.reply_text("❌ Not allowed.")
        return
    await update.message.reply_text(f"Chat ID: {update.effective_chat.id}")

async def newlink(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    ensure_user(user_id)

    user = get_user(user_id)
    channel = user[1]
    if not channel:
        context.user_data["awaiting_channel"] = True
        await update.message.reply_text("Please link your channel first. Send @yourchannel or https://t.me/yourchannel")
        return

    # Create a unique invite link for your group
    invite = await context.bot.create_chat_invite_link(
        chat_id=GROUP_CHAT_ID_OR_USERNAME,
        name=f"ref_{user_id}",
        creates_join_request=False
    )

    save_invite(invite.invite_link, user_id)

    await update.message.reply_text(
        "✅ Your referral link is ready:\n"
        f"{invite.invite_link}\n\n"
        "When someone joins the group using this link, your Joins will increase automatically."
    )

async def on_chat_member_update(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """
    Tracks joins from invite links.
    """
    cmu = update.chat_member
    if not cmu:
        return

    # ensure this is OUR tracked group (compare by id if possible)
    # If GROUP_CHAT is @username, cmu.chat.id still works, so this is safe.
    if str(cmu.chat.id) != str(update.effective_chat.id):
        pass

    old = cmu.old_chat_member.status
    new = cmu.new_chat_member.status

    # joined event
    if old in ("left", "kicked") and new in ("member", "restricted"):
        invite = getattr(cmu, "invite_link", None)
        if invite and invite.invite_link:
            owner_id = get_invite_owner(invite.invite_link)
            if owner_id:
                ensure_user(owner_id)
                add_joins(owner_id, 1)
                try:
                    await context.bot.send_message(owner_id, "🎉 New join recorded from your referral link! (+1 join)")
                except Exception:
                    pass

async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    ensure_user(user_id)
    text = (update.message.text or "").strip()

    # awaiting channel link
    if context.user_data.get("awaiting_channel"):
        ch = normalize_channel(text)
        if not ch:
            await update.message.reply_text("❌ Invalid channel. Send like @mychannel or https://t.me/mychannel")
            return
        set_user_channel(user_id, ch)
        context.user_data["awaiting_channel"] = False
        await update.message.reply_text(f"✅ Linked: {ch}\n\nChoose an option:", reply_markup=menu_keyboard())
        return

    # load user
    _, channel, tier_key, joins, stream_minutes, balance_cents = get_user(user_id)
    tier = TIERS.get(tier_key, TIERS[DEFAULT_TIER_KEY])
    hours = minutes_to_hours(stream_minutes)
    est = compute_estimated_earnings(tier, joins, stream_minutes)

    if text == "🖥️ Your dashboard":
        await update.message.reply_text(
            "🖥️ Your dashboard\n\n"
            f"Channel: {channel}\n"
            f"Tier: {tier.title}\n"
            f"Streaming Hours: {hours:.2f}\n"
            f"Joins: {joins}\n\n"
            f"Estimated Earnings (tier formula): €{est:.2f}\n"
            f"Manual Balance (admin set): €{balance_cents/100:.2f}\n\n"
            "Use /newlink to generate your join-tracking link."
        )
    elif text == "👥 Joins":
        await update.message.reply_text(f"👥 Joins: {joins}\nUse /newlink to create a tracking link.")
    elif text == "⏱ Streaming Hours":
        await update.message.reply_text(f"⏱ Streaming Hours: {hours:.2f}")
    elif text == "💰 Balance":
        await update.message.reply_text(f"💰 Manual Balance: €{balance_cents/100:.2f}")
    elif text == "📊 Tier System":
        await update.message.reply_text(
            "📊 Tier System\n\nSelect your tier:",
            reply_markup=tier_keyboard()
        )
    elif text == "🏅 Leaderboard":
        rows = top_users_by_joins(10)
        if not rows:
            await update.message.reply_text("🏅 Leaderboard is empty (no users yet).")
            return

        lines = ["🏅 Leaderboard (Top Joins)\n"]
        rank = 1
        for uid, j, tkey, mins in rows:
            t = TIERS.get(tkey, TIERS[DEFAULT_TIER_KEY])
            est_eur = compute_estimated_earnings(t, j, mins)
            lines.append(f"{rank}. User {uid} — Joins: {j} — Est: €{est_eur:.2f} — Tier: {t.title}")
            rank += 1

        await update.message.reply_text("\n".join(lines))
    elif text == "📩 Support":
        await update.message.reply_text("📩 Support: Describe your issue here.")
    else:
        await update.message.reply_text("Type /start or use the menu. Use /newlink to create your tracking link.")

async def on_tier_click(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    user_id = query.from_user.id
    ensure_user(user_id)

    data = query.data or ""
    if not data.startswith("tier:"):
        return

    tier_key = data.split("tier:", 1)[1].strip()
    if tier_key not in TIERS:
        await query.edit_message_text("❌ Unknown tier.")
        return

    chosen = TIERS[tier_key]
    set_user_tier(user_id, tier_key)

    note = f"\n\n⚠️ Note: {chosen.note}" if chosen.note else ""
    await query.edit_message_text(f"✅ Tier set to: {chosen.title}{note}")

# -------------------- Admin commands (manual hours & balances) --------------------
def parse_user_id(s: str) -> int:
    return int(s)

def parse_hours_to_minutes(s: str) -> int:
    return int(round(float(s.strip()) * 60))

def parse_eur_to_cents(s: str) -> int:
    return int(round(float(s.strip()) * 100))

async def sethours(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        await update.message.reply_text("❌ Not allowed.")
        return
    if len(context.args) != 2:
        await update.message.reply_text("Usage: /sethours <user_id> <hours>\nExample: /sethours 123456 10.5")
        return
    uid = parse_user_id(context.args[0])
    minutes = parse_hours_to_minutes(context.args[1])
    ensure_user(uid)
    set_stream_minutes(uid, minutes)
    await update.message.reply_text(f"✅ Set streaming hours for {uid} to {minutes/60:.2f}h")

async def addhours(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        await update.message.reply_text("❌ Not allowed.")
        return
    if len(context.args) != 2:
        await update.message.reply_text("Usage: /addhours <user_id> <hours>\nExample: /addhours 123456 2")
        return
    uid = parse_user_id(context.args[0])
    minutes = parse_hours_to_minutes(context.args[1])
    ensure_user(uid)
    add_stream_minutes(uid, minutes)
    user = get_user(uid)
    await update.message.reply_text(f"✅ New streaming hours for {uid}: {user[4]/60:.2f}h")

async def setbalance(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        await update.message.reply_text("❌ Not allowed.")
        return
    if len(context.args) != 2:
        await update.message.reply_text("Usage: /setbalance <user_id> <eur>\nExample: /setbalance 123456 50")
        return
    uid = parse_user_id(context.args[0])
    cents = parse_eur_to_cents(context.args[1])
    ensure_user(uid)
    set_balance_cents(uid, cents)
    await update.message.reply_text(f"✅ Set balance for {uid} to €{cents/100:.2f}")

async def addbalance(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        await update.message.reply_text("❌ Not allowed.")
        return
    if len(context.args) != 2:
        await update.message.reply_text("Usage: /addbalance <user_id> <eur>\nExample: /addbalance 123456 10.50")
        return
    uid = parse_user_id(context.args[0])
    cents = parse_eur_to_cents(context.args[1])
    ensure_user(uid)
    add_balance_cents(uid, cents)
    user = get_user(uid)
    await update.message.reply_text(f"✅ New balance for {uid}: €{user[5]/100:.2f}")

# -------------------- Main --------------------
def main():
    if not TOKEN:
        raise SystemExit("Missing TELEGRAM_BOT_TOKEN")

    init_db()

    app = Application.builder().token(TOKEN).build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("newlink", newlink))

    # admin utilities
    app.add_handler(CommandHandler("chatid", chatid))
    app.add_handler(CommandHandler("sethours", sethours))
    app.add_handler(CommandHandler("addhours", addhours))
    app.add_handler(CommandHandler("setbalance", setbalance))
    app.add_handler(CommandHandler("addbalance", addbalance))

    app.add_handler(CallbackQueryHandler(on_tier_click, pattern=r"^tier:"))

    # join tracking
    app.add_handler(ChatMemberHandler(on_chat_member_update, ChatMemberHandler.CHAT_MEMBER))

    # menu text
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text))

    app.run_polling(allowed_updates=Update.ALL_TYPES)

if __name__ == "__main__":
    main()
