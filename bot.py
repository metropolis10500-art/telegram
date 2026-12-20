# ============================================================
# 💜 ДАРИМВМЕСТЕ 4.1
# Python 3.11+ | aiogram 3 | SQLite
# Без psutil и python-dotenv
# ============================================================

import asyncio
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

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.parse import urlencode

import aiohttp

from aiogram import Bot, Dispatcher, F
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramAPIError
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
# 1. НЕОБЯЗАТЕЛЬНАЯ ГРАФИКА
# ============================================================

try:
    from PIL import Image, ImageDraw
    PIL_AVAILABLE = True
except (ImportError, OSError):
    PIL_AVAILABLE = False


# ============================================================
# 2. ЧТЕНИЕ НАСТРОЕК
# ============================================================

BASE = Path(__file__).resolve().parent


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

        if key:
            os.environ.setdefault(key, value)


load_env()


def env_bool(key, default=False):

    return os.getenv(
        key, str(default)
    ).lower().strip() in (
        "true", "yes", "1", "on"
    )


def env_int(key, default):

    try:
        return int(os.getenv(key, str(default)))
    except ValueError:
        return default


BOT_TOKEN = os.getenv(
    "BOT_TOKEN", ""
).strip()

OWNER_ID = env_int("OWNER_ID", 0)

BOT_NAME = os.getenv(
    "BOT_NAME", "ДаримВместе"
).strip()

SUPPORT = os.getenv(
    "SUPPORT_USERNAME", ""
).strip().lstrip("@")

DB_PATH = BASE / os.getenv(
    "DB_PATH", "darim_v4.db"
)

YM_ENABLED = env_bool(
    "YOOMONEY_ENABLED", False
)

YM_WALLET = os.getenv(
    "YOOMONEY_WALLET", ""
).strip()

YM_TOKEN = os.getenv(
    "YOOMONEY_TOKEN", ""
).strip()

YM_INTERVAL = max(
    60, env_int("YOOMONEY_INTERVAL", 120)
)

STICKERS = env_bool(
    "STICKERS_ENABLED", True
)

ANIMATIONS = env_bool(
    "ANIMATIONS_ENABLED", True
)

REPORT_HOUR = min(
    23, max(0, env_int("DAILY_REPORT_HOUR", 21))
)

BACKUP_HOUR = min(
    23, max(0, env_int("BACKUP_HOUR", 4))
)

BACKUP_KEEP = max(
    1, env_int("BACKUP_KEEP_DAYS", 3)
)

# Московское время UTC+3.
# Дополнительная библиотека tzdata не нужна.

TZ = timezone(timedelta(hours=3))

ASSETS = BASE / "assets"
BACKUPS = BASE / "backups"

ASSETS.mkdir(parents=True, exist_ok=True)
BACKUPS.mkdir(parents=True, exist_ok=True)
DB_PATH.parent.mkdir(parents=True, exist_ok=True)

if not BOT_TOKEN or ":" not in BOT_TOKEN:

    raise SystemExit(
        "ОШИБКА: заполни BOT_TOKEN в файле .env"
    )

if OWNER_ID <= 0:

    raise SystemExit(
        "ОШИБКА: заполни OWNER_ID в файле .env"
    )


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
)

log = logging.getLogger("DarimVmeste")

bot = Bot(
    token=BOT_TOKEN,
    default=DefaultBotProperties(
        parse_mode=ParseMode.HTML
    ),
)

dp = Dispatcher()

USERNAME = ""
STARTED = int(time.time())

YM_STATUS = "Ожидание проверки"

LAST_CLICK = {}


# ============================================================
# 3. SQLITE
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

CREATE INDEX IF NOT EXISTS idx_quiz_owner
ON quizzes(owner,created);

CREATE INDEX IF NOT EXISTS idx_birthday_date
ON birthdays(month,day);

CREATE INDEX IF NOT EXISTS idx_wishes_sender
ON wishes(sender,created);

CREATE INDEX IF NOT EXISTS idx_wishes_receiver
ON wishes(receiver,created);

CREATE INDEX IF NOT EXISTS idx_list_owner
ON wishlist(owner);

""")


def sql(query, args=()):
    return db.execute(query, args)


def row(query, args=()):
    return sql(query, args).fetchone()


def rows(query, args=()):
    return sql(query, args).fetchall()


def val(query, args=(), default=0):

    result = row(query, args)

    if result is None or result[0] is None:
        return default

    return result[0]


@contextmanager
def transaction():

    sql("BEGIN IMMEDIATE")

    try:
        yield
        sql("COMMIT")

    except BaseException:
        sql("ROLLBACK")
        raise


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


def new_token():
    return secrets.token_urlsafe(15)


def user(uid):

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


def save(key, value):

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


def clear_state(uid):

    sql(
        "DELETE FROM states WHERE uid=?",
        (uid,),
    )


def get_state(uid):

    result = row(
        "SELECT * FROM states WHERE uid=?",
        (uid,),
    )

    if not result:
        return None, {}

    if result["updated"] < ts() - 86400:

        clear_state(uid)

        return None, {}

    return result["state"], json.loads(result["data"])


def premium(uid):

    return val(
        "SELECT premium_until FROM users WHERE id=?",
        (uid,),
    ) > ts()


def reward(uid, code, amount):

    result = sql(
        """INSERT OR IGNORE INTO rewards
           (uid,code,created)
           VALUES(?,?,?)""",
        (uid, code, ts()),
    )

    if result.rowcount:

        sql(
            "UPDATE users SET xp=xp+? WHERE id=?",
            (amount, uid),
        )

        return True

    return False


def give_premium(uid, days, source):

    if not 1 <= days <= 365:
        return False

    if not user(uid):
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


# ============================================================
# 4. ОРИГИНАЛЬНЫЕ СТИКЕРЫ ДАРИКА
# ============================================================

MOODS = (
    "welcome",
    "happy",
    "love",
    "premium",
    "sad",
    "winner",
    "letter",
    "birthday",
    "cool",
    "sleep",
)


def heart(draw, x, y, size, color):

    s = size

    draw.ellipse(
        (x-s, y-s, x, y),
        fill=color,
    )

    draw.ellipse(
        (x, y-s, x+s, y),
        fill=color,
    )

    draw.polygon(
        [
            (x-s, y-s//2),
            (x+s, y-s//2),
            (x, y+s),
        ],
        fill=color,
    )


def star(draw, x, y, radius, color):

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


def darik(mood):

    image = Image.new(
        "RGBA",
        (512, 512),
        (0, 0, 0, 0),
    )

    d = ImageDraw.Draw(image)

    purple = "#9654F5"
    dark = "#35155E"
    gold = "#FFD74B"
    pink = "#FF79AB"

    d.ellipse(
        (95, 430, 420, 475),
        fill=(45, 15, 75, 55),
    )

    # Ножки.

    for x in (170, 320):

        d.rounded_rectangle(
            (x-25, 390, x+32, 453),
            radius=24,
            fill=purple,
            outline=dark,
            width=7,
        )

    # Ручки.

    d.line(
        [(130, 310), (75, 275), (50, 220)],
        fill=dark,
        width=22,
    )

    d.line(
        [(380, 310), (440, 280), (460, 235)],
        fill=dark,
        width=22,
    )

    for x, y in ((50, 220), (460, 235)):

        d.ellipse(
            (x-29, y-29, x+29, y+29),
            fill="white",
            outline=dark,
            width=7,
        )

    # Основная коробка.

    d.rounded_rectangle(
        (100, 165, 412, 430),
        radius=45,
        fill=purple,
        outline=dark,
        width=9,
    )

    d.rounded_rectangle(
        (115, 187, 390, 250),
        radius=20,
        fill="#BC93FF",
    )

    d.rectangle(
        (232, 175, 280, 424),
        fill=gold,
    )

    # Крышка.

    d.rounded_rectangle(
        (75, 135, 437, 225),
        radius=30,
        fill="#AB72FF",
        outline=dark,
        width=9,
    )

    d.rectangle(
        (232, 140, 280, 220),
        fill=gold,
    )

    # Бантик.

    for box in (
        (125, 58, 265, 155),
        (247, 58, 387, 155),
    ):

        d.ellipse(
            box,
            fill=gold,
            outline=dark,
            width=8,
        )

    d.ellipse(
        (215, 87, 297, 165),
        fill="#FFAF31",
        outline=dark,
        width=7,
    )

    # Глазки.

    for x in (190, 322):

        if mood == "love":

            heart(
                d, x, 285, 30, "#FF286B"
            )

        elif mood == "sleep":

            d.arc(
                (x-25, 265, x+25, 300),
                0, 180,
                fill=dark,
                width=8,
            )

        elif mood == "cool":

            d.rounded_rectangle(
                (x-44, 252, x+44, 306),
                radius=15,
                fill="#281D44",
            )

        else:

            d.ellipse(
                (x-23, 250, x+23, 309),
                fill=dark,
            )

            d.ellipse(
                (x-13, 257, x+2, 273),
                fill="white",
            )

    if mood == "cool":

        d.line(
            (230, 270, 282, 270),
            fill=dark,
            width=10,
        )

    # Щёчки.

    for x in (155, 357):

        d.ellipse(
            (x-25, 315, x+25, 340),
            fill=pink,
        )

    # Улыбка.

    if mood == "sad":

        d.arc(
            (215, 340, 297, 385),
            180, 360,
            fill=dark,
            width=9,
        )

        d.ellipse(
            (341, 290, 358, 322),
            fill="#66D5FF",
        )

    elif mood == "happy":

        d.ellipse(
            (215, 320, 297, 385),
            fill=dark,
        )

        d.ellipse(
            (230, 352, 282, 380),
            fill=pink,
        )

    else:

        d.arc(
            (215, 310, 297, 368),
            5, 175,
            fill=dark,
            width=9,
        )

    if mood in ("premium", "winner"):

        d.polygon(
            [
                (145, 100),
                (132, 20),
                (210, 60),
                (256, 8),
                (302, 60),
                (380, 20),
                (367, 100),
            ],
            fill="#FFE563",
            outline=dark,
            width=5,
        )

        d.ellipse(
            (238, 45, 274, 81),
            fill="#FF5791",
        )

    if mood == "letter":

        d.rounded_rectangle(
            (300, 342, 472, 450),
            radius=15,
            fill="white",
            outline=dark,
            width=6,
        )

        d.line(
            [(304, 350), (386, 404), (468, 350)],
            fill=purple,
            width=7,
        )

        heart(
            d, 386, 397, 20, "#FF3977"
        )

    if mood == "birthday":

        d.polygon(
            [(165, 105), (256, 8), (347, 105)],
            fill="#5FD7FF",
            outline=dark,
            width=5,
        )

        d.ellipse(
            (238, 1, 274, 35),
            fill=pink,
        )

    if mood == "love":

        heart(d, 60, 110, 28, "#FF5D92")
        heart(d, 452, 100, 28, "#FF5D92")

    elif mood != "sad":

        star(d, 60, 110, 28, gold)
        star(d, 452, 105, 28, gold)

    return image


def generate_gif(name):

    frames = []

    rng = random.Random(42)

    colors = [
        "#FFD447",
        "#FF6098",
        "#A978FF",
        "#56D9F3",
        "#74E4B3",
    ]

    particles = [
        (
            rng.randrange(12, 308),
            rng.randrange(320),
            rng.randrange(6, 14),
            rng.choice(colors),
        )
        for _ in range(22)
    ]

    mood = {
        "confetti": "happy",
        "hearts": "love",
        "sparkles": "premium",
    }[name]

    character = darik(mood).resize(
        (220, 220),
        Image.Resampling.LANCZOS,
    )

    for frame in range(16):

        image = Image.new(
            "RGBA",
            (320, 320),
            "#F4EBFF",
        )

        shift = int(
            math.sin(frame * math.pi / 8) * 10
        )

        image.alpha_composite(
            character,
            (50, 50 + shift),
        )

        d = ImageDraw.Draw(image)

        for x, y, size, color in particles:

            if name == "hearts":

                position = (y - frame * 20) % 320

                heart(
                    d, x, position, size, color
                )

            elif name == "sparkles":

                radius = max(
                    3,
                    int(size * (
                        0.7 + 0.3 * math.sin(
                            frame * math.pi / 4 + y
                        )
                    )),
                )

                star(
                    d, x, y, radius, color
                )

            else:

                position = (y + frame * 20) % 320

                d.rounded_rectangle(
                    (x, position, x+7, position+13),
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

    frames[0].save(
        ASSETS / f"{name}.gif",
        save_all=True,
        append_images=frames[1:],
        duration=90,
        loop=0,
        optimize=True,
    )


def generate_graphics():

    if not PIL_AVAILABLE:

        log.warning(
            "Pillow отсутствует. Режим без графики."
        )

        return

    if STICKERS:

        for mood in MOODS:

            file = ASSETS / f"{mood}.webp"

            if file.exists() and file.stat().st_size:
                continue

            try:

                darik(mood).save(
                    file,
                    format="WEBP",
                    quality=92,
                )

            except Exception as error:

                log.warning(
                    "Не создан стикер %s: %s",
                    mood,
                    type(error).__name__,
                )

    if ANIMATIONS:

        for name in (
            "confetti",
            "hearts",
            "sparkles",
        ):

            file = ASSETS / f"{name}.gif"

            if file.exists() and file.stat().st_size:
                continue

            try:

                generate_gif(name)

            except Exception as error:

                log.warning(
                    "Не создана анимация %s: %s",
                    name,
                    type(error).__name__,
                )

    log.info("Подготовка графики завершена")


# ============================================================
# 5. TELEGRAM И КНОПКИ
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


def kb(*buttons):

    return InlineKeyboardMarkup(
        inline_keyboard=list(buttons)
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

    return (
        f"https://t.me/{USERNAME}?start={payload}"
    )


def share(text, link):

    return url_btn(
        "📤 Поделиться с друзьями",
        "https://t.me/share/url?" + urlencode(
            {"url": link, "text": text}
        ),
    )


async def notify(uid, text, markup=None, force=False):

    person = user(uid)

    if person and person["blocked"]:
        return False

    if (
        person
        and not person["notifications"]
        and not force
    ):
        return False

    try:

        await bot.send_message(
            uid,
            text,
            reply_markup=markup,
        )

        return True

    except TelegramAPIError:

        return False


async def media(uid, name, animation=False):

    person = user(uid)

    if not person:
        return

    if animation:

        if not ANIMATIONS or not person["animations"]:
            return

        suffix = "gif"

    else:

        if not STICKERS or not person["stickers"]:
            return

        suffix = "webp"

    file = ASSETS / f"{name}.{suffix}"

    if not file.exists():
        return

    cache_key = f"media41:{USERNAME}:{name}:{suffix}"

    cached = setting(cache_key)

    for _ in range(2):

        try:

            source = cached or FSInputFile(file)

            if animation:

                sent = await bot.send_animation(
                    uid,
                    animation=source,
                )

                if sent.animation:

                    save(
                        cache_key,
                        sent.animation.file_id,
                    )

            else:

                sent = await bot.send_sticker(
                    uid,
                    sticker=source,
                )

                if sent.sticker:

                    save(
                        cache_key,
                        sent.sticker.file_id,
                    )

            return

        except TelegramAPIError:

            if cached:

                cached = ""
                save(cache_key, "")

            else:

                return


async def screen(event, text, markup=None):

    if isinstance(event, CallbackQuery):

        try:

            await event.message.edit_text(
                text,
                reply_markup=markup,
            )

            return

        except TelegramAPIError as error:

            if "message is not modified" in str(error):
                return

    await bot.send_message(
        event.from_user.id,
        text,
        reply_markup=markup,
    )


# ============================================================
# 6. РЕГИСТРАЦИЯ
# ============================================================

def register(person, referrer=None):

    uid = person.id

    existing = user(uid)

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

    if referrer and not user(referrer):
        referrer = None

    sql(
        """INSERT INTO users
           (id,name,username,token,referrer,created,seen)
           VALUES(?,?,?,?,?,?,?)""",
        (
            uid,
            person.full_name[:100],
            person.username,
            new_token(),
            referrer,
            ts(),
            ts(),
        ),
    )

    return True


REF_REWARDS = {
    3: 1,
    10: 3,
    25: 7,
    50: 14,
    100: 30,
}


async def activate(uid):

    person = user(uid)

    if not person or person["activated"]:
        return

    ref = person["referrer"]

    days_received = 0

    with transaction():

        sql(
            "UPDATE users SET activated=1 WHERE id=?",
            (uid,),
        )

        reward(uid, "activation", 20)

        if ref:

            reward(ref, f"friend:{uid}", 50)

            count = val(
                """SELECT COUNT(*) FROM users
                   WHERE referrer=? AND activated=1""",
                (ref,),
            )

            for required, days in REF_REWARDS.items():

                if count >= required:

                    if reward(
                        ref,
                        f"refbonus:{required}",
                        0,
                    ):

                        give_premium(
                            ref, days, "referral"
                        )

                        days_received += days

    if ref:

        text = (
            "🎉 <b>Новый активный друг!</b>\n\n"
            "⭐ Тебе начислено 50 XP."
        )

        if days_received:

            text += (
                f"\n💎 Premium: +{days_received} дн."
            )

        await notify(ref, text, home())


# ============================================================
# 7. ГЛАВНОЕ МЕНЮ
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

    title = LEVELS[0][1]

    for required, name in LEVELS:

        if xp >= required:
            title = name

    return title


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

    person = user(uid)

    friends = val(
        """SELECT COUNT(*) FROM users
           WHERE referrer=? AND activated=1""",
        (uid,),
    )

    status = (
        "👑 Premium"
        if premium(uid)
        else "🌈 Бесплатный"
    )

    text = (
        f"💜 <b>{esc(BOT_NAME)}</b>\n\n"
        f"Привет, <b>{esc(person['name'])}</b>! 👋\n\n"
        "✨ Сегодня прекрасный день, чтобы "
        "подарить кому-нибудь улыбку!\n\n"
        "💌 Получай тайные послания.\n"
        "💞 Проверяй совместимость.\n"
        "🎯 Узнавай настоящих друзей.\n"
        "🎁 Создавай маленькие чудеса.\n\n"
        "━━━━━━━━━━━━━━━━\n\n"
        f"💎 Статус: <b>{status}</b>\n"
        f"🏆 Уровень: {level(person['xp'])}\n"
        f"⭐ Опыт: <b>{person['xp']} XP</b>\n"
        f"👥 Друзей: <b>{friends}</b>\n\n"
        "━━━━━━━━━━━━━━━━\n\n"
        "👇 <b>Что будем делать сегодня?</b>"
    )

    await screen(
        event,
        text,
        main_keyboard(uid),
    )


# ============================================================
# 8. ПОЖЕЛАНИЯ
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


async def anonymous_target(event, receiver):

    target = user(receiver)

    if (
        not target
        or receiver == event.from_user.id
        or not target["anonymous_enabled"]
        or target["blocked"]
    ):

        await screen(
            event,
            "💌 Сейчас отправить пожелание нельзя.",
            home(),
        )

        return

    buttons = [

        [btn(text, f"wish:{receiver}:{index}")]

        for index, text in enumerate(MESSAGES)
    ]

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
# 9. ВОПРОСЫ ТЕСТОВ
# ============================================================

QUESTIONS = [

    (
        "🎁 Любимый подарок?",
        ["💰 Деньги", "📱 Техника", "🌹 Цветы", "✈️ Поездка"],
    ),

    (
        "🌍 Где лучше отдыхать?",
        ["🏖 Море", "🏔 Горы", "🏠 Дома", "🌆 Город"],
    ),

    (
        "🍕 Любимая еда?",
        ["🍕 Пицца", "🍣 Суши", "🍔 Бургер", "🍰 Десерт"],
    ),

    (
        "🐾 Любимое животное?",
        ["🐱 Кошка", "🐶 Собака", "🐰 Кролик", "🦜 Попугай"],
    ),

    (
        "🎬 Любимый жанр кино?",
        ["😂 Комедия", "😱 Ужасы", "💞 Мелодрама", "🚀 Фантастика"],
    ),

    (
        "🌦 Любимое время года?",
        ["🌸 Весна", "☀️ Лето", "🍁 Осень", "❄️ Зима"],
    ),

    (
        "🎨 Любимый цвет?",
        ["💜 Фиолетовый", "❤️ Красный", "💙 Синий", "💚 Зелёный"],
    ),

    (
        "🥤 Любимый напиток?",
        ["☕ Кофе", "🍵 Чай", "🧃 Сок", "💧 Вода"],
    ),

    (
        "🎉 Как провести выходной?",
        ["🎮 Играть", "🚶 Гулять", "🎬 Кино", "😴 Спать"],
    ),

    (
        "💝 Что важнее в подарке?",
        ["💜 Внимание", "✨ Сюрприз", "💎 Ценность", "🛠 Польза"],
    ),
]


async def start_quiz(event, kind, qid=None):

    uid = event.from_user.id

    if kind not in ("love", "friend"):
        return

    if qid is None:

        count = val(
            """SELECT COUNT(*) FROM quizzes
               WHERE owner=? AND created>=?""",
            (uid, day_start()),
        )

        limit = 30 if premium(uid) else 3

        if count >= limit:

            await screen(
                event,
                "🌙 Лимит тестов на сегодня исчерпан.",
                home(),
            )

            return

    else:

        quiz = row(
            "SELECT * FROM quizzes WHERE id=?",
            (qid,),
        )

        if (
            not quiz
            or quiz["owner"] == uid
            or row(
                "SELECT 1 FROM results WHERE quiz=? AND uid=?",
                (qid, uid),
            )
        ):

            await screen(
                event,
                "✨ Тест недоступен или уже пройден.",
                home(),
            )

            return

    data = {
        "kind": kind,
        "qid": qid,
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

    progress = (
        "🟣" * index
        + "⚪" * (len(QUESTIONS) - index)
    )

    hint = (
        "Угадай ответ автора теста."
        if data["qid"] and data["kind"] == "friend"
        else "Выбери свой ответ."
    )

    buttons = [

        [
            btn(
                option,
                f"answer:{data['session']}:{index}:{number}",
            )
        ]

        for number, option in enumerate(options)
    ]

    buttons.append(
        [btn("❌ Отменить", "home")]
    )

    await screen(
        event,
        f"<b>{title}</b>\n\n"
        f"{progress}\n\n"
        f"Вопрос {index+1} из {len(QUESTIONS)}\n\n"
        f"<b>{question}</b>\n\n"
        f"{hint}\n\n"
        "Автор теста увидит имя и итоговый результат участника.",
        kb(*buttons),
    )


async def finish_quiz(event, data):

    uid = event.from_user.id

    clear_state(uid)

    answers = data["answers"]

    if not data["qid"]:

        code = new_token()

        qid = sql(
            """INSERT INTO quizzes
               (owner,kind,answers,token,created)
               VALUES(?,?,?,?,?)""",
            (
                uid,
                data["kind"],
                json.dumps(answers),
                code,
                ts(),
            ),
        ).lastrowid

        reward(uid, "first_quiz", 50)

        await activate(uid)

        link = deep("q_" + code)

        title = (
            "💞 Проверим нашу совместимость?"
            if data["kind"] == "love"
            else "🎯 Насколько хорошо ты меня знаешь?"
        )

        await screen(
            event,
            "🎉 <b>Твой тест готов!</b>\n\n"
            "Поделись ссылкой с друзьями.\n\n"
            f"<code>{esc(link)}</code>",
            kb(
                [share(title, link)],
                [btn("🏆 Результаты", f"top:{qid}")],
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

        await screen(
            event,
            "Тест не найден.",
            home(),
        )

        return

    original = json.loads(quiz["answers"])

    matches = sum(
        a == b for a, b in zip(original, answers)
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
        title = "👑 Прекрасное совпадение!"
    elif score >= 70:
        title = "💜 Отличный результат!"
    elif score >= 50:
        title = "😊 Очень неплохо!"
    else:
        title = "🌈 Вы можете узнать друг друга лучше!"

    scale = "💜" * matches + "🤍" * (10 - matches)

    text = (
        "✨ <b>Результат теста</b>\n\n"
        f"{scale}\n\n"
        f"💎 <b>{score}%</b>\n\n"
        f"{title}\n\n"
        f"Совпадений: {matches} из 10.\n\n"
        "Результат носит развлекательный характер."
    )

    if premium(uid):

        text += "\n\n💎 <b>Подробное сравнение:</b>\n"

        for index, (a, b) in enumerate(
            zip(original, answers), 1
        ):

            icon = "✅" if a == b else "❌"

            text += f"\n{icon} Вопрос №{index}"

    await screen(
        event,
        text,
        kb(
            [
                btn(
                    "🎯 Создать свой тест",
                    f"quiz:{data['kind']}",
                )
            ],
            [btn("🏠 Главное меню", "home")],
        ),
    )

    if score >= 70:

        await media(
            uid,
            "hearts" if data["kind"] == "love" else "confetti",
            True,
        )

    else:

        await media(uid, "welcome")

    await notify(
        quiz["owner"],
        "🎉 <b>Новый результат!</b>\n\n"
        f"👤 {esc(user(uid)['name'])}\n"
        f"💜 Результат: {score}%",
        kb(
            [
                btn(
                    "🏆 Результаты",
                    f"top:{quiz['id']}",
                )
            ]
        ),
    )


# ============================================================
# 10. ИГРЫ
# ============================================================

GAMES = {

    "truth": [

        "О чём ты мечтаешь больше всего?",

        "Какой подарок запомнился тебе на всю жизнь?",

        "Что всегда заставляет тебя улыбаться?",

        "Какую суперспособность ты хотел бы получить?",

        "Какой день ты хотел бы повторить?",

        "Куда ты мечтаешь отправиться?",

        "Что для тебя настоящая дружба?",

        "Какое твоё самое смешное воспоминание?",

        "Какую песню ты можешь слушать бесконечно?",

        "Чему ты хотел бы научиться?",
    ],

    "action": [

        "Изобрази любимое животное.",

        "Скажи добрый комплимент другу.",

        "Нарисуй подарок за 20 секунд.",

        "Придумай смешное название команды.",

        "Изобрази робота.",

        "Придумай короткое поздравление в стихах.",

        "Изобрази без слов любимый фильм.",

        "Расскажи смешную историю.",

        "Назови пять городов за десять секунд.",

        "Придумай необычное имя для котёнка.",
    ],

    "premium": [

        "Придумай рекламу обычной ложки.",

        "Покажи удивлённого пингвина.",

        "Изобрази встречу двух инопланетян.",

        "Придумай смешной прогноз погоды.",

        "Придумай три названия для новой планеты.",

        "Расскажи сказку, в которой главный герой — банан.",
    ],
}


# ============================================================
# 11. СПИСКИ ЖЕЛАНИЙ И ДНИ РОЖДЕНИЯ
# ============================================================

async def wishlist_menu(event, owner=None, page=0):

    uid = event.from_user.id

    owner = owner or uid

    target = user(owner)

    if not target or target["blocked"]:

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

    page = min(
        max(0, page),
        max(0, (total-1)//8),
    )

    items = rows(
        """SELECT * FROM wishlist
           WHERE owner=?
           ORDER BY id DESC LIMIT 8 OFFSET ?""",
        (owner, page * 8),
    )

    text = (
        "🎁 <b>Список желаний</b>\n\n"
        f"👤 {esc(target['name'])}\n"
        f"💝 Желаний: {total}\n\n"
    )

    buttons = []

    for item in items:

        title = item["title"]

        text += f"✨ {esc(title)}\n"

        if owner == uid:

            buttons.append(
                [
                    btn(
                        "🗑 " + title[:30],
                        f"delwish:{item['id']}",
                    )
                ]
            )

        elif item["booked"] == uid:

            buttons.append(
                [
                    btn(
                        "↩️ Отменить: " + title[:20],
                        f"unbook:{item['id']}",
                    )
                ]
            )

        elif item["booked"] is None:

            buttons.append(
                [
                    btn(
                        "🎁 Забронировать: " + title[:20],
                        f"book:{item['id']}",
                    )
                ]
            )

        else:

            text += "🔒 Уже забронировано\n"

    nav = []

    if page > 0:

        nav.append(
            btn("⬅️", f"list:{owner}:{page-1}")
        )

    if (page+1)*8 < total:

        nav.append(
            btn("➡️", f"list:{owner}:{page+1}")
        )

    if nav:
        buttons.append(nav)

    if owner == uid:

        buttons.append(
            [btn("➕ Добавить желание", "addwish")]
        )

        buttons.append(
            [
                share(
                    "🎁 Вот мой список желаний!",
                    deep("w_" + target["token"]),
                )
            ]
        )

    buttons.append(
        [btn("🏠 Главное меню", "home")]
    )

    await screen(event, text, kb(*buttons))


async def birthdays_menu(event, page=0):

    uid = event.from_user.id

    total = val(
        "SELECT COUNT(*) FROM birthdays WHERE owner=?",
        (uid,),
    )

    page = min(
        max(0, page),
        max(0, (total-1)//8),
    )

    items = rows(
        """SELECT * FROM birthdays
           WHERE owner=?
           ORDER BY month,day LIMIT 8 OFFSET ?""",
        (uid, page * 8),
    )

    text = (
        "🎂 <b>Дни рождения</b>\n\n"
        "Напоминания за 7 дней, за день "
        "и в сам праздник.\n\n"
    )

    buttons = []

    for item in items:

        text += (
            f"🎉 {item['day']:02d}.{item['month']:02d}"
            f" — {esc(item['name'])}\n"
        )

        buttons.append(
            [
                btn(
                    "🗑 " + item["name"][:30],
                    f"delbirth:{item['id']}",
                )
            ]
        )

    nav = []

    if page:

        nav.append(
            btn("⬅️", f"birthpage:{page-1}")
        )

    if (page+1)*8 < total:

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

    await screen(event, text, kb(*buttons))


# ============================================================
# 12. МОНИТОРИНГ СЕРВЕРА БЕЗ ВНЕШНИХ БИБЛИОТЕК
# ============================================================

def server_statistics():

    disk = shutil.disk_usage(BASE)

    uptime = timedelta(seconds=ts() - STARTED)

    bot_ram = "Нет данных"
    load_average = "Нет данных"
    memory_limit = "Нет данных"

    try:

        with open(
            "/proc/self/status",
            encoding="utf-8",
        ) as file:

            for line in file:

                if line.startswith("VmRSS:"):

                    amount = int(line.split()[1])

                    bot_ram = f"{amount / 1024:.1f} МБ"

                    break

    except (OSError, ValueError, IndexError):

        pass

    try:

        load = os.getloadavg()

        load_average = (
            f"{load[0]:.2f} / "
            f"{load[1]:.2f} / "
            f"{load[2]:.2f}"
        )

    except (AttributeError, OSError):

        pass

    try:

        limit_file = Path(
            "/sys/fs/cgroup/memory.max"
        )

        limit = limit_file.read_text().strip()

        if limit.isdigit():

            memory_limit = (
                f"{int(limit) / 1024**2:.0f} МБ"
            )

    except (OSError, ValueError):

        pass

    db_size = 0

    for path in (
        DB_PATH,
        Path(str(DB_PATH) + "-wal"),
        Path(str(DB_PATH) + "-shm"),
    ):

        try:
            db_size += path.stat().st_size
        except OSError:
            pass

    return (
        "🖥 <b>СОСТОЯНИЕ СЕРВЕРА</b>\n\n"
        f"⚙️ Видимых ядер: {os.cpu_count() or '—'}\n"
        f"📊 Средняя нагрузка: {load_average}\n\n"
        f"🧠 Память бота: {bot_ram}\n"
        f"📦 Лимит контейнера: {memory_limit}\n\n"
        f"💾 Свободно: {disk.free / 1024**3:.2f} ГБ\n"
        f"🗄 SQLite: {db_size / 1024**2:.2f} МБ\n"
        f"💾 Копий: {len(list(BACKUPS.glob('*.db')))}\n"
        f"🎨 Графических файлов: {len(list(ASSETS.iterdir()))}\n"
        f"⏱ Время работы: {uptime}\n\n"
        f"💳 ЮMoney: {esc(YM_STATUS)}\n\n"
        "🟢 Процесс работает"
    )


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

    premium_count = val(
        "SELECT COUNT(*) FROM users WHERE premium_until>?",
        (ts(),),
    )

    invited = val(
        """SELECT COUNT(*) FROM users
           WHERE activated=1 AND referrer IS NOT NULL"""
    )

    return (
        "👑 <b>ДАРИМВМЕСТЕ 4.1</b>\n\n"
        "📊 <b>Статистика проекта</b>\n\n"
        f"👥 Пользователей: {total}\n"
        f"🆕 Сегодня: {new}\n"
        f"🔥 Активных сегодня: {active}\n"
        f"🚀 Приглашённых: {invited}\n"
        f"💎 Бонусный Premium: {premium_count}\n\n"
        f"🎯 Тестов: {val('SELECT COUNT(*) FROM quizzes')}\n"
        f"🏆 Результатов: {val('SELECT COUNT(*) FROM results')}\n"
        f"💌 Пожеланий: {val('SELECT COUNT(*) FROM wishes')}\n"
        f"🎁 Желаний: {val('SELECT COUNT(*) FROM wishlist')}\n\n"
        f"💳 ЮMoney: {esc(YM_STATUS)}\n\n"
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

        [btn("🎨 Проверить оформление", "testmedia")],

        [btn("🏠 Главное меню", "home")],
    )


# ============================================================
# 13. РЕЗЕРВНОЕ КОПИРОВАНИЕ
# ============================================================

backup_lock = asyncio.Lock()


def build_backup():

    required = max(
        100 * 1024**2,
        DB_PATH.stat().st_size * 2,
    )

    if shutil.disk_usage(BASE).free < required:

        raise RuntimeError(
            "Недостаточно свободного места"
        )

    name = now().strftime(
        "backup_%Y-%m-%d_%H-%M-%S_%f.db"
    )

    path = BACKUPS / name

    source = sqlite3.connect(DB_PATH)

    target = sqlite3.connect(path)

    try:

        source.backup(target)

        check = target.execute(
            "PRAGMA quick_check"
        ).fetchone()

        if not check or check[0] != "ok":

            raise RuntimeError(
                "Ошибка проверки копии"
            )

    finally:

        target.close()
        source.close()

    cutoff = time.time() - BACKUP_KEEP * 86400

    for old in BACKUPS.glob("backup_*.db"):

        if old.stat().st_mtime < cutoff:

            old.unlink(missing_ok=True)

    return path


async def backup_database():

    async with backup_lock:

        return await asyncio.to_thread(
            build_backup
        )


# ============================================================
# 14. ЮMONEY — ТОЛЬКО МОНИТОРИНГ
# ============================================================

async def ym_request(session, method, data=None):

    headers = {
        "Authorization": f"Bearer {YM_TOKEN}",
        "Accept": "application/json",
    }

    async with session.post(
        f"https://yoomoney.ru/api/{method}",
        headers=headers,
        data=data or {},
        allow_redirects=False,
    ) as response:

        if response.status != 200:

            raise RuntimeError(
                f"HTTP {response.status}"
            )

        result = await response.json(
            content_type=None
        )

        if not isinstance(result, dict):

            raise RuntimeError("invalid_response")

        if result.get("error"):

            code = str(result["error"])

            if re.fullmatch(
                r"[A-Za-z0-9_-]{1,64}",
                code,
            ):

                raise RuntimeError(code)

            raise RuntimeError("api_error")

        return result


async def check_wallet(session):

    global YM_STATUS

    info = await ym_request(
        session, "account-info"
    )

    if str(info.get("account", "")) != YM_WALLET:

        raise RuntimeError("wallet_mismatch")

    key = f"wallet_checkpoint:{YM_WALLET}"

    init_key = f"wallet_initialized:{YM_WALLET}"

    checkpoint = setting(key)

    initialized = setting(init_key) == "1"

    collected = []

    newest = None
    cursor = None
    found = False
    exhausted = False

    for _ in range(20):

        params = {
            "type": "deposition",
            "records": "50",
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

            raise RuntimeError("invalid_history")

        for operation in operations:

            if (
                operation.get("status") != "success"
                or operation.get("direction") != "in"
            ):
                continue

            operation_id = str(
                operation.get("operation_id") or ""
            )

            if not operation_id:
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

                raise RuntimeError("invalid_amount")

            if not amount.is_finite() or amount <= 0:

                raise RuntimeError("invalid_amount")

            collected.append(
                (
                    operation_id,
                    str(amount),
                    str(operation.get("datetime", "")),
                )
            )

        if found:
            break

        next_cursor = result.get("next_record")

        if next_cursor is None or next_cursor == "":

            exhausted = True

            break

        if not initialized and newest:
            break

        if str(cursor) == str(next_cursor):

            raise RuntimeError("pagination_error")

        cursor = next_cursor

    if initialized and checkpoint and not found:

        raise RuntimeError("checkpoint_not_found")

    if not checkpoint and not exhausted and not newest:

        raise RuntimeError("history_limit")

    if initialized and not checkpoint and not exhausted:

        raise RuntimeError("history_limit")

    with transaction():

        for oid, amount, operation_date in reversed(
            collected
        ):

            sql(
                """INSERT OR IGNORE INTO wallet_operations
                   (wallet,operation_id,amount,operation_date,
                    notified,created)
                   VALUES(?,?,?,?,?,?)""",
                (
                    YM_WALLET,
                    oid,
                    amount,
                    operation_date,
                    0 if initialized else 1,
                    ts(),
                ),
            )

        if newest:
            save(key, newest)

        save(init_key, "1")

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
            "💳 <b>Новое поступление ЮMoney</b>\n\n"
            f"💰 Сумма: {esc(payment['amount'])} ₽\n"
            f"📅 Дата: {esc(payment['operation_date'])}\n"
            f"🧾 Операция: <code>{esc(payment['operation_id'])}</code>\n\n"
            "Принадлежность поступления к доходам "
            "проекта не определена.",
            force=True,
        )

        if not delivered:
            break

        sql(
            """UPDATE wallet_operations
               SET notified=1
               WHERE wallet=? AND operation_id=?""",
            (
                YM_WALLET,
                payment["operation_id"],
            ),
        )


async def wallet_loop():

    global YM_STATUS

    if not YM_ENABLED:

        YM_STATUS = "Отключён"

        return

    if (
        not YM_TOKEN
        or not YM_WALLET.isdigit()
        or "ВСТАВЬ" in YM_TOKEN
    ):

        YM_STATUS = "Не заполнены настройки"

        return

    timeout = aiohttp.ClientTimeout(total=30)

    async with aiohttp.ClientSession(
        timeout=timeout
    ) as session:

        while True:

            try:

                await check_wallet(session)

            except RuntimeError as error:

                code = str(error)

                if re.fullmatch(
                    r"[A-Za-z0-9_ -]{1,70}",
                    code,
                ):

                    YM_STATUS = f"⚠️ {code}"

                else:

                    YM_STATUS = "⚠️ Ошибка API"

                log.warning(
                    "ЮMoney: %s", YM_STATUS
                )

            except Exception as error:

                YM_STATUS = "⚠️ Ошибка соединения"

                log.warning(
                    "ЮMoney: %s",
                    type(error).__name__,
                )

            await asyncio.sleep(YM_INTERVAL)


# ============================================================
# 15. КОМАНДЫ БОТА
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

    if kind in ("r", "a", "w") and code:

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

    if user(uid)["blocked"]:

        await message.answer(
            "Доступ ограничен."
        )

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

    if not user(message.from_user.id)["blocked"]:

        await main_menu(message)


@dp.message(Command("admin"))
async def admin_handler(message: Message):

    if (
        message.chat.type != "private"
        or message.from_user.id != OWNER_ID
    ):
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
        f"🆔 Твой ID:\n<code>{message.from_user.id}</code>"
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

    person = user(uid)

    if person["blocked"]:

        await c.answer(
            "Доступ ограничен",
            show_alert=True,
        )

        return

    moment = time.monotonic()

    if moment - LAST_CLICK.get(uid, 0) < 0.25:

        await c.answer()

        return

    LAST_CLICK[uid] = moment

    parts = (c.data or "").split(":")

    action = parts[0]

    admin_actions = {
        "admin",
        "wallet",
        "givepremium",
        "finduser",
        "ban",
        "unban",
        "server",
        "backup",
        "testmedia",
    }

    if action in admin_actions and uid != OWNER_ID:

        await c.answer(
            "Нет доступа",
            show_alert=True,
        )

        return

    try:

        await c.answer()

    except TelegramAPIError:

        pass

    try:

        if action != "answer":

            clear_state(uid)

        if action == "home":

            await main_menu(c)

        elif action == "premium":

            if premium(uid):

                end = datetime.fromtimestamp(
                    person["premium_until"],
                    TZ,
                ).strftime("%d.%m.%Y %H:%M")

                status = f"👑 Активен до {end}"

            else:

                status = "🌈 Не активирован"

            await screen(
                c,
                "💎 <b>ДаримВместе Premium</b>\n\n"
                "💌 До 30 пожеланий в день.\n"
                "🎯 До 30 новых тестов в день.\n"
                "💞 Подробное сравнение ответов.\n"
                "🎁 До 200 желаний.\n"
                "🎂 До 200 дней рождения.\n"
                "👑 Премиальный статус.\n"
                "🎲 Дополнительные задания.\n\n"
                f"Статус: <b>{status}</b>\n\n"
                "🎉 Получай Premium за приглашения!",
                kb(
                    [btn("🚀 Пригласить друзей", "invite")],
                    [btn("🏠 Главное меню", "home")],
                ),
            )

        elif action == "invite":

            link = deep("r_" + person["token"])

            count = val(
                """SELECT COUNT(*) FROM users
                   WHERE referrer=? AND activated=1""",
                (uid,),
            )

            await screen(
                c,
                "🚀 <b>Приглашай друзей!</b>\n\n"
                f"👥 Активных друзей: {count}\n\n"
                "⭐ Каждый активный друг — 50 XP\n"
                "💎 3 друга — 1 день Premium\n"
                "💎 10 друзей — 3 дня\n"
                "💎 25 друзей — 7 дней\n"
                "💎 50 друзей — 14 дней\n"
                "💎 100 друзей — 30 дней\n\n"
                "Каждая ступень выдаётся один раз.\n\n"
                f"<code>{esc(link)}</code>",
                kb(
                    [share("💜 Давай проверим нашу дружбу!", link)],
                    [btn("🏠 Главное меню", "home")],
                ),
            )

        elif action == "profile":

            registered = datetime.fromtimestamp(
                person["created"],
                TZ,
            ).strftime("%d.%m.%Y")

            status = (
                "👑 Premium"
                if premium(uid)
                else "🌈 Бесплатный"
            )

            await screen(
                c,
                "👤 <b>Мой профиль</b>\n\n"
                f"💜 {esc(person['name'])}\n"
                f"🆔 <code>{uid}</code>\n"
                f"📅 С нами с {registered}\n"
                f"💎 Статус: {status}\n"
                f"🏆 {level(person['xp'])}\n"
                f"⭐ Опыт: {person['xp']} XP",
                home(),
            )

        elif action == "rewards":

            text = (
                "🏆 <b>Достижения</b>\n\n"
                f"⭐ Твой опыт: {person['xp']} XP\n\n"
            )

            for required, title in LEVELS:

                mark = (
                    "✅"
                    if person["xp"] >= required
                    else "🔒"
                )

                text += (
                    f"{mark} {title} — {required} XP\n"
                )

            await screen(c, text, home())

        elif action == "daily":

            with transaction():

                received = reward(
                    uid,
                    f"daily:{today()}",
                    15,
                )

            if received:

                await screen(
                    c,
                    "🎉 <b>Ежедневный бонус!</b>\n\n"
                    "⭐ Тебе начислено 15 XP.\n\n"
                    "Возвращайся завтра!",
                    home(),
                )

                await media(
                    uid, "confetti", True
                )

            else:

                await screen(
                    c,
                    "🌙 Сегодня ты уже получил бонус.",
                    home(),
                )

        elif action == "anonymous":

            link = deep("a_" + person["token"])

            count = val(
                """SELECT COUNT(*) FROM wishes
                   WHERE receiver=?""",
                (uid,),
            )

            await screen(
                c,
                "💌 <b>Тайные послания</b>\n\n"
                "Поделись ссылкой с друзьями!\n\n"
                f"📬 Получено: {count}\n\n"
                f"<code>{esc(link)}</code>\n\n"
                "Получатель не видит отправителя. "
                "Бот хранит его ID для ограничения спама.",
                kb(
                    [share("💌 Отправь мне пожелание!", link)],
                    [btn("📬 Мои послания", "inbox")],
                    [btn("🏠 Главное меню", "home")],
                ),
            )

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

                if 0 <= item["kind"] < len(MESSAGES):

                    text += MESSAGES[item["kind"]] + "\n\n"

            await screen(c, text, home())

        elif action == "wish":

            receiver = int(parts[1])
            index = int(parts[2])

            target = user(receiver)

            if (
                not target
                or receiver == uid
                or target["blocked"]
                or not target["anonymous_enabled"]
                or not 0 <= index < len(MESSAGES)
            ):

                await screen(
                    c,
                    "Пожелание недоступно.",
                    home(),
                )

                return

            count = val(
                """SELECT COUNT(*) FROM wishes
                   WHERE sender=? AND day=?""",
                (uid, today()),
            )

            limit = 30 if premium(uid) else 5

            if count >= limit:

                await screen(
                    c,
                    "Лимит пожеланий на сегодня исчерпан.",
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
                    "Сегодня ты уже отправлял "
                    "этому человеку пожелание.",
                    home(),
                )

                return

            reward(uid, "first_message", 20)

            await activate(uid)

            delivered = await notify(
                receiver,
                "💌 <b>Тайное послание!</b>\n\n"
                + MESSAGES[index],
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

            if kind not in ("friend", "love"):
                return

            title = (
                "💞 Совместимость"
                if kind == "love"
                else "🎯 Проверка дружбы"
            )

            await screen(
                c,
                f"<b>{title}</b>\n\n"
                "Ответь на 10 вопросов и отправь "
                "ссылку друзьям!",
                kb(
                    [btn("🚀 Создать тест", f"begin:{kind}")],
                    [btn("📊 Мои тесты", "myquizzes")],
                    [btn("🏠 Главное меню", "home")],
                ),
            )

        elif action == "begin":

            await start_quiz(c, parts[1])

        elif action == "answer":

            state, data = get_state(uid)

            if state != "quiz":

                await screen(
                    c,
                    "Сеанс теста завершён.",
                    home(),
                )

                return

            index = int(parts[2])
            selected = int(parts[3])

            if (
                data["session"] != parts[1]
                or len(data["answers"]) != index
                or not 0 <= selected <= 3
            ):

                return

            data["answers"].append(selected)

            if len(data["answers"]) == len(QUESTIONS):

                await finish_quiz(c, data)

            else:

                set_state(uid, "quiz", data)

                await ask_question(c, data)

        elif action == "myquizzes":

            items = rows(
                """SELECT * FROM quizzes
                   WHERE owner=?
                   ORDER BY id DESC LIMIT 10""",
                (uid,),
            )

            buttons = []

            for item in items:

                icon = (
                    "💞"
                    if item["kind"] == "love"
                    else "🎯"
                )

                buttons.append(
                    [
                        btn(
                            f"{icon} Тест №{item['id']}",
                            f"top:{item['id']}",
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

            qid = int(parts[1])

            quiz = row(
                """SELECT * FROM quizzes
                   WHERE id=? AND owner=?""",
                (qid, uid),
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
                (qid,),
            )

            text = "🏆 <b>Таблица результатов</b>\n\n"

            if not results:
                text += "Тест пока никто не прошёл."

            for i, result in enumerate(results, 1):

                text += (
                    f"{i}. {esc(result['name'][:35])} "
                    f"— {result['score']}%\n"
                )

            await screen(
                c,
                text,
                kb(
                    [
                        share(
                            "🎯 Пройди мой тест!",
                            deep("q_" + quiz["token"]),
                        )
                    ],
                    [btn("🏠 Главное меню", "home")],
                ),
            )

        elif action == "games":

            await screen(
                c,
                "🎲 <b>Игры для друзей</b>\n\n"
                "Выберите задание и играйте вместе!",
                kb(
                    [btn("🤔 Правда", "game:truth")],
                    [btn("🎭 Действие", "game:action")],
                    [btn("💎 Особые задания", "game:premium")],
                    [btn("🏠 Главное меню", "home")],
                ),
            )

        elif action == "game":

            kind = parts[1]

            if kind not in GAMES:
                return

            if kind == "premium" and not premium(uid):

                await screen(
                    c,
                    "💎 Эти задания доступны с Premium.",
                    kb(
                        [btn("💎 Получить Premium", "premium")],
                        [btn("🏠 Главное меню", "home")],
                    ),
                )

                return

            task = secrets.choice(GAMES[kind])

            reward(uid, "first_game", 10)

            await screen(
                c,
                "🎲 <b>Твоё задание</b>\n\n"
                f"✨ {esc(task)}",
                kb(
                    [btn("🔄 Следующее", f"game:{kind}")],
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
                "🎁 Напиши название желаемого подарка.",
                cancel(),
            )

        elif action == "delwish":

            sql(
                """DELETE FROM wishlist
                   WHERE id=? AND owner=?""",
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
                    """UPDATE wishlist
                       SET booked=?
                       WHERE id=? AND owner!=?
                       AND booked IS NULL""",
                    (uid, item_id, uid),
                )

            else:

                sql(
                    """UPDATE wishlist
                       SET booked=NULL
                       WHERE id=? AND booked=?""",
                    (item_id, uid),
                )

            await wishlist_menu(c, item["owner"])

        elif action == "birthdays":

            await birthdays_menu(c)

        elif action == "birthpage":

            await birthdays_menu(
                c, int(parts[1])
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

            fields = {
                "stickers": "🎁 Стикеры",
                "animations": "✨ Анимации",
                "notifications": "🔔 Уведомления",
                "anonymous_enabled": "💌 Послания",
            }

            if action == "toggle":

                field = parts[1]

                if field not in fields:
                    return

                sql(
                    f"""UPDATE users
                        SET {field}=1-{field}
                        WHERE id=?""",
                    (uid,),
                )

            current_user = user(uid)

            buttons = []

            for field, title in fields.items():

                mark = (
                    "✅"
                    if current_user[field]
                    else "❌"
                )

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
                "Нажми на параметр для изменения.",
                kb(*buttons),
            )

        elif action == "help":

            buttons = []

            if re.fullmatch(
                r"[A-Za-z0-9_]{5,32}", SUPPORT
            ):

                buttons.append(
                    [
                        url_btn(
                            "💬 Поддержка",
                            f"https://t.me/{SUPPORT}",
                        )
                    ]
                )

            buttons.append(
                [btn("🏠 Главное меню", "home")]
            )

            await screen(
                c,
                "💜 <b>Помощь</b>\n\n"
                "/start — запуск\n"
                "/menu — главное меню\n"
                "/cancel — отмена\n"
                "/id — твой ID\n\n"
                "Создавай тесты, приглашай друзей "
                "и получай приятные пожелания!\n\n"
                "Бот хранит Telegram ID, имя, "
                "результаты игр и введённые данные. "
                "Не добавляй конфиденциальные сведения.",
                kb(*buttons),
            )

        elif action == "admin":

            await screen(
                c,
                statistics(),
                admin_keyboard(),
            )

        elif action == "server":

            await screen(
                c,
                server_statistics(),
                kb(
                    [btn("🔄 Обновить", "server")],
                    [btn("👑 Админ-панель", "admin")],
                ),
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
                if YM_WALLET else "Не указан"
            )

            text = (
                "💳 <b>ЮMoney</b>\n\n"
                f"👛 Кошелёк: {esc(masked)}\n"
                f"📡 Статус: {esc(YM_STATUS)}\n\n"
                "Последние сохранённые поступления:\n\n"
            )

            for payment in operations:

                text += (
                    f"💰 {esc(payment['amount'])} ₽\n"
                    f"📅 {esc(payment['operation_date'])}\n\n"
                )

            text += (
                "Это поступления на кошелёк, "
                "а не подтверждённая выручка бота."
            )

            await screen(
                c,
                text,
                kb(
                    [btn("🔄 Обновить", "wallet")],
                    [btn("👑 Админ-панель", "admin")],
                ),
            )

        elif action in (
            "givepremium",
            "finduser",
            "ban",
            "unban",
        ):

            set_state(uid, action)

            text = "Введите Telegram ID пользователя."

            if action == "givepremium":

                text = (
                    "💎 Введите ID и количество дней.\n\n"
                    "<code>123456789 30</code>"
                )

            await screen(c, text, cancel())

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

            graphics_status = (
                "✅ Pillow установлен"
                if PIL_AVAILABLE
                else "⚠️ Pillow отсутствует"
            )

            await screen(
                c,
                "🎨 <b>Проверка оформления</b>\n\n"
                f"{graphics_status}\n"
                f"Файлов: {len(list(ASSETS.iterdir()))}",
                admin_keyboard(),
            )

            for name in (
                "welcome", "love", "premium"
            ):

                await media(uid, name)

                await asyncio.sleep(0.8)

            await media(uid, "confetti", True)

    except (ValueError, IndexError, KeyError, OverflowError):

        await screen(
            c,
            "Эта кнопка устарела.",
            home(),
        )

    except Exception as error:

        log.error(
            "Ошибка кнопки %s: %s",
            action,
            type(error).__name__,
        )

        await notify(
            uid,
            "⚠️ Не удалось выполнить действие. "
            "Попробуй открыть /menu.",
            force=True,
        )


# ============================================================
# 17. ТЕКСТОВЫЙ ВВОД
# ============================================================

@dp.message(F.text)
async def text_handler(message: Message):

    if message.chat.type != "private":
        return

    uid = message.from_user.id

    register(message.from_user)

    if user(uid)["blocked"]:
        return

    text = message.text.strip()

    state, data = get_state(uid)

    if state == "addwish":

        title = " ".join(text.split())

        if not 2 <= len(title) <= 80:

            await message.answer(
                "Название должно содержать от 2 до 80 символов."
            )

            return

        count = val(
            "SELECT COUNT(*) FROM wishlist WHERE owner=?",
            (uid,),
        )

        limit = 200 if premium(uid) else 10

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
            (uid, title, ts()),
        )

        clear_state(uid)

        reward(uid, "first_wish", 20)

        await wishlist_menu(message)

        return

    if state == "addbirth":

        try:

            date_text, name = text.split(maxsplit=1)

            name = " ".join(name.split())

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

        count = val(
            "SELECT COUNT(*) FROM birthdays WHERE owner=?",
            (uid,),
        )

        limit = 200 if premium(uid) else 10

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
            (uid, name, date.month, date.day),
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

    if uid == OWNER_ID and state in (
        "givepremium",
        "finduser",
        "ban",
        "unban",
    ):

        try:

            parts = text.split()

            target_id = int(parts[0])

            if not 0 < target_id < 2**63:
                raise ValueError

            target = user(target_id)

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

                with transaction():

                    give_premium(
                        target_id,
                        days,
                        "admin",
                    )

                    clear_state(uid)

                result = (
                    f"💎 Premium выдан на {days} дн."
                )

                delivered = await notify(
                    target_id,
                    "🎉 <b>Поздравляем!</b>\n\n"
                    f"Тебе подарили Premium на {days} дн.",
                    home(),
                )

                if delivered:

                    await media(
                        target_id, "sparkles", True
                    )

            elif state == "finduser":

                status = (
                    "Да" if premium(target_id) else "Нет"
                )

                blocked = (
                    "Да" if target["blocked"] else "Нет"
                )

                result = (
                    "👤 <b>Пользователь</b>\n\n"
                    f"🆔 {target_id}\n"
                    f"Имя: {esc(target['name'])}\n"
                    f"Опыт: {target['xp']}\n"
                    f"Premium: {status}\n"
                    f"Блокировка: {blocked}"
                )

            else:

                if target_id == OWNER_ID:

                    await message.answer(
                        "Нельзя заблокировать владельца."
                    )

                    return

                blocked = int(state == "ban")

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
# 18. НАПОМИНАНИЯ О ДНЯХ РОЖДЕНИЯ
# ============================================================

async def birthday_reminders():

    current = now()

    if current.hour < 10:
        return

    for offset in (0, 1, 7):

        target = current.date() + timedelta(
            days=offset
        )

        dates = [(target.month, target.day)]

        if target.month == 2 and target.day == 28:

            try:

                datetime(target.year, 2, 29)

            except ValueError:

                dates.append((2, 29))

        for month, day in dates:

            items = rows(
                """SELECT b.* FROM birthdays b
                   JOIN users u ON u.id=b.owner
                   WHERE b.month=? AND b.day=?
                   AND u.notifications=1
                   AND u.blocked=0""",
                (month, day),
            )

            for item in items:

                key = (
                    f"birthday:{item['id']}:"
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
                    item["owner"],
                    "🎂 <b>Напоминание!</b>\n\n"
                    f"{when} день рождения:\n"
                    f"💜 <b>{esc(item['name'])}</b>\n\n"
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
                            item["owner"],
                            "birthday",
                        )

                await asyncio.sleep(0.1)


# ============================================================
# 19. АВТОПИЛОТ
# ============================================================

async def automation_loop():

    while True:

        current = now()

        day = today()

        try:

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

                    save("last_report", day)

        except Exception as error:

            log.error(
                "Ошибка отчёта: %s",
                type(error).__name__,
            )

        try:

            if (
                current.hour >= BACKUP_HOUR
                and setting("last_backup") != day
            ):

                await backup_database()

                save("last_backup", day)

                log.info(
                    "Резервная копия создана"
                )

        except Exception as error:

            log.error(
                "Ошибка резервной копии: %s",
                type(error).__name__,
            )

        try:

            last = int(
                setting("last_reminders", "0")
            )

            if ts() - last >= 1800:

                await birthday_reminders()

                save("last_reminders", ts())

        except Exception as error:

            log.error(
                "Ошибка напоминаний: %s",
                type(error).__name__,
            )

        try:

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

                save("last_cleanup", day)

            expired = [
                uid
                for uid, moment in LAST_CLICK.items()
                if time.monotonic() - moment > 600
            ]

            for uid in expired:

                LAST_CLICK.pop(uid, None)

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

                save("disk_warning", ts())

        except Exception as error:

            log.error(
                "Ошибка обслуживания: %s",
                type(error).__name__,
            )

        await asyncio.sleep(60)


# ============================================================
# 20. НАСТРОЙКА TELEGRAM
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


# ============================================================
# 21. ЗАПУСК
# ============================================================

async def main():

    global USERNAME

    tasks = []

    log.info("Запуск ДаримВместе 4.1")

    try:

        me = await bot.get_me()

        USERNAME = me.username

        log.info(
            "Telegram подключён: @%s",
            USERNAME,
        )

        log.info("SQLite подключена")

        log.info(
            "Pillow: %s",
            "установлен"
            if PIL_AVAILABLE else "отсутствует",
        )

        try:

            await asyncio.to_thread(
                generate_graphics
            )

        except Exception as error:

            log.warning(
                "Графика отключена: %s",
                type(error).__name__,
            )

        if setting(
            f"configured:{USERNAME}"
        ) != "4.1":

            try:

                await configure_bot()

                save(
                    f"configured:{USERNAME}",
                    "4.1",
                )

                log.info(
                    "Команды и описание обновлены"
                )

            except TelegramAPIError:

                log.warning(
                    "Не удалось обновить описание"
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

        if user(OWNER_ID):

            await notify(
                OWNER_ID,
                "💜 <b>ДаримВместе 4.1 запущен!</b>\n\n"
                "✅ Telegram подключён\n"
                "✅ SQLite подключена\n"
                "✅ Автопилот запущен\n"
                f"🎨 Файлов графики: {len(list(ASSETS.iterdir()))}\n\n"
                "👑 Панель владельца: /admin",
                force=True,
            )

        log.info(
            "ДаримВместе 4.1 готов принимать пользователей"
        )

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
