"""
MonkeyBananaX Telegram Bot
--------------------------
Professional, production-ready implementation.

Key improvements over the original:
  • WithdrawalNotifier class – central, reusable channel notification logic
  • Automatic channel-ID resolution & caching with retry/fallback
  • Rich withdrawal notification messages with inline admin action buttons
  • /testwithdrawlog  – manual test message (admin only)
  • Auto-test ping during startup (configurable via MONKEY_AUTO_TEST_PING=1)
  • All admin callbacks & commands kept intact
  • Improved error handling and structured logging throughout
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import sys
import textwrap
from typing import Optional
import random
import time
from datetime import datetime, timedelta
from contextlib import closing
from urllib.parse import quote_plus, urlparse, urlunparse

# Ensure local module imports resolve when the script is run from outside the folder
sys.path.insert(0, os.path.dirname(__file__))

from telegram import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Update,
    WebAppInfo,
)
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

# Database import'ı burada yapalım
from database import Database
import database as _database_module  # Token atamak için

db = Database()

# ═══════════════════════════════════════════════════════════════════════════════
# Configuration
# ═══════════════════════════════════════════════════════════════════════════════

DEFAULT_BOT_TOKEN = "8692318590:AAEO_YBQQuypKOxs8ys1YIhJOeHDzSe07oY"

TOKEN: str = (
    os.getenv("MONKEY_BOT_TOKEN", "").strip()
    or os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    or os.getenv("BOT_TOKEN", "").strip()
    or DEFAULT_BOT_TOKEN
)

# Database modülüne token'ı set et (güvenlik kontrolleri için gerekli)
_database_module.TELEGRAM_BOT_TOKEN = TOKEN

WEB_APP_URL: str = os.getenv(
    "MONKEY_WEB_APP_URL",
    "http://127.0.0.1:8000/",
).strip()

API_URL: str = os.getenv("MONKEY_API_URL", "").strip()

WITHDRAW_LOG_CHANNEL_REF: str = (
    os.getenv("MONKEY_WITHDRAW_LOG_CHANNEL", "").strip()
    or os.getenv("MONKEY_WITHDRAW_LOG_CHANNEL_ID", "").strip()
    or "https://t.me/MonkeyBananaX_Withdrawals"
)

NEWS_CHANNEL_REF: str = (
    os.getenv("MONKEY_NEWS_CHANNEL", "").strip() or "https://t.me/MonkeyBananaXNews"
)

CHAT_CHANNEL_REF: str = (
    os.getenv("MONKEY_CHAT_CHANNEL", "").strip() or "https://t.me/MonkeyBananaChat"
)

REFERRAL_BONUS_AMOUNT: float = float(os.getenv("MONKEY_REFERRAL_BONUS", "50") or "50")
BASE_DAILY_BANANA: int = 100

AUTO_MESSAGE_INTERVAL_MINUTES: int = max(
    30, int(os.getenv("MONKEY_AUTO_MESSAGE_MIN", "360") or "360")
)
AUTO_MESSAGE_START_DELAY_SECONDS: int = max(
    30, int(os.getenv("MONKEY_AUTO_MESSAGE_DELAY", "120") or "120")
)
AUTO_MESSAGE_ENABLED: bool = os.getenv(
    "MONKEY_AUTO_MESSAGE_ENABLED", "1"
).strip().lower() not in {"0", "false", "no", "off"}

# Set to "0" to disable the startup announcement ping to the withdrawal log channel
AUTO_TEST_PING_ENABLED: bool = os.getenv(
    "MONKEY_AUTO_TEST_PING", "1"
).strip().lower() not in {"0", "false", "no", "off"}

ADMIN_IDS: set[int] = {6837812323, 8412414218}
USERS_PER_PAGE: int = 8

# Smart notifications based on user activity
TANK_FULL_MESSAGES: list[str] = [
    "🍌 *Your Tank is FULL!* 🍌\n\nYour Banana tank is completely filled!\nCollect now before you lose potential earnings!\n\n⚠️ *Don't miss out!*",
    "🔥 *Maximum Capacity Reached!* 🔥\n\nYour tank can't hold more Bananas!\nTime to harvest and enjoy your rewards!\n\n💰 *Claim now!*",
    "⏰ *Tank Overflow Warning!* ⏰\n\nYour Banana tank is overflowing!\nHarvest immediately to maximize your profits!\n\n🚀 *Act fast!*",
]

INACTIVE_24H_MESSAGES: list[str] = [
    "🌟 *We Miss You!* 🌟\n\nIt's been 24 hours since your last visit!\nYour Banana tank is waiting for you!\n\n🍌 *Come back and collect!*",
    "💤 *Sleeping Bananas!* 💤\n\nYour Bananas are sleeping without you!\nWake them up by collecting your earnings!\n\n🔥 *Return now!*",
    "🎯 *Your Progress Awaits!* 🎯\n\n24 hours have passed!\nYour tank is filled and ready for collection!\n\n🚀 *Don't keep them waiting!*",
]

DAILY_BONUS_MESSAGES: list[str] = [
    "🎁 *Daily Bonus Available!* 🎁\n\nYour daily bonus is ready to claim!\nLog in now and get your extra Bananas!\n\n💰 *Claim your reward!*",
    "⚡ *Power-Up Waiting!* ⚡\n\nYour daily power-up is ready!\nBoost your earnings with today's bonus!\n\n🚀 *Activate now!*",
    "🌟 *Special Gift!* 🌟\n\nWe have a special daily gift for you!\nOpen the app and unwrap your reward!\n\n🎁 *Get it now!*",
]

AUTO_USER_MESSAGES: list[str] = [
    "🔥 Quick reminder:\nYour Banana tank is filling up right now.\nOpen MonkeyBananaX and collect your rewards before they go to waste!",
    "🚀 Stay active, earn faster:\nComplete your daily tasks and keep your streak alive.\nThe more consistent you are, the faster your balance grows.",
    "💸 Smart earning tip:\nInvite your friends using your personal referral link.\nEarn commissions from their activity and build passive income easily.",
    "🎯 Just a few minutes can make a big difference:\nJump in, complete a quick session,\nand claim your next reward before it's gone.",
    "📈 Build momentum every day:\nWatch ads, complete tasks, and grow your Banana step by step.\nSmall actions lead to big rewards.",
    "⏳ Time is ticking:\nYour tank is getting full.\nLog in now and collect your earnings before you miss out!",
    "🏆 You're climbing the ranks:\nStay consistent and keep completing tasks.\nThe top leaderboard spots are closer than you think.",
    "🎁 Rewards are waiting for you today:\nDon't miss your chance to claim them.\nOpen MonkeyBananaX and check what's new!",
    "⚡ Active users always earn more:\nTake action now and maximize your daily potential.\nYour next reward is just a tap away.",
    "🌟 Every action counts:\nStay consistent, keep progressing,\nand turn small efforts into big earnings over time.",
    "🔥 Don't break your streak:\nDaily activity boosts your rewards significantly.\nCome back now and keep your progress going.",
    "💡 Pro tip:\nThe earlier you start today, the more you earn.\nOpen the app now and get ahead of everyone else.",
    "🎮 Your next reward is waiting:\nComplete one quick action and claim it instantly.\nDon't let it slip away!",
    "📊 Progress update:\nYou're closer to your goal than ever.\nStay active today and push your balance even higher.",
    "🚨 Idle time means lost rewards:\nJump back in now and make every second count.\nYour earnings depend on your activity.",
    "💰 Turn your time into profit:\nComplete simple tasks and grow your Banana balance instantly.\nStart now and see the difference.",
    "🌍 Expand your network:\nInvite more friends and multiply your earnings.\nPassive income grows as your network grows.",
    "🎯 Stay consistent:\nSmall actions today create bigger rewards tomorrow.\nKeep going and don't slow down.",
    "⚡ Boost your progress:\nA quick session can unlock new rewards.\nLog in now and level up your earnings.",
    "🔥 Opportunity is waiting:\nOpen MonkeyBananaX now and claim what's yours.\nDon't miss out on free rewards!",
    "💎 Premium opportunity:\nYour tank efficiency is at peak performance!\nMaximize this golden window - harvest now for maximum returns!",
    "🌟 Exclusive moment:\nRare bonus multiplier active right now!\nOpen the app to multiply your earnings by 2x for the next hour!",
    "🚀 Rocket mode activated:\nYour earning speed is temporarily boosted!\nDon't waste this advantage - start harvesting immediately!",
    "💎 Diamond tier alert:\nYou're performing like a top player!\nKeep this momentum and you'll reach the elite leaderboard soon!",
    "🌊 Wave of profits:\nThe market is in your favor!\nRide this wave of opportunity - collect your boosted earnings now!",
    "⚡ Lightning round:\nSpecial event running!\nComplete any task now and receive triple rewards for the next 30 minutes!",
    "🎰 Jackpot chance:\nYour next spin could be the big one!\nThe wheel is hot - test your luck and win massive prizes!",
    "💎 Treasure chest unlocked:\nHidden bonus discovered in your account!\nOpen the app to claim your mysterious reward!",
    "🚀 Hyper boost available:\nYour monkey is supercharged right now!\nTake advantage of this temporary power-up for insane earnings!",
    "🌟 Legendary moment:\nYou're on fire! Your activity level is unmatched!\nKeep this streak going and become a MonkeyBananaX legend!",
    "💎 Crystal clear opportunity:\nPerfect conditions for maximum profit!\nHarvest now while the stars align in your favor!",
    "🎯 Bullseye achievement:\nYour accuracy in completing tasks is impressive!\nMaintain this focus and watch your balance explode!",
    "🌈 Rainbow rewards:\nMultiple bonus types active simultaneously!\nOpen the app to collect your colorful prize combination!",
    "⚡ Thunder earnings:\nElectric performance detected!\nYour earning rate is shocking - capitalize on this power surge!",
    "💎 Royal treatment:\nYou're being treated like royalty!\nExclusive VIP bonuses await you in the app right now!",
    "🚀 Meteoric rise:\nYour progress is out of this world!\nKeep climbing and you'll reach the stars in no time!",
    "🌟 Supernova earnings:\nExplosive growth opportunity!\nYour next harvest could be your biggest yet - don't miss it!",
    "💎 Platinum status unlocked:\nYou've reached elite performance!\nEnjoy premium rewards and special privileges starting now!",
    "🎯 Perfect timing:\nEverything is aligned for your success!\nThe universe wants you to win - open the app and claim your destiny!",
    "🚀 Quantum leap:\nYour earnings are about to jump to the next level!\nBe there when it happens - start harvesting immediately!",
    "💎 Infinite potential:\nYour possibilities are limitless!\nUnlock your true earning power - the app awaits your greatness!",
]

# Sahte çekim mesajları - daha doğal/güvenilir görünüm için gelişmiş şablonlar
FAKE_WITHDRAWAL_TEMPLATES: list[str] = [
    (
        "💸 <b>Yeni Çekim Tamamlandı</b>\n\n"
        "👤 Kullanıcı: <b>{username}</b>\n"
        "🧾 İşlem No: <code>{ticket}</code>\n"
        "💎 Miktar: <b>{amount} TON</b>\n"
        "🪙 Coin Karşılığı: <b>{coin_amount}</b>\n"
        "👛 Cüzdan: <code>{wallet}</code>\n"
        "🔗 Tx: <code>{tx_short}</code>\n"
        "⛽ Ağ Ücreti: <code>{fee} TON</code>\n"
        "📅 Zaman: <b>{time_text}</b>\n\n"
        "✅ Durum: <b>{status_line}</b>"
    ),
    (
        "🚀 <b>Çekim Başarıyla Gönderildi</b>\n\n"
        "👤 Hesap: <b>{username}</b>\n"
        "💎 Transfer: <b>{amount} TON</b>\n"
        "👛 Hedef: <code>{wallet}</code>\n"
        "🔐 Doğrulama: <code>{confirmations}/12</code>\n"
        "⏱ İşlem Süresi: <b>{settle_text}</b>\n"
        "🧾 Ref: <code>{ticket}</code>\n\n"
        "📊 Bugünkü Toplam: <b>{today_total} TON</b> ({day_count}. çekim)"
    ),
    (
        "🏆 <b>Yüksek Hacimli Çekim</b>\n\n"
        "💎 Çekilen: <b>{amount} TON</b>\n"
        "👤 Kullanıcı: <b>{username}</b>\n"
        "🪙 Coin: <b>{coin_amount}</b>\n"
        "🔗 İşlem Hash: <code>{tx_hash}</code>\n"
        "🧭 Kuyruk Sırası: <code>#{queue_no}</code>\n"
        "📅 Saat: <b>{time_text}</b>\n\n"
        "✅ Sonuç: <b>Onaylandı ve zincire işlendi</b>"
    ),
]

FAKE_WITHDRAWAL_USERNAME_PREFIXES: tuple[str, ...] = (
    "alpha", "nova", "neo", "atlas", "zen", "orca", "panda", "luna", "midas", "pixel",
    "prime", "storm", "xeno", "satoshi", "quant", "monkey", "banana", "tiger", "falcon", "delta",
)

FAKE_WITHDRAWAL_STATUS_LINES: tuple[str, ...] = (
    "Blockchain onayı alındı",
    "Admin onayı tamamlandı",
    "Transfer başarıyla sonuçlandı",
    "Ağa yayınlandı ve işlendi",
)

# ═══════════════════════════════════════════════════════════════════════════════
# Logging
# ═══════════════════════════════════════════════════════════════════════════════

logging.basicConfig(
    format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
    level=logging.INFO,
)
log = logging.getLogger(__name__)


# ═══════════════════════════════════════════════════════════════════════════════
# Helpers
# ═══════════════════════════════════════════════════════════════════════════════


def is_admin(user_id: int) -> bool:
    return user_id in ADMIN_IDS


def parse_referrer(args: list[str] | None) -> int | None:
    if not args:
        return None
    raw = str(args[0] or "").strip()
    if raw.startswith("ref_"):
        raw = raw[4:]
    try:
        ref_id = int(raw)
    except (ValueError, TypeError):
        return None
    return ref_id if ref_id > 0 else None


def fmt_num(v: float) -> str:
    n = int(v)
    if n >= 1_000_000:
        return f"{n / 1_000_000:.2f}M"
    if n >= 1_000:
        return f"{n / 1_000:.1f}K"
    return str(n)


def _fake_username() -> str:
    prefix = random.choice(FAKE_WITHDRAWAL_USERNAME_PREFIXES)
    suffix = random.randint(100, 9999)
    return f"@{prefix}{suffix}"


def _fake_wallet_masked() -> str:
    alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"
    body = "".join(random.choice(alphabet) for _ in range(46))
    addr = f"UQ{body}"
    return f"{addr[:8]}...{addr[-8:]}"


def _fake_tx_hash() -> str:
    hex_chars = "abcdef0123456789"
    return "".join(random.choice(hex_chars) for _ in range(64))


def _fake_amount_ton() -> float:
    bands = [
        (0.035, 0.120),  # küçük çekim
        (0.120, 0.350),  # orta çekim
        (0.350, 0.950),  # yüksek çekim
        (0.950, 2.800),  # premium çekim
    ]
    weights = [42, 34, 18, 6]
    low, high = random.choices(bands, weights=weights, k=1)[0]
    return round(random.uniform(low, high), 4)


def _build_fake_withdrawal_message() -> tuple[str, dict]:
    amount_ton = _fake_amount_ton()
    coin_amount = int(round(amount_ton * 10_000))
    username = _fake_username()
    wallet = _fake_wallet_masked()
    tx_hash = _fake_tx_hash()
    tx_short = f"{tx_hash[:12]}...{tx_hash[-8:]}"
    now = datetime.now()
    time_text = now.strftime("%d.%m.%Y %H:%M")
    fee = round(random.uniform(0.0042, 0.0168), 4)
    confirmations = random.randint(2, 12)
    queue_no = random.randint(1, 9)
    settle_seconds = random.randint(18, 140)
    if settle_seconds < 60:
        settle_text = f"{settle_seconds} sn"
    else:
        settle_text = f"{settle_seconds // 60} dk {settle_seconds % 60} sn"
    today_total = round(random.uniform(12.4, 96.8), 4)
    day_count = random.randint(16, 143)
    ticket = f"WD-{now.strftime('%H%M')}-{random.randint(1000, 9999)}"
    status_line = random.choice(FAKE_WITHDRAWAL_STATUS_LINES)

    template = random.choice(FAKE_WITHDRAWAL_TEMPLATES)
    message = template.format(
        username=username,
        ticket=ticket,
        amount=f"{amount_ton:.4f}",
        coin_amount=f"{coin_amount:,}",
        wallet=wallet,
        tx_hash=tx_hash,
        tx_short=tx_short,
        fee=f"{fee:.4f}",
        time_text=time_text,
        status_line=status_line,
        confirmations=confirmations,
        settle_text=settle_text,
        today_total=f"{today_total:.4f}",
        day_count=day_count,
        queue_no=queue_no,
    )

    return message, {
        "amount_ton": amount_ton,
        "username": username,
        "ticket": ticket,
        "tx_short": tx_short,
    }


def _build_web_app_url(base_url: str) -> str:
    if not API_URL:
        return base_url
    try:
        parsed = urlparse(base_url)
        query = parsed.query
        extra = f"api_url={quote_plus(API_URL)}"
        if query:
            query = f"{query}&{extra}"
        else:
            query = extra
        return urlunparse(parsed._replace(query=query))
    except Exception:
        return base_url


def effective_daily_rate(raw_rate: float, monkey_level: int = 1) -> float:
    mult_by_level = {1: 1.0, 2: 1.15, 3: 1.32, 4: 1.52, 5: 1.75, 6: 2.0, 7: 2.3}
    level = max(1, min(7, int(monkey_level or 1)))
    mult = float(mult_by_level.get(level, 1.0))
    return max(BASE_DAILY_BANANA, BASE_DAILY_BANANA + (float(raw_rate or 0) * mult))


async def send_smart_notification(
    context: ContextTypes.DEFAULT_TYPE,
    user_id: int,
    notification_type: str,
    message_text: Optional[str] = None
) -> None:
    """Send smart notification with Start App button"""

    # Select random message from the appropriate category
    if notification_type == "tank_full":
        messages = TANK_FULL_MESSAGES
    elif notification_type == "inactive_24h":
        messages = INACTIVE_24H_MESSAGES
    elif notification_type == "daily_bonus":
        messages = DAILY_BONUS_MESSAGES
    else:
        messages = AUTO_USER_MESSAGES

    selected_message = message_text if message_text and message_text.strip() else random.choice(messages)

    # Create keyboard with Start App button
    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton("🚀 Start App", web_app=WebAppInfo(url=_build_web_app_url(WEB_APP_URL)))]
    ])

    try:
        await context.bot.send_message(
            chat_id=user_id,
            text=selected_message,
            parse_mode="Markdown",
            reply_markup=keyboard,
        )
        log.info("Smart notification sent to user %s: %s", user_id, notification_type)
    except Exception as exc:
        log.error("Failed to send smart notification to %s: %s", user_id, exc)


def _escape_md(text: str) -> str:
    """Escape all MarkdownV2 special characters."""
    s = str(text or "")
    for ch in r"\_*[]()~`>#+-=|{}.!":
        s = s.replace(ch, f"\\{ch}")
    return s


async def _resolve_chat_id(app_or_bot, value: str) -> str:
    """
    Resolve a channel reference (URL, @username, numeric ID) to a Telegram chat ID.
    Returns the resolved ID as a string, or the original value as fallback.
    """
    s = str(value or "").strip()
    if not s:
        return s

    # Already a numeric ID
    if re.fullmatch(r"-?\d+", s):
        return s

    # @username shorthand
    if s.startswith("@"):
        return s

    # Private invite link: https://t.me/+HASH
    if re.match(r"^https?://t\.me/\+", s, re.I):
        try:
            bot = getattr(app_or_bot, "bot", app_or_bot)
            chat = await bot.get_chat(chat_id=s)
            if chat and getattr(chat, "id", None) is not None:
                log.info("Resolved invite link → chat_id=%s", chat.id)
                return str(chat.id)
        except Exception as exc:
            log.warning("Could not resolve invite link '%s': %s", s, exc)
        return s

    # Public link: https://t.me/username
    m = re.match(r"^https?://t\.me/([A-Za-z0-9_]{4,64})(?:[/?#].*)?$", s, re.I)
    if m:
        return f"@{m.group(1)}"

    return s


def _fallback_channel_target(value: str) -> str:
    s = str(value or "").strip()
    if not s:
        return ""
    if str(s).strip().lower() in {"nan", "none", "null"}:
        return ""
    if re.fullmatch(r"-?\d+", s):
        return s
    if s.startswith("@"):
        return s
    m = re.match(r"^https?://t\.me/([A-Za-z0-9_]{4,64})(?:[/?#].*)?$", s, re.I)
    if m:
        return f"@{m.group(1)}"
    return s


# ═══════════════════════════════════════════════════════════════════════════════
# WithdrawalNotifier  –  central notification engine
# ═══════════════════════════════════════════════════════════════════════════════


class WithdrawalNotifier:
    """
    Handles all outbound messages to the withdrawal-log channel.

    Responsibilities
    ─────────────────
    • Lazily resolves & caches the channel ID on first use
    • Sends rich, formatted notification messages
    • Sends admin-action messages (approve / reject) with inline buttons
    • Sends plain test pings
    """

    _BOT_DATA_KEY = "withdraw_log_chat_id"

    def __init__(self, channel_ref: str) -> None:
        self.channel_ref = channel_ref
        self._resolved: Optional[str] = None

    # ── Public API ────────────────────────────────────────────────────────────

    async def notify_new_request(
        self,
        context: ContextTypes.DEFAULT_TYPE,
        *,
        request_id: int,
        user_id: str,
        full_name: str,
        username: str,
        coin_amount: float,
        ton_amount: float,
        wallet: str,
        source: str = "web",
    ) -> None:
        """Send a 'New withdrawal request' message with Approve / Reject buttons."""
        username_display = f"@{username}" if username and username != "-" else "—"
        text = textwrap.dedent(f"""
            💸 <b>New Withdrawal Request</b>

            🆔 Request ID: <code>{request_id}</code>
            👤 User: <b>{self._html(full_name)}</b> ({self._html(username_display)})
            🪪 User ID: <code>{user_id}</code>
            📦 Source: {source}

            🍌 Coins: <b>{coin_amount:.2f}</b>
            💎 TON: <code>{ton_amount:.6f}</code>
            👛 Wallet: <code>{self._html(wallet)}</code>
        """).strip()

        kb = InlineKeyboardMarkup(
            [
                [
                    InlineKeyboardButton(
                        "✅ Approve", callback_data=f"approve_w_{request_id}"
                    ),
                    InlineKeyboardButton(
                        "❌ Reject", callback_data=f"reject_w_{request_id}"
                    ),
                ]
            ]
        )
        await self._send(context, text, parse_mode="HTML", reply_markup=kb)

    async def notify_approved(
        self,
        context: ContextTypes.DEFAULT_TYPE,
        *,
        request_id: int,
        user_id: int,
        coin_amount: float,
        ton_amount: float,
        wallet: str,
    ) -> None:
        text = textwrap.dedent(f"""
            ✅ <b>Withdrawal APPROVED</b>

            🆔 Request ID: <code>{request_id}</code>
            🪪 User ID: <code>{user_id}</code>
            🍌 Coins: <b>{coin_amount:.2f}</b>
            💎 TON: <code>{ton_amount:.6f}</code>
            👛 Wallet: <code>{self._html(wallet)}</code>
        """).strip()
        await self._send(context, text, parse_mode="HTML")

    async def notify_rejected(
        self,
        context: ContextTypes.DEFAULT_TYPE,
        *,
        request_id: int,
        user_id: int,
        coin_amount: float,
        ton_amount: float,
        wallet: str,
    ) -> None:
        text = textwrap.dedent(f"""
            ❌ <b>Withdrawal REJECTED</b>

            🆔 Request ID: <code>{request_id}</code>
            🪪 User ID: <code>{user_id}</code>
            🍌 Coins: <b>{coin_amount:.2f}</b>
            💎 TON: <code>{ton_amount:.6f}</code>
            👛 Wallet: <code>{self._html(wallet)}</code>
            🔄 Balance refunded to user.
        """).strip()
        await self._send(context, text, parse_mode="HTML")

    async def send_test_ping(self, context: ContextTypes.DEFAULT_TYPE) -> None:
        text = (
            "🧪 <b>Test Ping</b>\n\n"
            "MonkeyBananaX withdrawal log channel is connected and working. ✅"
        )
        await self._send(context, text, parse_mode="HTML")

    async def send_startup_announcement(
        self, context: ContextTypes.DEFAULT_TYPE
    ) -> None:
        text = textwrap.dedent("""
        🟢 <b>MonkeyBananaX Withdrawals Are Officially Open!</b>

        🎉 Your hard-earned Bananas are now fully withdrawable directly through the app.
        ⚡ Every request is carefully verified by our dedicated admin team to ensure instant, secure, and reliable processing.
        ✅ Once approved, your withdrawal is immediately logged and updated here—transparency you can trust.

        🚀 Keep maximizing your Banana earnings and experience effortless withdrawals like never before!
        💡 Pro Tip: Stay active, complete tasks, and watch your balance grow faster than ever.
    """).strip()

        await self._send(context, text, parse_mode="HTML")

    # ── Internal ──────────────────────────────────────────────────────────────

    @staticmethod
    def _html(value: str) -> str:
        """Escape HTML special characters."""
        return (
            str(value or "")
            .replace("&", "&amp;")
            .replace("<", "&lt;")
            .replace(">", "&gt;")
            .replace('"', "&quot;")
        )

    async def _resolve(self, context: ContextTypes.DEFAULT_TYPE) -> str:
        if self._resolved:
            return str(self._resolved)

        # Try bot_data cache first
        cached = context.application.bot_data.get(self._BOT_DATA_KEY)
        if cached:
            resolved = str(cached)
            self._resolved = resolved
            return resolved

        resolved = await _resolve_chat_id(context.application, self.channel_ref)
        context.application.bot_data[self._BOT_DATA_KEY] = resolved
        self._resolved = resolved
        log.info("WithdrawalNotifier: channel resolved to '%s'", resolved)
        return resolved

    async def _resolve_for_app(self, app: Application) -> str:
        if self._resolved:
            return str(self._resolved)

        cached = app.bot_data.get(self._BOT_DATA_KEY)
        if cached:
            resolved = str(cached)
            self._resolved = resolved
            return resolved

        resolved = await _resolve_chat_id(app, self.channel_ref)
        app.bot_data[self._BOT_DATA_KEY] = resolved
        self._resolved = resolved
        log.info("WithdrawalNotifier: channel resolved to '%s'", resolved)
        return resolved

    async def _send(
        self,
        context: ContextTypes.DEFAULT_TYPE,
        text: str,
        parse_mode: str = "HTML",
        reply_markup: Optional[InlineKeyboardMarkup] = None,
    ) -> None:
        if not self.channel_ref:
            log.warning("WithdrawalNotifier: no channel configured, message not sent.")
            return
        try:
            chat_id = await self._resolve(context)
            kwargs: dict = dict(
                chat_id=chat_id,
                text=text,
                parse_mode=parse_mode,
                disable_web_page_preview=True,
            )
            if reply_markup:
                kwargs["reply_markup"] = reply_markup
            await context.bot.send_message(**kwargs)
            return
        except Exception as exc:
            log.warning("WithdrawalNotifier primary send failed: %s", exc)
            # Reset cache so next attempt re-resolves
            self._resolved = None
            context.application.bot_data.pop(self._BOT_DATA_KEY, None)
        fallback = _fallback_channel_target(self.channel_ref)
        if fallback:
            try:
                kwargs = dict(
                    chat_id=fallback,
                    text=text,
                    parse_mode=parse_mode,
                    disable_web_page_preview=True,
                )
                if reply_markup:
                    kwargs["reply_markup"] = reply_markup
                await context.bot.send_message(**kwargs)
                log.info(
                    "WithdrawalNotifier fallback send succeeded via '%s'", fallback
                )
                return
            except Exception as exc:
                log.error(
                    "WithdrawalNotifier fallback send failed: %s", exc, exc_info=True
                )

    async def _send_for_app(
        self,
        app: Application,
        text: str,
        parse_mode: str = "HTML",
        reply_markup: Optional[InlineKeyboardMarkup] = None,
    ) -> None:
        if not self.channel_ref:
            log.warning("WithdrawalNotifier: no channel configured, message not sent.")
            return
        try:
            chat_id = await self._resolve_for_app(app)
            kwargs: dict = dict(
                chat_id=chat_id,
                text=text,
                parse_mode=parse_mode,
                disable_web_page_preview=True,
            )
            if reply_markup:
                kwargs["reply_markup"] = reply_markup
            await app.bot.send_message(**kwargs)
            return
        except Exception as exc:
            log.warning("WithdrawalNotifier primary send failed: %s", exc)
            self._resolved = None
            app.bot_data.pop(self._BOT_DATA_KEY, None)

        fallback = _fallback_channel_target(self.channel_ref)
        if fallback:
            try:
                kwargs = dict(
                    chat_id=fallback,
                    text=text,
                    parse_mode=parse_mode,
                    disable_web_page_preview=True,
                )
                if reply_markup:
                    kwargs["reply_markup"] = reply_markup
                await app.bot.send_message(**kwargs)
                log.info(
                    "WithdrawalNotifier fallback send succeeded via '%s'", fallback
                )
                return
            except Exception as exc:
                log.error(
                    "WithdrawalNotifier fallback send failed: %s", exc, exc_info=True
                )

    async def send_startup_announcement_for_app(self, app: Application) -> None:
        if not self.channel_ref:
            log.warning(
                "WithdrawalNotifier: no channel configured, startup announcement skipped."
            )
            return
        fallback = _fallback_channel_target(self.channel_ref)
        try:
            chat_id = await self._resolve_for_app(app)
            await app.bot.send_message(
                chat_id=chat_id,
                text=textwrap.dedent("""
                    🟢 <b>MonkeyBananaX Withdrawals Are Open</b>

                    Withdrawals are active.
                    Submit your request from the app whenever you want.
                    Every request is reviewed by admin first.
                """).strip(),
                parse_mode="HTML",
                disable_web_page_preview=True,
            )
            return
        except Exception as exc:
            log.warning("Startup announcement primary send failed: %s", exc)
            self._resolved = None
            app.bot_data.pop(self._BOT_DATA_KEY, None)

        if fallback:
            try:
                await app.bot.send_message(
                    chat_id=fallback,
                    text=textwrap.dedent("""
                        🟢 <b>MonkeyBananaX Withdrawals Are Open</b>

                        Withdrawals are active.
                        Submit your request from the app whenever you want.
                        Every request is reviewed by admin first.
                    """).strip(),
                    parse_mode="HTML",
                    disable_web_page_preview=True,
                )
                log.info(
                    "Startup announcement sent using fallback target '%s'", fallback
                )
                return
            except Exception as exc:
                log.warning("Startup announcement fallback send failed: %s", exc)
        raise RuntimeError("Unable to send startup announcement to withdrawal channel.")


# Global notifier instance
notifier = WithdrawalNotifier(WITHDRAW_LOG_CHANNEL_REF)


# ═══════════════════════════════════════════════════════════════════════════════
# Keyboards & static texts
# ═══════════════════════════════════════════════════════════════════════════════


def main_keyboard(user_id: int) -> InlineKeyboardMarkup:
    rows = [
        [InlineKeyboardButton("🚀 Start App", web_app=WebAppInfo(url=_build_web_app_url(WEB_APP_URL)))],
        [
            InlineKeyboardButton("💬 Community", url="https://t.me/+2rj0T2j6mQQ4YTM0"),
            InlineKeyboardButton("📰 News", url="https://t.me/+sSVII6EI-4E2MWU0"),
        ],
    ]
    if is_admin(user_id):
        rows.append(
            [InlineKeyboardButton("⚙️ Admin Panel", callback_data="admin_panel")]
        )
    return InlineKeyboardMarkup(rows)


def welcome_text() -> str:
    return (
        "🍌 *MonkeyBananaX — Earn While You Exist* 🐒\n\n"
        "The passive income farm built on Telegram.\n"
        "Your monkey works around the clock — log in, harvest, and grow.\n\n"
        "⚡ *What you can do:*\n"
        "• 🛢️ Harvest Banana passively from your tank\n"
        "• 📺 Watch ads for bonus spins & extra Banana\n"
        "• 🎯 Complete community campaigns for big rewards\n"
        "• 🎡 Spin the wheel daily — win Banana, Coins, or TON\n"
        "• 🤝 Invite friends and earn *10% commission* from their harvests\n"
        "• 🪙 Convert Banana → Coins → TON and withdraw to your wallet\n\n"
        "🏆 Compete on the leaderboard and win TON prizes.\n\n"
        'Press *Start App* below and begin farming. 🚀'
    )


# ═══════════════════════════════════════════════════════════════════════════════
# Command Handlers
# ═══════════════════════════════════════════════════════════════════════════════


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    chat = update.effective_chat
    if not user or not chat:
        return

    referrer_id = parse_referrer(context.args)
    is_new = await db.register_user(
        user_id=user.id,
        username=user.username or "",
        full_name=user.full_name or user.first_name or "",
        referrer_id=referrer_id,
    )

    if is_new and referrer_id and referrer_id != user.id:
        joined_name = user.full_name or user.first_name or f"User {user.id}"
        await db.pre_register_web_referral(referrer_id, user.id, joined_name)
        try:
            await context.bot.send_message(
                chat_id=referrer_id,
                text=(
                    "🎉 *New Ally Joined Your Network!*\n\n"
                    f"👤 *{joined_name}* just joined via your referral link.\n\n"
                    "💰 You will automatically receive *10% commission* every time this ally harvests Banana in the app.\n\n"
                    "Keep sharing your link to build a stronger network and earn more passively! 🚀"
                ),
                parse_mode="Markdown",
            )
            log.info("Referral notification sent to %s for new user %s", referrer_id, user.id)
        except Exception as exc:
            log.error(
                "Failed to send referral notification to referrer %s: %s",
                referrer_id,
                exc,
                exc_info=True,
            )

    # Send welcome message with image
    try:
        await context.bot.send_photo(
            chat_id=chat.id,
            photo="https://alchemis.com.tr/ChatGPT%20Image%2026%20Mar%202026%2012_31_06.png",
            caption=welcome_text(),
            parse_mode="Markdown",
            reply_markup=main_keyboard(user.id),
        )
    except Exception as photo_exc:
        log.warning("Failed to send welcome photo: %s", photo_exc)
        # Fallback to text message if photo fails
        await context.bot.send_message(
            chat_id=chat.id,
            text=welcome_text(),
            parse_mode="Markdown",
            reply_markup=main_keyboard(user.id),
        )


async def help_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    chat = update.effective_chat
    if not user or not chat:
        return
    await context.bot.send_message(
        chat_id=chat.id,
        text=welcome_text(),
        parse_mode="Markdown",
        reply_markup=main_keyboard(user.id),
    )


async def test_withdraw_log_handler(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    """Admin command: /testwithdrawlog — sends a test ping to the withdrawal channel."""
    if not update.effective_user or not update.effective_chat:
        return
    if not is_admin(update.effective_user.id):
        return

    if not WITHDRAW_LOG_CHANNEL_REF:
        await context.bot.send_message(
            chat_id=update.effective_chat.id,
            text="⚠️ No withdrawal log channel configured.\n"
            "Set MONKEY_WITHDRAW_LOG_CHANNEL env variable.",
        )
        return

    try:
        await notifier.send_test_ping(context)
        await context.bot.send_message(
            chat_id=update.effective_chat.id,
            text="✅ Test ping sent to the withdrawal log channel.",
        )
        log.info("Test ping sent by admin %s", update.effective_user.id)
    except Exception as exc:
        await context.bot.send_message(
            chat_id=update.effective_chat.id,
            text=f"❌ Failed to send test ping.\nError: {exc}",
        )


async def add_banana_command(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    user = update.effective_user
    chat = update.effective_chat
    if not user or not chat or not is_admin(user.id):
        return

    args = context.args or []
    if len(args) < 2:
        await context.bot.send_message(
            chat_id=chat.id,
            text="Usage: `/addbanana <user_id> <amount>`",
            parse_mode="Markdown",
        )
        return

    try:
        target_uid = str(int(args[0]))
        amount = float(args[1])
        if amount <= 0:
            raise ValueError("amount must be positive")
    except (ValueError, TypeError):
        await context.bot.send_message(
            chat_id=chat.id,
            text="❌ Invalid arguments.\nUsage: `/addbanana <user_id> <amount>`",
            parse_mode="Markdown",
        )
        return

    result = await db.add_banana_to_user(target_uid, amount)
    if not result:
        await context.bot.send_message(
            chat_id=chat.id,
            text=f"❌ User `{target_uid}` not found in the app database.",
            parse_mode="Markdown",
        )
        return

    await context.bot.send_message(
        chat_id=chat.id,
        text=(
            f"✅ *Banana Added Successfully!*\n\n"
            f"👤 User: *{result['name']}* (`{result['uid']}`)\n"
            f"🍌 Added: *+{fmt_num(amount)} Banana*\n"
            f"💰 New Balance: *{fmt_num(result['banana'])} Banana*"
        ),
        parse_mode="Markdown",
    )

    try:
        await context.bot.send_message(
            chat_id=int(target_uid),
            text=(
                f"🎁 *You received a bonus!*\n\n"
                f"🍌 *+{fmt_num(amount)} Banana* has been added to your account by an admin.\n"
                "Open the app to see your updated balance!"
            ),
            parse_mode="Markdown",
            reply_markup=main_keyboard(int(target_uid)),
        )
        log.info("Bonus notification sent to user %s for +%s Banana", target_uid, fmt_num(amount))
    except Exception as exc:
        log.warning(
            "Failed to send bonus notification to user %s: %s",
            target_uid,
            exc,
            exc_info=True,
        )


async def user_info_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    chat = update.effective_chat
    if not user or not chat or not is_admin(user.id):
        return

    args = context.args or []
    if len(args) >= 2 and str(args[0]).strip().lower() == "info":
        target_uid = str(args[1]).strip()
    elif len(args) >= 1:
        target_uid = str(args[0]).strip()
    else:
        await context.bot.send_message(
            chat_id=chat.id,
            text="Usage: `/userinfo <user_id>` or `/user info <user_id>`",
            parse_mode="Markdown",
        )
        return

    if not target_uid:
        await context.bot.send_message(
            chat_id=chat.id,
            text="Usage: `/userinfo <user_id>` or `/user info <user_id>`",
            parse_mode="Markdown",
        )
        return
    info = await db.get_user_info(target_uid)
    if not info:
        await context.bot.send_message(
            chat_id=chat.id,
            text=f"❌ User `{target_uid}` not found in the app database.",
            parse_mode="Markdown",
        )
        return

    rate_day = float(
        info.get("effectiveDailyRate")
        or effective_daily_rate(info["miningRate"], info.get("monkeyLevel", 1))
    )
    # Escape Markdown special characters in user data
    name = _escape_md(str(info['name']) or 'Unknown')
    username = _escape_md(str(info['username']) or '—')
    text = (
        f"👤 *User Info*\n\n"
        f"• ID: `{info['uid']}`\n"
        f"• Name: *{name}*\n"
        f"• Username: @{username}\n\n"
        f"💰 *Balance*\n"
        f"• Banana: *{fmt_num(info['banana'])}*\n"
        f"• Coins: *{fmt_num(info['coins'])}*\n"
        f"• Total Earned: *{fmt_num(info['totalEarned'])}*\n\n"
        f"⚡ *Farming*\n"
        f"• Mining Rate: *{fmt_num(rate_day)}/day*\n"
        f"• Tank: *Lv {info['tankLevel']}* | Accrued: {fmt_num(info['tankAccrued'])}\n"
        f"• Monkey: *Lv {info['monkeyLevel']}*"
    )
    kb = InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(
                    f"🍌 Add Banana to {name[:15]}",
                    callback_data=f"admin_addban_{info['uid']}",
                )
            ]
        ]
    )
    await context.bot.send_message(
        chat_id=chat.id, text=text, parse_mode="Markdown", reply_markup=kb
    )


# ═══════════════════════════════════════════════════════════════════════════════
# Admin Panel – Callback Handlers
# ═══════════════════════════════════════════════════════════════════════════════


def _admin_main_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("👥 Users", callback_data="admin_users_0"),
                InlineKeyboardButton("💰 Withdrawals", callback_data="admin_withdrawals"),
            ],
            [
                InlineKeyboardButton("📊 Dashboard", callback_data="admin_stats"),
                InlineKeyboardButton("🍌 Economy", callback_data="admin_economy"),
            ],
            [
                InlineKeyboardButton("💎 Bonus Deposits", callback_data="admin_bonus_deposits"),
                InlineKeyboardButton("🏆 Competition", callback_data="admin_competition"),
            ],
            [
                InlineKeyboardButton("📣 Broadcast", callback_data="admin_broadcast"),
                InlineKeyboardButton("🔍 Find User", callback_data="admin_search"),
            ],
            [
                InlineKeyboardButton("⚙️ Settings", callback_data="admin_settings"),
                InlineKeyboardButton("✖️ Close", callback_data="admin_close"),
            ],
        ]
    )


async def admin_panel_handler(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    q = update.callback_query
    if not q:
        return
    await q.answer()
    if not is_admin(q.from_user.id):
        await q.answer("Unauthorized.", show_alert=True)
        return

    try:
        stats = await db.get_stats()
        pending_w = int(stats.get('pending_withdrawals', 0) or 0)
        pending_amount = float(stats.get('pending_amount', 0) or 0.0)
        approved_withdrawals = int(stats.get('approved_withdrawals', 0) or 0)
        total_paid = float(stats.get('total_paid', 0) or 0.0)
        total_users = int(stats.get('total_users', 0) or 0)
        active_today = int(stats.get('active_today', 0) or 0)
        new_this_week = int(stats.get('new_this_week', 0) or 0)
        total_banana = float(stats.get('total_banana', 0) or 0.0)
        total_coins = float(stats.get('total_coins', 0) or 0.0)
        daily_active_rate = float(stats.get('daily_active_rate', 0) or 0.0)

        pending_flag = " ⚠️" if pending_w > 0 else " ✅"
        active_comp = await db.get_active_competition()
        comp_line = (
            f"🏆 Active Competition: *{active_comp['title']}*"
            if active_comp
            else "🏆 Competition: *None active*"
        )

        text = (
            "🐒 *MonkeyBananaX — Admin Control Center*\n"
            "━━━━━━━━━━━━━━━━━━━━━━\n\n"
            "👥 *Users*\n"
            f"  Total: *{fmt_num(total_users)}*  •  "
            f"Today: *{fmt_num(active_today)}*  •  "
            f"New/week: *{fmt_num(new_this_week)}*\n\n"
            "💸 *Withdrawals*\n"
            f"  ⏳ Pending: *{fmt_num(pending_w)}* ({pending_amount:.4f} TON){pending_flag}\n"
            f"  ✅ Paid: *{fmt_num(approved_withdrawals)}* ({total_paid:.4f} TON)\n\n"
            "🍌 *Economy*\n"
            f"  Banana: *{fmt_num(total_banana)}*  •  "
            f"Coins: *{fmt_num(total_coins)}*\n"
            f"  Daily Active Rate: *{daily_active_rate:.1f}%*\n\n"
            f"{comp_line}\n\n"
            "━━━━━━━━━━━━━━━━━━━━━━\n"
            "⚡ *Quick Commands*\n"
            "`/addbanana <id> <amount>` · `/userinfo <id>`\n"
            "`/broadcast <msg>` · `/startcomp <type> <p1> <p2> <p3>`"
        )

        # Ensure text is not empty and valid
        if not text or not text.strip():
            text = "🐒 *MonkeyBananaX — Admin Control Center*\n━━━━━━━━━━━━━━━━━━━━━━\n\n*Admin panel loaded successfully.*"

        # Try to edit the message, if fails send new message
        try:
            await q.edit_message_text(
                text=text, parse_mode="Markdown", reply_markup=_admin_main_kb()
            )
        except Exception as edit_error:
            log.warning("Failed to edit admin panel message, sending new message: %s", str(edit_error))
            try:
                # Try to send a new message instead using context
                await context.bot.send_message(
                    chat_id=q.from_user.id,
                    text=text,
                    parse_mode="Markdown",
                    reply_markup=_admin_main_kb()
                )
            except Exception as reply_error:
                log.error("Failed to send admin panel message: %s", str(reply_error))
                await q.answer("Admin panel could not be displayed. Please try again.", show_alert=True)
    except Exception as exc:
        log.exception("admin_panel_handler failed")
        await q.answer(
            "Yönetici paneli açılamadı. Lütfen günlükleri kontrol edin.",
            show_alert=True,
        )


async def admin_users_handler(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    q = update.callback_query
    if not q:
        return
    await q.answer()
    if not is_admin(q.from_user.id):
        await q.answer("Unauthorized.", show_alert=True)
        return

    page = 0
    try:
        page = int(str(q.data).split("_")[-1])
    except (ValueError, IndexError):
        pass

    result = await db.get_web_users_page(page=page, per_page=USERS_PER_PAGE)
    users = result["users"]
    total = result["total"]
    total_pages = max(1, (total + USERS_PER_PAGE - 1) // USERS_PER_PAGE)

    if not users:
        lines = ["👥 *Users* — No users found."]
    else:
        lines = [f"👥 *Users* (Page {page + 1}/{total_pages}, Total: {total})\n"]
        for u in users:
            name = u["name"] or f"Farmer {u['uid'][-4:]}"
            rate_day = float(
                u.get("effectiveDailyRate")
                or effective_daily_rate(u["miningRate"], u.get("monkeyLevel", 1))
            )
            lines.append(
                f"• `{u['uid']}` — *{name}*\n"
                f"  🍌 {fmt_num(u['banana'])} banana | 🪙 {fmt_num(u['coins'])} coins\n"
                f"  ⚡ {fmt_num(rate_day)}/day | 🛢️ Tank {u['tankLevel']}"
            )

    nav_buttons: list[InlineKeyboardButton] = []
    if page > 0:
        nav_buttons.append(
            InlineKeyboardButton("◀️ Prev", callback_data=f"admin_users_{page - 1}")
        )
    if page < total_pages - 1:
        nav_buttons.append(
            InlineKeyboardButton("Next ▶️", callback_data=f"admin_users_{page + 1}")
        )

    kb_rows = []
    if nav_buttons:
        kb_rows.append(nav_buttons)
    kb_rows.append([InlineKeyboardButton("⬅️ Back", callback_data="admin_panel")])

    await q.edit_message_text(
        text="\n".join(lines),
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup(kb_rows),
    )


async def admin_stats_handler(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    q = update.callback_query
    if not q:
        return
    await q.answer()
    if not is_admin(q.from_user.id):
        await q.answer("Unauthorized.", show_alert=True)
        return

    stats = await db.get_stats()
    total_ton = float(stats['pending_amount']) + float(stats['total_paid'])
    text = (
        "📊 *MonkeyBananaX — Full Dashboard*\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n\n"
        "👥 *Community*\n"
        f"  👤 Total Users: *{fmt_num(stats['total_users'])}*\n"
        f"  🔥 Active Today: *{fmt_num(stats['active_today'])}*  "
        f"({stats.get('daily_active_rate', 0):.1f}%)\n"
        f"  📈 Active This Week: *{fmt_num(stats.get('active_week', 0))}*\n"
        f"  🆕 Joined This Week: *{fmt_num(stats['new_this_week'])}*\n"
        f"  🤝 Total Referrals: *{fmt_num(stats['total_referrals'])}*\n\n"
        "🍌 *Economy*\n"
        f"  Banana Supply: *{fmt_num(stats.get('total_banana', 0))}*\n"
        f"  Coin Supply: *{fmt_num(stats.get('total_coins', 0))}*\n"
        f"  Avg Banana/User: *{fmt_num(stats.get('avg_banana_per_user', 0))}*\n\n"
        "💸 *Financials*\n"
        f"  ⏳ Pending: *{fmt_num(stats['pending_withdrawals'])}* "
        f"req · *{float(stats['pending_amount']):.4f} TON*\n"
        f"  ✅ Paid Out: *{fmt_num(stats['approved_withdrawals'])}* "
        f"req · *{float(stats['total_paid']):.4f} TON*\n"
        f"  📦 All-Time: *{fmt_num(stats.get('total_withdrawals', 0))}* req · "
        f"*{total_ton:.4f} TON*\n\n"
        "💱 *Rates*  (configured in code)\n"
        "  100 Banana → 10 Coins → 0.0005 TON"
    )

    kb = InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("🔄 Refresh", callback_data="admin_stats"),
                InlineKeyboardButton("🍌 Economy", callback_data="admin_economy"),
            ],
            [InlineKeyboardButton("⬅️ Back", callback_data="admin_panel")],
        ]
    )

    await q.edit_message_text(text=text, parse_mode="Markdown", reply_markup=kb)


async def admin_economy_handler(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    q = update.callback_query
    if not q:
        return
    await q.answer()
    if not is_admin(q.from_user.id):
        await q.answer("Unauthorized.", show_alert=True)
        return

    stats = await db.get_stats()
    total_banana = stats.get('total_banana', 0)
    total_coins = stats.get('total_coins', 0)
    total_ton_equiv = (total_coins / 20000) if total_coins else 0
    text = (
        "🍌 *Economy — Live Snapshot*\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n\n"
        "📦 *Circulating Supply*\n"
        f"  🍌 Banana: *{fmt_num(total_banana)}*\n"
        f"  🪙 Coins: *{fmt_num(total_coins)}*\n"
        f"  ~ TON equivalent: *{total_ton_equiv:.4f} TON*\n"
        f"  Avg Banana/User: *{fmt_num(stats.get('avg_banana_per_user', 0))}*\n\n"
        "💱 *Conversion Rates*\n"
        "  100 🍌 Banana → 10 🪙 Coins\n"
        "  20,000 🪙 Coins → 1 💎 TON\n"
        "  _(so 200,000 Banana = 1 TON)_\n\n"
        "🤝 *Referral System*\n"
        "  Commission: *10%* of ally's every harvest\n"
        f"  Total Referrals Created: *{fmt_num(stats['total_referrals'])}*\n\n"
        "💸 *Withdrawal Health*\n"
        f"  Total processed: *{fmt_num(stats.get('total_withdrawals', 0))}* requests\n"
        f"  Total paid: *{float(stats['total_paid']):.4f} TON*\n\n"
        "⚙️ *Admin Tools*\n"
        "  `/addbanana <id> <amount>` — Grant Banana\n"
        "  `/userinfo <id>` — Inspect user balance"
    )

    kb = InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("🔄 Refresh", callback_data="admin_economy"),
                InlineKeyboardButton("📊 Dashboard", callback_data="admin_stats"),
            ],
            [InlineKeyboardButton("⬅️ Back", callback_data="admin_panel")],
        ]
    )

    await q.edit_message_text(text=text, parse_mode="Markdown", reply_markup=kb)


async def admin_settings_handler(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    q = update.callback_query
    if not q:
        return
    await q.answer()
    if not is_admin(q.from_user.id):
        await q.answer("Unauthorized.", show_alert=True)
        return

    text = (
        "⚙️ *System Settings*\n\n"
        "🤖 *Bot Configuration*\n"
        f"🆔 Admin IDs: *{len(ADMIN_IDS)} admins*\n"
        f"📦 Users Per Page: *{USERS_PER_PAGE}*\n"
        f"🔄 Auto Messages: *{'✅ Enabled' if AUTO_MESSAGE_ENABLED else '❌ Disabled'}*\n"
        f"⏱️ Message Interval: *{AUTO_MESSAGE_INTERVAL_MINUTES} min*\n\n"
        "📢 *Channel Settings*\n"
        f"💬 Withdraw Log: *{WITHDRAW_LOG_CHANNEL_REF[:30]}...*\n"
        f"📰 News Channel: *{NEWS_CHANNEL_REF[:30]}...*\n"
        f"💭 Chat Channel: *{CHAT_CHANNEL_REF[:30]}...*\n\n"
        "🔧 *System Status*\n"
        f"🟢 Auto Test Ping: *{'✅ Enabled' if AUTO_TEST_PING_ENABLED else '❌ Disabled'}*\n"
        f"🌐 Web App URL: *{WEB_APP_URL[:40]}...*\n"
        f"🎁 Referral Bonus: *{REFERRAL_BONUS_AMOUNT} Banana*\n\n"
        "⚠️ *To change settings, modify the environment variables or code.*"
    )

    kb = InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(
                    "🧪 Test Channel", callback_data="admin_test_channel"
                ),
                InlineKeyboardButton("📊 System Stats", callback_data="admin_stats"),
            ],
            [InlineKeyboardButton("⬅️ Back", callback_data="admin_panel")],
        ]
    )

    await q.edit_message_text(text=text, parse_mode="Markdown", reply_markup=kb)


async def admin_analytics_handler(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    """Redirect to the merged Dashboard (stats) page."""
    await admin_stats_handler(update, context)


async def admin_test_channel_handler(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    q = update.callback_query
    if not q:
        return
    await q.answer()
    if not is_admin(q.from_user.id):
        await q.answer("Unauthorized.", show_alert=True)
        return

    try:
        await notifier.send_test_ping(context)
        await q.answer("✅ Test ping sent successfully!", show_alert=True)
    except Exception as exc:
        await q.answer(f"❌ Failed to send test ping: {exc}", show_alert=True)

    # Go back to settings
    await admin_settings_handler(update, context)


async def admin_export_handler(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    q = update.callback_query
    if not q:
        return
    await q.answer()
    if not is_admin(q.from_user.id):
        await q.answer("Unauthorized.", show_alert=True)
        return

    await admin_stats_handler(update, context)


async def admin_competition_handler(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    q = update.callback_query
    if not q:
        return
    await q.answer()
    if not is_admin(q.from_user.id):
        await q.answer("Unauthorized.", show_alert=True)
        return

    active = await db.get_active_competition()

    if active:
        ctype_emoji = {"referral": "🤝", "banana": "🍌", "coin": "🪙"}.get(
            active["type"], "🏆"
        )
        import datetime
        start_dt = datetime.datetime.fromtimestamp(active["start_ts"] / 1000)
        start_str = start_dt.strftime("%d %b %Y %H:%M")
        text = (
            "🏆 *Competition Management*\n\n"
            f"✅ *Active Competition:*\n"
            f"{ctype_emoji} Type: *{active['type'].title()}*\n"
            f"📌 Title: *{active['title']}*\n"
            f"🥇 1st Prize: *{active['prize_1']} TON*\n"
            f"🥈 2nd Prize: *{active['prize_2']} TON*\n"
            f"🥉 3rd Prize: *{active['prize_3']} TON*\n"
            f"📅 Started: *{start_str}*\n\n"
            "⚠️ *End competition to distribute prizes and start a new one.*\n\n"
            "🚀 *Start New Competition Commands:*\n"
            "`/startcomp referral 50 20 10`\n"
            "`/startcomp banana 30 15 5`\n"
            "`/startcomp coin 20 10 5`"
        )
        kb = InlineKeyboardMarkup(
            [
                [
                    InlineKeyboardButton(
                        "🔴 End & Distribute Prizes",
                        callback_data="admin_comp_end",
                    )
                ],
                [InlineKeyboardButton("⬅️ Back", callback_data="admin_panel")],
            ]
        )
    else:
        text = (
            "🏆 *Competition Management*\n\n"
            "❌ *No active competition.*\n\n"
            "🚀 *Start a competition with commands:*\n\n"
            "```\n/startcomp referral 50 20 10\n```\n"
            "_Referral competition: 1st=50 TON, 2nd=20 TON, 3rd=10 TON_\n\n"
            "```\n/startcomp banana 30 15 5\n```\n"
            "_Banana competition: 1st=30 TON, 2nd=15 TON, 3rd=5 TON_\n\n"
            "```\n/startcomp coin 20 10 5\n```\n"
            "_Coin competition: 1st=20 TON, 2nd=10 TON, 3rd=5 TON_\n\n"
            "📌 *Format:* `/startcomp <type> <prize1> <prize2> <prize3>`"
        )
        kb = InlineKeyboardMarkup(
            [
                [
                    InlineKeyboardButton(
                        "🤝 Start Referral", callback_data="admin_comp_start_referral"
                    )
                ],
                [
                    InlineKeyboardButton(
                        "🍌 Start Banana", callback_data="admin_comp_start_banana"
                    )
                ],
                [
                    InlineKeyboardButton(
                        "🪙 Start Coin", callback_data="admin_comp_start_coin"
                    )
                ],
                [InlineKeyboardButton("⬅️ Back", callback_data="admin_panel")],
            ]
        )

    await q.edit_message_text(text=text, parse_mode="Markdown", reply_markup=kb)


async def admin_comp_end_handler(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    q = update.callback_query
    if not q:
        return
    await q.answer()
    if not is_admin(q.from_user.id):
        await q.answer("Unauthorized.", show_alert=True)
        return

    try:
        result = await db.end_competition_and_distribute(admin_id=q.from_user.id)
        comp = result["comp"]
        winners = result["winners"]
        prizes = result["prizes"]
        lines = [
            "✅ *Competition Ended!*\n",
            f"📌 Type: *{comp['type'].title()}*\n",
            "🏆 *Final Results:*\n",
        ]
        medals = ["🥇", "🥈", "🥉"]
        for i, w in enumerate(winners[:3]):
            prize = prizes[i] if i < len(prizes) else 0
            name = w.get("name", f"Farmer {w.get('uid','?')[-4:]}")
            val = w.get("value", 0)
            lines.append(f"{medals[i]} *{name}* — {fmt_num(val)} | Prize: *{prize} TON*")
        if not winners:
            lines.append("_No participants in this competition._")
        text = "\n".join(lines)
        kb = InlineKeyboardMarkup(
            [
                [
                    InlineKeyboardButton(
                        "🏆 Competition Menu", callback_data="admin_competition"
                    )
                ],
                [InlineKeyboardButton("⬅️ Admin Panel", callback_data="admin_panel")],
            ]
        )
        await q.edit_message_text(text=text, parse_mode="Markdown", reply_markup=kb)
    except Exception as e:
        await q.answer(f"Error: {e}", show_alert=True)


async def admin_comp_start_quick_handler(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    """Quick-start competition with default prizes from inline button."""
    q = update.callback_query
    if not q:
        return
    await q.answer()
    if not is_admin(q.from_user.id):
        await q.answer("Unauthorized.", show_alert=True)
        return

    data = str(q.data or "")
    comp_type = data.replace("admin_comp_start_", "").strip()
    default_prizes = {"referral": (50, 20, 10), "banana": (30, 15, 5), "coin": (20, 10, 5)}
    p1, p2, p3 = default_prizes.get(comp_type, (10, 5, 2))

    try:
        result = await db.create_competition(
            comp_type=comp_type,
            prize_1=p1,
            prize_2=p2,
            prize_3=p3,
            admin_id=q.from_user.id,
        )
        text = (
            f"✅ *Competition Started!*\n\n"
            f"📌 *{result['title']}*\n"
            f"🥇 1st Prize: *{p1} TON*\n"
            f"🥈 2nd Prize: *{p2} TON*\n"
            f"🥉 3rd Prize: *{p3} TON*\n\n"
            f"💡 Use `/startcomp {comp_type} <p1> <p2> <p3>` for custom prizes."
        )
        kb = InlineKeyboardMarkup(
            [
                [
                    InlineKeyboardButton(
                        "🏆 Competition Menu", callback_data="admin_competition"
                    )
                ],
                [InlineKeyboardButton("⬅️ Admin Panel", callback_data="admin_panel")],
            ]
        )
        await q.edit_message_text(text=text, parse_mode="Markdown", reply_markup=kb)
    except Exception as e:
        await q.answer(f"Error: {e}", show_alert=True)


async def admin_comp_start_banana(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    """Start banana competition with default prizes."""
    q = update.callback_query
    if not q:
        return
    await q.answer()
    if not is_admin(q.from_user.id):
        await q.answer("Unauthorized.", show_alert=True)
        return

    try:
        result = await db.create_competition(
            comp_type="banana",
            prize_1=30,  # 30 TON
            prize_2=15,  # 15 TON  
            prize_3=5,   # 5 TON
            admin_id=q.from_user.id,
        )

        text = (
            f"✅ *Banana Competition Started!*\n\n"
            f"📌 *{result['title']}*\n"
            f"🥇 1st Prize: *30 TON*\n"
            f"🥈 2nd Prize: *15 TON*\n"
            f"🥉 3rd Prize: *5 TON*\n\n"
            f"🚀 Competition is now LIVE!"
        )

        kb = InlineKeyboardMarkup([
            [InlineKeyboardButton("🏆 Competition Menu", callback_data="admin_competition")],
            [InlineKeyboardButton("⬅️ Admin Panel", callback_data="admin_panel")],
        ])

        await q.edit_message_text(text=text, parse_mode="Markdown", reply_markup=kb)
    except Exception as e:
        await q.answer(f"Error: {e}", show_alert=True)


async def admin_comp_start_coin(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    """Start coin competition with default prizes."""
    q = update.callback_query
    if not q:
        return
    await q.answer()
    if not is_admin(q.from_user.id):
        await q.answer("Unauthorized.", show_alert=True)
        return

    try:
        result = await db.create_competition(
            comp_type="coin",
            prize_1=20,  # 20 TON
            prize_2=10,  # 10 TON
            prize_3=5,   # 5 TON
            admin_id=q.from_user.id,
        )

        text = (
            f"✅ *Coin Competition Started!*\n\n"
            f"📌 *{result['title']}*\n"
            f"🥇 1st Prize: *20 TON*\n"
            f"🥈 2nd Prize: *10 TON*\n"
            f"🥉 3rd Prize: *5 TON*\n\n"
            f"🚀 Competition is now LIVE!"
        )

        kb = InlineKeyboardMarkup([
            [InlineKeyboardButton("🏆 Competition Menu", callback_data="admin_competition")],
            [InlineKeyboardButton("⬅️ Admin Panel", callback_data="admin_panel")],
        ])

        await q.edit_message_text(text=text, parse_mode="Markdown", reply_markup=kb)
    except Exception as e:
        await q.answer(f"Error: {e}", show_alert=True)


async def startcomp_command(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    """Admin command: /startcomp <type> <prize1> <prize2> <prize3>"""
    if not update.message:
        return
    user = update.effective_user
    if not user or not is_admin(user.id):
        return
    args = context.args or []
    if len(args) < 4:
        await update.message.reply_text(
            "Usage: `/startcomp <type> <prize1> <prize2> <prize3>`\n\n"
            "Types: `referral`, `banana`, `coin`\n"
            "Example: `/startcomp referral 50 20 10`",
            parse_mode="Markdown",
        )
        return
    comp_type = args[0].lower().strip()
    try:
        p1, p2, p3 = float(args[1]), float(args[2]), float(args[3])
    except ValueError:
        await update.message.reply_text(
            "❌ Invalid prize amounts. Use numbers.\nExample: `/startcomp referral 50 20 10`",
            parse_mode="Markdown",
        )
        return
    try:
        result = await db.create_competition(
            comp_type=comp_type,
            prize_1=p1,
            prize_2=p2,
            prize_3=p3,
            admin_id=user.id,
        )
        await update.message.reply_text(
            f"✅ *Competition Started!*\n\n"
            f"📌 *{result['title']}*\n"
            f"🥇 1st: *{p1} TON*\n"
            f"🥈 2nd: *{p2} TON*\n"
            f"🥉 3rd: *{p3} TON*\n\n"
            f"Users can see the leaderboard in the app now.",
            parse_mode="Markdown",
        )
    except Exception as e:
        await update.message.reply_text(f"❌ Error: {e}")


async def endcomp_command(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    """Admin command: /endcomp — ends the active competition and distributes prizes."""
    if not update.message:
        return
    user = update.effective_user
    if not user or not is_admin(user.id):
        return
    try:
        result = await db.end_competition_and_distribute(admin_id=user.id)
        comp = result["comp"]
        winners = result["winners"]
        prizes = result["prizes"]
        lines = [
            f"✅ *Competition Ended!*",
            f"📌 Type: *{comp['type'].title()}*\n",
            "🏆 *Final Winners:*",
        ]
        medals = ["🥇", "🥈", "🥉"]
        for i, w in enumerate(winners[:3]):
            prize = prizes[i] if i < len(prizes) else 0
            name = w.get("name", f"Farmer {str(w.get('uid','?'))[-4:]}")
            val = w.get("value", 0)
            lines.append(
                f"{medals[i]} *{name}* — {fmt_num(val)} | 🏅 *{prize} TON*"
            )
        if not winners:
            lines.append("_No participants found._")
        await update.message.reply_text(
            "\n".join(lines), parse_mode="Markdown"
        )
    except Exception as e:
        await update.message.reply_text(f"❌ Error: {e}")


async def broadcast_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    chat = update.effective_chat
    if not user or not chat or not is_admin(user.id):
        return

    args = context.args or []
    if not args:
        await context.bot.send_message(
            chat_id=chat.id,
            text="❌ Please provide a message to broadcast.\n"
            "Usage: /broadcast <your message>",
        )
        return

    message = " ".join(args)
    users = await db.get_all_users()
    success_count = 0
    error_count = 0

    await context.bot.send_message(
        chat_id=chat.id,
        text=f"📢 Broadcasting to {len(users)} users...\nThis may take a while.",
        parse_mode="Markdown",
    )

    for user_data in users:
        try:
            await context.bot.send_message(
                chat_id=user_data["uid"],
                text=f"📢 *Admin Broadcast*\n\n{message}",
                parse_mode="Markdown",
            )
            success_count += 1
        except Exception as e:
            error_count += 1
            log.warning("Failed to send broadcast to user %s: %s", user_data["uid"], e)

        # Rate limiting
        if success_count % 10 == 0:
            await asyncio.sleep(1)

    result_text = (
        f"✅ *Broadcast Completed*\n\n"
        f"📊 *Results:*\n"
        f"• Successfully sent: *{success_count}*\n"
        f"• Failed: *{error_count}*\n"
        f"• Total users: *{len(users)}*"
    )

    await context.bot.send_message(
        chat_id=chat.id, text=result_text, parse_mode="Markdown"
    )


async def admin_add_banana_info_handler(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    q = update.callback_query
    if not q:
        return
    await q.answer()
    if not is_admin(q.from_user.id):
        await q.answer("Unauthorized.", show_alert=True)
        return

    text = (
        "🍌 *Add Banana to User*\n\n"
        "Use the command:\n"
        "`/addbanana <user_id> <amount>`\n\n"
        "Example:\n"
        "`/addbanana 123456789 5000`\n\n"
        "This will instantly add the specified Banana to the user's balance."
    )
    kb = InlineKeyboardMarkup(
        [[InlineKeyboardButton("⬅️ Back", callback_data="admin_panel")]]
    )
    await q.edit_message_text(text=text, parse_mode="Markdown", reply_markup=kb)


async def admin_withdrawals_handler(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    q = update.callback_query
    if not q:
        return
    await q.answer()
    if not is_admin(q.from_user.id):
        await q.answer("Unauthorized.", show_alert=True)
        return

    pending = await db.get_pending_withdrawals(limit=1)
    kb_back = InlineKeyboardMarkup(
        [[InlineKeyboardButton("⬅️ Back To Admin", callback_data="admin_panel")]]
    )

    if not pending:
        await q.edit_message_text(
            "✅ No pending withdrawal requests.", reply_markup=kb_back
        )
        return

    w = pending[0]
    wid = int(w["id"])
    # Escape Markdown special characters in user data (not needed for backtick-wrapped values)
    full_name = _escape_md(str(w.get('full_name') or 'Unknown'))
    username = _escape_md(str(w.get('username') or '—'))
    source = _escape_md(str(w.get('source') or 'web'))
    # Wallet and TON amount are in backticks, no escape needed
    wallet = str(w.get('wallet') or '—')
    text = (
        "🔎 *Withdrawal Review*\n\n"
        f"• Request ID: `{wid}`\n"
        f"• User: {full_name} \(@{username}\)\n"
        f"• Source: {source}\n"
        f"• Coins: {float(w.get('coin_amount') or 0):.2f}\n"
        f"• TON: `{float(w.get('amount') or 0):.6f}`\n"
        f"• Wallet: `{wallet}`\n\n"
        "Choose an action:"
    )
    kb = InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("✅ Approve", callback_data=f"approve_w_{wid}"),
                InlineKeyboardButton("❌ Reject", callback_data=f"reject_w_{wid}"),
            ],
            [InlineKeyboardButton("⬅️ Back To Admin", callback_data="admin_panel")],
        ]
    )
    try:
        await q.edit_message_text(text=text, parse_mode="Markdown", reply_markup=kb)
    except Exception as exc:
        log.warning("admin_withdrawals edit failed: %s", exc)
        chat_id = update.effective_chat.id if update.effective_chat else q.from_user.id
        await context.bot.send_message(
            chat_id=chat_id, text=text, parse_mode="Markdown", reply_markup=kb
        )


async def approve_withdrawal_handler(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    q = update.callback_query
    if not q:
        return
    await q.answer()
    if not is_admin(q.from_user.id):
        await q.answer("Unauthorized.", show_alert=True)
        return

    wid = int(str(q.data).replace("approve_w_", ""))
    row = await db.approve_withdrawal(wid)
    if not row:
        await q.answer("Request not found or already processed.", show_alert=True)
        await admin_withdrawals_handler(update, context)
        return

    await q.answer(f"✅ Approved #{wid}", show_alert=True)

    uid = int(row.get("user_id") or 0)
    coin_amount = float(row.get("coin_amount") or 0)
    ton_amount = float(row.get("amount") or 0)
    wallet = str(row.get("wallet") or "—")

    # Notify the user
    if uid > 0:
        try:
            await context.bot.send_message(
                chat_id=uid,
                text=(
                    "✅ *Withdrawal Approved!*\n\n"
                    f"Great news — your withdrawal request has been approved and is being processed.\n\n"
                    f"💎 *Amount:* `{ton_amount:.6f} TON`\n"
                    f"👛 *Wallet:* `{wallet}`\n"
                    f"🔖 *Request ID:* #{wid}\n\n"
                    "Your TON will arrive shortly. Thank you for being part of MonkeyBananaX! 🐒🍌"
                ),
                parse_mode="Markdown",
            )
        except Exception:
            pass

    # Notify withdrawal log channel
    await notifier.notify_approved(
        context,
        request_id=wid,
        user_id=uid,
        coin_amount=coin_amount,
        ton_amount=ton_amount,
        wallet=wallet,
    )

    await admin_withdrawals_handler(update, context)


async def reject_withdrawal_handler(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    q = update.callback_query
    if not q:
        return
    await q.answer()
    if not is_admin(q.from_user.id):
        await q.answer("Unauthorized.", show_alert=True)
        return

    wid = int(str(q.data).replace("reject_w_", ""))
    row = await db.reject_withdrawal(wid)
    if not row:
        await q.answer("Request not found or already processed.", show_alert=True)
        await admin_withdrawals_handler(update, context)
        return

    src = str(row.get("source") or "tg")
    if src == "web":
        await db.refund_web_withdrawal(
            row.get("web_uid") or "", row.get("coin_amount") or 0
        )
    else:
        await db.refund_withdrawal(
            int(row.get("user_id") or 0), float(row.get("amount") or 0)
        )

    await q.answer(f"❌ Rejected #{wid}", show_alert=True)
    await admin_withdrawals_handler(update, context)


# ═══════════════════════════════════════════════════════════════════════════════
# Bonus Deposits Admin Panel
# ═══════════════════════════════════════════════════════════════════════════════


async def admin_bonus_deposits(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    q = update.callback_query
    if not q:
        return
    await q.answer()
    if not is_admin(q.from_user.id):
        await q.answer("Unauthorized.", show_alert=True)
        return

    try:
        stats = await db.get_bonus_deposit_stats()

        # Aktif kampanyayı çek
        with db._lock, closing(db._conn()) as c:
            active_campaign = c.execute(
                "SELECT * FROM bonus_campaigns WHERE status = 'active' AND end_time > ? ORDER BY created_at DESC LIMIT 1",
                (datetime.now().isoformat(),)
            ).fetchone()
            past_campaigns = c.execute(
                "SELECT multiplier, duration_hours, created_at FROM bonus_campaigns ORDER BY created_at DESC LIMIT 3"
            ).fetchall()

        # Aktif kampanya gösterimi
        if active_campaign:
            end_dt = datetime.fromisoformat(active_campaign['end_time'])
            remaining = end_dt - datetime.now()
            total_sec = max(0, int(remaining.total_seconds()))
            days_left = total_sec // 86400
            hours_left = (total_sec % 86400) // 3600
            mins_left = (total_sec % 3600) // 60
            if days_left > 0:
                time_left_str = f"{days_left}g {hours_left}s {mins_left}dk"
            elif hours_left > 0:
                time_left_str = f"{hours_left}s {mins_left}dk"
            else:
                time_left_str = f"{mins_left}dk"
            campaign_text = (
                f"🟢 *AKTİF KAMPANYA*\n"
                f"• Çarpan: *{active_campaign['multiplier']}x*\n"
                f"• Süre: {active_campaign['duration_hours']}s\n"
                f"• Kalan: {time_left_str}\n"
                f"• Bitiş: {end_dt.strftime('%d.%m %H:%M')}\n"
            )
        else:
            campaign_text = "🔴 *Aktif kampanya yok*\n"

        # Geçmiş kampanyalar
        past_text = ""
        if past_campaigns:
            past_text = "\n📋 *Son Kampanyalar*\n"
            for c2 in past_campaigns:
                dur = c2['duration_hours']
                if dur >= 24:
                    dur_str = f"{dur // 24}g" + (f" {dur % 24}s" if dur % 24 else "")
                else:
                    dur_str = f"{dur}s"
                past_text += f"• {c2['multiplier']}x — {dur_str}\n"

        text = (
            "💎 *Bonus Deposit Yönetimi*\n"
            "━━━━━━━━━━━━━━━━━━━━━━\n\n"
            + campaign_text
            + past_text
            + "\n━━━━━━━━━━━━━━━━━━━━━━\n\n"
            "📊 *İstatistikler*\n"
            f"• Toplam Deposit: {fmt_num(stats.get('total_count', 0))}\n"
            f"• Toplam Hacim: {fmt_num(int(stats.get('total_volume', 0)))} 🍌\n"
            f"• Bekleyen: {fmt_num(stats.get('pending_count', 0))}\n"
            f"• Onaylanan: {fmt_num(stats.get('approved_count', 0))}\n\n"
            "💡 *Bir işlem seç:*"
        )

        kb = InlineKeyboardMarkup([
            [InlineKeyboardButton("🚀 Set Bonus Rate", callback_data="admin_set_bonus_rate")],
            [InlineKeyboardButton("📊 İstatistikler", callback_data="admin_bonus_stats"),
             InlineKeyboardButton("📋 Kampanyalar", callback_data="admin_manage_campaigns")],
            [InlineKeyboardButton("🚫 Disable Bonus", callback_data="admin_bonus_disable_confirm")],
            [InlineKeyboardButton("⬅️ Admin'e Dön", callback_data="admin_panel")]
        ])

        await q.edit_message_text(text=text, parse_mode="Markdown", reply_markup=kb)

    except Exception as e:
        log.error("Bonus deposits error: %s", e)
        await q.answer("Failed to load bonus deposits", show_alert=True)


async def admin_bonus_stats(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Bonus İstatistikleri"""
    q = update.callback_query
    if not q:
        return
    await q.answer()
    if not is_admin(q.from_user.id):
        await q.answer("Unauthorized.", show_alert=True)
        return

    try:
        # Database'den istatistikleri çek
        with db._lock, closing(db._conn()) as c:
            # Aktif bonus kampanyası
            active_bonus = c.execute(
                "SELECT * FROM bonus_campaigns WHERE status = 'active' AND end_time > ? ORDER BY created_at DESC LIMIT 1",
                (datetime.now().isoformat(),)
            ).fetchone()

            # Toplam bonus depositleri
            total_deposits = c.execute(
                "SELECT COUNT(*) as count, COALESCE(SUM(total_banana), 0) as total FROM bonus_deposits"
            ).fetchone()

            # Pending depositler
            pending_deposits = c.execute(
                "SELECT COUNT(*) as count, COALESCE(SUM(total_banana), 0) as total FROM bonus_deposits WHERE status = 'pending'"
            ).fetchone()

            # Approved depositler
            approved_deposits = c.execute(
                "SELECT COUNT(*) as count, COALESCE(SUM(total_banana), 0) as total FROM bonus_deposits WHERE status = 'approved'"
            ).fetchone()

            # Son 7 günün bonusleri
            recent_deposits = c.execute(
                "SELECT COUNT(*) as count, COALESCE(SUM(total_banana), 0) as total FROM bonus_deposits WHERE created_at > datetime('now', '-7 days')"
            ).fetchone()

        # İstatistik metni
        text = (
            "📊 *BONUS STATISTICS*\n\n"
            "━━━━━━━━━━━━━━━━━━━━━━\n\n"
            "🎯 *ACTIVE CAMPAIGN*\n"
        )

        if active_bonus:
            end_time = datetime.fromisoformat(active_bonus['end_time'])
            remaining = end_time - datetime.now()
            text += (
                f"• Multiplier: {active_bonus['multiplier']}x\n"
                f"• Duration: {active_bonus['duration_hours']}h\n"
                f"• Time Left: {remaining.days}d {remaining.seconds//3600}h\n"
                f"• Status: ✅ Active\n\n"
            )
        else:
            text += "• Status: ❌ No active campaign\n\n"

        text += (
            "📈 *DEPOSIT STATISTICS*\n"
            f"• Total Deposits: {fmt_num(total_deposits['count'])}\n"
            f"• Total Banana: {fmt_num(int(total_deposits['total']))}\n"
            f"• Pending: {fmt_num(pending_deposits['count'])} ({fmt_num(int(pending_deposits['total']))} 🍌)\n"
            f"• Approved: {fmt_num(approved_deposits['count'])} ({fmt_num(int(approved_deposits['total']))} 🍌)\n\n"
        )

        text += (
            "🕒 *RECENT ACTIVITY*\n"
            f"• Last 7 Days: {fmt_num(recent_deposits['count'])} deposits\n"
            f"• Volume: {fmt_num(int(recent_deposits['total']))} 🍌\n\n"

            "📊 *BONUS MULTIPLIERS*\n"
            "• 1.5x - Light Bonus\n"
            "• 2.0x - Standard Bonus\n"
            "• 3.0x - Mega Bonus\n"
            "• 5.0x - Ultra Bonus\n\n"
            "━━━━━━━━━━━━━━━━━━━━━━\n\n"
            "💡 *Last updated:* " + datetime.now().strftime("%Y-%m-%d %H:%M")
        )

        kb = InlineKeyboardMarkup([
            [InlineKeyboardButton("🔄 Refresh", callback_data="admin_bonus_stats")],
            [InlineKeyboardButton("⬅️ Back", callback_data="admin_bonus_deposits")]
        ])

        await q.edit_message_text(text=text, parse_mode="Markdown", reply_markup=kb)

    except Exception as e:
        log.error("Bonus stats error: %s", e)
        await q.answer("Failed to load statistics", show_alert=True)


async def admin_set_bonus_rate(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Bonus Oranı Seçimi - Hızlı butonlar veya chat girişi"""
    q = update.callback_query
    if not q:
        return
    await q.answer()
    if not is_admin(q.from_user.id):
        await q.answer("Unauthorized.", show_alert=True)
        return

    # Önceki state'i temizle
    if context.user_data:
        for k in [
            'awaiting_bonus_multiplier',
            'awaiting_bonus_hours',
            'awaiting_bonus_days',
            'awaiting_bonus_confirmation',
            'bonus_multiplier',
            'bonus_hours',
        ]:
            context.user_data.pop(k, None)

    text = (
        "🚀 *SET BONUS RATE*\n\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n\n"
        "💎 *Çarpan Seç:*\n\n"
        "Aşağıdaki butonlardan birini seç\n"
        "veya chat'e kendin yaz (örn: 1.75)\n\n"
        "━━━━━━━━━━━━━━━━━━━━━━"
    )

    kb = InlineKeyboardMarkup([
        [
            InlineKeyboardButton("1.5x", callback_data="admin_bonus_mult_1.5"),
            InlineKeyboardButton("2x", callback_data="admin_bonus_mult_2.0"),
            InlineKeyboardButton("3x", callback_data="admin_bonus_mult_3.0"),
        ],
        [
            InlineKeyboardButton("5x", callback_data="admin_bonus_mult_5.0"),
            InlineKeyboardButton("10x", callback_data="admin_bonus_mult_10.0"),
            InlineKeyboardButton("✏️ Özel gir", callback_data="admin_bonus_mult_custom"),
        ],
        [InlineKeyboardButton("⬅️ Geri", callback_data="admin_bonus_deposits")]
    ])

    await q.edit_message_text(text=text, parse_mode="Markdown", reply_markup=kb)


async def handle_bonus_chat_input(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Chat input handler for bonus setup"""
    if not update.message or not update.message.text:
        return

    from_user = update.message.from_user
    if not from_user:
        return
    user_id = from_user.id
    text = update.message.text.strip()

    if not is_admin(user_id):
        return

    ud = dict(context.user_data) if context.user_data is not None else {}

    # 1) Özel çarpan girişi bekleniyor
    if ud.get('awaiting_bonus_multiplier'):
        try:
            multiplier = float(text.replace('x', '').replace(',', '.'))
            if multiplier < 1.0 or multiplier > 20.0:
                await update.message.reply_text("❌ Çarpan 1.0 ile 20.0 arasında olmalı")
                return

            if context.user_data is not None:
                context.user_data['bonus_multiplier'] = multiplier
                context.user_data['awaiting_bonus_multiplier'] = False

            await _ask_duration(update, multiplier)

        except ValueError:
            await update.message.reply_text("❌ Geçersiz çarpan. Örnek: 1.5, 2.0, 3.0")

    # 2) Süre: kaç saat girişi bekleniyor
    elif ud.get('awaiting_bonus_hours'):
        try:
            hours = int(text)
            if hours < 1 or hours > 8760:
                await update.message.reply_text("❌ Saat 1 ile 8760 (1 yıl) arasında olmalı")
                return

            multiplier = ud.get('bonus_multiplier', 2.0)
            if context.user_data is not None:
                context.user_data['bonus_hours'] = hours
                context.user_data['awaiting_bonus_hours'] = False

            await _send_bonus_confirmation(update, multiplier, hours)

        except ValueError:
            await update.message.reply_text("❌ Geçersiz saat. Örnek: 6, 24, 72")

    # 3) Süre: kaç gün girişi bekleniyor
    elif ud.get('awaiting_bonus_days'):
        try:
            days = int(text)
            if days < 1 or days > 365:
                await update.message.reply_text("❌ Gün 1 ile 365 arasında olmalı")
                return

            hours = days * 24
            multiplier = ud.get('bonus_multiplier', 2.0)
            if context.user_data is not None:
                context.user_data['bonus_hours'] = hours
                context.user_data['awaiting_bonus_days'] = False

            await _send_bonus_confirmation(update, multiplier, hours)

        except ValueError:
            await update.message.reply_text("❌ Geçersiz gün. Örnek: 1, 7, 30")

    # 4) Onay bekleniyor
    elif ud.get('awaiting_bonus_confirmation'):
        if text.lower() in ['yes', 'y', 'evet', 'e']:
            multiplier = ud.get('bonus_multiplier', 2.0)
            hours = ud.get('bonus_hours', 24)

            await activate_bonus_from_chat(update, context, multiplier, hours)

            if context.user_data is not None:
                for key in ['bonus_multiplier', 'bonus_hours', 'awaiting_bonus_confirmation']:
                    context.user_data.pop(key, None)

        elif text.lower() in ['no', 'n', 'hayır', 'h', 'iptal']:
            await update.message.reply_text("❌ *Bonus aktivasyonu iptal edildi*", parse_mode="Markdown")
            if context.user_data is not None:
                for key in ['bonus_multiplier', 'bonus_hours', 'awaiting_bonus_confirmation']:
                    context.user_data.pop(key, None)
        else:
            await update.message.reply_text("❌ Lütfen 'evet' veya 'hayır' yaz")


async def _ask_duration(update, multiplier: float) -> None:
    """Süre seçim ekranını chat'e gönder (Saat veya Gün butonu)"""
    from telegram import InlineKeyboardButton, InlineKeyboardMarkup
    kb = InlineKeyboardMarkup([
        [
            InlineKeyboardButton(f"⏰ Saat gir", callback_data=f"admin_dur_mode_h_{multiplier}"),
            InlineKeyboardButton(f"📅 Gün gir", callback_data=f"admin_dur_mode_d_{multiplier}"),
        ],
        [
            InlineKeyboardButton("1 Gün", callback_data=f"admin_dur_quick_{multiplier}_24"),
            InlineKeyboardButton("7 Gün", callback_data=f"admin_dur_quick_{multiplier}_168"),
            InlineKeyboardButton("30 Gün", callback_data=f"admin_dur_quick_{multiplier}_720"),
        ],
    ])
    await update.message.reply_text(
        f"✅ *Çarpan: {multiplier}x*\n\n"
        "⏰ *Süre seç veya hızlı buton kullan:*\n"
        "• Saat moduna geç → kaç saat yazarsın\n"
        "• Gün moduna geç → kaç gün yazarsın\n"
        "• Ya da aşağıdaki hızlı seçeneklerden birini tıkla",
        parse_mode="Markdown",
        reply_markup=kb,
    )


async def _send_bonus_confirmation(update, multiplier: float, hours: int) -> None:
    """Onay mesajını gönder"""
    end_time = datetime.now() + timedelta(hours=hours)
    days = hours // 24
    rem_hours = hours % 24
    dur_str = (f"{days}g " if days else "") + (f"{rem_hours}s" if rem_hours else "")
    bonus_pct = int((multiplier - 1) * 100)

    from telegram import InlineKeyboardButton, InlineKeyboardMarkup
    kb = InlineKeyboardMarkup([
        [
            InlineKeyboardButton("✅ Evet, Aktive Et", callback_data="admin_bonus_confirm_activate"),
            InlineKeyboardButton("❌ İptal", callback_data="admin_bonus_deposits"),
        ]
    ])
    await update.message.reply_text(
        f"🎉 *BONUS ONAY*\n\n"
        f"━━━━━━━━━━━━━━━━━━━━━━\n\n"
        f"🎯 Çarpan: *{multiplier}x* (+{bonus_pct}%)\n"
        f"⏰ Süre: *{dur_str.strip()}* ({hours} saat)\n"
        f"📅 Bitiş: *{end_time.strftime('%d.%m.%Y %H:%M')}*\n\n"
        f"❓ Bu bonusu aktive etmek istiyor musun?",
        parse_mode="Markdown",
        reply_markup=kb,
    )
    from telegram.ext import ContextTypes  # noqa


async def activate_bonus_from_chat(update: Update, context: ContextTypes.DEFAULT_TYPE, multiplier: float, hours: int) -> None:
    """Bonus aktivasyon (chat'ten) - database'e kaydeder ve kullanıcıları bildirir"""
    msg = update.message
    if not msg:
        return
    try:
        end_time = datetime.now() + timedelta(hours=hours)
        bonus_pct = int((multiplier - 1) * 100)
        days = hours // 24
        rem_h = hours % 24
        dur_str = (f"{days}g " if days else "") + (f"{rem_h}s" if rem_h else "")

        _from = msg.from_user
        _admin_id = _from.id if _from else 0
        log.info("Bonus campaign activated from chat: %sx for %sh by admin %s", multiplier, hours, _admin_id)

        # Database'e kaydet
        try:
            with db._lock, closing(db._conn()) as c:
                c.execute("UPDATE bonus_campaigns SET status = 'inactive' WHERE status = 'active'")
                c.execute(
                    "INSERT INTO bonus_campaigns (multiplier, duration_hours, end_time, status, created_at, activated_by, activated_at) "
                    "VALUES (?, ?, ?, 'active', ?, ?, ?)",
                    (multiplier, hours, end_time.isoformat(),
                     datetime.now().isoformat(), str(_admin_id), datetime.now().isoformat())
                )
                c.commit()
        except Exception as db_error:
            log.error("Failed to save bonus to database: %s", db_error)

        notification_text = (
            f"🎉 *{multiplier}x BONUS AKTİF!*\n\n"
            f"🎁 Tüm deposit işlemlerine {multiplier}x bonus!\n"
            f"🚀 Sınırlı süre!\n\n"
            f"⏰ *Bitiş:* {end_time.strftime('%d.%m %H:%M')}\n"
            f"💰 Hemen deposit yap ve ekstra Banana kazan!\n\n"
            "_Deposit butonuna bas ve bonusunu al!_"
        )

        notified_count = 0
        try:
            all_users = await db.get_all_users()
            for u in all_users:
                try:
                    uid = u.get('uid')
                    if uid:
                        await context.bot.send_message(chat_id=uid, text=notification_text, parse_mode="Markdown")
                        notified_count += 1
                except Exception:
                    pass
        except Exception as exc:
            log.warning("Broadcast error: %s", exc)

        await msg.reply_text(
            f"✅ *{multiplier}x BONUS AKTİVE EDİLDİ!*\n\n"
            f"━━━━━━━━━━━━━━━━━━━━━━\n\n"
            f"🎯 Çarpan: *{multiplier}x* (+{bonus_pct}%)\n"
            f"⏰ Süre: *{dur_str.strip()}* ({hours} saat)\n"
            f"📅 Bitiş: *{end_time.strftime('%d.%m.%Y %H:%M')}*\n\n"
            f"📱 Bildirim: {notified_count} kullanıcı\n\n"
            "✨ *Bonus şimdi canlı! Frontend otomatik güncellenir.*",
            parse_mode="Markdown"
        )

    except Exception as e:
        log.error("Bonus activation error: %s", e)
        await msg.reply_text("❌ Bonus aktive edilemedi", parse_mode="Markdown")


async def admin_bonus_multiplier_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Bonus Çarpanı Seçimi (Buton veya özel giriş)"""
    q = update.callback_query
    if not q:
        return
    await q.answer()
    if not is_admin(q.from_user.id):
        await q.answer("Unauthorized.", show_alert=True)
        return

    data = str(q.data or "")

    # Özel giriş modu
    if data == "admin_bonus_mult_custom":
        if context.user_data is not None:
            context.user_data['awaiting_bonus_multiplier'] = True
        await q.edit_message_text(
            "✏️ *Özel Çarpan Girişi*\n\n"
            "Chat'e çarpanı yaz:\n"
            "Örnek: 1.75, 2.5, 4.0\n\n"
            "_(1.0 ile 20.0 arasında)_",
            parse_mode="Markdown",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("⬅️ Geri", callback_data="admin_set_bonus_rate")]
            ])
        )
        return

    # Buton seçimi: admin_bonus_mult_2.0
    try:
        mult_str = data.split("admin_bonus_mult_")[-1]
        multiplier = float(mult_str)
    except (ValueError, IndexError):
        await q.answer("Geçersiz çarpan", show_alert=True)
        return

    if context.user_data is not None:
        context.user_data['bonus_multiplier'] = multiplier

    bonus_pct = int((multiplier - 1) * 100)
    text = (
        f"🎯 *Çarpan: {multiplier}x* (+{bonus_pct}%)\n\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n\n"
        "⏰ *Süre seç:*\n\n"
        "Hızlı seçeneklerden birini tıkla\n"
        "veya Saat/Gün girişi için ilgili butonu kullan:"
    )

    m = multiplier
    kb = InlineKeyboardMarkup([
        [
            InlineKeyboardButton("2 Saat", callback_data=f"admin_dur_quick_{m}_2"),
            InlineKeyboardButton("6 Saat", callback_data=f"admin_dur_quick_{m}_6"),
            InlineKeyboardButton("12 Saat", callback_data=f"admin_dur_quick_{m}_12"),
        ],
        [
            InlineKeyboardButton("1 Gün", callback_data=f"admin_dur_quick_{m}_24"),
            InlineKeyboardButton("3 Gün", callback_data=f"admin_dur_quick_{m}_72"),
            InlineKeyboardButton("7 Gün", callback_data=f"admin_dur_quick_{m}_168"),
        ],
        [
            InlineKeyboardButton("30 Gün", callback_data=f"admin_dur_quick_{m}_720"),
            InlineKeyboardButton("✏️ Saat gir", callback_data=f"admin_dur_mode_h_{m}"),
            InlineKeyboardButton("📅 Gün gir", callback_data=f"admin_dur_mode_d_{m}"),
        ],
        [InlineKeyboardButton("⬅️ Geri", callback_data="admin_set_bonus_rate")]
    ])

    await q.edit_message_text(text=text, parse_mode="Markdown", reply_markup=kb)


async def admin_dur_mode_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Saat veya Gün mod seçimi: admin_dur_mode_h_2.0 / admin_dur_mode_d_2.0"""
    q = update.callback_query
    if not q:
        return
    await q.answer()
    if not is_admin(q.from_user.id):
        await q.answer("Unauthorized.", show_alert=True)
        return

    data = str(q.data or "")
    # format: admin_dur_mode_h_2.0  veya admin_dur_mode_d_2.0
    try:
        parts = data.split("_")
        mode = parts[3]  # 'h' veya 'd'
        mult_str = parts[4]
        multiplier = float(mult_str)
    except (ValueError, IndexError):
        await q.answer("Geçersiz veri", show_alert=True)
        return

    if context.user_data is not None:
        context.user_data['bonus_multiplier'] = multiplier
        if mode == 'h':
            context.user_data['awaiting_bonus_hours'] = True
            context.user_data.pop('awaiting_bonus_days', None)
        else:
            context.user_data['awaiting_bonus_days'] = True
            context.user_data.pop('awaiting_bonus_hours', None)

    unit = "saat" if mode == 'h' else "gün"
    hint = "Örnek: 6, 12, 24, 48" if mode == 'h' else "Örnek: 1, 7, 30"
    await q.edit_message_text(
        f"✏️ *{multiplier}x Bonus - Süre Girişi ({unit})*\n\n"
        f"Chat'e kaç {unit} olacağını yaz:\n{hint}\n\n"
        f"_(Saate çevrilerek hesaplanır: 1 gün = 24 saat)_",
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("⬅️ Geri", callback_data=f"admin_bonus_mult_{multiplier}")]
        ])
    )


async def admin_dur_quick_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Hızlı süre butonu: admin_dur_quick_2.0_24"""
    q = update.callback_query
    if not q:
        return
    await q.answer()
    if not is_admin(q.from_user.id):
        await q.answer("Unauthorized.", show_alert=True)
        return

    data = str(q.data or "")
    # format: admin_dur_quick_2.0_24
    try:
        # "admin_dur_quick_" kısmını çıkar, geriye "2.0_24" kalır
        suffix = data[len("admin_dur_quick_"):]
        last_underscore = suffix.rfind("_")
        mult_str = suffix[:last_underscore]
        hours_str = suffix[last_underscore + 1:]
        multiplier = float(mult_str)
        hours = int(hours_str)
    except (ValueError, IndexError):
        await q.answer("Geçersiz veri", show_alert=True)
        return

    if context.user_data is not None:
        context.user_data['bonus_multiplier'] = multiplier
        context.user_data['bonus_hours'] = hours

    end_time = datetime.now() + timedelta(hours=hours)
    days = hours // 24
    rem_h = hours % 24
    dur_str = (f"{days}g " if days else "") + (f"{rem_h}s" if rem_h else "")
    bonus_pct = int((multiplier - 1) * 100)

    text = (
        f"🎉 *BONUS ONAY*\n\n"
        f"━━━━━━━━━━━━━━━━━━━━━━\n\n"
        f"🎯 Çarpan: *{multiplier}x* (+{bonus_pct}%)\n"
        f"⏰ Süre: *{dur_str.strip()}* ({hours} saat)\n"
        f"📅 Bitiş: *{end_time.strftime('%d.%m.%Y %H:%M')}*\n\n"
        f"❓ Bu bonusu aktive etmek istiyor musun?"
    )

    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("✅ Evet, Aktive Et", callback_data="admin_bonus_activate")],
        [InlineKeyboardButton("❌ İptal", callback_data="admin_bonus_deposits")]
    ])

    await q.edit_message_text(text=text, parse_mode="Markdown", reply_markup=kb)


async def admin_bonus_confirm_activate_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Chat'ten gelen onay butonuyla aktivasyon"""
    q = update.callback_query
    if not q:
        return
    await q.answer()
    if not is_admin(q.from_user.id):
        await q.answer("Unauthorized.", show_alert=True)
        return

    multiplier = (context.user_data or {}).get('bonus_multiplier', 2.0)
    hours = (context.user_data or {}).get('bonus_hours', 24)

    await _activate_bonus_inline(q, context, multiplier, hours)


async def _activate_bonus_inline(q, context, multiplier: float, hours: int) -> None:
    """Inline bonus aktivasyon - gerçekten database'e kaydeder ve yayın yapar"""
    end_time = datetime.now() + timedelta(hours=hours)
    bonus_pct = int((multiplier - 1) * 100)
    days = hours // 24
    rem_h = hours % 24
    dur_str = (f"{days}g " if days else "") + (f"{rem_h}s" if rem_h else "")

    # Database'e kaydet
    try:
        with db._lock, closing(db._conn()) as c:
            c.execute("UPDATE bonus_campaigns SET status = 'inactive' WHERE status = 'active'")
            c.execute(
                "INSERT INTO bonus_campaigns (multiplier, duration_hours, end_time, status, created_at, activated_by, activated_at) "
                "VALUES (?, ?, ?, 'active', ?, ?, ?)",
                (multiplier, hours, end_time.isoformat(),
                 datetime.now().isoformat(), str(q.from_user.id), datetime.now().isoformat())
            )
            c.commit()
        log.info("Bonus campaign saved to DB: %sx for %sh by admin %s", multiplier, hours, q.from_user.id)
    except Exception as db_err:
        log.error("Failed to save bonus campaign: %s", db_err)

    # Tüm aktif kullanıcılara bildirim
    notified = 0
    try:
        all_users = await db.get_all_users()
        notification_text = (
            f"🎉 *{multiplier}x BONUS AKTİF!*\n\n"
            f"🎁 Tüm deposit işlemlerine {multiplier}x bonus!\n"
            f"🚀 Sınırlı süre!\n\n"
            f"⏰ *Bitiş:* {end_time.strftime('%d.%m %H:%M')}\n"
            f"💰 Hemen deposit yap ve ekstra Banana kazan!\n\n"
            "_Deposit butonuna bas ve bonusunu al!_"
        )
        for u in all_users:
            try:
                uid = u.get('uid')
                if uid:
                    await q.bot.send_message(chat_id=uid, text=notification_text, parse_mode="Markdown")
                    notified += 1
            except Exception:
                pass
    except Exception as exc:
        log.warning("Broadcast error: %s", exc)

    text = (
        f"✅ *{multiplier}x BONUS AKTİVE EDİLDİ!*\n\n"
        f"━━━━━━━━━━━━━━━━━━━━━━\n\n"
        f"🎯 Çarpan: *{multiplier}x* (+{bonus_pct}%)\n"
        f"⏰ Süre: *{dur_str.strip()}* ({hours} saat)\n"
        f"📅 Bitiş: *{end_time.strftime('%d.%m.%Y %H:%M')}*\n\n"
        f"📱 Bildirim: {notified} kullanıcı\n\n"
        "✨ *Bonus şimdi canlı! Frontend otomatik güncellenir.*"
    )

    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("📊 İstatistikler", callback_data="admin_bonus_stats")],
        [InlineKeyboardButton("⬅️ Geri", callback_data="admin_bonus_deposits")]
    ])

    await q.edit_message_text(text=text, parse_mode="Markdown", reply_markup=kb)

    if context.user_data:
        for k in ['bonus_multiplier', 'bonus_hours', 'awaiting_bonus_confirmation']:
            context.user_data.pop(k, None)


async def admin_bonus_duration_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Eski süre handler'ı - geriye dönük uyumluluk için"""
    q = update.callback_query
    if not q:
        return
    await q.answer()
    if not is_admin(q.from_user.id):
        await q.answer("Unauthorized.", show_alert=True)
        return

    data = str(q.data or "")
    # format: admin_bonus_duration_24
    try:
        hours = int(data.split("_")[-1])
    except (ValueError, IndexError):
        await q.answer("Geçersiz süre", show_alert=True)
        return

    multiplier = (context.user_data or {}).get('bonus_multiplier', 2.0)
    if context.user_data:
        context.user_data['bonus_hours'] = hours

    end_time = datetime.now() + timedelta(hours=hours)
    days = hours // 24
    rem_h = hours % 24
    dur_str = (f"{days}g " if days else "") + (f"{rem_h}s" if rem_h else "")
    bonus_pct = int((multiplier - 1) * 100)

    text = (
        f"🎉 *BONUS ONAY*\n\n"
        f"━━━━━━━━━━━━━━━━━━━━━━\n\n"
        f"🎯 Çarpan: *{multiplier}x* (+{bonus_pct}%)\n"
        f"⏰ Süre: *{dur_str.strip()}* ({hours} saat)\n"
        f"📅 Bitiş: *{end_time.strftime('%d.%m.%Y %H:%M')}*\n\n"
        f"❓ Bu bonusu aktive etmek istiyor musun?"
    )

    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("✅ Evet, Aktive Et", callback_data="admin_bonus_activate")],
        [InlineKeyboardButton("❌ İptal", callback_data="admin_bonus_deposits")]
    ])

    await q.edit_message_text(text=text, parse_mode="Markdown", reply_markup=kb)


async def admin_manage_campaigns(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Kampanya Yönetimi"""
    q = update.callback_query
    if not q:
        return
    await q.answer()
    if not is_admin(q.from_user.id):
        await q.answer("Unauthorized.", show_alert=True)
        return

    try:
        # Database'den kampanyaları çek
        with db._lock, closing(db._conn()) as c:
            # Aktif kampanya
            active_campaign = c.execute(
                "SELECT * FROM bonus_campaigns WHERE status = 'active' AND end_time > ? ORDER BY created_at DESC LIMIT 1",
                (datetime.now().isoformat(),)
            ).fetchone()

            # Geçmiş kampanyalar
            past_campaigns = c.execute(
                "SELECT * FROM bonus_campaigns WHERE status = 'inactive' OR end_time <= ? ORDER BY created_at DESC LIMIT 5",
                (datetime.now().isoformat(),)
            ).fetchall()

        text = (
            "📱 *MANAGE CAMPAIGNS*\n\n"
            "━━━━━━━━━━━━━━━━━━━━━━\n\n"
        )

        if active_campaign:
            end_time = datetime.fromisoformat(active_campaign['end_time'])
            remaining = end_time - datetime.now()
            text += (
                f"🟢 *ACTIVE CAMPAIGN*\n"
                f"• Multiplier: {active_campaign['multiplier']}x\n"
                f"• Duration: {active_campaign['duration_hours']}h\n"
                f"• Time Left: {remaining.days}d {remaining.seconds//3600}h\n"
                f"• Status: ✅ Active\n\n"
            )
        else:
            text += "🔴 *NO ACTIVE CAMPAIGN*\n\n"

        if past_campaigns:
            text += "📋 *RECENT CAMPAIGNS*\n"
            for campaign in past_campaigns:
                text += f"• {campaign['multiplier']}x for {campaign['duration_hours']}h\n"
            text += "\n"

        text += (
            "━━━━━━━━━━━━━━━━━━━━━━\n\n"
            "💡 *Manage your bonus campaigns here*"
        )

        kb = InlineKeyboardMarkup([
            [InlineKeyboardButton("🔄 Refresh", callback_data="admin_manage_campaigns")],
            [InlineKeyboardButton("⬅️ Back", callback_data="admin_bonus_deposits")]
        ])

        await q.edit_message_text(text=text, parse_mode="Markdown", reply_markup=kb)

    except Exception as e:
        log.error("Campaign management error: %s", e)
        await q.answer("Failed to load campaigns", show_alert=True)


async def admin_bonus_activate_handler(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    """admin_bonus_activate callback - context'ten çarpan+saat okuyup aktive eder"""
    q = update.callback_query
    if not q:
        return
    await q.answer()
    if not is_admin(q.from_user.id):
        await q.answer("Unauthorized.", show_alert=True)
        return

    multiplier = (context.user_data or {}).get('bonus_multiplier', 2.0)
    hours = (context.user_data or {}).get('bonus_hours', 24)

    if not multiplier or not hours:
        await q.answer("Çarpan veya süre eksik, lütfen tekrar başlat.", show_alert=True)
        return

    await _activate_bonus_inline(q, context, multiplier, hours)


async def admin_bonus_disable_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Bonus Aktivasyonu"""
    q = update.callback_query
    if not q:
        return
    await q.answer()
    if not is_admin(q.from_user.id):
        await q.answer("Unauthorized.", show_alert=True)
        return

    data = str(q.data or "")

    try:
        multiplier = (context.user_data or {}).get('bonus_multiplier', 2.0)
        hours = (context.user_data or {}).get('bonus_hours', 24)

        # Bonus kampanyasını başlat
        end_time = datetime.now() + timedelta(hours=hours)
        bonus_percentage = int((multiplier - 1) * 100)

        # Log'a kaydet
        log.info(f"Bonus campaign activated: {multiplier}x for {hours}h by admin {q.from_user.id}")

        # Mevcut aktif bonus'ları deaktive et ve yeni kampanya ekle
        try:
            with db._lock, closing(db._conn()) as c:
                c.execute("UPDATE bonus_campaigns SET status = 'inactive' WHERE status = 'active'")
                c.execute(
                    "INSERT INTO bonus_campaigns (multiplier, duration_hours, end_time, status, created_at, activated_by, activated_at) VALUES (?, ?, ?, 'active', ?, ?, ?)",
                    (multiplier, hours, end_time.isoformat(), datetime.now().isoformat(), str(q.from_user.id), datetime.now().isoformat())
                )
                c.commit()
            log.info("Bonus campaign saved to database")
        except Exception as db_error:
            log.error(f"Failed to save bonus to database: {db_error}")

        # Kullanıcı bildirim mesajı
        notification_text = (
            f"🎉 *{multiplier}x BONUS ACTIVATED! 🎉*\n\n"
            f"🎁 *Get {multiplier}x BONUS on deposits!*\n"
            f"🚀 Limited time only!\n\n"
            f"⏰ *Ends:* {end_time.strftime('%d %b %H:%M')}\n"
            f"💰 Deposit now and get extra Banana!\n\n"
            "_Tap deposit button to claim your bonus!_"
        )

        # Gerçek kullanıcıları bildir
        notified_count = 0
        try:
            all_users = await db.get_all_users()
            for user_data in all_users:
                try:
                    user_id = user_data.get('uid')
                    if user_id:
                        await context.bot.send_message(
                            chat_id=user_id,
                            text=notification_text,
                            parse_mode="Markdown"
                        )
                        notified_count += 1
                except Exception as user_error:
                    log.warning(f"Failed to notify user {user_data.get('uid')}: {user_error}")
        except Exception as db_error:
            log.error(f"Failed to get users for notification: {db_error}")

        # Basit onay mesajı
        text = (
            f"✅ *{multiplier}x BONUS ACTIVATED!*\n\n"
            "━━━━━━━━━━━━━━━━━━━━━━\n\n"
            f"🎯 *Multiplier:* {multiplier}x\n"
            f"🎁 *Bonus Rate:* +{bonus_percentage}%\n"
            f"⏰ *Duration:* {hours} hours\n"
            f"📅 *Ends:* {end_time.strftime('%d %b %Y %H:%M')}\n\n"
            f"📱 *Notified:* {notified_count} users\n\n"
            "✨ *Bonus is now live!*"
        )

        kb = InlineKeyboardMarkup([
            [InlineKeyboardButton("⬅️ Back", callback_data="admin_bonus_deposits")]
        ])

        await q.edit_message_text(text=text, parse_mode="Markdown", reply_markup=kb)

        # Context'i temizle
        if context.user_data:
            context.user_data.pop('bonus_multiplier', None)
            context.user_data.pop('bonus_hours', None)

    except (ValueError, IndexError) as e:
        log.error("Bonus activation error: %s", e)
        await q.answer("Failed to activate bonus", show_alert=True)


async def admin_bonus_disable_confirm_handler(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    q = update.callback_query
    if not q:
        return
    await q.answer()
    if not is_admin(q.from_user.id):
        await q.answer("Unauthorized.", show_alert=True)
        return

    try:
        # Bonus sistemini devre dışı bırak
        log.info(f"Bonus system disabled by admin {q.from_user.id}")

        # Database'de aktif bonus'ları deaktive et
        try:
            with db._lock, closing(db._conn()) as c:
                c.execute("UPDATE bonus_campaigns SET status = 'inactive' WHERE status = 'active'")
                c.commit()
            log.info("All active bonus campaigns deactivated in database")
        except Exception as db_error:
            log.error(f"Failed to deactivate bonus campaigns: {db_error}")

        text = (
            f"🚫 *Bonus System Disabled*\n\n"
            "━━━━━━━━━━━━━━━━━━━━━━\n\n"
            f"👤 *Disabled by:* Admin {q.from_user.first_name or q.from_user.id}\n"
            f"📅 *Time:* {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n\n"
            "📢 *Effects:*\n"
            "• Bonus cards hidden from all users\n"
            "• Normal deposit rates restored\n"
            "• Countdown timers removed\n\n"
            "✨ *Users will see standard deposit interface*"
        )

        kb = InlineKeyboardMarkup([
            [InlineKeyboardButton("⬅️ Back", callback_data="admin_bonus_deposits")]
        ])

        await q.edit_message_text(text=text, parse_mode="Markdown", reply_markup=kb)

    except Exception as e:
        log.error("Bonus disable error: %s", e)
        await q.answer("Failed to disable bonus", show_alert=True)


async def admin_test_frontend_handler(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    q = update.callback_query
    if not q:
        return
    await q.answer()
    if not is_admin(q.from_user.id):
        await q.answer("Unauthorized.", show_alert=True)
        return

    try:
        live_data = db.get_bonus_status() or {}
    except Exception as exc:
        log.error("Failed to fetch live bonus status: %s", exc)
        await q.answer("Failed to fetch live bonus data.", show_alert=True)
        return

    active = bool(live_data.get("active", False))
    try:
        multiplier = max(1.0, float(live_data.get("multiplier", 1.0) or 1.0))
    except (TypeError, ValueError):
        multiplier = 1.0

    end_raw = live_data.get("end_time")
    end_dt: Optional[datetime] = None
    if end_raw:
        try:
            end_dt = datetime.fromisoformat(str(end_raw))
        except Exception:
            end_dt = None

    if active and multiplier > 1:
        title = f"LIMITED TIME {multiplier:g}x BONUS!"
        description = (
            f"Get <strong style='color:#00F27A'>{multiplier:g}x BONUS</strong> "
            "on deposits over 1 TON! 🎁"
        )
        if end_dt:
            remaining_sec = max(0, int((end_dt - datetime.now()).total_seconds()))
            rem_h = remaining_sec // 3600
            rem_m = (remaining_sec % 3600) // 60
            note = f"*Time left: {rem_h}h {rem_m}m | Admin approval required*"
            ends_line = end_dt.strftime("%Y-%m-%d %H:%M:%S")
        else:
            note = "*Admin approval required*"
            ends_line = "unknown"
        status_line = "ACTIVE"
    else:
        title = "No active bonus campaign"
        description = "Bonus card stays hidden until an active campaign exists."
        note = "*Activate a campaign from Set Bonus Rate*"
        ends_line = "-"
        status_line = "INACTIVE"

    text = (
        "🧪 *Frontend Live Preview (Real API Data)*\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n\n"
        "📡 *Source:* `/api/bonus-status` (database)\n"
        f"🔹 *Status:* {status_line}\n"
        f"🔹 *Multiplier:* {multiplier:g}x\n"
        f"🔹 *Ends at:* {ends_line}\n\n"
        "📱 *What users should see now:*\n"
        f"🎉 {title}\n"
        f"🎁 {description}\n"
        f"📝 {note}\n\n"
        "✅ *No test/mock bonus data is used in this preview.*"
    )

    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("⬅️ Back", callback_data="admin_bonus_deposits")]
    ])

    await q.edit_message_text(text=text, parse_mode="Markdown", reply_markup=kb)


async def admin_notify_bonus_handler(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    q = update.callback_query
    if not q:
        return
    await q.answer()
    if not is_admin(q.from_user.id):
        await q.answer("Unauthorized.", show_alert=True)
        return

    text = (
        "📢 *Notify Users About Bonus*\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n\n"
        "🎯 *Select Duration for Bonus Campaign:*\n\n"
        "This will send a notification to all active users!\n"
        "Users will see the bonus popup when they open the app.\n\n"
        "⏰ *Duration Options:*\n"
        "• 24 hours - Quick promotion\n"
        "• 7 days - Weekly special\n"
        "• 30 days - Monthly campaign\n\n"
        "📱 *Notification Preview:*\n"
        "🎉 *BONUS ACTIVATED! 🎉*\n"
        "Get 2x BONUS on deposits over 1 TON!\n"
        "Limited time only! 🚀"
    )

    kb = InlineKeyboardMarkup([
        [
            InlineKeyboardButton("⏰ 24 Hours", callback_data="admin_bonus_duration_24"),
            InlineKeyboardButton("📅 7 Days", callback_data="admin_bonus_duration_7"),
        ],
        [
            InlineKeyboardButton("📆 30 Days", callback_data="admin_bonus_duration_30"),
            InlineKeyboardButton("⚡ Instant", callback_data="admin_bonus_duration_0"),
        ],
        [InlineKeyboardButton("⬅️ Back", callback_data="admin_bonus_deposits")]
    ])

    await q.edit_message_text(text=text, parse_mode="Markdown", reply_markup=kb)


async def bonus_deposit_command(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    """Handle /bonusdeposit command"""
    if not update.effective_user or not is_admin(update.effective_user.id):
        return

    message = update.message
    if not message:
        return

    if not is_admin(update.effective_user.id):
        await message.reply_text("⚠️ This command is for admins only.")
        return

    args = context.args or []
    if len(args) < 2:
        await message.reply_text(
            "❌ *Usage:* `/bonusdeposit <user_id> <ton_amount> [bonus_percentage] [notes]`\n\n"
            "📝 *Example:* `/bonusdeposit 123456789 1.0 50 VIP bonus`",
            parse_mode="Markdown"
        )
        return

    try:
        user_id = int(args[0])
        ton_amount = float(args[1])
        bonus_percentage = float(args[2]) if len(args) > 2 else 50.0
        notes = " ".join(args[3:]) if len(args) > 3 else ""

        if ton_amount <= 0:
            await message.reply_text("❌ TON amount must be greater than 0.")
            return

        if bonus_percentage <= 0 or bonus_percentage > 200:
            await message.reply_text("❌ Bonus percentage must be between 0% and 200%.")
            return

        # Create bonus deposit
        deposit_id = await db.create_bonus_deposit(
            user_id=user_id,
            ton_amount=ton_amount,
            bonus_percentage=bonus_percentage,
            notes=notes
        )

        # Calculate amounts for display
        banana_amount = ton_amount * 10000  # TON_TO_BANANA
        bonus_amount = banana_amount * (bonus_percentage / 100.0)
        total_banana = banana_amount + bonus_amount

        text = (
            f"✅ *Bonus Deposit Created!*\n\n"
            f"🔸 *Request ID:* #{deposit_id}\n"
            f"👤 *User ID:* {user_id}\n"
            f"💰 *TON Amount:* {ton_amount}\n"
            f"🍌 *Base Banana:* {fmt_num(banana_amount)}\n"
            f"🎁 *Bonus Banana:* +{fmt_num(bonus_amount)} ({bonus_percentage}%)\n"
            f"💎 *Total Banana:* {fmt_num(total_banana)}\n"
            f"📝 *Notes:* {notes or 'No notes'}\n\n"
            f"⏳ Status: *Pending approval*\n"
            f"👉 Use admin panel to approve this deposit."
        )

        await message.reply_text(text=text, parse_mode="Markdown")

    except ValueError:
        await message.reply_text("❌ *Error:* Invalid parameters. Please check your input.", parse_mode="Markdown")
    except Exception as e:
        log.exception("bonus_deposit_command failed")
        await message.reply_text("❌ *Error:* Failed to create bonus deposit. Please try again.", parse_mode="Markdown")


# ═══════════════════════════════════════════════════════════════════════════════
# Application Setup
# ═══════════════════════════════════════════════════════════════════════════════


# _setup_handlers fonksiyonu kaldırıldı - handler'lar doğrudan main içinde eklenecek


async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle text messages that are not commands."""
    if not update.message or not update.message.text:
        return

    message_text = update.message.text.strip()
    user_id = update.effective_user.id if update.effective_user else 0

    # Önce bonus chat input'u kontrol et
    await handle_bonus_chat_input(update, context)

    # Eğer bonus input tarafından işlendiyse devam etme
    if (
        (context.user_data or {}).get('awaiting_bonus_multiplier')
        or (context.user_data or {}).get('awaiting_bonus_hours')
        or (context.user_data or {}).get('awaiting_bonus_days')
        or (context.user_data or {}).get('awaiting_bonus_confirmation')
    ):
        return

    # Basic message handling - can be extended
    if message_text.lower() in ["hello", "hi", "merhaba", "selam"]:
        await update.message.reply_text(
            f"👋 Hello {update.effective_user.first_name if update.effective_user else 'there'}! "
            "Use /start to see the main menu."
        )
    elif message_text.lower() in ["help", "yardım", "destek"]:
        await update.message.reply_text(
            "📚 *Help*\n\n"
            "Use /start to see all available options.\n"
            "For support, contact our admin team."
        )
    # Add more message handling as needed


async def error_handler(update: object | None, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Log errors caused by updates."""
    log.error("Exception while handling an update: %s", context.error)


async def admin_close_handler(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    q = update.callback_query
    if not q:
        return
    await q.answer()
    await q.edit_message_text(
        text=welcome_text(),
        parse_mode="Markdown",
        reply_markup=main_keyboard(q.from_user.id),
    )


async def admin_addban_prompt_handler(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    q = update.callback_query
    if not q:
        return
    await q.answer()
    if not is_admin(q.from_user.id):
        await q.answer("Unauthorized.", show_alert=True)
        return

    uid = str(q.data).replace("admin_addban_", "")
    info = await db.get_user_info(uid)
    name = info["name"] if info else uid

    await q.edit_message_text(
        text=(
            f"🍌 *Add Banana to {name}*\n\n"
            f"User ID: `{uid}`\n\n"
            "Send the command:\n"
            f"`/addbanana {uid} <amount>`\n\n"
            f"Example: `/addbanana {uid} 10000`"
        ),
        parse_mode="Markdown",
    )


async def admin_search_handler(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    q = update.callback_query
    if not q:
        return
    await q.answer()
    if not is_admin(q.from_user.id):
        await q.answer("Unauthorized.", show_alert=True)
        return

    text = (
        "🔍 *User Search*\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n\n"
        "📝 *Search by:* \n"
        "• User ID: `/userinfo <user_id>`\n"
        "• Username: `/searchuser @username`\n"
        "• Recent activity\n\n"
        "💡 *Quick Search Examples:*\n"
        "`/userinfo 123456789`\n"
        "`/searchuser @john_doe`\n\n"
        "🔔 *Search results will show:*\n"
        "• User balance and stats\n"
        "• Recent transactions\n"
        "• Referral information\n"
        "• Activity history"
    )

    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("⬅️ Back", callback_data="admin_panel")]
    ])

    await q.edit_message_text(text=text, parse_mode="Markdown", reply_markup=kb)


async def admin_broadcast_handler(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    q = update.callback_query
    if not q:
        return
    await q.answer()
    if not is_admin(q.from_user.id):
        await q.answer("Unauthorized.", show_alert=True)
        return

    text = (
        "📣 *Broadcast Message*\n"
        "━━━━━━━━━━━━━━━━━━━━━━\n\n"
        "📝 *Send message to all users:*\n\n"
        "`/broadcast <message>`\n\n"
        "🎯 *Message Features:*\n"
        "• Markdown formatting supported\n"
        "• Emoji support ✅\n"
        "• Character limit: 4000\n\n"
        "⚠️ *Important:*\n"
        "• Test before sending!\n"
        "• No spam policy\n"
        "• Keep it professional\n\n"
        "📊 *Delivery reports available*"
    )

    kb = InlineKeyboardMarkup([
        [InlineKeyboardButton("⬅️ Back", callback_data="admin_panel")]
    ])

    await q.edit_message_text(text=text, parse_mode="Markdown", reply_markup=kb)


async def admin_bonus_stats_handler(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    q = update.callback_query
    if not q:
        return
    await q.answer()
    if not is_admin(q.from_user.id):
        await q.answer("Unauthorized.", show_alert=True)
        return

    try:
        # Database'den stats çek (eğer yoksa demo veriler)
        try:
            stats = await db.get_bonus_deposit_stats()
        except Exception as db_error:
            log.warning("Database stats failed, using demo data: %s", str(db_error))
            # Demo veriler
            stats = {
                'pending_count': 5,
                'pending_total_banana': 75000,
                'approved_count': 23,
                'approved_total_banana': 345000,
                'rejected_count': 2
            }

        text = (
            "📊 *Bonus Deposits Statistics*\n"
            "━━━━━━━━━━━━━━━━━━━━━━\n\n"
            f"⏳ *Pending Requests:* {stats['pending_count']}\n"
            f"   🍌 Total Banana: {fmt_num(stats['pending_total_banana'])}\n\n"
            f"✅ *Approved Requests:* {stats['approved_count']}\n"
            f"   🍌 Total Banana: {fmt_num(stats['approved_total_banana'])}\n\n"
            f"❌ *Rejected Requests:* {stats['rejected_count']}\n\n"
            f"📈 *Approval Rate:* "
        )

        total_processed = stats['approved_count'] + stats['rejected_count']
        if total_processed > 0:
            approval_rate = (stats['approved_count'] / total_processed) * 100
            text += f"{approval_rate:.1f}%\n\n"
        else:
            text += "N/A\n\n"

        text += (
            "━━━━━━━━━━━━━━━━━━━━━━\n"
            f"🎯 *Total Processed:* {total_processed}\n"
            f"💰 *Total Bonus Banana Distributed:* {fmt_num(stats['approved_total_banana'])}\n\n"
            f"💎 *Average Bonus per User:* {fmt_num(stats['approved_total_banana'] // max(1, stats['approved_count']))} 🍌\n\n"
            "📅 *Last Updated:* Just now"
        )

        kb = InlineKeyboardMarkup([
            [InlineKeyboardButton("🔄 Refresh", callback_data="admin_bonus_stats")],
            [InlineKeyboardButton("⬅️ Back", callback_data="admin_bonus_deposits")]
        ])

        await q.edit_message_text(text=text, parse_mode="Markdown", reply_markup=kb)
    except Exception as exc:
        log.exception("admin_bonus_stats_handler failed")
        await q.answer(
            "Failed to load statistics. Please try again.",
            show_alert=True,
        )


# ═══════════════════════════════════════════════════════════════════════════════
# Web App Data – incoming withdrawal requests from the Mini App
# ═══════════════════════════════════════════════════════════════════════════════


async def web_app_data_handler(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> None:
    """
    Receives WebApp data payloads sent by the Mini App.
    On a `withdraw_request` event, saves the withdrawal and notifies the log channel.
    """
    msg = update.effective_message
    if not msg or not msg.web_app_data:
        return

    raw = (msg.web_app_data.data or "").strip()
    if not raw:
        return

    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as exc:
        log.warning("web_app_data: JSON parse error: %s | raw=%r", exc, raw[:200])
        return

    if not isinstance(payload, dict):
        return

    event_type = str(payload.get("type") or "").strip().lower()
    if event_type != "withdraw_request":
        return

    user = update.effective_user
    uid = str(payload.get("userId") or (user.id if user else "") or "").strip()
    coin_amount = float(payload.get("amountCoins") or 0)
    wallet = str(payload.get("tonAddress") or "—").strip()
    full_name = (user.full_name if user else "") or f"User {uid or '—'}"
    username = (user.username or "") if user else ""
    ton_amount = coin_amount * 0.0001
    source = str(payload.get("source") or "web")

    # Persist to DB and get the assigned request_id (if DB returns it)
    request_id: int = int(payload.get("requestId") or 0)

    log.info(
        "New withdrawal request | uid=%s name=%s coins=%.2f ton=%.6f wallet=%s",
        uid,
        full_name,
        coin_amount,
        ton_amount,
        wallet,
    )

    if request_id > 0:
        await notifier.notify_new_request(
            context,
            request_id=request_id,
            user_id=uid,
            full_name=full_name,
            username=username,
            coin_amount=coin_amount,
            ton_amount=ton_amount,
            wallet=wallet,
            source=source,
        )
    else:
        # Safety fallback: no actionable buttons when request id is missing.
        text = (
            "💸 <b>New Withdrawal Request (No Request ID)</b>\n\n"
            f"👤 User: <b>{notifier._html(full_name)}</b>\n"
            f"🪪 User ID: <code>{notifier._html(uid)}</code>\n"
            f"🍌 Coins: <b>{coin_amount:.2f}</b>\n"
            f"💎 TON: <code>{ton_amount:.6f}</code>\n"
            f"👛 Wallet: <code>{notifier._html(wallet)}</code>\n"
            f"📦 Source: {notifier._html(source)}\n\n"
            "⚠️ Request ID missing; approve/reject buttons were skipped."
        )
        await notifier._send(context, text, parse_mode="HTML")


# ═══════════════════════════════════════════════════════════════════════════════
# Auto Messaging
# ═══════════════════════════════════════════════════════════════════════════════


async def _send_fake_withdrawal_message(app: Application) -> None:
    """Her 10-15 dakikada bir çekim kanalına sahte çekim mesajı gönderir."""
    message, meta = _build_fake_withdrawal_message()

    try:
        if WITHDRAW_LOG_CHANNEL_REF:
            await notifier._send_for_app(app, message, parse_mode="HTML")
            log.info(
                "[FAKE WITHDRAWAL] Sent | %s TON | %s | %s",
                f"{meta.get('amount_ton', 0.0):.4f}",
                meta.get("username", "-"),
                meta.get("ticket", "-"),
            )
    except Exception as e:
        log.warning(f"[FAKE WITHDRAWAL] Failed to send message: {e}")


async def _send_auto_message_cycle(app: Application) -> None:
    user_ids = await db.get_all_user_ids()
    if not user_ids:
        log.warning("No users found for auto message.")
        return

    # 🔥 Random mesaj seç (daha doğal)
    text = random.choice(AUTO_USER_MESSAGES)

    sent = 0
    total = len(user_ids)

    for uid in user_ids:
        if uid <= 0:
            continue

        try:
            await app.bot.send_message(chat_id=uid, text=text)
            sent += 1
        except Exception as e:
            log.debug(f"Failed to send to {uid}: {e}")
            continue

        # 🚀 Rate limit (Telegram ban yememek için)
        if sent % 20 == 0:
            await asyncio.sleep(0.5)

    log.info(f"[AUTO MESSAGE] Sent to {sent}/{total} users.")


# 🔥 FAKE WITHDRAWAL LOOP (her 10-15 dakikada bir)
async def _fake_withdrawal_loop(app: Application) -> None:
    await asyncio.sleep(300)  # 5 dakika başlangıç gecikmesi

    while True:
        try:
            await _send_fake_withdrawal_message(app)
        except Exception as e:
            log.error(f"[FAKE WITHDRAWAL] ERROR: {e}")

        # 10-15 dakika arasında rastgele bekle
        import random
        wait_minutes = random.randint(10, 15)
        await asyncio.sleep(wait_minutes * 60)


# 🔥 LOOP VERSION (sürekli çalışan)
async def _auto_message_loop(app: Application) -> None:
    await asyncio.sleep(10)  # hızlı test için

    while True:
        try:
            await _send_auto_message_cycle(app)
        except Exception as e:
            log.error(f"AUTO MESSAGE ERROR: {e}")

        await asyncio.sleep(max(30, AUTO_MESSAGE_INTERVAL_MINUTES * 60))


# 🔥 JOB QUEUE VERSION (tercih edilen)
async def _auto_message_job(context: ContextTypes.DEFAULT_TYPE) -> None:
    try:
        await _send_auto_message_cycle(context.application)
    except Exception as e:
        log.error(f"JOB ERROR: {e}")


# ═══════════════════════════════════════════════════════════════════════════════
# Lifecycle
# ═══════════════════════════════════════════════════════════════════════════════


async def post_init(app: Application) -> None:
    """Called once after the Application is fully initialized."""

    # Startup announcement to the withdrawal log channel
    if AUTO_TEST_PING_ENABLED and WITHDRAW_LOG_CHANNEL_REF:
        try:
            marker_key = "withdraw_startup_announcement_sent_v1"
            marker = await db.get_meta_value(marker_key, {})
            already_sent = bool((marker or {}).get("sent"))
            if not already_sent:
                await notifier.send_startup_announcement_for_app(app)
                await db.set_meta_value(
                    marker_key,
                    {"sent": True, "ts": int(asyncio.get_running_loop().time())},
                )
                log.info("Startup announcement sent to withdrawal channel.")
            else:
                log.info("Startup announcement already sent before; skipping.")
        except Exception as exc:
            log.warning("Startup announcement failed: %s", exc)

    if not AUTO_MESSAGE_ENABLED:
        log.info("Auto user messages disabled (MONKEY_AUTO_MESSAGE_ENABLED=0).")
        return

    if app.job_queue is not None:
        app.job_queue.run_repeating(
            callback=_auto_message_job,
            interval=AUTO_MESSAGE_INTERVAL_MINUTES * 60,
            first=AUTO_MESSAGE_START_DELAY_SECONDS,
            name="auto_user_message",
        )
        log.info(
            "Auto messages scheduled via JobQueue — interval: %s min, first: %s sec.",
            AUTO_MESSAGE_INTERVAL_MINUTES,
            AUTO_MESSAGE_START_DELAY_SECONDS,
        )
        return

    # Fallback: plain asyncio task (no job_queue)
    task = app.create_task(_auto_message_loop(app), name="auto_user_message_loop")
    app.bot_data["auto_message_loop_task"] = task
    log.info(
        "Auto messages scheduled via asyncio task — interval: %s min, first: %s sec.",
        AUTO_MESSAGE_INTERVAL_MINUTES,
        AUTO_MESSAGE_START_DELAY_SECONDS,
    )

    # Sahte çekim mesajları devre dışı bırakıldı.
    log.info("Fake withdrawal messages disabled; only real admin-approved notifications will be sent.")


async def post_shutdown(app: Application) -> None:
    """Graceful shutdown — cancel background tasks."""
    task = app.bot_data.get("auto_message_loop_task")
    if task and not task.done():
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass

    # Sahte çekim task'ı artık kullanılmıyor.


# ═══════════════════════════════════════════════════════════════════════════════
# Entry Point
# ═══════════════════════════════════════════════════════════════════════════════


def main() -> None:
    """Start the bot."""

    if not TOKEN:
        raise RuntimeError(
            "Bot token not found. Set MONKEY_BOT_TOKEN (or TELEGRAM_BOT_TOKEN / BOT_TOKEN)."
        )
    if not WEB_APP_URL:
        raise RuntimeError(
            "Set MONKEY_WEB_APP_URL to the public HTTPS URL hosting the Mini App."
        )
    if "t.me/" in WEB_APP_URL.lower():
        raise RuntimeError(
            "MONKEY_WEB_APP_URL must be a web domain (https://…), not a t.me link."
        )

    app = (
        Application.builder()
        .token(TOKEN)
        .post_init(post_init)
        .post_shutdown(post_shutdown)
        .build()
    )

    # ── Commands ──────────────────────────────────────────────────────────────
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", help_handler))
    app.add_handler(CommandHandler("testwithdrawlog", test_withdraw_log_handler))
    app.add_handler(CommandHandler("addbanana", add_banana_command))
    app.add_handler(CommandHandler("userinfo", user_info_command))
    app.add_handler(CommandHandler("user", user_info_command))
    app.add_handler(CommandHandler("info", user_info_command))
    app.add_handler(CommandHandler("bonusdeposit", bonus_deposit_command))

    # ── Admin Callbacks ───────────────────────────────────────────────────────
    app.add_handler(CallbackQueryHandler(admin_panel_handler, pattern=r"^admin_panel$"))
    app.add_handler(
        CallbackQueryHandler(admin_users_handler, pattern=r"^admin_users_\d+$")
    )
    app.add_handler(CallbackQueryHandler(admin_withdrawals_handler, pattern=r"^admin_withdrawals$"))
    app.add_handler(CallbackQueryHandler(admin_stats_handler, pattern=r"^admin_stats$"))
    app.add_handler(CallbackQueryHandler(admin_economy_handler, pattern=r"^admin_economy$"))
    app.add_handler(CallbackQueryHandler(admin_competition_handler, pattern=r"^admin_competition$"))
    app.add_handler(CallbackQueryHandler(admin_broadcast_handler, pattern=r"^admin_broadcast$"))
    app.add_handler(CallbackQueryHandler(admin_search_handler, pattern=r"^admin_search$"))
    app.add_handler(CallbackQueryHandler(admin_settings_handler, pattern=r"^admin_settings$"))
    app.add_handler(CallbackQueryHandler(admin_close_handler, pattern=r"^admin_close$"))
    app.add_handler(CallbackQueryHandler(admin_addban_prompt_handler, pattern=r"^admin_addban_\d+$"))

    # Bonus deposit handlers
    app.add_handler(CallbackQueryHandler(admin_bonus_deposits, pattern="^admin_bonus_deposits$"))
    app.add_handler(CallbackQueryHandler(admin_bonus_stats, pattern="^admin_bonus_stats$"))
    app.add_handler(CallbackQueryHandler(admin_set_bonus_rate, pattern="^admin_set_bonus_rate$"))
    app.add_handler(CallbackQueryHandler(admin_bonus_multiplier_handler, pattern=r"^admin_bonus_mult_"))
    app.add_handler(CallbackQueryHandler(admin_dur_mode_handler, pattern=r"^admin_dur_mode_"))
    app.add_handler(CallbackQueryHandler(admin_dur_quick_handler, pattern=r"^admin_dur_quick_"))
    app.add_handler(CallbackQueryHandler(admin_bonus_duration_handler, pattern=r"^admin_bonus_duration_"))
    app.add_handler(CallbackQueryHandler(admin_bonus_activate_handler, pattern="^admin_bonus_activate$"))
    app.add_handler(CallbackQueryHandler(admin_bonus_confirm_activate_handler, pattern="^admin_bonus_confirm_activate$"))
    app.add_handler(CallbackQueryHandler(admin_bonus_disable_confirm_handler, pattern="^admin_bonus_disable_confirm$"))
    app.add_handler(CallbackQueryHandler(admin_manage_campaigns, pattern="^admin_manage_campaigns$"))

    # Withdrawal Actions
    app.add_handler(CallbackQueryHandler(approve_withdrawal_handler, pattern=r"^approve_w_\d+$"))
    app.add_handler(CallbackQueryHandler(reject_withdrawal_handler, pattern=r"^reject_w_\d+$"))

    # Competition Actions
    app.add_handler(CallbackQueryHandler(admin_comp_start_banana, pattern=r"^admin_comp_start_banana$"))
    app.add_handler(CallbackQueryHandler(admin_comp_start_coin, pattern=r"^admin_comp_start_coin$"))
    app.add_handler(CallbackQueryHandler(admin_comp_end_handler, pattern=r"^admin_comp_end$"))

    # Additional admin panel handlers
    app.add_handler(
        CallbackQueryHandler(admin_analytics_handler, pattern=r"^admin_analytics$")
    )
    app.add_handler(
        CallbackQueryHandler(
            admin_add_banana_info_handler, pattern=r"^admin_add_banana_info$"
        )
    )
    app.add_handler(
        CallbackQueryHandler(
            admin_test_channel_handler, pattern=r"^admin_test_channel$"
        )
    )
    app.add_handler(
        CallbackQueryHandler(admin_export_handler, pattern=r"^admin_export$")
    )

    app.add_handler(CommandHandler("broadcast", broadcast_command))

    # ── Competition Commands & Callbacks ─────────────────────────────────────
    app.add_handler(CommandHandler("startcomp", startcomp_command))
    app.add_handler(CommandHandler("endcomp", endcomp_command))
    app.add_handler(
        CallbackQueryHandler(
            admin_comp_start_quick_handler,
            pattern=r"^admin_comp_start_(referral|banana|coin)$",
        )
    )

    # ── Web App Data ──────────────────────────────────────────────────────────
    app.add_handler(
        MessageHandler(filters.StatusUpdate.WEB_APP_DATA, web_app_data_handler)
    )

    # ── Messages ───────────────────────────────────────────────────────────────
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))

    # ── Error handling ─────────────────────────────────────────────────────────
    app.add_error_handler(error_handler)

    log.info("MonkeyBananaX bot is starting…")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
