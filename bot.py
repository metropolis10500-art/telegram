# ============================================================
# 💜 ДАРИМВМЕСТЕ 4.0
# Telegram Bot | aiogram 3 | SQLite | Pillow | YooMoney
# ============================================================

import asyncio
import calendar
import html
import json
import logging
import math
import os
import random
import re
import secrets
import shutil
import sqlite3
import time

from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

import aiohttp
import psutil

from dotenv import load_dotenv
from PIL import Image, ImageDraw

from aiogram import Bot, Dispatcher, F
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.exceptions import (
    TelegramAPIError,
    TelegramBadRequest,
    TelegramForbiddenError,
    TelegramRetryAfter,
)
from aiogram.filters import Command, CommandStart
from aiogram.types import (
    Message,
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    FSInputFile,
    BotCommand,
)


# ============================================================
# 1. НАСТРОЙКИ
# ============================================================

BASE = Path(__file__).resolve().parent

load_dotenv(BASE / ".env")


def env_bool(name, default=False):
    return os.getenv(
        name, str(default)
    ).strip().lower() in {
        "true", "1", "yes", "on"
    }


BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
OWNER_ID = int(os.getenv("OWNER_ID", "0"))

SUPPORT = os.getenv(
    "SUPPORT_USERNAME", ""
).strip().lstrip("@")

BOT_NAME = os.getenv(
    "BOT_NAME", "ДаримВместе"
).strip()

DB_PATH = BASE / os.getenv(
    "DB_PATH", "darim_v4.db"
)

TZ = ZoneInfo(
    os.getenv("TIMEZONE", "Europe/Moscow")
)

YM_ENABLED = env_bool("YOOMONEY_ENABLED")
YM_WALLET = os.getenv("YOOMONEY_WALLET", "").strip()
YM_TOKEN = os.getenv("YOOMONEY_TOKEN", "").strip()

YM_INTERVAL = max(
    60, int(os.getenv("YOOMONEY_INTERVAL", "120"))
)

REPORT_HOUR = int(
    os.getenv("DAILY_REPORT_HOUR", "21")
)

BACKUP_HOUR = int(
    os.getenv("BACKUP_HOUR", "4")
)

BACKUP_KEEP = max(
    1, int(os.getenv("BACKUP_KEEP_DAYS", "3"))
)

STICKERS_ENABLED = env_bool(
    "STICKERS_ENABLED", True
)

ANIMATIONS_ENABLED = env_bool(
    "ANIMATIONS_ENABLED", True
)

ASSETS = BASE / "assets"
BACKUPS = BASE / "backups"

ASSETS.mkdir(parents=True, exist_ok=True)
BACKUPS.mkdir(parents=True, exist_ok=True)
DB_PATH.parent.mkdir(parents=True, exist_ok=True)

if not BOT_TOKEN or ":" not in BOT_TOKEN:
    raise RuntimeError("Заполни BOT_TOKEN в .env")

if OWNER_ID <= 0:
    raise RuntimeError("Заполни OWNER_ID в .env")

if not 0 <= REPORT_HOUR <= 23:
    raise RuntimeError("Некорректный DAILY_REPORT_HOUR")

if not 0 <= BACKUP_HOUR <= 23:
    raise RuntimeError("Некорректный BACKUP_HOUR")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
)

log = logging.getLogger("darim")

bot = Bot(
    token=BOT_TOKEN,
    default=DefaultBotProperties(
        parse_mode=ParseMode.HTML
    ),
)

dp = Dispatcher()

BOT_USERNAME = ""

STARTED_AT = int(time.time())

YM_STATUS = "Не подключён"

callback_times = {}


# ============================================================
# 2. БАЗА ДАННЫХ SQLITE
# ============================================================

db = sqlite3.connect(
    DB_PATH,
    timeout=15,
    isolation_level=None,
)

db.row_factory = sqlite3.Row

db.executescript("""
PRAGMA journal_mode=WAL;
PRAGMA synchronous=NORMAL;
PRAGMA foreign_keys=ON;
PRAGMA busy_timeout=5000;
PRAGMA cache_size=-8192;

CREATE TABLE IF NOT EXISTS users(
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    username TEXT,
    token TEXT UNIQUE NOT NULL,
    referrer INTEGER,
    activated INTEGER DEFAULT 0,
    xp INTEGER DEFAULT 0,
    premium_until INTEGER DEFAULT 0,
    stickers INTEGER DEFAULT 1,
    animations INTEGER DEFAULT 1,
    notifications INTEGER DEFAULT 1,
    anonymous_enabled INTEGER DEFAULT 1,
    blocked INTEGER DEFAULT 0,
    created INTEGER NOT NULL,
    seen INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS settings(
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS states(
    uid INTEGER PRIMARY KEY,
    state TEXT NOT NULL,
    data TEXT NOT NULL,
    updated INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS rewards(
    uid INTEGER NOT NULL,
    code TEXT NOT NULL,
    created INTEGER NOT NULL,
    PRIMARY KEY(uid,code)
);

CREATE TABLE IF NOT EXISTS wishes(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    sender INTEGER NOT NULL,
    receiver INTEGER NOT NULL,
    kind INTEGER NOT NULL,
    day TEXT NOT NULL,
    created INTEGER NOT NULL,
    UNIQUE(sender,receiver,day)
);

CREATE TABLE IF NOT EXISTS quizzes(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    owner INTEGER NOT NULL,
    kind TEXT NOT NULL,
    answers TEXT NOT NULL,
    token TEXT UNIQUE NOT NULL,
    created INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS results(
    quiz INTEGER NOT NULL,
    uid INTEGER NOT NULL,
    score INTEGER NOT NULL,
    answers TEXT NOT NULL,
    created INTEGER NOT NULL,
    PRIMARY KEY(quiz,uid)
);

CREATE TABLE IF NOT EXISTS wishlist(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    owner INTEGER NOT NULL,
    title TEXT NOT NULL,
    booked INTEGER,
    created INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS birthdays(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    owner INTEGER NOT NULL,
    name TEXT NOT NULL,
    month INTEGER NOT NULL,
    day INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS notices(
    key TEXT PRIMARY KEY,
    created INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS premium_log(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    uid INTEGER NOT NULL,
    days INTEGER NOT NULL,
    source TEXT NOT NULL,
    created INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS wallet_operations(
    wallet TEXT NOT NULL,
    operation_id TEXT NOT NULL,
    amount TEXT NOT NULL,
    operation_date TEXT NOT NULL,
    notified INTEGER DEFAULT 0,
    created INTEGER NOT NULL,
    PRIMARY KEY(wallet,operation_id)
);

CREATE INDEX IF NOT EXISTS idx_users_seen
ON users(seen);

CREATE INDEX IF NOT EXISTS idx_users_ref
ON users(referrer,activated);

CREATE INDEX IF NOT EXISTS idx_wishes_receiver
ON wishes(receiver,created);

CREATE INDEX IF NOT EXISTS idx_wishes_sender
ON wishes(sender,created);

CREATE INDEX IF NOT EXISTS idx_quizzes_owner
ON quizzes(owner,created);

CREATE INDEX IF NOT EXISTS idx_results_uid
ON results(uid,created);

CREATE INDEX IF NOT EXISTS idx_wishlist_owner
ON wishlist(owner);

CREATE INDEX IF NOT EXISTS idx_birthdays
ON birthdays(month,day);
""")


def sql(query, args=()):
    return db.execute(query, args)


def row(query, args=()):
    return sql(query, args).fetchone()


def rows(query, args=()):
    return sql(query, args).fetchall()


def val(query, args=(), default=0):
    item = row(query, args)
    if item is None or item[0] is None:
        return default
    return item[0]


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
            microsecond=0,
        ).timestamp()
    )


def esc(value):
    return html.escape(str(value))


def token():
    return secrets.token_urlsafe(15)


def get_user(uid):
    return row(
        "SELECT * FROM users WHERE id=?",
        (uid,),
    )


def setting(key, default=""):
    return val(
        "SELECT value FROM settings WHERE key=?",
        (key,),
        default,
    )


def save_setting(key, value):
    sql(
        """INSERT INTO settings(key,value)
           VALUES(?,?)
           ON CONFLICT(key)
           DO UPDATE SET value=excluded.value""",
        (key, str(value)),
    )


def set_state(uid, state, data=None):
    sql(
        """INSERT OR REPLACE INTO states
           (uid,state,data,updated)
           VALUES(?,?,?,?)""",
        (
            uid,
            state,
            json.dumps(data or {}, ensure_ascii=False),
            ts(),
        ),
    )


def get_state(uid):
    state = row(
        "SELECT * FROM states WHERE uid=?",
        (uid,),
    )

    if not state:
        return None, {}

    if state["updated"] < ts() - 86400:
        clear_state(uid)
        return None, {}

    return state["state"], json.loads(state["data"])


def clear_state(uid):
    sql(
        "DELETE FROM states WHERE uid=?",
        (uid,),
    )


def is_premium(uid):
    return val(
        "SELECT premium_until FROM users WHERE id=?",
        (uid,),
    ) > ts()


def grant_premium(uid, days, source):
    if not get_user(uid):
        return False

    if not 1 <= days <= 365:
        return False

    sql(
        """UPDATE users
           SET premium_until=MAX(premium_until,?)+?
           WHERE id=?""",
        (ts(), days * 86400, uid),
    )

    sql(
        """INSERT INTO premium_log
           (uid,days,source,created)
           VALUES(?,?,?,?)""",
        (uid, days, source, ts()),
    )

    return True


def reward(uid, code, xp):
    result = sql(
        """INSERT OR IGNORE INTO rewards
           (uid,code,created)
           VALUES(?,?,?)""",
        (uid, code, ts()),
    )

    if result.rowcount:
        sql(
            "UPDATE users SET xp=xp+? WHERE id=?",
            (xp, uid),
        )
        return True

    return False


# ============================================================
# 3. АВТОМАТИЧЕСКАЯ ГЕНЕРАЦИЯ СТИКЕРОВ
# ============================================================

MOODS = (
    "welcome",
    "happy",
    "love",
    "sad",
    "premium",
    "birthday",
    "letter",
    "winner",
    "sleep",
    "cool",
)

GIF_TYPES = (
    "confetti",
    "hearts",
    "sparkles",
)


def draw_heart(draw, x, y, size, color):
    s = size

    draw.ellipse(
        (x - s, y - s, x, y),
        fill=color,
    )

    draw.ellipse(
        (x, y - s, x + s, y),
        fill=color,
    )

    draw.polygon(
        [
            (x - s, y - s // 2),
            (x + s, y - s // 2),
            (x, y + s),
        ],
        fill=color,
    )


def draw_star(draw, x, y, radius, color):
    points = []

    for i in range(10):
        angle = math.pi * i / 5 - math.pi / 2
        r = radius if i % 2 == 0 else radius * 0.45

        points.append(
            (
                x + math.cos(angle) * r,
                y + math.sin(angle) * r,
            )
        )

    draw.polygon(points, fill=color)


def make_darik(mood):
    image = Image.new(
        "RGBA",
        (512, 512),
        (0, 0, 0, 0),
    )

    d = ImageDraw.Draw(image)

    dark = "#34145E"
    purple = "#9051F4"
    light = "#B084FF"
    gold = "#FFD447"
    pink = "#FF72AA"
    white = "#FFFFFF"

    # Тень
    d.ellipse(
        (105, 435, 410, 474),
        fill=(55, 20, 95, 55),
    )

    # Ножки
    for x in (170, 310):
        d.rounded_rectangle(
            (x - 25, 395, x + 35, 454),
            radius=24,
            fill=purple,
            outline=dark,
            width=7,
        )

    # Левая ручка
    d.line(
        [(125, 315), (70, 280), (50, 225)],
        fill=dark,
        width=22,
    )

    d.ellipse(
        (23, 192, 85, 254),
        fill=white,
        outline=dark,
        width=7,
    )

    # Правая ручка
    d.line(
        [(390, 315), (440, 287), (458, 247)],
        fill=dark,
        width=22,
    )

    d.ellipse(
        (430, 215, 492, 277),
        fill=white,
        outline=dark,
        width=7,
    )

    # Коробка
    d.rounded_rectangle(
        (100, 170, 412, 430),
        radius=47,
        fill=purple,
        outline=dark,
        width=9,
    )

    d.rounded_rectangle(
        (117, 188, 390, 261),
        radius=23,
        fill=light,
    )

    # Ленточка
    d.rectangle(
        (229, 178, 283, 424),
        fill=gold,
    )

    # Крышка
    d.rounded_rectangle(
        (76, 135, 436, 227),
        radius=32,
        fill="#A56EFF",
        outline=dark,
        width=9,
    )

    d.rectangle(
        (229, 141, 283, 220),
        fill=gold,
    )

    # Бантик
    d.ellipse(
        (129, 58, 266, 161),
        fill=gold,
        outline=dark,
        width=8,
    )

    d.ellipse(
        (246, 58, 383, 161),
        fill=gold,
        outline=dark,
        width=8,
    )

    d.ellipse(
        (213, 88, 299, 165),
        fill="#FFAF30",
        outline=dark,
        width=7,
    )

    # Щёчки
    d.ellipse(
        (132, 315, 184, 341),
        fill=pink,
    )

    d.ellipse(
        (328, 315, 380, 341),
        fill=pink,
    )

    # Глаза
    if mood == "love":

        for x in (190, 322):
            draw_heart(
                d, x, 282, 30, "#FF326D"
            )

    elif mood == "sleep":

        for x in (190, 322):
            d.arc(
                (x - 28, 268, x + 28, 301),
                0, 180,
                fill=dark,
                width=8,
            )

    elif mood == "cool":

        for x in (190, 322):
            d.rounded_rectangle(
                (x - 46, 254, x + 46, 307),
                radius=15,
                fill="#261D42",
            )

        d.line(
            (230, 270, 282, 270),
            fill=dark,
            width=12,
        )

    else:

        for x in (190, 322):
            d.ellipse(
                (x - 23, 252, x + 23, 309),
                fill=dark,
            )

            d.ellipse(
                (x - 14, 259, x, 274),
                fill=white,
            )

    # Рот
    if mood == "sad":

        d.arc(
            (218, 335, 294, 387),
            180, 360,
            fill=dark,
            width=9,
        )

        d.ellipse(
            (343, 295, 365, 330),
            fill="#6CD4FF",
        )

    elif mood == "happy":

        d.ellipse(
            (216, 323, 296, 388),
            fill=dark,
        )

        d.ellipse(
            (230, 356, 282, 383),
            fill=pink,
        )

    else:

        d.arc(
            (215, 314, 297, 369),
            5, 175,
            fill=dark,
            width=9,
        )

    # Дополнительные украшения
    if mood in ("premium", "winner"):

        d.polygon(
            [
                (151, 99),
                (132, 20),
                (211, 61),
                (256, 10),
                (302, 61),
                (380, 20),
                (361, 99),
            ],
            fill="#FFE361",
            outline=dark,
        )

        d.ellipse(
            (238, 46, 274, 82),
            fill="#FF588C",
        )

    elif mood == "letter":

        d.rounded_rectangle(
            (298, 339, 470, 449),
            radius=14,
            fill=white,
            outline=dark,
            width=6,
        )

        d.line(
            [(302, 347), (384, 401), (466, 347)],
            fill=purple,
            width=6,
        )

        draw_heart(
            d, 384, 397, 20, "#FF3977"
        )

    elif mood == "birthday":

        d.polygon(
            [(165, 101), (250, 8), (341, 101)],
            fill="#65D5FF",
            outline=dark,
        )

        d.ellipse(
            (232, 0, 268, 33),
            fill="#FF629D",
        )

    if mood in ("happy", "welcome", "winner"):

        draw_star(
            d, 65, 112, 32, gold
        )

        draw_star(
            d, 451, 105, 30, gold
        )

    if mood == "love":

        draw_heart(
            d, 61, 108, 27, "#FF5C93"
        )

        draw_heart(
            d, 451, 98, 28, "#FF5C93"
        )

    return image


def make_animation(kind):
    frames = []

    generator = random.Random(42)

    particles = [
        (
            generator.randrange(12, 308),
            generator.randrange(320),
            generator.randrange(7, 16),
            generator.choice(
                [
                    "#FFD447",
                    "#FF6098",
                    "#A978FF",
                    "#56D9F3",
                    "#74E4B3",
                ]
            ),
        )
        for _ in range(26)
    ]

    mood = {
        "confetti": "happy",
        "hearts": "love",
        "sparkles": "premium",
    }[kind]

    character = make_darik(mood).resize(
        (224, 224),
        Image.Resampling.LANCZOS,
    )

    for frame in range(20):

        image = Image.new(
            "RGBA",
            (320, 320),
            "#F5EDFF",
        )

        d = ImageDraw.Draw(image)

        shift = int(
            math.sin(frame * math.pi / 10) * 9
        )

        image.alpha_composite(
            character,
            (48, 50 + shift),
        )

        for x, y, size, color in particles:

            if kind == "hearts":

                pos = (y - frame * 16) % 320

                draw_heart(
                    d, x, pos, size, color
                )

            elif kind == "sparkles":

                scale = 0.6 + 0.4 * math.sin(
                    frame * math.pi / 5 + y
                )

                draw_star(
                    d, x, y,
                    max(3, int(size * scale)),
                    color,
                )

            else:

                pos = (y + frame * 16) % 320

                d.rounded_rectangle(
                    (x, pos, x + 7, pos + 13),
                    radius=3,
                    fill=color,
                )

        frames.append(
            image.convert(
                "P",
                palette=Image.Palette.ADAPTIVE,
                colors=96,
            )
        )

    path = ASSETS / f"{kind}.gif"

    frames[0].save(
        path,
        save_all=True,
        append_images=frames[1:],
        duration=85,
        loop=0,
        optimize=True,
    )


def generate_assets():

    log.info("Создание графики ДаримВместе")

    if STICKERS_ENABLED:

        for mood in MOODS:

            path = ASSETS / f"{mood}.webp"

            if path.exists() and path.stat().st_size:
                continue

            image = make_darik(mood)

            image.save(
                path,
                "WEBP",
                quality=92,
                method=6,
            )

    if ANIMATIONS_ENABLED:

        for kind in GIF_TYPES:

            path = ASSETS / f"{kind}.gif"

            if path.exists() and path.stat().st_size:
                continue

            make_animation(kind)

    log.info("Графика готова")


# ============================================================
# 4. КНОПКИ И ОТПРАВКА СООБЩЕНИЙ
# ============================================================

def btn(text, data):
    return InlineKeyboardButton(
        text=text,
        callback_data=data,
    )


def url_btn(text, url):
    return InlineKeyboardButton(
        text=text,
        url=url,
    )


def kb(*items):
    return InlineKeyboardMarkup(
        inline_keyboard=list(items)
    )


def home():
    return kb(
        [btn("🏠 Главное меню", "home")]
    )


def cancel():
    return kb(
        [btn("❌ Отменить", "home")]
    )


def deep(payload):
    return f"https://t.me/{BOT_USERNAME}?start={payload}"


def share_button(text, url):
    params = urlencode(
        {
            "url": url,
            "text": text,
        }
    )

    return url_btn(
        "📤 Поделиться с друзьями",
        "https://t.me/share/url?" + params,
    )


async def notify(uid, text, markup=None, force=False):

    user = get_user(uid)

    if user and user["blocked"] and uid != OWNER_ID:
        return False

    if (
        user
        and not user["notifications"]
        and not force
        and uid != OWNER_ID
    ):
        return False

    try:

        await bot.send_message(
            uid,
            text,
            reply_markup=markup,
        )

        return True

    except TelegramRetryAfter as error:

        await asyncio.sleep(
            min(error.retry_after + 1, 60)
        )

        return False

    except TelegramForbiddenError:
        return False

    except TelegramAPIError:
        return False


async def media(uid, name, animation=False):

    user = get_user(uid)

    if not user:
        return

    if animation:

        if not ANIMATIONS_ENABLED:
            return

        if not user["animations"]:
            return

        suffix = "gif"

    else:

        if not STICKERS_ENABLED:
            return

        if not user["stickers"]:
            return

        suffix = "webp"

    path = ASSETS / f"{name}.{suffix}"

    if not path.exists():
        return

    key = f"media:{BOT_USERNAME}:{name}:{suffix}"

    cached = setting(key)

    for attempt in range(2):

        source = cached if cached else FSInputFile(path)

        try:

            if animation:

                sent = await bot.send_animation(
                    uid,
                    animation=source,
                )

                if sent.animation:
                    save_setting(
                        key,
                        sent.animation.file_id,
                    )

            else:

                sent = await bot.send_sticker(
                    uid,
                    sticker=source,
                )

                if sent.sticker:
                    save_setting(
                        key,
                        sent.sticker.file_id,
                    )

            return

        except TelegramBadRequest:

            if cached:
                cached = ""
                save_setting(key, "")
                continue

            log.warning(
                "Telegram не принял файл %s",
                name,
            )

            return

        except TelegramAPIError:
            return


async def screen(event, text, markup=None):

    if isinstance(event, CallbackQuery):

        try:

            if event.message:

                await event.message.edit_text(
                    text,
                    reply_markup=markup,
                )

                return

        except TelegramBadRequest as error:

            if "message is not modified" in str(error):
                return

        except TelegramAPIError:
            return

        await bot.send_message(
            event.from_user.id,
            text,
            reply_markup=markup,
        )

    else:

        await event.answer(
            text,
            reply_markup=markup,
        )


# ============================================================
# 5. РЕГИСТРАЦИЯ И РЕФЕРАЛЫ
# ============================================================

REF_BONUSES = {
    3: 1,
    10: 3,
    25: 7,
    50: 14,
    100: 30,
}


def register(person, referrer=None):

    uid = person.id

    existing = get_user(uid)

    if existing:

        if existing["seen"] < ts() - 60:

            sql(
                """UPDATE users
                   SET name=?,username=?,seen=?
                   WHERE id=?""",
                (
                    person.full_name[:100],
                    person.username,
                    ts(),
                    uid,
                ),
            )

        return False

    if referrer == uid:
        referrer = None

    if referrer and not get_user(referrer):
        referrer = None

    sql(
        """INSERT INTO users
           (id,name,username,token,referrer,created,seen)
           VALUES(?,?,?,?,?,?,?)""",
        (
            uid,
            person.full_name[:100],
            person.username,
            token(),
            referrer,
            ts(),
            ts(),
        ),
    )

    return True


async def activate(uid):

    user = get_user(uid)

    if not user or user["activated"]:
        return

    referrer = user["referrer"]

    bonuses = []

    sql("BEGIN IMMEDIATE")

    try:

        changed = sql(
            """UPDATE users
               SET activated=1
               WHERE id=? AND activated=0""",
            (uid,),
        )

        if not changed.rowcount:
            sql("COMMIT")
            return

        reward(uid, "activation", 20)

        if referrer:

            reward(
                referrer,
                f"friend:{uid}",
                50,
            )

            count = val(
                """SELECT COUNT(*) FROM users
                   WHERE referrer=? AND activated=1""",
                (referrer,),
            )

            for threshold, days in REF_BONUSES.items():

                if count >= threshold:

                    if reward(
                        referrer,
                        f"refbonus:{threshold}",
                        0,
                    ):

                        grant_premium(
                            referrer,
                            days,
                            "referral",
                        )

                        bonuses.append(days)

        sql("COMMIT")

    except Exception:
        sql("ROLLBACK")
        raise

    if referrer:

        text = (
            "🎉 <b>Новый активный друг!</b>\n\n"
            "По твоей ссылке зарегистрировался "
            "и выполнил игровое действие новый пользователь.\n\n"
            "⭐ Начислено: <b>50 XP</b>"
        )

        if bonuses:

            text += (
                "\n\n💎 Бонусный Premium: "
                f"<b>+{sum(bonuses)} дн.</b>"
            )

        await notify(referrer, text, home())


# ============================================================
# 6. ГЛАВНОЕ МЕНЮ И ПРОФИЛЬ
# ============================================================

LEVELS = [
    (0, "🌱 Новичок"),
    (100, "💜 Добрый друг"),
    (250, "🌟 Звезда компании"),
    (500, "🎁 Даритель"),
    (1000, "🏆 Мастер сюрпризов"),
    (2000, "👑 Король праздников"),
    (5000, "💎 Легенда"),
]


def level(xp):

    result = LEVELS[0][1]

    for required, name in LEVELS:

        if xp >= required:
            result = name

    return result


def main_keyboard(uid):

    buttons = [

        [btn("💌 Тайные послания", "anonymous")],

        [btn("💞 Совместимость", "quiz:love")],

        [btn("🎯 Кто меня знает лучше?", "quiz:friend")],

        [btn("🎲 Игры для друзей", "games")],

        [
            btn("🎁 Желания", "wishlist"),
            btn("🎂 Дни рождения", "birthdays"),
        ],

        [btn("💎 Мой Premium", "premium")],

        [btn("🎉 Ежедневный бонус", "daily")],

        [btn("🚀 Пригласить друзей", "invite")],

        [
            btn("👤 Профиль", "profile"),
            btn("🏆 Награды", "rewards"),
        ],

        [
            btn("⚙️ Настройки", "settings"),
            btn("💬 Помощь", "help"),
        ],
    ]

    if uid == OWNER_ID:

        buttons.append(
            [btn("👑 Панель владельца", "admin")]
        )

    return kb(*buttons)


async def main_menu(event):

    uid = event.from_user.id

    clear_state(uid)

    user = get_user(uid)

    status = (
        "👑 Premium"
        if is_premium(uid)
        else "🌈 Бесплатный"
    )

    friends = val(
        """SELECT COUNT(*) FROM users
           WHERE referrer=? AND activated=1""",
        (uid,),
    )

    text = (
        f"💜 <b>{esc(BOT_NAME)}</b>\n\n"
        f"Привет, <b>{esc(user['name'])}</b>! 👋\n\n"
        "✨ Сегодня прекрасный день, чтобы "
        "подарить кому-нибудь улыбку!\n\n"
        "💌 Получай приятные пожелания.\n"
        "💞 Проверяй совместимость.\n"
        "🎯 Узнавай настоящих друзей.\n"
        "🎁 Создавай маленькие чудеса.\n\n"
        "━━━━━━━━━━━━━━━━\n\n"
        f"💎 Статус: <b>{status}</b>\n"
        f"🏆 Уровень: {level(user['xp'])}\n"
        f"⭐ Опыт: <b>{user['xp']} XP</b>\n"
        f"👥 Друзей: <b>{friends}</b>\n\n"
        "━━━━━━━━━━━━━━━━\n\n"
        "👇 <b>Что будем делать сегодня?</b>"
    )

    await screen(
        event,
        text,
        main_keyboard(uid),
    )


async def premium_menu(event):

    uid = event.from_user.id

    user = get_user(uid)

    if is_premium(uid):

        end = datetime.fromtimestamp(
            user["premium_until"],
            TZ,
        ).strftime("%d.%m.%Y %H:%M")

        status = f"👑 Активен до {end}"

    else:

        status = "🌈 Не активирован"

    text = (
        "💎 <b>ДаримВместе Premium</b>\n\n"
        "Больше возможностей и приятных эмоций!\n\n"
        "💌 До 30 пожеланий в день.\n"
        "🎯 До 30 новых тестов в день.\n"
        "💞 Подробное сравнение ответов.\n"
        "🎁 До 200 желаний.\n"
        "🎂 До 200 дней рождения.\n"
        "👑 Премиальный статус.\n"
        "🎲 Дополнительные игровые задания.\n\n"
        f"Твой статус: <b>{status}</b>\n\n"
        "🎉 Получай Premium за активных друзей!"
    )

    await screen(
        event,
        text,
        kb(
            [btn("🚀 Получить за друзей", "invite")],
            [btn("🏠 Главное меню", "home")],
        ),
    )


async def invite_menu(event):

    uid = event.from_user.id

    user = get_user(uid)

    link = deep("r_" + user["token"])

    invited = val(
        """SELECT COUNT(*) FROM users
           WHERE referrer=? AND activated=1""",
        (uid,),
    )

    text = (
        "🚀 <b>Приглашай друзей!</b>\n\n"
        f"👥 Активных друзей: <b>{invited}</b>\n\n"
        "🎁 <b>Твои награды:</b>\n\n"
        "⭐ Каждый активный друг — 50 XP\n"
        "💎 3 друга — 1 день Premium\n"
        "💎 10 друзей — 3 дня Premium\n"
        "💎 25 друзей — 7 дней Premium\n"
        "💎 50 друзей — 14 дней Premium\n"
        "💎 100 друзей — 30 дней Premium\n\n"
        "Каждая ступень выдаётся один раз.\n\n"
        "🔗 <b>Твоя ссылка:</b>\n"
        f"<code>{esc(link)}</code>"
    )

    await screen(
        event,
        text,
        kb(
            [
                share_button(
                    "💜 Давай проверим нашу дружбу!",
                    link,
                )
            ],
            [btn("🏠 Главное меню", "home")],
        ),
    )


# ============================================================
# 7. АНОНИМНЫЕ ПОЖЕЛАНИЯ
# ============================================================

MESSAGES = [

    "💜 Ты замечательный человек!",

    "🌹 Ты заслуживаешь самого лучшего!",

    "🥰 Мне очень приятно с тобой общаться!",

    "✨ Пусть все твои мечты исполнятся!",

    "🤗 Отправляю тебе крепкие объятия!",

    "🌈 Желаю тебе ярких впечатлений!",

    "🍀 Пусть удача всегда будет рядом!",

    "💖 Спасибо, что ты есть!",

    "🎁 Желаю приятных сюрпризов!",

    "🌟 Ты делаешь этот мир лучше!",

    "🫶 Пусть рядом будут настоящие друзья!",

    "😊 Улыбайся чаще, тебе это идёт!",
]


async def anonymous_menu(event):

    uid = event.from_user.id

    user = get_user(uid)

    link = deep("a_" + user["token"])

    count = val(
        "SELECT COUNT(*) FROM wishes WHERE receiver=?",
        (uid,),
    )

    await screen(
        event,
        "💌 <b>Тайные послания</b>\n\n"
        "Поделись своей ссылкой с друзьями "
        "и получай приятные пожелания!\n\n"
        f"💝 Получено: <b>{count}</b>\n\n"
        f"<code>{esc(link)}</code>\n\n"
        "Получатель не видит имя отправителя. "
        "Для защиты от злоупотреблений бот "
        "хранит технический идентификатор отправителя.",
        kb(
            [
                share_button(
                    "💌 Отправь мне тайное пожелание!",
                    link,
                )
            ],
            [btn("📬 Мои послания", "inbox")],
            [btn("🏠 Главное меню", "home")],
        ),
    )


async def anonymous_target(event, receiver):

    uid = event.from_user.id

    target = get_user(receiver)

    if (
        receiver == uid
        or not target
        or not target["anonymous_enabled"]
        or target["blocked"]
    ):

        await screen(
            event,
            "💌 Сейчас отправить пожелание нельзя.",
            home(),
        )

        return

    buttons = []

    for i, message in enumerate(MESSAGES):

        buttons.append(
            [btn(message, f"wish:{receiver}:{i}")]
        )

    buttons.append(
        [btn("🏠 Главное меню", "home")]
    )

    await screen(
        event,
        "💌 <b>Выбери приятное пожелание!</b>\n\n"
        "Получатель не увидит твоё имя.",
        kb(*buttons),
    )


# ============================================================
# 8. ТЕСТЫ ДРУЖБЫ И СОВМЕСТИМОСТИ
# ============================================================

QUESTIONS = [

    (
        "🎁 Какой подарок тебе нравится больше?",
        ["💰 Деньги", "📱 Техника",
         "🌹 Цветы", "✈️ Путешествие"],
    ),

    (
        "🌍 Где лучше отдыхать?",
        ["🏖 На море", "🏔 В горах",
         "🏠 Дома", "🌆 В городе"],
    ),

    (
        "🍕 Любимая еда?",
        ["🍕 Пицца", "🍣 Суши",
         "🍔 Бургер", "🍰 Десерт"],
    ),

    (
        "🐾 Какое животное ближе?",
        ["🐱 Кошка", "🐶 Собака",
         "🐰 Кролик", "🦜 Попугай"],
    ),

    (
        "🎬 Какое кино интереснее?",
        ["😂 Комедия", "😱 Ужасы",
         "💞 Мелодрама", "🚀 Фантастика"],
    ),

    (
        "🌦 Любимое время года?",
        ["🌸 Весна", "☀️ Лето",
         "🍁 Осень", "❄️ Зима"],
    ),

    (
        "🎨 Любимый цвет?",
        ["💜 Фиолетовый", "❤️ Красный",
         "💙 Синий", "💚 Зелёный"],
    ),

    (
        "🥤 Что выберешь?",
        ["☕ Кофе", "🍵 Чай",
         "🧃 Сок", "💧 Воду"],
    ),

    (
        "🎉 Как провести выходной?",
        ["🎮 Играть", "🚶 Гулять",
         "🎬 Смотреть кино", "😴 Спать"],
    ),

    (
        "💝 Что самое важное в подарке?",
        ["💜 Внимание", "✨ Сюрприз",
         "💎 Ценность", "🛠 Польза"],
    ),
]


async def start_quiz(event, kind, quiz_id=None):

    uid = event.from_user.id

    if kind not in ("friend", "love"):
        return

    if quiz_id is None:

        count = val(
            """SELECT COUNT(*) FROM quizzes
               WHERE owner=? AND created>=?""",
            (uid, day_start()),
        )

        limit = 30 if is_premium(uid) else 3

        if count >= limit:

            await screen(
                event,
                "🌙 Лимит создания тестов на сегодня исчерпан.",
                kb(
                    [btn("💎 Premium", "premium")],
                    [btn("🏠 Главное меню", "home")],
                ),
            )

            return

    else:

        quiz = row(
            "SELECT * FROM quizzes WHERE id=?",
            (quiz_id,),
        )

        if not quiz or quiz["owner"] == uid:

            await screen(
                event,
                "Этот тест недоступен.",
                home(),
            )

            return

        if row(
            """SELECT 1 FROM results
               WHERE quiz=? AND uid=?""",
            (quiz_id, uid),
        ):

            await screen(
                event,
                "✨ Ты уже проходил этот тест!",
                home(),
            )

            return

    data = {
        "kind": kind,
        "qid": quiz_id,
        "answers": [],
        "session": secrets.token_hex(4),
    }

    set_state(uid, "quiz", data)

    await ask_question(event, data)


async def ask_question(event, data):

    index = len(data["answers"])

    question, options = QUESTIONS[index]

    title = (
        "💞 Совместимость"
        if data["kind"] == "love"
        else "🎯 Проверка дружбы"
    )

    if data["qid"] and data["kind"] == "friend":

        hint = "Угадай ответ автора теста."

    else:

        hint = "Выбери свой ответ."

    progress = (
        "🟣" * index
        + "⚪" * (len(QUESTIONS) - index)
    )

    buttons = []

    for position, option in enumerate(options):

        buttons.append(
            [
                btn(
                    option,
                    f"answer:{data['session']}:{index}:{position}",
                )
            ]
        )

    buttons.append(
        [btn("❌ Отменить", "home")]
    )

    await screen(
        event,
        f"<b>{title}</b>\n\n"
        f"{progress}\n\n"
        f"Вопрос {index + 1} из {len(QUESTIONS)}\n\n"
        f"<b>{question}</b>\n\n"
        f"{hint}",
        kb(*buttons),
    )


async def finish_quiz(event, data):

    uid = event.from_user.id

    answers = data["answers"]

    clear_state(uid)

    if not data["qid"]:

        quiz_token = token()

        quiz_id = sql(
            """INSERT INTO quizzes
               (owner,kind,answers,token,created)
               VALUES(?,?,?,?,?)""",
            (
                uid,
                data["kind"],
                json.dumps(answers),
                quiz_token,
                ts(),
            ),
        ).lastrowid

        reward(uid, "first_quiz", 50)

        await activate(uid)

        link = deep("q_" + quiz_token)

        title = (
            "💞 Давай проверим нашу совместимость!"
            if data["kind"] == "love"
            else "🎯 Насколько хорошо ты меня знаешь?"
        )

        await screen(
            event,
            "🎉 <b>Твой тест готов!</b>\n\n"
            "Отправь ссылку друзьям и дождись результатов.\n\n"
            f"<code>{esc(link)}</code>",
            kb(
                [share_button(title, link)],
                [btn("🏆 Результаты", f"top:{quiz_id}")],
                [btn("🏠 Главное меню", "home")],
            ),
        )

        await media(uid, "happy")

        return

    quiz = row(
        "SELECT * FROM quizzes WHERE id=?",
        (data["qid"],),
    )

    if not quiz:

        await screen(event, "Тест не найден.", home())
        return

    original = json.loads(quiz["answers"])

    matches = sum(
        1
        for a, b in zip(original, answers)
        if a == b
    )

    score = round(matches * 100 / len(QUESTIONS))

    inserted = sql(
        """INSERT OR IGNORE INTO results
           (quiz,uid,score,answers,created)
           VALUES(?,?,?,?,?)""",
        (
            quiz["id"],
            uid,
            score,
            json.dumps(answers),
            ts(),
        ),
    )

    if not inserted.rowcount:

        await screen(
            event,
            "Ты уже проходил этот тест.",
            home(),
        )

        return

    reward(uid, "first_result", 30)

    await activate(uid)

    if score >= 90:
        result = "👑 Великолепное совпадение!"
    elif score >= 70:
        result = "💜 Отличный результат!"
    elif score >= 50:
        result = "😊 Очень неплохо!"
    else:
        result = "🌈 Вы можете узнать друг друга лучше!"

    scale = (
        "💜" * matches
        + "🤍" * (len(QUESTIONS) - matches)
    )

    text = (
        "✨ <b>Результат теста</b>\n\n"
        f"{scale}\n\n"
        f"💎 <b>{score}%</b>\n\n"
        f"{result}\n\n"
        f"Совпадений: {matches} из {len(QUESTIONS)}.\n\n"
        "Это развлекательный тест, основанный на ответах."
    )

    if is_premium(uid):

        text += "\n\n💎 <b>Подробное сравнение:</b>\n"

        for i, (a, b) in enumerate(zip(original, answers)):

            mark = "✅" if a == b else "❌"

            text += f"\n{mark} Вопрос №{i + 1}"

    await screen(
        event,
        text,
        kb(
            [btn("🎯 Создать свой тест", f"quiz:{data['kind']}")],
            [btn("🏠 Главное меню", "home")],
        ),
    )

    if score >= 70:

        await media(
            uid,
            "hearts" if data["kind"] == "love" else "confetti",
            animation=True,
        )

    else:

        await media(uid, "welcome")

    user = get_user(uid)

    await notify(
        quiz["owner"],
        "🎉 <b>Новый результат!</b>\n\n"
        f"👤 {esc(user['name'])}\n"
        f"💜 Результат: <b>{score}%</b>",
        kb(
            [
                btn(
                    "🏆 Таблица результатов",
                    f"top:{quiz['id']}",
                )
            ]
        ),
    )


# ============================================================
# 9. ИГРЫ
# ============================================================

TRUTHS = [

    "Какой подарок был самым запоминающимся?",

    "О чём ты мечтаешь больше всего?",

    "Какой твой самый смешной поступок?",

    "Какой суперспособностью ты хотел бы обладать?",

    "Куда бы ты отправился прямо сейчас?",

    "Что заставляет тебя улыбаться?",

    "Какой день ты хотел бы повторить?",

    "Какую песню ты готов слушать бесконечно?",

    "Какой у тебя был самый необычный сон?",

    "Что для тебя означает настоящая дружба?",
]

ACTIONS = [

    "Изобрази любимое животное.",

    "Скажи добрый комплимент другу.",

    "Нарисуй подарок за 20 секунд.",

    "Придумай смешное название своей команды.",

    "Изобрази робота в течение 15 секунд.",

    "Придумай короткое поздравление в стихах.",

    "Спой строчку из любимой песни.",

    "Покажи без слов любимый фильм.",

    "Назови пять городов за десять секунд.",

    "Расскажи смешную историю.",
]

PREMIUM_TASKS = [

    "Придумай рекламу обычной ложки.",

    "Покажи, как выглядит удивлённый пингвин.",

    "Придумай три смешных названия для планеты.",

    "Изобрази встречу двух инопланетян.",

    "Расскажи историю, используя пять случайных слов.",
]


# ============================================================
# 10. СПИСКИ ЖЕЛАНИЙ
# ============================================================

async def wishlist_menu(event, owner=None, page=0):

    uid = event.from_user.id

    owner = owner or uid

    person = get_user(owner)

    if not person or person["blocked"]:

        await screen(
            event,
            "Список недоступен.",
            home(),
        )

        return

    total = val(
        "SELECT COUNT(*) FROM wishlist WHERE owner=?",
        (owner,),
    )

    page = max(
        0,
        min(page, max(0, (total - 1) // 8)),
    )

    items = rows(
        """SELECT * FROM wishlist
           WHERE owner=?
           ORDER BY id DESC LIMIT 8 OFFSET ?""",
        (owner, page * 8),
    )

    text = (
        "🎁 <b>Список желаний</b>\n\n"
        f"👤 {esc(person['name'])}\n"
        f"💝 Желаний: {total}\n\n"
    )

    buttons = []

    for item in items:

        name = item["title"]

        text += (
            f"✨ {esc(name)}\n"
        )

        if owner == uid:

            buttons.append(
                [
                    btn(
                        f"🗑 {name[:32]}",
                        f"delwish:{item['id']}",
                    )
                ]
            )

        else:

            if item["booked"] == uid:

                buttons.append(
                    [
                        btn(
                            f"↩️ Отменить: {name[:25]}",
                            f"unbook:{item['id']}",
                        )
                    ]
                )

            elif not item["booked"]:

                buttons.append(
                    [
                        btn(
                            f"🎁 Забронировать: {name[:23]}",
                            f"book:{item['id']}",
                        )
                    ]
                )

            else:

                text += "🔒 Уже забронировано\n"

    navigation = []

    if page > 0:

        navigation.append(
            btn("⬅️", f"list:{owner}:{page-1}")
        )

    if (page + 1) * 8 < total:

        navigation.append(
            btn("➡️", f"list:{owner}:{page+1}")
        )

    if navigation:
        buttons.append(navigation)

    if owner == uid:

        link = deep("w_" + person["token"])

        buttons.append(
            [btn("➕ Добавить желание", "addwish")]
        )

        buttons.append(
            [
                share_button(
                    "🎁 Вот мой список желаний!",
                    link,
                )
            ]
        )

    buttons.append(
        [btn("🏠 Главное меню", "home")]
    )

    await screen(event, text, kb(*buttons))


# ============================================================
# 11. ДНИ РОЖДЕНИЯ
# ============================================================

async def birthdays_menu(event, page=0):

    uid = event.from_user.id

    total = val(
        "SELECT COUNT(*) FROM birthdays WHERE owner=?",
        (uid,),
    )

    page = max(
        0,
        min(page, max(0, (total - 1) // 8)),
    )

    items = rows(
        """SELECT * FROM birthdays
           WHERE owner=?
           ORDER BY month,day
           LIMIT 8 OFFSET ?""",
        (uid, page * 8),
    )

    text = (
        "🎂 <b>Дни рождения</b>\n\n"
        "Я напомню тебе о важных датах "
        "за 7 дней, за день и в сам праздник.\n\n"
    )

    buttons = []

    for item in items:

        name = item["name"]

        text += (
            f"🎉 {item['day']:02d}."
            f"{item['month']:02d} — "
            f"{esc(name)}\n"
        )

        buttons.append(
            [
                btn(
                    f"🗑 {name[:30]}",
                    f"delbirth:{item['id']}",
                )
            ]
        )

    nav = []

    if page:

        nav.append(
            btn("⬅️", f"birthpage:{page-1}")
        )

    if (page + 1) * 8 < total:

        nav.append(
            btn("➡️", f"birthpage:{page+1}")
        )

    if nav:
        buttons.append(nav)

    buttons.append(
        [btn("➕ Добавить день рождения", "addbirth")]
    )

    buttons.append(
        [btn("🏠 Главное меню", "home")]
    )

    await screen(
        event,
        text,
        kb(*buttons),
    )


# ============================================================
# 12. АДМИНИСТРАТОР
# ============================================================

def statistics():

    total = val("SELECT COUNT(*) FROM users")

    active = val(
        "SELECT COUNT(*) FROM users WHERE seen>=?",
        (day_start(),),
    )

    new = val(
        "SELECT COUNT(*) FROM users WHERE created>=?",
        (day_start(),),
    )

    premium = val(
        "SELECT COUNT(*) FROM users WHERE premium_until>?",
        (ts(),),
    )

    referrals = val(
        """SELECT COUNT(*) FROM users
           WHERE referrer IS NOT NULL AND activated=1"""
    )

    quizzes = val("SELECT COUNT(*) FROM quizzes")

    results = val("SELECT COUNT(*) FROM results")

    wishes = val("SELECT COUNT(*) FROM wishes")

    return (
        "👑 <b>ДАРИМВМЕСТЕ 4.0</b>\n\n"
        "📊 <b>Статистика проекта</b>\n\n"
        f"👥 Пользователей: <b>{total}</b>\n"
        f"🆕 Новых сегодня: <b>{new}</b>\n"
        f"🔥 Активных сегодня: <b>{active}</b>\n"
        f"🚀 Активных приглашённых: <b>{referrals}</b>\n\n"
        f"💎 Активный Premium: <b>{premium}</b>\n"
        f"🎯 Создано тестов: <b>{quizzes}</b>\n"
        f"🏆 Пройдено тестов: <b>{results}</b>\n"
        f"💌 Пожеланий: <b>{wishes}</b>\n\n"
        "💳 <b>ЮMoney</b>\n"
        f"Статус: {esc(YM_STATUS)}\n\n"
        "Premium в этой версии бонусный.\n"
        "Платные подписки не подключены."
    )


def admin_keyboard():

    return kb(

        [btn("📊 Обновить статистику", "admin")],

        [btn("💳 Кошелёк ЮMoney", "wallet")],

        [btn("💎 Выдать Premium", "givepremium")],

        [btn("🔍 Найти пользователя", "finduser")],

        [
            btn("🚫 Заблокировать", "ban"),
            btn("✅ Разблокировать", "unban"),
        ],

        [btn("💾 Резервная копия", "backup")],

        [btn("🖥 Состояние сервера", "server")],

        [btn("🎨 Проверить стикеры", "testmedia")],

        [btn("🏠 Главное меню", "home")],
    )


def server_statistics():

    ram = psutil.virtual_memory()

    disk = shutil.disk_usage(BASE)

    proc = psutil.Process()

    uptime = timedelta(
        seconds=ts() - STARTED_AT
    )

    return (
        "🖥 <b>Состояние сервера</b>\n\n"
        f"⚙️ CPU: {psutil.cpu_percent()}%\n"
        f"🧠 RAM сервера: {ram.percent}%\n"
        f"🤖 RAM процесса: "
        f"{proc.memory_info().rss / 1024**2:.1f} МБ\n"
        f"💾 Свободно: {disk.free / 1024**3:.2f} ГБ\n"
        f"📦 SQLite: {DB_PATH.stat().st_size / 1024**2:.2f} МБ\n"
        f"⏱ Время работы: {uptime}\n\n"
        f"🎨 Графических файлов: "
        f"{len(list(ASSETS.iterdir()))}"
    )


# ============================================================
# 13. РЕЗЕРВНОЕ КОПИРОВАНИЕ
# ============================================================

def create_backup():

    if shutil.disk_usage(BASE).free < 200 * 1024**2:
        raise RuntimeError("Недостаточно свободного места")

    name = now().strftime(
        "backup_%Y-%m-%d_%H-%M-%S"
    )

    path = BACKUPS / f"{name}.db"

    source = sqlite3.connect(DB_PATH)

    destination = sqlite3.connect(path)

    try:

        source.backup(destination)

        result = destination.execute(
            "PRAGMA quick_check"
        ).fetchone()

        if not result or result[0] != "ok":
            raise RuntimeError("Ошибка проверки копии")

    finally:

        destination.close()
        source.close()

    cutoff = time.time() - BACKUP_KEEP * 86400

    for old in BACKUPS.glob("backup_*.db"):

        if old.stat().st_mtime < cutoff:
            old.unlink(missing_ok=True)

    return path


backup_lock = asyncio.Lock()


async def backup_database():

    async with backup_lock:

        return await asyncio.to_thread(
            create_backup
        )


# ============================================================
# 14. ЮMONEY — МОНИТОРИНГ ВХОДЯЩИХ ОПЕРАЦИЙ
# ============================================================

class WalletError(Exception):
    pass


async def ym_request(session, method, data=None):

    headers = {
        "Authorization": f"Bearer {YM_TOKEN}",
        "Accept": "application/json",
    }

    url = f"https://yoomoney.ru/api/{method}"

    async with session.post(
        url,
        headers=headers,
        data=data or {},
        allow_redirects=False,
    ) as response:

        if response.status != 200:

            raise WalletError(
                f"HTTP {response.status}"
            )

        result = await response.json(
            content_type=None
        )

        if not isinstance(result, dict):
            raise WalletError("invalid_response")

        if result.get("error"):

            code = str(result["error"])

            if not re.fullmatch(
                r"[A-Za-z0-9_-]{1,64}",
                code,
            ):
                code = "api_error"

            raise WalletError(code)

        return result


async def check_wallet(session):

    global YM_STATUS

    info = await ym_request(
        session,
        "account-info",
    )

    if str(info.get("account", "")) != YM_WALLET:

        raise WalletError("wallet_mismatch")

    key = f"wallet_checkpoint:{YM_WALLET}"

    checkpoint = setting(key)

    initialized = setting(
        f"wallet_initialized:{YM_WALLET}"
    ) == "1"

    collected = []

    newest = None

    cursor = None

    found = False

    exhausted = False

    for _ in range(20):

        params = {
            "records": "50",
            "type": "deposition",
        }

        if cursor is not None:
            params["start_record"] = str(cursor)

        result = await ym_request(
            session,
            "operation-history",
            params,
        )

        operations = result.get("operations")

        if not isinstance(operations, list):
            raise WalletError("invalid_history")

        for operation in operations:

            operation_id = str(
                operation.get("operation_id") or ""
            )

            if not operation_id:
                continue

            if (
                operation.get("direction") != "in"
                or operation.get("status") != "success"
            ):
                continue

            if newest is None:
                newest = operation_id

            if operation_id == checkpoint:
                found = True
                break

            try:

                amount = Decimal(
                    str(operation["amount"])
                )

            except (
                InvalidOperation,
                KeyError,
                ValueError,
            ):

                raise WalletError("invalid_amount")

            if not amount.is_finite() or amount <= 0:
                raise WalletError("invalid_amount")

            collected.append(
                (
                    operation_id,
                    str(amount),
                    str(operation.get("datetime", "")),
                )
            )

        if found or not initialized:
            break

        next_cursor = result.get("next_record")

        if next_cursor is None or next_cursor == "":
            exhausted = True
            break

        if str(next_cursor) == str(cursor):
            raise WalletError("pagination_error")

        cursor = next_cursor

    if not initialized:

        # Первая проверка не выдаёт предыдущие
        # поступления за новые операции.

        sql("BEGIN IMMEDIATE")

        try:

            for operation_id, amount, operation_date in collected:

                sql(
                    """INSERT OR IGNORE INTO wallet_operations
                       (wallet,operation_id,amount,operation_date,
                        notified,created)
                       VALUES(?,?,?,?,1,?)""",
                    (
                        YM_WALLET,
                        operation_id,
                        amount,
                        operation_date,
                        ts(),
                    ),
                )

            save_setting(key, newest or "")

            save_setting(
                f"wallet_initialized:{YM_WALLET}",
                "1",
            )

            sql("COMMIT")

        except Exception:
            sql("ROLLBACK")
            raise

        YM_STATUS = "✅ Подключён"

        return

    if checkpoint and not found:

        YM_STATUS = "⚠️ Необходима ручная сверка"

        raise WalletError("checkpoint_not_found")

    if not checkpoint and not exhausted:

        raise WalletError("history_limit")

    sql("BEGIN IMMEDIATE")

    try:

        for operation_id, amount, operation_date in reversed(
            collected
        ):

            sql(
                """INSERT OR IGNORE INTO wallet_operations
                   (wallet,operation_id,amount,operation_date,
                    notified,created)
                   VALUES(?,?,?,?,0,?)""",
                (
                    YM_WALLET,
                    operation_id,
                    amount,
                    operation_date,
                    ts(),
                ),
            )

        if newest:
            save_setting(key, newest)

        sql("COMMIT")

    except Exception:
        sql("ROLLBACK")
        raise

    YM_STATUS = "✅ Подключён"

    pending = rows(
        """SELECT * FROM wallet_operations
           WHERE wallet=? AND notified=0
           ORDER BY created LIMIT 30""",
        (YM_WALLET,),
    )

    for payment in pending:

        delivered = await notify(
            OWNER_ID,
            "💳 <b>Входящее поступление ЮMoney</b>\n\n"
            f"💰 Сумма: <b>{esc(payment['amount'])} ₽</b>\n"
            f"📅 Дата: {esc(payment['operation_date'])}\n"
            f"🧾 Операция: "
            f"<code>{esc(payment['operation_id'])}</code>\n\n"
            "Поступление на кошелёк. "
            "Принадлежность к доходам проекта не определена.",
            force=True,
        )

        if delivered:

            sql(
                """UPDATE wallet_operations
                   SET notified=1
                   WHERE wallet=? AND operation_id=?""",
                (
                    YM_WALLET,
                    payment["operation_id"],
                ),
            )

        else:
            break


async def wallet_loop():

    global YM_STATUS

    if not YM_ENABLED:

        YM_STATUS = "Отключён в настройках"

        return

    if (
        not YM_TOKEN
        or not YM_WALLET.isdigit()
        or "ВСТАВЬ" in YM_TOKEN
    ):

        YM_STATUS = "Не заполнены настройки ЮMoney"

        return

    timeout = aiohttp.ClientTimeout(total=30)

    async with aiohttp.ClientSession(
        timeout=timeout
    ) as session:

        while True:

            try:

                await check_wallet(session)

            except WalletError as error:

                YM_STATUS = f"⚠️ {error}"

                log.warning(
                    "Ошибка ЮMoney: %s",
                    error,
                )

            except Exception as error:

                YM_STATUS = "⚠️ Ошибка соединения"

                log.warning(
                    "Сбой ЮMoney: %s",
                    type(error).__name__,
                )

            await asyncio.sleep(YM_INTERVAL)


# ============================================================
# 15. КОМАНДЫ TELEGRAM
# ============================================================

@dp.message(CommandStart())
async def start_handler(message: Message):

    if message.chat.type != "private":
        return

    uid = message.from_user.id

    parts = (message.text or "").split(maxsplit=1)

    payload = parts[1] if len(parts) > 1 else ""

    kind, _, code = payload.partition("_")

    target = None

    referrer = None

    if kind in ("a", "r", "w") and code:

        target = row(
            """SELECT * FROM users
               WHERE token=? AND blocked=0""",
            (code,),
        )

        if target:
            referrer = target["id"]

    elif kind == "q" and code:

        target = row(
            """SELECT q.* FROM quizzes q
               JOIN users u ON u.id=q.owner
               WHERE q.token=? AND u.blocked=0""",
            (code,),
        )

        if target:
            referrer = target["owner"]

    new = register(
        message.from_user,
        referrer,
    )

    user = get_user(uid)

    if user["blocked"]:

        await message.answer("Доступ ограничен.")

        return

    clear_state(uid)

    if new:

        await media(uid, "welcome")

    if target and kind == "a":

        await anonymous_target(
            message,
            target["id"],
        )

        return

    if target and kind == "w":

        await wishlist_menu(
            message,
            target["id"],
        )

        return

    if target and kind == "q":

        if target["owner"] == uid:

            await main_menu(message)

            return

        await start_quiz(
            message,
            target["kind"],
            target["id"],
        )

        return

    await main_menu(message)


@dp.message(Command("menu", "cancel"))
async def menu_handler(message: Message):

    if message.chat.type != "private":
        return

    register(message.from_user)

    if get_user(message.from_user.id)["blocked"]:
        return

    await main_menu(message)


@dp.message(Command("admin"))
async def admin_handler(message: Message):

    if message.chat.type != "private":
        return

    if message.from_user.id != OWNER_ID:
        return

    register(message.from_user)

    clear_state(OWNER_ID)

    await message.answer(
        statistics(),
        reply_markup=admin_keyboard(),
    )


@dp.message(Command("id"))
async def id_handler(message: Message):

    if message.chat.type != "private":
        return

    await message.answer(
        "🆔 Твой Telegram ID:\n"
        f"<code>{message.from_user.id}</code>"
    )


# ============================================================
# 16. ОБРАБОТЧИК КНОПОК
# ============================================================

@dp.callback_query()
async def callback_handler(c: CallbackQuery):

    if not c.message or c.message.chat.type != "private":

        await c.answer()

        return

    uid = c.from_user.id

    register(c.from_user)

    user = get_user(uid)

    if user["blocked"]:

        await c.answer(
            "Доступ ограничен",
            show_alert=True,
        )

        return

    current_time = time.monotonic()

    if current_time - callback_times.get(uid, 0) < 0.25:

        await c.answer()

        return

    callback_times[uid] = current_time

    data = c.data or ""

    parts = data.split(":")

    action = parts[0]

    admin_actions = {
        "admin",
        "wallet",
        "givepremium",
        "finduser",
        "ban",
        "unban",
        "backup",
        "server",
        "testmedia",
    }

    if action in admin_actions and uid != OWNER_ID:

        await c.answer(
            "Недостаточно прав",
            show_alert=True,
        )

        return

    await c.answer()

    try:

        if action == "home":

            await main_menu(c)

        elif action == "premium":

            await premium_menu(c)

        elif action == "invite":

            await invite_menu(c)

        elif action == "profile":

            registered = datetime.fromtimestamp(
                user["created"],
                TZ,
            ).strftime("%d.%m.%Y")

            completed = val(
                "SELECT COUNT(*) FROM results WHERE uid=?",
                (uid,),
            )

            received = val(
                "SELECT COUNT(*) FROM wishes WHERE receiver=?",
                (uid,),
            )

            status = (
                "👑 Premium"
                if is_premium(uid)
                else "🌈 Бесплатный"
            )

            await screen(
                c,
                "👤 <b>Мой профиль</b>\n\n"
                f"💜 {esc(user['name'])}\n"
                f"🆔 <code>{uid}</code>\n"
                f"📅 С нами с {registered}\n\n"
                f"💎 Статус: {status}\n"
                f"🏆 Уровень: {level(user['xp'])}\n"
                f"⭐ Опыт: {user['xp']} XP\n"
                f"🎯 Пройдено тестов: {completed}\n"
                f"💌 Получено пожеланий: {received}",
                home(),
            )

        elif action == "rewards":

            count = val(
                "SELECT COUNT(*) FROM rewards WHERE uid=?",
                (uid,),
            )

            text = (
                "🏆 <b>Твои достижения</b>\n\n"
                f"⭐ Всего опыта: {user['xp']} XP\n"
                f"🎁 Начислений наград: {count}\n\n"
            )

            for required, name in LEVELS:

                mark = (
                    "✅"
                    if user["xp"] >= required
                    else "🔒"
                )

                text += (
                    f"{mark} {name} — {required} XP\n"
                )

            await screen(c, text, home())

        elif action == "daily":

            received = reward(
                uid,
                f"daily:{today()}",
                15,
            )

            if received:

                await screen(
                    c,
                    "🎉 <b>Ежедневный бонус!</b>\n\n"
                    "⭐ Ты получил 15 XP.\n\n"
                    "Возвращайся завтра!",
                    home(),
                )

                await media(
                    uid,
                    "confetti",
                    animation=True,
                )

            else:

                await screen(
                    c,
                    "🌙 Сегодня ты уже получил бонус.\n\n"
                    "Приходи завтра!",
                    home(),
                )

        elif action == "anonymous":

            await anonymous_menu(c)

        elif action == "inbox":

            items = rows(
                """SELECT * FROM wishes
                   WHERE receiver=?
                   ORDER BY id DESC LIMIT 15""",
                (uid,),
            )

            text = "📬 <b>Мои послания</b>\n\n"

            if not items:

                text += "Пока посланий нет."

            for item in items:

                text += (
                    f"{MESSAGES[item['kind']]}\n\n"
                )

            await screen(c, text, home())

        elif action == "wish":

            receiver = int(parts[1])

            index = int(parts[2])

            target = get_user(receiver)

            if (
                not target
                or target["blocked"]
                or not target["anonymous_enabled"]
                or receiver == uid
                or not 0 <= index < len(MESSAGES)
            ):

                await screen(
                    c,
                    "Пожелание недоступно.",
                    home(),
                )

                return

            sent_count = val(
                """SELECT COUNT(*) FROM wishes
                   WHERE sender=? AND day=?""",
                (uid, today()),
            )

            limit = 30 if is_premium(uid) else 5

            if sent_count >= limit:

                await screen(
                    c,
                    "🌙 Лимит пожеланий на сегодня исчерпан.",
                    home(),
                )

                return

            inserted = sql(
                """INSERT OR IGNORE INTO wishes
                   (sender,receiver,kind,day,created)
                   VALUES(?,?,?,?,?)""",
                (
                    uid,
                    receiver,
                    index,
                    today(),
                    ts(),
                ),
            )

            if not inserted.rowcount:

                await screen(
                    c,
                    "💌 Сегодня ты уже отправлял "
                    "пожелание этому человеку.",
                    home(),
                )

                return

            reward(uid, "first_message", 20)

            await activate(uid)

            delivered = await notify(
                receiver,
                "💌 <b>Новое тайное послание!</b>\n\n"
                f"{MESSAGES[index]}",
                home(),
            )

            if delivered:
                await media(receiver, "letter")

            await screen(
                c,
                "💜 Пожелание сохранено в почте получателя!",
                home(),
            )

        elif action == "quiz":

            kind = parts[1]

            if kind not in ("love", "friend"):
                return

            title = (
                "💞 Совместимость"
                if kind == "love"
                else "🎯 Кто меня знает лучше?"
            )

            await screen(
                c,
                f"<b>{title}</b>\n\n"
                "Ответь на 10 вопросов, затем "
                "отправь ссылку своим друзьям.\n\n"
                "Результаты рассчитываются "
                "по совпадениям ответов.\n\n"
                "Имя и результат участника будут "
                "доступны автору теста.",
                kb(
                    [btn("🚀 Создать тест", f"begin:{kind}")],
                    [btn("📊 Мои тесты", "myquizzes")],
                    [btn("🏠 Главное меню", "home")],
                ),
            )

        elif action == "begin":

            await start_quiz(c, parts[1])

        elif action == "answer":

            state, quiz_data = get_state(uid)

            if state != "quiz":
                return

            session_id = parts[1]

            position = int(parts[2])

            selected = int(parts[3])

            if (
                quiz_data["session"] != session_id
                or len(quiz_data["answers"]) != position
                or not 0 <= selected <= 3
            ):
                return

            quiz_data["answers"].append(selected)

            if len(quiz_data["answers"]) >= len(QUESTIONS):

                await finish_quiz(c, quiz_data)

            else:

                set_state(uid, "quiz", quiz_data)

                await ask_question(c, quiz_data)

        elif action == "myquizzes":

            tests = rows(
                """SELECT * FROM quizzes
                   WHERE owner=?
                   ORDER BY id DESC LIMIT 10""",
                (uid,),
            )

            buttons = []

            for test in tests:

                icon = (
                    "💞"
                    if test["kind"] == "love"
                    else "🎯"
                )

                buttons.append(
                    [
                        btn(
                            f"{icon} Тест №{test['id']}",
                            f"top:{test['id']}",
                        )
                    ]
                )

            buttons.append(
                [btn("🏠 Главное меню", "home")]
            )

            await screen(
                c,
                "📊 <b>Последние созданные тесты</b>",
                kb(*buttons),
            )

        elif action == "top":

            quiz_id = int(parts[1])

            quiz = row(
                """SELECT * FROM quizzes
                   WHERE id=? AND owner=?""",
                (quiz_id, uid),
            )

            if not quiz:
                return

            results = rows(
                """SELECT r.score,u.name
                   FROM results r
                   JOIN users u ON u.id=r.uid
                   WHERE r.quiz=?
                   ORDER BY r.score DESC,r.created
                   LIMIT 15""",
                (quiz_id,),
            )

            text = "🏆 <b>Таблица результатов</b>\n\n"

            if not results:
                text += "Пока никто не прошёл тест."

            for i, result in enumerate(results, 1):

                text += (
                    f"{i}. {esc(result['name'][:35])} — "
                    f"<b>{result['score']}%</b>\n"
                )

            link = deep("q_" + quiz["token"])

            await screen(
                c,
                text,
                kb(
                    [
                        share_button(
                            "🎯 Пройди мой тест!",
                            link,
                        )
                    ],
                    [btn("🏠 Главное меню", "home")],
                ),
            )

        elif action == "games":

            buttons = [

                [btn("🤔 Правда", "game:truth")],

                [btn("🎭 Действие", "game:action")],

                [btn("💎 Особые задания", "game:premium")],

                [btn("🏠 Главное меню", "home")],
            ]

            await screen(
                c,
                "🎲 <b>Игры для друзей</b>\n\n"
                "Выберите задание и играйте вместе!",
                kb(*buttons),
            )

        elif action == "game":

            game = parts[1]

            if game == "premium":

                if not is_premium(uid):

                    await premium_menu(c)

                    return

                collection = PREMIUM_TASKS

            elif game == "truth":

                collection = TRUTHS

            elif game == "action":

                collection = ACTIONS

            else:
                return

            task = secrets.choice(collection)

            reward(uid, "first_game", 10)

            await screen(
                c,
                "🎲 <b>Твоё задание</b>\n\n"
                f"✨ {esc(task)}",
                kb(
                    [btn("🔄 Следующее", f"game:{game}")],
                    [btn("🎮 Другие игры", "games")],
                    [btn("🏠 Главное меню", "home")],
                ),
            )

        elif action == "wishlist":

            await wishlist_menu(c)

        elif action == "list":

            await wishlist_menu(
                c,
                int(parts[1]),
                int(parts[2]),
            )

        elif action == "addwish":

            set_state(uid, "addwish")

            await screen(
                c,
                "🎁 Напиши название желаемого подарка.\n\n"
                "Например: Беспроводные наушники.",
                cancel(),
            )

        elif action == "delwish":

            sql(
                "DELETE FROM wishlist WHERE id=? AND owner=?",
                (int(parts[1]), uid),
            )

            await wishlist_menu(c)

        elif action in ("book", "unbook"):

            item_id = int(parts[1])

            item = row(
                "SELECT * FROM wishlist WHERE id=?",
                (item_id,),
            )

            if not item:

                await screen(c, "Желание удалено.", home())

                return

            if action == "book":

                sql(
                    """UPDATE wishlist SET booked=?
                       WHERE id=?
                       AND owner!=?
                       AND booked IS NULL""",
                    (uid, item_id, uid),
                )

            else:

                sql(
                    """UPDATE wishlist SET booked=NULL
                       WHERE id=? AND booked=?""",
                    (item_id, uid),
                )

            await wishlist_menu(
                c,
                item["owner"],
            )

        elif action == "birthdays":

            await birthdays_menu(c)

        elif action == "birthpage":

            await birthdays_menu(
                c,
                int(parts[1]),
            )

        elif action == "addbirth":

            set_state(uid, "addbirth")

            await screen(
                c,
                "🎂 Напиши дату и имя через пробел.\n\n"
                "Например:\n"
                "<code>14.08 Александр</code>",
                cancel(),
            )

        elif action == "delbirth":

            sql(
                """DELETE FROM birthdays
                   WHERE id=? AND owner=?""",
                (int(parts[1]), uid),
            )

            await birthdays_menu(c)

        elif action in ("settings", "toggle"):

            allowed = {
                "stickers": "🎁 Стикеры",
                "animations": "✨ Анимации",
                "notifications": "🔔 Уведомления",
                "anonymous_enabled": "💌 Послания",
            }

            if action == "toggle":

                field = parts[1]

                if field not in allowed:
                    return

                sql(
                    f"""UPDATE users
                        SET {field}=1-{field}
                        WHERE id=?""",
                    (uid,),
                )

            user = get_user(uid)

            buttons = []

            for field, title in allowed.items():

                mark = "✅" if user[field] else "❌"

                buttons.append(
                    [
                        btn(
                            f"{title}: {mark}",
                            f"toggle:{field}",
                        )
                    ]
                )

            buttons.append(
                [btn("🏠 Главное меню", "home")]
            )

            await screen(
                c,
                "⚙️ <b>Настройки</b>\n\n"
                "Нажми на параметр, чтобы изменить его.",
                kb(*buttons),
            )

        elif action == "help":

            text = (
                "💬 <b>Помощь</b>\n\n"
                "💌 Создай ссылку для пожеланий.\n"
                "🎯 Создай тест и отправь друзьям.\n"
                "🎁 Добавляй свои желания.\n"
                "🎂 Сохраняй важные даты.\n"
                "💎 Получай бонусный Premium.\n\n"
                "Команды:\n"
                "/start — запуск\n"
                "/menu — главное меню\n"
                "/cancel — отмена\n"
                "/id — твой ID\n\n"
                "Бот хранит Telegram ID, имя, игровые "
                "результаты и добавленные данные. "
                "Не добавляй чувствительную информацию."
            )

            buttons = []

            if re.fullmatch(r"[A-Za-z0-9_]{5,32}", SUPPORT):

                buttons.append(
                    [
                        url_btn(
                            "💬 Написать в поддержку",
                            f"https://t.me/{SUPPORT}",
                        )
                    ]
                )

            buttons.append(
                [btn("🏠 Главное меню", "home")]
            )

            await screen(c, text, kb(*buttons))

        elif action == "admin":

            clear_state(uid)

            await screen(
                c,
                statistics(),
                admin_keyboard(),
            )

        elif action == "wallet":

            operations = rows(
                """SELECT * FROM wallet_operations
                   WHERE wallet=?
                   ORDER BY operation_date DESC LIMIT 10""",
                (YM_WALLET,),
            )

            masked = (
                "****" + YM_WALLET[-4:]
                if YM_WALLET
                else "Не задан"
            )

            text = (
                "💳 <b>ЮMoney</b>\n\n"
                f"👛 Кошелёк: {esc(masked)}\n"
                f"📡 Статус: {esc(YM_STATUS)}\n\n"
                "📋 Последние сохранённые поступления:\n\n"
            )

            for payment in operations:

                text += (
                    f"💰 {esc(payment['amount'])} ₽\n"
                    f"📅 {esc(payment['operation_date'])}\n\n"
                )

            text += (
                "Это поступления на кошелёк, "
                "а не подтверждённая прибыль бота."
            )

            await screen(
                c,
                text,
                kb(
                    [btn("🔄 Обновить", "wallet")],
                    [btn("👑 Админ-панель", "admin")],
                ),
            )

        elif action in {
            "givepremium",
            "finduser",
            "ban",
            "unban",
        }:

            set_state(uid, action)

            text = (
                "Введите Telegram ID пользователя."
            )

            if action == "givepremium":

                text = (
                    "💎 Введите ID и количество дней.\n\n"
                    "Пример:\n"
                    "<code>123456789 30</code>"
                )

            await screen(c, text, cancel())

        elif action == "server":

            await screen(
                c,
                server_statistics(),
                kb(
                    [btn("🔄 Обновить", "server")],
                    [btn("👑 Админ-панель", "admin")],
                ),
            )

        elif action == "backup":

            await screen(
                c,
                "💾 Создаю резервную копию...",
            )

            path = await backup_database()

            await bot.send_document(
                uid,
                FSInputFile(path),
                caption="💾 Резервная копия SQLite",
            )

            await screen(
                c,
                "✅ Резервная копия создана.",
                admin_keyboard(),
            )

        elif action == "testmedia":

            await screen(
                c,
                "🎨 Проверка оформления.",
                admin_keyboard(),
            )

            for name in ("welcome", "love", "premium"):

                await media(uid, name)

                await asyncio.sleep(0.8)

            await media(
                uid,
                "confetti",
                animation=True,
            )

    except (ValueError, IndexError, KeyError):

        await screen(
            c,
            "Эта кнопка устарела.",
            home(),
        )

    except Exception as error:

        log.error(
            "Ошибка обработчика: %s",
            type(error).__name__,
        )

        await notify(
            uid,
            "⚠️ Не удалось выполнить действие. "
            "Попробуй открыть /menu.",
            force=True,
        )


# ============================================================
# 17. ОБРАБОТКА ТЕКСТОВОГО ВВОДА
# ============================================================

@dp.message(F.text)
async def text_handler(message: Message):

    if message.chat.type != "private":
        return

    uid = message.from_user.id

    register(message.from_user)

    user = get_user(uid)

    if user["blocked"]:
        return

    text = message.text.strip()

    state, data = get_state(uid)

    if state == "addwish":

        if not 2 <= len(text) <= 80:

            await message.answer(
                "Название должно содержать от 2 до 80 символов."
            )

            return

        limit = 200 if is_premium(uid) else 10

        count = val(
            "SELECT COUNT(*) FROM wishlist WHERE owner=?",
            (uid,),
        )

        if count >= limit:

            clear_state(uid)

            await message.answer(
                "🎁 Лимит желаний достигнут.",
                reply_markup=home(),
            )

            return

        sql(
            """INSERT INTO wishlist
               (owner,title,created)
               VALUES(?,?,?)""",
            (
                uid,
                " ".join(text.split()),
                ts(),
            ),
        )

        clear_state(uid)

        reward(uid, "first_wish", 20)

        await wishlist_menu(message)

        return

    if state == "addbirth":

        try:

            date_text, name = text.split(maxsplit=1)

            if not 1 <= len(name) <= 50:
                raise ValueError

            date = datetime.strptime(
                date_text + ".2000",
                "%d.%m.%Y",
            )

        except ValueError:

            await message.answer(
                "Правильный формат:\n"
                "<code>14.08 Александр</code>"
            )

            return

        limit = 200 if is_premium(uid) else 10

        count = val(
            "SELECT COUNT(*) FROM birthdays WHERE owner=?",
            (uid,),
        )

        if count >= limit:

            clear_state(uid)

            await message.answer(
                "🎂 Лимит дней рождения достигнут.",
                reply_markup=home(),
            )

            return

        sql(
            """INSERT INTO birthdays
               (owner,name,month,day)
               VALUES(?,?,?,?)""",
            (
                uid,
                " ".join(name.split()),
                date.month,
                date.day,
            ),
        )

        clear_state(uid)

        reward(uid, "first_birthday", 15)

        await birthdays_menu(message)

        return

    if state == "quiz":

        await message.answer(
            "👇 Используй кнопки под вопросом.\n"
            "Для отмены нажми /cancel."
        )

        return

    if uid == OWNER_ID and state in {
        "givepremium",
        "finduser",
        "ban",
        "unban",
    }:

        try:

            parts = text.split()

            target_id = int(parts[0])

            if not 0 < target_id < 2**63:
                raise ValueError

            target = get_user(target_id)

            if not target:

                await message.answer(
                    "Пользователь не найден."
                )

                return

            if state == "givepremium":

                if len(parts) != 2:
                    raise ValueError

                days = int(parts[1])

                if not 1 <= days <= 365:
                    raise ValueError

                sql("BEGIN IMMEDIATE")

                try:

                    grant_premium(
                        target_id,
                        days,
                        "admin",
                    )

                    sql("COMMIT")

                except Exception:

                    sql("ROLLBACK")

                    raise

                result = (
                    f"💎 Premium выдан на {days} дн."
                )

                await notify(
                    target_id,
                    "🎉 <b>Поздравляем!</b>\n\n"
                    f"Тебе подарили Premium на {days} дн.",
                    home(),
                )

            elif state == "finduser":

                result = (
                    "👤 <b>Пользователь</b>\n\n"
                    f"🆔 {target_id}\n"
                    f"Имя: {esc(target['name'])}\n"
                    f"Опыт: {target['xp']}\n"
                    f"Premium: "
                    f"{'Да' if is_premium(target_id) else 'Нет'}\n"
                    f"Блокировка: "
                    f"{'Да' if target['blocked'] else 'Нет'}"
                )

            else:

                if target_id == OWNER_ID:

                    await message.answer(
                        "Нельзя заблокировать владельца."
                    )

                    return

                blocked = 1 if state == "ban" else 0

                sql(
                    "UPDATE users SET blocked=? WHERE id=?",
                    (blocked, target_id),
                )

                result = (
                    "🚫 Пользователь заблокирован."
                    if blocked
                    else "✅ Пользователь разблокирован."
                )

            clear_state(uid)

            await message.answer(
                result,
                reply_markup=admin_keyboard(),
            )

        except (ValueError, IndexError):

            await message.answer(
                "Некорректный формат данных."
            )

        return

    await main_menu(message)


# ============================================================
# 18. АВТОМАТИЧЕСКИЕ НАПОМИНАНИЯ
# ============================================================

async def birthday_reminders():

    current = now()

    if current.hour < 10:
        return

    for offset in (0, 1, 7):

        target = current.date() + timedelta(days=offset)

        dates = [
            (target.month, target.day)
        ]

        if (
            target.month == 2
            and target.day == 28
            and not calendar.isleap(target.year)
        ):

            dates.append((2, 29))

        for month, day in dates:

            birthdays = rows(
                """SELECT b.* FROM birthdays b
                   JOIN users u ON u.id=b.owner
                   WHERE b.month=? AND b.day=?
                   AND u.notifications=1
                   AND u.blocked=0""",
                (month, day),
            )

            for birthday in birthdays:

                key = (
                    f"birthday:{birthday['id']}:"
                    f"{target.isoformat()}:{offset}"
                )

                if row(
                    "SELECT 1 FROM notices WHERE key=?",
                    (key,),
                ):
                    continue

                when = {
                    0: "Сегодня",
                    1: "Завтра",
                    7: "Через неделю",
                }[offset]

                delivered = await notify(
                    birthday["owner"],
                    "🎂 <b>Напоминание!</b>\n\n"
                    f"{when} день рождения:\n"
                    f"💜 <b>{esc(birthday['name'])}</b>\n\n"
                    "Не забудь поздравить!",
                    home(),
                )

                if delivered:

                    sql(
                        """INSERT OR IGNORE INTO notices
                           (key,created) VALUES(?,?)""",
                        (key, ts()),
                    )

                    if offset == 0:

                        await media(
                            birthday["owner"],
                            "birthday",
                        )

                await asyncio.sleep(0.08)


# ============================================================
# 19. АВТОПИЛОТ
# ============================================================

async def automation_loop():

    while True:

        try:

            current = now()

            day = today()

            if (
                current.hour >= REPORT_HOUR
                and setting("last_report") != day
            ):

                delivered = await notify(
                    OWNER_ID,
                    "🌙 <b>Ежедневный отчёт</b>\n\n"
                    + statistics()
                    + "\n\n"
                    + server_statistics(),
                    force=True,
                )

                if delivered:

                    save_setting(
                        "last_report",
                        day,
                    )

            if (
                current.hour >= BACKUP_HOUR
                and setting("last_backup") != day
            ):

                await backup_database()

                save_setting(
                    "last_backup",
                    day,
                )

            if (
                ts() - int(setting("last_reminders", "0"))
                >= 1800
            ):

                await birthday_reminders()

                save_setting(
                    "last_reminders",
                    ts(),
                )

            if setting("last_cleanup") != day:

                sql(
                    "DELETE FROM states WHERE updated<?",
                    (ts() - 86400,),
                )

                sql(
                    "DELETE FROM notices WHERE created<?",
                    (ts() - 90 * 86400,),
                )

                sql(
                    """DELETE FROM rewards
                       WHERE code LIKE 'daily:%'
                       AND created<?""",
                    (ts() - 90 * 86400,),
                )

                sql("PRAGMA optimize")

                save_setting(
                    "last_cleanup",
                    day,
                )

            expired_callbacks = [

                uid for uid, moment in callback_times.items()

                if time.monotonic() - moment > 600
            ]

            for uid in expired_callbacks:

                callback_times.pop(uid, None)

            disk = shutil.disk_usage(BASE)

            last_warning = int(
                setting("disk_warning", "0")
            )

            if (
                disk.free < 700 * 1024**2
                and ts() - last_warning > 21600
            ):

                await notify(
                    OWNER_ID,
                    "⚠️ <b>Заканчивается место на диске!</b>\n\n"
                    f"Осталось: {disk.free / 1024**2:.0f} МБ",
                    force=True,
                )

                save_setting(
                    "disk_warning",
                    ts(),
                )

        except Exception as error:

            log.error(
                "Ошибка автопилота: %s",
                type(error).__name__,
            )

        await asyncio.sleep(60)


# ============================================================
# 20. ЗАПУСК БОТА
# ============================================================

async def configure_bot():

    await bot.set_my_commands(
        [
            BotCommand(
                command="start",
                description="💜 Запустить ДаримВместе",
            ),
            BotCommand(
                command="menu",
                description="🏠 Главное меню",
            ),
            BotCommand(
                command="cancel",
                description="❌ Отменить действие",
            ),
            BotCommand(
                command="id",
                description="🆔 Мой Telegram ID",
            ),
        ]
    )

    await bot.set_my_short_description(
        short_description=(
            "💜 Тесты дружбы, совместимость, "
            "тайные послания и подарки!"
        )
    )

    await bot.set_my_description(
        description=(
            "💜 Добро пожаловать в ДаримВместе!\n\n"
            "💌 Получай тайные пожелания\n"
            "💞 Проверяй совместимость\n"
            "🎯 Узнай, кто знает тебя лучше всех\n"
            "🎲 Играй вместе с друзьями\n"
            "🎁 Создавай списки желаний\n"
            "🎂 Не забывай о днях рождения\n"
            "🏆 Получай достижения\n\n"
            "✨ Приглашай друзей и создавай эмоции!\n\n"
            "👇 Нажимай «Запустить»!"
        )
    )


async def main():

    global BOT_USERNAME

    log.info("Запуск ДаримВместе 4.0")

    tasks = []

    try:

        me = await bot.get_me()

        BOT_USERNAME = me.username

        log.info(
            "Бот подключён: @%s",
            BOT_USERNAME,
        )

        try:

            await asyncio.to_thread(
                generate_assets
            )

        except Exception as error:

            log.error(
                "Ошибка генерации графики: %s",
                type(error).__name__,
            )

        if setting(f"configured:{BOT_USERNAME}") != "4.0":

            try:

                await configure_bot()

                save_setting(
                    f"configured:{BOT_USERNAME}",
                    "4.0",
                )

            except TelegramAPIError:

                log.warning(
                    "Не удалось обновить описание бота"
                )

        await bot.delete_webhook(
            drop_pending_updates=False
        )

        tasks.append(
            asyncio.create_task(
                automation_loop()
            )
        )

        tasks.append(
            asyncio.create_task(
                wallet_loop()
            )
        )

        if get_user(OWNER_ID):

            await notify(
                OWNER_ID,
                "💜 <b>ДаримВместе 4.0 запущен!</b>\n\n"
                "✅ Telegram подключён\n"
                "✅ SQLite подключена\n"
                "✅ Автопилот запущен\n"
                f"🎨 Графических файлов: "
                f"{len(list(ASSETS.iterdir()))}\n\n"
                "👑 Панель владельца: /admin",
                force=True,
            )

        log.info("ДаримВместе готов принимать пользователей")

        await dp.start_polling(
            bot,
            allowed_updates=dp.resolve_used_update_types(),
            close_bot_session=False,
        )

    finally:

        for task in tasks:
            task.cancel()

        if tasks:

            await asyncio.gather(
                *tasks,
                return_exceptions=True,
            )

        await bot.session.close()

        db.close()

        log.info("Бот остановлен")


if __name__ == "__main__":

    try:

        asyncio.run(main())

    except KeyboardInterrupt:

        print("Бот остановлен владельцем.")
