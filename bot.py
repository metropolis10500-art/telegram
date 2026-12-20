import asyncio
import html
import io
import json
import logging
import os
import random
import re
import secrets
import shutil
import sqlite3
import time

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.parse import urlencode

import aiohttp

from aiohttp import web

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramAPIError

from aiogram.types import (
    Message,
    CallbackQuery,
    InlineKeyboardMarkup,
    InlineKeyboardButton,
    BufferedInputFile,
    BotCommand
)

try:
    import qrcode

    from PIL import Image, ImageDraw, ImageFont

    GRAPHICS_AVAILABLE = True

except ImportError:
    GRAPHICS_AVAILABLE = False


# ============================================================
# ОТКРОВЕННО 1.0
# ============================================================

VERSION = "1.0"

BASE = Path(__file__).resolve().parent

BACKUPS = BASE / "backups"
BACKUPS.mkdir(exist_ok=True)

TZ = timezone(timedelta(hours=3))


# ============================================================
# ПЕРЕМЕННЫЕ ОКРУЖЕНИЯ
# ============================================================

def load_env():
    path = BASE / ".env"

    if not path.exists():
        return

    for line in path.read_text(
        encoding="utf-8-sig"
    ).splitlines():

        line = line.strip()

        if not line or line.startswith("#"):
            continue

        if "=" not in line:
            continue

        key, value = line.split("=", 1)

        key = key.strip()
        value = value.strip()

        if (
            len(value) >= 2
            and value[0] == value[-1]
            and value[0] in ("'", '"')
        ):
            value = value[1:-1]

        os.environ.setdefault(key, value)


load_env()


def env_int(name, default):
    try:
        return int(os.getenv(name, str(default)))
    except ValueError:
        return default


def env_bool(name, default=False):
    return os.getenv(
        name, str(default)
    ).lower().strip() in {
        "1", "true", "yes", "on"
    }


TOKEN = os.getenv("BOT_TOKEN", "").strip()

OWNER_ID = env_int("OWNER_ID", 0)

BOT_NAME = os.getenv(
    "BOT_NAME", "Откровенно"
).strip()

SUPPORT = os.getenv(
    "SUPPORT_USERNAME", ""
).strip().lstrip("@")

DB_PATH = Path(
    os.getenv("DB_PATH", "darim_v4.db")
)

if not DB_PATH.is_absolute():
    DB_PATH = BASE / DB_PATH

DB_PATH.parent.mkdir(
    parents=True,
    exist_ok=True
)

WEB_ENABLED = env_bool("WEB_ENABLED")

WEB_PORT = env_int(
    "PORT", env_int("WEB_PORT", 8080)
)

WEB_URL = os.getenv(
    "WEB_URL", ""
).strip().rstrip("/")

YM_ENABLED = env_bool("YOOMONEY_ENABLED")

YM_WALLET = os.getenv(
    "YOOMONEY_WALLET", ""
).strip()

YM_TOKEN = os.getenv(
    "YOOMONEY_TOKEN", ""
).strip()

YM_INTERVAL = max(
    120, env_int("YOOMONEY_INTERVAL", 300)
)

DAILY_REPORT_HOUR = env_int(
    "DAILY_REPORT_HOUR", 21
)

BACKUP_HOUR = env_int(
    "BACKUP_HOUR", 4
)

BACKUP_KEEP = max(
    1, env_int("BACKUP_KEEP_DAYS", 3)
)

MESSAGE_LIMIT_DAY = max(
    1, env_int("MESSAGE_LIMIT_DAY", 30)
)

MESSAGE_LIMIT_PERSON = max(
    1, env_int("MESSAGE_LIMIT_PERSON", 3)
)

MESSAGE_COOLDOWN = max(
    5, env_int("MESSAGE_COOLDOWN", 30)
)

MAX_MESSAGE_LENGTH = min(
    1500,
    max(100, env_int("MAX_MESSAGE_LENGTH", 800))
)

MIN_VOTES = max(
    3, env_int("MIN_PORTRET_VOTES", 3)
)

MONTHLY_TARGET = max(
    1, env_int("MONTHLY_TARGET", 1000000)
)


# ============================================================
# ЛОГИРОВАНИЕ
# ============================================================

logging.basicConfig(
    level=logging.INFO,
    format=(
        "%(asctime)s | %(levelname)s | %(message)s"
    )
)

log = logging.getLogger("otkrovenno")

logging.getLogger(
    "aiohttp.access"
).setLevel(logging.WARNING)


# ============================================================
# ОБЩИЕ ФУНКЦИИ
# ============================================================

def ts():
    return int(time.time())


def now():
    return datetime.now(TZ)


def today():
    return now().date().isoformat()


def day_start():
    return int(
        now().replace(
            hour=0,
            minute=0,
            second=0,
            microsecond=0
        ).timestamp()
    )


def date_text(value):
    if not value:
        return "—"

    return datetime.fromtimestamp(
        int(value), TZ
    ).strftime("%d.%m.%Y %H:%M")


def esc(value):
    return html.escape(str(value), quote=True)


def number(value):
    return f"{int(value):,}".replace(",", " ")


def make_token():
    return secrets.token_urlsafe(12)


def progress(value, maximum, length=10):
    count = min(
        length,
        max(
            0,
            int(value / max(1, maximum) * length)
        )
    )

    return "🟪" * count + "⬜" * (length - count)


# ============================================================
# СОЦИАЛЬНЫЙ ПОРТРЕТ
# ============================================================

QUALITIES = {
    "kind": "💜 Доброта",
    "fun": "😂 Юмор",
    "smart": "🧠 Ум",
    "beauty": "🌹 Красота",
    "strong": "💪 Сила",
    "honest": "💎 Искренность",
    "reliable": "🤝 Надёжность",
    "charm": "🔥 Харизма",
    "creative": "🎨 Творчество",
    "positive": "☀️ Позитив",
    "care": "🛡 Заботливость",
    "energy": "⚡ Энергичность",
    "brave": "🦁 Смелость",
    "mystery": "🌙 Загадочность",
    "loyal": "🫶 Верность",
    "ambition": "🎯 Целеустремлённость"
}

CATEGORIES = {
    "question": "❓ Вопрос",
    "secret": "🤫 Секрет",
    "love": "💜 Признание",
    "opinion": "💬 Мнение",
    "thanks": "🙏 Благодарность",
    "memory": "🌟 Воспоминание",
    "compliment": "🌹 Комплимент"
}

COMPLIMENTS = [
    "💜 Ты замечательный человек!",
    "🌹 У тебя невероятная улыбка!",
    "☀️ Ты делаешь этот мир ярче!",
    "🤗 С тобой очень приятно общаться!",
    "💎 Я ценю твою искренность!",
    "🔥 У тебя потрясающая харизма!",
    "🌟 Ты вдохновляешь других!",
    "🫶 Спасибо, что ты есть!",
    "🌈 Ты заслуживаешь самого лучшего!",
    "😊 Ты умеешь поднимать настроение!",
    "💫 У тебя точно всё получится!",
    "🤝 На тебя можно положиться!"
]

ACHIEVEMENTS = [
    (1, "🌱 Первый друг"),
    (3, "✨ Знакомый всем"),
    (5, "🌟 В центре внимания"),
    (10, "💜 Популярный"),
    (20, "🔥 Звезда компании"),
    (35, "💎 Коллекционер знакомств"),
    (50, "👑 Лидер"),
    (100, "🚀 Инфлюенсер"),
    (250, "🌈 Создатель сообщества"),
    (500, "🏆 Знаменитость"),
    (1000, "⚡ Легенда"),
    (5000, "🌍 Амбассадор")
]

SHARE_TEXTS = {
    "m": (
        "💜 Напиши мне то, что давно хотел сказать.\n"
        "Я не увижу твоё имя.\n\n"
        "👇 Оставить анонимное послание"
    ),
    "p": (
        "🪞 Каким человеком ты меня считаешь?\n"
        "Выбери три моих качества!\n\n"
        "👇 Оставить мнение"
    ),
    "c": (
        "🌹 Хочешь поднять мне настроение?\n"
        "Оставь анонимный комплимент!\n\n"
        "👇 Отправить"
    ),
    "u": (
        "💜 Моя персональная страница.\n"
        "Задай мне вопрос или оставь своё мнение!"
    )
}


# ============================================================
# БАЗА ДАННЫХ
# ============================================================

db = sqlite3.connect(
    DB_PATH,
    timeout=15,
    isolation_level=None
)

db.row_factory = sqlite3.Row

db.execute("PRAGMA journal_mode=WAL")
db.execute("PRAGMA synchronous=NORMAL")
db.execute("PRAGMA foreign_keys=ON")
db.execute("PRAGMA busy_timeout=5000")
db.execute("PRAGMA cache_size=-8192")


def sql(query, args=()):
    return db.execute(query, args)


def row(query, args=()):
    return sql(query, args).fetchone()


def rows(query, args=()):
    return sql(query, args).fetchall()


def val(query, args=()):
    result = row(query, args)

    if not result:
        return 0

    return result[0] if result[0] is not None else 0


@contextmanager
def transaction():
    db.execute("BEGIN IMMEDIATE")

    try:
        yield

    except BaseException:
        db.execute("ROLLBACK")
        raise

    else:
        db.execute("COMMIT")


def init_db():
    db.executescript("""
    CREATE TABLE IF NOT EXISTS ot_users(
        id INTEGER PRIMARY KEY,
        name TEXT NOT NULL,
        token TEXT UNIQUE NOT NULL,
        referrer INTEGER,
        active INTEGER NOT NULL DEFAULT 0,
        published INTEGER NOT NULL DEFAULT 0,
        notifications INTEGER NOT NULL DEFAULT 1,
        messages_enabled INTEGER NOT NULL DEFAULT 1,
        votes_enabled INTEGER NOT NULL DEFAULT 1,
        blocked INTEGER NOT NULL DEFAULT 0,
        created INTEGER NOT NULL,
        seen INTEGER NOT NULL
    );

    CREATE TABLE IF NOT EXISTS ot_messages(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        sender INTEGER NOT NULL,
        receiver INTEGER NOT NULL,
        category TEXT NOT NULL,
        body TEXT NOT NULL,
        reply TEXT,
        is_read INTEGER NOT NULL DEFAULT 0,
        deleted INTEGER NOT NULL DEFAULT 0,
        created INTEGER NOT NULL,
        replied INTEGER
    );

    CREATE TABLE IF NOT EXISTS ot_votes(
        owner INTEGER NOT NULL,
        voter INTEGER NOT NULL,
        choices TEXT NOT NULL,
        created INTEGER NOT NULL,
        PRIMARY KEY(owner,voter)
    );

    CREATE TABLE IF NOT EXISTS ot_visits(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        owner INTEGER NOT NULL,
        visitor INTEGER NOT NULL,
        kind TEXT NOT NULL,
        day TEXT NOT NULL,
        created INTEGER NOT NULL,
        UNIQUE(owner,visitor,kind,day)
    );

    CREATE TABLE IF NOT EXISTS ot_states(
        uid INTEGER PRIMARY KEY,
        state TEXT NOT NULL,
        data TEXT NOT NULL,
        updated INTEGER NOT NULL
    );

    CREATE TABLE IF NOT EXISTS ot_blocks(
        owner INTEGER NOT NULL,
        blocked INTEGER NOT NULL,
        created INTEGER NOT NULL,
        PRIMARY KEY(owner,blocked)
    );

    CREATE TABLE IF NOT EXISTS ot_reports(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        reporter INTEGER NOT NULL,
        message_id INTEGER NOT NULL,
        status TEXT NOT NULL DEFAULT 'new',
        created INTEGER NOT NULL,
        UNIQUE(reporter,message_id)
    );

    CREATE TABLE IF NOT EXISTS ot_rewards(
        uid INTEGER NOT NULL,
        code TEXT NOT NULL,
        created INTEGER NOT NULL,
        PRIMARY KEY(uid,code)
    );

    CREATE TABLE IF NOT EXISTS ot_settings(
        key TEXT PRIMARY KEY,
        value TEXT NOT NULL
    );

    CREATE TABLE IF NOT EXISTS ot_actions(
        uid INTEGER NOT NULL,
        kind TEXT NOT NULL,
        created INTEGER NOT NULL,
        PRIMARY KEY(uid,kind)
    );

    CREATE INDEX IF NOT EXISTS ot_msg_receiver
    ON ot_messages(receiver,deleted,id);

    CREATE INDEX IF NOT EXISTS ot_msg_sender
    ON ot_messages(sender,created);

    CREATE INDEX IF NOT EXISTS ot_user_ref
    ON ot_users(referrer,active);

    CREATE INDEX IF NOT EXISTS ot_user_seen
    ON ot_users(seen);

    CREATE INDEX IF NOT EXISTS ot_visit_owner
    ON ot_visits(owner,created);

    CREATE INDEX IF NOT EXISTS ot_report_status
    ON ot_reports(status,created);
    """)

    log.info("База данных Откровенно подготовлена")


init_db()


# ============================================================
# РАБОТА С БАЗОЙ
# ============================================================

def user(uid):
    return row(
        "SELECT * FROM ot_users WHERE id=?",
        (uid,)
    )


def public_user(token):
    return row("""
        SELECT * FROM ot_users
        WHERE token=?
        AND published=1
        AND blocked=0
    """, (token,))


def setting(key, default=""):
    item = row("""
        SELECT value FROM ot_settings
        WHERE key=?
    """, (key,))

    return item["value"] if item else default


def save(key, value):
    sql("""
        INSERT INTO ot_settings(key,value)
        VALUES(?,?)
        ON CONFLICT(key)
        DO UPDATE SET value=excluded.value
    """, (key, str(value)))


def register(tg_user, referrer=None):
    uid = tg_user.id

    existing = user(uid)

    if existing:
        sql("""
            UPDATE ot_users
            SET seen=?
            WHERE id=?
        """, (ts(), uid))

        return False

    if referrer == uid:
        referrer = None

    if referrer:
        parent = user(referrer)

        if not parent or parent["blocked"]:
            referrer = None

    sql("""
        INSERT INTO ot_users(
            id,name,token,referrer,created,seen
        ) VALUES(?,?,?,?,?,?)
    """, (
        uid,
        tg_user.first_name[:50],
        make_token(),
        referrer,
        ts(),
        ts()
    ))

    return True


def set_state(uid, name, data=None):
    sql("""
        INSERT INTO ot_states(
            uid,state,data,updated
        ) VALUES(?,?,?,?)
        ON CONFLICT(uid)
        DO UPDATE SET
            state=excluded.state,
            data=excluded.data,
            updated=excluded.updated
    """, (
        uid,
        name,
        json.dumps(data or {}),
        ts()
    ))


def get_state(uid):
    item = row("""
        SELECT * FROM ot_states
        WHERE uid=? AND updated>?
    """, (uid, ts() - 3600))

    if not item:
        return "", {}

    return item["state"], json.loads(item["data"])


def clear_state(uid):
    sql(
        "DELETE FROM ot_states WHERE uid=?",
        (uid,)
    )


def mark_action(uid, kind):
    sql("""
        INSERT OR IGNORE INTO ot_actions(
            uid,kind,created
        ) VALUES(?,?,?)
    """, (uid, kind, ts()))


def referrals(uid):
    return val("""
        SELECT COUNT(*) FROM ot_users
        WHERE referrer=?
        AND active=1 AND blocked=0
    """, (uid,))


def blocked_between(a, b):
    return bool(row("""
        SELECT 1 FROM ot_blocks
        WHERE (owner=? AND blocked=?)
        OR (owner=? AND blocked=?)
    """, (a, b, b, a)))


def unread(uid):
    return val("""
        SELECT COUNT(*) FROM ot_messages
        WHERE receiver=?
        AND is_read=0 AND deleted=0
    """, (uid,))


def received(uid):
    return val("""
        SELECT COUNT(*) FROM ot_messages
        WHERE receiver=? AND deleted=0
    """, (uid,))


def vote_count(uid):
    return val("""
        SELECT COUNT(*) FROM ot_votes
        WHERE owner=?
    """, (uid,))


def visitors(uid):
    return val("""
        SELECT COUNT(DISTINCT visitor)
        FROM ot_visits WHERE owner=?
    """, (uid,))


def record_visit(owner, visitor, kind):
    if owner == visitor:
        return

    sql("""
        INSERT OR IGNORE INTO ot_visits(
            owner,visitor,kind,day,created
        ) VALUES(?,?,?,?,?)
    """, (
        owner, visitor, kind, today(), ts()
    ))


# ============================================================
# TELEGRAM
# ============================================================

dp = Dispatcher()

bot = None

USERNAME = ""

HTTP = None

LAST_CLICK = {}
LAST_CARD = {}

GRAPHICS_LOCK = asyncio.Semaphore(1)


def btn(text, data):
    return InlineKeyboardButton(
        text=text,
        callback_data=data
    )


def url_btn(text, url):
    return InlineKeyboardButton(
        text=text,
        url=url
    )


def kb(*lines):
    return InlineKeyboardMarkup(
        inline_keyboard=list(lines)
    )


def back(target="home"):
    return [
        btn("◀️ Назад", target),
        btn("🏠 Главная", "home")
    ]


def deep(token, kind="u"):
    return (
        f"https://t.me/{USERNAME}"
        f"?start={kind}_{token}"
    )


def share_url(url, text):
    return (
        "https://t.me/share/url?"
        + urlencode({
            "url": url,
            "text": text
        })
    )


async def screen(target, text, markup=None):
    if isinstance(target, CallbackQuery):
        try:
            await target.message.edit_text(
                text,
                reply_markup=markup
            )
            return

        except TelegramAPIError as exc:
            if "message is not modified" in str(exc):
                return

        await target.message.answer(
            text,
            reply_markup=markup
        )

    else:
        await target.answer(
            text,
            reply_markup=markup
        )


async def notify(uid, text, markup=None, force=False):
    person = user(uid)

    if person and person["blocked"]:
        return False

    if (
        person
        and not force
        and not person["notifications"]
    ):
        return False

    try:
        await bot.send_message(
            uid,
            text,
            reply_markup=markup
        )

        return True

    except TelegramAPIError:
        return False


# ============================================================
# РЕФЕРАЛЬНАЯ СИСТЕМА
# ============================================================

async def activate(uid):
    item = user(uid)

    if (
        not item
        or item["active"]
        or item["blocked"]
        or not item["published"]
        or item["created"] >= day_start()
    ):
        return

    actions = val("""
        SELECT COUNT(*) FROM ot_actions
        WHERE uid=?
    """, (uid,))

    if actions < 1:
        return

    parent = item["referrer"]

    with transaction():
        result = sql("""
            UPDATE ot_users
            SET active=1
            WHERE id=? AND active=0
        """, (uid,))

        if result.rowcount != 1:
            return

        if not parent:
            return

        count = referrals(parent)

        unlocked = []

        for threshold, title in ACHIEVEMENTS:
            if count < threshold:
                continue

            added = sql("""
                INSERT OR IGNORE INTO ot_rewards(
                    uid,code,created
                ) VALUES(?,?,?)
            """, (
                parent,
                f"ref_{threshold}",
                ts()
            ))

            if added.rowcount == 1:
                unlocked.append(title)

    text = (
        "🚀 <b>Новый активный друг!</b>\n\n"
        f"👥 Активных приглашённых: {count}"
    )

    if unlocked:
        text += (
            "\n\n🏆 Новые достижения:\n"
            + "\n".join(unlocked)
        )

    await notify(
        parent,
        text,
        kb([
            btn("🏆 Мои достижения", "rewards")
        ])
    )


# ============================================================
# ГЛАВНОЕ МЕНЮ
# ============================================================

async def home(target, uid):
    clear_state(uid)

    item = user(uid)

    new_messages = unread(uid)
    votes = vote_count(uid)
    views = visitors(uid)

    text = (
        f"💜 <b>{esc(BOT_NAME)}</b>\n\n"
        f"Привет, <b>{esc(item['name'])}</b>!\n\n"
        f"💌 Новых сообщений: {new_messages}\n"
        f"🪞 Получено мнений: {votes}\n"
        f"👀 Посетителей: {views}\n\n"
    )

    if item["published"]:
        text += (
            "✨ Твоя персональная страница готова!"
        )
    else:
        text += (
            "Создай страницу и узнай, "
            "что о тебе думают друзья."
        )

    inbox_title = (
        f"💌 Входящие · {new_messages}"
        if new_messages else
        "💌 Входящие"
    )

    lines = [
        [
            btn(inbox_title, "inbox:0"),
            btn("🔗 Моя ссылка", "links")
        ],
        [
            btn("🪞 Мой портрет", "portrait"),
            btn("📊 Статистика", "stats")
        ],
        [
            btn("🌹 Комплименты", "complink"),
            btn("🏆 Награды", "rewards")
        ],
        [
            btn("👤 Профиль", "profile"),
            btn("⚙️ Настройки", "settings")
        ]
    ]

    if item["published"]:
        lines.append([
            btn("🚀 Поделиться страницей", "links")
        ])
    else:
        lines.append([
            btn("💜 Создать мою страницу", "publish")
        ])

    if uid == OWNER_ID:
        lines.append([
            btn("👑 Бизнес-центр", "admin")
        ])

    await screen(
        target,
        text,
        kb(*lines)
    )


# ============================================================
# ПУБЛИКАЦИЯ ПРОФИЛЯ
# ============================================================

async def publish_menu(target, uid):
    item = user(uid)

    await screen(
        target,
        "💜 <b>Твоя персональная страница</b>\n\n"
        f"Имя страницы: <b>{esc(item['name'])}</b>\n\n"
        "После публикации любой человек, "
        "получивший ссылку, сможет увидеть "
        "это имя и оставить тебе сообщение.\n\n"
        "Имя отправителя получателю не показывается. "
        "Сервис хранит идентификатор отправителя "
        "для защиты от злоупотреблений.\n\n"
        "Ты можешь изменить имя, отключить "
        "сообщения или закрыть страницу.",
        kb(
            [
                btn("✅ Опубликовать", "publish_yes")
            ],
            [
                btn("✏️ Изменить имя", "rename")
            ],
            [btn("🏠 Главная", "home")]
        )
    )


async def publish_yes(target, uid):
    sql("""
        UPDATE ot_users SET published=1
        WHERE id=?
    """, (uid,))

    await links_menu(target, uid)


# ============================================================
# ПЕРСОНАЛЬНЫЕ ССЫЛКИ
# ============================================================

async def links_menu(target, uid):
    item = user(uid)

    if not item["published"]:
        await publish_menu(target, uid)
        return

    token = item["token"]

    main_link = deep(token)

    text = (
        "🔗 <b>Мои персональные ссылки</b>\n\n"
        "Скопируй ссылку и размести её "
        "в социальных сетях.\n\n"
        f"<code>{esc(main_link)}</code>\n\n"
        "Или выбери готовый формат публикации."
    )

    if WEB_ENABLED:
        text += (
            "\n\n🌐 Веб-страница:\n"
            f"<code>{esc(WEB_URL)}/u/{esc(token)}</code>"
        )

    await screen(
        target,
        text,
        kb(
            [
                btn("💌 Признания", "share:m"),
                btn("🪞 Мнения", "share:p")
            ],
            [
                btn("🌹 Комплименты", "share:c"),
                btn("💜 Моя страница", "share:u")
            ],
            [
                btn("🖼 Создать историю", "card")
            ],
            [
                btn("📊 Статистика", "stats"),
                btn("🏠 Главная", "home")
            ]
        )
    )


async def share_menu(target, uid, kind):
    item = user(uid)

    if not item["published"]:
        await publish_menu(target, uid)
        return

    if kind not in SHARE_TEXTS:
        return

    url = deep(item["token"], kind)

    text = SHARE_TEXTS[kind]

    await screen(
        target,
        "🚀 <b>Готовый текст для публикации</b>\n\n"
        f"{esc(text)}\n\n"
        f"<code>{esc(url)}</code>",
        kb(
            [
                url_btn(
                    "📤 Поделиться в Telegram",
                    share_url(url, text)
                )
            ],
            [
                btn("🖼 Карточка для истории", "card")
            ],
            back("links")
        )
    )


# ============================================================
# ПУБЛИЧНАЯ СТРАНИЦА ПОЛЬЗОВАТЕЛЯ
# ============================================================

async def public_profile(target, uid, owner):
    person = user(owner)

    if (
        not person
        or not person["published"]
        or person["blocked"]
        or blocked_between(uid, owner)
    ):
        await screen(
            target,
            "Эта страница сейчас недоступна.",
            kb([btn("🏠 Главная", "home")])
        )
        return

    if uid == owner:
        await links_menu(target, uid)
        return

    lines = []

    if person["messages_enabled"]:
        lines.append([
            btn(
                "💌 Написать анонимно",
                f"write:{person['token']}"
            )
        ])

        lines.append([
            btn(
                "🌹 Сделать комплимент",
                f"comp:{person['token']}"
            )
        ])

    if person["votes_enabled"]:
        lines.append([
            btn(
                "🪞 Оставить своё мнение",
                f"vote:{person['token']}"
            )
        ])

    lines.append([
        btn("💜 Создать свою страницу", "publish")
    ])

    await screen(
        target,
        "💜 <b>Откровенно</b>\n\n"
        f"Страница пользователя "
        f"<b>{esc(person['name'])}</b>\n\n"
        "Напиши то, что давно хотел сказать.\n\n"
        "Получатель не увидит твоё имя. "
        "Отправитель известен сервису "
        "для предотвращения злоупотреблений.",
        kb(*lines)
    )


# ============================================================
# ПРОВЕРКА СООБЩЕНИЙ
# ============================================================

def can_send(sender, receiver):
    person = user(receiver)

    if sender == receiver:
        return "Нельзя отправить сообщение себе."

    if (
        not person
        or person["blocked"]
        or not person["published"]
        or not person["messages_enabled"]
    ):
        return "Получатель отключил сообщения."

    if blocked_between(sender, receiver):
        return "Отправка сообщений недоступна."

    sent_today = val("""
        SELECT COUNT(*) FROM ot_messages
        WHERE sender=? AND created>=?
    """, (sender, day_start()))

    if sent_today >= MESSAGE_LIMIT_DAY:
        return "На сегодня лимит сообщений исчерпан."

    to_person = val("""
        SELECT COUNT(*) FROM ot_messages
        WHERE sender=? AND receiver=?
        AND created>=?
    """, (sender, receiver, day_start()))

    if to_person >= MESSAGE_LIMIT_PERSON:
        return (
            "Сегодня ты уже отправил этому "
            "пользователю максимальное число сообщений."
        )

    last = val("""
        SELECT MAX(created) FROM ot_messages
        WHERE sender=?
    """, (sender,))

    remaining = MESSAGE_COOLDOWN - (ts() - last)

    if remaining > 0:
        return f"Подожди ещё {remaining} сек."

    return ""


def validate_text(text):
    text = text.strip()

    if len(text) < 3:
        return "Сообщение слишком короткое."

    if len(text) > MAX_MESSAGE_LENGTH:
        return (
            f"Максимальная длина — "
            f"{MAX_MESSAGE_LENGTH} символов."
        )

    if re.search(
        r"https?://|www\.|t\.me/|@\w{4,}",
        text,
        re.IGNORECASE
    ):
        return "Ссылки и упоминания запрещены."

    if re.search(r"(.)\1{14,}", text):
        return "Слишком много повторяющихся символов."

    return ""


# ============================================================
# АНОНИМНАЯ ПОЧТА
# ============================================================

async def write_menu(target, uid, token):
    person = public_user(token)

    if not person:
        await home(target, uid)
        return

    error = can_send(uid, person["id"])

    if error:
        await screen(
            target,
            esc(error),
            kb([btn("🏠 Главная", "home")])
        )
        return

    lines = [
        [
            btn(
                "❓ Вопрос",
                f"category:{token}:question"
            ),
            btn(
                "💜 Признание",
                f"category:{token}:love"
            )
        ],
        [
            btn(
                "🤫 Секрет",
                f"category:{token}:secret"
            ),
            btn(
                "💬 Мнение",
                f"category:{token}:opinion"
            )
        ],
        [
            btn(
                "🙏 Спасибо",
                f"category:{token}:thanks"
            ),
            btn(
                "🌟 Воспоминание",
                f"category:{token}:memory"
            )
        ],
        [btn("🏠 Главная", "home")]
    ]

    await screen(
        target,
        "💌 <b>Анонимное сообщение</b>\n\n"
        f"Получатель: {esc(person['name'])}\n\n"
        "Выбери категорию сообщения.",
        kb(*lines)
    )


async def choose_category(target, uid, token, category):
    person = public_user(token)

    if not person or category not in CATEGORIES:
        return

    error = can_send(uid, person["id"])

    if error:
        await screen(
            target,
            esc(error),
            kb([btn("🏠 Главная", "home")])
        )
        return

    set_state(
        uid,
        "writing",
        {
            "receiver": person["id"],
            "category": category
        }
    )

    await screen(
        target,
        f"<b>{CATEGORIES[category]}</b>\n\n"
        f"Получатель: {esc(person['name'])}\n\n"
        "Отправь своё сообщение следующим сообщением.\n\n"
        f"Максимум {MAX_MESSAGE_LENGTH} символов.\n"
        "Не отправляй угрозы, оскорбления "
        "и чужие персональные данные.",
        kb([btn("❌ Отменить", "home")])
    )


async def deliver(target, sender, receiver, category, body):
    error = can_send(sender, receiver)

    if error:
        clear_state(sender)

        await screen(
            target,
            esc(error),
            kb([btn("🏠 Главная", "home")])
        )
        return

    error = validate_text(body)

    if error:
        await screen(
            target,
            esc(error),
            kb([btn("❌ Отменить", "home")])
        )
        return

    if category not in CATEGORIES:
        return

    with transaction():
        result = sql("""
            INSERT INTO ot_messages(
                sender,receiver,category,
                body,created
            ) VALUES(?,?,?,?,?)
        """, (
            sender,
            receiver,
            category,
            body,
            ts()
        ))

        message_id = result.lastrowid

        clear_state(sender)

        mark_action(sender, "message")

    await notify(
        receiver,
        "💌 <b>Новое анонимное сообщение!</b>\n\n"
        f"{CATEGORIES[category]}\n\n"
        "Кто-то оставил тебе послание.",
        kb([
            btn(
                "💜 Прочитать",
                f"read:{message_id}"
            )
        ])
    )

    await screen(
        target,
        "✅ <b>Сообщение сохранено во входящих!</b>\n\n"
        "А что твои друзья думают о тебе?\n\n"
        "Создай свою страницу и получай "
        "анонимные сообщения бесплатно.",
        kb(
            [
                btn("💜 Моя страница", "links")
            ],
            [
                btn("🏠 Главное меню", "home")
            ]
        )
    )


# ============================================================
# КОМПЛИМЕНТЫ
# ============================================================

async def compliments_menu(target, uid, token):
    person = public_user(token)

    if not person:
        return

    error = can_send(uid, person["id"])

    if error:
        await screen(
            target,
            esc(error),
            kb([btn("🏠 Главная", "home")])
        )
        return

    lines = []

    for i, compliment in enumerate(COMPLIMENTS):
        lines.append([
            btn(
                compliment,
                f"sendcomp:{token}:{i}"
            )
        ])

    lines.append([btn("🏠 Главная", "home")])

    await screen(
        target,
        "🌹 <b>Анонимный комплимент</b>\n\n"
        f"Получатель: {esc(person['name'])}\n\n"
        "Выбери приятные слова.",
        kb(*lines)
    )


# ============================================================
# ВХОДЯЩИЕ СООБЩЕНИЯ
# ============================================================

async def inbox(target, uid, page=0):
    clear_state(uid)

    page = max(0, page)

    limit = 7
    offset = page * limit

    data = rows("""
        SELECT * FROM ot_messages
        WHERE receiver=? AND deleted=0
        ORDER BY id DESC
        LIMIT ? OFFSET ?
    """, (uid, limit, offset))

    total = received(uid)

    text = (
        "💌 <b>Входящие сообщения</b>\n\n"
        f"📨 Всего: {total}\n"
        f"🔔 Непрочитанных: {unread(uid)}\n\n"
    )

    lines = []

    if not data:
        text += (
            "Здесь пока пусто.\n"
            "Поделись своей ссылкой, "
            "чтобы получить первые сообщения."
        )

    for item in data:
        icon = "📩" if not item["is_read"] else "📨"

        category = CATEGORIES.get(
            item["category"],
            "Сообщение"
        )

        date = datetime.fromtimestamp(
            item["created"], TZ
        ).strftime("%d.%m %H:%M")

        lines.append([
            btn(
                f"{icon} {category} · {date}",
                f"read:{item['id']}"
            )
        ])

    navigation = []

    if page > 0:
        navigation.append(
            btn("◀️", f"inbox:{page-1}")
        )

    if offset + limit < total:
        navigation.append(
            btn("▶️", f"inbox:{page+1}")
        )

    if navigation:
        lines.append(navigation)

    lines.append([
        btn("🔗 Поделиться ссылкой", "links")
    ])

    lines.append([btn("🏠 Главная", "home")])

    await screen(target, text, kb(*lines))


async def read_message(target, uid, message_id):
    item = row("""
        SELECT * FROM ot_messages
        WHERE id=? AND receiver=? AND deleted=0
    """, (message_id, uid))

    if not item:
        await inbox(target, uid)
        return

    sql("""
        UPDATE ot_messages
        SET is_read=1
        WHERE id=? AND receiver=?
    """, (message_id, uid))

    category = CATEGORIES.get(
        item["category"],
        "💌 Сообщение"
    )

    text = (
        f"<b>{category}</b>\n"
        f"🕐 {date_text(item['created'])}\n\n"
        f"{esc(item['body'])}"
    )

    lines = []

    if item["reply"]:
        text += (
            "\n\n💬 <b>Твой ответ:</b>\n"
            f"{esc(item['reply'])}"
        )

    elif not blocked_between(uid, item["sender"]):
        lines.append([
            btn("💬 Ответить", f"reply:{message_id}")
        ])

    lines.extend([
        [
            btn("🚫 Блокировать", f"block:{message_id}"),
            btn("🚨 Жалоба", f"report:{message_id}")
        ],
        [
            btn("🗑 Удалить", f"delete:{message_id}")
        ],
        back("inbox:0")
    ])

    await screen(target, text, kb(*lines))


async def reply_start(target, uid, message_id):
    item = row("""
        SELECT * FROM ot_messages
        WHERE id=? AND receiver=?
        AND deleted=0 AND reply IS NULL
    """, (message_id, uid))

    if not item:
        await inbox(target, uid)
        return

    if blocked_between(uid, item["sender"]):
        await inbox(target, uid)
        return

    set_state(
        uid,
        "reply",
        {"id": message_id}
    )

    await screen(
        target,
        "💬 <b>Ответить отправителю</b>\n\n"
        f"{esc(item['body'])}\n\n"
        "Напиши ответ следующим сообщением.",
        kb([btn("❌ Отменить", "inbox:0")])
    )


async def send_reply(message, uid, message_id, text):
    error = validate_text(text)

    if error:
        await message.answer(esc(error))
        return

    item = row("""
        SELECT * FROM ot_messages
        WHERE id=? AND receiver=?
        AND deleted=0 AND reply IS NULL
    """, (message_id, uid))

    if not item or blocked_between(uid, item["sender"]):
        clear_state(uid)

        await message.answer(
            "Ответить на сообщение невозможно."
        )
        return

    result = sql("""
        UPDATE ot_messages
        SET reply=?,replied=?
        WHERE id=? AND receiver=?
        AND reply IS NULL
    """, (text, ts(), message_id, uid))

    clear_state(uid)

    if result.rowcount != 1:
        return

    await notify(
        item["sender"],
        "💬 <b>Тебе ответили!</b>\n\n"
        f"От страницы: {esc(user(uid)['name'])}\n\n"
        f"{esc(text)}"
    )

    await message.answer(
        "✅ Ответ сохранён.",
        reply_markup=kb(
            [btn("💌 Входящие", "inbox:0")],
            [btn("🏠 Главная", "home")]
        )
    )


# ============================================================
# ЖАЛОБЫ И БЛОКИРОВКИ
# ============================================================

async def message_action(target, uid, action, mid):
    item = row("""
        SELECT * FROM ot_messages
        WHERE id=? AND receiver=?
        AND deleted=0
    """, (mid, uid))

    if not item:
        await inbox(target, uid)
        return

    if action == "delete":
        sql("""
            UPDATE ot_messages
            SET deleted=1
            WHERE id=? AND receiver=?
        """, (mid, uid))

        await inbox(target, uid)
        return

    if action in {"block", "report"}:
        sql("""
            INSERT OR IGNORE INTO ot_blocks(
                owner,blocked,created
            ) VALUES(?,?,?)
        """, (uid, item["sender"], ts()))

    if action == "report":
        result = sql("""
            INSERT OR IGNORE INTO ot_reports(
                reporter,message_id,created
            ) VALUES(?,?,?)
        """, (uid, mid, ts()))

        if result.rowcount == 1:
            await notify(
                OWNER_ID,
                "🚨 <b>Новая жалоба</b>\n\n"
                f"Сообщение №{mid}\n"
                "Проверь очередь модерации.",
                kb([btn("🚨 Жалобы", "adm_reports")]),
                force=True
            )

        text = (
            "✅ Жалоба зарегистрирована.\n"
            "Отправитель заблокирован."
        )

    else:
        text = "🚫 Отправитель заблокирован."

    await screen(
        target,
        text,
        kb(back("inbox:0"))
    )


# ============================================================
# СОЦИАЛЬНЫЙ ПОРТРЕТ
# ============================================================

async def start_vote(target, uid, token):
    person = public_user(token)

    if (
        not person
        or not person["votes_enabled"]
        or person["id"] == uid
        or blocked_between(uid, person["id"])
    ):
        await screen(
            target,
            "Оставить мнение сейчас нельзя.",
            kb([btn("🏠 Главная", "home")])
        )
        return

    existing = row("""
        SELECT 1 FROM ot_votes
        WHERE owner=? AND voter=?
    """, (person["id"], uid))

    if existing:
        await screen(
            target,
            "✅ Ты уже оставил своё мнение.",
            kb(
                [btn("🪞 Мой портрет", "portrait")],
                [btn("🏠 Главная", "home")]
            )
        )
        return

    data = {
        "owner": person["id"],
        "choices": [],
        "session": secrets.token_hex(4)
    }

    set_state(uid, "vote", data)

    await vote_screen(target, uid, data)


async def vote_screen(target, uid, data):
    person = user(data["owner"])

    if not person:
        return

    selected = data["choices"]

    session = data["session"]

    lines = []
    line = []

    for key, title in QUALITIES.items():
        text = (
            "✅ " + title
            if key in selected else title
        )

        line.append(
            btn(text, f"quality:{session}:{key}")
        )

        if len(line) == 2:
            lines.append(line)
            line = []

    if line:
        lines.append(line)

    if len(selected) == 3:
        lines.append([
            btn(
                "💜 Отправить мнение",
                f"voteconfirm:{session}"
            )
        ])

    lines.append([
        btn("❌ Отменить", "home")
    ])

    await screen(
        target,
        "🪞 <b>Социальный портрет</b>\n\n"
        f"Какими качествами обладает "
        f"<b>{esc(person['name'])}</b>?\n\n"
        "Выбери ровно три качества.\n\n"
        f"{progress(len(selected), 3, 3)} "
        f"{len(selected)} из 3",
        kb(*lines)
    )


async def select_quality(target, uid, session, key):
    state, data = get_state(uid)

    if (
        state != "vote"
        or data["session"] != session
        or key not in QUALITIES
    ):
        return

    choices = data["choices"]

    if key in choices:
        choices.remove(key)

    elif len(choices) < 3:
        choices.append(key)

    set_state(uid, "vote", data)

    await vote_screen(target, uid, data)


async def confirm_vote(target, uid, session):
    state, data = get_state(uid)

    if state != "vote" or data["session"] != session:
        return

    selected = data["choices"]

    if (
        len(selected) != 3
        or len(set(selected)) != 3
        or any(key not in QUALITIES for key in selected)
    ):
        return

    owner = data["owner"]
    person = user(owner)

    if (
        not person
        or person["blocked"]
        or not person["published"]
        or not person["votes_enabled"]
        or blocked_between(uid, owner)
        or owner == uid
    ):
        clear_state(uid)
        return

    with transaction():
        result = sql("""
            INSERT OR IGNORE INTO ot_votes(
                owner,voter,choices,created
            ) VALUES(?,?,?,?)
        """, (
            owner,
            uid,
            json.dumps(selected),
            ts()
        ))

        clear_state(uid)

        if result.rowcount == 1:
            mark_action(uid, "vote")

    if result.rowcount == 1:
        total = vote_count(owner)

        if total == MIN_VOTES or total % 5 == 0:
            await notify(
                owner,
                "🪞 <b>Твой портрет обновился!</b>\n\n"
                f"Получено мнений: {total}",
                kb([
                    btn("📊 Посмотреть", "portrait")
                ])
            )

    await screen(
        target,
        "💜 <b>Спасибо за мнение!</b>\n\n"
        "А каким человеком друзья считают тебя?\n"
        "Создай свой социальный портрет.",
        kb(
            [
                btn("🪞 Создать мой портрет", "portrait")
            ],
            [btn("🏠 Главная", "home")]
        )
    )


def portrait_results(uid):
    data = rows("""
        SELECT choices FROM ot_votes
        WHERE owner=?
    """, (uid,))

    count = len(data)

    results = {
        key: 0 for key in QUALITIES
    }

    for item in data:
        for key in json.loads(item["choices"]):
            if key in results:
                results[key] += 1

    ranking = sorted(
        results.items(),
        key=lambda pair: pair[1],
        reverse=True
    )

    return count, ranking


async def portrait(target, uid):
    person = user(uid)

    if not person["published"]:
        await publish_menu(target, uid)
        return

    total, ranking = portrait_results(uid)

    text = (
        "🪞 <b>Мой социальный портрет</b>\n\n"
        f"👥 Получено мнений: {total}\n\n"
    )

    if total < MIN_VOTES:
        text += (
            f"{progress(total, MIN_VOTES)}\n\n"
            f"Для формирования портрета нужно "
            f"минимум {MIN_VOTES} мнения.\n\n"
            "Поделись персональной ссылкой."
        )

    else:
        for key, count in ranking[:7]:
            if count == 0:
                continue

            percent = round(count / total * 100)

            text += (
                f"{QUALITIES[key]} — {percent}%\n"
                f"{progress(percent, 100)}\n\n"
            )

        text += (
            "Это мнение ответивших участников, "
            "а не психологическая диагностика."
        )

    await screen(
        target,
        text,
        kb(
            [
                btn("🚀 Получить мнения", "share:p")
            ],
            [
                btn("🖼 Карточка для истории", "card")
            ],
            [btn("🏠 Главная", "home")]
        )
    )


# ============================================================
# ПРОФИЛЬ И СТАТИСТИКА
# ============================================================

async def stats_menu(target, uid):
    all_visitors = visitors(uid)

    seven_days = ts() - 7 * 86400

    weekly = val("""
        SELECT COUNT(DISTINCT visitor)
        FROM ot_visits
        WHERE owner=? AND created>=?
    """, (uid, seven_days))

    answers = received(uid)
    votes = vote_count(uid)

    invited = val("""
        SELECT COUNT(*) FROM ot_users
        WHERE referrer=?
    """, (uid,))

    active = referrals(uid)

    conversion = (
        active / invited * 100
        if invited else 0
    )

    await screen(
        target,
        "📊 <b>Моя статистика</b>\n\n"
        f"👀 Уникальных посетителей: {all_visitors}\n"
        f"📅 За 7 дней: {weekly}\n"
        f"💌 Получено сообщений: {answers}\n"
        f"🪞 Оставлено мнений: {votes}\n\n"
        f"👥 Приглашено новых пользователей: {invited}\n"
        f"✅ Активных друзей: {active}\n"
        f"📈 Активация: {conversion:.1f}%\n\n"
        "Учитываются переходы пользователей "
        "в Telegram по персональным ссылкам.",
        kb(
            [btn("🚀 Поделиться", "links")],
            [btn("🏠 Главная", "home")]
        )
    )


async def profile(target, uid):
    item = user(uid)

    count = referrals(uid)

    title = "🌱 Новичок"

    for threshold, name in ACHIEVEMENTS:
        if count >= threshold:
            title = name

    published = (
        "🟢 Открыта"
        if item["published"]
        else "🔴 Закрыта"
    )

    await screen(
        target,
        "👤 <b>Мой профиль</b>\n\n"
        f"💜 {esc(item['name'])}\n"
        f"🆔 <code>{uid}</code>\n\n"
        f"🏆 {title}\n"
        f"👥 Активных друзей: {count}\n"
        f"💌 Получено сообщений: {received(uid)}\n"
        f"🪞 Получено мнений: {vote_count(uid)}\n"
        f"🌐 Страница: {published}\n\n"
        f"📅 Регистрация: "
        f"{date_text(item['created'])}",
        kb(
            [
                btn("✏️ Изменить имя", "rename"),
                btn("🔗 Ссылка", "links")
            ],
            [
                btn("🏆 Достижения", "rewards"),
                btn("⚙️ Настройки", "settings")
            ],
            [btn("🏠 Главная", "home")]
        )
    )


async def rewards_menu(target, uid):
    count = referrals(uid)

    text = (
        "🏆 <b>Мои достижения</b>\n\n"
        f"👥 Активных друзей: {count}\n\n"
    )

    next_goal = None

    for threshold, title in ACHIEVEMENTS:
        icon = "✅" if count >= threshold else "🔒"

        text += f"{icon} {threshold} — {title}\n"

        if count < threshold and next_goal is None:
            next_goal = threshold

    if next_goal:
        text += (
            f"\n{progress(count, next_goal)}\n"
            f"До следующего достижения: "
            f"{next_goal - count}"
        )

    text += (
        "\n\nАктивным считается новый пользователь, "
        "который создал страницу, выполнил действие "
        "и вернулся в другой день."
    )

    await screen(
        target,
        text,
        kb(
            [btn("🚀 Пригласить друзей", "links")],
            [btn("🏠 Главная", "home")]
        )
    )


# ============================================================
# НАСТРОЙКИ
# ============================================================

async def settings_menu(target, uid):
    clear_state(uid)

    item = user(uid)

    def icon(name):
        return "✅" if item[name] else "❌"

    lines = [
        [
            btn(
                f"{icon('notifications')} Уведомления",
                "toggle:notifications"
            )
        ],
        [
            btn(
                f"{icon('messages_enabled')} Сообщения",
                "toggle:messages_enabled"
            )
        ],
        [
            btn(
                f"{icon('votes_enabled')} Мнения",
                "toggle:votes_enabled"
            )
        ],
        [btn("✏️ Изменить имя", "rename")],
        [btn("🔄 Заменить ссылку", "rotate")],
        [
            btn(
                "🔒 Закрыть страницу"
                if item["published"] else
                "💜 Открыть страницу",
                "unpublish"
                if item["published"] else
                "publish"
            )
        ]
    ]

    if SUPPORT and SUPPORT != "your_username":
        lines.append([
            url_btn(
                "💬 Поддержка",
                f"https://t.me/{SUPPORT}"
            )
        ])

    lines.append([btn("🏠 Главная", "home")])

    await screen(
        target,
        "⚙️ <b>Настройки</b>\n\n"
        "Управляй своей страницей и уведомлениями.\n"
        "При замене ссылки старый адрес "
        "перестанет работать.",
        kb(*lines)
    )


# ============================================================
# ГЕНЕРАЦИЯ КАРТОЧЕК
# ============================================================

def find_font(size):
    candidates = [
        "/usr/share/fonts/truetype/dejavu/"
        "DejaVuSans-Bold.ttf",

        "/usr/share/fonts/truetype/liberation2/"
        "LiberationSans-Bold.ttf",

        str(BASE / "font.ttf")
    ]

    for path in candidates:
        if Path(path).exists():
            return ImageFont.truetype(path, size)

    raise RuntimeError(
        "На сервере отсутствует шрифт с кириллицей"
    )


def create_story_card(name, url, total, ranking):
    width = 1080
    height = 1920

    image = Image.new(
        "RGB", (width, height), "#281044"
    )

    draw = ImageDraw.Draw(image)

    for y in range(height):
        ratio = y / height

        color = (
            int(47 + 52 * ratio),
            int(20 + 14 * ratio),
            int(85 + 82 * ratio)
        )

        draw.line(
            (0, y, width, y),
            fill=color
        )

    draw.rounded_rectangle(
        (55, 85, 1025, 1835),
        radius=65,
        fill="#361958",
        outline="#B889FF",
        width=4
    )

    title_font = find_font(64)
    name_font = find_font(54)
    normal_font = find_font(38)
    small_font = find_font(30)

    def centered(text, y, font, color="#FFFFFF"):
        box = draw.textbbox(
            (0, 0), text, font=font
        )

        text_width = box[2] - box[0]

        draw.text(
            ((width - text_width) / 2, y),
            text,
            font=font,
            fill=color
        )

    centered(
        "ОТКРОВЕННО",
        165,
        title_font,
        "#D7B8FF"
    )

    safe_name = "".join(
        c for c in name
        if c.isalnum() or c in " -_."
    )[:20]

    centered(
        safe_name or "Моя страница",
        310,
        name_font
    )

    if total >= MIN_VOTES:
        centered(
            "КАКИМ МЕНЯ ВИДЯТ?",
            460,
            normal_font
        )

        y = 600

        for key, count in ranking[:4]:
            if count <= 0:
                continue

            label = QUALITIES[key].split(" ", 1)[1]

            percent = round(count / total * 100)

            draw.text(
                (135, y),
                f"{label} — {percent}%",
                font=normal_font,
                fill="white"
            )

            draw.rounded_rectangle(
                (135, y + 65, 945, y + 88),
                radius=10,
                fill="#593C78"
            )

            if percent > 0:
                draw.rounded_rectangle(
                    (
                        135,
                        y + 65,
                        135 + int(810 * percent / 100),
                        y + 88
                    ),
                    radius=10,
                    fill="#CC98FF"
                )

            y += 125

    else:
        centered(
            "СКАЖИ МНЕ ТО,",
            560,
            normal_font
        )

        centered(
            "ЧТО ДАВНО ХОТЕЛ",
            635,
            normal_font
        )

        centered(
            "СКАЗАТЬ",
            710,
            normal_font
        )

        centered(
            "Я не увижу твоё имя.",
            880,
            small_font,
            "#D7B8FF"
        )

    centered(
        "Оставь своё мнение",
        1130,
        normal_font
    )

    qr = qrcode.QRCode(
        version=None,
        error_correction=(
            qrcode.constants.ERROR_CORRECT_M
        ),
        box_size=10,
        border=4
    )

    qr.add_data(url)
    qr.make(fit=True)

    qr_image = qr.make_image(
        fill_color="#241037",
        back_color="white"
    ).convert("RGB")

    qr_image = qr_image.resize(
        (390, 390),
        Image.Resampling.NEAREST
    )

    image.paste(
        qr_image,
        ((width - 390) // 2, 1250)
    )

    centered(
        "Отсканируй QR-код",
        1690,
        small_font,
        "#D7B8FF"
    )

    buffer = io.BytesIO()

    image.save(
        buffer,
        format="JPEG",
        quality=90,
        optimize=True
    )

    return buffer.getvalue()


async def send_card(target, uid):
    item = user(uid)

    if not item["published"]:
        await publish_menu(target, uid)
        return

    if not GRAPHICS_AVAILABLE:
        await screen(
            target,
            "Генерация изображений недоступна. "
            "Проверь установку Pillow и qrcode.",
            kb(back("links"))
        )
        return

    last = LAST_CARD.get(uid, 0)

    if time.monotonic() - last < 45:
        await screen(
            target,
            "Новая карточка будет доступна "
            "через 45 секунд.",
            kb(back("links"))
        )
        return

    LAST_CARD[uid] = time.monotonic()

    total, ranking = portrait_results(uid)

    url = deep(item["token"], "p")

    try:
        async with GRAPHICS_LOCK:
            image = await asyncio.to_thread(
                create_story_card,
                item["name"],
                url,
                total,
                ranking
            )

        await bot.send_photo(
            uid,
            BufferedInputFile(
                image,
                filename="otkrovenno.jpg"
            ),
            caption=(
                "💜 Твоя карточка готова!\n\n"
                "Сохрани её и опубликуй "
                "в социальных сетях.\n\n"
                f"🔗 <code>{esc(url)}</code>"
            ),
            reply_markup=kb(
                [btn("🔗 Мои ссылки", "links")],
                [btn("🏠 Главная", "home")]
            )
        )

    except Exception as exc:
        log.warning(
            "Ошибка создания карточки: %s",
            type(exc).__name__
        )

        await screen(
            target,
            "Не удалось создать карточку. "
            "Проверь наличие кириллического "
            "шрифта на сервере.",
            kb(back("links"))
        )


# ============================================================
# ЮMONEY — ДИАГНОСТИКА КОШЕЛЬКА
# ============================================================

WALLET = {
    "ok": False,
    "status": "Не проверялся",
    "balance": "—",
    "checked": 0
}

WALLET_LOCK = asyncio.Lock()


class WalletError(Exception):
    pass


async def ym_request(method, data=None):
    if not YM_TOKEN:
        raise WalletError("Не указан OAuth-токен")

    headers = {
        "Authorization": "Bearer " + YM_TOKEN,
        "Accept": "application/json"
    }

    try:
        async with HTTP.post(
            "https://yoomoney.ru/api/" + method,
            headers=headers,
            data=data or {},
            allow_redirects=False
        ) as response:

            if response.status == 401:
                raise WalletError(
                    "HTTP 401 — токен отклонён"
                )

            if response.status == 403:
                raise WalletError(
                    "HTTP 403 — нет разрешений"
                )

            if response.status == 429:
                raise WalletError(
                    "HTTP 429 — превышен лимит запросов"
                )

            if response.status != 200:
                raise WalletError(
                    f"HTTP {response.status}"
                )

            result = await response.json(
                content_type=None,
                loads=lambda text: json.loads(
                    text,
                    parse_float=Decimal
                )
            )

    except WalletError:
        raise

    except (
        aiohttp.ClientError,
        asyncio.TimeoutError,
        ValueError
    ):
        raise WalletError("Ошибка соединения с ЮMoney")

    if not isinstance(result, dict):
        raise WalletError("Некорректный ответ API")

    if result.get("error"):
        code = str(result["error"])

        if code == "invalid_token":
            raise WalletError("Недействительный токен")

        if code == "insufficient_scope":
            raise WalletError(
                "Недостаточно разрешений OAuth"
            )

        raise WalletError("Ошибка API кошелька")

    return result


async def check_wallet():
    async with WALLET_LOCK:
        WALLET["checked"] = ts()

        if not YM_ENABLED:
            WALLET["ok"] = False
            WALLET["status"] = "Отключён"
            return

        try:
            info = await ym_request("account-info")

            if str(info.get("account")) != YM_WALLET:
                raise WalletError(
                    "Номер кошелька не совпадает с токеном"
                )

            balance = Decimal(
                str(info["balance"])
            )

            if not balance.is_finite():
                raise WalletError(
                    "Некорректный баланс"
                )

            history = await ym_request(
                "operation-history",
                {
                    "type": "deposition",
                    "records": "3"
                }
            )

            if not isinstance(
                history.get("operations"), list
            ):
                raise WalletError(
                    "Нет доступа к истории операций"
                )

            WALLET["ok"] = True
            WALLET["balance"] = f"{balance:.2f} ₽"
            WALLET["status"] = "Подключён"

            log.info("ЮMoney: подключение успешно")

        except (
            WalletError,
            InvalidOperation,
            KeyError
        ) as exc:

            WALLET["ok"] = False
            WALLET["balance"] = "—"

            WALLET["status"] = (
                str(exc)
                if isinstance(exc, WalletError)
                else "Ошибка формата данных кошелька"
            )

            log.warning(
                "ЮMoney: %s",
                WALLET["status"]
            )


async def wallet_loop():
    while True:
        try:
            await check_wallet()

        except asyncio.CancelledError:
            raise

        except Exception:
            log.exception("Ошибка проверки ЮMoney")

        delay = (
            YM_INTERVAL
            if WALLET["ok"] else 1800
        )

        await asyncio.sleep(delay)


def wallet_mask():
    if len(YM_WALLET) < 10:
        return "Не настроен"

    return (
        YM_WALLET[:5]
        + "••••••"
        + YM_WALLET[-4:]
    )


async def wallet_menu(target):
    status = "🟢" if WALLET["ok"] else "🔴"

    await screen(
        target,
        "💳 <b>Мой ЮMoney</b>\n\n"
        f"👛 {wallet_mask()}\n"
        f"💰 Баланс: {esc(WALLET['balance'])}\n"
        f"{status} {esc(WALLET['status'])}\n"
        f"🕐 Проверка: {date_text(WALLET['checked'])}\n\n"
        "🛍 Коммерческие платежи: не подключены.\n\n"
        "Баланс кошелька не является "
        "выручкой проекта.",
        kb(
            [btn("🔄 Проверить", "adm_wallet_check")],
            back("admin")
        )
    )


# ============================================================
# АДМИНИСТРАТИВНАЯ ПАНЕЛЬ
# ============================================================

def admin_statistics():
    total = val(
        "SELECT COUNT(*) FROM ot_users"
    )

    active = val("""
        SELECT COUNT(*) FROM ot_users
        WHERE seen>=?
    """, (day_start(),))

    registered = val("""
        SELECT COUNT(*) FROM ot_users
        WHERE created>=?
    """, (day_start(),))

    pages = val("""
        SELECT COUNT(*) FROM ot_users
        WHERE published=1 AND blocked=0
    """)

    messages = val("""
        SELECT COUNT(*) FROM ot_messages
    """)

    day_messages = val("""
        SELECT COUNT(*) FROM ot_messages
        WHERE created>=?
    """, (day_start(),))

    votes = val(
        "SELECT COUNT(*) FROM ot_votes"
    )

    invited = val("""
        SELECT COUNT(*) FROM ot_users
        WHERE referrer IS NOT NULL
    """)

    activated = val("""
        SELECT COUNT(*) FROM ot_users
        WHERE referrer IS NOT NULL
        AND active=1 AND blocked=0
    """)

    reports = val("""
        SELECT COUNT(*) FROM ot_reports
        WHERE status='new'
    """)

    conversion = (
        activated / invited * 100
        if invited else 0
    )

    return (
        "👑 <b>Откровенно | Бизнес-центр</b>\n\n"
        "👥 <b>Аудитория</b>\n"
        f"Всего: {number(total)}\n"
        f"Сегодня онлайн: {number(active)}\n"
        f"Новых сегодня: {number(registered)}\n"
        f"Создано страниц: {number(pages)}\n\n"
        "💌 <b>Активность</b>\n"
        f"Сообщений: {number(messages)}\n"
        f"Сегодня: {number(day_messages)}\n"
        f"Мнений: {number(votes)}\n\n"
        "🚀 <b>Распространение</b>\n"
        f"Приглашено: {number(invited)}\n"
        f"Активировано: {number(activated)}\n"
        f"Активация: {conversion:.1f}%\n\n"
        "💰 <b>Финансы</b>\n"
        f"ЮMoney: {esc(WALLET['balance'])}\n"
        "Продажи: не подключены\n"
        f"Цель: {number(MONTHLY_TARGET)} ₽\n\n"
        f"🚨 Жалоб: {reports}"
    )


async def admin_menu(target):
    await screen(
        target,
        admin_statistics(),
        kb(
            [
                btn("📊 Обновить", "admin"),
                btn("💳 ЮMoney", "adm_wallet")
            ],
            [
                btn("🚨 Жалобы", "adm_reports"),
                btn("🚀 Рефералы", "adm_refs")
            ],
            [
                btn("🖥 Сервер", "adm_server"),
                btn("💾 Бэкап", "adm_backup")
            ],
            [btn("🏠 Главная", "home")]
        )
    )


async def admin_referrals(target):
    data = rows("""
        SELECT
            p.name AS name,
            COUNT(c.id) AS total
        FROM ot_users p
        JOIN ot_users c
            ON c.referrer=p.id
        WHERE c.active=1
        AND c.blocked=0
        AND p.blocked=0
        GROUP BY p.id
        ORDER BY total DESC
        LIMIT 15
    """)

    text = "🚀 <b>Лучшие распространители</b>\n\n"

    if not data:
        text += "Активных рефералов пока нет."

    for i, item in enumerate(data, 1):
        text += (
            f"{i}. {esc(item['name'])} "
            f"— {item['total']}\n"
        )

    await screen(
        target,
        text,
        kb(back("admin"))
    )


async def admin_reports(target):
    item = row("""
        SELECT
            r.id AS report_id,
            m.body,
            m.sender,
            m.created
        FROM ot_reports r
        JOIN ot_messages m
            ON m.id=r.message_id
        WHERE r.status='new'
        ORDER BY r.id
        LIMIT 1
    """)

    if not item:
        await screen(
            target,
            "✅ Необработанных жалоб нет.",
            kb(back("admin"))
        )
        return

    report_id = item["report_id"]

    await screen(
        target,
        "🚨 <b>Очередь модерации</b>\n\n"
        f"Жалоба №{report_id}\n"
        f"Дата: {date_text(item['created'])}\n\n"
        f"{esc(item['body'])}",
        kb(
            [
                btn(
                    "🚫 Заблокировать нарушителя",
                    f"adm_ban:{report_id}"
                )
            ],
            [
                btn(
                    "✅ Закрыть жалобу",
                    f"adm_close:{report_id}"
                )
            ],
            back("admin")
        )
    )


async def resolve_report(target, report_id, ban):
    item = row("""
        SELECT r.*,m.sender
        FROM ot_reports r
        JOIN ot_messages m
            ON m.id=r.message_id
        WHERE r.id=? AND r.status='new'
    """, (report_id,))

    if item:
        with transaction():
            if ban and item["sender"] != OWNER_ID:
                sql("""
                    UPDATE ot_users
                    SET blocked=1,published=0
                    WHERE id=?
                """, (item["sender"],))

            sql("""
                UPDATE ot_reports
                SET status=?
                WHERE id=?
            """, (
                "banned" if ban else "closed",
                report_id
            ))

    await admin_reports(target)


def server_info():
    disk = shutil.disk_usage(BASE)

    memory = "Не определено"

    try:
        lines = Path(
            "/proc/self/status"
        ).read_text().splitlines()

        for line in lines:
            if line.startswith("VmRSS:"):
                memory = (
                    f"{int(line.split()[1]) / 1024:.1f} МБ"
                )
                break

    except OSError:
        pass

    db_size = 0

    for suffix in ("", "-wal", "-shm"):
        path = Path(str(DB_PATH) + suffix)

        if path.exists():
            db_size += path.stat().st_size

    return (
        "🖥 <b>Состояние сервера</b>\n\n"
        f"📦 Версия: {VERSION}\n"
        f"🧠 Память процесса: {memory}\n"
        f"💾 Размер базы: {db_size / 1024**2:.2f} МБ\n"
        f"📀 Свободно: {disk.free / 1024**3:.2f} ГБ\n"
        f"🌐 Сайт: {'включён' if WEB_ENABLED else 'выключен'}\n"
        f"🖼 Графика: {'доступна' if GRAPHICS_AVAILABLE else 'нет'}"
    )


# ============================================================
# РЕЗЕРВНЫЕ КОПИИ
# ============================================================

def create_backup():
    name = (
        "otkrovenno_"
        + now().strftime("%Y%m%d_%H%M%S_%f")
        + ".db"
    )

    path = BACKUPS / name

    source = sqlite3.connect(DB_PATH)
    destination = sqlite3.connect(path)

    try:
        source.backup(destination)

        result = destination.execute(
            "PRAGMA quick_check"
        ).fetchone()

        if not result or result[0] != "ok":
            raise RuntimeError(
                "Ошибка проверки резервной копии"
            )

    finally:
        destination.close()
        source.close()

    cutoff = ts() - BACKUP_KEEP * 86400

    for old in BACKUPS.glob("otkrovenno_*.db"):
        if old.stat().st_mtime < cutoff:
            old.unlink(missing_ok=True)

    return path


# ============================================================
# АВТОПИЛОТ
# ============================================================

async def autopilot():
    while True:
        try:
            current = now()

            if (
                current.hour >= DAILY_REPORT_HOUR
                and setting("daily_report") != today()
            ):
                delivered = await notify(
                    OWNER_ID,
                    "📊 <b>Ежедневный отчёт</b>\n\n"
                    + admin_statistics(),
                    force=True
                )

                if delivered:
                    save("daily_report", today())

            if (
                current.hour >= BACKUP_HOUR
                and setting("daily_backup") != today()
            ):
                await asyncio.to_thread(
                    create_backup
                )

                save("daily_backup", today())

            sql("""
                DELETE FROM ot_states
                WHERE updated<?
            """, (ts() - 3600,))

            free_space = shutil.disk_usage(BASE).free

            last_warning = int(
                setting("disk_warning", "0")
            )

            if (
                free_space < 700 * 1024**2
                and ts() - last_warning > 21600
            ):
                await notify(
                    OWNER_ID,
                    "⚠️ На сервере осталось "
                    "меньше 700 МБ свободного места.",
                    force=True
                )

                save("disk_warning", ts())

            for mapping in (
                LAST_CLICK,
                LAST_CARD
            ):
                for key, value in list(mapping.items()):
                    if time.monotonic() - value > 3600:
                        mapping.pop(key, None)

        except asyncio.CancelledError:
            raise

        except Exception:
            log.exception("Ошибка автопилота")

        await asyncio.sleep(60)


# ============================================================
# ОБРАБОТКА СООБЩЕНИЙ
# ============================================================

@dp.message()
async def message_handler(message: Message):
    if (
        message.chat.type != "private"
        or not message.from_user
    ):
        return

    uid = message.from_user.id

    text = (message.text or "").strip()

    split = text.split(maxsplit=1)

    command = (
        split[0].split("@")[0].lower()
        if split else ""
    )

    payload = split[1] if len(split) > 1 else ""

    owner = None
    kind = None

    if command == "/start" and len(payload) > 2:
        prefix = payload[:2]

        if prefix in {"u_", "m_", "p_", "c_"}:
            owner = public_user(payload[2:])
            kind = prefix[0]

    new = register(
        message.from_user,
        owner["id"] if owner else None
    )

    person = user(uid)

    if person["blocked"] and uid != OWNER_ID:
        await message.answer(
            "🚫 Доступ к сервису ограничен."
        )
        return

    if command == "/id":
        await message.answer(
            f"🆔 Твой Telegram ID:\n<code>{uid}</code>"
        )
        return

    if command == "/admin":
        if uid == OWNER_ID:
            await admin_menu(message)
        else:
            await message.answer("⛔ Нет доступа.")
        return

    if command == "/wallet":
        if uid == OWNER_ID:
            await wallet_menu(message)
        else:
            await message.answer("⛔ Нет доступа.")
        return

    if command in {"/menu", "/cancel"}:
        await home(message, uid)
        await activate(uid)
        return

    if command == "/link":
        await links_menu(message, uid)
        return

    if command == "/inbox":
        await inbox(message, uid)
        return

    if command == "/start":
        clear_state(uid)

        if owner and owner["id"] != uid:
            if blocked_between(uid, owner["id"]):
                await home(message, uid)
                return

            record_visit(
                owner["id"],
                uid,
                kind
            )

            if kind == "m":
                await write_menu(
                    message, uid, owner["token"]
                )
                return

            if kind == "p":
                await start_vote(
                    message, uid, owner["token"]
                )
                return

            if kind == "c":
                await compliments_menu(
                    message, uid, owner["token"]
                )
                return

            await public_profile(
                message,
                uid,
                owner["id"]
            )
            return

        if new:
            await message.answer(
                "💜 <b>Добро пожаловать "
                "в Откровенно!</b>\n\n"
                "Узнай, что о тебе думают люди.\n\n"
                "💌 Получай анонимные признания\n"
                "🪞 Создавай социальный портрет\n"
                "🌹 Получай комплименты\n"
                "🚀 Делись ссылкой с друзьями\n\n"
                "Начать можно бесплатно."
            )

        await home(message, uid)
        await activate(uid)
        return

    state, data = get_state(uid)

    if state == "writing":
        if not text:
            await message.answer(
                "Отправь текстовое сообщение."
            )
            return

        await deliver(
            message,
            uid,
            data["receiver"],
            data["category"],
            text
        )

        await activate(uid)
        return

    if state == "reply":
        await send_reply(
            message,
            uid,
            data["id"],
            text
        )
        return

    if state == "rename":
        if (
            not 2 <= len(text) <= 35
            or "\n" in text
            or re.search(
                r"https?://|www\.|t\.me/|@",
                text,
                re.IGNORECASE
            )
        ):
            await message.answer(
                "Используй имя длиной от 2 до 35 "
                "символов без ссылок."
            )
            return

        sql("""
            UPDATE ot_users
            SET name=?
            WHERE id=?
        """, (text, uid))

        clear_state(uid)

        await profile(message, uid)
        return

    await home(message, uid)


# ============================================================
# ОБРАБОТКА КНОПОК
# ============================================================

@dp.callback_query()
async def callback_handler(c: CallbackQuery):
    if not c.data or not c.message:
        return

    if c.message.chat.type != "private":
        return

    uid = c.from_user.id

    current = time.monotonic()

    if current - LAST_CLICK.get(uid, 0) < 0.3:
        await c.answer()
        return

    LAST_CLICK[uid] = current

    register(c.from_user)

    person = user(uid)

    if person["blocked"] and uid != OWNER_ID:
        await c.answer(
            "Нет доступа",
            show_alert=True
        )
        return

    parts = c.data.split(":")
    action = parts[0]

    if (
        action == "admin"
        or action.startswith("adm_")
    ) and uid != OWNER_ID:
        await c.answer(
            "Нет доступа",
            show_alert=True
        )
        return

    await c.answer()

    try:
        if action == "home":
            await home(c, uid)

        elif action == "publish":
            await publish_menu(c, uid)

        elif action == "publish_yes":
            await publish_yes(c, uid)

        elif action == "links":
            await links_menu(c, uid)

        elif action == "share":
            await share_menu(c, uid, parts[1])

        elif action == "complink":
            await share_menu(c, uid, "c")

        elif action == "profile":
            await profile(c, uid)

        elif action == "stats":
            await stats_menu(c, uid)

        elif action == "rewards":
            await rewards_menu(c, uid)

        elif action == "settings":
            await settings_menu(c, uid)

        elif action == "rename":
            set_state(uid, "rename")

            await screen(
                c,
                "✏️ <b>Имя страницы</b>\n\n"
                "Отправь новое отображаемое имя.\n"
                "От 2 до 35 символов.",
                kb(back("settings"))
            )

        elif action == "toggle":
            field = parts[1]

            if field in {
                "notifications",
                "messages_enabled",
                "votes_enabled"
            }:
                sql(
                    f"UPDATE ot_users "
                    f"SET {field}=1-{field} "
                    "WHERE id=?",
                    (uid,)
                )

                await settings_menu(c, uid)

        elif action == "unpublish":
            sql("""
                UPDATE ot_users
                SET published=0
                WHERE id=?
            """, (uid,))

            await settings_menu(c, uid)

        elif action == "rotate":
            await screen(
                c,
                "🔄 <b>Заменить ссылку?</b>\n\n"
                "Все ранее опубликованные ссылки "
                "перестанут работать.",
                kb(
                    [
                        btn(
                            "✅ Заменить ссылку",
                            "rotate_yes"
                        )
                    ],
                    back("settings")
                )
            )

        elif action == "rotate_yes":
            sql("""
                UPDATE ot_users
                SET token=?
                WHERE id=?
            """, (make_token(), uid))

            await links_menu(c, uid)

        elif action == "write":
            await write_menu(c, uid, parts[1])

        elif action == "category":
            await choose_category(
                c, uid, parts[1], parts[2]
            )

        elif action == "comp":
            await compliments_menu(
                c, uid, parts[1]
            )

        elif action == "sendcomp":
            receiver = public_user(parts[1])

            index = int(parts[2])

            if receiver and 0 <= index < len(COMPLIMENTS):
                await deliver(
                    c,
                    uid,
                    receiver["id"],
                    "compliment",
                    COMPLIMENTS[index]
                )

        elif action == "inbox":
            await inbox(c, uid, int(parts[1]))

        elif action == "read":
            await read_message(
                c, uid, int(parts[1])
            )

        elif action == "reply":
            await reply_start(
                c, uid, int(parts[1])
            )

        elif action in {
            "report", "block", "delete"
        }:
            await message_action(
                c, uid, action, int(parts[1])
            )

        elif action == "vote":
            await start_vote(c, uid, parts[1])

        elif action == "quality":
            await select_quality(
                c, uid, parts[1], parts[2]
            )

        elif action == "voteconfirm":
            await confirm_vote(
                c, uid, parts[1]
            )

        elif action == "portrait":
            await portrait(c, uid)

        elif action == "card":
            await send_card(c, uid)

        elif action == "admin":
            await admin_menu(c)

        elif action == "adm_wallet":
            await wallet_menu(c)

        elif action == "adm_wallet_check":
            if ts() - WALLET["checked"] >= 30:
                await check_wallet()

            await wallet_menu(c)

        elif action == "adm_reports":
            await admin_reports(c)

        elif action == "adm_refs":
            await admin_referrals(c)

        elif action == "adm_ban":
            await resolve_report(
                c, int(parts[1]), True
            )

        elif action == "adm_close":
            await resolve_report(
                c, int(parts[1]), False
            )

        elif action == "adm_server":
            await screen(
                c,
                server_info(),
                kb(back("admin"))
            )

        elif action == "adm_backup":
            path = await asyncio.to_thread(
                create_backup
            )

            await screen(
                c,
                "💾 <b>Резервная копия создана</b>\n\n"
                f"<code>{esc(path.name)}</code>",
                kb(back("admin"))
            )

        else:
            await home(c, uid)

        await activate(uid)

    except (
        ValueError,
        IndexError,
        KeyError
    ):
        await home(c, uid)

    except TelegramAPIError as exc:
        log.warning(
            "Ошибка Telegram: %s",
            type(exc).__name__
        )


# ============================================================
# ВЕБ-СЕРВЕР
# ============================================================

CSS = """
* {
    box-sizing: border-box;
}

body {
    margin: 0;
    min-height: 100vh;
    background: linear-gradient(
        145deg, #150c25, #351454, #211035
    );
    font-family: Arial, sans-serif;
    color: white;
}

main {
    max-width: 560px;
    margin: auto;
    padding: 35px 18px;
}

.logo {
    font-size: 28px;
    font-weight: 900;
    text-align: center;
    margin-bottom: 35px;
}

.card {
    border: 1px solid #67468b;
    background: #321b4c;
    border-radius: 28px;
    padding: 28px;
    text-align: center;
    box-shadow: 0 15px 60px #11061b66;
    margin-bottom: 20px;
}

.avatar {
    font-size: 70px;
    margin-bottom: 15px;
}

h1 {
    font-size: 29px;
    line-height: 1.2;
    overflow-wrap: anywhere;
}

p {
    color: #d9c9ec;
    font-size: 17px;
    line-height: 1.55;
}

.button {
    display: block;
    background: linear-gradient(
        110deg, #8450f5, #ac51df
    );
    padding: 17px;
    color: white;
    font-size: 17px;
    font-weight: bold;
    border-radius: 17px;
    margin: 12px 0;
    text-decoration: none;
    transition: 0.2s;
}

.button:hover {
    transform: translateY(-2px);
}

.secondary {
    background: #50316d;
}

small {
    color: #b399d1;
    line-height: 1.5;
}

footer {
    text-align: center;
    padding: 25px 10px;
    color: #a58dbf;
    font-size: 13px;
}
"""


def html_page(title, content, status=200):
    document = f"""
    <!doctype html>
    <html lang="ru">
    <head>
    <meta charset="utf-8">
    <meta name="viewport"
    content="width=device-width, initial-scale=1">
    <meta name="robots" content="noindex,nofollow">
    <title>{esc(title)} — Откровенно</title>
    <style>{CSS}</style>
    </head>
    <body>

    <main>

    <div class="logo">
    💜 Откровенно
    </div>

    {content}

    <footer>
    Откровенно · Версия {VERSION}
    </footer>

    </main>

    </body>
    </html>
    """

    return web.Response(
        text=document,
        status=status,
        content_type="text/html",
        headers={
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
            "X-Frame-Options": "DENY",
            "Referrer-Policy": "no-referrer",
            "Content-Security-Policy": (
                "default-src 'none'; "
                "style-src 'unsafe-inline'; "
                "frame-ancestors 'none'; "
                "base-uri 'none'"
            )
        }
    )


async def web_home(request):
    bot_url = f"https://t.me/{USERNAME}"

    return html_page(
        "Главная",
        f"""
        <div class="card">

        <div class="avatar">💜</div>

        <h1>Узнай, что о тебе думают</h1>

        <p>
        Создай свою персональную страницу.
        Получай анонимные признания,
        комплименты и мнения друзей.
        </p>

        <a class="button" href="{esc(bot_url)}">
        Создать страницу бесплатно
        </a>

        </div>

        <div class="card">

        <h2>💌 Анонимные сообщения</h2>

        <p>
        Задавай вопросы и получай ответы.
        Имя отправителя не показывается получателю.
        </p>

        </div>

        <div class="card">

        <h2>🪞 Социальный портрет</h2>

        <p>
        Узнай, какие качества чаще всего
        отмечают в тебе друзья.
        </p>

        </div>
        """
    )


async def web_profile(request):
    token = request.match_info["token"]

    person = public_user(token)

    if not person:
        return html_page(
            "Недоступно",
            """
            <div class="card">
            <h1>Страница недоступна</h1>
            <p>Пользователь закрыл или изменил страницу.</p>
            </div>
            """,
            404
        )

    buttons = ""

    if person["messages_enabled"]:
        buttons += f"""
        <a class="button"
        href="{esc(deep(token, 'm'))}">
        💌 Написать анонимно
        </a>

        <a class="button secondary"
        href="{esc(deep(token, 'c'))}">
        🌹 Отправить комплимент
        </a>
        """

    if person["votes_enabled"]:
        buttons += f"""
        <a class="button secondary"
        href="{esc(deep(token, 'p'))}">
        🪞 Оставить мнение
        </a>
        """

    return html_page(
        person["name"],
        f"""
        <div class="card">

        <div class="avatar">💜</div>

        <h1>{esc(person['name'])}</h1>

        <p>
        Скажи мне то,
        что давно хотел сказать.
        </p>

        {buttons}

        <p>
        <small>
        Отправка через Telegram.
        Получатель не увидит твоё имя.
        Сервис сохраняет данные отправителя
        для предотвращения злоупотреблений.
        </small>
        </p>

        </div>

        <div class="card">

        <h2>А что думают о тебе?</h2>

        <p>
        Создай собственную страницу
        и поделись ссылкой с друзьями.
        </p>

        <a class="button"
        href="https://t.me/{esc(USERNAME)}">
        💜 Создать свою страницу
        </a>

        </div>
        """
    )


async def web_health(request):
    return web.json_response({
        "status": "ok",
        "version": VERSION
    })


async def start_web():
    app = web.Application(
        client_max_size=64 * 1024
    )

    app.router.add_get("/", web_home)

    app.router.add_get(
        "/u/{token}",
        web_profile
    )

    app.router.add_get(
        "/health",
        web_health
    )

    runner = web.AppRunner(
        app,
        access_log=None
    )

    await runner.setup()

    site = web.TCPSite(
        runner,
        "0.0.0.0",
        WEB_PORT
    )

    await site.start()

    log.info(
        "Веб-сервер запущен на порту %s",
        WEB_PORT
    )

    return runner


# ============================================================
# НАСТРОЙКА ОПИСАНИЯ TELEGRAM
# ============================================================

async def configure_bot():
    try:
        await bot.set_my_commands([
            BotCommand(
                command="start",
                description="💜 Начать"
            ),
            BotCommand(
                command="menu",
                description="🏠 Главное меню"
            ),
            BotCommand(
                command="inbox",
                description="💌 Входящие сообщения"
            ),
            BotCommand(
                command="link",
                description="🔗 Моя ссылка"
            ),
            BotCommand(
                command="id",
                description="🆔 Мой Telegram ID"
            ),
            BotCommand(
                command="cancel",
                description="❌ Отменить действие"
            )
        ])

        await bot.set_my_short_description(
            short_description=(
                "💜 Узнай, что о тебе думают! "
                "Анонимные сообщения, мнения и комплименты."
            )
        )

        await bot.set_my_description(
            description=(
                "💜 Откровенно\n\n"
                "О тебе думают больше, чем ты знаешь.\n\n"
                "💌 Получай анонимные признания\n"
                "❓ Отвечай на вопросы\n"
                "🪞 Узнай, каким тебя видят друзья\n"
                "🌹 Получай комплименты\n"
                "🖼 Создавай карточки для историй\n"
                "🚀 Делись своей ссылкой\n\n"
                "Создай персональную страницу бесплатно!\n\n"
                "👇 Нажимай «Запустить»"
            )
        )

    except TelegramAPIError as exc:
        log.warning(
            "Ошибка настройки описания: %s",
            type(exc).__name__
        )


# ============================================================
# ЗАПУСК
# ============================================================

async def main():
    global bot, USERNAME, HTTP

    if not TOKEN:
        raise RuntimeError(
            "Не указан BOT_TOKEN"
        )

    if OWNER_ID <= 0:
        raise RuntimeError(
            "Необходимо указать OWNER_ID"
        )

    if WEB_ENABLED:
        if (
            not WEB_URL.startswith("https://")
            or WEB_URL == "https://example.ru"
        ):
            raise RuntimeError(
                "Укажите реальный HTTPS-адрес WEB_URL"
            )

    bot = Bot(
        token=TOKEN,
        default=DefaultBotProperties(
            parse_mode=ParseMode.HTML
        )
    )

    HTTP = aiohttp.ClientSession(
        timeout=aiohttp.ClientTimeout(
            total=30
        )
    )

    tasks = []

    runner = None

    try:
        info = await bot.get_me()

        USERNAME = info.username

        log.info(
            "Откровенно %s запускается",
            VERSION
        )

        log.info(
            "Telegram-бот: @%s",
            USERNAME
        )

        log.info(
            "База данных: %s",
            DB_PATH
        )

        await configure_bot()

        await bot.delete_webhook(
            drop_pending_updates=False
        )

        if WEB_ENABLED:
            runner = await start_web()

        tasks.append(
            asyncio.create_task(
                autopilot()
            )
        )

        if YM_ENABLED:
            tasks.append(
                asyncio.create_task(
                    wallet_loop()
                )
            )

        log.info("Бот Откровенно запущен")

        await dp.start_polling(
            bot,
            allowed_updates=(
                dp.resolve_used_update_types()
            ),
            close_bot_session=False
        )

    finally:
        for task in tasks:
            task.cancel()

        if tasks:
            await asyncio.gather(
                *tasks,
                return_exceptions=True
            )

        if runner:
            await runner.cleanup()

        if HTTP:
            await HTTP.close()

        if bot:
            await bot.session.close()

        db.close()

        log.info("Откровенно остановлен")


if __name__ == "__main__":
    try:
        asyncio.run(main())

    except KeyboardInterrupt:
        pass
