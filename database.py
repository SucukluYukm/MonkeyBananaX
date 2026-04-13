import argparse
import hashlib
import hmac
import json
import os
import random
import re
import sqlite3
import sys
import threading
import time
from contextlib import closing
from datetime import datetime, timedelta, timezone
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlencode
from urllib.request import Request, urlopen

# ─────────────────────────────────────────────────────────────────────────────
# Constants
# ─────────────────────────────────────────────────────────────────────────────

DB_PATH                 = Path(__file__).with_name("bot_database_new.db")
REF_BONUS_PERCENT       = 10
TASK_BANANA_PER_USER    = 150
MIN_TASK_TARGET         = 100
RATE_B2C                = 100
MIN_WD                  = 1000
FREE_WD_LIMIT           = 500
TON_TO_BANANA           = 10000
TON_PER_COIN            = 0.00005
BASE_DAILY_BANANA       = 100
TANK_UPGRADE_COST_MULT  = 4.5
MONKEY_UPGRADE_COST_MULT = 3.75
MAX_TANK_LEVEL          = 27
MAX_MONKEY_LEVEL        = 7
MIN_AD_WATCH_MS         = 2000
AD_DAILY_LIMIT          = 50
AD_COOLDOWN_MS          = 2000
AD_MAX_BOOST_MULT       = 100
MAX_STORAGE_ELAPSED_SEC = 30 * 24 * 3600
DAY_KEY_RE              = re.compile(r"^\d{4}-\d{2}-\d{2}$")

MONKEY_MULT_BY_LEVEL = {
    1: 1.0, 2: 1.15, 3: 1.32, 4: 1.52,
    5: 1.75, 6: 2.0,  7: 2.3,
}

TANK_CAP_BY_LEVEL = {
    1: 1_500,      2: 3_000,       3: 6_000,       4: 12_000,
    5: 16_800,     6: 31_500,      7: 52_500,       8: 84_000,
    9: 126_000,   10: 360_000,    11: 520_000,     12: 720_000,
   13: 1_000_000, 14: 1_320_000,  15: 1_720_000,   16: 2_200_000,
   17: 2_800_000, 18: 3_520_000,  19: 4_400_000,   20: 7_200_000,
   21: 10_400_000,22: 15_200_000, 23: 22_000_000,  24: 32_000_000,
   25: 48_000_000,26: 68_000_000, 27: 96_000_000,
}

TANK_UPGRADE_COST_BY_LEVEL = {
    2: 7_500,       3: 20_000,       4: 50_000,       5: 125_000,
    6: 300_000,     7: 625_000,      8: 1_125_000,    9: 1_875_000,
   10: 3_000_000,  11: 4_500_000,   12: 6_750_000,   13: 10_000_000,
   14: 13_750_000, 15: 20_000_000,  16: 27_500_000,  17: 37_500_000,
   18: 50_000_000, 19: 67_500_000,  20: 87_500_000,  21: 112_500_000,
   22: 145_000_000,23: 187_500_000, 24: 237_500_000, 25: 300_000_000,
   26: 375_000_000,27: 500_000_000,
}

MONKEY_UPGRADE_COST_BY_LEVEL = {
    2: 7_500, 3: 30_000, 4: 125_000,
    5: 450_000, 6: 1_625_000, 7: 5_500_000,
}

BOT_USERNAME    = "MonkeyBananaX_bot"
BOT_APP_LINK    = "https://t.me/MonkeyBananaX_bot/app"

# Token main.py'den alınacak (hardcoded)
SUPPORTED_LANGS = {"en", "ar", "ru", "es", "fr"}

# Token main.py'de set edilecek (circular import'tan kaçınmak için)
TELEGRAM_BOT_TOKEN = ""
# SECURITY: Require Telegram authentication by default
REQUIRE_TELEGRAM_AUTH = os.getenv("MONKEY_REQUIRE_TELEGRAM_AUTH", "1").strip().lower() not in {
    "0",
    "false",
    "no",
    "off",
}

WITHDRAW_LOG_CHANNEL_ID = os.getenv("MONKEY_WITHDRAW_LOG_CHANNEL_ID", "").strip()

COMMUNITY_TASK = {
    "id": "community_kripoyahya_channel",
    "ownerId": "system",
    "ownerName": "KripoYahya",
    "ownerPhoto": "",
    "type": "channel",
    "link": "https://t.me/KripoYahya",
    "targetUsers": 500_000,
    "completedUsers": 0,
    "costBanana": 0,
    "payoutBanana": 300,
    "status": "active",
    "createdAt": int(datetime(2026, 3, 23, tzinfo=timezone.utc).timestamp() * 1000),
    "claimedBy": [],
}

# ─────────────────────────────────────────────────────────────────────────────
# Small helpers
# ─────────────────────────────────────────────────────────────────────────────

def _ms() -> int:
    return int(time.time() * 1000)

def _iso() -> str:
    return datetime.now(timezone.utc).isoformat()

def _n(v, d=0.0):
    try:
        x = float(v)
        return d if x != x else x        # NaN guard
    except Exception:
        return d

def _i(v, d=0):
    try:
        return int(float(v))
    except Exception:
        return d

def _uid(v) -> str:
    return re.sub(r"\D", "", str(v or ""))

def _tank_upgrade_cost(level: int) -> int:
    base = max(0, _i(TANK_UPGRADE_COST_BY_LEVEL.get(_i(level, 0)), 0))
    return int(base * TANK_UPGRADE_COST_MULT)

def _monkey_upgrade_cost(level: int) -> int:
    base = max(0, _i(MONKEY_UPGRADE_COST_BY_LEVEL.get(_i(level, 0)), 0))
    return int(base * MONKEY_UPGRADE_COST_MULT)

def _loads(raw, d):
    try:
        return json.loads(raw) if raw is not None else d
    except Exception:
        return d

def _dumps(v) -> str:
    return json.dumps(v, ensure_ascii=False, separators=(",", ":"))

def _trim(lst, n):
    if len(lst) > n:
        del lst[n:]

# ─────────────────────────────────────────────────────────────────────────────
# Database
# ─────────────────────────────────────────────────────────────────────────────

class Database:

    # ── Spin constants ────────────────────────────────────────────────────────
    SPIN_DAILY_FREE        = 5
    SPIN_MAX_AD_PER_DAY    = 45
    SPIN_DAILY_CAP         = 50
    SPIN_HISTORY_LIMIT     = 60
    SPIN_JACKPOT_TON       = 15
    SPIN_JACKPOT_COIN_EQ   = 300_000
    SPIN_MIN_INTERVAL_MS   = 4_000
    SPIN_AD_MIN_INTERVAL_MS = 25_000
    SPIN_JACKPOT_COOLDOWN_MS = 86_400_000

    SPIN_REWARD_POOL = [
        {"id": "ton_15",  "type": "toncoin", "amount": 15,  "coin_amount": 300_000,
         "label": "15 TON Jackpot", "wheel_label": "15 TON",  "weight": 0,   "jackpot": True},
        {"id": "bam_2",   "type": "banana",  "amount": 2,   "coin_amount": 0,
         "label": "2 Banana",       "wheel_label": "2 BAM",   "weight": 480},
        {"id": "bam_5",   "type": "banana",  "amount": 5,   "coin_amount": 0,
         "label": "5 Banana",       "wheel_label": "5 BAM",   "weight": 420},
        {"id": "bam_10",  "type": "banana",  "amount": 10,  "coin_amount": 0,
         "label": "10 Banana",      "wheel_label": "10 BAM",  "weight": 320},
        {"id": "coin_5",  "type": "coin",    "amount": 5,   "coin_amount": 0,
         "label": "5 Coin",         "wheel_label": "5 COIN",  "weight": 320},
        {"id": "coin_10", "type": "coin",    "amount": 10,  "coin_amount": 0,
         "label": "10 Coin",        "wheel_label": "10 COIN", "weight": 220},
        {"id": "coin_20", "type": "coin",    "amount": 20,  "coin_amount": 0,
         "label": "20 Coin",        "wheel_label": "20 COIN", "weight": 140},
        {"id": "coin_50", "type": "coin",    "amount": 50,  "coin_amount": 0,
         "label": "50 Coin",        "wheel_label": "50 COIN", "weight": 80},
    ]

    # ── Init ──────────────────────────────────────────────────────────────────

    def __init__(self, path: Path = DB_PATH):
        self.path = Path(path)
        self._lock = threading.RLock()
        self._tg_bot_id = 0
        self._tg_bot_cache_until = 0.0
        self._item_catalog, self._task_rewards = self._load_game_catalog()
        self._init()

    # ── Game catalog ──────────────────────────────────────────────────────────

    def _load_game_catalog(self):
        items, tasks = {}, {}
        idx = Path(__file__).with_name("index.html")
        if not idx.exists():
            return items, tasks
        try:
            raw = idx.read_text(encoding="utf-8", errors="ignore")
        except Exception:
            return items, tasks

        item_re = re.compile(
            r"\{id:'([^']+)'[^{}]*?price:([0-9]+(?:\.[0-9]+)?)\s*,\s*power:([0-9]+(?:\.[0-9]+)?)\s*\}",
            flags=re.S,
        )
        for m in item_re.finditer(raw):
            iid = str(m.group(1) or "").strip()
            if iid:
                items[iid] = {"price": max(0.0, _n(m.group(2), 0)),
                               "power": max(0.0, _n(m.group(3), 0))}

        task_re = re.compile(
            r"\{id:'([^']+)'[^{}]*?bam:([0-9]+(?:\.[0-9]+)?)\s*,\s*coins:([0-9]+(?:\.[0-9]+)?)\s*",
            flags=re.S,
        )
        for m in task_re.finditer(raw):
            tid = str(m.group(1) or "").strip()
            if tid:
                tasks[tid] = {"bam": max(0.0, _n(m.group(2), 0)),
                               "coins": max(0.0, _n(m.group(3), 0))}
        return items, tasks

    # ── DB connection / schema ────────────────────────────────────────────────

    def _conn(self):
        c = sqlite3.connect(self.path, timeout=30, check_same_thread=False)
        c.row_factory = sqlite3.Row
        return c

    def _init(self):
        with self._lock, closing(self._conn()) as c:
            c.executescript("""
                PRAGMA journal_mode=WAL;

                CREATE TABLE IF NOT EXISTS tg_users(
                    user_id         INTEGER PRIMARY KEY,
                    username        TEXT    DEFAULT '',
                    full_name       TEXT    DEFAULT '',
                    referrer_id     INTEGER,
                    balance         REAL    DEFAULT 0,
                    referral_count  INTEGER DEFAULT 0,
                    referral_earnings REAL  DEFAULT 0,
                    login_streak    INTEGER DEFAULT 0,
                    last_bonus_claim TEXT,
                    created_at      TEXT    NOT NULL,
                    last_active     TEXT    NOT NULL
                );

                CREATE TABLE IF NOT EXISTS withdrawals(
                    id          INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id     INTEGER NOT NULL,
                    amount      REAL    NOT NULL,
                    wallet      TEXT    NOT NULL,
                    status      TEXT    NOT NULL DEFAULT 'pending',
                    created_at  TEXT    NOT NULL,
                    processed_at TEXT,
                    source      TEXT    NOT NULL DEFAULT 'tg',
                    coin_amount REAL    NOT NULL DEFAULT 0,
                    web_uid     TEXT    NOT NULL DEFAULT ''
                );

                CREATE TABLE IF NOT EXISTS web_users(
                    uid        TEXT    PRIMARY KEY,
                    state_json TEXT    NOT NULL,
                    created_at INTEGER NOT NULL,
                    updated_at INTEGER NOT NULL
                );

                CREATE TABLE IF NOT EXISTS web_meta(
                    key        TEXT PRIMARY KEY,
                    value_json TEXT NOT NULL,
                    updated_at INTEGER NOT NULL
                );

                CREATE TABLE IF NOT EXISTS competitions(
                    id           INTEGER PRIMARY KEY AUTOINCREMENT,
                    type         TEXT    NOT NULL,
                    title        TEXT    NOT NULL,
                    prize_1      REAL    NOT NULL DEFAULT 0,
                    prize_2      REAL    NOT NULL DEFAULT 0,
                    prize_3      REAL    NOT NULL DEFAULT 0,
                    total_banana REAL    NOT NULL DEFAULT 0,
                    status       TEXT    NOT NULL DEFAULT 'pending',
                    start_ts     INTEGER,
                    end_ts       INTEGER,
                    winner_json  TEXT,
                    created_by   INTEGER DEFAULT 0,
                    created_at   TEXT    NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    processed_at TEXT,
                    processed_by INTEGER,
                    notes        TEXT
                );

                CREATE TABLE IF NOT EXISTS spin_history(
                    id            INTEGER PRIMARY KEY AUTOINCREMENT,
                    uid           TEXT    NOT NULL,
                    reward_id     TEXT    NOT NULL,
                    reward_type   TEXT    NOT NULL,
                    reward_amount REAL    NOT NULL DEFAULT 0,
                    coin_amount   REAL    NOT NULL DEFAULT 0,
                    label         TEXT    NOT NULL DEFAULT '',
                    ts            INTEGER NOT NULL
                );

                CREATE TABLE IF NOT EXISTS bonus_deposits(
                    id               INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id          INTEGER NOT NULL,
                    ton_amount       REAL    NOT NULL,
                    banana_amount    REAL    NOT NULL,
                    bonus_percentage REAL    NOT NULL,
                    total_banana     REAL    NOT NULL,
                    status           TEXT    NOT NULL DEFAULT 'pending',
                    created_at       TEXT    NOT NULL,
                    processed_at     TEXT,
                    processed_by     INTEGER,
                    notes            TEXT,
                    tx_hash          TEXT,
                    comment          TEXT
                );

                CREATE TABLE IF NOT EXISTS bonus_campaigns(
                    id           INTEGER PRIMARY KEY AUTOINCREMENT,
                    multiplier   REAL    NOT NULL,
                    duration_hours INTEGER NOT NULL,
                    end_time     TEXT    NOT NULL,
                    status       TEXT    NOT NULL DEFAULT 'inactive',
                    created_at   TEXT    NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    activated_by TEXT,
                    activated_at TEXT
                );

                CREATE INDEX IF NOT EXISTS idx_spin_history_uid_ts
                    ON spin_history(uid, ts DESC);
            """)
            self._ensure_withdrawals_schema(c)
            self._ensure_bonus_deposits_schema(c)
            tasks = self._ensure_community(self._get_tasks(c))
            self._set_tasks(c, tasks)
            self._migrate_mining_rate_to_daily(c)
            c.commit()

    def _ensure_withdrawals_schema(self, c):
        """Add columns that may be missing in older databases."""
        cols = {str(r["name"]) for r in c.execute("PRAGMA table_info(withdrawals)").fetchall()}
        if "source" not in cols:
            c.execute("ALTER TABLE withdrawals ADD COLUMN source TEXT NOT NULL DEFAULT 'tg'")
        if "coin_amount" not in cols:
            c.execute("ALTER TABLE withdrawals ADD COLUMN coin_amount REAL NOT NULL DEFAULT 0")
        if "web_uid" not in cols:
            c.execute("ALTER TABLE withdrawals ADD COLUMN web_uid TEXT NOT NULL DEFAULT ''")

    def _ensure_bonus_deposits_schema(self, c):
        """Add columns that may be missing in older bonus_deposits tables."""
        cols = {str(r["name"]) for r in c.execute("PRAGMA table_info(bonus_deposits)").fetchall()}
        if "tx_hash" not in cols:
            c.execute("ALTER TABLE bonus_deposits ADD COLUMN tx_hash TEXT")
        if "comment" not in cols:
            c.execute("ALTER TABLE bonus_deposits ADD COLUMN comment TEXT")
        # Add index for tx_hash lookups
        c.execute("CREATE INDEX IF NOT EXISTS idx_bonus_deposits_tx_hash ON bonus_deposits(tx_hash)")

    def _migrate_mining_rate_to_daily(self, c):
        """One-time migration: miningRate unit changed from per-hour to per-day."""
        key = "economy_miningRate_unit"
        existing = c.execute("SELECT value_json FROM web_meta WHERE key=?", (key,)).fetchone()
        if existing:
            val = _loads(existing["value_json"], {})
            if str(val.get("unit") or "").lower() == "daily_v1":
                return

        rows = c.execute("SELECT uid, state_json FROM web_users").fetchall()
        if not rows:
            c.execute(
                "INSERT INTO web_meta(key,value_json,updated_at) VALUES(?,?,?)"
                " ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json, updated_at=excluded.updated_at",
                (key, _dumps({"unit": "daily_v1"}), _ms()),
            )
            return

        for r in rows:
            uid = str(r["uid"])
            s = _loads(r["state_json"], {})
            u = s.get("user")
            if isinstance(u, dict) and "miningRate" in u:
                u["miningRate"] = max(0.0, _n(u.get("miningRate"), 0) / 24.0)
                s["user"] = u
                self._save_state(c, uid, s)

        c.execute(
            "INSERT INTO web_meta(key,value_json,updated_at) VALUES(?,?,?)"
            " ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json, updated_at=excluded.updated_at",
            (key, _dumps({"unit": "daily_v1"}), _ms()),
        )

    # ── Helpers: economy ──────────────────────────────────────────────────────

    def _machine_bonus_daily(self, machines) -> float:
        total = 0.0
        src = machines if isinstance(machines, dict) else {}
        catalog = self._item_catalog if isinstance(self._item_catalog, dict) else {}
        for item_id, qty_raw in src.items():
            qty = max(0, _i(qty_raw, 0))
            if qty <= 0:
                continue
            item = catalog.get(str(item_id))
            if isinstance(item, dict):
                total += max(0.0, _n(item.get("power"), 0.0)) * qty
        return max(0.0, total)

    def _today_key(self) -> str:
        return datetime.now(timezone.utc).strftime("%Y-%m-%d")

    def _coerce_day_key(self, raw, fallback=None) -> str:
        fallback_key = str(fallback or self._today_key())
        s = str(raw or "").strip()
        return s if DAY_KEY_RE.match(s) else fallback_key

    def _default_ad_state(self, day_key=None):
        return {
            "dayKey":      self._coerce_day_key(day_key, self._today_key()),
            "watched":     0,
            "rewardToday": 0,
            "boostUntil":  0,
            "boostMult":   1,
            "lastWatchAt": 0,
            "trialLevel":  0,
            "trialUntil":  0,
        }

    def _norm_ad_state(self, ad_state, expected_day=None):
        day_key = self._coerce_day_key(expected_day, self._today_key())
        src = ad_state if isinstance(ad_state, dict) else {}
        raw_day = self._coerce_day_key(src.get("dayKey"), day_key)
        reset_for_day = raw_day != day_key
        now = _ms()

        watched      = max(0, _i(src.get("watched"),     0))
        reward_today = max(0, _i(src.get("rewardToday"), 0))
        boost_until  = max(0, _i(src.get("boostUntil"),  0))
        boost_mult   = max(1, min(AD_MAX_BOOST_MULT, _i(src.get("boostMult"), 1)))
        last_watch   = max(0, _i(src.get("lastWatchAt"), 0))
        trial_level  = max(0, min(MAX_MONKEY_LEVEL, _i(src.get("trialLevel"), 0)))
        trial_until  = max(0, _i(src.get("trialUntil"),  0))

        if reset_for_day:
            watched = reward_today = last_watch = 0
        if boost_until <= now:
            boost_until = 0
            boost_mult  = 1
        if trial_until <= now:
            trial_until = 0
            trial_level = 0

        return {
            "dayKey":      day_key,
            "watched":     min(AD_DAILY_LIMIT, watched),
            "rewardToday": reward_today,
            "boostUntil":  boost_until,
            "boostMult":   boost_mult,
            "lastWatchAt": last_watch,
            "trialLevel":  trial_level,
            "trialUntil":  trial_until,
        }

    def _merge_ad_state(self, current_state, incoming_state, day_hint=None):
        day_key = self._coerce_day_key(day_hint, self._today_key())
        cur = self._norm_ad_state(current_state, day_key)
        inc = self._norm_ad_state(incoming_state, day_key)

        cur["watched"]     = min(AD_DAILY_LIMIT, max(cur["watched"], inc["watched"]))
        cur["rewardToday"] = max(cur["rewardToday"], inc["rewardToday"])
        cur["lastWatchAt"] = max(cur["lastWatchAt"], inc["lastWatchAt"])

        if inc["boostUntil"] > cur["boostUntil"]:
            cur["boostUntil"] = inc["boostUntil"]
            cur["boostMult"]  = inc["boostMult"]
        elif inc["boostUntil"] == cur["boostUntil"]:
            cur["boostMult"] = max(cur["boostMult"], inc["boostMult"])

        if inc["trialUntil"] > cur["trialUntil"]:
            cur["trialUntil"] = inc["trialUntil"]
            cur["trialLevel"] = inc["trialLevel"]
        elif inc["trialUntil"] == cur["trialUntil"]:
            cur["trialLevel"] = max(cur["trialLevel"], inc["trialLevel"])

        return self._norm_ad_state(cur, day_key)

    def _effective_monkey_level(self, s, now_ms: int) -> int:
        user = (s or {}).get("user") if isinstance(s, dict) else {}
        if not isinstance(user, dict):
            user = {}
        monkey_level = min(MAX_MONKEY_LEVEL, max(1, _i(user.get("monkeyLevel"), 1)))
        ad = self._norm_ad_state((s or {}).get("ad"), self._today_key())
        trial_level = _i(ad.get("trialLevel"), 0)
        if _i(ad.get("trialUntil"), 0) > now_ms and trial_level > monkey_level:
            monkey_level = min(MAX_MONKEY_LEVEL, trial_level)
        return monkey_level

    def _active_boost_mult(self, s, now_ms: int) -> float:
        ad = self._norm_ad_state((s or {}).get("ad"), self._today_key())
        if _i(ad.get("boostUntil"), 0) > now_ms:
            return max(1.0, min(float(AD_MAX_BOOST_MULT), _n(ad.get("boostMult"), 1.0)))
        return 1.0

    def _effective_daily_rate(self, s, now_ms: int) -> float:
        user = (s or {}).get("user") if isinstance(s, dict) else {}
        if not isinstance(user, dict):
            user = {}
        miner_bonus  = max(0.0, _n(user.get("miningRate"), 0.0))
        monkey_level = self._effective_monkey_level(s, now_ms)
        monkey_mult  = max(1.0, _n(MONKEY_MULT_BY_LEVEL.get(monkey_level, 1.0), 1.0))
        boost_mult   = self._active_boost_mult(s, now_ms)
        return max(float(BASE_DAILY_BANANA),
                   float(BASE_DAILY_BANANA + miner_bonus * monkey_mult * boost_mult))

    def _storage_snapshot(self, s, now_ms: int) -> dict:
        user = s.get("user") if isinstance(s, dict) else {}
        if not isinstance(user, dict):
            user = {}
        tank_level   = min(MAX_TANK_LEVEL, max(1, _i(user.get("tankLevel"), 1)))
        tank_cap     = float(TANK_CAP_BY_LEVEL.get(tank_level, TANK_CAP_BY_LEVEL[MAX_TANK_LEVEL]))
        current_tank = min(tank_cap, max(0.0, _n(user.get("tankAccrued"), 0.0)))
        daily_rate   = self._effective_daily_rate(s, now_ms)
        rate_per_sec = max(0.0, daily_rate / 86400.0)
        last_update  = max(0, _i(user.get("lastRateUpdateAt"), 0))

        if last_update > 0:
            elapsed_sec  = min(MAX_STORAGE_ELAPSED_SEC, max(0.0, (now_ms - last_update) / 1000.0))
            current_tank = min(tank_cap, current_tank + rate_per_sec * elapsed_sec)

        return {
            "daily_rate":   daily_rate,
            "rate_per_sec": rate_per_sec,
            "tank_cap":     tank_cap,
            "stored_tank":  current_tank,
        }

    def _apply_storage_accrual(self, s, now_ms: int) -> dict:
        user = s.get("user")
        if not isinstance(user, dict):
            user = {}
            s["user"] = user
        snapshot = self._storage_snapshot(s, now_ms)
        user["tankAccrued"]      = snapshot["stored_tank"]
        user["lastRateUpdateAt"] = now_ms
        return snapshot


    def _collect_limits(self, s, now_ms):
        if not isinstance(s, dict):
            s = {}

        raw_user = s.get("user")
        u = raw_user if isinstance(raw_user, dict) else {}
        if not isinstance(u, dict):
            u = {}

        raw_ad = s.get("ad")
        ad = self._norm_ad_state(
            raw_ad if isinstance(raw_ad, dict) else {}, self._today_key()
        )
        s["ad"] = ad

        tank_level = min(MAX_TANK_LEVEL, max(1, _i(u.get("tankLevel"), 1)))
        daily_rate = self._effective_daily_rate(s, now_ms)
        tank_cap = float(
            TANK_CAP_BY_LEVEL.get(tank_level, TANK_CAP_BY_LEVEL[MAX_TANK_LEVEL])
        )
        ready_target = max(1.0, min(daily_rate, tank_cap))
        stored_tank = min(tank_cap, max(0.0, _n(u.get("tankAccrued"), 0.0)))
        max_collect = max(0.0, stored_tank)

        rate_per_sec = max(0.000001, daily_rate / 86400.0)
        fill_seconds = max(5.0, ready_target / rate_per_sec)
        min_interval_ms = int(max(5000.0, fill_seconds * 1000.0 * 0.85))

        return {
            "daily_rate": daily_rate,
            "ready_target": ready_target,
            "tank_cap": tank_cap,
            "stored_tank": stored_tank,
            "max_collect": max_collect,
            "min_interval_ms": min_interval_ms,
        }



    def _telegram_api(self, method: str, params=None):
        if not TELEGRAM_BOT_TOKEN:
            raise ValueError("Server bot token missing. Set TELEGRAM_BOT_TOKEN.")

        url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/{method}"
        payload = urlencode(params or {}).encode("utf-8")
        req = Request(
            url,
            data=payload,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        try:
            with urlopen(req, timeout=10) as r:
                body = r.read().decode("utf-8")
        except HTTPError as e:
            detail = ""
            try:
                detail = e.read().decode("utf-8", errors="ignore")
            except Exception:
                detail = ""
            if detail:
                parsed = _loads(detail, {})
                if isinstance(parsed, dict):
                    d = str(parsed.get("description") or "").strip()
                    if d:
                        raise ValueError(f"Telegram API error: {d}")
            if str(e):
                raise ValueError(f"Telegram API request failed: {str(e)}")
            raise ValueError("Telegram API request failed.")
        except URLError:
            raise ValueError("Telegram API unavailable. Try again.")
        except Exception:
            raise ValueError("Telegram API request failed.")

        data = _loads(body, {})
        if not isinstance(data, dict) or not data.get("ok"):
            desc = ""
            if isinstance(data, dict):
                desc = str(data.get("description") or "").strip()
            raise ValueError(f"Telegram API error: {desc or 'unknown error'}")
        return data.get("result")



    def _get_bot_id(self) -> int:
        now = time.time()
        if self._tg_bot_id > 0 and now < self._tg_bot_cache_until:
            return self._tg_bot_id
        me = self._telegram_api("getMe", {})
        bid = _i((me or {}).get("id"), 0)
        if bid <= 0:
            raise ValueError("Could not resolve bot identity from Telegram.")
        self._tg_bot_id = bid
        self._tg_bot_cache_until = now + 3600
        return bid



    def _extract_public_chat_ref(self, link) -> str:
        norm = self._norm_link(link)
        m = re.match(
            r"^https?:\/\/t\.me\/([A-Za-z0-9_]+)(?:[\/?#].*)?$", norm, flags=re.I
        )
        if not m:
            return ""
        slug = str(m.group(1) or "").strip()
        if not slug:
            return ""
        if slug.lower() in {
            "joinchat",
            "c",
            "s",
            "share",
            "addstickers",
            "addemoji",
            "iv",
        }:
            return ""
        if not re.fullmatch(r"[A-Za-z0-9_]{4,64}", slug):
            return ""
        return f"@{slug}"



    def _assert_bot_is_channel_admin(self, link):
        chat_ref = self._extract_public_chat_ref(link)
        if not chat_ref:
            raise ValueError("Use a public channel link like https://t.me/channelname")
        try:
            bot_id = self._get_bot_id()
            member = self._telegram_api(
                "getChatMember", {"chat_id": chat_ref, "user_id": bot_id}
            )
        except ValueError:
            raise ValueError("Bot is not admin in this channel/group.")
        status = str((member or {}).get("status") or "").lower()
        if status not in {"administrator", "creator"}:
            raise ValueError("Bot is not admin in this channel/group.")



    def _assert_user_joined_channel(self, link, uid):
        chat_ref = self._extract_public_chat_ref(link)
        if not chat_ref:
            raise ValueError("Campaign channel link is invalid or not public.")
        user_id = _i(uid, 0)
        if user_id <= 0:
            raise ValueError("User id missing.")
        try:
            member = self._telegram_api(
                "getChatMember", {"chat_id": chat_ref, "user_id": user_id}
            )
        except ValueError as e:
            msg = str(e).lower()
            if (
                "member list is inaccessible" in msg
                or "not enough rights" in msg
                or "forbidden" in msg
                or "bot is not a member" in msg
                or "bot was kicked" in msg
            ):
                raise ValueError("Bot is not admin in this channel/group.")
            raise
        status = str((member or {}).get("status") or "").lower()
        if status not in {"member", "administrator", "creator"}:
            raise ValueError("Join the Telegram channel first, then claim reward.")



    def _ensure_tg_user(self, c, user_id: int):

        row = c.execute("SELECT 1 FROM tg_users WHERE user_id=?", (user_id,)).fetchone()

        if row:

            return

        now = _iso()

        c.execute(

            "INSERT INTO tg_users(user_id,created_at,last_active) VALUES(?,?,?)",

            (user_id, now, now),

        )



    def _touch_tg_shadow_user(self, c, uid: str, profile=None):

        user_id = _i(uid, 0)

        if user_id <= 0:

            return

        prof = profile if isinstance(profile, dict) else {}

        full_name = str(prof.get("name") or "").strip()[:128]

        username = str(prof.get("username") or "").replace("@", "").strip()[:64]

        now = _iso()

        row = c.execute("SELECT 1 FROM tg_users WHERE user_id=?", (user_id,)).fetchone()

        if not row:

            c.execute(

                "INSERT INTO tg_users(user_id,username,full_name,created_at,last_active) VALUES(?,?,?,?,?)",

                (user_id, username, full_name, now, now),

            )

            return

        c.execute(

            "UPDATE tg_users SET username=?,full_name=?,last_active=? WHERE user_id=?",

            (username, full_name, now, user_id),

        )



    async def register_user(self, user_id, username, full_name, referrer_id=None):

        with self._lock, closing(self._conn()) as c:

            now = _iso()

            now_ms = _ms()

            row = c.execute(

                "SELECT referrer_id FROM tg_users WHERE user_id=?", (user_id,)

            ).fetchone()

            is_new = row is None

            stored_referrer_id = None



            if is_new:

                c.execute(

                    "INSERT INTO tg_users(user_id,username,full_name,referrer_id,created_at,last_active) VALUES(?,?,?,?,?,?)",

                    (user_id, username or "", full_name or "", referrer_id, now, now),

                )

                stored_referrer_id = referrer_id

            else:

                c.execute(

                    "UPDATE tg_users SET username=?,full_name=?,last_active=? WHERE user_id=?",

                    (username or "", full_name or "", now, user_id),

                )

                if referrer_id and referrer_id != user_id and not row["referrer_id"]:

                    c.execute(

                        "UPDATE tg_users SET referrer_id=? WHERE user_id=?",

                        (referrer_id, user_id),

                    )

                    stored_referrer_id = referrer_id



            # Sync referrer_id to web_users state if set

            if stored_referrer_id and stored_referrer_id != user_id:

                try:

                    user_id_str = str(user_id)

                    referrer_str = str(stored_referrer_id)

                    # Use _get_state to ensure state exists and is properly initialized

                    web_state = self._get_state(c, user_id_str)

                    web_state["referrerId"] = referrer_str

                    self._save_state(c, user_id_str, web_state)

                    print(

                        f"INFO: Synced referrer {referrer_str} to web_users for user {user_id_str}",

                        flush=True,

                    )

                except Exception as exc:

                    print(

                        f"ERROR: Failed to sync referrer_id to web_users for user {user_id}: {exc}",

                        flush=True,

                    )



            c.commit()

            return is_new



    async def pre_register_web_referral(

        self, referrer_id: int, user_id: int, user_name: str = ""

    ):

        """Mark the referral in web_users so web app won't send a duplicate notification."""

        owner = str(referrer_id)

        uid = str(user_id)

        if not owner or owner == uid:

            return

        with self._lock, closing(self._conn()) as c:

            c.execute("BEGIN")

            try:

                owner_state = self._get_state(c, owner)

                refs = owner_state["referrals"]

                now = _ms()

                e = self._find_ref(refs, uid)

                if not e:

                    e = {

                        "userId": uid,

                        "name": str(user_name or f"Farmer {uid[-4:]}").strip(),

                        "date": datetime.fromtimestamp(

                            now / 1000, tz=timezone.utc

                        ).strftime("%d %b %Y"),

                        "earned": 0,

                        "photo": "",

                        "joinedAt": now,

                        "lastTs": now,

                    }

                    refs.insert(0, e)

                    refs.sort(key=lambda x: _i(x.get("lastTs"), 0), reverse=True)

                    _trim(refs, 120)

                    self._save_state(c, owner, owner_state)

                c.commit()

            except Exception as exc:

                c.rollback()

                print(

                    f"ERROR: Failed to pre-register web referral for referrer={referrer_id}, user={user_id}: {exc}",

                    flush=True,

                )



    async def add_referral_bonus(self, referrer_id: int, bonus_amount: float = 50.0):

        with self._lock, closing(self._conn()) as c:

            self._ensure_tg_user(c, referrer_id)

            c.execute(

                "UPDATE tg_users SET referral_count=referral_count+1, referral_earnings=referral_earnings+?, balance=balance+?, last_active=? WHERE user_id=?",

                (bonus_amount, bonus_amount, _iso(), referrer_id),

            )

            c.commit()



    # ═══════════════════════════════════════════════════════════════════════════════

    # Bonus Deposit Functions

    # ═══════════════════════════════════════════════════════════════════════════════



    async def create_bonus_deposit(

        self, 

        user_id: int, 

        ton_amount: float, 

        bonus_percentage: float = 50.0,

        notes: str = ""

    ) -> int:

        """Create a new bonus deposit request"""

        with self._lock, closing(self._conn()) as c:

            # Calculate banana amounts

            banana_amount = ton_amount * TON_TO_BANANA

            bonus_amount = banana_amount * (bonus_percentage / 100.0)

            total_banana = banana_amount + bonus_amount



            # Insert bonus deposit record

            c.execute(

                """

                INSERT INTO bonus_deposits 

                (user_id, ton_amount, banana_amount, bonus_percentage, total_banana, status, created_at, notes)

                VALUES (?, ?, ?, ?, ?, 'pending', ?, ?)

                """,

                (user_id, ton_amount, banana_amount, bonus_percentage, total_banana, _iso(), notes)

            )

            deposit_id = _i(c.execute("SELECT last_insert_rowid()").fetchone()[0], 0)

            c.commit()

            return deposit_id

    async def verify_and_process_deposit(self, user_id: int, tx_hash: str, ton_amount: float, comment: str = "") -> dict:
        """Verify and process a deposit from frontend"""
        with self._lock, closing(self._conn()) as c:
            # Check if this transaction was already processed
            existing = c.execute(
                "SELECT id, status FROM bonus_deposits WHERE user_id = ? AND tx_hash = ? LIMIT 1",
                (user_id, tx_hash)
            ).fetchone()
            
            if existing:
                status = existing["status"] if isinstance(existing, dict) else existing[1]
                if status == "completed":
                    raise ValueError("Transaction already processed")
                elif status == "pending":
                    raise ValueError("Transaction is pending approval")
            
            # Validate ton_amount
            if not isinstance(ton_amount, (int, float)) or ton_amount <= 0:
                raise ValueError("Invalid TON amount")
            if ton_amount > 1000:
                raise ValueError("TON amount exceeds maximum limit")
            
            # Calculate banana from TON (10,000 banana per TON)
            banana_amount = int(ton_amount * TON_TO_BANANA)
            if banana_amount <= 0:
                raise ValueError("Calculated banana amount is invalid")
            
            # TODO: Verify tx_hash on TON blockchain
            # For now, this marks it as pending for admin approval
            # In production, integrate with TON Center API or similar to verify transaction
            
            # Create deposit record
            now = _iso()
            c.execute(
                """INSERT INTO bonus_deposits 
                (user_id, ton_amount, total_banana, tx_hash, comment, status, created_at) 
                VALUES (?, ?, ?, ?, ?, 'pending', ?)""",
                (user_id, ton_amount, banana_amount, tx_hash, comment, now)
            )
            
            deposit_id = _i(c.execute("SELECT last_insert_rowid()").fetchone()[0], 0)
            c.commit()
            
            return {
                "depositId": deposit_id,
                "status": "pending",
                "amount": banana_amount,
                "message": "Deposit submitted for verification. Approval pending admin review."
            }


    async def get_pending_bonus_deposits(self, limit: int = 10) -> list:

        """Get pending bonus deposits"""

        with self._lock, closing(self._conn()) as c:

            rows = c.execute(

                """

                SELECT bd.*, t.username, t.full_name 

                FROM bonus_deposits bd

                LEFT JOIN tg_users t ON bd.user_id = t.user_id

                WHERE bd.status = 'pending'

                ORDER BY bd.created_at DESC

                LIMIT ?

                """,

                (limit,)

            ).fetchall()

            return [dict(row) for row in rows]



    async def approve_bonus_deposit(self, deposit_id: int, admin_id: int) -> bool:

        """Approve a bonus deposit and add banana to user balance"""

        with self._lock, closing(self._conn()) as c:

            # Get deposit details

            deposit = c.execute(

                "SELECT * FROM bonus_deposits WHERE id = ? AND status = 'pending'",

                (deposit_id,)

            ).fetchone()



            if not deposit:

                return False



            user_id = deposit["user_id"]

            total_banana = deposit["total_banana"]



            # Update deposit status

            c.execute(

                "UPDATE bonus_deposits SET status = 'approved', processed_at = ?, processed_by = ? WHERE id = ?",

                (_iso(), admin_id, deposit_id)

            )



            # Add banana to user balance

            c.execute(

                "UPDATE tg_users SET balance = balance + ?, last_active = ? WHERE user_id = ?",

                (total_banana, _iso(), user_id)

            )



            # Also update web_users state

            try:

                user_id_str = str(user_id)

                web_state = self._get_state(c, user_id_str)

                if "user" in web_state and isinstance(web_state["user"], dict):

                    current_banana = _n(web_state["user"].get("banana", 0), 0)
                    web_state["user"]["banana"] = current_banana + total_banana

                    self._save_state(c, user_id_str, web_state)

            except Exception as exc:

                print(f"Warning: Failed to update web state for bonus deposit: {exc}")



            c.commit()

            return True



    async def reject_bonus_deposit(self, deposit_id: int, admin_id: int, reason: str = "") -> bool:

        """Reject a bonus deposit"""

        with self._lock, closing(self._conn()) as c:

            # Update deposit status

            c.execute(

                "UPDATE bonus_deposits SET status = 'rejected', processed_at = ?, processed_by = ?, notes = ? WHERE id = ?",

                (_iso(), admin_id, reason, deposit_id)

            )

            c.commit()

            return True



    async def get_bonus_deposit_stats(self) -> dict:

        """Get bonus deposit statistics"""

        with self._lock, closing(self._conn()) as c:

            stats = {}



            # Total pending

            pending = c.execute(

                "SELECT COUNT(*) as count, COALESCE(SUM(total_banana), 0) as total FROM bonus_deposits WHERE status = 'pending'"

            ).fetchone()

            stats["pending_count"] = pending["count"]

            stats["pending_total_banana"] = pending["total"]



            # Total approved

            approved = c.execute(

                "SELECT COUNT(*) as count, COALESCE(SUM(total_banana), 0) as total FROM bonus_deposits WHERE status = 'approved'"

            ).fetchone()

            stats["approved_count"] = approved["count"]

            stats["approved_total_banana"] = approved["total"]



            # Total rejected

            rejected = c.execute(

                "SELECT COUNT(*) as count FROM bonus_deposits WHERE status = 'rejected'"

            ).fetchone()

            stats["rejected_count"] = rejected["count"]



            return stats



    async def get_referral_count(self, user_id):

        with self._lock, closing(self._conn()) as c:

            self._ensure_tg_user(c, user_id)

            r = c.execute(

                "SELECT referral_count FROM tg_users WHERE user_id=?", (user_id,)

            ).fetchone()

            c.commit()

            return _i(r["referral_count"] if r else 0)



    async def get_referral_earnings(self, user_id):

        with self._lock, closing(self._conn()) as c:

            self._ensure_tg_user(c, user_id)

            r = c.execute(

                "SELECT referral_earnings FROM tg_users WHERE user_id=?", (user_id,)

            ).fetchone()

            c.commit()

            return _i(r["referral_earnings"] if r else 0)



    async def get_last_bonus_claim(self, user_id):

        with self._lock, closing(self._conn()) as c:

            self._ensure_tg_user(c, user_id)

            r = c.execute(

                "SELECT last_bonus_claim FROM tg_users WHERE user_id=?", (user_id,)

            ).fetchone()

            c.commit()

            raw = r["last_bonus_claim"] if r else None

            if not raw:

                return None

            try:

                dt = datetime.fromisoformat(raw)

                return (

                    dt.astimezone(timezone.utc).replace(tzinfo=None)

                    if dt.tzinfo

                    else dt

                )

            except Exception:

                return None



    async def claim_daily_bonus(self, user_id, amount):

        with self._lock, closing(self._conn()) as c:

            self._ensure_tg_user(c, user_id)

            r = c.execute(

                "SELECT login_streak,last_bonus_claim FROM tg_users WHERE user_id=?",

                (user_id,),

            ).fetchone()

            streak = _i(r["login_streak"] if r else 0)

            today = datetime.now(timezone.utc).date()

            new_streak = 1

            raw = r["last_bonus_claim"] if r else None

            if raw:

                try:

                    dt = datetime.fromisoformat(raw)

                    d = (dt.astimezone(timezone.utc) if dt.tzinfo else dt).date()

                    if d == today:

                        new_streak = max(1, streak)

                    elif d == today - timedelta(days=1):

                        new_streak = max(1, streak + 1)

                except Exception:

                    pass

            c.execute(

                "UPDATE tg_users SET balance=balance+?,login_streak=?,last_bonus_claim=?,last_active=? WHERE user_id=?",

                (amount, new_streak, _iso(), _iso(), user_id),

            )

            c.commit()



    async def get_login_streak(self, user_id):

        with self._lock, closing(self._conn()) as c:

            self._ensure_tg_user(c, user_id)

            r = c.execute(

                "SELECT login_streak FROM tg_users WHERE user_id=?", (user_id,)

            ).fetchone()

            c.commit()

            return _i(r["login_streak"] if r else 0)



    async def get_stats(self):

        with self._lock, closing(self._conn()) as c:

            today = datetime.now(timezone.utc).date().isoformat()

            week_ago = (datetime.now(timezone.utc) - timedelta(days=7)).isoformat()

            total_users = _i(

                c.execute("SELECT COUNT(*) c FROM tg_users").fetchone()["c"]

            )

            active_today = _i(

                c.execute(

                    "SELECT COUNT(*) c FROM tg_users WHERE DATE(last_active)=DATE(?)",

                    (today,),

                ).fetchone()["c"]

            )

            new_this_week = _i(

                c.execute(

                    "SELECT COUNT(*) c FROM tg_users WHERE created_at>=?", (week_ago,)

                ).fetchone()["c"]

            )

            total_referrals = _i(

                c.execute(

                    "SELECT COALESCE(SUM(referral_count),0) c FROM tg_users"

                ).fetchone()["c"]

            )



            # Web users tablosundan toplam banana ve coins hesapla

            web_stats = c.execute(

                "SELECT COALESCE(SUM(CAST(json_extract(state_json, '$.user.banana') AS INTEGER)),0) as total_banana, "

                "COALESCE(SUM(CAST(json_extract(state_json, '$.user.coins') AS INTEGER)),0) as total_coins "

                "FROM web_users"

            ).fetchone()



            p = c.execute(

                "SELECT COUNT(*) c,COALESCE(SUM(amount),0) s FROM withdrawals WHERE status='pending'"

            ).fetchone()

            a = c.execute(

                "SELECT COUNT(*) c,COALESCE(SUM(amount),0) s FROM withdrawals WHERE status='approved'"

            ).fetchone()

            c.commit()

            return {

                "total_users": total_users,

                "active_today": active_today,

                "new_this_week": new_this_week,

                "total_games": 0,

                "total_referrals": total_referrals,

                "pending_withdrawals": _i(p["c"]),

                "pending_amount": _n(p["s"]),

                "approved_withdrawals": _i(a["c"]),

                "total_paid": _n(a["s"]),

                "total_banana": _i(web_stats["total_banana"]),

                "total_coins": _i(web_stats["total_coins"]),

                "daily_active_rate": round(

                    (active_today / max(total_users, 1)) * 100, 1

                ),

                "avg_banana_per_user": round(

                    _i(web_stats["total_banana"]) / max(total_users, 1), 2

                ),

            }



    async def get_pending_withdrawals(self, limit=10):

        with self._lock, closing(self._conn()) as c:

            rows = c.execute(

                """

                SELECT w.id,w.user_id,w.amount,w.wallet,w.created_at,u.full_name,u.username,w.source,w.coin_amount,w.web_uid

                FROM withdrawals w LEFT JOIN tg_users u ON u.user_id=w.user_id

                WHERE w.status='pending' ORDER BY w.created_at ASC LIMIT ?

                """,

                (max(1, _i(limit, 10)),),

            ).fetchall()

            c.commit()

            out = []

            for r in rows:

                try:

                    dt = datetime.fromisoformat(r["created_at"])

                    if dt.tzinfo:

                        dt = dt.astimezone(timezone.utc).replace(tzinfo=None)

                except Exception:

                    dt = datetime.now(timezone.utc).replace(tzinfo=None)

                out.append(

                    {

                        "id": _i(r["id"]),

                        "user_id": _i(r["user_id"]),

                        "amount": _n(r["amount"]),

                        "coin_amount": _n(r["coin_amount"]),

                        "wallet": r["wallet"] or "",

                        "full_name": r["full_name"] or "Unknown",

                        "username": r["username"] or "",

                        "source": str(r["source"] or "tg"),

                        "web_uid": str(r["web_uid"] or ""),

                        "created_at": dt,

                    }

                )

            return out



    async def approve_withdrawal(self, withdrawal_id):

        return self._set_withdraw_status(withdrawal_id, "approved")



    async def reject_withdrawal(self, withdrawal_id):

        return self._set_withdraw_status(withdrawal_id, "rejected")



    def _set_withdraw_status(self, wid, status):

        with self._lock, closing(self._conn()) as c:

            r = c.execute(

                "SELECT id,user_id,amount,wallet,source,coin_amount,web_uid FROM withdrawals WHERE id=? AND status='pending'",

                (wid,),

            ).fetchone()

            if not r:

                c.commit()

                return None

            c.execute(

                "UPDATE withdrawals SET status=?,processed_at=? WHERE id=?",

                (status, _iso(), wid),

            )

            src = str(r["source"] or "tg")

            web_uid = str(r["web_uid"] or "")

            if src == "web" and web_uid:

                self._set_web_withdraw_status(c, web_uid, _i(r["id"]), status)

            c.commit()

            return {

                "id": _i(r["id"]),

                "user_id": _i(r["user_id"]),

                "amount": _n(r["amount"]),

                "coin_amount": _n(r["coin_amount"]),

                "wallet": r["wallet"] or "",

                "source": src,

                "web_uid": web_uid,

            }



    async def refund_withdrawal(self, user_id, amount):

        with self._lock, closing(self._conn()) as c:

            self._ensure_tg_user(c, user_id)

            c.execute(

                "UPDATE tg_users SET balance=balance+?,last_active=? WHERE user_id=?",

                (amount, _iso(), user_id),

            )

            c.commit()



    async def refund_web_withdrawal(self, web_uid, coin_amount):

        uid = _uid(web_uid)

        refund = max(0, _n(coin_amount, 0))

        if not uid or refund <= 0:

            return

        with self._lock, closing(self._conn()) as c:

            s = self._get_state(c, uid)

            u = s["user"]

            u["coins"] = _n(u.get("coins"), 0) + refund

            s["balanceLog"].insert(

                0, {"type": "withdrawRefund", "coins": refund, "ts": _ms()}

            )

            _trim(s["balanceLog"], 120)

            self._save_state(c, uid, s)

            c.commit()



    def get_bonus_status(self):

        """Get current bonus status from database"""

        with self._lock, closing(self._conn()) as c:

            # Aktif bonus'ı kontrol et

            try:

                bonus = self._get_active_bonus_campaign(c)

            except Exception as e:

                # Tablo yoksa veya hata olursa None döndür

                print(f"[DEBUG] Bonus query error: {e}")

                bonus = None



            if bonus:

                print(f"[DEBUG] Active bonus found: {bonus['multiplier']}x until {bonus['end_time']}")

                return {

                    'active': True,

                    'multiplier': bonus['multiplier'],

                    'hours': bonus['duration_hours'],

                    'end_time': bonus['end_time']

                }

            else:

                print("[DEBUG] No active bonus found in database")

                return {

                    'active': False,

                    'multiplier': 1.0,

                    'hours': 0,

                    'end_time': None

                }



    def _get_active_bonus_campaign(self, c):

        """Return latest active campaign using robust datetime parsing."""

        try:

            return c.execute(
                """
                SELECT multiplier, duration_hours, end_time
                FROM bonus_campaigns
                WHERE status = 'active'
                  AND datetime(replace(replace(end_time, 'T', ' '), 'Z', '')) > datetime('now')
                ORDER BY datetime(replace(replace(created_at, 'T', ' '), 'Z', '')) DESC
                LIMIT 1
                """
            ).fetchone()

        except Exception:

            return None



    def create_bonus_campaign(self, multiplier: float, duration_hours: int, activated_by: str = "system"):

        """Create a new bonus campaign"""

        with self._lock, closing(self._conn()) as c:

            end_time = (datetime.now(timezone.utc) + timedelta(hours=duration_hours)).isoformat()

            c.execute(

                """INSERT INTO bonus_campaigns 

                   (multiplier, duration_hours, end_time, status, created_at, activated_by, activated_at)

                   VALUES (?, ?, ?, 'active', ?, ?, ?)""",

                (multiplier, duration_hours, end_time, datetime.now(timezone.utc).isoformat(), activated_by, datetime.now(timezone.utc).isoformat())

            )

            c.commit()

            print(f"[DEBUG] Created bonus campaign: {multiplier}x for {duration_hours} hours")

            return True



    def activate_demo_bonus(self):

        """Legacy test helper disabled in production."""

        print("[DEBUG] activate_demo_bonus is disabled; use real bonus campaign data.")
        return False



    async def get_all_users(self):

        """Get all web users for broadcast functionality"""

        with self._lock, closing(self._conn()) as c:

            rows = c.execute("SELECT uid FROM web_users ORDER BY uid").fetchall()

            c.commit()

            return [{"uid": str(r["uid"])} for r in rows]



    async def get_all_user_ids(self):

        with self._lock, closing(self._conn()) as c:

            rows = c.execute("SELECT user_id FROM tg_users ORDER BY user_id").fetchall()

            c.commit()

            return [_i(r["user_id"]) for r in rows]



    async def get_web_users_page(self, page: int = 0, per_page: int = 10):

        offset = max(0, page) * per_page

        with self._lock, closing(self._conn()) as c:

            total = _i(c.execute("SELECT COUNT(*) c FROM web_users").fetchone()["c"])

            rows = c.execute(

                "SELECT uid, state_json, updated_at FROM web_users ORDER BY updated_at DESC LIMIT ? OFFSET ?",

                (per_page, offset),

            ).fetchall()

            c.commit()

            users = []

            now = _ms()

            for r in rows:

                try:

                    uid = str(r["uid"])

                    s = self._norm_state(_loads(r["state_json"], {}), uid)

                    snap = self._storage_snapshot(s, now)

                    u = s.get("user", {})

                    p = s.get("profile", {})

                    users.append(

                        {

                            "uid": uid,

                            "name": str(p.get("name") or f"Farmer {uid[-4:]}").strip()[

                                :40

                            ],

                            "username": str(p.get("username") or "").strip()[:40],

                            "banana": max(0, _n(u.get("banana"), 0)),

                            "coins": max(0, _n(u.get("coins"), 0)),

                            "miningRate": max(0, _n(u.get("miningRate"), 0)),

                            "effectiveDailyRate": max(0, snap["daily_rate"]),

                            "tankAccrued": max(0, snap["stored_tank"]),

                            "tankLevel": max(1, _i(u.get("tankLevel"), 1)),

                            "monkeyLevel": max(1, _i(u.get("monkeyLevel"), 1)),

                            "updated_at": _i(r["updated_at"], 0),

                        }

                    )

                except Exception:

                    continue

            return {"users": users, "total": total, "page": page, "per_page": per_page}



    async def get_user_info(self, uid: str):

        uid = _uid(uid)

        if not uid:

            return None

        with self._lock, closing(self._conn()) as c:

            r = c.execute(

                "SELECT state_json, updated_at FROM web_users WHERE uid=?", (uid,)

            ).fetchone()

            c.commit()

            if not r:

                return None

            s = self._norm_state(_loads(r["state_json"], {}), uid)

            snap = self._storage_snapshot(s, _ms())

            u = s.get("user", {})

            p = s.get("profile", {})

            return {

                "uid": uid,

                "name": str(p.get("name") or f"Farmer {uid[-4:]}").strip()[:60],

                "username": str(p.get("username") or "").strip()[:60],

                "banana": max(0, _n(u.get("banana"), 0)),

                "coins": max(0, _n(u.get("coins"), 0)),

                "miningRate": max(0, _n(u.get("miningRate"), 0)),

                "effectiveDailyRate": max(0, snap["daily_rate"]),

                "tankAccrued": max(0, snap["stored_tank"]),

                "tankLevel": max(1, _i(u.get("tankLevel"), 1)),

                "monkeyLevel": max(1, _i(u.get("monkeyLevel"), 1)),

                "totalEarned": max(0, _n(u.get("totalEarned"), 0)),

                "updated_at": _i(r["updated_at"], 0),

            }



    async def get_meta_value(self, key: str, default=None):

        meta_key = str(key or "").strip()

        if not meta_key:

            return default

        with self._lock, closing(self._conn()) as c:

            row = c.execute(

                "SELECT value_json FROM web_meta WHERE key=?", (meta_key,)

            ).fetchone()

            c.commit()

            if not row:

                return default

            return _loads(row["value_json"], default)



    async def set_meta_value(self, key: str, value) -> None:

        meta_key = str(key or "").strip()

        if not meta_key:

            return

        with self._lock, closing(self._conn()) as c:

            c.execute(

                """

                INSERT INTO web_meta(key,value_json,updated_at) VALUES(?,?,?)

                ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json,updated_at=excluded.updated_at

                """,

                (meta_key, _dumps(value), _ms()),

            )

            c.commit()



    async def add_banana_to_user(self, uid: str, amount: float):

        uid = _uid(uid)

        amount = max(0.0, float(amount))

        if not uid or amount <= 0:

            return None

        with self._lock, closing(self._conn()) as c:

            s = self._get_state(c, uid)

            u = s["user"]

            u["banana"] = max(0, _n(u.get("banana"), 0)) + amount

            u["totalEarned"] = max(0, _n(u.get("totalEarned"), 0)) + amount

            now = _ms()

            s["balanceLog"].insert(

                0, {"type": "adminGrant", "amount": amount, "ts": now}

            )

            _trim(s["balanceLog"], 120)

            self._save_state(c, uid, s)

            c.commit()

            return {

                "uid": uid,

                "banana": u["banana"],

                "name": str(

                    s.get("profile", {}).get("name") or f"Farmer {uid[-4:]}"

                ).strip(),

            }



    # ---------- Normal Leaderboard ----------



    def _get_normal_leaderboard_sync(self, c, uid: str) -> dict:

        """Returns top-20 users for banana, referrals, and coins. Called within lock."""

        rows = c.execute("SELECT uid, state_json FROM web_users").fetchall()

        banana_list, ref_list, coin_list = [], [], []

        for r in rows:

            try:

                s = _loads(r["state_json"], {})

                u = s.get("user", {})

                p = s.get("profile", {})

                rid = str(r["uid"])

                name = str(p.get("name") or f"Farmer {rid[-4:]}").strip()[:32]

                username = str(p.get("username") or "").strip()[:32]

                photo = str(p.get("photo") or "").strip()[:300]

                base = {"uid": rid, "name": name, "username": username, "photo": photo}

                banana_list.append({**base, "value": max(0.0, _n(u.get("totalEarned"), 0.0))})

                ref_list.append({**base, "value": float(len(s.get("referrals", [])))})

                coin_list.append({**base, "value": max(0.0, _n(u.get("coins"), 0.0))})

            except Exception:

                continue



        def rank_and_slice(lst, me_uid, n=20):

            lst.sort(key=lambda x: x["value"], reverse=True)

            my_rank, my_val = None, 0.0

            for i, e in enumerate(lst):

                e["rank"] = i + 1

                if e["uid"] == me_uid:

                    my_rank, my_val = i + 1, e["value"]

            top = []

            for e in lst[:n]:

                entry = dict(e)

                entry["isMe"] = (e["uid"] == me_uid)

                top.append(entry)

            return top, my_rank, my_val



        banana_top, brank, bval = rank_and_slice(banana_list, uid)

        ref_top, rrank, rval = rank_and_slice(ref_list, uid)

        coin_top, crank, cval = rank_and_slice(coin_list, uid)

        return {

            "banana": {"top": banana_top, "myRank": brank, "myValue": bval},

            "referral": {"top": ref_top, "myRank": rrank, "myValue": rval},

            "coin": {"top": coin_top, "myRank": crank, "myValue": cval},

        }



    # ---------- Competition system ----------



    def _comp_leaderboard_sync(self, c, comp) -> list:

        """Returns sorted leaderboard for competition. Called within lock."""

        if not comp:

            return []

        comp_type = str(comp["type"] or "referral")

        start_ts = int(comp["start_ts"] or 0)

        rows = c.execute("SELECT uid, state_json FROM web_users").fetchall()

        entries = []

        for r in rows:

            try:

                s = _loads(r["state_json"], {})

                u = s.get("user", {})

                p = s.get("profile", {})

                uid = str(r["uid"])

                if comp_type == "referral":

                    refs = s.get("referrals", [])

                    value = sum(

                        1 for ref in refs

                        if isinstance(ref, dict) and _i(ref.get("lastTs", 0), 0) >= start_ts

                    )

                elif comp_type == "banana":

                    value = max(0.0, _n(u.get("totalEarned"), 0.0))

                elif comp_type == "coin":

                    value = max(0.0, _n(u.get("coins"), 0.0))

                else:

                    value = 0.0

                entries.append({

                    "uid": uid,

                    "name": str(p.get("name") or f"Farmer {uid[-4:]}").strip()[:32],

                    "username": str(p.get("username") or "").strip()[:32],

                    "photo": str(p.get("photo") or "").strip()[:300],

                    "value": value,

                })

            except Exception:

                continue

        entries.sort(key=lambda x: x["value"], reverse=True)

        for i, e in enumerate(entries):

            e["rank"] = i + 1

        return entries



    def _get_competition_data_sync(self, c, uid: str) -> dict:

        """Get full competition data for API response."""

        comp_row = c.execute(

            "SELECT * FROM competitions WHERE status='active' ORDER BY id DESC LIMIT 1"

        ).fetchone()

        comp = None

        leaderboard = []

        my_rank = None

        my_value = 0

        if comp_row:

            comp_dict = dict(comp_row)

            all_entries = self._comp_leaderboard_sync(c, comp_dict)

            for e in all_entries:

                if e["uid"] == uid:

                    my_rank = e["rank"]

                    my_value = e["value"]

                    break

            top = []

            for e in all_entries[:20]:

                entry = dict(e)

                entry["isMe"] = (e["uid"] == uid)

                top.append(entry)

            leaderboard = top

            comp = {

                "id": comp_dict["id"],

                "type": comp_dict["type"],

                "title": comp_dict["title"],

                "prize_1": comp_dict["prize_1"],

                "prize_2": comp_dict["prize_2"],

                "prize_3": comp_dict["prize_3"],

                "start_ts": comp_dict["start_ts"],

                "status": comp_dict["status"],

            }

        history_rows = c.execute(

            "SELECT * FROM competitions WHERE status='ended' ORDER BY id DESC LIMIT 3"

        ).fetchall()

        history = []

        for h in history_rows:

            hw = _loads(str(h["winner_json"] or "[]"), [])

            history.append({

                "id": h["id"],

                "type": h["type"],

                "title": h["title"],

                "prize_1": h["prize_1"],

                "prize_2": h["prize_2"],

                "prize_3": h["prize_3"],

                "end_ts": h["end_ts"],

                "winners": hw[:3],

            })

        return {

            "competition": comp,

            "leaderboard": leaderboard,

            "myRank": my_rank,

            "myValue": my_value,

            "history": history,

        }



    async def create_competition(

        self,

        comp_type: str,

        prize_1: float,

        prize_2: float,

        prize_3: float,

        admin_id: int = 0,

    ) -> dict:

        """Create a new competition. Ends any existing active one first."""

        comp_type = str(comp_type or "referral").strip().lower()

        if comp_type not in ("referral", "banana", "coin"):

            raise ValueError(

                f"Invalid type '{comp_type}'. Use: referral, banana, coin"

            )

        prize_1 = max(0.0, float(prize_1))

        prize_2 = max(0.0, float(prize_2))

        prize_3 = max(0.0, float(prize_3))

        type_labels = {

            "referral": "🤝 Referral Championship",

            "banana": "🍌 Banana Harvest",

            "coin": "🪙 Coin Rush",

        }

        title = type_labels.get(comp_type, "🏆 Competition")

        now = _ms()

        with self._lock, closing(self._conn()) as c:

            c.execute("BEGIN")

            try:

                active = c.execute(

                    "SELECT id FROM competitions WHERE status='active' ORDER BY id DESC LIMIT 1"

                ).fetchone()

                if active:

                    c.execute(

                        "UPDATE competitions SET status='ended', end_ts=? WHERE id=?",

                        (now, active["id"]),

                    )

                c.execute(

                    """INSERT INTO competitions(type,title,prize_1,prize_2,prize_3,start_ts,status,created_by)

                    VALUES(?,?,?,?,?,?,'active',?)""",

                    (comp_type, title, prize_1, prize_2, prize_3, now, int(admin_id)),

                )

                comp_id = c.execute("SELECT last_insert_rowid()").fetchone()[0]

                c.commit()

                return {

                    "id": comp_id,

                    "type": comp_type,

                    "title": title,

                    "prize_1": prize_1,

                    "prize_2": prize_2,

                    "prize_3": prize_3,

                }

            except Exception:

                c.rollback()

                raise



    async def end_competition_and_distribute(self, admin_id: int = 0) -> dict:

        """End the active competition and record winners."""

        now = _ms()

        with self._lock, closing(self._conn()) as c:

            active = c.execute(

                "SELECT * FROM competitions WHERE status='active' ORDER BY id DESC LIMIT 1"

            ).fetchone()

            if not active:

                raise ValueError("No active competition to end.")

            comp_dict = dict(active)

            all_entries = self._comp_leaderboard_sync(c, comp_dict)

            winners = all_entries[:3]

            winner_json = _dumps(winners)

            c.execute("BEGIN")

            try:

                c.execute(

                    "UPDATE competitions SET status='ended', end_ts=?, winner_json=? WHERE id=?",

                    (now, winner_json, comp_dict["id"]),

                )

                prizes = [comp_dict["prize_1"], comp_dict["prize_2"], comp_dict["prize_3"]]

                for i, winner in enumerate(winners[:3]):

                    prize_ton = prizes[i] if i < len(prizes) else 0

                    if prize_ton > 0 and winner.get("uid"):

                        s = self._get_state(c, winner["uid"])

                        s["balanceLog"].insert(0, {

                            "type": "competitionPrize",

                            "rank": i + 1,

                            "prizeType": "TON",

                            "prize": prize_ton,

                            "compType": comp_dict["type"],

                            "ts": now,

                        })

                        _trim(s["balanceLog"], 120)

                        self._save_state(c, winner["uid"], s)

                c.commit()

            except Exception:

                c.rollback()

                raise

            return {

                "comp": comp_dict,

                "winners": winners[:3],

                "prizes": prizes[:3],

            }



    async def get_active_competition(self) -> dict | None:

        """Returns the current active competition or None."""

        with self._lock, closing(self._conn()) as c:

            row = c.execute(

                "SELECT * FROM competitions WHERE status='active' ORDER BY id DESC LIMIT 1"

            ).fetchone()

            return dict(row) if row else None



    # ---------- Web app state storage ----------

    def _default_state(self, uid: str):

        now = _ms()

        suf = uid[-4:] if uid else "0000"

        return {

            "user": {

                "id": uid,

                "banana": 0,

                "coins": 0,

                "miningRate": 0,

                "totalEarned": 0,

                "machines": {},

                "tankLevel": 1,

                "monkeyLevel": 1,

                "hasDeposited": False,

                "freeWdUsed": False,

                "tonBalance": 0,

                "tankAccrued": 0,

                "lastCollectAt": 0,

                "lastRateUpdateAt": now,

            },

            "profile": {

                "name": f"Farmer {suf}",

                "username": f"user_{uid}",

                "photo": "",

            },

            "settings": {"lang": "en", "locale": "en", "tz": "", "tzOffsetMin": 0},

            "referrerId": "",

            "referrals": [],

            "exchHistory": [],

            "wdHistory": [],

            "balanceLog": [],

            "completedTasks": [],

            "createdTasks": [],

            "ad": self._default_ad_state(),

            "pendingDeposit": None,

            "meta": {"createdAt": now, "updatedAt": now},

        }



    def _norm_state(self, s, uid: str):

        if not isinstance(s, dict):

            s = {}

        s.setdefault("user", {})

        s.setdefault("profile", {})

        s.setdefault("settings", {})

        s.setdefault("referrerId", "")

        s.setdefault("referrals", [])

        s.setdefault("exchHistory", [])

        s.setdefault("wdHistory", [])

        s.setdefault("balanceLog", [])

        s.setdefault("completedTasks", [])

        s.setdefault("createdTasks", [])

        s.setdefault("ad", self._default_ad_state())

        s.setdefault("pendingDeposit", None)

        s.setdefault("meta", {})

        u = s["user"]

        p = s["profile"]

        u["id"] = uid

        u["banana"] = max(0, _n(u.get("banana"), 0))

        u["coins"] = max(0, _n(u.get("coins"), 0))

        u["totalEarned"] = max(0, _n(u.get("totalEarned"), 0))

        u["machines"] = u.get("machines") if isinstance(u.get("machines"), dict) else {}

        # Derive market income from owned machines so stale legacy values cannot drift.

        u["miningRate"] = self._machine_bonus_daily(u["machines"])

        u["tankLevel"] = min(MAX_TANK_LEVEL, max(1, _i(u.get("tankLevel"), 1)))

        u["monkeyLevel"] = min(MAX_MONKEY_LEVEL, max(1, _i(u.get("monkeyLevel"), 1)))

        u["hasDeposited"] = bool(u.get("hasDeposited", False))

        u["freeWdUsed"] = bool(u.get("freeWdUsed", False))

        u["tonBalance"] = max(0, _n(u.get("tonBalance"), 0))

        u["tankAccrued"] = max(0, _n(u.get("tankAccrued"), 0))

        u["lastCollectAt"] = max(0, _i(u.get("lastCollectAt"), 0))

        u["lastRateUpdateAt"] = max(0, _i(u.get("lastRateUpdateAt"), 0))

        p["name"] = str(p.get("name") or f"Farmer {uid[-4:] or uid}").strip()[:64]

        p["username"] = (

            str(p.get("username") or f"user_{uid}").replace("@", "").strip()[:64]

        )

        p["photo"] = str(p.get("photo") or "").strip()[:600]

        st = s["settings"] if isinstance(s.get("settings"), dict) else {}

        lang = str(st.get("lang") or "en").strip().lower()

        st["lang"] = lang if lang in SUPPORTED_LANGS else "en"

        st["locale"] = str(st.get("locale") or st["lang"]).strip()[:32] or st["lang"]

        st["tz"] = str(st.get("tz") or "").strip()[:64]

        off = _i(st.get("tzOffsetMin"), 0)

        st["tzOffsetMin"] = off if abs(off) <= 840 else 0

        s["settings"] = st

        s["referrerId"] = _uid(s.get("referrerId"))

        if s["referrerId"] == uid:

            s["referrerId"] = ""

        for k in (

            "referrals",

            "exchHistory",

            "wdHistory",

            "balanceLog",

            "completedTasks",

            "createdTasks",

        ):

            if not isinstance(s.get(k), list):

                s[k] = []

        if not isinstance(s.get("ad"), dict):

            s["ad"] = self._default_ad_state()

        if s.get("pendingDeposit") is not None and not isinstance(

            s.get("pendingDeposit"), dict

        ):

            s["pendingDeposit"] = None

        s["ad"] = self._norm_ad_state(

            s.get("ad"),

            self._coerce_day_key((s.get("ad") or {}).get("dayKey"), self._today_key()),

        )

        if not isinstance(s.get("meta"), dict):

            s["meta"] = {}

        s["meta"].setdefault("createdAt", _ms())

        s["meta"]["updatedAt"] = _ms()

        return s



    def _get_state(self, c, uid: str):

        r = c.execute("SELECT state_json FROM web_users WHERE uid=?", (uid,)).fetchone()

        if r:

            return self._norm_state(_loads(r["state_json"], {}), uid)

        s = self._default_state(uid)

        now = _ms()

        c.execute(

            "INSERT INTO web_users(uid,state_json,created_at,updated_at) VALUES(?,?,?,?)",

            (uid, _dumps(s), now, now),

        )

        return self._norm_state(s, uid)



    def _save_state(self, c, uid: str, s):

        s = self._norm_state(s, uid)

        now = _ms()

        r = c.execute("SELECT created_at FROM web_users WHERE uid=?", (uid,)).fetchone()

        ca = _i(r["created_at"] if r else now, now)

        c.execute(

            """

            INSERT INTO web_users(uid,state_json,created_at,updated_at) VALUES(?,?,?,?)

            ON CONFLICT(uid) DO UPDATE SET state_json=excluded.state_json,updated_at=excluded.updated_at

            """,

            (uid, _dumps(s), ca, now),

        )



    def _apply_client_settings(self, s, raw_settings):

        if not isinstance(raw_settings, dict):

            return

        st = s.get("settings")

        if not isinstance(st, dict):

            st = {"lang": "en", "locale": "en", "tz": "", "tzOffsetMin": 0}

            s["settings"] = st



        lang = str(raw_settings.get("lang") or "").strip().lower()

        if lang in SUPPORTED_LANGS:

            st["lang"] = lang



        locale = str(raw_settings.get("locale") or "").strip()[:32]

        if locale:

            st["locale"] = locale



        tz = str(raw_settings.get("tz") or "").strip()[:64]

        if tz:

            st["tz"] = tz



        tz_offset = _i(raw_settings.get("tzOffsetMin"), 999999)

        if abs(tz_offset) <= 840:

            st["tzOffsetMin"] = tz_offset


        
    def _referrer_exists(self, c, owner: str) -> bool:

        owner_id = _i(owner, 0)

        if owner_id > 0:
            row = c.execute(
                "SELECT 1 FROM tg_users WHERE user_id=? LIMIT 1",
                (owner_id,),
            ).fetchone()
            if row:
                return True

        row = c.execute(
            "SELECT 1 FROM web_users WHERE uid=? LIMIT 1",
            (owner,),
        ).fetchone()
        return bool(row)


    def _set_web_withdraw_status(self, c, uid: str, wid: int, status: str):

        uid = _uid(uid)

        if not uid:

            return

        try:

            s = self._get_state(c, uid)

        except Exception:

            return

        hist_raw = s.get("wdHistory")

        hist = hist_raw if isinstance(hist_raw, list) else []

        key = _i(wid, 0)

        for row in hist:

            if not isinstance(row, dict):

                continue

            rwid = _i(row.get("withdrawalId"), 0)

            if rwid > 0 and rwid == key:

                row["status"] = str(status or "pending")

                row["updatedAt"] = _ms()

                break

        self._save_state(c, uid, s)



    def _get_tasks(self, c):

        r = c.execute(

            "SELECT value_json FROM web_meta WHERE key='public_tasks'"

        ).fetchone()

        t = _loads(r["value_json"], []) if r else []

        if not isinstance(t, list):

            t = []

        return [x for x in t if isinstance(x, dict)]



    def _set_tasks(self, c, tasks):

        c.execute(

            """

            INSERT INTO web_meta(key,value_json,updated_at) VALUES('public_tasks',?,?)

            ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json,updated_at=excluded.updated_at

            """,

            (_dumps(tasks), _ms()),

        )



    def _ensure_community(self, tasks):

        out = list(tasks)

        idx = -1

        for i, t in enumerate(out):

            if str(t.get("id") or "") == COMMUNITY_TASK["id"]:

                idx = i

                break

        if idx < 0:

            out.insert(0, dict(COMMUNITY_TASK))

            return out

        cur = out[idx]

        trg = max(1, _i(cur.get("targetUsers"), COMMUNITY_TASK["targetUsers"]))

        done = max(0, min(trg, _i(cur.get("completedUsers"), 0)))

        cl = (

            [str(v) for v in cur.get("claimedBy", [])]

            if isinstance(cur.get("claimedBy"), list)

            else []

        )

        m = dict(COMMUNITY_TASK)

        m.update(cur)

        m["targetUsers"] = trg

        m["completedUsers"] = done

        m["claimedBy"] = cl

        m["status"] = "completed" if done >= trg else "active"

        out[idx] = m

        return out

    def _is_fresh_reset_state(self, s, now_ms: int) -> bool:
        """Check if state was recently created (within last 5 seconds)."""
        if not isinstance(s, dict):
            return False
        meta = s.get("meta")
        if not isinstance(meta, dict):
            return False
        created_at = _i(meta.get("createdAt"), 0)
        # Consider state fresh if created less than 5 seconds ago
        return (now_ms - created_at) < 5000

    def _norm_link(self, raw):

        link = str(raw or "").strip()

        if not link:

            return ""

        if link.startswith("@"):

            return f"https://t.me/{link[1:]}"

        if re.match(r"^t\.me\/", link, flags=re.I):

            return f"https://{link}"

        return link



    def _valid_link(self, link):

        return bool(

            re.match(

                r"^https?:\/\/t\.me\/[A-Za-z0-9_\/?=\-+]+$",

                str(link or "").strip(),

                flags=re.I,

            )

        )



    def _find_ref(self, refs, uid):

        for e in refs:

            if str(e.get("userId") or e.get("id") or "") == uid:

                return e

        return None



    def _ensure_ref(self, c, state, uid, start_param):

        owner = _uid(start_param)

        if not owner or owner == uid or state.get("referrerId"):

            return

        if not self._referrer_exists(c, owner):
            return

        state["referrerId"] = owner

        owner_state = self._get_state(c, owner)

        refs = owner_state["referrals"]

        now = _ms()

        e = self._find_ref(refs, uid)

        created_new = False

        if not e:

            e = {

                "userId": uid,

                "name": str(

                    state["profile"].get("name") or f"Farmer {uid[-4:]}"

                ).strip(),

                "date": datetime.fromtimestamp(now / 1000, tz=timezone.utc).strftime(

                    "%d %b %Y"

                ),

                "earned": 0,

                "photo": str(state["profile"].get("photo") or ""),

                "joinedAt": now,

                "lastTs": now,

            }

            refs.insert(0, e)

            created_new = True

        else:

            e["lastTs"] = now

        refs.sort(key=lambda x: _i(x.get("lastTs"), 0), reverse=True)

        _trim(refs, 120)

        self._save_state(c, owner, owner_state)

        if created_new:

            owner_id = _i(owner, 0)

            if owner_id > 0:

                self._ensure_tg_user(c, owner_id)

                c.execute(

                    "UPDATE tg_users SET referral_count=referral_count+1,last_active=? WHERE user_id=?",

                    (_iso(), owner_id),

                )

            self._send_referral_join_message(owner, uid, str(e.get("name") or ""))



    def _apply_ref_bonus(self, c, state, uid, amount):

        owner = _uid(state.get("referrerId"))

        base = max(0, _n(amount, 0))

        bonus = int(base * (REF_BONUS_PERCENT / 100.0))



        # Debug logları

        print(

            f"Referral Debug - Owner: {owner}, UID: {uid}, Base: {base}, Percent: {REF_BONUS_PERCENT}%, Bonus: {bonus}"

        )



        if not owner or owner == uid or bonus <= 0:

            print(

                f"Referral Debug - No bonus: owner={owner}, same_user={owner == uid}, bonus={bonus}"

            )

            return {"commission": 0, "ownerId": ""}

        if not self._referrer_exists(c, owner):

            print(

                f"Referral Debug - Referrer does not exist: owner={owner}"

            )

            return {"commission": 0, "ownerId": ""}

        owner_state = self._get_state(c, owner)

        owner_state["user"]["banana"] = (
            max(0, _n(owner_state["user"].get("banana"), 0)) + bonus
        )

        refs = owner_state["referrals"]

        now = _ms()

        e = self._find_ref(refs, uid)

        if not e:

            e = {

                "userId": uid,

                "name": str(

                    state["profile"].get("name") or f"Farmer {uid[-4:]}"

                ).strip(),

                "date": datetime.fromtimestamp(now / 1000, tz=timezone.utc).strftime(

                    "%d %b %Y"

                ),

                "earned": 0,

                "photo": str(state["profile"].get("photo") or ""),

                "joinedAt": now,

                "lastTs": now,

            }

            refs.insert(0, e)

        e["earned"] = max(0, _n(e.get("earned"), 0)) + bonus

        e["lastTs"] = now

        refs.sort(key=lambda x: _i(x.get("lastTs"), 0), reverse=True)

        _trim(refs, 120)

        owner_state["balanceLog"].insert(

            0,

            {

                "type": "referralCommission",

                "fromUserId": uid,

                "amount": bonus,

                "pct": REF_BONUS_PERCENT,

                "ts": now,

            },

        )

        _trim(owner_state["balanceLog"], 120)

        self._save_state(c, owner, owner_state)

        return {"commission": bonus, "ownerId": owner}



    def _send_referral_join_message(

        self, owner_id: str, joined_uid: str, joined_name: str | None

    ):

        if not TELEGRAM_BOT_TOKEN:

            return

        oid = _uid(owner_id)

        if not oid:

            return

        safe_name = str(joined_name or f"User {joined_uid}").strip()[:80]

        text = (

            "New referral joined.\n\n"

            f"User: {safe_name}\n"

            f"User ID: {joined_uid}\n\n"

            f"You earn {REF_BONUS_PERCENT}% commission when this user earns Banana."

        )

        try:

            self._telegram_api("sendMessage", {"chat_id": oid, "text": text})

        except Exception as exc:

            print(

                f"ERROR: Failed to send referral notification via Telegram API to {oid}: {exc}",

                flush=True,

            )



    def _send_withdraw_channel_message(

        self,

        uid: str,

        profile: dict | None,

        coin_amount: float,

        ton_amount: float,

        wallet: str,

    ):

        # Withdraw notifications are handled by `main.py` via WEB_APP_DATA to avoid duplicates.

        return

        if not TELEGRAM_BOT_TOKEN or not WITHDRAW_LOG_CHANNEL_ID:

            return

        safe_uid = _uid(uid) or str(uid or "").strip()

        prof = profile if isinstance(profile, dict) else {}

        name = str(prof.get("name") or f"User {safe_uid}").strip()[:80]

        username_raw = str(prof.get("username") or "").strip().lstrip("@")

        username = f"@{username_raw}" if username_raw else "-"

        text = (

            "New withdrawal request received.\n\n"

            f"User: {name}\n"

            f"User ID: {safe_uid or '-'}\n"

            f"Username: {username}\n"

            f"Coins: {float(max(0, _n(coin_amount, 0))):.2f}\n"

            f"TON: {float(max(0, _n(ton_amount, 0))):.6f}\n"

            f"Wallet: {str(wallet or '-').strip()[:180]}"

        )

        try:

            self._telegram_api(

                "sendMessage", {"chat_id": WITHDRAW_LOG_CHANNEL_ID, "text": text}

            )

        except Exception:

            pass



    def _task_view(self, t, uid):

        trg = max(1, _i(t.get("targetUsers"), 100))

        done = max(0, min(trg, _i(t.get("completedUsers"), 0)))

        owner = str(t.get("ownerId") or "")

        status = str(t.get("status") or "active")

        claimed = (

            [str(v) for v in t.get("claimedBy", [])]

            if isinstance(t.get("claimedBy"), list)

            else []

        )

        joined = uid in claimed

        is_owner = owner == uid

        return {

            "id": str(t.get("id") or ""),

            "type": str(t.get("type") or "channel"),

            "link": str(t.get("link") or ""),

            "targetUsers": trg,

            "completedUsers": done,

            "costBanana": max(0, _i(t.get("costBanana"), 0)),

            "payoutBanana": max(0, _i(t.get("payoutBanana"), 0)),

            "status": status,

            "ownerId": owner,

            "ownerName": str(t.get("ownerName") or ""),

            "ownerPhoto": str(t.get("ownerPhoto") or ""),

            "createdAt": _i(t.get("createdAt"), _ms()),

            "joined": joined,

            "owner": is_owner,

            "canJoin": (not is_owner)

            and (not joined)

            and status == "active"

            and done < trg,

        }



    # ── SPIN SYSTEM ─────────────────────────────────────────────────────────

    SPIN_DAILY_FREE = 5

    SPIN_MAX_AD_PER_DAY = 45

    SPIN_DAILY_CAP = 50

    SPIN_HISTORY_LIMIT = 60

    SPIN_JACKPOT_TON = 15

    SPIN_JACKPOT_COIN_EQ = 300_000



    SPIN_REWARD_POOL = [

        {"id": "ton_15",  "type": "toncoin", "amount": 15,  "coin_amount": 300_000, "label": "15 TON Jackpot",  "wheel_label": "15 TON",  "weight": 0,      "jackpot": True},

        {"id": "bam_2",   "type": "banana",  "amount": 2,   "coin_amount": 0,       "label": "2 Banana",         "wheel_label": "2 BAM",   "weight": 480},

        {"id": "bam_5",   "type": "banana",  "amount": 5,   "coin_amount": 0,       "label": "5 Banana",         "wheel_label": "5 BAM",   "weight": 420},

        {"id": "bam_10",  "type": "banana",  "amount": 10,  "coin_amount": 0,       "label": "10 Banana",        "wheel_label": "10 BAM",  "weight": 320},

        {"id": "coin_5",  "type": "coin",    "amount": 5,   "coin_amount": 0,       "label": "5 Coin",           "wheel_label": "5 COIN",  "weight": 320},

        {"id": "coin_10", "type": "coin",    "amount": 10,  "coin_amount": 0,       "label": "10 Coin",          "wheel_label": "10 COIN", "weight": 220},

        {"id": "coin_20", "type": "coin",    "amount": 20,  "coin_amount": 0,       "label": "20 Coin",          "wheel_label": "20 COIN", "weight": 140},

        {"id": "coin_50", "type": "coin",    "amount": 50,  "coin_amount": 0,       "label": "50 Coin",          "wheel_label": "50 COIN", "weight": 80},

    ]



    def _spin_pick_reward(self):

        pool = self.SPIN_REWARD_POOL

        total = sum(max(0, r.get("weight", 0)) for r in pool)

        if total <= 0:

            return {**pool[0], "index": 0}

        roll = random.random() * total

        for i, r in enumerate(pool):

            roll -= max(0, r.get("weight", 0))

            if roll <= 0:

                return {**r, "index": i}

        return {**pool[-1], "index": len(pool) - 1}



    # Minimum ms between successive doSpin calls (anti-bot)

    SPIN_MIN_INTERVAL_MS = 4000

    # Minimum ms between spinWatchAd calls (forces client to actually wait)

    SPIN_AD_MIN_INTERVAL_MS = 25000

    # Jackpot cooldown: user can only win jackpot once per this many ms (24h)

    SPIN_JACKPOT_COOLDOWN_MS = 86_400_000



    def _spin_norm(self, raw):

        s = raw if isinstance(raw, dict) else {}

        today = self._today_key()

        day = s.get("dayKey", "")

        same_day = str(day) == today

        return {

            "dayKey": today,

            "usedFree": max(0, _i(s.get("usedFree"), 0)) if same_day else 0,

            "adWatched": min(self.SPIN_MAX_AD_PER_DAY, max(0, _i(s.get("adWatched"), 0))) if same_day else 0,

            "adSpinUsed": max(0, _i(s.get("adSpinUsed"), 0)) if same_day else 0,

            "withdrawOnlyCoins": max(0, _i(s.get("withdrawOnlyCoins"), 0)),

            "angle": max(0.0, float(s.get("angle") or 0.0)) % 360,

            # Rate-limit timestamps (persist across days)

            "lastSpinAt": max(0, _i(s.get("lastSpinAt"), 0)),

            "lastAdAt": max(0, _i(s.get("lastAdAt"), 0)),

            "lastJackpotAt": max(0, _i(s.get("lastJackpotAt"), 0)),

        }



    def _spin_get(self, s):

        return self._spin_norm(s.get("spin") or {})



    def _spin_free_left(self, sp):

        return max(0, self.SPIN_DAILY_FREE - (sp.get("usedFree") or 0))



    def _spin_ad_pool(self, sp):

        return max(0, (sp.get("adWatched") or 0) - (sp.get("adSpinUsed") or 0))



    def _spin_total_left(self, sp):

        return self._spin_free_left(sp) + self._spin_ad_pool(sp)



    def _spin_history(self, c, uid, limit=60):

        rows = c.execute(

            "SELECT reward_id, reward_type, reward_amount, coin_amount, label, ts "

            "FROM spin_history WHERE uid=? ORDER BY ts DESC LIMIT ?",

            (uid, limit),

        ).fetchall()

        return [

            {

                "id": r["reward_id"],

                "type": r["reward_type"],

                "amount": r["reward_amount"],

                "coinAmount": r["coin_amount"],

                "label": r["label"],

                "ts": r["ts"],

            }

            for r in rows

        ]



    # ────────────────────────────────────────────────────────────────────────



    def handle_web_action(self, action, data=None, user_id=""):  # pyright: ignore[reportGeneralTypeIssues]

        payload = data if isinstance(data, dict) else {}

        uid = (

            _uid(user_id)

            or _uid(payload.get("_userId"))

            or _uid(payload.get("userId"))

            or "900000001"

        )

        with self._lock, closing(self._conn()) as c:

            try:

                c.execute("BEGIN")

                s = self._get_state(c, uid)

                state_before = _dumps(s)

                u = s["user"]

                tasks = self._ensure_community(self._get_tasks(c))

                tasks_before = _dumps(tasks)

                now = _ms()

                if action == "getState":

                    storage = self._storage_snapshot(s, now)

                else:

                    storage = self._apply_storage_accrual(s, now)

                self._touch_tg_shadow_user(c, uid, s.get("profile"))

                for t in tasks:

                    trg = max(1, _i(t.get("targetUsers"), 100))

                    done = max(0, min(trg, _i(t.get("completedUsers"), 0)))

                    t["targetUsers"] = trg

                    t["completedUsers"] = done

                    t["status"] = str(t.get("status") or "active")

                    if done >= trg and t["status"] == "active":

                        t["status"] = "completed"

                    if not isinstance(t.get("claimedBy"), list):

                        t["claimedBy"] = []



                if action == "getState":

                    self._ensure_ref(c, s, uid, payload.get("start_param"))

                    day_hint = self._coerce_day_key(

                        payload.get("_clientDayKey"), self._today_key()

                    )

                    prof = payload.get("_profile", {})

                    self._apply_client_settings(s, payload.get("_settings"))

                    client_ts = max(0, _i(payload.get("_clientTs"), 0))

                    if client_ts > 0:

                        s["meta"]["lastClientTs"] = client_ts

                    if isinstance(prof, dict):

                        if "name" in prof:

                            s["profile"]["name"] = str(

                                prof.get("name") or s["profile"]["name"]

                            ).strip()[:64]

                        if "username" in prof:

                            s["profile"]["username"] = (

                                str(prof.get("username") or s["profile"]["username"])

                                .replace("@", "")

                                .strip()[:64]

                            )

                        if "photo" in prof:

                            s["profile"]["photo"] = str(

                                prof.get("photo") or s["profile"]["photo"]

                            ).strip()[:600]

                    self._touch_tg_shadow_user(c, uid, s.get("profile"))



                    # SECURITY: Server-side calculated tank only - ignore client values
                    # Client-side tank manipülasyonunu engelle

                    _tank_cap = float(storage["tank_cap"])

                    merged_tank = min(

                        _tank_cap, max(0.0, _n(storage["stored_tank"], 0.0))

                    )

                    # SECURITY: Ignore client-side ad state completely
                    # Sahte ad izleme verilerini engelle
                    s["ad"] = self._norm_ad_state(s.get("ad"), day_hint)

                    # Check fresh reset state
                    fresh_reset_state = self._is_fresh_reset_state(s, now)

                    s["referrals"].sort(

                        key=lambda x: _i((x or {}).get("lastTs"), 0), reverse=True

                    )

                    _trim(s["referrals"], 120)

                    created = [

                        self._task_view(t, uid)

                        for t in sorted(

                            tasks, key=lambda x: _i(x.get("createdAt"), 0), reverse=True

                        )

                        if str(t.get("ownerId") or "") == uid

                    ][:120]

                    pub = [

                        self._task_view(t, uid)

                        for t in sorted(

                            tasks, key=lambda x: _i(x.get("createdAt"), 0), reverse=True

                        )

                        if str(t.get("status") or "active") != "archived"

                    ][:200]

                    view_user = _loads(_dumps(u), {})

                    view_user["tankAccrued"] = merged_tank

                    out = {

                        "user": view_user,

                        "profile": _loads(_dumps(s["profile"]), {}),

                        "referrals": _loads(_dumps(s["referrals"]), []),

                        "exchHistory": _loads(_dumps(s["exchHistory"]), []),

                        "wdHistory": _loads(_dumps(s["wdHistory"]), []),

                        "balanceLog": _loads(_dumps(s["balanceLog"]), []),

                        "completedTasks": _loads(_dumps(s["completedTasks"]), []),

                        "createdTasks": created,

                        "publicTasks": pub,

                        "settings": _loads(_dumps(s["settings"]), {}),

                        "adState": _loads(

                            _dumps(s.get("ad")), self._default_ad_state(day_hint)

                        ),

                        "pendingDeposit": _loads(_dumps(s["pendingDeposit"]), None)

                        if s.get("pendingDeposit")

                        else None,

                        "meta": {

                            "botUsername": BOT_USERNAME,

                            "webAppUrl": BOT_APP_LINK,

                            "refBonusPercent": REF_BONUS_PERCENT,

                            "apiMode": "remote",

                            "serverTs": now,

                            "createdAt": max(

                                0, _i(s.get("meta", {}).get("createdAt"), now)

                            ),

                            "freshResetState": fresh_reset_state,

                        },

                    }

                elif action in {"getBonusStatus", "bonusStatus", "getBonus"}:

                    bonus_row = None
                    try:
                        bonus_row = self._get_active_bonus_campaign(c)
                    except Exception:
                        bonus_row = None

                    if bonus_row:
                        multiplier = max(1.0, _n(bonus_row["multiplier"], 1.0))
                        duration_hours = max(0, _i(bonus_row["duration_hours"], 0))
                        end_time = str(bonus_row["end_time"] or "")
                        remaining_ms = 0
                        if end_time:
                            try:
                                remaining_ms = max(
                                    0,
                                    int(
                                        (
                                            datetime.fromisoformat(end_time.replace('Z', '+00:00'))
                                            - datetime.now(timezone.utc)
                                        ).total_seconds() * 1000
                                    ),
                                )
                            except Exception:
                                remaining_ms = 0

                        out = {
                            "active": True,
                            "multiplier": multiplier,
                            "durationHours": duration_hours,
                            "endTime": end_time,
                            "remainingMs": remaining_ms,
                            "title": "MEGA BONUS ACTIVE!",
                            "description": f"Get {multiplier}x BONUS on all deposits!",
                        }
                    else:
                        out = {
                            "active": False,
                            "multiplier": 1.0,
                            "durationHours": 0,
                            "endTime": None,
                            "remainingMs": 0,
                            "title": "",
                            "description": "",
                        }

                elif action == "saveSettings":

                    self._apply_client_settings(s, payload)

                    out = {

                        "ok": True,

                        "settings": _loads(_dumps(s.get("settings")), {}),

                    }

                elif action == "collect":

                    req = max(0.0, _n(payload.get("amount"), 0.0))

                    limits = self._collect_limits(s, now)

                    last_collect = max(0, _i(u.get("lastCollectAt"), 0))

                    if (

                        last_collect > 0

                        and (now - last_collect) < limits["min_interval_ms"]

                    ):

                        left = int(

                            (limits["min_interval_ms"] - (now - last_collect) + 999)

                            // 1000

                        )

                        raise ValueError(f"Collect cooldown active. Wait {left}s")

                    if req <= 0:

                        raise ValueError("Invalid collect amount")

                    if limits["stored_tank"] + 0.000001 < limits["ready_target"]:

                        raise ValueError("Tank not full yet")

                    if req > limits["max_collect"]:

                        raise ValueError("Invalid collect amount")

                    a = req

                    u["banana"] = max(0, _n(u.get("banana"), 0)) + a

                    u["totalEarned"] = max(0, _n(u.get("totalEarned"), 0)) + a

                    u["tankAccrued"] = 0

                    u["lastCollectAt"] = now

                    rb = self._apply_ref_bonus(c, s, uid, a)

                    s["balanceLog"].insert(

                        0, {"type": "collect", "amount": a, "ts": now}

                    )

                    _trim(s["balanceLog"], 120)

                    out = {

                        "ok": True,

                        "refCommission": rb["commission"],

                        "refOwnerId": rb["ownerId"],

                        "referralReward": rb[

                            "commission"

                        ],  # Referral ödülünü frontend'e gönder
                        "user": {
                            "banana": max(0, _n(u.get("banana"), 0)),
                            "coins": max(0, _n(u.get("coins"), 0)),
                            "totalEarned": max(0, _n(u.get("totalEarned"), 0)),
                            "tankAccrued": max(0, _n(u.get("tankAccrued"), 0)),
                        },

                    }

                elif action == "upgradeTank":

                    current_lv = min(MAX_TANK_LEVEL, max(1, _i(u.get("tankLevel"), 1)))

                    requested_lv = max(1, _i(payload.get("newLevel"), current_lv))

                    if requested_lv != current_lv + 1:

                        raise ValueError("Invalid tank upgrade level")

                    if requested_lv > MAX_TANK_LEVEL:

                        raise ValueError("Already max")

                    upgrade_cost = _tank_upgrade_cost(requested_lv)

                    if _n(u.get("banana"), 0) < upgrade_cost:

                        raise ValueError("Not enough Banana")

                    u["banana"] = _n(u.get("banana"), 0) - upgrade_cost

                    u["tankLevel"] = requested_lv

                    s["balanceLog"].insert(

                        0,

                        {

                            "type": "upgradeTank",

                            "newLevel": requested_lv,

                            "cost": upgrade_cost,

                            "ts": now,

                        },

                    )

                    _trim(s["balanceLog"], 120)

                    out = {"tankLevel": u["tankLevel"]}

                elif action == "upgradeMonkey":

                    current_lv = min(

                        MAX_MONKEY_LEVEL, max(1, _i(u.get("monkeyLevel"), 1))

                    )

                    requested_lv = max(1, _i(payload.get("newLevel"), current_lv))

                    ad = self._norm_ad_state(s.get("ad"), self._today_key())

                    if (

                        _i(ad.get("trialUntil"), 0) > now

                        and _i(ad.get("trialLevel"), 0) > current_lv

                    ):

                        raise ValueError("Upgrade locked while trial is active")

                    if requested_lv != current_lv + 1:

                        raise ValueError("Invalid monkey upgrade level")

                    if requested_lv > MAX_MONKEY_LEVEL:

                        raise ValueError("Already max")

                    upgrade_cost = _monkey_upgrade_cost(requested_lv)

                    if _n(u.get("banana"), 0) < upgrade_cost:

                        raise ValueError("Not enough Banana")

                    u["banana"] = _n(u.get("banana"), 0) - upgrade_cost

                    u["monkeyLevel"] = requested_lv

                    s["balanceLog"].insert(

                        0,

                        {

                            "type": "upgradeMonkey",

                            "newLevel": requested_lv,

                            "cost": upgrade_cost,

                            "ts": now,

                        },

                    )

                    _trim(s["balanceLog"], 120)

                    out = {"monkeyLevel": u["monkeyLevel"]}

                elif action == "buyItem":

                    iid = str(payload.get("itemId") or "").strip()

                    qty = max(1, _i(payload.get("qty"), 1))

                    item = (

                        self._item_catalog.get(iid)

                        if isinstance(self._item_catalog, dict)

                        else None

                    )

                    if not iid:

                        raise ValueError("Item not found")

                    if not isinstance(item, dict):

                        raise ValueError("Item not found")

                    price = max(0.0, _n(item.get("price"), 0))

                    power = max(0.0, _n(item.get("power"), 0))

                    if price <= 0:

                        raise ValueError("Item price missing")

                    total = price * qty

                    if _n(u.get("banana"), 0) < total:

                        raise ValueError("Not enough Banana")

                    u["banana"] = _n(u.get("banana"), 0) - total

                    m = u.get("machines", {})

                    m[iid] = _i(m.get(iid), 0) + qty

                    u["machines"] = m

                    u["miningRate"] = self._machine_bonus_daily(m)

                    s["balanceLog"].insert(

                        0,

                        {

                            "type": "buyItem",

                            "itemId": iid,

                            "qty": qty,

                            "total": total,

                            "ts": now,

                        },

                    )

                    _trim(s["balanceLog"], 120)

                    out = {"ok": True}

                elif action == "claimTask":

                    tid = str(payload.get("taskId") or "").strip()

                    if not tid:

                        raise ValueError("Task id required")

                    # SECURITY: Rate limiting for task claims

                    last_claim_key = f"_lastTaskClaim_{tid}"

                    last_claim = _i(s.get("meta", {}).get(last_claim_key), 0)

                    if now - last_claim < 5000:  # Minimum 5 saniye

                        raise ValueError("Task claim too fast. Please wait.")

                    reward_cfg = (

                        self._task_rewards.get(tid)

                        if isinstance(self._task_rewards, dict)

                        else None

                    )

                    if not isinstance(reward_cfg, dict):

                        raise ValueError("Invalid task id")

                    # SECURITY: Check if already completed to prevent double-claim

                    if tid in s["completedTasks"]:

                        raise ValueError("Task already completed")

                    # SECURITY: Maximum tasks per day limit

                    daily_tasks = len([t for t in s["completedTasks"] if t.startswith("task_") or t.startswith("game_")])

                    if daily_tasks >= 100:  # Günlük max 100 görev

                        raise ValueError("Daily task limit reached")

                    s["completedTasks"].append(tid)

                    # Update last claim time

                    s.setdefault("meta", {})[last_claim_key] = now

                    bam_gain = max(0.0, _n(reward_cfg.get("bam"), 0))

                    u["banana"] = _n(u.get("banana"), 0) + bam_gain

                    u["coins"] = _n(u.get("coins"), 0) + max(

                        0.0, _n(reward_cfg.get("coins"), 0)

                    )

                    if bam_gain > 0:

                        self._apply_ref_bonus(c, s, uid, bam_gain)

                    out = {"ok": True, "taskId": tid, "banana": bam_gain}

                elif action == "createTask":

                    target = max(1, _i(payload.get("targetUsers"), 0))

                    typ = str(payload.get("type") or "channel")

                    link = self._norm_link(payload.get("link"))

                    cost = target * TASK_BANANA_PER_USER

                    if target < MIN_TASK_TARGET:

                        raise ValueError(f"Min {MIN_TASK_TARGET} users")

                    if typ not in ("channel", "bot"):

                        raise ValueError("Invalid task type")

                    if not self._valid_link(link):

                        raise ValueError("Invalid Telegram link")

                    if typ == "channel":

                        self._assert_bot_is_channel_admin(link)

                    if _n(u.get("banana"), 0) < cost:

                        raise ValueError("Not enough Banana")

                    u["banana"] = _n(u.get("banana"), 0) - cost

                    payout = max(300, int((cost * 0.6) // target))

                    tid = f"camp_{now}_{random.randint(100, 999)}"

                    t = {

                        "id": tid,

                        "ownerId": uid,

                        "ownerName": str(

                            s["profile"].get("name") or f"Farmer {uid[-4:]}"

                        ),

                        "ownerPhoto": str(s["profile"].get("photo") or ""),

                        "type": typ,

                        "link": link,

                        "targetUsers": target,

                        "completedUsers": 0,

                        "costBanana": cost,

                        "payoutBanana": payout,

                        "claimedBy": [],

                        "status": "active",

                        "createdAt": now,

                    }

                    tasks.insert(0, t)

                    _trim(tasks, 300)

                    s["createdTasks"].insert(

                        0,

                        {

                            "id": tid,

                            "type": typ,

                            "link": link,

                            "targetUsers": target,

                            "costBanana": cost,

                            "payoutBanana": payout,

                            "ts": now,

                        },

                    )

                    _trim(s["createdTasks"], 120)

                    s["balanceLog"].insert(

                        0,

                        {

                            "type": "createCampaign",

                            "taskId": tid,

                            "cost": cost,

                            "ts": now,

                        },

                    )

                    _trim(s["balanceLog"], 120)

                    out = {

                        "ok": True,

                        "taskId": tid,

                        "costBanana": cost,

                        "payoutBanana": payout,

                    }

                elif action == "completePublicTask":

                    tid = str(payload.get("taskId") or "").strip()

                    if not tid:

                        raise ValueError("Task id required")

                    # SECURITY: Rate limiting for public task completion

                    last_complete_key = f"_lastPublicTaskComplete"

                    last_complete = _i(s.get("meta", {}).get(last_complete_key), 0)

                    if now - last_complete < 10000:  # Minimum 10 saniye aralık

                        raise ValueError("Task completion too fast. Please wait.")

                    # SECURITY: Daily public task completion limit

                    today_key = self._today_key()

                    daily_key = f"_publicTasksCompleted_{today_key}"

                    daily_count = _i(s.get("meta", {}).get(daily_key), 0)

                    if daily_count >= 50:  # Günlük max 50 public task

                        raise ValueError("Daily public task limit reached")

                    t = next((x for x in tasks if str(x.get("id") or "") == tid), None)

                    if not t:

                        raise ValueError("Task not found")

                    if str(t.get("ownerId") or "") == uid:

                        raise ValueError("Owner cannot claim own task")

                    if str(t.get("status") or "active") != "active":

                        raise ValueError("Task is not active")

                    if str(t.get("type") or "channel") == "channel":

                        self._assert_user_joined_channel(t.get("link"), uid)

                    trg = max(1, _i(t.get("targetUsers"), 100))

                    done = max(0, _i(t.get("completedUsers"), 0))

                    if done >= trg:

                        t["status"] = "completed"

                        raise ValueError("Task already full")

                    cb = (

                        [str(v) for v in t.get("claimedBy", [])]

                        if isinstance(t.get("claimedBy"), list)

                        else []

                    )

                    if uid in cb:

                        raise ValueError("Task already completed by you")

                    rw = max(1, _i(t.get("payoutBanana"), 0))

                    cb.append(uid)

                    t["claimedBy"] = cb

                    t["completedUsers"] = done + 1

                    t["targetUsers"] = trg

                    if t["completedUsers"] >= trg:

                        t["status"] = "completed"

                    u["banana"] = _n(u.get("banana"), 0) + rw

                    self._apply_ref_bonus(c, s, uid, rw)

                    # Update rate limit tracking

                    s.setdefault("meta", {})[last_complete_key] = now

                    s["meta"][daily_key] = daily_count + 1

                    s["balanceLog"].insert(

                        0,

                        {

                            "type": "campaignComplete",

                            "taskId": tid,

                            "amount": rw,

                            "ts": now,

                        },

                    )

                    _trim(s["balanceLog"], 120)

                    out = {

                        "ok": True,

                        "reward": rw,

                        "completedUsers": t["completedUsers"],

                        "targetUsers": t["targetUsers"],

                        "status": t["status"],

                    }

                elif action == "exchange":

                    bam = max(0, _i(payload.get("bananaAmount"), 0))

                    if bam < RATE_B2C:

                        raise ValueError(f"Min {RATE_B2C} Banana")

                    # Sadece 100'un katları kadar Banana al

                    actual_bam = (bam // RATE_B2C) * RATE_B2C
                    if _n(u.get("banana"), 0) < actual_bam:
                        raise ValueError("Not enough Banana")

                    cns = actual_bam // RATE_B2C



                    if cns <= 0:

                        raise ValueError(f"Min {RATE_B2C} Banana")



                    u["banana"] = _n(u.get("banana"), 0) - actual_bam

                    u["coins"] = _n(u.get("coins"), 0) + cns

                    s["exchHistory"].insert(

                        0, {"b": actual_bam, "c": cns, "dir": "B->C", "ts": now}

                    )

                    _trim(s["exchHistory"], 100)

                    out = {
                        "coins": cns,
                        "usedBanana": actual_bam,
                        "user": {
                            "banana": max(0, _n(u.get("banana"), 0)),
                            "coins": max(0, _n(u.get("coins"), 0)),
                        },
                    }

                elif action == "withdraw":

                    amt = max(0, _n(payload.get("amount"), 0))

                    addr = str(payload.get("address") or "").strip()

                    if len(addr) < 10:

                        raise ValueError("Enter valid TON address")

                    # Minimum 3 SV Monkey seviyesi kontrolü
                    monkey_level = _i(u.get("monkeyLevel"), 1)
                    if monkey_level < 3:
                        raise ValueError(f"Withdrawal requires Monkey Level 3 or higher. Current: Level {monkey_level}")

                    # Sahte hesap kontrolü - en az 5 referans veya deposit yapmalı
                    has_deposited = bool(u.get("hasDeposited", False))
                    ref_count = _i(u.get("refCount", 0), 0)
                    total_earned = _n(u.get("totalEarned"), 0)

                    # Çekim yapabilmek için: ya deposit yapmış olmalı, ya 5 referansı olmalı, ya da toplam kazanç > 5000
                    if not has_deposited and ref_count < 5 and total_earned < 5000:
                        raise ValueError(f"Withdrawal requires 5 referrals or a deposit. You have {ref_count} referrals. Invite more friends or make a deposit to unlock withdrawals.")

                    if amt < MIN_WD:

                        raise ValueError(f"Min {MIN_WD} Coins")

                    if _n(u.get("coins"), 0) < amt:

                        raise ValueError("Not enough Coins")

                    u["coins"] = _n(u.get("coins"), 0) - amt

                    ton_amount = round(max(0.0, amt * TON_PER_COIN), 6)

                    cur = c.execute(

                        """

                        INSERT INTO withdrawals(user_id,amount,wallet,status,created_at,source,coin_amount,web_uid)

                        VALUES(?,?,?,?,?,?,?,?)

                        """,

                        (

                            _i(uid, 0),

                            ton_amount,

                            addr,

                            "pending",

                            _iso(),

                            "web",

                            amt,

                            uid,

                        ),

                    )

                    withdrawal_id = _i(cur.lastrowid, 0)

                    s["wdHistory"].insert(

                        0,

                        {

                            "withdrawalId": withdrawal_id,

                            "amt": amt,

                            "tonAmount": ton_amount,

                            "addr": addr,

                            "ts": now,

                            "status": "pending",

                        },

                    )



                    _trim(s["wdHistory"], 80)

                    out = {

                        "status": "pending",

                        "withdrawalId": withdrawal_id,

                        "tonAmount": ton_amount,

                    }

                elif action == "deposit":

                    amt = max(0, _n(payload.get("amount"), 0))

                    if amt < 1:

                        raise ValueError("Minimum 1 TON")

                    depid = f"dep_{now}_{random.randint(100, 999)}"

                    s["pendingDeposit"] = {

                        "depId": depid,

                        "txHash": str(payload.get("txHash") or ""),

                        "comment": str(payload.get("comment") or uid),

                        "amount": amt,

                        "createdAt": now,

                        "status": "pending",

                    }

                    out = {"depId": depid, "status": "pending"}

                elif action == "verifyDeposit":

                    dep = s.get("pendingDeposit")

                    if not isinstance(dep, dict):

                        out = {"status": "none"}

                    else:

                        if payload.get("depositId") and str(

                            payload.get("depositId")

                        ) != str(dep.get("depId")):

                            raise ValueError("Deposit not found")

                        tx_hash = str(payload.get("txHash") or "").strip()
                        if not tx_hash:
                            raise ValueError("Transaction hash required for deposit verification")

                        if not dep.get("txHash"):
                            raise ValueError("Deposit transaction hash missing")

                        if str(tx_hash) != str(dep.get("txHash")):
                            raise ValueError("Deposit not found - transaction hash mismatch")

                        # TxHash format validation - must be 64 hex characters (standard TON tx hash)
                        if not re.match(r'^[a-fA-F0-9]{64}$', tx_hash):
                            raise ValueError("Invalid transaction hash format. Must be 64 hexadecimal characters.")

                        # Daha uzun bekleme süresi - 60 saniye (blockchain confirmation için)
                        elapsed_ms = _ms() - _i(dep.get("createdAt"), _ms())
                        if elapsed_ms < 60000:
                            remaining_sec = (60000 - elapsed_ms) // 1000
                            raise ValueError(f"Waiting for blockchain confirmation... {remaining_sec}s remaining")

                        # Aynı txHash ile daha önce deposit yapılmış mı kontrol et
                        existing_deposit = c.execute(
                            "SELECT id FROM bonus_deposits WHERE tx_hash = ? AND status = 'approved' LIMIT 1",
                            (tx_hash,)
                        ).fetchone()
                        if existing_deposit:
                            s["pendingDeposit"] = None
                            raise ValueError("This transaction has already been processed. Each transaction can only be used once.")

                        # Tüm doğrulamalar geçildi - deposit işle
                        ton = max(0, _n(dep.get("amount"), 0))

                        base_banana = max(0, int(ton * TON_TO_BANANA))

                        bonus_multiplier = 1.0
                        bonus_row = self._get_active_bonus_campaign(c)
                        if bonus_row:
                            bonus_multiplier = max(1.0, _n(bonus_row["multiplier"], 1.0))

                        total_banana = max(0, int(base_banana * bonus_multiplier))
                        bonus_banana = max(0, total_banana - base_banana)

                        u["banana"] = _n(u.get("banana"), 0) + total_banana

                        u["hasDeposited"] = True

                        u["tonBalance"] = _n(u.get("tonBalance"), 0) + ton

                        rb = self._apply_ref_bonus(c, s, uid, total_banana)

                        s["balanceLog"].insert(
                            0,
                            {
                                "type": "deposit",
                                "tonAmount": ton,
                                "banana": total_banana,
                                "baseBanana": base_banana,
                                "bonusBanana": bonus_banana,
                                "bonusMultiplier": bonus_multiplier,
                                "ts": _ms(),
                            },
                        )

                        _trim(s["balanceLog"], 120)

                        if bonus_banana > 0:
                            c.execute(
                                """
                                INSERT INTO bonus_deposits
                                (
                                    user_id, ton_amount, banana_amount, bonus_percentage,
                                    total_banana, status, created_at, processed_at, processed_by, notes, tx_hash
                                )
                                VALUES (?, ?, ?, ?, ?, 'approved', ?, ?, ?, ?, ?)
                                """,
                                (
                                    _i(uid, 0),
                                    ton,
                                    base_banana,
                                    (bonus_multiplier - 1.0) * 100.0,
                                    total_banana,
                                    _iso(),
                                    _iso(),
                                    0,
                                    "api:auto-verified",
                                    tx_hash,
                                ),
                            )

                        s["pendingDeposit"] = None

                        out = {
                            "status": "completed",
                            "amount": ton,
                            "bananaAdded": total_banana,
                            "baseBanana": base_banana,
                            "bonusBanana": bonus_banana,
                            "bonusMultiplier": bonus_multiplier,
                            "refCommission": rb.get("commission", 0),
                            "refOwnerId": rb.get("ownerId", ""),
                            "referralReward": rb.get("commission", 0),
                        }

                elif action == "verifyAdReward":

                    # SECURITY: Stricter validation - minimum realistic watch time
                    # Sahte ad izlemeleri için ek kontroller

                    watched_ms = max(0, _i(payload.get("watchedMs"), 0))

                    # Minimum 2 saniye (2000ms) + realistic upper bound check
                    if watched_ms < MIN_AD_WATCH_MS:

                        raise ValueError("Ad watch too short")

                    # Anti-cheat: Maximum realistic watch time (sanity check)
                    if watched_ms > 120000:  # 2 dakikadan fazla izleme şüpheli

                        raise ValueError("Invalid watch duration")

                    # Rate limiting: Son izleme zamanını kontrol et
                    ad_check = self._norm_ad_state(s.get("ad"), self._today_key())

                    if ad_check["watched"] >= AD_DAILY_LIMIT:

                        raise ValueError(f"Daily ad limit reached ({AD_DAILY_LIMIT}).")

                    # Minimum 5 saniye aralık zorunlu (anti-spam)
                    time_since_last = now - ad_check["lastWatchAt"]

                    if ad_check["watched"] > 0 and time_since_last < 5000:

                        raise ValueError(f"Too fast. Wait {int((5000 - time_since_last + 999) // 1000)}s")

                    day_hint = self._coerce_day_key(

                        payload.get("day"), self._today_key()

                    )

                    ad = self._norm_ad_state(s.get("ad"), day_hint)

                    if ad["watched"] >= AD_DAILY_LIMIT:

                        raise ValueError(f"Daily ad limit reached ({AD_DAILY_LIMIT}).")

                    cooldown_left = (ad["lastWatchAt"] + AD_COOLDOWN_MS) - now

                    if ad["watched"] > 0 and cooldown_left > 0:

                        raise ValueError(f"Wait {int((cooldown_left + 999) // 1000)}s")

                    s["ad"] = ad

                    out = {

                        "verified": True,

                        "leftToday": max(0, AD_DAILY_LIMIT - ad["watched"]),

                        "cooldownMs": max(0, cooldown_left),

                        "adState": _loads(_dumps(ad), self._default_ad_state(day_hint)),

                    }

                elif action == "claimAdReward":

                    day_hint = self._coerce_day_key(

                        payload.get("day"), self._today_key()

                    )

                    ad = self._norm_ad_state(s.get("ad"), day_hint)

                    cooldown_left = (ad["lastWatchAt"] + AD_COOLDOWN_MS) - now

                    if ad["watched"] >= AD_DAILY_LIMIT:

                        raise ValueError(f"Daily ad limit reached ({AD_DAILY_LIMIT}).")

                    if ad["watched"] > 0 and cooldown_left > 0:

                        raise ValueError(f"Wait {int((cooldown_left + 999) // 1000)}s")



                    # SECURITY: Server-side increment only - ignore client watched count
                    # Client'dan gelen sahte watchedToday değerini kullanma
                    ad["watched"] = min(AD_DAILY_LIMIT, ad["watched"] + 1)

                    ad["lastWatchAt"] = now



                    reward_type = (

                        str(payload.get("rewardType") or "banana").strip().lower()

                    )

                    log_entry = {

                        "type": "adReward",

                        "rewardType": reward_type,

                        "ts": now,

                    }



                    if reward_type == "coin":

                        # SECURITY: Fixed server-side reward, ignore client value
                        coins = 10  # Sabit ödül değeri

                        u["coins"] = _n(u.get("coins"), 0) + coins

                        log_entry["coins"] = coins

                    elif reward_type == "boost":

                        # SECURITY: Fixed server-side boost values
                        boost_mult = 2  # Sabit boost değeri

                        boost_duration_ms = 60 * 60 * 1000  # 1 saat

                        boost_until = now + boost_duration_ms

                        if boost_until > ad["boostUntil"]:

                            ad["boostUntil"] = boost_until

                            ad["boostMult"] = boost_mult

                        elif boost_until == ad["boostUntil"]:

                            ad["boostMult"] = max(ad["boostMult"], boost_mult)

                        log_entry["boostMult"] = ad["boostMult"]

                        log_entry["boostUntil"] = ad["boostUntil"]

                    elif reward_type == "trial":

                        # SECURITY: Fixed server-side trial values
                        trial_level = min(MAX_MONKEY_LEVEL, (u.get("monkeyLevel") or 1) + 2)

                        trial_duration_ms = 30 * 60 * 1000  # 30 dakika

                        trial_until = now + trial_duration_ms

                        if trial_level > 0:

                            ad["trialLevel"] = max(ad["trialLevel"], trial_level)

                            ad["trialUntil"] = max(ad["trialUntil"], trial_until)

                        log_entry["trialLevel"] = ad["trialLevel"]

                        log_entry["trialUntil"] = ad["trialUntil"]

                    else:

                        # SECURITY: Fixed server-side banana reward
                        banana = 50  # Sabit banana ödülü

                        u["banana"] = _n(u.get("banana"), 0) + banana

                        ad["rewardToday"] = (

                            max(0, _i(ad.get("rewardToday"), 0)) + banana

                        )

                        if banana > 0:

                            self._apply_ref_bonus(c, s, uid, banana)

                        log_entry["banana"] = banana



                    s["ad"] = self._norm_ad_state(ad, day_hint)

                    s["balanceLog"].insert(0, log_entry)

                    _trim(s["balanceLog"], 120)

                    out = {

                        "ok": True,

                        "adState": _loads(

                            _dumps(s["ad"]), self._default_ad_state(day_hint)

                        ),

                        "user": {
                            "banana": _n(u.get("banana"), 0),
                            "coins": _n(u.get("coins"), 0),
                        },

                    }

                elif action == "getCompetition":

                    out = self._get_competition_data_sync(c, uid)



                elif action == "getLeaderboard":

                    comp_data = self._get_competition_data_sync(c, uid)

                    normal_data = self._get_normal_leaderboard_sync(c, uid)

                    out = {

                        "ok": True,

                        "competition": comp_data.get("competition"),

                        "compLeaderboard": comp_data.get("leaderboard", []),

                        "myCompRank": comp_data.get("myRank"),

                        "myCompValue": comp_data.get("myValue", 0),

                        "compHistory": comp_data.get("history", []),

                        "normal": normal_data,

                    }



                elif action == "getSpinState":

                    sp = self._spin_get(s)

                    s["spin"] = sp

                    history = self._spin_history(c, uid, self.SPIN_HISTORY_LIMIT)

                    out = {

                        "ok": True,

                        "spin": {

                            "dayKey": sp["dayKey"],

                            "freeLeft": self._spin_free_left(sp),

                            "adPool": self._spin_ad_pool(sp),

                            "adWatched": sp["adWatched"],

                            "adSpinUsed": sp["adSpinUsed"],

                            "usedFree": sp["usedFree"],

                            "withdrawOnlyCoins": sp["withdrawOnlyCoins"],

                            "totalLeft": self._spin_total_left(sp),

                            "dailyCap": self.SPIN_DAILY_CAP,

                            "dailyFree": self.SPIN_DAILY_FREE,

                            "maxAdPerDay": self.SPIN_MAX_AD_PER_DAY,

                            "usedToday": (sp["usedFree"] or 0) + (sp["adSpinUsed"] or 0),

                            "angle": sp["angle"],

                        },

                        "history": history,

                    }



                elif action == "doSpin":

                    sp = self._spin_get(s)

                    s["spin"] = sp

                    total_left = self._spin_total_left(sp)

                    if total_left <= 0:

                        raise ValueError(f"Daily spin limit reached ({self.SPIN_DAILY_CAP}).")

                    # Anti-bot: minimum interval between spins

                    now_ms = _ms()

                    last_spin = sp.get("lastSpinAt") or 0

                    if now_ms - last_spin < self.SPIN_MIN_INTERVAL_MS:

                        wait_sec = max(1, (self.SPIN_MIN_INTERVAL_MS - (now_ms - last_spin)) // 1000)

                        raise ValueError(f"Too fast. Wait {wait_sec}s before next spin.")

                    # Consume ticket

                    if self._spin_free_left(sp) > 0:

                        sp["usedFree"] = (sp.get("usedFree") or 0) + 1

                        ticket = "free"

                    elif self._spin_ad_pool(sp) > 0:

                        sp["adSpinUsed"] = (sp.get("adSpinUsed") or 0) + 1

                        ticket = "ad"

                    else:

                        raise ValueError("No spin tickets available.")

                    sp["lastSpinAt"] = now_ms

                    # Pick reward server-side

                    reward = self._spin_pick_reward()

                    # Jackpot cooldown: max 1 jackpot per 24 hours per user

                    if reward.get("jackpot"):

                        last_jackpot = sp.get("lastJackpotAt") or 0

                        if now_ms - last_jackpot < self.SPIN_JACKPOT_COOLDOWN_MS:

                            # Reroll to a non-jackpot prize

                            non_jackpot = [r for r in self.SPIN_REWARD_POOL if not r.get("jackpot")]

                            total_nj = sum(max(0, r.get("weight", 0)) for r in non_jackpot)

                            roll_nj = random.random() * total_nj

                            reward = {**non_jackpot[-1], "index": len(self.SPIN_REWARD_POOL) - 1}

                            for i_nj, r_nj in enumerate(non_jackpot):

                                roll_nj -= max(0, int(r_nj.get("weight", 0)))

                                if roll_nj <= 0:

                                    orig_idx = next((i for i, x in enumerate(self.SPIN_REWARD_POOL) if x["id"] == r_nj["id"]), i_nj + 1)

                                    reward = {**r_nj, "index": orig_idx}

                                    break

                        else:

                            sp["lastJackpotAt"] = now_ms

                    # Grant reward

                    if reward["type"] == "toncoin":

                        coin_eq = max(1, _i(reward.get("coin_amount"), self.SPIN_JACKPOT_COIN_EQ))

                        u["coins"] = max(0, _n(u.get("coins"), 0)) + coin_eq

                        sp["withdrawOnlyCoins"] = max(0, (sp.get("withdrawOnlyCoins") or 0)) + coin_eq

                    elif reward["type"] == "coin":

                        amt = max(1, _i(reward.get("amount"), 1))

                        u["coins"] = max(0, _n(u.get("coins"), 0)) + amt

                    else:

                        amt = max(1, _i(reward.get("amount"), 1))

                        u["banana"] = max(0, _n(u.get("banana"), 0)) + amt

                        u["totalEarned"] = max(0, _n(u.get("totalEarned"), 0)) + amt

                    # Save spin state

                    seg_deg = 360.0 / len(self.SPIN_REWARD_POOL)

                    center = int((reward or {}).get("index", 0) or 0) * (seg_deg or 0)

                    jitter = (random.random() * 6) - 3

                    turns = 6 + int(random.random() * 3)

                    from_angle = (sp.get("angle") or 0.0) % 360

                    base_delta = (360 - center - from_angle) % 360

                    target = from_angle + (turns * 360) + base_delta + jitter

                    sp["angle"] = (target % 360 + 360) % 360

                    s["spin"] = sp

                    # Save to spin_history table

                    reward_label = reward.get("label", f"{reward['amount']} {reward['type']}")

                    c.execute(

                        "INSERT INTO spin_history(uid, reward_id, reward_type, reward_amount, coin_amount, label, ts) "

                        "VALUES(?,?,?,?,?,?,?)",

                        (uid, reward["id"], reward["type"], reward.get("amount", 0),

                        reward.get("coin_amount", 0), reward_label, now_ms),

                    )

                    # Log balance

                    s["balanceLog"].insert(0, {"type": "spin", "reward": reward_label, "ts": now_ms})

                    _trim(s["balanceLog"], 120)

                    out = {

                        "ok": True,

                        "reward": {

                            "id": reward["id"],

                            "type": reward["type"],

                            "amount": reward.get("amount", 0),

                            "coinAmount": reward.get("coin_amount", 0),

                            "label": reward_label,

                            "wheelLabel": reward.get("wheel_label", ""),

                            "index": reward.get("index", 0),

                            "jackpot": bool(reward.get("jackpot", False)),

                            "ts": now_ms,

                        },

                        "ticket": ticket,

                        "spin": {

                            "dayKey": sp["dayKey"],

                            "freeLeft": self._spin_free_left(sp),

                            "adPool": self._spin_ad_pool(sp),

                            "adWatched": sp["adWatched"],

                            "adSpinUsed": sp["adSpinUsed"],

                            "usedFree": sp["usedFree"],

                            "withdrawOnlyCoins": sp["withdrawOnlyCoins"],

                            "totalLeft": self._spin_total_left(sp),

                            "usedToday": (sp["usedFree"] or 0) + (sp["adSpinUsed"] or 0),

                            "angle": sp["angle"],

                        },

                        "user": {"banana": u["banana"], "coins": u["coins"]},

                    }



                elif action == "spinWatchAd":

                    sp = self._spin_get(s)

                    s["spin"] = sp

                    ad_left = self.SPIN_MAX_AD_PER_DAY - (sp.get("adWatched") or 0)

                    if ad_left <= 0:

                        raise ValueError(f"Daily ad limit reached ({self.SPIN_MAX_AD_PER_DAY}).")

                    # SECURITY: Anti-abuse with stricter minimum interval

                    now_ad = _ms()

                    last_ad = sp.get("lastAdAt") or 0

                    # Minimum 25 saniye zorunlu (reklam süresi ~20-30 sn)

                    if now_ad - last_ad < self.SPIN_AD_MIN_INTERVAL_MS:

                        wait_sec = max(1, (self.SPIN_AD_MIN_INTERVAL_MS - (now_ad - last_ad)) // 1000)

                        raise ValueError(f"Wait {wait_sec}s before watching another ad.")

                    # SECURITY: Cross-check with ad state to prevent manipulation

                    ad_state = self._norm_ad_state(s.get("ad"), self._today_key())

                    total_ads_today = (sp.get("adWatched") or 0) + ad_state["watched"]

                    if total_ads_today >= (self.SPIN_MAX_AD_PER_DAY + AD_DAILY_LIMIT):

                        raise ValueError("Daily ad limit exceeded across all systems.")

                    sp["lastAdAt"] = now_ad

                    sp["adWatched"] = min(self.SPIN_MAX_AD_PER_DAY, (sp.get("adWatched") or 0) + 1)

                    s["spin"] = sp

                    out = {

                        "ok": True,

                        "spin": {

                            "dayKey": sp["dayKey"],

                            "freeLeft": self._spin_free_left(sp),

                            "adPool": self._spin_ad_pool(sp),

                            "adWatched": sp["adWatched"],

                            "adSpinUsed": sp["adSpinUsed"],

                            "usedFree": sp["usedFree"],

                            "withdrawOnlyCoins": sp["withdrawOnlyCoins"],

                            "totalLeft": self._spin_total_left(sp),

                            "usedToday": (sp["usedFree"] or 0) + (sp["adSpinUsed"] or 0),

                            "angle": sp["angle"],

                        },

                    }



                else:

                    out = {"ok": True}



                if _dumps(s) != state_before:

                    s["meta"]["updatedAt"] = _ms()

                    self._save_state(c, uid, s)

                if _dumps(tasks) != tasks_before:

                    self._set_tasks(c, tasks)

                c.commit()

                return out

            except Exception:

                    c.rollback()

                    raise



            # Global db nesnesi main.py'de oluşturuluyor





def run_api_server(host="0.0.0.0", port=8000, web_root=None):
    root = Path(web_root or Path(__file__).parent).resolve()
    db_instance = Database()

    def _build_bonus_payload():
        try:
            bonus_data = db_instance.get_bonus_status() or {}
        except Exception:
            bonus_data = {}

        active = bool(bonus_data.get("active", False))
        multiplier = max(1.0, _n(bonus_data.get("multiplier"), 1.0))
        duration_hours = int(_i(bonus_data.get("hours"), 0))
        end_time = bonus_data.get("end_time")
        remaining_ms = 0
        if active and end_time:
            try:
                remaining_ms = max(
                    0,
                    int(
                        (
                            datetime.fromisoformat(str(end_time).replace('Z', '+00:00'))
                            - datetime.now(timezone.utc)
                        ).total_seconds() * 1000
                    ),
                )
            except Exception:
                remaining_ms = 0

        description = f"Get {multiplier}x BONUS on all deposits!" if active else ""
        title = "MEGA BONUS ACTIVE!" if active else ""

        data = {
            "active": active,
            "multiplier": multiplier if active else 1.0,
            "endTime": end_time if active else None,
            "remainingMs": remaining_ms,
            "title": title,
            "description": description,
            "durationHours": duration_hours if active else 0,
        }
        return data

    class Handler(SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=str(root), **kwargs)

        def _json(self, status, payload):
            raw = _dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header(
                "Access-Control-Allow-Headers",
                "Content-Type, Authorization, X-User-Id",
            )
            self.end_headers()
            self.wfile.write(raw)

        def _verify_telegram_uid(self, auth_header):
            if not TELEGRAM_BOT_TOKEN:
                raise ValueError("Server bot token missing.")
            if not auth_header.startswith("Telegram "):
                raise ValueError("Telegram WebApp authorization required")

            raw = auth_header[len("Telegram ") :].strip()
            if not raw:
                raise ValueError("Telegram auth payload missing")

            qs = parse_qs(raw, keep_blank_values=True)
            recv_hash = str((qs.get("hash") or [""])[0] or "").strip().lower()
            if not recv_hash:
                raise ValueError("Telegram auth hash missing")

            parts = []
            for key in sorted([x for x in qs.keys() if x != "hash"]):
                value = str((qs.get(key) or [""])[0] or "")
                parts.append(f"{key}={value}")
            data_check = "\n".join(parts)

            secret = hmac.new(
                b"WebAppData", TELEGRAM_BOT_TOKEN.encode("utf-8"), hashlib.sha256
            ).digest()
            calc_hash = hmac.new(
                secret, data_check.encode("utf-8"), hashlib.sha256
            ).hexdigest()
            if not hmac.compare_digest(calc_hash, recv_hash):
                raise ValueError("Invalid Telegram auth signature")

            auth_date = _i((qs.get("auth_date") or [0])[0], 0)
            if auth_date > 0 and (int(time.time()) - auth_date) > 86400:
                raise ValueError("Telegram auth expired")

            user_obj = _loads((qs.get("user") or [None])[0], {})
            uid = _uid((user_obj or {}).get("id"))
            if not uid:
                raise ValueError("Telegram user id missing")
            return uid

        def do_GET(self):
            clean_path = self.path.split("?", 1)[0].rstrip("/")

            if clean_path == "/api/bonus-status":
                data = _build_bonus_payload()
                self._json(200, {"success": True, "data": data})
                return

            if clean_path == "/api/bonus":
                data = _build_bonus_payload()
                self._json(200, {"success": True, **data, "data": data})
                return

            if clean_path == "/api/bonus-updates":
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Cache-Control", "no-cache")
                self.send_header("Connection", "keep-alive")
                self.send_header("Access-Control-Allow-Origin", "*")
                self.end_headers()

                try:
                    initial = _build_bonus_payload()
                    first_payload = {
                        "type": "bonus-rate-changed",
                        "active": initial["active"],
                        "multiplier": initial["multiplier"],
                        "durationHours": initial["durationHours"],
                        "endTime": initial["endTime"] or "",
                    }
                    self.wfile.write(("data: " + _dumps(first_payload) + "\n\n").encode("utf-8"))
                    self.wfile.flush()
                except Exception:
                    pass

                try:
                    while True:
                        time.sleep(15)
                        data = _build_bonus_payload()
                        payload = {
                            "type": "bonus-rate-changed",
                            "active": data["active"],
                            "multiplier": data["multiplier"],
                            "durationHours": data["durationHours"],
                            "endTime": data["endTime"] or "",
                        }
                        self.wfile.write(("data: " + _dumps(payload) + "\n\n").encode("utf-8"))
                        self.wfile.flush()
                except Exception:
                    pass
                return

            if clean_path.startswith("/api/"):
                self._json(404, {"success": False, "error": "Endpoint not found"})
                return

            return super().do_GET()

        def do_OPTIONS(self):
            self.send_response(200)
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header(
                "Access-Control-Allow-Headers",
                "Content-Type, Authorization, X-User-Id",
            )
            self.end_headers()

        def _extract_uid_from_request(self, auth_header, data_payload):
            auth = str(auth_header or "").strip()
            payload = data_payload if isinstance(data_payload, dict) else {}
            header_uid = _uid(self.headers.get("X-User-Id", ""))
            body_uid = (
                _uid(payload.get("_userId"))
                or _uid(payload.get("userId"))
                or _uid(payload.get("uid"))
            )

            if auth.startswith("Telegram "):
                try:
                    return self._verify_telegram_uid(auth)
                except Exception:
                    if REQUIRE_TELEGRAM_AUTH:
                        raise

            if REQUIRE_TELEGRAM_AUTH:
                raise ValueError("Telegram WebApp authorization required")

            uid = header_uid or body_uid
            if not uid:
                raise ValueError(
                    "Missing user id. Provide Telegram auth or X-User-Id/_userId"
                )
            return uid

        def do_POST(self):
            clean_path = self.path.split("?", 1)[0].rstrip("/")
            if clean_path != "/api":
                self._json(404, {"success": False, "error": "Not found"})
                return

            auth = self.headers.get("Authorization", "")
            length = _i(self.headers.get("Content-Length"), 0)
            if length <= 0:
                self._json(400, {"success": False, "error": "Empty request"})
                return

            try:
                body = _loads(self.rfile.read(length).decode("utf-8", errors="replace"), {})
                if not isinstance(body, dict):
                    raise ValueError("Invalid JSON payload")

                action = str(body.get("action") or "").strip()
                if not action:
                    raise ValueError("Missing action")

                data = body.get("data", {})
                if not isinstance(data, dict):
                    data = {}

                uid = self._extract_uid_from_request(
                    auth,
                    {
                        "_userId": body.get("_userId"),
                        "userId": body.get("userId"),
                        "uid": body.get("uid"),
                        **data,
                    },
                )
                out = db_instance.handle_web_action(action, data, uid)
                self._json(200, {"success": True, "data": out})
            except ValueError as exc:
                self._json(400, {"success": False, "error": str(exc)})
            except Exception as exc:
                self._json(500, {"success": False, "error": str(exc)})

    with ThreadingHTTPServer((host, int(port)), Handler) as srv:
        print(f"Serving Monkey_Bot at http://{host}:{int(port)}")
        print("POST /api enabled")
        srv.serve_forever()
def _args():

    p = argparse.ArgumentParser(description="Monkey_Bot local static + /api server")

    p.add_argument("--host", default="0.0.0.0")

    p.add_argument("--port", type=int, default=8000)

    p.add_argument("--web-root", default=str(Path(__file__).parent))

    p.add_argument("--init-only", action="store_true")

    return p.parse_args()





if __name__ == "__main__":

    a = _args()

    # Database instance oluştur

    db_instance = Database()



    if a.init_only:

        print(f"Database initialized: {db_instance.path}")

    else:

        run_api_server(a.host, a.port, Path(a.web_root))
