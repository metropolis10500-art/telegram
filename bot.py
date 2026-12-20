import asyncio
import html
import logging
import os
import random
import re
import secrets
import sqlite3
import threading
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlencode, urlparse

import aiohttp
from aiogram import Bot, Dispatcher, F, Router
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError
from aiogram.filters import Command, CommandStart
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    InputMediaPhoto,
    Message,
)

try:
    from aiogram.client.default import DefaultBotProperties
except ImportError:
    DefaultBotProperties = None

VERSION = "2.3.1"
DEFAULT_YM_REDIRECT_URI = "https://example.com"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
log = logging.getLogger("otkrovenno")


# ---------------------------------------------------------------------------
# Конфигурация и тарифы
# ---------------------------------------------------------------------------

YM_PREMIUM_TARIFFS: dict[int, int] = {
    7: 99,
    30: 249,
    90: 599,
}

YM_COIN_TARIFFS: dict[int, int] = {
    300: 79,
    1000: 199,
    3000: 499,
}

BONUS_PREMIUM_TARIFFS: dict[int, int] = {
    7: 500,
    30: 1500,
}

HINT_PRICE_COINS = 150

PORTRAIT_TRAITS: list[tuple[str, str]] = [
    ("kind", "💛 Добрый"),
    ("funny", "😂 Смешной"),
    ("mystery", "🌙 Загадочный"),
    ("honest", "💎 Искренний"),
    ("charisma", "🔥 Харизматичный"),
    ("reliable", "🛡 Надёжный"),
]

COMPLIMENT_TEMPLATES: list[str] = [
    "У тебя невероятно тёплая энергетика — рядом с тобой всегда спокойнее.",
    "Ты умеешь поддерживать людей так, как мало кто умеет.",
    "Твоё чувство юмора реально спасает даже самые тяжёлые дни!",
    "Мне всегда нравилось, как ты мыслишь и смотришь на мир.",
    "Ты гораздо круче, чем иногда о себе думаешь. Не сомневайся в себе!",
    "С тобой хочется общаться часами — ты очень интересный человек.",
]

MENU_SCREENS: dict[str, str] = {
    "home": "🏠 Главное меню",
    "inbox": "📥 Входящие сообщения",
    "read_message": "📩 Просмотр сообщения",
    "links": "🔗 Мои ссылки",
    "share": "📤 Поделиться ссылкой",
    "likes": "❤️ Лайки",
    "portrait": "🎭 Анонимный портрет",
    "vote": "🗳 Голосование за черту",
    "write": "✍️ Написать анонимку",
    "compliments": "💌 Комплименты",
    "shop": "🏪 Магазин",
    "shop_ym": "💳 Оплата ЮMoney",
    "shop_bonus": "🪙 Покупка за монеты",
    "refs": "👥 Рефералы",
    "profile": "👤 Профиль",
    "stats": "📊 Статистика",
    "settings": "⚙️ Настройки",
    "publish": "🌐 Каталог анкет",
    "public_profile": "🪪 Публичный профиль",
    "admin": "👑 Админ-панель",
}


def _env_str(keys: str | tuple[str, ...], default: str = "") -> str:
    if isinstance(keys, str):
        keys = (keys,)
    for k in keys:
        val = os.getenv(k)
        if val is not None and val.strip() != "":
            return val.strip()
    return default


def _env_int(keys: str | tuple[str, ...], default: int) -> int:
    raw = _env_str(keys, "")
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def _env_bool(keys: str | tuple[str, ...], default: bool) -> bool:
    raw = _env_str(keys, "").lower()
    if not raw:
        return default
    return raw in ("1", "true", "yes", "on", "да")


@dataclass
class Config:
    bot_token: str
    owner_id: int
    bot_name: str
    support_username: str
    data_dir: Path
    db_path: Path
    backups_dir: Path
    backup_hour: int
    backup_keep_days: int
    report_hour: int
    msg_cooldown: int
    free_messages_day: int
    msg_max_length: int
    ym_enabled: bool
    ym_wallet: str
    ym_token: str
    ym_interval: int

    @classmethod
    def from_env(cls) -> "Config":
        base_dir = Path(__file__).resolve().parent
        data_dir_raw = _env_str("DATA_DIR", "")
        data_dir = Path(data_dir_raw) if data_dir_raw else base_dir
        data_dir.mkdir(parents=True, exist_ok=True)

        db_override = _env_str("DB_PATH", "")
        db_path = Path(db_override) if db_override else (data_dir / "darim_v4.db")
        db_path.parent.mkdir(parents=True, exist_ok=True)

        backups_dir = data_dir / "backups"
        backups_dir.mkdir(parents=True, exist_ok=True)

        return cls(
            bot_token=_env_str("BOT_TOKEN", ""),
            owner_id=_env_int("OWNER_ID", 0),
            bot_name=_env_str("BOT_NAME", "Откровенно"),
            support_username=_env_str("SUPPORT_USERNAME", "@support"),
            data_dir=data_dir,
            db_path=db_path,
            backups_dir=backups_dir,
            backup_hour=_env_int("BACKUP_HOUR", 4) % 24,
            backup_keep_days=max(1, _env_int("BACKUP_KEEP_DAYS", 3)),
            report_hour=_env_int(("DAILY_REPORT_HOUR", "REPORT_HOUR"), 21) % 24,
            msg_cooldown=max(0, _env_int("MESSAGE_COOLDOWN", 30)),
            free_messages_day=max(1, _env_int(("FREE_MESSAGES_DAY", "MESSAGE_LIMIT"), 30)),
            msg_max_length=max(50, min(3500, _env_int("MESSAGE_MAX_LENGTH", 800))),
            ym_enabled=_env_bool("YOOMONEY_ENABLED", True),
            ym_wallet=_env_str("YOOMONEY_WALLET", ""),
            ym_token=_env_str("YOOMONEY_TOKEN", ""),
            ym_interval=max(30, _env_int("YOOMONEY_INTERVAL", 300)),
        )


CFG = Config.from_env()
BOT_USERNAME = ""
STATE: dict[int, dict[str, Any]] = {}
LAST_MSG_TS: dict[int, int] = {}
LAST_PAY_CHECK: dict[int, int] = {}


# ---------------------------------------------------------------------------
# Утилиты
# ---------------------------------------------------------------------------

def now_ts() -> int:
    return int(time.time())


def today_str() -> str:
    return datetime.now().strftime("%Y-%m-%d")


def esc(text: Any) -> str:
    return html.escape(str(text or ""), quote=False)


def clip_plain(text: str, limit: int) -> str:
    s = (text or "").strip()
    if len(s) <= limit:
        return s
    return s[: max(1, limit - 1)] + "…"


def fmt_dt(ts: int) -> str:
    if not ts:
        return "—"
    return datetime.fromtimestamp(ts).strftime("%d.%m.%Y %H:%M")


def is_premium(user: dict[str, Any] | None) -> bool:
    if not user:
        return False
    return int(user.get("premium_until") or 0) > now_ts()


def set_state(uid: int, name: str, data: dict[str, Any] | None = None) -> None:
    STATE[uid] = {"name": name, "data": data or {}}


def get_state(uid: int) -> tuple[str, dict[str, Any]]:
    st = STATE.get(uid)
    if not st:
        return "", {}
    return st.get("name", ""), st.get("data", {})


def clear_state(uid: int) -> None:
    STATE.pop(uid, None)


def make_bot_link(payload: str) -> str:
    uname = BOT_USERNAME or "bot"
    return f"https://t.me/{uname}?start={payload}"


def make_slug() -> str:
    return secrets.token_urlsafe(6).replace("-", "").replace("_", "")[:8].lower()


# ---------------------------------------------------------------------------
# База данных SQLite + безопасная миграция со старых таблиц
# ---------------------------------------------------------------------------

class Database:
    def __init__(self, path: Path):
        self.path = path
        self.lock = threading.RLock()
        self.conn = sqlite3.connect(str(path), check_same_thread=False, timeout=30)
        self.conn.row_factory = sqlite3.Row
        with self.lock:
            self.conn.execute("PRAGMA journal_mode=WAL")
            self.conn.execute("PRAGMA foreign_keys=ON")
        self._init_schema()
        self._migrate_legacy_tables()

    def _table_cols(self, table: str) -> set[str]:
        rows = self.conn.execute(f"PRAGMA table_info({table})").fetchall()
        return {str(r["name"]) for r in rows}

    def _table_exists(self, table: str) -> bool:
        row = self.conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
        ).fetchone()
        return row is not None

    def _init_schema(self) -> None:
        with self.lock:
            self.conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS ot2_users (
                    uid INTEGER PRIMARY KEY,
                    username TEXT DEFAULT '',
                    first_name TEXT DEFAULT '',
                    slug TEXT UNIQUE,
                    bio TEXT DEFAULT '',
                    coins INTEGER DEFAULT 50,
                    premium_until INTEGER DEFAULT 0,
                    ref_by INTEGER DEFAULT 0,
                    refs_count INTEGER DEFAULT 0,
                    msgs_today INTEGER DEFAULT 0,
                    msgs_day TEXT DEFAULT '',
                    total_received INTEGER DEFAULT 0,
                    total_sent INTEGER DEFAULT 0,
                    likes_received INTEGER DEFAULT 0,
                    allow_anon INTEGER DEFAULT 1,
                    public_profile INTEGER DEFAULT 1,
                    notify_new INTEGER DEFAULT 1,
                    banned INTEGER DEFAULT 0,
                    created INTEGER DEFAULT 0,
                    last_seen INTEGER DEFAULT 0
                );

                CREATE TABLE IF NOT EXISTS ot2_messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    to_uid INTEGER NOT NULL,
                    from_uid INTEGER DEFAULT 0,
                    text TEXT NOT NULL,
                    reply_text TEXT DEFAULT '',
                    is_read INTEGER DEFAULT 0,
                    is_liked INTEGER DEFAULT 0,
                    is_compliment INTEGER DEFAULT 0,
                    kind TEXT DEFAULT 'anon',
                    created INTEGER NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_ot2_msg_to ON ot2_messages(to_uid, id DESC);

                CREATE TABLE IF NOT EXISTS ot2_votes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    uid INTEGER NOT NULL,
                    voter_uid INTEGER NOT NULL,
                    trait TEXT NOT NULL,
                    created INTEGER NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_ot2_votes_uid ON ot2_votes(uid, trait);

                CREATE TABLE IF NOT EXISTS ot_settings (
                    key TEXT PRIMARY KEY,
                    value TEXT DEFAULT ''
                );

                CREATE TABLE IF NOT EXISTS ot_menu_media (
                    menu_key TEXT PRIMARY KEY,
                    file_id TEXT NOT NULL,
                    updated INTEGER DEFAULT 0
                );

                CREATE TABLE IF NOT EXISTS ot2_payments (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    label TEXT UNIQUE NOT NULL,
                    uid INTEGER NOT NULL,
                    product_type TEXT NOT NULL,
                    product_amount INTEGER NOT NULL,
                    price_rub INTEGER NOT NULL,
                    status TEXT DEFAULT 'pending',
                    operation_id TEXT UNIQUE,
                    paid_amount REAL DEFAULT 0,
                    created INTEGER NOT NULL,
                    paid_at INTEGER DEFAULT 0
                );
                CREATE INDEX IF NOT EXISTS idx_pay_status ON ot2_payments(status, created);
                """
            )
            self.conn.commit()

    def _pick(self, row: dict[str, Any], candidates: tuple[str, ...], default: Any = None) -> Any:
        for k in candidates:
            if k in row and row[k] is not None:
                return row[k]
        return default

    def _migrate_legacy_tables(self) -> None:
        """Мягкий перенос данных из старых ot_users/ot_messages/ot_votes, если ot2_* пустые."""
        with self.lock:
            try:
                cnt_users = int(self.conn.execute("SELECT COUNT(*) FROM ot2_users").fetchone()[0])
                if cnt_users == 0 and self._table_exists("ot_users"):
                    old_rows = self.conn.execute("SELECT * FROM ot_users").fetchall()
                    migrated_u = 0
                    for r in old_rows:
                        d = dict(r)
                        uid = self._pick(d, ("uid", "user_id", "tg_id", "id"))
                        if not uid:
                            continue
                        slug_raw = str(self._pick(d, ("slug", "link_code", "code"), "") or "").strip().lower()
                        slug = slug_raw if slug_raw else make_slug()
                        while self.conn.execute("SELECT 1 FROM ot2_users WHERE slug=?", (slug,)).fetchone():
                            slug = make_slug()

                        self.conn.execute(
                            """
                            INSERT OR IGNORE INTO ot2_users (
                                uid, username, first_name, slug, bio, coins, premium_until,
                                ref_by, refs_count, total_received, total_sent, likes_received,
                                allow_anon, public_profile, notify_new, banned, created, last_seen
                            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                            """,
                            (
                                int(uid),
                                str(self._pick(d, ("username",), "") or ""),
                                str(self._pick(d, ("first_name", "name", "full_name"), "Пользователь") or "Пользователь"),
                                slug,
                                str(self._pick(d, ("bio", "about"), "") or ""),
                                int(self._pick(d, ("coins", "balance", "bonus"), 50) or 0),
                                int(self._pick(d, ("premium_until", "prem_until"), 0) or 0),
                                int(self._pick(d, ("ref_by", "referrer_id"), 0) or 0),
                                int(self._pick(d, ("refs_count", "referrals"), 0) or 0),
                                int(self._pick(d, ("total_received", "received_count"), 0) or 0),
                                int(self._pick(d, ("total_sent", "sent_count"), 0) or 0),
                                int(self._pick(d, ("likes_received", "likes"), 0) or 0),
                                int(self._pick(d, ("allow_anon",), 1) or 0),
                                int(self._pick(d, ("public_profile", "is_public"), 1) or 0),
                                int(self._pick(d, ("notify_new", "notify"), 1) or 0),
                                int(self._pick(d, ("banned", "is_banned"), 0) or 0),
                                int(self._pick(d, ("created", "created_at", "joined"), now_ts()) or now_ts()),
                                int(self._pick(d, ("last_seen", "updated"), now_ts()) or now_ts()),
                            ),
                        )
                        migrated_u += 1
                    self.conn.commit()
                    if migrated_u:
                        log.info("Migrated %d users from legacy ot_users -> ot2_users", migrated_u)
            except Exception as e:
                log.warning("Legacy ot_users migration skipped: %s", e)

            try:
                cnt_msgs = int(self.conn.execute("SELECT COUNT(*) FROM ot2_messages").fetchone()[0])
                if cnt_msgs == 0 and self._table_exists("ot_messages"):
                    old_rows = self.conn.execute("SELECT * FROM ot_messages").fetchall()
                    migrated_m = 0
                    for r in old_rows:
                        d = dict(r)
                        to_uid = self._pick(d, ("to_uid", "to_id", "receiver_id", "recipient_id", "target_uid", "target_id", "uid"))
                        txt = self._pick(d, ("text", "message", "body", "content"))
                        if not to_uid or not txt:
                            continue
                        from_uid = int(self._pick(d, ("from_uid", "from_id", "sender_uid", "sender_id", "author_uid"), 0) or 0)
                        created = int(self._pick(d, ("created", "created_at", "ts", "date"), now_ts()) or now_ts())
                        self.conn.execute(
                            """
                            INSERT INTO ot2_messages (to_uid, from_uid, text, reply_text, is_read, is_liked, is_compliment, kind, created)
                            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                            """,
                            (
                                int(to_uid),
                                from_uid,
                                str(txt),
                                str(self._pick(d, ("reply_text", "reply"), "") or ""),
                                int(self._pick(d, ("is_read", "read"), 0) or 0),
                                int(self._pick(d, ("is_liked", "liked"), 0) or 0),
                                int(self._pick(d, ("is_compliment",), 0) or 0),
                                str(self._pick(d, ("kind", "type"), "anon") or "anon"),
                                created,
                            ),
                        )
                        migrated_m += 1
                    self.conn.commit()
                    if migrated_m:
                        log.info("Migrated %d messages from legacy ot_messages -> ot2_messages", migrated_m)
            except Exception as e:
                log.warning("Legacy ot_messages migration skipped: %s", e)

    def _row_to_dict(self, row: sqlite3.Row | None) -> dict[str, Any] | None:
        return dict(row) if row is not None else None

    def ensure_user(
        self,
        uid: int,
        username: str | None = None,
        first_name: str | None = None,
        ref_by: int = 0,
    ) -> tuple[dict[str, Any], bool]:
        ts = now_ts()
        uname = (username or "").lstrip("@")
        fname = (first_name or "Пользователь").strip()[:64]
        with self.lock:
            row = self.conn.execute("SELECT * FROM ot2_users WHERE uid=?", (uid,)).fetchone()
            if row is not None:
                self.conn.execute(
                    "UPDATE ot2_users SET username=?, first_name=?, last_seen=? WHERE uid=?",
                    (uname, fname, ts, uid),
                )
                self.conn.commit()
                updated = self.conn.execute("SELECT * FROM ot2_users WHERE uid=?", (uid,)).fetchone()
                return dict(updated), False

            slug = make_slug()
            while self.conn.execute("SELECT 1 FROM ot2_users WHERE slug=?", (slug,)).fetchone():
                slug = make_slug()

            valid_ref = 0
            start_coins = 50
            if ref_by and ref_by != uid:
                ref_row = self.conn.execute("SELECT uid FROM ot2_users WHERE uid=?", (ref_by,)).fetchone()
                if ref_row:
                    valid_ref = ref_by
                    start_coins += 25
                    self.conn.execute(
                        "UPDATE ot2_users SET coins = coins + 50, refs_count = refs_count + 1 WHERE uid=?",
                        (valid_ref,),
                    )

            self.conn.execute(
                """
                INSERT INTO ot2_users (
                    uid, username, first_name, slug, coins, ref_by,
                    msgs_day, created, last_seen
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (uid, uname, fname, slug, start_coins, valid_ref, today_str(), ts, ts),
            )
            self.conn.commit()
            created = self.conn.execute("SELECT * FROM ot2_users WHERE uid=?", (uid,)).fetchone()
            return dict(created), True

    def get_user(self, uid: int) -> dict[str, Any] | None:
        with self.lock:
            row = self.conn.execute("SELECT * FROM ot2_users WHERE uid=?", (uid,)).fetchone()
            return self._row_to_dict(row)

    def get_user_by_slug(self, slug: str) -> dict[str, Any] | None:
        with self.lock:
            row = self.conn.execute("SELECT * FROM ot2_users WHERE slug=?", (slug.lower(),)).fetchone()
            return self._row_to_dict(row)

    def resolve_target(self, payload: str) -> dict[str, Any] | None:
        p = payload.strip()
        if p.isdigit():
            return self.get_user(int(p))
        return self.get_user_by_slug(p)

    def update_slug(self, uid: int, new_slug: str) -> tuple[bool, str]:
        cleaned = re.sub(r"[^a-zA-Z0-9_]", "", new_slug).lower()
        if not (3 <= len(cleaned) <= 24):
            return False, "Ссылка должна содержать от 3 до 24 латинских букв/цифр."
        with self.lock:
            exists = self.conn.execute(
                "SELECT uid FROM ot2_users WHERE slug=? AND uid<>?", (cleaned, uid)
            ).fetchone()
            if exists:
                return False, "Этот адрес уже занят другим пользователем."
            self.conn.execute("UPDATE ot2_users SET slug=? WHERE uid=?", (cleaned, uid))
            self.conn.commit()
            return True, cleaned

    def set_bio(self, uid: int, bio: str) -> None:
        with self.lock:
            self.conn.execute("UPDATE ot2_users SET bio=? WHERE uid=?", (bio[:220], uid))
            self.conn.commit()

    def toggle_user_flag(self, uid: int, field: str) -> int:
        if field not in ("allow_anon", "public_profile", "notify_new"):
            return 0
        with self.lock:
            row = self.conn.execute(f"SELECT {field} FROM ot2_users WHERE uid=?", (uid,)).fetchone()
            cur = int(row[0]) if row else 1
            nxt = 0 if cur else 1
            self.conn.execute(f"UPDATE ot2_users SET {field}=? WHERE uid=?", (nxt, uid))
            self.conn.commit()
            return nxt

    def add_coins(self, uid: int, amount: int) -> int:
        with self.lock:
            self.conn.execute("UPDATE ot2_users SET coins = MAX(0, coins + ?) WHERE uid=?", (amount, uid))
            self.conn.commit()
            row = self.conn.execute("SELECT coins FROM ot2_users WHERE uid=?", (uid,)).fetchone()
            return int(row[0]) if row else 0

    def spend_coins(self, uid: int, amount: int) -> bool:
        with self.lock:
            cur = self.conn.execute(
                "UPDATE ot2_users SET coins = coins - ? WHERE uid=? AND coins >= ?",
                (amount, uid, amount),
            )
            self.conn.commit()
            return cur.rowcount == 1

    def grant_premium(self, uid: int, days: int) -> int:
        ts = now_ts()
        with self.lock:
            row = self.conn.execute("SELECT premium_until FROM ot2_users WHERE uid=?", (uid,)).fetchone()
            base = max(ts, int(row[0]) if row else 0)
            new_until = base + days * 86400
            self.conn.execute("UPDATE ot2_users SET premium_until=? WHERE uid=?", (new_until, uid))
            self.conn.commit()
            return new_until

    def check_and_inc_daily_limit(self, uid: int, limit: int) -> tuple[bool, int]:
        day = today_str()
        with self.lock:
            row = self.conn.execute(
                "SELECT msgs_today, msgs_day, premium_until FROM ot2_users WHERE uid=?", (uid,)
            ).fetchone()
            if not row:
                return False, 0
            if int(row["premium_until"] or 0) > now_ts():
                self.conn.execute(
                    "UPDATE ot2_users SET msgs_today = CASE WHEN msgs_day=? THEN msgs_today+1 ELSE 1 END, msgs_day=? WHERE uid=?",
                    (day, day, uid),
                )
                self.conn.commit()
                return True, 9999
            count = int(row["msgs_today"] or 0) if row["msgs_day"] == day else 0
            if count >= limit:
                return False, 0
            self.conn.execute(
                "UPDATE ot2_users SET msgs_today=?, msgs_day=? WHERE uid=?",
                (count + 1, day, uid),
            )
            self.conn.commit()
            return True, limit - (count + 1)

    def create_message(
        self, to_uid: int, from_uid: int, text: str, kind: str = "anon", is_compliment: int = 0
    ) -> int:
        ts = now_ts()
        with self.lock:
            cur = self.conn.execute(
                """
                INSERT INTO ot2_messages (to_uid, from_uid, text, kind, is_compliment, created)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (to_uid, from_uid, text, kind, is_compliment, ts),
            )
            self.conn.execute("UPDATE ot2_users SET total_received = total_received + 1 WHERE uid=?", (to_uid,))
            if from_uid:
                self.conn.execute("UPDATE ot2_users SET total_sent = total_sent + 1 WHERE uid=?", (from_uid,))
            self.conn.commit()
            return int(cur.lastrowid)

    def get_inbox(self, uid: int, page: int = 0, per_page: int = 6) -> tuple[list[dict[str, Any]], int, int]:
        offset = page * per_page
        with self.lock:
            total = int(
                self.conn.execute("SELECT COUNT(*) FROM ot2_messages WHERE to_uid=?", (uid,)).fetchone()[0]
            )
            unread = int(
                self.conn.execute(
                    "SELECT COUNT(*) FROM ot2_messages WHERE to_uid=? AND is_read=0", (uid,)
                ).fetchone()[0]
            )
            rows = self.conn.execute(
                "SELECT * FROM ot2_messages WHERE to_uid=? ORDER BY id DESC LIMIT ? OFFSET ?",
                (uid, per_page, offset),
            ).fetchall()
            return [dict(r) for r in rows], total, unread

    def count_unread(self, uid: int) -> int:
        with self.lock:
            return int(
                self.conn.execute(
                    "SELECT COUNT(*) FROM ot2_messages WHERE to_uid=? AND is_read=0", (uid,)
                ).fetchone()[0]
            )

    def get_message(self, msg_id: int) -> dict[str, Any] | None:
        with self.lock:
            row = self.conn.execute("SELECT * FROM ot2_messages WHERE id=?", (msg_id,)).fetchone()
            return self._row_to_dict(row)

    def mark_read(self, msg_id: int, uid: int) -> None:
        with self.lock:
            self.conn.execute("UPDATE ot2_messages SET is_read=1 WHERE id=? AND to_uid=?", (msg_id, uid))
            self.conn.commit()

    def toggle_like(self, msg_id: int, uid: int) -> tuple[bool, int]:
        with self.lock:
            row = self.conn.execute(
                "SELECT is_liked, to_uid FROM ot2_messages WHERE id=? AND to_uid=?", (msg_id, uid)
            ).fetchone()
            if not row:
                return False, 0
            nxt = 0 if row["is_liked"] else 1
            delta = 1 if nxt else -1
            self.conn.execute("UPDATE ot2_messages SET is_liked=? WHERE id=?", (nxt, msg_id))
            self.conn.execute(
                "UPDATE ot2_users SET likes_received = MAX(0, likes_received + ?) WHERE uid=?",
                (delta, uid),
            )
            self.conn.commit()
            return True, nxt

    def set_reply(self, msg_id: int, uid: int, reply_text: str) -> None:
        with self.lock:
            self.conn.execute(
                "UPDATE ot2_messages SET reply_text=?, is_read=1 WHERE id=? AND to_uid=?",
                (reply_text, msg_id, uid),
            )
            self.conn.commit()

    def delete_message(self, msg_id: int, uid: int) -> bool:
        with self.lock:
            cur = self.conn.execute("DELETE FROM ot2_messages WHERE id=? AND to_uid=?", (msg_id, uid))
            self.conn.commit()
            return cur.rowcount > 0

    def get_liked_messages(self, uid: int, limit: int = 8) -> list[dict[str, Any]]:
        with self.lock:
            rows = self.conn.execute(
                "SELECT * FROM ot2_messages WHERE to_uid=? AND is_liked=1 ORDER BY id DESC LIMIT ?",
                (uid, limit),
            ).fetchall()
            return [dict(r) for r in rows]

    def add_vote(self, uid: int, voter_uid: int, trait: str) -> tuple[bool, str]:
        ts = now_ts()
        with self.lock:
            recent = self.conn.execute(
                "SELECT 1 FROM ot2_votes WHERE uid=? AND voter_uid=? AND created > ?",
                (uid, voter_uid, ts - 86400),
            ).fetchone()
            if recent:
                return False, "Вы уже голосовали за этого человека за последние 24 часа."
            self.conn.execute(
                "INSERT INTO ot2_votes (uid, voter_uid, trait, created) VALUES (?, ?, ?, ?)",
                (uid, voter_uid, trait, ts),
            )
            self.conn.commit()
            return True, "Голос учтён!"

    def get_portrait(self, uid: int) -> dict[str, int]:
        with self.lock:
            rows = self.conn.execute(
                "SELECT trait, COUNT(*) AS cnt FROM ot2_votes WHERE uid=? GROUP BY trait",
                (uid,),
            ).fetchall()
            return {r["trait"]: int(r["cnt"]) for r in rows}

    def get_public_profiles(self, exclude_uid: int, page: int = 0, per_page: int = 5) -> tuple[list[dict[str, Any]], int]:
        offset = page * per_page
        with self.lock:
            total = int(
                self.conn.execute(
                    "SELECT COUNT(*) FROM ot2_users WHERE public_profile=1 AND banned=0 AND uid<>?",
                    (exclude_uid,),
                ).fetchone()[0]
            )
            rows = self.conn.execute(
                """
                SELECT * FROM ot2_users
                WHERE public_profile=1 AND banned=0 AND uid<>?
                ORDER BY last_seen DESC
                LIMIT ? OFFSET ?
                """,
                (exclude_uid, per_page, offset),
            ).fetchall()
            return [dict(r) for r in rows], total

    def get_random_target(self, exclude_uid: int) -> dict[str, Any] | None:
        with self.lock:
            row = self.conn.execute(
                """
                SELECT * FROM ot2_users
                WHERE allow_anon=1 AND banned=0 AND uid<>?
                ORDER BY RANDOM() LIMIT 1
                """,
                (exclude_uid,),
            ).fetchone()
            return self._row_to_dict(row)

    # --- Settings & Media ---

    def get_setting(self, key: str, default: str = "") -> str:
        with self.lock:
            row = self.conn.execute("SELECT value FROM ot_settings WHERE key=?", (key,)).fetchone()
            return str(row["value"]) if row else default

    def set_setting(self, key: str, value: str) -> None:
        with self.lock:
            self.conn.execute(
                "INSERT INTO ot_settings(key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (key, value),
            )
            self.conn.commit()

    def get_menu_media(self, menu_key: str) -> str | None:
        with self.lock:
            row = self.conn.execute(
                "SELECT file_id FROM ot_menu_media WHERE menu_key=?", (menu_key,)
            ).fetchone()
            return str(row["file_id"]) if row else None

    def set_menu_media(self, menu_key: str, file_id: str) -> None:
        with self.lock:
            self.conn.execute(
                "INSERT INTO ot_menu_media(menu_key, file_id, updated) VALUES (?, ?, ?) "
                "ON CONFLICT(menu_key) DO UPDATE SET file_id=excluded.file_id, updated=excluded.updated",
                (menu_key, file_id, now_ts()),
            )
            self.conn.commit()

    def del_menu_media(self, menu_key: str) -> None:
        with self.lock:
            self.conn.execute("DELETE FROM ot_menu_media WHERE menu_key=?", (menu_key,))
            self.conn.commit()

    def list_menu_media_keys(self) -> set[str]:
        with self.lock:
            rows = self.conn.execute("SELECT menu_key FROM ot_menu_media").fetchall()
            return {str(r["menu_key"]) for r in rows}

    # --- Payments ---

    def create_payment_order(
        self, uid: int, product_type: str, product_amount: int, price_rub: int
    ) -> dict[str, Any]:
        label = f"ot_{uid}_{secrets.token_hex(5)}"
        ts = now_ts()
        with self.lock:
            cur = self.conn.execute(
                """
                INSERT INTO ot2_payments (label, uid, product_type, product_amount, price_rub, status, created)
                VALUES (?, ?, ?, ?, ?, 'pending', ?)
                """,
                (label, uid, product_type, product_amount, price_rub, ts),
            )
            self.conn.commit()
            row = self.conn.execute("SELECT * FROM ot2_payments WHERE id=?", (cur.lastrowid,)).fetchone()
            return dict(row)

    def get_payment(self, order_id: int) -> dict[str, Any] | None:
        with self.lock:
            row = self.conn.execute("SELECT * FROM ot2_payments WHERE id=?", (order_id,)).fetchone()
            return self._row_to_dict(row)

    def get_payment_by_label(self, label: str) -> dict[str, Any] | None:
        with self.lock:
            row = self.conn.execute("SELECT * FROM ot2_payments WHERE label=?", (label,)).fetchone()
            return self._row_to_dict(row)

    def get_pending_payments(self, since_ts: int = 0) -> list[dict[str, Any]]:
        with self.lock:
            rows = self.conn.execute(
                "SELECT * FROM ot2_payments WHERE status='pending' AND created >= ? ORDER BY id DESC",
                (since_ts,),
            ).fetchall()
            return [dict(r) for r in rows]

    def complete_payment_atomic(
        self, order_id: int, operation_id: str, paid_amount: float
    ) -> dict[str, Any] | None:
        ts = now_ts()
        with self.lock:
            if operation_id:
                dup = self.conn.execute(
                    "SELECT id FROM ot2_payments WHERE operation_id=?", (operation_id,)
                ).fetchone()
                if dup:
                    return None
            cur = self.conn.execute(
                """
                UPDATE ot2_payments
                SET status='paid', operation_id=?, paid_amount=?, paid_at=?
                WHERE id=? AND status='pending'
                """,
                (operation_id or None, paid_amount, ts, order_id),
            )
            if cur.rowcount != 1:
                self.conn.rollback()
                return None

            order = dict(
                self.conn.execute("SELECT * FROM ot2_payments WHERE id=?", (order_id,)).fetchone()
            )
            uid = int(order["uid"])
            ptype = order["product_type"]
            pamount = int(order["product_amount"])

            if ptype == "premium":
                row = self.conn.execute("SELECT premium_until FROM ot2_users WHERE uid=?", (uid,)).fetchone()
                base = max(ts, int(row[0]) if row else 0)
                self.conn.execute(
                    "UPDATE ot2_users SET premium_until=? WHERE uid=?",
                    (base + pamount * 86400, uid),
                )
            elif ptype == "coins":
                self.conn.execute("UPDATE ot2_users SET coins = coins + ? WHERE uid=?", (pamount, uid))

            self.conn.commit()
            return order

    # --- Admin & Backup ---

    def get_all_user_ids(self) -> list[int]:
        with self.lock:
            rows = self.conn.execute("SELECT uid FROM ot2_users WHERE banned=0").fetchall()
            return [int(r[0]) for r in rows]

    def get_admin_stats(self) -> dict[str, Any]:
        ts_24h = now_ts() - 86400
        with self.lock:
            users_total = int(self.conn.execute("SELECT COUNT(*) FROM ot2_users").fetchone()[0])
            users_24h = int(
                self.conn.execute("SELECT COUNT(*) FROM ot2_users WHERE last_seen>=?", (ts_24h,)).fetchone()[0]
            )
            prem_active = int(
                self.conn.execute("SELECT COUNT(*) FROM ot2_users WHERE premium_until>?", (now_ts(),)).fetchone()[0]
            )
            msgs_total = int(self.conn.execute("SELECT COUNT(*) FROM ot2_messages").fetchone()[0])
            msgs_24h = int(
                self.conn.execute("SELECT COUNT(*) FROM ot2_messages WHERE created>=?", (ts_24h,)).fetchone()[0]
            )
            paid_cnt = int(
                self.conn.execute("SELECT COUNT(*) FROM ot2_payments WHERE status='paid'").fetchone()[0]
            )
            paid_sum = float(
                self.conn.execute(
                    "SELECT COALESCE(SUM(price_rub), 0) FROM ot2_payments WHERE status='paid'"
                ).fetchone()[0]
            )
            pending_cnt = int(
                self.conn.execute("SELECT COUNT(*) FROM ot2_payments WHERE status='pending'").fetchone()[0]
            )
            return {
                "users_total": users_total,
                "users_24h": users_24h,
                "prem_active": prem_active,
                "msgs_total": msgs_total,
                "msgs_24h": msgs_24h,
                "paid_cnt": paid_cnt,
                "paid_sum": paid_sum,
                "pending_cnt": pending_cnt,
            }

    def backup_to(self, dest_dir: Path, keep_days: int) -> Path:
        dest_dir.mkdir(parents=True, exist_ok=True)
        fname = f"backup_{datetime.now().strftime('%Y%m%d_%H%M%S')}.db"
        dest_path = dest_dir / fname
        with self.lock:
            dst = sqlite3.connect(str(dest_path))
            try:
                self.conn.backup(dst)
            finally:
                dst.close()
        cutoff = now_ts() - keep_days * 86400
        for p in dest_dir.glob("backup_*.db"):
            try:
                if p.stat().st_mtime < cutoff:
                    p.unlink()
            except OSError:
                pass
        return dest_path


DB = Database(CFG.db_path)


# ---------------------------------------------------------------------------
# Сервис ЮMoney (QuickPay + API + OAuth2)
# ---------------------------------------------------------------------------

class YooMoneyService:
    def get_token(self) -> str:
        raw = DB.get_setting("ym_token", "") or CFG.ym_token
        raw = raw.strip()
        if raw.lower().startswith("bearer "):
            raw = raw[7:].strip()
        return raw

    def diagnose_token(self, token: str | None = None) -> tuple[bool, str]:
        t = (token if token is not None else self.get_token()).strip()
        if not t:
            return False, "Токен не задан. Подключите его через кнопку «🔑 Подключить токен»."
        if re.fullmatch(r"[0-9a-fA-F]{64}", t):
            return (
                False,
                "Вставлен 64-символьный client_id или client_secret вместо OAuth access_token. "
                "Пройдите мастер «🔑 Подключить токен».",
            )
        if "." not in t:
            return (
                False,
                "Формат токена выглядит некорректно (обычно начинается с номера кошелька и содержит точку).",
            )
        return True, "OK"

    def build_quickpay_url(self, price_rub: int, label: str, payment_type: str = "AC") -> str:
        params = {
            "receiver": CFG.ym_wallet,
            "quickpay-form": "button",
            "paymentType": payment_type,
            "sum": str(price_rub),
            "label": label,
        }
        return f"https://yoomoney.ru/quickpay/confirm?{urlencode(params)}"

    async def create_oauth_url(
        self, client_id: str, redirect_uri: str = DEFAULT_YM_REDIRECT_URI
    ) -> tuple[bool, str]:
        form = {
            "client_id": client_id.strip(),
            "response_type": "code",
            "redirect_uri": redirect_uri.strip(),
            "scope": "account-info operation-history operation-details",
        }
        timeout = aiohttp.ClientTimeout(total=15)
        try:
            async with aiohttp.ClientSession(timeout=timeout) as session:
                async with session.post(
                    "https://yoomoney.ru/oauth/authorize",
                    data=form,
                    allow_redirects=False,
                ) as resp:
                    loc = resp.headers.get("Location", "")
                    body = await resp.text()
                    status = resp.status
        except Exception as e:
            return False, f"Сетевая ошибка при запросе к ЮMoney: {e}"

        if loc.startswith("/"):
            loc = "https://yoomoney.ru" + loc

        if loc and "error=" not in loc:
            return True, loc

        if "error=" in loc:
            return False, f"ЮMoney отклонил запрос (ошибка в редиректе):\n{loc}"

        if "invalid_request" in body:
            return (
                False,
                "ЮMoney вернул invalid_request.\n"
                "Проверьте, что:\n"
                "1) Указан client_id (не client_secret);\n"
                "2) Redirect URI буква в букву совпадает с настройками на yoomoney.ru/myservices.",
            )

        return False, f"Неожиданный ответ ЮMoney (HTTP {status})."

    async def exchange_oauth_code(
        self,
        client_id: str,
        code: str,
        redirect_uri: str = DEFAULT_YM_REDIRECT_URI,
        client_secret: str = "",
    ) -> tuple[bool, str]:
        form = {
            "code": code.strip(),
            "client_id": client_id.strip(),
            "grant_type": "authorization_code",
            "redirect_uri": redirect_uri.strip(),
        }
        if client_secret.strip():
            form["client_secret"] = client_secret.strip()

        timeout = aiohttp.ClientTimeout(total=15)
        try:
            async with aiohttp.ClientSession(timeout=timeout) as session:
                async with session.post("https://yoomoney.ru/oauth/token", data=form) as resp:
                    raw = await resp.text()
                    try:
                        data = await resp.json(content_type=None)
                    except Exception:
                        data = {}
        except Exception as e:
            return False, f"Ошибка обмена code на токен: {e}"

        if isinstance(data, dict) and data.get("access_token"):
            return True, str(data["access_token"]).strip()

        err = data.get("error", raw[:300]) if isinstance(data, dict) else raw[:300]
        return False, f"ЮMoney не выдал access_token: {err}"

    async def _api_post(self, endpoint: str, form: dict[str, Any] | None = None) -> dict[str, Any]:
        token = self.get_token()
        ok_fmt, diag = self.diagnose_token(token)
        if not ok_fmt:
            return {"ok": False, "status": 0, "error": diag}

        headers = {"Authorization": f"Bearer {token}"}
        timeout = aiohttp.ClientTimeout(total=15)
        try:
            async with aiohttp.ClientSession(timeout=timeout) as session:
                async with session.post(
                    f"https://yoomoney.ru/api/{endpoint}",
                    headers=headers,
                    data=form or {},
                ) as resp:
                    if resp.status == 401:
                        return {
                            "ok": False,
                            "status": 401,
                            "error": "HTTP 401 — access_token отклонён ЮMoney. Переподключите токен в админке.",
                        }
                    if resp.status >= 400:
                        txt = await resp.text()
                        return {"ok": False, "status": resp.status, "error": f"HTTP {resp.status}: {txt[:200]}"}
                    data = await resp.json(content_type=None)
                    if isinstance(data, dict) and data.get("error"):
                        return {"ok": False, "status": resp.status, "error": str(data["error"])}
                    return {"ok": True, "status": resp.status, "data": data}
        except Exception as e:
            return {"ok": False, "status": -1, "error": f"Сетевая ошибка: {e}"}

    async def account_info(self) -> dict[str, Any]:
        res = await self._api_post("account-info")
        if not res.get("ok"):
            return res
        d = res["data"]
        return {
            "ok": True,
            "account": d.get("account", ""),
            "balance": d.get("balance", 0),
            "currency": d.get("currency", "643"),
        }

    async def operation_history(self, label: str = "", records: int = 30) -> dict[str, Any]:
        form: dict[str, Any] = {
            "type": "deposition",
            "details": "true",
            "records": str(records),
        }
        if label:
            form["label"] = label
        return await self._api_post("operation-history", form)

    def _apply_operation_to_order(self, op: dict[str, Any]) -> dict[str, Any] | None:
        if op.get("status") != "success":
            return None
        if op.get("direction") != "in":
            return None
        label = str(op.get("label") or "").strip()
        if not label:
            return None
        order = DB.get_payment_by_label(label)
        if not order or order["status"] != "pending":
            return None
        amount = float(op.get("amount") or 0)
        if amount < float(order["price_rub"]) * 0.95:
            return None
        op_id = str(op.get("operation_id") or "").strip()
        if not op_id:
            return None
        return DB.complete_payment_atomic(int(order["id"]), op_id, amount)

    async def check_order(self, order_id: int) -> tuple[bool, str, dict[str, Any] | None]:
        order = DB.get_payment(order_id)
        if not order:
            return False, "Заказ не найден.", None
        if order["status"] == "paid":
            return True, "Заказ уже оплачен и зачислен.", order

        res = await self.operation_history(label=order["label"], records=10)
        if not res.get("ok"):
            return False, str(res.get("error", "Ошибка проверки ЮMoney")), None

        ops = res["data"].get("operations", []) or []
        for op in ops:
            completed = self._apply_operation_to_order(op)
            if completed:
                return True, "Оплата подтверждена!", completed
        return False, "Платёж ещё не поступил. Если вы только что оплатили — подождите 10–20 секунд и проверьте снова.", None

    async def scan_recent_payments(self) -> tuple[list[dict[str, Any]], str]:
        res = await self.operation_history(records=40)
        if not res.get("ok"):
            return [], str(res.get("error", "Ошибка ЮMoney"))
        credited: list[dict[str, Any]] = []
        for op in res["data"].get("operations", []) or []:
            completed = self._apply_operation_to_order(op)
            if completed:
                credited.append(completed)
        return credited, ""


YM = YooMoneyService()


# ---------------------------------------------------------------------------
# Отрисовка экранов (с поддержкой картинок для каждого из 20 меню)
# ---------------------------------------------------------------------------

def kb(*rows: list[InlineKeyboardButton]) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[r for r in rows if r])


def btn(text: str, data: str = "", url: str = "") -> InlineKeyboardButton:
    if url:
        return InlineKeyboardButton(text=text, url=url)
    return InlineKeyboardButton(text=text, callback_data=data)


def home_btn() -> InlineKeyboardButton:
    return btn("🏠 В меню", "scr:home")


async def render_screen(
    target: CallbackQuery | Message,
    menu_key: str,
    text: str,
    markup: InlineKeyboardMarkup | None = None,
    force_new: bool = False,
) -> None:
    file_id = DB.get_menu_media(menu_key)

    if isinstance(target, CallbackQuery):
        msg = target.message
        if msg is None:
            return
        has_photo = bool(msg.photo)

        if not force_new:
            try:
                if file_id and has_photo:
                    await msg.edit_media(
                        media=InputMediaPhoto(media=file_id, caption=text[:1000], parse_mode=ParseMode.HTML),
                        reply_markup=markup,
                    )
                    return
                if not file_id and not has_photo:
                    await msg.edit_text(
                        text=text[:4000],
                        reply_markup=markup,
                        disable_web_page_preview=True,
                    )
                    return
            except TelegramBadRequest as e:
                if "message is not modified" in str(e).lower():
                    return

        try:
            if file_id:
                await msg.answer_photo(photo=file_id, caption=text[:1000], reply_markup=markup)
            else:
                await msg.answer(text=text[:4000], reply_markup=markup, disable_web_page_preview=True)
            if not force_new:
                try:
                    await msg.delete()
                except Exception:
                    pass
        except TelegramBadRequest:
            await msg.answer(text=text[:4000], reply_markup=markup, disable_web_page_preview=True)
    else:
        try:
            if file_id:
                await target.answer_photo(photo=file_id, caption=text[:1000], reply_markup=markup)
            else:
                await target.answer(text=text[:4000], reply_markup=markup, disable_web_page_preview=True)
        except TelegramBadRequest:
            await target.answer(text=text[:4000], reply_markup=markup, disable_web_page_preview=True)


# ---------------------------------------------------------------------------
# Генераторы экранов
# ---------------------------------------------------------------------------

def build_home_screen(user: dict[str, Any]) -> tuple[str, InlineKeyboardMarkup]:
    uid = int(user["uid"])
    unread = DB.count_unread(uid)
    prem_str = f"✨ до {fmt_dt(int(user['premium_until']))}" if is_premium(user) else "Обычный"
    inbox_label = f"📥 Входящие ({unread})" if unread else "📥 Входящие"

    text = (
        f"🎭 <b>{esc(CFG.bot_name)}</b> — анонимные вопросы и комплименты\n\n"
        f"👤 <b>{esc(user.get('first_name'))}</b>\n"
        f"🪙 Монеты: <b>{user['coins']}</b> | 💎 Статус: <b>{prem_str}</b>\n"
        f"📩 Новых сообщений: <b>{unread}</b>\n\n"
        f"🔗 Твоя ссылка:\n<code>{make_bot_link('u_' + user['slug'])}</code>"
    )
    rows = [
        [btn(inbox_label, "inbox:0"), btn("🔗 Моя ссылка", "scr:links")],
        [btn("💌 Комплименты", "scr:compliments"), btn("🎭 Портрет", "scr:portrait")],
        [btn("❤️ Лайки", "scr:likes"), btn("🌐 Каталог", "pub_browse:0")],
        [btn("🏪 Магазин", "scr:shop"), btn("👥 Рефералы", "scr:refs")],
        [btn("👤 Профиль", "scr:profile"), btn("⚙️ Настройки", "scr:settings")],
    ]
    if uid == CFG.owner_id:
        rows.append([btn("👑 Админ-панель", "scr:admin")])
    return text, kb(*rows)


def build_inbox_screen(uid: int, page: int = 0) -> tuple[str, InlineKeyboardMarkup]:
    msgs, total, unread = DB.get_inbox(uid, page=page, per_page=6)
    if not msgs:
        return (
            "📥 <b>Входящие сообщения</b>\n\n"
            "Пока здесь пусто. Поделись своей ссылкой с друзьями или в соцсетях — "
            "и первые анонимки сразу появятся тут!",
            kb([btn("🔗 Моя ссылка", "scr:links"), home_btn()]),
        )

    lines = [f"📥 <b>Входящие</b> (всего: {total}, новых: {unread})\n"]
    rows: list[list[InlineKeyboardButton]] = []
    for m in msgs:
        badge = "🆕" if not m["is_read"] else ("❤️" if m["is_liked"] else "📩")
        kind_tag = "💌" if m["is_compliment"] else ""
        preview = clip_plain(m["text"], 32)
        lines.append(f"{badge}{kind_tag} <b>#{m['id']}</b>: {esc(preview)}")
        rows.append([btn(f"{badge} #{m['id']} • {preview}", f"msg_read:{m['id']}:{page}")])

    nav: list[InlineKeyboardButton] = []
    if page > 0:
        nav.append(btn("⬅️ Назад", f"inbox:{page - 1}"))
    if (page + 1) * 6 < total:
        nav.append(btn("Вперёд ➡️", f"inbox:{page + 1}"))
    if nav:
        rows.append(nav)
    rows.append([home_btn()])
    return "\n".join(lines), kb(*rows)


def build_read_message_screen(m: dict[str, Any], user: dict[str, Any], page: int) -> tuple[str, InlineKeyboardMarkup]:
    kind_title = "💌 Анонимный комплимент" if m["is_compliment"] else "📩 Анонимное сообщение"
    like_txt = "💔 Убрать лайк" if m["is_liked"] else "❤️ Лайкнуть"
    reply_block = f"\n\n💬 <b>Твой ответ:</b>\n{esc(m['reply_text'])}" if m["reply_text"] else ""

    text = (
        f"{kind_title} <b>#{m['id']}</b>\n"
        f"🕒 {fmt_dt(int(m['created']))}\n\n"
        f"«{esc(m['text'])}»"
        f"{reply_block}"
    )
    rows = [
        [btn(like_txt, f"msg_like:{m['id']}:{page}"), btn("💬 Ответить", f"msg_reply:{m['id']}")],
    ]
    if m.get("from_uid"):
        rows.append([btn(f"🕵️ Подсказка об авторе ({HINT_PRICE_COINS} 🪙)", f"msg_hint:{m['id']}")])
    rows.append([btn("🗑 Удалить", f"msg_del:{m['id']}:{page}"), btn("📥 К списку", f"inbox:{page}")])
    rows.append([home_btn()])
    return text, kb(*rows)


def build_links_screen(user: dict[str, Any]) -> tuple[str, InlineKeyboardMarkup]:
    link = make_bot_link(f"u_{user['slug']}")
    vote_link = make_bot_link(f"vote_{user['slug']}")
    text = (
        "🔗 <b>Твои персональные ссылки</b>\n\n"
        f"📩 Для анонимных сообщений:\n<code>{link}</code>\n\n"
        f"🎭 Для оценки твоего портрета:\n<code>{vote_link}</code>\n\n"
        "<i>Нажми на ссылку, чтобы скопировать, и размести в профиле Telegram / TikTok / Instagram.</i>"
    )
    return text, kb(
        [btn("📤 Поделиться ссылкой", "scr:share")],
        [btn("🎲 Новая случайная", "slug_regen"), btn("✏️ Свой адрес", "slug_custom")],
        [home_btn()],
    )


def build_share_screen(user: dict[str, Any]) -> tuple[str, InlineKeyboardMarkup]:
    link = make_bot_link(f"u_{user['slug']}")
    share_msg = f"Задай мне любой вопрос анонимно 🎭\n{link}"
    tg_share = f"https://t.me/share/url?url={urlencode({'': link})[1:]}&text={urlencode({'': 'Напиши мне анонимно 🎭'})[1:]}"
    text = (
        "📤 <b>Поделиться ссылкой</b>\n\n"
        "Готовый текст для истории или канала:\n\n"
        f"<code>{esc(share_msg)}</code>"
    )
    return text, kb(
        [btn("📨 Переслать в Telegram", url=tg_share)],
        [btn("🔗 Назад к ссылкам", "scr:links"), home_btn()],
    )


def build_likes_screen(uid: int) -> tuple[str, InlineKeyboardMarkup]:
    liked = DB.get_liked_messages(uid, limit=8)
    user = DB.get_user(uid) or {}
    lines = [f"❤️ <b>Понравившиеся сообщения</b> (всего лайков: {user.get('likes_received', 0)})\n"]
    if not liked:
        lines.append("Ты ещё не лайкнул ни одного сообщения. Открой входящие и нажми ❤️ под лучшими!")
    else:
        for m in liked:
            lines.append(f"• <b>#{m['id']}</b>: {esc(clip_plain(m['text'], 70))}")
    return "\n".join(lines), kb([btn("📥 Входящие", "inbox:0"), home_btn()])


def build_portrait_screen(user: dict[str, Any]) -> tuple[str, InlineKeyboardMarkup]:
    counts = DB.get_portrait(int(user["uid"]))
    total = sum(counts.values())
    vote_link = make_bot_link(f"vote_{user['slug']}")

    lines = [f"🎭 <b>Твой анонимный портрет</b> (голосов: {total})\n"]
    for key, title in PORTRAIT_TRAITS:
        c = counts.get(key, 0)
        pct = int((c / total) * 100) if total else 0
        bars = "▓" * (pct // 15) + "░" * max(0, 6 - (pct // 15))
        lines.append(f"{title}: <b>{c}</b> ({pct}%) {bars}")

    lines.append(f"\n🔗 Ссылка для голосования:\n<code>{vote_link}</code>")
    return "\n".join(lines), kb([btn("📤 Поделиться", "scr:share"), home_btn()])


def build_vote_screen(target: dict[str, Any]) -> tuple[str, InlineKeyboardMarkup]:
    text = (
        f"🎭 <b>Какой человек {esc(target.get('first_name'))}?</b>\n\n"
        "Выбери черту, которая лучше всего описывает этого пользователя (анонимно):"
    )
    rows: list[list[InlineKeyboardButton]] = []
    pair: list[InlineKeyboardButton] = []
    for key, title in PORTRAIT_TRAITS:
        pair.append(btn(title, f"vote_trait:{target['uid']}:{key}"))
        if len(pair) == 2:
            rows.append(pair)
            pair = []
    if pair:
        rows.append(pair)
    rows.append([btn("✍️ Написать сообщение", f"write_to:{target['uid']}"), home_btn()])
    return text, kb(*rows)


def build_shop_screen(user: dict[str, Any]) -> tuple[str, InlineKeyboardMarkup]:
    prem_str = f"активен до {fmt_dt(int(user['premium_until']))}" if is_premium(user) else "не активен"
    text = (
        "🏪 <b>Магазин</b>\n\n"
        f"🪙 Баланс монет: <b>{user['coins']}</b>\n"
        f"💎 Premium: <b>{prem_str}</b>\n\n"
        "<b>Что даёт Premium:</b>\n"
        "• Безлимит на отправку сообщений в день\n"
        "• Установка красивой персональной ссылки\n"
        "• Скидки и приоритет в каталоге анкет"
    )
    rows = []
    if CFG.ym_enabled and CFG.ym_wallet:
        rows.append([btn("💳 Купить через ЮMoney (₽)", "scr:shop_ym")])
    rows.append([btn("🪙 Обменять монеты на Premium", "scr:shop_bonus")])
    rows.append([home_btn()])
    return text, kb(*rows)


def build_shop_ym_screen() -> tuple[str, InlineKeyboardMarkup]:
    text = (
        "💳 <b>Покупка через ЮMoney</b>\n\n"
        "Оплата банковской картой или кошельком ЮMoney.\n"
        "После оплаты зачисление происходит автоматически!\n\n"
        "<b>💎 Premium-подписка:</b>\n"
        "• 7 дней — 99 ₽\n"
        "• 30 дней — 249 ₽\n"
        "• 90 дней — 599 ₽\n\n"
        "<b>🪙 Пакеты монет:</b>\n"
        "• 300 🪙 — 79 ₽\n"
        "• 1000 🪙 — 199 ₽\n"
        "• 3000 🪙 — 499 ₽"
    )
    rows = [
        [btn(f"💎 {d} дн. — {p} ₽", f"shop_buy_prem:{d}") for d, p in YM_PREMIUM_TARIFFS.items()],
        [btn(f"🪙 {c} — {p} ₽", f"shop_buy_coins:{c}") for c, p in YM_COIN_TARIFFS.items()],
        [btn("🏪 Назад в магазин", "scr:shop"), home_btn()],
    ]
    return text, kb(*rows)


def build_shop_bonus_screen(user: dict[str, Any]) -> tuple[str, InlineKeyboardMarkup]:
    text = (
        "🪙 <b>Обмен монет</b>\n\n"
        f"Твой баланс: <b>{user['coins']} 🪙</b>\n\n"
        "Выбери срок Premium за монеты:"
    )
    rows = [
        [btn(f"💎 Premium {d} дней — {cost} 🪙", f"bonus_prem:{d}")]
        for d, cost in BONUS_PREMIUM_TARIFFS.items()
    ]
    rows.append([btn("🏪 Назад в магазин", "scr:shop"), home_btn()])
    return text, kb(*rows)


def build_refs_screen(user: dict[str, Any]) -> tuple[str, InlineKeyboardMarkup]:
    ref_link = make_bot_link(f"ref_{user['uid']}")
    text = (
        "👥 <b>Реферальная программа</b>\n\n"
        f"Приглашено друзей: <b>{user['refs_count']}</b>\n\n"
        "За каждого друга по твоей ссылке:\n"
        "• Тебе: <b>+50 🪙</b>\n"
        "• Другу: <b>+25 🪙</b> бонусом на старт\n\n"
        f"🔗 Твоя реферальная ссылка:\n<code>{ref_link}</code>"
    )
    return text, kb([home_btn()])


def build_profile_screen(user: dict[str, Any]) -> tuple[str, InlineKeyboardMarkup]:
    prem_str = f"✨ до {fmt_dt(int(user['premium_until']))}" if is_premium(user) else "Обычный"
    bio = esc(user.get("bio") or "Не заполнено")
    text = (
        "👤 <b>Мой профиль</b>\n\n"
        f"Имя: <b>{esc(user.get('first_name'))}</b> (ID: <code>{user['uid']}</code>)\n"
        f"Статус: <b>{prem_str}</b>\n"
        f"Монеты: <b>{user['coins']} 🪙</b>\n"
        f"О себе: <i>{bio}</i>\n\n"
        f"📥 Получено: <b>{user['total_received']}</b> | 📤 Отправлено: <b>{user['total_sent']}</b>\n"
        f"❤️ Лайков: <b>{user['likes_received']}</b> | 👥 Рефералов: <b>{user['refs_count']}</b>"
    )
    return text, kb(
        [btn("📊 Статистика", "scr:stats"), btn("⚙️ Настройки", "scr:settings")],
        [btn("🌐 Каталог анкет", "pub_browse:0"), home_btn()],
    )


def build_stats_screen(user: dict[str, Any]) -> tuple[str, InlineKeyboardMarkup]:
    counts = DB.get_portrait(int(user["uid"]))
    votes_total = sum(counts.values())
    text = (
        "📊 <b>Подробная статистика</b>\n\n"
        f"📅 В боте с: <b>{fmt_dt(int(user['created']))}</b>\n"
        f"📩 Входящих всего: <b>{user['total_received']}</b>\n"
        f"✍️ Отправлено всего: <b>{user['total_sent']}</b>\n"
        f"❤️ Лайков на сообщениях: <b>{user['likes_received']}</b>\n"
        f"🎭 Оценок в портрете: <b>{votes_total}</b>\n"
        f"👥 Приглашено друзей: <b>{user['refs_count']}</b>\n\n"
        f"🆘 Поддержка: {esc(CFG.support_username)}"
    )
    return text, kb([btn("👤 Профиль", "scr:profile"), home_btn()])


def build_settings_screen(user: dict[str, Any]) -> tuple[str, InlineKeyboardMarkup]:
    anon_st = "✅ Вкл" if user["allow_anon"] else "❌ Выкл"
    pub_st = "✅ В каталоге" if user["public_profile"] else "❌ Скрыта"
    not_st = "✅ Вкл" if user["notify_new"] else "❌ Выкл"
    text = (
        "⚙️ <b>Настройки профиля</b>\n\n"
        f"• Приём анонимных сообщений: <b>{anon_st}</b>\n"
        f"• Показывать анкету в каталоге: <b>{pub_st}</b>\n"
        f"• Уведомления о новых сообщениях: <b>{not_st}</b>\n"
        f"• Описание (о себе): <i>{esc(user.get('bio') or 'не задано')}</i>"
    )
    return text, kb(
        [btn(f"📩 Анонимки: {anon_st}", "set_toggle:allow_anon")],
        [btn(f"🌐 Каталог: {pub_st}", "set_toggle:public_profile")],
        [btn(f"🔔 Уведомления: {not_st}", "set_toggle:notify_new")],
        [btn("✏️ Изменить «О себе»", "set_bio")],
        [home_btn()],
    )


def build_admin_screen() -> tuple[str, InlineKeyboardMarkup]:
    st = DB.get_admin_stats()
    text = (
        f"👑 <b>Админ-панель</b> (v{VERSION})\n\n"
        f"👥 Пользователей: <b>{st['users_total']}</b> (за 24ч: {st['users_24h']})\n"
        f"💎 Активных Premium: <b>{st['prem_active']}</b>\n"
        f"📩 Сообщений всего: <b>{st['msgs_total']}</b> (за 24ч: {st['msgs_24h']})\n"
        f"💳 Оплачено заказов: <b>{st['paid_cnt']}</b> на <b>{st['paid_sum']:.0f} ₽</b>\n"
        f"⏳ Ожидают оплаты: <b>{st['pending_cnt']}</b>"
    )
    return text, kb(
        [btn("💳 ЮMoney", "adm_ym"), btn("🖼 Картинки меню", "adm_media:0")],
        [btn("📣 Рассылка", "adm_broadcast"), btn("💾 Бэкап БД", "adm_backup")],
        [home_btn()],
    )


def build_adm_media_list(page: int = 0) -> tuple[str, InlineKeyboardMarkup]:
    keys = list(MENU_SCREENS.keys())
    per_page = 8
    total = len(keys)
    chunk = keys[page * per_page : (page + 1) * per_page]
    has_media = DB.list_menu_media_keys()

    text = (
        "🖼 <b>Управление картинками меню</b>\n\n"
        f"Прикреплено картинок: <b>{len(has_media)} / {total}</b>\n"
        "Выбери экран для просмотра, загрузки или удаления картинки:"
    )
    rows: list[list[InlineKeyboardButton]] = []
    for k in chunk:
        mark = "🖼" if k in has_media else "▫️"
        rows.append([btn(f"{mark} {MENU_SCREENS[k]} ({k})", f"adm_media_item:{k}")])

    nav: list[InlineKeyboardButton] = []
    if page > 0:
        nav.append(btn("⬅️", f"adm_media:{page - 1}"))
    if (page + 1) * per_page < total:
        nav.append(btn("➡️", f"adm_media:{page + 1}"))
    if nav:
        rows.append(nav)
    rows.append([btn("👑 В админку", "scr:admin"), home_btn()])
    return text, kb(*rows)


# ---------------------------------------------------------------------------
# Роутер и обработчики
# ---------------------------------------------------------------------------

router = Router()


@router.message(CommandStart())
async def cmd_start(msg: Message) -> None:
    if not msg.from_user:
        return
    clear_state(msg.from_user.id)

    args = ""
    if msg.text and " " in msg.text:
        args = msg.text.split(" ", 1)[1].strip()

    ref_by = 0
    if args.startswith("ref_") and args[4:].isdigit():
        ref_by = int(args[4:])

    user, _ = DB.ensure_user(
        msg.from_user.id,
        msg.from_user.username,
        msg.from_user.first_name,
        ref_by=ref_by,
    )
    if user["banned"]:
        await msg.answer("⛔️ Ваш аккаунт заблокирован.")
        return

    if args.startswith("u_"):
        target = DB.resolve_target(args[2:])
        if not target:
            await msg.answer("❌ Пользователь по этой ссылке не найден.")
        elif int(target["uid"]) == msg.from_user.id:
            await msg.answer("🙂 Это твоя собственная ссылка! Отправь её друзьям.")
        elif not target["allow_anon"]:
            await msg.answer("🔒 Этот пользователь временно отключил приём анонимных сообщений.")
        else:
            set_state(msg.from_user.id, "write_msg", {"to_uid": int(target["uid"]), "is_compliment": 0})
            await render_screen(
                msg,
                "write",
                f"✍️ <b>Написать анонимное сообщение</b>\n\n"
                f"Получатель: <b>{esc(target['first_name'])}</b>\n"
                f"Отправь текст сообщения (от 3 до {CFG.msg_max_length} символов):",
                kb([btn("❌ Отмена", "scr:home")]),
            )
            return

    if args.startswith("vote_"):
        target = DB.resolve_target(args[5:])
        if not target:
            await msg.answer("❌ Пользователь не найден.")
        elif int(target["uid"]) == msg.from_user.id:
            t, m = build_portrait_screen(user)
            await render_screen(msg, "portrait", t, m)
            return
        else:
            t, m = build_vote_screen(target)
            await render_screen(msg, "vote", t, m)
            return

    if args.startswith("pub_") and args[4:].isdigit():
        target = DB.get_user(int(args[4:]))
        if target and target["public_profile"]:
            await show_public_profile(msg, target)
            return

    t, m = build_home_screen(user)
    await render_screen(msg, "home", t, m)


@router.message(Command("admin"))
async def cmd_admin(msg: Message) -> None:
    if not msg.from_user or msg.from_user.id != CFG.owner_id:
        return
    clear_state(msg.from_user.id)
    t, m = build_admin_screen()
    await render_screen(msg, "admin", t, m)


@router.message(Command("cancel"))
async def cmd_cancel(msg: Message) -> None:
    if not msg.from_user:
        return
    clear_state(msg.from_user.id)
    user, _ = DB.ensure_user(msg.from_user.id, msg.from_user.username, msg.from_user.first_name)
    t, m = build_home_screen(user)
    await render_screen(msg, "home", t, m)


async def show_public_profile(target_msg: CallbackQuery | Message, profile: dict[str, Any]) -> None:
    bio = esc(profile.get("bio") or "Пользователь ещё не добавил описание.")
    text = (
        f"🪪 <b>Анкета пользователя {esc(profile['first_name'])}</b>\n\n"
        f"О себе: <i>{bio}</i>\n"
        f"📩 Получено сообщений: <b>{profile['total_received']}</b>\n"
        f"❤️ Лайков: <b>{profile['likes_received']}</b>"
    )
    markup = kb(
        [btn("✍️ Написать анонимку", f"write_to:{profile['uid']}")],
        [btn("🎭 Оценить портрет", f"open_vote:{profile['uid']}")],
        [btn("🌐 К каталогу", "pub_browse:0"), home_btn()],
    )
    await render_screen(target_msg, "public_profile", text, markup)


# ---------------------------------------------------------------------------
# Callback-обработчики
# ---------------------------------------------------------------------------

@router.callback_query(F.data.startswith("scr:"))
async def cb_screen(cb: CallbackQuery) -> None:
    if not cb.from_user:
        return
    clear_state(cb.from_user.id)
    user, _ = DB.ensure_user(cb.from_user.id, cb.from_user.username, cb.from_user.first_name)
    key = cb.data.split(":", 1)[1]

    if key == "home":
        t, m = build_home_screen(user)
    elif key == "links":
        t, m = build_links_screen(user)
    elif key == "share":
        t, m = build_share_screen(user)
    elif key == "likes":
        t, m = build_likes_screen(user["uid"])
    elif key == "portrait":
        t, m = build_portrait_screen(user)
    elif key == "compliments":
        t = (
            "💌 <b>Анонимные комплименты</b>\n\n"
            "Подними настроение случайному человеку или отправь тёплые слова другу!"
        )
        m = kb(
            [btn("🎲 Случайному человеку", "comp_rand")],
            [btn("🌐 Выбрать из каталога", "pub_browse:0")],
            [home_btn()],
        )
    elif key == "shop":
        t, m = build_shop_screen(user)
    elif key == "shop_ym":
        t, m = build_shop_ym_screen()
    elif key == "shop_bonus":
        t, m = build_shop_bonus_screen(user)
    elif key == "refs":
        t, m = build_refs_screen(user)
    elif key == "profile":
        t, m = build_profile_screen(user)
    elif key == "stats":
        t, m = build_stats_screen(user)
    elif key == "settings":
        t, m = build_settings_screen(user)
    elif key == "admin":
        if cb.from_user.id != CFG.owner_id:
            await cb.answer("Нет доступа", show_alert=True)
            return
        t, m = build_admin_screen()
    else:
        t, m = build_home_screen(user)
        key = "home"

    await render_screen(cb, key, t, m)
    await cb.answer()


@router.callback_query(F.data.startswith("inbox:"))
async def cb_inbox(cb: CallbackQuery) -> None:
    page = int(cb.data.split(":")[1])
    t, m = build_inbox_screen(cb.from_user.id, page=page)
    await render_screen(cb, "inbox", t, m)
    await cb.answer()


@router.callback_query(F.data.startswith("msg_read:"))
async def cb_msg_read(cb: CallbackQuery) -> None:
    _, mid_s, page_s = cb.data.split(":")
    msg_id, page = int(mid_s), int(page_s)
    m = DB.get_message(msg_id)
    if not m or int(m["to_uid"]) != cb.from_user.id:
        await cb.answer("Сообщение не найдено", show_alert=True)
        return
    DB.mark_read(msg_id, cb.from_user.id)
    m = DB.get_message(msg_id) or m
    user = DB.get_user(cb.from_user.id) or {}
    t, mk = build_read_message_screen(m, user, page)
    await render_screen(cb, "read_message", t, mk)
    await cb.answer()


@router.callback_query(F.data.startswith("msg_like:"))
async def cb_msg_like(cb: CallbackQuery) -> None:
    _, mid_s, page_s = cb.data.split(":")
    msg_id, page = int(mid_s), int(page_s)
    ok, liked = DB.toggle_like(msg_id, cb.from_user.id)
    if not ok:
        await cb.answer("Ошибка", show_alert=True)
        return
    m = DB.get_message(msg_id)
    user = DB.get_user(cb.from_user.id) or {}
    if m:
        t, mk = build_read_message_screen(m, user, page)
        await render_screen(cb, "read_message", t, mk)
    await cb.answer("❤️ Лайк поставлен!" if liked else "💔 Лайк убран")


@router.callback_query(F.data.startswith("msg_del:"))
async def cb_msg_del(cb: CallbackQuery) -> None:
    _, mid_s, page_s = cb.data.split(":")
    DB.delete_message(int(mid_s), cb.from_user.id)
    t, mk = build_inbox_screen(cb.from_user.id, page=int(page_s))
    await render_screen(cb, "inbox", t, mk)
    await cb.answer("🗑 Удалено")


@router.callback_query(F.data.startswith("msg_reply:"))
async def cb_msg_reply(cb: CallbackQuery) -> None:
    msg_id = int(cb.data.split(":")[1])
    m = DB.get_message(msg_id)
    if not m or int(m["to_uid"]) != cb.from_user.id:
        await cb.answer("Не найдено", show_alert=True)
        return
    set_state(cb.from_user.id, "reply_msg", {"msg_id": msg_id})
    await cb.message.answer(
        f"💬 Напиши ответ на сообщение <b>#{msg_id}</b> (он придёт отправителю анонимно, без раскрытия тебя):",
        reply_markup=kb([btn("❌ Отмена", "inbox:0")]),
    )
    await cb.answer()


@router.callback_query(F.data.startswith("msg_hint:"))
async def cb_msg_hint(cb: CallbackQuery) -> None:
    msg_id = int(cb.data.split(":")[1])
    m = DB.get_message(msg_id)
    if not m or int(m["to_uid"]) != cb.from_user.id or not m.get("from_uid"):
        await cb.answer("Нет данных об отправителе.", show_alert=True)
        return
    if not DB.spend_coins(cb.from_user.id, HINT_PRICE_COINS):
        await cb.answer(f"Недостаточно монет! Нужно {HINT_PRICE_COINS} 🪙", show_alert=True)
        return
    sender = DB.get_user(int(m["from_uid"]))
    if not sender:
        await cb.answer("Отправитель не найден.", show_alert=True)
        return
    name = sender.get("first_name") or "Пользователь"
    first_ch = name[0]
    uname = sender.get("username") or ""
    hint_uname = f", юзернейм начинается с @{uname[0]}..." if uname else ""
    await cb.message.answer(
        f"🕵️ <b>Подсказка по сообщению #{msg_id}:</b>\n"
        f"Имя начинается на «<b>{esc(first_ch)}</b>», длина имени: {len(name)} симв.{esc(hint_uname)}"
    )
    await cb.answer()


@router.callback_query(F.data.startswith("write_to:"))
async def cb_write_to(cb: CallbackQuery) -> None:
    to_uid = int(cb.data.split(":")[1])
    target = DB.get_user(to_uid)
    if not target or not target["allow_anon"]:
        await cb.answer("Пользователь закрыл приём сообщений.", show_alert=True)
        return
    set_state(cb.from_user.id, "write_msg", {"to_uid": to_uid, "is_compliment": 0})
    await render_screen(
        cb,
        "write",
        f"✍️ <b>Написать сообщение</b> для <b>{esc(target['first_name'])}</b>\n\n"
        f"Отправь текст от 3 до {CFG.msg_max_length} символов:",
        kb([btn("❌ Отмена", "scr:home")]),
    )
    await cb.answer()


@router.callback_query(F.data == "comp_rand")
async def cb_comp_rand(cb: CallbackQuery) -> None:
    target = DB.get_random_target(cb.from_user.id)
    if not target:
        await cb.answer("Пока нет доступных анкет для случайного комплимента.", show_alert=True)
        return
    tpl = random.choice(COMPLIMENT_TEMPLATES)
    set_state(cb.from_user.id, "write_msg", {"to_uid": int(target["uid"]), "is_compliment": 1})
    await render_screen(
        cb,
        "compliments",
        f"💌 <b>Случайный получатель найден!</b> ({esc(target['first_name'])})\n\n"
        f"Напиши свой комплимент или нажми кнопку ниже, чтобы отправить готовый:\n"
        f"<i>«{esc(tpl)}»</i>",
        kb(
            [btn("✨ Отправить готовый", f"comp_send_tpl:{target['uid']}")],
            [btn("🎲 Другой человек", "comp_rand"), home_btn()],
        ),
    )
    await cb.answer()


@router.callback_query(F.data.startswith("comp_send_tpl:"))
async def cb_comp_send_tpl(cb: CallbackQuery) -> None:
    to_uid = int(cb.data.split(":")[1])
    ok_lim, _ = DB.check_and_inc_daily_limit(cb.from_user.id, CFG.free_messages_day)
    if not ok_lim:
        await cb.answer("Лимит сообщений на сегодня исчерпан!", show_alert=True)
        return
    tpl = random.choice(COMPLIMENT_TEMPLATES)
    DB.create_message(to_uid, cb.from_user.id, tpl, kind="compliment", is_compliment=1)
    DB.add_coins(cb.from_user.id, 5)
    clear_state(cb.from_user.id)

    target = DB.get_user(to_uid)
    if target and target["notify_new"]:
        try:
            await cb.bot.send_message(
                to_uid,
                "💌 <b>Тебе пришёл анонимный комплимент!</b>\nЗагляни во входящие 👇",
                reply_markup=kb([btn("📥 Открыть входящие", "inbox:0")]),
            )
        except Exception:
            pass
    await cb.answer("💌 Комплимент отправлен! +5 🪙", show_alert=True)
    user = DB.get_user(cb.from_user.id) or {}
    t, m = build_home_screen(user)
    await render_screen(cb, "home", t, m)


@router.callback_query(F.data.startswith("open_vote:"))
async def cb_open_vote(cb: CallbackQuery) -> None:
    uid = int(cb.data.split(":")[1])
    target = DB.get_user(uid)
    if not target:
        await cb.answer("Не найден", show_alert=True)
        return
    t, m = build_vote_screen(target)
    await render_screen(cb, "vote", t, m)
    await cb.answer()


@router.callback_query(F.data.startswith("vote_trait:"))
async def cb_vote_trait(cb: CallbackQuery) -> None:
    _, uid_s, trait = cb.data.split(":")
    uid = int(uid_s)
    if uid == cb.from_user.id:
        await cb.answer("Нельзя голосовать за себя!", show_alert=True)
        return
    ok, msg_txt = DB.add_vote(uid, cb.from_user.id, trait)
    await cb.answer(msg_txt, show_alert=True)
    if ok:
        target = DB.get_user(uid)
        if target and target["notify_new"]:
            try:
                await cb.bot.send_message(uid, "🎭 Кто-то оценил твой анонимный портрет!")
            except Exception:
                pass


@router.callback_query(F.data == "slug_regen")
async def cb_slug_regen(cb: CallbackQuery) -> None:
    new_slug = make_slug()
    ok, res = DB.update_slug(cb.from_user.id, new_slug)
    if ok:
        user = DB.get_user(cb.from_user.id) or {}
        t, m = build_links_screen(user)
        await render_screen(cb, "links", t, m)
        await cb.answer("🎲 Ссылка обновлена!")
    else:
        await cb.answer(res, show_alert=True)


@router.callback_query(F.data == "slug_custom")
async def cb_slug_custom(cb: CallbackQuery) -> None:
    user = DB.get_user(cb.from_user.id)
    if not is_premium(user):
        await cb.answer("Свой красивый адрес доступен с Premium-подпиской!", show_alert=True)
        return
    set_state(cb.from_user.id, "set_slug")
    await cb.message.answer(
        "✏️ Отправь новый адрес для ссылки (от 3 до 24 латинских букв/цифр, без пробелов):",
        reply_markup=kb([btn("❌ Отмена", "scr:links")]),
    )
    await cb.answer()


@router.callback_query(F.data.startswith("set_toggle:"))
async def cb_set_toggle(cb: CallbackQuery) -> None:
    field = cb.data.split(":")[1]
    DB.toggle_user_flag(cb.from_user.id, field)
    user = DB.get_user(cb.from_user.id) or {}
    t, m = build_settings_screen(user)
    await render_screen(cb, "settings", t, m)
    await cb.answer("Сохранено")


@router.callback_query(F.data == "set_bio")
async def cb_set_bio(cb: CallbackQuery) -> None:
    set_state(cb.from_user.id, "set_bio")
    await cb.message.answer(
        "✏️ Напиши короткое описание о себе (до 200 символов):",
        reply_markup=kb([btn("❌ Отмена", "scr:settings")]),
    )
    await cb.answer()


@router.callback_query(F.data.startswith("pub_browse:"))
async def cb_pub_browse(cb: CallbackQuery) -> None:
    page = int(cb.data.split(":")[1])
    profiles, total = DB.get_public_profiles(cb.from_user.id, page=page, per_page=5)
    if not profiles:
        await render_screen(
            cb,
            "publish",
            "🌐 <b>Каталог анкет</b>\n\nПока нет открытых анкет других пользователей.",
            kb([home_btn()]),
        )
        await cb.answer()
        return

    lines = [f"🌐 <b>Каталог анкет</b> (всего открыто: {total})\n"]
    rows: list[list[InlineKeyboardButton]] = []
    for p in profiles:
        prem = "💎 " if is_premium(p) else ""
        bio_short = clip_plain(p.get("bio") or "Открыт к общению", 32)
        lines.append(f"• {prem}<b>{esc(p['first_name'])}</b> — <i>{esc(bio_short)}</i>")
        rows.append([btn(f"{prem}{p['first_name']}", f"pub_view:{p['uid']}")])

    nav: list[InlineKeyboardButton] = []
    if page > 0:
        nav.append(btn("⬅️", f"pub_browse:{page - 1}"))
    if (page + 1) * 5 < total:
        nav.append(btn("➡️", f"pub_browse:{page + 1}"))
    if nav:
        rows.append(nav)
    rows.append([home_btn()])
    await render_screen(cb, "publish", "\n".join(lines), kb(*rows))
    await cb.answer()


@router.callback_query(F.data.startswith("pub_view:"))
async def cb_pub_view(cb: CallbackQuery) -> None:
    uid = int(cb.data.split(":")[1])
    profile = DB.get_user(uid)
    if not profile or not profile["public_profile"]:
        await cb.answer("Анкета скрыта.", show_alert=True)
        return
    await show_public_profile(cb, profile)
    await cb.answer()


# ---------------------------------------------------------------------------
# Покупки и проверка оплат (ЮMoney + Монеты)
# ---------------------------------------------------------------------------

@router.callback_query(F.data.startswith("shop_buy_prem:"))
async def cb_buy_prem(cb: CallbackQuery) -> None:
    days = int(cb.data.split(":")[1])
    price = YM_PREMIUM_TARIFFS.get(days)
    if not price or not CFG.ym_enabled or not CFG.ym_wallet:
        await cb.answer("Тариф недоступен", show_alert=True)
        return
    order = DB.create_payment_order(cb.from_user.id, "premium", days, price)
    await _show_payment_order(cb, order, f"💎 Premium на {days} дн.")


@router.callback_query(F.data.startswith("shop_buy_coins:"))
async def cb_buy_coins(cb: CallbackQuery) -> None:
    coins = int(cb.data.split(":")[1])
    price = YM_COIN_TARIFFS.get(coins)
    if not price or not CFG.ym_enabled or not CFG.ym_wallet:
        await cb.answer("Тариф недоступен", show_alert=True)
        return
    order = DB.create_payment_order(cb.from_user.id, "coins", coins, price)
    await _show_payment_order(cb, order, f"🪙 {coins} монет")


async def _show_payment_order(cb: CallbackQuery, order: dict[str, Any], title: str) -> None:
    url_ac = YM.build_quickpay_url(int(order["price_rub"]), order["label"], payment_type="AC")
    url_pc = YM.build_quickpay_url(int(order["price_rub"]), order["label"], payment_type="PC")
    text = (
        f"🧾 <b>Счёт на оплату #{order['id']}</b>\n\n"
        f"Товар: <b>{esc(title)}</b>\n"
        f"Сумма: <b>{order['price_rub']} ₽</b>\n"
        f"Метка: <code>{order['label']}</code>\n\n"
        "1️⃣ Нажми удобный способ оплаты ниже.\n"
        "2️⃣ После оплаты товар начислится автоматически (обычно за 10–30 сек), "
        "либо нажми <b>«🔄 Проверить оплату»</b>."
    )
    markup = kb(
        [btn("💳 Оплатить картой (РФ)", url=url_ac)],
        [btn("🟣 Оплатить кошельком ЮMoney", url=url_pc)],
        [btn("🔄 Проверить оплату", f"ym_check:{order['id']}")],
        [btn("🏪 Назад в магазин", "scr:shop_ym"), home_btn()],
    )
    await render_screen(cb, "shop_ym", text, markup)
    await cb.answer()


@router.callback_query(F.data.startswith("ym_check:"))
async def cb_ym_check(cb: CallbackQuery) -> None:
    uid = cb.from_user.id
    ts = now_ts()
    if ts - LAST_PAY_CHECK.get(uid, 0) < 5:
        await cb.answer("Подожди 5 секунд перед повторной проверкой.", show_alert=True)
        return
    LAST_PAY_CHECK[uid] = ts

    order_id = int(cb.data.split(":")[1])
    order = DB.get_payment(order_id)
    if not order or int(order["uid"]) != uid:
        await cb.answer("Заказ не найден", show_alert=True)
        return

    ok, msg_txt, completed = await YM.check_order(order_id)
    if ok and completed:
        desc = (
            f"💎 Premium на {completed['product_amount']} дн."
            if completed["product_type"] == "premium"
            else f"🪙 {completed['product_amount']} монет"
        )
        await cb.answer("✅ Оплата подтверждена!", show_alert=True)
        user = DB.get_user(uid) or {}
        t, m = build_home_screen(user)
        await render_screen(cb, "home", f"🎉 <b>Успешная оплата!</b>\nЗачислено: <b>{desc}</b>\n\n" + t, m)
    else:
        await cb.answer(msg_txt, show_alert=True)


@router.callback_query(F.data.startswith("bonus_prem:"))
async def cb_bonus_prem(cb: CallbackQuery) -> None:
    days = int(cb.data.split(":")[1])
    cost = BONUS_PREMIUM_TARIFFS.get(days)
    if not cost:
        return
    if not DB.spend_coins(cb.from_user.id, cost):
        await cb.answer(f"Недостаточно монет! Нужно {cost} 🪙", show_alert=True)
        return
    until = DB.grant_premium(cb.from_user.id, days)
    await cb.answer(f"💎 Premium активирован до {fmt_dt(until)}!", show_alert=True)
    user = DB.get_user(cb.from_user.id) or {}
    t, m = build_shop_screen(user)
    await render_screen(cb, "shop", t, m)


# ---------------------------------------------------------------------------
# Админка: ЮMoney (OAuth мастер + диагностика) и Медиа всех 20 меню
# ---------------------------------------------------------------------------

@router.callback_query(F.data == "adm_ym")
async def cb_adm_ym(cb: CallbackQuery) -> None:
    if cb.from_user.id != CFG.owner_id:
        return
    token = YM.get_token()
    ok_fmt, diag = YM.diagnose_token(token)
    if ok_fmt:
        info = await YM.account_info()
        if info.get("ok"):
            status_txt = (
                f"✅ Подключён\n"
                f"• Счёт: <code>{esc(info.get('account'))}</code>\n"
                f"• Баланс: <b>{info.get('balance')} ₽</b>"
            )
        else:
            status_txt = f"❌ Ошибка API: {esc(info.get('error'))}"
    else:
        status_txt = f"⚠️ {esc(diag)}"

    text = (
        "💳 <b>Настройки ЮMoney</b>\n\n"
        f"Кошелёк (QuickPay): <code>{esc(CFG.ym_wallet or 'не задан')}</code>\n"
        f"Автопроверка: <b>{'вкл' if CFG.ym_enabled else 'выкл'}</b> (раз в {CFG.ym_interval} сек)\n"
        f"API-токен: {status_txt}"
    )
    markup = kb(
        [btn("🔑 Подключить токен", "adm_ym_token")],
        [btn("🔄 Проверить платежи сейчас", "adm_ym_scan")],
        [btn("👑 В админку", "scr:admin"), home_btn()],
    )
    await render_screen(cb, "admin", text, markup)
    await cb.answer()


@router.callback_query(F.data == "adm_ym_scan")
async def cb_adm_ym_scan(cb: CallbackQuery) -> None:
    if cb.from_user.id != CFG.owner_id:
        return
    credited, err = await YM.scan_recent_payments()
    if err:
        await cb.answer(f"Ошибка: {err[:180]}", show_alert=True)
        return
    for order in credited:
        await notify_paid_order(cb.bot, order)
    await cb.answer(f"Проверено! Новых зачислений: {len(credited)}", show_alert=True)


@router.callback_query(F.data == "adm_ym_token")
async def cb_adm_ym_token(cb: CallbackQuery) -> None:
    if cb.from_user.id != CFG.owner_id:
        return
    set_state(cb.from_user.id, "adm_ym_step1")
    await cb.message.answer(
        "🔑 <b>Подключение ЮMoney OAuth (шаг 1/2)</b>\n\n"
        "Создай приложение на https://yoomoney.ru/myservices/new "
        f"с <b>Redirect URI</b>: <code>{DEFAULT_YM_REDIRECT_URI}</code>\n\n"
        "Затем отправь данные одним сообщением через пробел:\n"
        "• Без <code>client_secret</code>:\n"
        f"<code>CLIENT_ID {DEFAULT_YM_REDIRECT_URI}</code>\n"
        "• С <code>client_secret</code>:\n"
        f"<code>CLIENT_ID CLIENT_SECRET {DEFAULT_YM_REDIRECT_URI}</code>\n\n"
        f"<i>Если указать только CLIENT_ID (или CLIENT_ID CLIENT_SECRET), "
        f"подставится {DEFAULT_YM_REDIRECT_URI}</i>",
        reply_markup=kb([btn("❌ Отмена", "adm_ym")]),
        disable_web_page_preview=True,
    )
    await cb.answer()


@router.callback_query(F.data.startswith("adm_media:"))
async def cb_adm_media(cb: CallbackQuery) -> None:
    if cb.from_user.id != CFG.owner_id:
        return
    page = int(cb.data.split(":")[1])
    t, m = build_adm_media_list(page)
    await render_screen(cb, "admin", t, m)
    await cb.answer()


@router.callback_query(F.data.startswith("adm_media_item:"))
async def cb_adm_media_item(cb: CallbackQuery) -> None:
    if cb.from_user.id != CFG.owner_id:
        return
    mkey = cb.data.split(":", 1)[1]
    title = MENU_SCREENS.get(mkey, mkey)
    fid = DB.get_menu_media(mkey)
    status = "🖼 Прикреплена" if fid else "▫️ Не задана"
    text = f"🖼 <b>Экран: {esc(title)}</b> (<code>{esc(mkey)}</code>)\n\nСтатус картинки: <b>{status}</b>"
    rows = [[btn("📤 Загрузить / заменить фото", f"adm_media_upload:{mkey}")]]
    if fid:
        rows.append([btn("🗑 Удалить фото", f"adm_media_del:{mkey}")])
    rows.append([btn("⬅️ К списку экранов", "adm_media:0"), btn("👑 Админка", "scr:admin")])

    if fid:
        try:
            await cb.message.answer_photo(photo=fid, caption=text, reply_markup=kb(*rows))
            try:
                await cb.message.delete()
            except Exception:
                pass
            await cb.answer()
            return
        except TelegramBadRequest:
            pass
    await render_screen(cb, "admin", text, kb(*rows))
    await cb.answer()


@router.callback_query(F.data.startswith("adm_media_upload:"))
async def cb_adm_media_upload(cb: CallbackQuery) -> None:
    if cb.from_user.id != CFG.owner_id:
        return
    mkey = cb.data.split(":", 1)[1]
    set_state(cb.from_user.id, "adm_upload_media", {"menu_key": mkey})
    await cb.message.answer(
        f"📸 Отправь новое фото (картинку) для экрана <b>{esc(MENU_SCREENS.get(mkey, mkey))}</b>:",
        reply_markup=kb([btn("❌ Отмена", f"adm_media_item:{mkey}")]),
    )
    await cb.answer()


@router.callback_query(F.data.startswith("adm_media_del:"))
async def cb_adm_media_del(cb: CallbackQuery) -> None:
    if cb.from_user.id != CFG.owner_id:
        return
    mkey = cb.data.split(":", 1)[1]
    DB.del_menu_media(mkey)
    await cb.answer("🗑 Картинка удалена!", show_alert=True)
    t, m = build_adm_media_list(0)
    await render_screen(cb, "admin", t, m, force_new=True)


@router.callback_query(F.data == "adm_broadcast")
async def cb_adm_broadcast(cb: CallbackQuery) -> None:
    if cb.from_user.id != CFG.owner_id:
        return
    set_state(cb.from_user.id, "adm_broadcast")
    await cb.message.answer(
        "📣 Отправь текст (или фото с подписью) для рассылки всем пользователям:",
        reply_markup=kb([btn("❌ Отмена", "scr:admin")]),
    )
    await cb.answer()


@router.callback_query(F.data == "adm_backup")
async def cb_adm_backup(cb: CallbackQuery) -> None:
    if cb.from_user.id != CFG.owner_id:
        return
    p = DB.backup_to(CFG.backups_dir, CFG.backup_keep_days)
    await cb.answer(f"💾 Бэкап создан: {p.name}", show_alert=True)


# ---------------------------------------------------------------------------
# Обработчик текстовых сообщений и фото по состояниям
# ---------------------------------------------------------------------------

@router.message()
async def on_message(msg: Message) -> None:
    if not msg.from_user:
        return
    uid = msg.from_user.id
    user, _ = DB.ensure_user(uid, msg.from_user.username, msg.from_user.first_name)
    if user["banned"]:
        return

    st_name, st_data = get_state(uid)

    if st_name == "adm_upload_media" and uid == CFG.owner_id:
        if not msg.photo:
            await msg.answer("❌ Отправь именно фотографию (как фото, не файлом).")
            return
        mkey = st_data["menu_key"]
        DB.set_menu_media(mkey, msg.photo[-1].file_id)
        clear_state(uid)
        await msg.answer(
            f"✅ Картинка для экрана <b>{esc(MENU_SCREENS.get(mkey, mkey))}</b> сохранена!",
            reply_markup=kb([btn("🖼 К экранам", "adm_media:0"), btn("👑 Админка", "scr:admin")]),
        )
        return

    if st_name == "adm_broadcast" and uid == CFG.owner_id:
        clear_state(uid)
        uids = DB.get_all_user_ids()
        sent, failed = 0, 0
        await msg.answer(f"📣 Начинаю рассылку по {len(uids)} пользователям...")
        for target_uid in uids:
            try:
                await msg.copy_to(target_uid)
                sent += 1
            except (TelegramForbiddenError, TelegramBadRequest):
                failed += 1
            except Exception:
                failed += 1
            await asyncio.sleep(0.04)
        await msg.answer(f"✅ Рассылка завершена!\nДоставлено: <b>{sent}</b> | Ошибок: <b>{failed}</b>")
        return

    text = (msg.text or "").strip()
    if not text:
        return

    if st_name == "adm_ym_step1" and uid == CFG.owner_id:
        parts = text.split()
        client_id = parts[0].strip()
        client_secret = ""
        redirect_uri = DEFAULT_YM_REDIRECT_URI

        if len(parts) == 2:
            if parts[1].startswith(("http://", "https://")):
                redirect_uri = parts[1].strip()
            else:
                client_secret = parts[1].strip()
        elif len(parts) >= 3:
            client_secret = parts[1].strip()
            redirect_uri = parts[2].strip()

        ok, res = await YM.create_oauth_url(client_id, redirect_uri)
        if not ok:
            await msg.answer(f"❌ {esc(res)}")
            return

        set_state(
            uid,
            "adm_ym_step2",
            {
                "client_id": client_id,
                "client_secret": client_secret,
                "redirect_uri": redirect_uri,
            },
        )
        await msg.answer(
            "🔑 <b>Подключение ЮMoney OAuth (шаг 2/2)</b>\n\n"
            f"1️⃣ Перейди по ссылке и нажми <b>«Разрешить»</b>:\n{res}\n\n"
            "2️⃣ После подтверждения браузер перекинет на адрес вида:\n"
            f"<code>{esc(redirect_uri)}/?code=...</code>\n\n"
            "3️⃣ Скопируй <b>всю ссылку целиком из адресной строки</b> и отправь её мне.",
            disable_web_page_preview=True,
        )
        return

    if st_name == "adm_ym_step2" and uid == CFG.owner_id:
        code = ""
        if text.startswith(("http://", "https://")):
            parsed = urlparse(text)
            qs = parse_qs(parsed.query)
            if "error" in qs:
                await msg.answer(f"❌ ЮMoney вернул ошибку: <code>{esc(qs['error'][0])}</code>")
                return
            code = (qs.get("code") or [""])[0].strip()
        elif "code=" in text:
            qs = parse_qs(text.lstrip("?"))
            code = (qs.get("code") or [""])[0].strip()
        else:
            code = text

        if not code:
            await msg.answer(
                "❌ Не удалось найти <code>?code=...</code> в сообщении.\n"
                "Скопируй всю ссылку из адресной строки браузера после редиректа и отправь снова."
            )
            return

        ok, token_or_err = await YM.exchange_oauth_code(
            client_id=st_data["client_id"],
            code=code,
            redirect_uri=st_data["redirect_uri"],
            client_secret=st_data.get("client_secret", ""),
        )
        if not ok:
            await msg.answer(f"❌ {esc(token_or_err)}")
            return

        DB.set_setting("ym_token", token_or_err)
        clear_state(uid)

        info = await YM.account_info()
        if info.get("ok"):
            await msg.answer(
                "✅ <b>ЮMoney успешно подключён!</b>\n"
                f"Кошелёк: <code>{esc(info.get('account'))}</code>\n"
                f"Баланс: <b>{info.get('balance', 0)} ₽</b>",
                reply_markup=kb([btn("💳 К настройкам ЮMoney", "adm_ym"), home_btn()]),
            )
        else:
            await msg.answer(
                f"⚠️ Токен сохранён, но проверка вернула ошибку:\n<code>{esc(info.get('error'))}</code>"
            )
        return

    if st_name == "write_msg":
        if not (3 <= len(text) <= CFG.msg_max_length):
            await msg.answer(f"❌ Длина сообщения должна быть от 3 до {CFG.msg_max_length} символов.")
            return
        ts = now_ts()
        if ts - LAST_MSG_TS.get(uid, 0) < CFG.msg_cooldown:
            wait = CFG.msg_cooldown - (ts - LAST_MSG_TS[uid])
            await msg.answer(f"⏳ Подожди {wait} сек. перед следующей отправкой.")
            return
        ok_lim, left = DB.check_and_inc_daily_limit(uid, CFG.free_messages_day)
        if not ok_lim:
            await msg.answer(
                f"🚫 Лимит на сегодня ({CFG.free_messages_day} сообщений) исчерпан. "
                "Оформи Premium в магазине для безлимита!"
            )
            clear_state(uid)
            return

        LAST_MSG_TS[uid] = ts
        to_uid = int(st_data["to_uid"])
        is_comp = int(st_data.get("is_compliment", 0))
        DB.create_message(to_uid, uid, text, kind=("compliment" if is_comp else "anon"), is_compliment=is_comp)
        DB.add_coins(uid, 3)
        clear_state(uid)

        target = DB.get_user(to_uid)
        if target and target["notify_new"]:
            try:
                await msg.bot.send_message(
                    to_uid,
                    "📩 <b>Тебе пришло новое анонимное сообщение!</b>",
                    reply_markup=kb([btn("📥 Читать входящие", "inbox:0")]),
                )
            except Exception:
                pass

        await msg.answer(
            f"✅ Сообщение отправлено анонимно! (+3 🪙)\n"
            f"Осталось сегодня: {'∞' if left > 500 else left}",
            reply_markup=kb([btn("✍️ Написать ещё", f"write_to:{to_uid}"), home_btn()]),
        )
        return

    if st_name == "reply_msg":
        if not (1 <= len(text) <= CFG.msg_max_length):
            await msg.answer(f"❌ Длина ответа до {CFG.msg_max_length} символов.")
            return
        mid = int(st_data["msg_id"])
        m = DB.get_message(mid)
        if m and int(m["to_uid"]) == uid:
            DB.set_reply(mid, uid, text)
            if m.get("from_uid"):
                try:
                    await msg.bot.send_message(
                        int(m["from_uid"]),
                        f"💬 <b>Пришёл ответ на твоё анонимное сообщение:</b>\n\n"
                        f"<i>Твоё: «{esc(clip_plain(m['text'], 120))}»</i>\n"
                        f"Ответ: <b>{esc(text)}</b>",
                    )
                except Exception:
                    pass
        clear_state(uid)
        await msg.answer("✅ Ответ отправлен!", reply_markup=kb([btn("📥 Входящие", "inbox:0"), home_btn()]))
        return

    if st_name == "set_bio":
        DB.set_bio(uid, text)
        clear_state(uid)
        user = DB.get_user(uid) or {}
        t, mk = build_settings_screen(user)
        await render_screen(msg, "settings", t, mk)
        return

    if st_name == "set_slug":
        ok, res = DB.update_slug(uid, text)
        if not ok:
            await msg.answer(f"❌ {res}")
            return
        clear_state(uid)
        user = DB.get_user(uid) or {}
        t, mk = build_links_screen(user)
        await render_screen(msg, "links", t, mk)
        return

    t, mk = build_home_screen(user)
    await render_screen(msg, "home", t, mk)


# ---------------------------------------------------------------------------
# Фоновые задачи (проверка оплат ЮMoney и автобэкап/отчёт)
# ---------------------------------------------------------------------------

async def notify_paid_order(bot: Bot, order: dict[str, Any]) -> None:
    desc = (
        f"💎 Premium на {order['product_amount']} дн."
        if order["product_type"] == "premium"
        else f"🪙 {order['product_amount']} монет"
    )
    try:
        await bot.send_message(
            int(order["uid"]),
            f"🎉 <b>Оплата по счёту #{order['id']} подтверждена!</b>\n"
            f"Начислено: <b>{desc}</b>",
            reply_markup=kb([home_btn()]),
        )
    except Exception:
        pass

    if CFG.owner_id:
        try:
            await bot.send_message(
                CFG.owner_id,
                f"💰 <b>Новая оплата #{order['id']}</b>\n"
                f"Пользователь: <code>{order['uid']}</code>\n"
                f"Товар: {desc} ({order['price_rub']} ₽)",
            )
        except Exception:
            pass


async def wallet_loop(bot: Bot) -> None:
    await asyncio.sleep(10)
    while True:
        sleep_sec = CFG.ym_interval
        try:
            if CFG.ym_enabled and YM.diagnose_token()[0]:
                recent_pending = DB.get_pending_payments(since_ts=now_ts() - 1800)
                if recent_pending:
                    credited, err = await YM.scan_recent_payments()
                    if err:
                        log.warning("YooMoney scan error: %s", err)
                        sleep_sec = 600
                    else:
                        for order in credited:
                            await notify_paid_order(bot, order)
                        sleep_sec = 25 if DB.get_pending_payments(since_ts=now_ts() - 1800) else CFG.ym_interval
        except Exception as e:
            log.exception("wallet_loop error: %s", e)
            sleep_sec = 600
        await asyncio.sleep(sleep_sec)


async def autopilot_loop(bot: Bot) -> None:
    last_backup_day = ""
    last_report_day = ""
    await asyncio.sleep(15)
    while True:
        try:
            now = datetime.now()
            day = now.strftime("%Y-%m-%d")

            if now.hour == CFG.backup_hour and last_backup_day != day:
                p = DB.backup_to(CFG.backups_dir, CFG.backup_keep_days)
                last_backup_day = day
                log.info("Daily backup created: %s", p)

            if now.hour == CFG.report_hour and last_report_day != day and CFG.owner_id:
                st = DB.get_admin_stats()
                last_report_day = day
                try:
                    await bot.send_message(
                        CFG.owner_id,
                        f"📊 <b>Ежедневный отчёт ({day})</b>\n\n"
                        f"👥 Пользователей: <b>{st['users_total']}</b> (активных за 24ч: {st['users_24h']})\n"
                        f"💎 Активных Premium: <b>{st['prem_active']}</b>\n"
                        f"📩 Сообщений за 24ч: <b>{st['msgs_24h']}</b> (всего: {st['msgs_total']})\n"
                        f"💳 Оплат всего: <b>{st['paid_cnt']}</b> на <b>{st['paid_sum']:.0f} ₽</b>",
                    )
                except Exception as e:
                    log.warning("Daily report send error: %s", e)
        except Exception as e:
            log.exception("autopilot_loop error: %s", e)
        await asyncio.sleep(60)


# ---------------------------------------------------------------------------
# Точка входа
# ---------------------------------------------------------------------------

async def main() -> None:
    global BOT_USERNAME
    if not CFG.bot_token:
        raise RuntimeError("Не задан BOT_TOKEN в переменных окружения!")

    if DefaultBotProperties is not None:
        bot = Bot(token=CFG.bot_token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    else:
        bot = Bot(token=CFG.bot_token, parse_mode=ParseMode.HTML)

    me = await bot.get_me()
    BOT_USERNAME = me.username or ""
    log.info("Started @%s (v%s) | DB: %s", BOT_USERNAME, VERSION, CFG.db_path)

    dp = Dispatcher()
    dp.include_router(router)

    bg_tasks = [
        asyncio.create_task(wallet_loop(bot)),
        asyncio.create_task(autopilot_loop(bot)),
    ]
    try:
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
    finally:
        for t in bg_tasks:
            t.cancel()
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())
