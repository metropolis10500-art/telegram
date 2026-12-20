# =========================================================
# 💜 ДАРИМВМЕСТЕ 5.0
# Telegram | SQLite | aiohttp | Pillow
# Python 3.11+
# =========================================================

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
    FSInputFile,
    BotCommand,
)

try:
    from PIL import Image, ImageDraw
    PIL_OK = True
except (ImportError, OSError):
    PIL_OK = False


# =========================================================
# 1. НАСТРОЙКИ
# =========================================================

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


def env_int(key, default):

    try:
        return int(os.getenv(key, str(default)))
    except ValueError:
        return default


def env_bool(key, default=False):

    return os.getenv(
        key, str(default)
    ).strip().lower() in (
        "1", "true", "on", "yes"
    )


TOKEN = os.getenv("BOT_TOKEN", "").strip()
OWNER = env_int("OWNER_ID", 0)

NAME = os.getenv(
    "BOT_NAME", "ДаримВместе"
).strip()

SUPPORT = os.getenv(
    "SUPPORT_USERNAME", ""
).strip().lstrip("@")

DB_PATH = BASE / os.getenv(
    "DB_PATH", "darim_v4.db"
)

YM_ENABLED = env_bool("YOOMONEY_ENABLED")

YM_WALLET = os.getenv(
    "YOOMONEY_WALLET", ""
).strip()

YM_TOKEN = os.getenv(
    "YOOMONEY_TOKEN", ""
).strip()

YM_INTERVAL = max(
    60, env_int("YOOMONEY_INTERVAL", 120)
)

WEB_ENABLED = env_bool("WEB_ENABLED")

PORT = env_int(
    "PORT", env_int("WEB_PORT", 8080)
)

START_CRYSTALS = max(
    0, env_int("START_CRYSTALS", 50)
)

INVITED_CRYSTALS = max(
    0, env_int("INVITED_CRYSTALS", 100)
)

REF_CRYSTALS = max(
    0, env_int("REFERRAL_CRYSTALS", 100)
)

REF_XP = max(
    0, env_int("REFERRAL_XP", 50)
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

STICKERS = env_bool("STICKERS_ENABLED", True)
ANIMATIONS = env_bool("ANIMATIONS_ENABLED", True)

TZ = timezone(timedelta(hours=3))

ASSETS = BASE / "assets"
BACKUPS = BASE / "backups"

ASSETS.mkdir(exist_ok=True, parents=True)
BACKUPS.mkdir(exist_ok=True, parents=True)
DB_PATH.parent.mkdir(exist_ok=True, parents=True)

if not TOKEN or ":" not in TOKEN:
    raise SystemExit("Заполни BOT_TOKEN")

if OWNER <= 0:
    raise SystemExit("Заполни OWNER_ID")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
)

log = logging.getLogger("DarimVmeste")

bot = Bot(
    token=TOKEN,
    default=DefaultBotProperties(
        parse_mode=ParseMode.HTML
    ),
)

dp = Dispatcher()

USERNAME = ""
STARTED = int(time.time())

YM_STATUS = "Ожидание проверки"

YM_BALANCE = None

YM_LAST_CHECK = 0

WALLET_LOCK = asyncio.Lock()
BACKUP_LOCK = asyncio.Lock()

LAST_CLICK = {}


# =========================================================
# 2. БАЗА ДАННЫХ
# =========================================================

db = sqlite3.connect(
    DB_PATH,
    timeout=15,
    isolation_level=None,
)

db.row_factory = sqlite3.Row

db.executescript("""

PRAGMA journal_mode=WAL;
PRAGMA synchronous=NORMAL;
PRAGMA busy_timeout=5000;
PRAGMA foreign_keys=ON;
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

CREATE TABLE IF NOT EXISTS crystal_transactions(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    uid INTEGER NOT NULL,
    amount INTEGER NOT NULL,
    reason TEXT NOT NULL,
    created INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS activity(
    uid INTEGER NOT NULL,
    day TEXT NOT NULL,
    kind TEXT NOT NULL,
    PRIMARY KEY(uid,day,kind)
);

CREATE TABLE IF NOT EXISTS companies(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    owner INTEGER NOT NULL,
    title TEXT NOT NULL,
    token TEXT UNIQUE NOT NULL,
    created INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS company_members(
    company INTEGER NOT NULL,
    uid INTEGER NOT NULL,
    created INTEGER NOT NULL,
    PRIMARY KEY(company,uid)
);

CREATE TABLE IF NOT EXISTS polls(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    company INTEGER NOT NULL,
    owner INTEGER NOT NULL,
    question TEXT NOT NULL,
    closed INTEGER DEFAULT 0,
    created INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS votes(
    poll INTEGER NOT NULL,
    uid INTEGER NOT NULL,
    answer INTEGER NOT NULL,
    PRIMARY KEY(poll,uid)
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

CREATE TABLE IF NOT EXISTS inventory(
    uid INTEGER NOT NULL,
    item TEXT NOT NULL,
    quantity INTEGER DEFAULT 0,
    PRIMARY KEY(uid,item)
);

CREATE TABLE IF NOT EXISTS virtual_gifts(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    sender INTEGER NOT NULL,
    receiver INTEGER NOT NULL,
    item TEXT NOT NULL,
    created INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS bonus_access(
    uid INTEGER NOT NULL,
    tier TEXT NOT NULL,
    expires INTEGER NOT NULL,
    PRIMARY KEY(uid,tier)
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

CREATE INDEX IF NOT EXISTS idx_users_ref
ON users(referrer,activated);

CREATE INDEX IF NOT EXISTS idx_users_seen
ON users(seen);

CREATE INDEX IF NOT EXISTS idx_company_member
ON company_members(uid);

CREATE INDEX IF NOT EXISTS idx_activity_uid
ON activity(uid,day);

CREATE INDEX IF NOT EXISTS idx_wish_receiver
ON wishes(receiver,created);

CREATE INDEX IF NOT EXISTS idx_gifts_receiver
ON virtual_gifts(receiver,created);

CREATE INDEX IF NOT EXISTS idx_tx_uid
ON crystal_transactions(uid,created);

""")


# Обновление существующей базы версии 4.1.

existing_columns = {
    item["name"]
    for item in db.execute(
        "PRAGMA table_info(users)"
    )
}

new_columns = {
    "crystals": "INTEGER NOT NULL DEFAULT 0",
    "streak": "INTEGER NOT NULL DEFAULT 0",
    "last_daily": "TEXT NOT NULL DEFAULT ''",
    "created_day": "TEXT NOT NULL DEFAULT ''",
}

for column, definition in new_columns.items():

    if column not in existing_columns:

        db.execute(
            f"ALTER TABLE users ADD COLUMN {column} {definition}"
        )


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


def fmt_date(timestamp):

    return datetime.fromtimestamp(
        timestamp, TZ
    ).strftime("%d.%m.%Y %H:%M")


def esc(value):
    return html.escape(str(value))


def token():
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


def state(uid, name, data=None):

    sql(
        """INSERT OR REPLACE INTO states
           (uid,state,data,updated)
           VALUES(?,?,?,?)""",
        (
            uid,
            name,
            json.dumps(data or {}, ensure_ascii=False),
            ts(),
        ),
    )


def get_state(uid):

    item = row(
        "SELECT * FROM states WHERE uid=?",
        (uid,),
    )

    if not item:
        return None, {}

    if item["updated"] < ts() - 86400:

        clear(uid)

        return None, {}

    return item["state"], json.loads(item["data"])


def clear(uid):

    sql(
        "DELETE FROM states WHERE uid=?",
        (uid,),
    )


# =========================================================
# 3. ЭКОНОМИКА
# =========================================================

TIERS = {
    "free": "🌈 Бесплатный",
    "premium": "💎 Premium",
    "vip": "👑 VIP",
    "business": "🚀 Business",
}

TIER_RANK = {
    "free": 0,
    "premium": 1,
    "vip": 2,
    "business": 3,
}

TREE_LEVELS = [
    (0, "🌱 Росток", 5),
    (1, "🌿 Молодое растение", 8),
    (3, "🪴 Деревце", 12),
    (5, "🌳 Дерево дружбы", 20),
    (10, "🌸 Цветущее дерево", 30),
    (25, "🍎 Плодовое дерево", 40),
    (50, "🌟 Золотое дерево", 50),
    (100, "💎 Кристальное дерево", 70),
    (250, "🔥 Огненное дерево", 90),
    (500, "🌈 Радужное дерево", 120),
    (1000, "👑 Легендарное дерево", 150),
]

REF_BONUSES = {
    5: ("premium", 3),
    10: ("premium", 5),
    20: ("premium", 7),
    35: ("premium", 10),
    50: ("premium", 14),
    75: ("vip", 7),
    100: ("vip", 14),
    250: ("vip", 30),
    500: ("business", 30),
    1000: ("business", 90),
}

DAILY_REWARDS = [
    10, 15, 20, 25, 30, 50, 100
]

SHOP = {
    "rose": ("🌹 Роза", 30),
    "bear": ("🧸 Мишка", 50),
    "chocolate": ("🍫 Шоколад", 75),
    "flowers": ("💐 Букет", 100),
    "gift": ("🎁 Золотой подарок", 150),
    "crown": ("👑 Корона", 300),
    "rainbow": ("🌈 Радуга", 400),
    "diamond": ("💎 Бриллиант", 750),
    "unicorn": ("🦄 Единорог", 1000),
}

TASKS = {
    "daily": ("🎁 Получить ежедневный подарок", 10),
    "game": ("🎮 Сыграть в игру", 10),
    "quiz": ("🎯 Завершить тест", 20),
    "wish": ("💌 Отправить пожелание", 15),
    "company": ("👥 Посетить компанию", 10),
}


def once(uid, code):

    result = sql(
        """INSERT OR IGNORE INTO rewards
           (uid,code,created) VALUES(?,?,?)""",
        (uid, code, ts()),
    )

    return result.rowcount == 1


def crystals(uid, amount, reason):

    result = sql(
        """UPDATE users
           SET crystals=crystals+?
           WHERE id=? AND crystals+?>=0""",
        (amount, uid, amount),
    )

    if not result.rowcount:
        return False

    sql(
        """INSERT INTO crystal_transactions
           (uid,amount,reason,created)
           VALUES(?,?,?,?)""",
        (uid, amount, reason, ts()),
    )

    return True


def xp(uid, amount):

    sql(
        "UPDATE users SET xp=xp+? WHERE id=?",
        (amount, uid),
    )


def tier(uid):

    person = user(uid)

    result = "free"

    if person and person["premium_until"] > ts():

        result = "premium"

    for item in rows(
        """SELECT tier FROM bonus_access
           WHERE uid=? AND expires>?""",
        (uid, ts()),
    ):

        name = item["tier"]

        if TIER_RANK.get(name, 0) > TIER_RANK[result]:

            result = name

    return result


def grant(uid, name, days):

    if name not in ("premium", "vip", "business"):
        return False

    if not user(uid) or not 1 <= days <= 365:
        return False

    previous = val(
        """SELECT expires FROM bonus_access
           WHERE uid=? AND tier=?""",
        (uid, name),
    )

    if name == "premium":

        previous = max(
            previous, user(uid)["premium_until"]
        )

    end = max(ts(), previous) + days * 86400

    sql(
        """INSERT INTO bonus_access(uid,tier,expires)
           VALUES(?,?,?)
           ON CONFLICT(uid,tier)
           DO UPDATE SET expires=excluded.expires""",
        (uid, name, end),
    )

    return True


def friends(uid):

    return val(
        """SELECT COUNT(*) FROM users
           WHERE referrer=? AND activated=1
           AND blocked=0""",
        (uid,),
    )


def tree(uid):

    count = friends(uid)

    result = TREE_LEVELS[0]

    for item in TREE_LEVELS:

        if count >= item[0]:
            result = item

    return result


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

    if (
        referrer == uid
        or not referrer
        or not user(referrer)
        or user(referrer)["blocked"]
    ):

        referrer = None

    with transaction():

        sql(
            """INSERT INTO users
               (id,name,username,token,referrer,
                created,seen,created_day)
               VALUES(?,?,?,?,?,?,?,?)""",
            (
                uid,
                person.full_name[:100],
                person.username,
                token(),
                referrer,
                ts(),
                ts(),
                today(),
            ),
        )

        start_amount = (
            INVITED_CRYSTALS
            if referrer else START_CRYSTALS
        )

        if once(uid, "welcome5"):

            crystals(
                uid,
                start_amount,
                "Регистрация",
            )

    return True


def activity(uid, kind):

    with transaction():

        sql(
            """INSERT OR IGNORE INTO activity
               (uid,day,kind) VALUES(?,?,?)""",
            (uid, today(), kind),
        )

        if kind in TASKS:

            if once(
                uid,
                f"task:{today()}:{kind}",
            ):

                crystals(
                    uid,
                    TASKS[kind][1],
                    TASKS[kind][0],
                )

                xp(uid, 5)

        count = val(
            """SELECT COUNT(*) FROM activity
               WHERE uid=? AND day=?
               AND kind IN (
                   'daily','game','quiz','wish','company'
               )""",
            (uid, today()),
        )

        if count == len(TASKS):

            if once(uid, f"alltasks:{today()}"):

                crystals(
                    uid, 50,
                    "Все ежедневные задания",
                )


async def activate(uid):

    person = user(uid)

    if not person or person["activated"]:
        return

    created_day = (
        person["created_day"]
        or datetime.fromtimestamp(
            person["created"], TZ
        ).date().isoformat()
    )

    if created_day >= today():
        return

    total = val(
        """SELECT COUNT(DISTINCT kind)
           FROM activity WHERE uid=?
           AND kind IN ('game','quiz','wish','company')""",
        (uid,),
    )

    if total < 2:
        return

    ref = person["referrer"]

    rewards_text = []

    with transaction():

        changed = sql(
            """UPDATE users SET activated=1
               WHERE id=? AND activated=0""",
            (uid,),
        )

        if not changed.rowcount:
            return

        if ref and user(ref) and not user(ref)["blocked"]:

            if once(ref, f"activefriend5:{uid}"):

                crystals(
                    ref,
                    REF_CRYSTALS,
                    "Активированный друг",
                )

                xp(ref, REF_XP)

            count = friends(ref)

            for required, bonus in REF_BONUSES.items():

                if count < required:
                    continue

                if once(ref, f"reflevel5:{required}"):

                    name, days = bonus

                    grant(ref, name, days)

                    rewards_text.append(
                        f"{TIERS[name]} — {days} дн."
                    )

    if ref:

        text = (
            "🎉 <b>Активирован новый друг!</b>\n\n"
            f"💎 +{REF_CRYSTALS} кристаллов\n"
            f"⭐ +{REF_XP} опыта"
        )

        if rewards_text:

            text += "\n\n" + "\n".join(rewards_text)

        await notify(ref, text, home())


# =========================================================
# 4. КНОПКИ И TELEGRAM
# =========================================================

def btn(text, data):

    return InlineKeyboardButton(
        text=text,
        callback_data=data,
    )


def link_btn(text, url):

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


def deep(payload):

    return f"https://t.me/{USERNAME}?start={payload}"


def share(text, url):

    return link_btn(
        "📤 Поделиться с друзьями",
        "https://t.me/share/url?" + urlencode(
            {"text": text, "url": url}
        ),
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
            reply_markup=markup,
        )

        return True

    except TelegramAPIError:

        return False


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


# =========================================================
# 5. СТИКЕРЫ И АНИМАЦИИ
# =========================================================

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


def darik(mood):

    image = Image.new(
        "RGBA",
        (512, 512),
        (0, 0, 0, 0),
    )

    d = ImageDraw.Draw(image)

    dark = "#36125E"
    purple = "#9858F5"
    gold = "#FFD64B"

    d.ellipse(
        (100, 430, 412, 475),
        fill=(65, 20, 100, 50),
    )

    for x in (170, 320):

        d.rounded_rectangle(
            (x-28, 395, x+32, 455),
            radius=22,
            fill=purple,
            outline=dark,
            width=7,
        )

    for points in (
        [(130, 315), (75, 275), (50, 220)],
        [(382, 315), (440, 275), (462, 220)],
    ):

        d.line(points, fill=dark, width=21)

    for x in (50, 462):

        d.ellipse(
            (x-28, 192, x+28, 248),
            fill="white",
            outline=dark,
            width=7,
        )

    d.rounded_rectangle(
        (100, 165, 412, 430),
        radius=43,
        fill=purple,
        outline=dark,
        width=9,
    )

    d.rectangle(
        (232, 180, 280, 424),
        fill=gold,
    )

    d.rounded_rectangle(
        (75, 135, 437, 226),
        radius=30,
        fill="#BA8CFF",
        outline=dark,
        width=9,
    )

    d.rectangle(
        (232, 141, 280, 220),
        fill=gold,
    )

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
        fill="#FFAD31",
        outline=dark,
        width=7,
    )

    for x in (190, 322):

        if mood == "love":

            heart(d, x, 282, 30, "#FF296C")

        else:

            d.ellipse(
                (x-23, 250, x+23, 309),
                fill=dark,
            )

            d.ellipse(
                (x-12, 257, x+3, 272),
                fill="white",
            )

    for x in (155, 357):

        d.ellipse(
            (x-24, 315, x+24, 340),
            fill="#FF7BAA",
        )

    d.arc(
        (215, 310, 297, 370),
        5, 175,
        fill=dark,
        width=9,
    )

    if mood in ("winner", "premium"):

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
            (300, 340, 470, 450),
            radius=12,
            fill="white",
            outline=dark,
            width=6,
        )

        d.line(
            [(304, 348), (385, 403), (466, 348)],
            fill=purple,
            width=6,
        )

        heart(d, 385, 400, 20, "#FF3977")

    if mood == "tree":

        d.rectangle(
            (415, 355, 440, 470),
            fill="#925635",
        )

        d.ellipse(
            (360, 245, 495, 395),
            fill="#46CD85",
            outline=dark,
            width=6,
        )

        d.ellipse(
            (380, 265, 425, 310),
            fill="#82E9AB",
        )

    if mood == "love":

        heart(d, 65, 105, 28, "#FF5D92")
        heart(d, 445, 105, 28, "#FF5D92")

    return image


def generate_assets():

    if not PIL_OK:
        return

    for mood in (
        "welcome",
        "love",
        "winner",
        "premium",
        "letter",
        "tree",
    ):

        path = ASSETS / f"v5_{mood}.webp"

        if path.exists() and path.stat().st_size:
            continue

        try:

            darik(mood).save(
                path,
                "WEBP",
                quality=90,
            )

        except Exception as error:

            log.warning(
                "Стикер: %s",
                type(error).__name__,
            )

    if not ANIMATIONS:
        return

    for kind in ("confetti", "hearts"):

        path = ASSETS / f"v5_{kind}.gif"

        if path.exists() and path.stat().st_size:
            continue

        frames = []

        character = darik(
            "love" if kind == "hearts" else "winner"
        ).resize(
            (220, 220),
            Image.Resampling.LANCZOS,
        )

        rng = random.Random(22)

        particles = [
            (
                rng.randrange(10, 310),
                rng.randrange(320),
                rng.choice(
                    [
                        "#FF649D",
                        "#FFD54B",
                        "#70D9FF",
                        "#AE77FF",
                        "#73E7AD",
                    ]
                ),
            )
            for _ in range(22)
        ]

        for i in range(16):

            image = Image.new(
                "RGBA",
                (320, 320),
                "#F5EEFF",
            )

            shift = int(
                math.sin(i * math.pi / 8) * 10
            )

            image.alpha_composite(
                character,
                (50, 50 + shift),
            )

            d = ImageDraw.Draw(image)

            for x, y, color in particles:

                pos = (y + i * 20) % 320

                if kind == "hearts":

                    heart(d, x, 320-pos, 9, color)

                else:

                    d.rounded_rectangle(
                        (x, pos, x+7, pos+13),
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
            path,
            save_all=True,
            append_images=frames[1:],
            duration=90,
            loop=0,
            optimize=True,
        )


async def media(uid, name, animation=False):

    person = user(uid)

    if not person:
        return

    if animation:

        if not ANIMATIONS or not person["animations"]:
            return

        extension = "gif"

    else:

        if not STICKERS or not person["stickers"]:
            return

        extension = "webp"

    path = ASSETS / f"v5_{name}.{extension}"

    if not path.exists():
        return

    key = f"v5_media:{USERNAME}:{name}:{extension}"

    cached = setting(key)

    for _ in range(2):

        try:

            source = cached or FSInputFile(path)

            if animation:

                result = await bot.send_animation(
                    uid, animation=source
                )

                if result.animation:

                    save(key, result.animation.file_id)

            else:

                result = await bot.send_sticker(
                    uid, sticker=source
                )

                if result.sticker:

                    save(key, result.sticker.file_id)

            return

        except TelegramAPIError:

            if not cached:
                return

            cached = ""
            save(key, "")


# =========================================================
# 6. ГЛАВНОЕ МЕНЮ
# =========================================================

def main_keyboard(uid):

    buttons = [

        [btn("🎮 Играть с друзьями", "games")],

        [btn("👥 Мои компании", "companies")],

        [btn("🎯 Кто меня знает лучше?", "quiz:friend")],

        [btn("💞 Проверить совместимость", "quiz:love")],

        [btn("💌 Тайные послания", "anonymous")],

        [
            btn("🎁 Подарки", "gifts"),
            btn("💎 Магазин", "shop"),
        ],

        [
            btn("🔥 Задания", "tasks"),
            btn("🏆 Рейтинг", "rating"),
        ],

        [btn("🎊 Ежедневный подарок", "daily")],

        [btn("🌳 Дерево дружбы", "tree")],

        [btn("🚀 Пригласить друзей", "invite")],

        [btn("👑 Клуб амбассадоров", "club")],

        [
            btn("👤 Профиль", "profile"),
            btn("⚙️ Настройки", "settings"),
        ],

        [btn("💬 Помощь", "help")],
    ]

    if uid == OWNER:

        buttons.append(
            [btn("👑 Панель владельца", "admin")]
        )

    return kb(*buttons)


async def main_menu(event):

    uid = event.from_user.id

    clear(uid)

    person = user(uid)

    count = friends(uid)

    current_tree = tree(uid)

    next_goal = next(
        (n for n, _, _ in TREE_LEVELS if n > count),
        None,
    )

    if next_goal:

        filled = min(
            10,
            int(count / next_goal * 10),
        )

        progress = (
            "🟪" * filled
            + "⬜" * (10 - filled)
        )

        goal = (
            f"До следующего уровня: "
            f"<b>{next_goal-count}</b> друзей\n"
            f"{progress}"
        )

    else:

        goal = "👑 Максимальный уровень дерева!"

    text = (
        f"💜 <b>{esc(NAME)}</b>\n\n"
        f"Привет, <b>{esc(person['name'])}</b>! 👋\n\n"
        "🌈 Играйте, общайтесь и побеждайте вместе!\n\n"
        "━━━━━━━━━━━━━━━━\n\n"
        f"👑 Статус: {TIERS[tier(uid)]}\n"
        f"⭐ Опыт: <b>{person['xp']}</b>\n"
        f"💎 Кристаллы: <b>{person['crystals']}</b>\n"
        f"🔥 Серия посещений: <b>{person['streak']}</b>\n"
        f"👥 Активных друзей: <b>{count}</b>\n"
        f"{current_tree[1]}\n\n"
        "━━━━━━━━━━━━━━━━\n\n"
        f"{goal}\n\n"
        "👇 <b>Чем займёмся сегодня?</b>"
    )

    await screen(
        event,
        text,
        main_keyboard(uid),
    )


# =========================================================
# 7. КОМПАНИИ ДРУЗЕЙ
# =========================================================

def company_member(cid, uid):

    return bool(
        row(
            """SELECT 1 FROM company_members
               WHERE company=? AND uid=?""",
            (cid, uid),
        )
    )


def company_limit(uid):

    return {
        "free": 1,
        "premium": 3,
        "vip": 10,
        "business": 50,
    }[tier(uid)]


def member_limit(uid):

    return {
        "free": 10,
        "premium": 30,
        "vip": 100,
        "business": 300,
    }[tier(uid)]


async def companies_menu(event):

    uid = event.from_user.id

    items = rows(
        """SELECT c.* FROM companies c
           JOIN company_members m
           ON c.id=m.company
           WHERE m.uid=?
           ORDER BY c.id DESC LIMIT 30""",
        (uid,),
    )

    buttons = []

    for item in items:

        icon = (
            "👑" if item["owner"] == uid else "👥"
        )

        buttons.append(
            [
                btn(
                    f"{icon} {item['title'][:35]}",
                    f"company:{item['id']}",
                )
            ]
        )

    buttons.append(
        [btn("➕ Создать компанию", "newcompany")]
    )

    buttons.append(
        [btn("🏠 Главное меню", "home")]
    )

    await screen(
        event,
        "👥 <b>Мои компании</b>\n\n"
        "Создай собственную компанию друзей, "
        "приглашай знакомых и проводи голосования!",
        kb(*buttons),
    )


async def company_card(event, cid):

    uid = event.from_user.id

    item = row(
        "SELECT * FROM companies WHERE id=?",
        (cid,),
    )

    if not item or not company_member(cid, uid):

        await screen(
            event,
            "Компания недоступна.",
            home(),
        )

        return

    count = val(
        """SELECT COUNT(*) FROM company_members
           WHERE company=?""",
        (cid,),
    )

    activity(uid, "company")

    code = item["token"]

    invite = deep(
        f"c_{code}_{user(uid)['token']}"
    )

    buttons = [

        [
            share(
                "🎉 Вступай в нашу компанию "
                + item["title"],
                invite,
            )
        ],

        [btn("👥 Участники", f"members:{cid}")],

        [btn("📊 Голосования", f"polls:{cid}")],
    ]

    if item["owner"] == uid:

        buttons.append(
            [btn("➕ Создать голосование", f"newpoll:{cid}")]
        )

        buttons.append(
            [btn("🔄 Сменить ссылку", f"rotate:{cid}")]
        )

    else:

        buttons.append(
            [btn("🚪 Покинуть компанию", f"leave:{cid}")]
        )

    buttons.append(
        [btn("⬅️ Мои компании", "companies")]
    )

    await screen(
        event,
        f"👥 <b>{esc(item['title'])}</b>\n\n"
        f"Участников: {count} из "
        f"{member_limit(item['owner'])}\n\n"
        f"🔗 Твоя ссылка:\n<code>{esc(invite)}</code>\n\n"
        "Приглашай друзей и проводите "
        "голосования вместе!",
        kb(*buttons),
    )


async def poll_card(event, pid):

    uid = event.from_user.id

    item = row(
        "SELECT * FROM polls WHERE id=?",
        (pid,),
    )

    if not item or not company_member(
        item["company"], uid
    ):

        await screen(
            event,
            "Голосование недоступно.",
            home(),
        )

        return

    yes = val(
        "SELECT COUNT(*) FROM votes WHERE poll=? AND answer=1",
        (pid,),
    )

    no = val(
        "SELECT COUNT(*) FROM votes WHERE poll=? AND answer=0",
        (pid,),
    )

    buttons = []

    if not item["closed"]:

        buttons.append(
            [
                btn("👍 Да", f"vote:{pid}:1"),
                btn("👎 Нет", f"vote:{pid}:0"),
            ]
        )

        if item["owner"] == uid:

            buttons.append(
                [btn("🏁 Завершить", f"endpoll:{pid}")]
            )

    buttons.append(
        [btn("🔄 Обновить", f"poll:{pid}")]
    )

    buttons.append(
        [
            btn(
                "⬅️ Компания",
                f"company:{item['company']}",
            )
        ]
    )

    await screen(
        event,
        "📊 <b>Голосование</b>\n\n"
        f"{esc(item['question'])}\n\n"
        f"👍 Да: {yes}\n"
        f"👎 Нет: {no}\n\n"
        f"Всего голосов: {yes+no}",
        kb(*buttons),
    )


# =========================================================
# 8. ТЕСТЫ И ИГРЫ
# =========================================================

QUESTIONS = [

    ("🎁 Любимый подарок?",
     ["💰 Деньги", "📱 Техника", "🌹 Цветы", "✈️ Поездка"]),

    ("🌍 Где лучше отдыхать?",
     ["🏖 Море", "🏔 Горы", "🏠 Дома", "🌆 Город"]),

    ("🍕 Любимая еда?",
     ["🍕 Пицца", "🍣 Суши", "🍔 Бургер", "🍰 Десерт"]),

    ("🐾 Любимое животное?",
     ["🐱 Кошка", "🐶 Собака", "🐰 Кролик", "🦜 Попугай"]),

    ("🎬 Любимое кино?",
     ["😂 Комедия", "😱 Ужасы", "💞 Мелодрама", "🚀 Фантастика"]),

    ("🌦 Время года?",
     ["🌸 Весна", "☀️ Лето", "🍁 Осень", "❄️ Зима"]),

    ("🎨 Любимый цвет?",
     ["💜 Фиолетовый", "❤️ Красный", "💙 Синий", "💚 Зелёный"]),

    ("🥤 Любимый напиток?",
     ["☕ Кофе", "🍵 Чай", "🧃 Сок", "💧 Вода"]),

    ("🎉 Идеальный выходной?",
     ["🎮 Игры", "🚶 Прогулка", "🎬 Кино", "😴 Сон"]),

    ("💝 Главное в подарке?",
     ["💜 Внимание", "✨ Сюрприз", "💎 Ценность", "🛠 Польза"]),
]

MESSAGES = [

    "💜 Ты замечательный человек!",

    "🌹 Ты заслуживаешь самого лучшего!",

    "🥰 Мне приятно с тобой общаться!",

    "✨ Пусть все твои мечты исполнятся!",

    "🤗 Отправляю тебе крепкие объятия!",

    "🌈 Желаю ярких впечатлений!",

    "🍀 Пусть удача будет рядом!",

    "💖 Спасибо, что ты есть!",

    "🎁 Желаю приятных сюрпризов!",

    "🌟 Ты делаешь этот мир лучше!",

    "🫶 Пусть рядом будут настоящие друзья!",

    "😊 Улыбайся чаще!",
]

GAMES = {

    "truth": [

        "О чём ты мечтаешь больше всего?",

        "Какой подарок запомнился тебе на всю жизнь?",

        "Какую суперспособность ты хотел бы получить?",

        "Что всегда заставляет тебя улыбаться?",

        "Какой день ты хотел бы повторить?",

        "Что для тебя означает дружба?",

        "Чему ты хотел бы научиться?",

        "Куда бы ты отправился прямо сейчас?",

        "Какое твоё самое смешное воспоминание?",

        "Какой фильм ты готов пересматривать бесконечно?",
    ],

    "action": [

        "Изобрази любимое животное.",

        "Скажи комплимент другу.",

        "Придумай смешное название команды.",

        "Покажи робота.",

        "Придумай поздравление в стихах.",

        "Нарисуй подарок за 20 секунд.",

        "Расскажи смешную историю.",

        "Назови пять городов за десять секунд.",

        "Покажи удивлённого пингвина.",

        "Изобрази без слов любимый фильм.",
    ],

    "who": [

        "Кто из вас самый весёлый?",

        "Кто чаще всего опаздывает?",

        "Кто лучше всех готовит?",

        "Кто первым отправится в путешествие?",

        "Кто мог бы стать известным блогером?",

        "Кто лучше всех хранит секреты?",

        "Кто способен рассмешить любого?",

        "Кто самый надёжный друг?",
    ],
}


async def start_quiz(event, kind, qid=None):

    uid = event.from_user.id

    if kind not in ("friend", "love"):
        return

    if qid:

        item = row(
            "SELECT * FROM quizzes WHERE id=?",
            (qid,),
        )

        if (
            not item
            or item["owner"] == uid
            or row(
                "SELECT 1 FROM results WHERE quiz=? AND uid=?",
                (qid, uid),
            )
        ):

            await screen(
                event,
                "Тест недоступен или уже пройден.",
                home(),
            )

            return

    else:

        limit = {
            "free": 3,
            "premium": 10,
            "vip": 30,
            "business": 100,
        }[tier(uid)]

        amount = val(
            """SELECT COUNT(*) FROM quizzes
               WHERE owner=? AND created>=?""",
            (uid, day_start()),
        )

        if amount >= limit:

            await screen(
                event,
                "🌙 Дневной лимит создания тестов исчерпан.",
                home(),
            )

            return

    data = {
        "kind": kind,
        "qid": qid,
        "answers": [],
        "session": secrets.token_hex(4),
    }

    state(uid, "quiz", data)

    await question(event, data)


async def question(event, data):

    index = len(data["answers"])

    text, options = QUESTIONS[index]

    title = (
        "💞 Совместимость"
        if data["kind"] == "love"
        else "🎯 Проверка дружбы"
    )

    progress = (
        "🟣" * index
        + "⚪" * (10-index)
    )

    buttons = [

        [
            btn(
                name,
                f"answer:{data['session']}:{index}:{i}",
            )
        ]

        for i, name in enumerate(options)
    ]

    buttons.append(
        [btn("❌ Отменить", "home")]
    )

    hint = (
        "Угадай ответ друга."
        if data["qid"] and data["kind"] == "friend"
        else "Выбери свой ответ."
    )

    await screen(
        event,
        f"<b>{title}</b>\n\n"
        f"{progress}\n\n"
        f"Вопрос {index+1} из 10\n\n"
        f"<b>{text}</b>\n\n"
        f"{hint}\n\n"
        "Автор увидит имя участника и результат.",
        kb(*buttons),
    )


async def finish_quiz(event, data):

    uid = event.from_user.id

    clear(uid)

    answers = data["answers"]

    if not data["qid"]:

        code = token()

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

        activity(uid, "quiz")

        link = deep("q_" + code)

        await screen(
            event,
            "🎉 <b>Твой тест готов!</b>\n\n"
            "Отправь ссылку друзьям.\n\n"
            f"<code>{esc(link)}</code>",
            kb(
                [share("🎯 Пройди мой тест!", link)],
                [btn("🏆 Результаты", f"top:{qid}")],
                [btn("🏠 Главное меню", "home")],
            ),
        )

        await media(uid, "winner")

        return

    quiz = row(
        "SELECT * FROM quizzes WHERE id=?",
        (data["qid"],),
    )

    if not quiz:
        return

    original = json.loads(quiz["answers"])

    matches = sum(
        a == b for a, b in zip(original, answers)
    )

    score = matches * 10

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
            "Тест уже пройден.",
            home(),
        )

        return

    activity(uid, "quiz")

    text = (
        "🎉 <b>Результат теста</b>\n\n"
        + "💜" * matches
        + "🤍" * (10-matches)
        + f"\n\n💎 <b>{score}%</b>\n\n"
        + f"Совпадений: {matches} из 10.\n\n"
        + "Результат носит развлекательный характер."
    )

    if tier(uid) != "free":

        text += "\n\n💎 Подробное сравнение:\n"

        for i, (a, b) in enumerate(
            zip(original, answers), 1
        ):

            icon = "✅" if a == b else "❌"

            text += f"\n{icon} Вопрос №{i}"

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

    await notify(
        quiz["owner"],
        "🎉 <b>Новый результат!</b>\n\n"
        f"👤 {esc(user(uid)['name'])}\n"
        f"💜 {score}%",
        kb(
            [btn("🏆 Результаты", f"top:{quiz['id']}")]
        ),
    )


# =========================================================
# 9. ЮMONEY
# =========================================================

class WalletError(Exception):
    pass


async def ym_request(session, method, params=None):

    headers = {
        "Authorization": f"Bearer {YM_TOKEN}",
        "Accept": "application/json",
    }

    async with session.post(
        f"https://yoomoney.ru/api/{method}",
        headers=headers,
        data=params or {},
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


async def check_wallet():

    global YM_STATUS, YM_BALANCE, YM_LAST_CHECK

    async with WALLET_LOCK:

        YM_LAST_CHECK = ts()

        YM_BALANCE = None

        if not YM_ENABLED:

            YM_STATUS = "Отключён"

            return

        if (
            not YM_TOKEN
            or not YM_WALLET.isdigit()
            or "ТОКЕН" in YM_TOKEN
            or "ВСТАВЬ" in YM_TOKEN
        ):

            YM_STATUS = "Не заполнены настройки"

            return

        try:

            timeout = aiohttp.ClientTimeout(total=30)

            async with aiohttp.ClientSession(
                timeout=timeout
            ) as session:

                info = await ym_request(
                    session,
                    "account-info",
                )

                if str(info.get("account", "")) != YM_WALLET:

                    raise WalletError("wallet_mismatch")

                raw_balance = info.get("balance")

                if raw_balance is not None:

                    try:

                        balance = Decimal(str(raw_balance))

                        if balance.is_finite():

                            YM_BALANCE = str(balance)

                    except InvalidOperation:

                        pass

                checkpoint_key = (
                    f"wallet_checkpoint:{YM_WALLET}"
                )

                init_key = (
                    f"wallet_initialized:{YM_WALLET}"
                )

                checkpoint = setting(
                    checkpoint_key
                )

                initialized = (
                    setting(init_key) == "1"
                )

                collected = []

                cursor = None
                newest = None
                found = False
                exhausted = False

                for _ in range(20):

                    params = {
                        "type": "deposition",
                        "records": "50",
                    }

                    if cursor is not None:

                        params["start_record"] = str(cursor)

                    response = await ym_request(
                        session,
                        "operation-history",
                        params,
                    )

                    operations = response.get(
                        "operations"
                    )

                    if not isinstance(operations, list):

                        raise WalletError(
                            "invalid_history"
                        )

                    for item in operations:

                        if (
                            item.get("status") != "success"
                            or item.get("direction") != "in"
                        ):

                            continue

                        oid = str(
                            item.get("operation_id") or ""
                        )

                        if not oid:
                            continue

                        if newest is None:
                            newest = oid

                        if oid == checkpoint:

                            found = True

                            break

                        try:

                            amount = Decimal(
                                str(item["amount"])
                            )

                        except (
                            KeyError,
                            InvalidOperation,
                            ValueError,
                        ):

                            raise WalletError(
                                "invalid_amount"
                            )

                        if not amount.is_finite() or amount <= 0:

                            raise WalletError(
                                "invalid_amount"
                            )

                        collected.append(
                            (
                                oid,
                                str(amount),
                                str(item.get("datetime", "")),
                            )
                        )

                    if found:
                        break

                    next_cursor = response.get(
                        "next_record"
                    )

                    if next_cursor is None or next_cursor == "":

                        exhausted = True

                        break

                    if not initialized and newest:
                        break

                    if str(next_cursor) == str(cursor):

                        raise WalletError(
                            "pagination_error"
                        )

                    cursor = next_cursor

                if initialized and checkpoint and not found:

                    raise WalletError(
                        "checkpoint_not_found"
                    )

                if initialized and not checkpoint and not exhausted:

                    raise WalletError("history_limit")

                if not initialized and not newest and not exhausted:

                    raise WalletError("history_limit")

                with transaction():

                    for oid, amount, date in reversed(
                        collected
                    ):

                        sql(
                            """INSERT OR IGNORE
                               INTO wallet_operations
                               (wallet,operation_id,amount,
                                operation_date,notified,created)
                               VALUES(?,?,?,?,?,?)""",
                            (
                                YM_WALLET,
                                oid,
                                amount,
                                date,
                                0 if initialized else 1,
                                ts(),
                            ),
                        )

                    if newest:

                        save(checkpoint_key, newest)

                    save(init_key, "1")

                YM_STATUS = "✅ Подключён"

                pending = rows(
                    """SELECT * FROM wallet_operations
                       WHERE wallet=? AND notified=0
                       ORDER BY created LIMIT 30""",
                    (YM_WALLET,),
                )

                for item in pending:

                    delivered = await notify(
                        OWNER,
                        "💳 <b>Поступление ЮMoney</b>\n\n"
                        f"💰 {esc(item['amount'])} ₽\n"
                        f"📅 {esc(item['operation_date'])}\n"
                        f"🧾 <code>{esc(item['operation_id'])}</code>\n\n"
                        "Поступление на кошелёк не является "
                        "автоматически подтверждённой выручкой.",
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
                            item["operation_id"],
                        ),
                    )

        except WalletError as error:

            errors = {

                "HTTP 401": (
                    "❌ HTTP 401 — проверь OAuth-токен"
                ),

                "HTTP 403": (
                    "❌ HTTP 403 — доступ запрещён"
                ),

                "HTTP 429": (
                    "⚠️ HTTP 429 — слишком много запросов"
                ),

                "invalid_token": (
                    "❌ Недействительный OAuth-токен"
                ),

                "insufficient_scope": (
                    "❌ Недостаточно разрешений"
                ),

                "wallet_mismatch": (
                    "❌ Токен от другого кошелька"
                ),

                "checkpoint_not_found": (
                    "⚠️ Необходима ручная сверка истории"
                ),

                "history_limit": (
                    "⚠️ Превышен предел проверки истории"
                ),
            }

            YM_STATUS = errors.get(
                str(error),
                "⚠️ " + str(error),
            )

            log.warning("ЮMoney: %s", YM_STATUS)

        except Exception as error:

            YM_STATUS = "⚠️ Ошибка соединения или ответа API"

            log.warning(
                "ЮMoney: %s",
                type(error).__name__,
            )


async def wallet_loop():

    while True:

        await check_wallet()

        if (
            "401" in YM_STATUS
            or "Недействительный" in YM_STATUS
            or "Недостаточно" in YM_STATUS
            or "другого кошелька" in YM_STATUS
        ):

            delay = max(1800, YM_INTERVAL)

        else:

            delay = YM_INTERVAL

        await asyncio.sleep(delay)


def wallet_text():

    masked = (
        "****" + YM_WALLET[-4:]
        if YM_WALLET else "Не указан"
    )

    balance = (
        f"{esc(YM_BALANCE)} ₽"
        if YM_BALANCE is not None
        else "Недоступен"
    )

    checked = (
        fmt_date(YM_LAST_CHECK)
        if YM_LAST_CHECK else "Ещё не проверялся"
    )

    operations = val(
        """SELECT COUNT(*) FROM wallet_operations
           WHERE wallet=?""",
        (YM_WALLET,),
    )

    return (
        "💳 <b>ФИНАНСОВЫЙ ЦЕНТР</b>\n\n"
        f"👛 Кошелёк: {esc(masked)}\n"
        f"🔐 Статус: {esc(YM_STATUS)}\n"
        f"💰 Баланс: {balance}\n"
        f"🕐 Проверка: {checked}\n"
        f"📋 Сохранено операций: {operations}\n\n"
        "━━━━━━━━━━━━━━━━\n\n"
        "Режим: мониторинг собственного кошелька.\n"
        "Коммерческие платежи не подключены."
    )


# =========================================================
# 10. АДМИНИСТРАТОР
# =========================================================

def statistics():

    total = val(
        "SELECT COUNT(*) FROM users"
    )

    new = val(
        "SELECT COUNT(*) FROM users WHERE created>=?",
        (day_start(),),
    )

    active = val(
        "SELECT COUNT(*) FROM users WHERE seen>=?",
        (day_start(),),
    )

    refs = val(
        """SELECT COUNT(*) FROM users
           WHERE referrer IS NOT NULL AND activated=1"""
    )

    pending = val(
        """SELECT COUNT(*) FROM users
           WHERE referrer IS NOT NULL AND activated=0"""
    )

    companies = val(
        "SELECT COUNT(*) FROM companies"
    )

    games = val(
        "SELECT COUNT(*) FROM results"
    )

    gifts = val(
        "SELECT COUNT(*) FROM virtual_gifts"
    )

    bonus = val(
        """SELECT COUNT(DISTINCT uid)
           FROM bonus_access WHERE expires>?""",
        (ts(),),
    )

    return (
        "👑 <b>ДАРИМВМЕСТЕ 5.0</b>\n\n"
        "📊 <b>БИЗНЕС-ЦЕНТР</b>\n\n"
        f"👥 Всего пользователей: {total}\n"
        f"🆕 Новых сегодня: {new}\n"
        f"🔥 Активных сегодня: {active}\n\n"
        f"🚀 Активных рефералов: {refs}\n"
        f"⏳ Ожидают активацию: {pending}\n\n"
        f"👥 Компаний: {companies}\n"
        f"🎯 Пройдено тестов: {games}\n"
        f"🎁 Подарков: {gifts}\n"
        f"💎 Активных бонусных тарифов: {bonus}\n\n"
        "━━━━━━━━━━━━━━━━\n\n"
        f"💳 ЮMoney: {esc(YM_STATUS)}\n"
        "💰 Платные тарифы: не подключены\n\n"
        "🎯 Цель: 1 000 000 ₽ в месяц"
    )


def admin_keyboard():

    return kb(

        [btn("📊 Обновить статистику", "admin")],

        [btn("💳 ЮMoney и диагностика", "wallet")],

        [btn("📥 История поступлений", "operations")],

        [btn("💎 Выдать бонусный тариф", "grant")],

        [btn("🎁 Начислить кристаллы", "addcoins")],

        [btn("🔍 Найти пользователя", "find")],

        [
            btn("🚫 Заблокировать", "ban"),
            btn("✅ Разблокировать", "unban"),
        ],

        [btn("💾 Резервная копия", "backup")],

        [btn("🖥 Сервер", "server")],

        [btn("🎨 Проверить оформление", "design")],

        [btn("🏠 Главное меню", "home")],
    )


def server_info():

    disk = shutil.disk_usage(BASE)

    ram = "Нет данных"

    try:

        for line in Path(
            "/proc/self/status"
        ).read_text().splitlines():

            if line.startswith("VmRSS:"):

                ram = (
                    f"{int(line.split()[1])/1024:.1f} МБ"
                )

                break

    except (OSError, ValueError, IndexError):

        pass

    size = 0

    for path in (
        DB_PATH,
        Path(str(DB_PATH) + "-wal"),
        Path(str(DB_PATH) + "-shm"),
    ):

        try:
            size += path.stat().st_size
        except OSError:
            pass

    return (
        "🖥 <b>Состояние сервера</b>\n\n"
        f"⚙️ Видимых ядер: {os.cpu_count()}\n"
        f"🧠 RAM процесса: {ram}\n"
        f"💾 Свободно: {disk.free/1024**3:.2f} ГБ\n"
        f"🗄 SQLite: {size/1024**2:.2f} МБ\n"
        f"🎨 Файлов графики: {len(list(ASSETS.iterdir()))}\n"
        f"⏱ Время работы: {timedelta(seconds=ts()-STARTED)}\n\n"
        "🟢 Процесс работает"
    )


# =========================================================
# 11. РЕЗЕРВНЫЕ КОПИИ
# =========================================================

def make_backup():

    if shutil.disk_usage(BASE).free < max(
        100 * 1024**2,
        DB_PATH.stat().st_size * 2,
    ):

        raise RuntimeError("Недостаточно места")

    name = now().strftime(
        "darim5_%Y%m%d_%H%M%S_%f.db"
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
                "Проверка SQLite не пройдена"
            )

    finally:

        target.close()
        source.close()

    cutoff = ts() - BACKUP_KEEP * 86400

    for old in BACKUPS.glob("darim5_*.db"):

        if old.stat().st_mtime < cutoff:

            old.unlink(missing_ok=True)

    return path


async def backup():

    async with BACKUP_LOCK:

        return await asyncio.to_thread(
            make_backup
        )


# =========================================================
# 12. ОБРАБОТКА ССЫЛОК
# =========================================================

async def start_event(message, payload):

    uid = message.from_user.id

    kind, _, code = payload.partition("_")

    target = None
    ref = None

    if kind in ("a", "r", "g") and code:

        target = row(
            """SELECT * FROM users
               WHERE token=? AND blocked=0""",
            (code,),
        )

        if target:

            ref = target["id"]

    elif kind == "q":

        target = row(
            """SELECT q.* FROM quizzes q
               JOIN users u ON u.id=q.owner
               WHERE q.token=? AND u.blocked=0""",
            (code,),
        )

        if target:

            ref = target["owner"]

    elif kind == "c" and len(code) == 41:

        company_code = code[:20]
        inviter_code = code[21:]

        if code[20] == "_":

            target = row(
                """SELECT * FROM companies
                   WHERE token=?""",
                (company_code,),
            )

            inviter = row(
                """SELECT * FROM users
                   WHERE token=? AND blocked=0""",
                (inviter_code,),
            )

            if target and inviter and company_member(
                target["id"],
                inviter["id"],
            ):

                ref = inviter["id"]

            else:

                target = None

    new = register(message.from_user, ref)

    person = user(uid)

    if person["blocked"]:

        await message.answer("Доступ ограничен.")

        return

    clear(uid)

    if new:

        await media(uid, "welcome")

        await message.answer(
            "🎉 <b>Добро пожаловать!</b>\n\n"
            f"Тебе начислено "
            f"<b>{person['crystals']} кристаллов</b>!"
        )

    if target and kind == "q":

        await start_quiz(
            message,
            target["kind"],
            target["id"],
        )

        return

    if target and kind == "a":

        if (
            target["id"] == uid
            or not target["anonymous_enabled"]
        ):

            await main_menu(message)

            return

        buttons = [

            [
                btn(
                    text,
                    f"wish:{target['id']}:{index}",
                )
            ]

            for index, text in enumerate(MESSAGES)
        ]

        buttons.append(
            [btn("🏠 Главное меню", "home")]
        )

        await screen(
            message,
            "💌 Выбери приятное пожелание!",
            kb(*buttons),
        )

        return

    if target and kind == "g":

        if target["id"] == uid:

            await main_menu(message)

            return

        buttons = []

        for key, (title, price) in SHOP.items():

            amount = val(
                """SELECT quantity FROM inventory
                   WHERE uid=? AND item=?""",
                (uid, key),
            )

            if amount:

                buttons.append(
                    [
                        btn(
                            f"{title} × {amount}",
                            f"sendgift:{target['id']}:{key}",
                        )
                    ]
                )

        buttons.append(
            [btn("💎 Магазин", "shop")]
        )

        buttons.append(
            [btn("🏠 Главное меню", "home")]
        )

        await screen(
            message,
            f"🎁 Подарок для {esc(target['name'])}",
            kb(*buttons),
        )

        return

    if target and kind == "c":

        await screen(
            message,
            "🎉 <b>Приглашение в компанию</b>\n\n"
            f"👥 {esc(target['title'])}\n\n"
            "После вступления участники увидят "
            "твоё имя в списке компании.",
            kb(
                [
                    btn(
                        "✅ Вступить",
                        f"join:{target['token']}",
                    )
                ],
                [btn("🏠 Главное меню", "home")],
            ),
        )

        return

    await main_menu(message)


# =========================================================
# 13. ОБРАБОТЧИК СООБЩЕНИЙ
# =========================================================

@dp.message()
async def messages(message: Message):

    if message.chat.type != "private":
        return

    if not message.from_user:
        return

    uid = message.from_user.id

    text = (message.text or "").strip()

    command = (
        text.split(maxsplit=1)[0].split("@")[0]
        if text else ""
    )

    if command == "/start":

        parts = text.split(maxsplit=1)

        await start_event(
            message,
            parts[1] if len(parts) > 1 else "",
        )

        return

    register(message.from_user)

    if user(uid)["blocked"]:
        return

    if command == "/id":

        await message.answer(
            f"🆔 <code>{uid}</code>"
        )

        return

    if command in ("/menu", "/cancel"):

        await main_menu(message)

        return

    if command == "/admin" and uid == OWNER:

        clear(uid)

        await screen(
            message,
            statistics(),
            admin_keyboard(),
        )

        return

    if command == "/wallet" and uid == OWNER:

        await screen(
            message,
            wallet_text(),
            kb(
                [btn("🔄 Проверить", "checkwallet")],
                [btn("👑 Админ-панель", "admin")],
            ),
        )

        return

    current, data = get_state(uid)

    if current == "quiz":

        await message.answer(
            "Используй кнопки под вопросом "
            "или нажми /cancel."
        )

        return

    if current == "newcompany":

        name = " ".join(text.split())

        if not 3 <= len(name) <= 50:

            await message.answer(
                "Название должно содержать 3–50 символов."
            )

            return

        total = val(
            "SELECT COUNT(*) FROM companies WHERE owner=?",
            (uid,),
        )

        if total >= company_limit(uid):

            clear(uid)

            await screen(
                message,
                "Лимит компаний достигнут.",
                home(),
            )

            return

        with transaction():

            cid = sql(
                """INSERT INTO companies
                   (owner,title,token,created)
                   VALUES(?,?,?,?)""",
                (uid, name, token(), ts()),
            ).lastrowid

            sql(
                """INSERT INTO company_members
                   (company,uid,created) VALUES(?,?,?)""",
                (cid, uid, ts()),
            )

            if once(uid, "first_company5"):

                crystals(
                    uid, 50,
                    "Первая компания",
                )

            clear(uid)

        await company_card(message, cid)

        return

    if current == "newpoll":

        cid = data["cid"]

        company = row(
            """SELECT * FROM companies
               WHERE id=? AND owner=?""",
            (cid, uid),
        )

        if not company:

            clear(uid)

            return

        if not 3 <= len(text) <= 250:

            await message.answer(
                "Вопрос должен содержать 3–250 символов."
            )

            return

        if val(
            """SELECT COUNT(*) FROM polls
               WHERE owner=? AND created>=?""",
            (uid, day_start()),
        ) >= 30:

            await screen(
                message,
                "Лимит голосований на сегодня исчерпан.",
                home(),
            )

            clear(uid)

            return

        pid = sql(
            """INSERT INTO polls
               (company,owner,question,created)
               VALUES(?,?,?,?)""",
            (cid, uid, text, ts()),
        ).lastrowid

        clear(uid)

        await poll_card(message, pid)

        return

    if uid == OWNER and current in (
        "grant", "addcoins", "ban", "unban", "find"
    ):

        try:

            parts = text.split()

            target = int(parts[0])

            if not 0 < target < 2**63:
                raise ValueError

            person = user(target)

            if not person:

                await message.answer(
                    "Пользователь не найден."
                )

                return

            if current == "grant":

                name = parts[1].lower()
                days = int(parts[2])

                if name not in (
                    "premium", "vip", "business"
                ) or not 1 <= days <= 365:

                    raise ValueError

                with transaction():

                    grant(target, name, days)

                    clear(uid)

                result = (
                    f"✅ Выдан {TIERS[name]} "
                    f"на {days} дн."
                )

                await notify(
                    target,
                    f"🎉 Тебе подарили {TIERS[name]} "
                    f"на {days} дн.",
                    home(),
                )

            elif current == "addcoins":

                amount = int(parts[1])

                if not 1 <= amount <= 100000:
                    raise ValueError

                with transaction():

                    crystals(
                        target,
                        amount,
                        "Бонус администратора",
                    )

                    clear(uid)

                result = (
                    f"✅ Начислено {amount} кристаллов."
                )

                await notify(
                    target,
                    f"🎁 Ты получил {amount} кристаллов!",
                    home(),
                )

            elif current == "find":

                result = (
                    "👤 <b>Пользователь</b>\n\n"
                    f"ID: <code>{target}</code>\n"
                    f"Имя: {esc(person['name'])}\n"
                    f"Кристаллы: {person['crystals']}\n"
                    f"Опыт: {person['xp']}\n"
                    f"Друзей: {friends(target)}\n"
                    f"Статус: {TIERS[tier(target)]}"
                )

            else:

                if target == OWNER:

                    await message.answer(
                        "Владелец не может быть заблокирован."
                    )

                    return

                sql(
                    "UPDATE users SET blocked=? WHERE id=?",
                    (int(current == "ban"), target),
                )

                result = "✅ Статус обновлён."

            clear(uid)

            await screen(
                message,
                result,
                admin_keyboard(),
            )

        except (ValueError, IndexError, OverflowError):

            await message.answer(
                "Некорректный формат. Попробуй ещё раз."
            )

        return

    await main_menu(message)


# =========================================================
# 14. ОБРАБОТЧИК КНОПОК
# =========================================================

@dp.callback_query()
async def callbacks(c: CallbackQuery):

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

    if moment - LAST_CLICK.get(uid, 0) < 0.3:

        await c.answer()

        return

    LAST_CLICK[uid] = moment

    parts = (c.data or "").split(":")

    action = parts[0]

    admin_actions = {
        "admin",
        "wallet",
        "checkwallet",
        "operations",
        "grant",
        "addcoins",
        "find",
        "ban",
        "unban",
        "backup",
        "server",
        "design",
    }

    if action in admin_actions and uid != OWNER:

        await c.answer(
            "Доступ запрещён",
            show_alert=True,
        )

        return

    try:

        await c.answer()

    except TelegramAPIError:

        pass

    try:

        if action != "answer":

            clear(uid)

        if action == "home":

            await main_menu(c)

        elif action == "profile":

            await screen(
                c,
                "👤 <b>Мой профиль</b>\n\n"
                f"💜 {esc(person['name'])}\n"
                f"🆔 <code>{uid}</code>\n"
                f"👑 {TIERS[tier(uid)]}\n"
                f"💎 Кристаллы: {person['crystals']}\n"
                f"⭐ Опыт: {person['xp']}\n"
                f"🔥 Серия: {person['streak']} дней\n"
                f"👥 Друзей: {friends(uid)}\n"
                f"📅 Регистрация: {fmt_date(person['created'])}",
                home(),
            )

        elif action == "daily":

            if person["last_daily"] == today():

                await screen(
                    c,
                    "🌙 Сегодня подарок уже получен.",
                    home(),
                )

                return

            yesterday = (
                now().date() - timedelta(days=1)
            ).isoformat()

            streak = (
                person["streak"] + 1
                if person["last_daily"] == yesterday
                else 1
            )

            amount = DAILY_REWARDS[
                (streak - 1) % 7
            ]

            with transaction():

                if once(uid, f"daily5:{today()}"):

                    sql(
                        """UPDATE users
                           SET streak=?,last_daily=?
                           WHERE id=?""",
                        (streak, today(), uid),
                    )

                    crystals(
                        uid,
                        amount,
                        "Ежедневный подарок",
                    )

                    xp(uid, 10)

            activity(uid, "daily")

            await screen(
                c,
                "🎉 <b>Ежедневный подарок!</b>\n\n"
                f"💎 +{amount} кристаллов\n"
                f"🔥 Серия: {streak} дней\n\n"
                "Возвращайся завтра!",
                home(),
            )

            await media(uid, "confetti", True)

        elif action == "tasks":

            completed = {
                item["kind"]
                for item in rows(
                    """SELECT kind FROM activity
                       WHERE uid=? AND day=?""",
                    (uid, today()),
                )
            }

            text = "🔥 <b>Ежедневные задания</b>\n\n"

            count = 0

            for key, (title, amount) in TASKS.items():

                done = key in completed

                if done:
                    count += 1

                icon = "✅" if done else "⬜"

                text += (
                    f"{icon} {title} — 💎 {amount}\n\n"
                )

            text += (
                f"Выполнено: {count}/{len(TASKS)}\n\n"
                "🎁 За все задания: ещё 50 кристаллов!"
            )

            await screen(c, text, home())

        elif action == "tree":

            count = friends(uid)

            current = tree(uid)

            await screen(
                c,
                "🌳 <b>Дерево дружбы</b>\n\n"
                f"Уровень: {current[1]}\n"
                f"👥 Активных друзей: {count}\n"
                f"💎 Награда: {current[2]} в день\n\n"
                "Приглашай активных друзей, "
                "чтобы развивать своё дерево!",
                kb(
                    [btn("💎 Собрать кристаллы", "harvest")],
                    [btn("🚀 Пригласить друзей", "invite")],
                    [btn("🏠 Главное меню", "home")],
                ),
            )

        elif action == "harvest":

            amount = tree(uid)[2]

            with transaction():

                received = once(
                    uid, f"tree5:{today()}"
                )

                if received:

                    crystals(
                        uid,
                        amount,
                        "Дерево дружбы",
                    )

            if received:

                await screen(
                    c,
                    f"🌳 Собрано {amount} кристаллов!",
                    home(),
                )

                await media(uid, "tree")

            else:

                await screen(
                    c,
                    "🌙 Урожай уже собран. Загляни завтра!",
                    home(),
                )

        elif action == "invite":

            url = deep("r_" + person["token"])

            count = friends(uid)

            pending = val(
                """SELECT COUNT(*) FROM users
                   WHERE referrer=? AND activated=0""",
                (uid,),
            )

            await screen(
                c,
                "🚀 <b>Приглашай друзей!</b>\n\n"
                f"👥 Активных друзей: {count}\n"
                f"⏳ Ожидают активации: {pending}\n\n"
                f"💎 За друга: {REF_CRYSTALS} кристаллов\n"
                f"⭐ За друга: {REF_XP} опыта\n\n"
                "Друг должен выполнить два разных "
                "игровых действия и вернуться в другой день.\n\n"
                f"<code>{esc(url)}</code>",
                kb(
                    [
                        share(
                            f"🎁 Присоединяйся к ДаримВместе! "
                            f"Получи {INVITED_CRYSTALS} "
                            "стартовых кристаллов!",
                            url,
                        )
                    ],
                    [btn("👑 Все награды", "club")],
                    [btn("🏠 Главное меню", "home")],
                ),
            )

        elif action == "club":

            count = friends(uid)

            text = (
                "👑 <b>Клуб амбассадоров</b>\n\n"
                f"👥 Активных друзей: {count}\n\n"
            )

            for required, (name, days) in REF_BONUSES.items():

                mark = (
                    "✅" if count >= required else "🔒"
                )

                text += (
                    f"{mark} {required} друзей — "
                    f"{TIERS[name]} {days} дн.\n"
                )

            text += (
                "\nКаждая ступень выдаётся один раз. "
                "Это бонусные игровые тарифы."
            )

            await screen(
                c,
                text,
                kb(
                    [btn("🚀 Пригласить", "invite")],
                    [btn("🏠 Главное меню", "home")],
                ),
            )

        elif action == "rating":

            leaders = rows(
                """SELECT name,xp FROM users
                   WHERE blocked=0 AND xp>0
                   ORDER BY xp DESC,id LIMIT 15"""
            )

            text = "🏆 <b>Рейтинг по опыту</b>\n\n"

            for i, item in enumerate(leaders, 1):

                mark = {
                    1: "🥇",
                    2: "🥈",
                    3: "🥉",
                }.get(i, f"{i}.")

                text += (
                    f"{mark} {esc(item['name'][:25])} "
                    f"— {item['xp']} XP\n"
                )

            if not leaders:
                text += "Пока нет результатов."

            await screen(c, text, home())

        elif action == "shop":

            buttons = []

            for key, (title, price) in SHOP.items():

                buttons.append(
                    [
                        btn(
                            f"{title} — 💎 {price}",
                            f"buy:{key}",
                        )
                    ]
                )

            buttons.append(
                [btn("🏠 Главное меню", "home")]
            )

            await screen(
                c,
                "💎 <b>Магазин наград</b>\n\n"
                f"Баланс: {person['crystals']} кристаллов.\n\n"
                "Внутренняя игровая валюта не имеет "
                "денежного эквивалента.",
                kb(*buttons),
            )

        elif action == "buy":

            key = parts[1]

            if key not in SHOP:
                return

            title, price = SHOP[key]

            with transaction():

                success = crystals(
                    uid,
                    -price,
                    f"Подарок: {title}",
                )

                if success:

                    sql(
                        """INSERT INTO inventory
                           (uid,item,quantity)
                           VALUES(?,?,1)
                           ON CONFLICT(uid,item)
                           DO UPDATE SET quantity=quantity+1""",
                        (uid, key),
                    )

            await screen(
                c,
                (
                    f"🎉 Получено: {title}"
                    if success
                    else "Недостаточно кристаллов."
                ),
                kb(
                    [btn("🎁 Мои подарки", "gifts")],
                    [btn("💎 Магазин", "shop")],
                    [btn("🏠 Главное меню", "home")],
                ),
            )

        elif action == "gifts":

            items = rows(
                """SELECT * FROM inventory
                   WHERE uid=? AND quantity>0""",
                (uid,),
            )

            text = "🎁 <b>Мои подарки</b>\n\n"

            for item in items:

                if item["item"] in SHOP:

                    text += (
                        f"{SHOP[item['item']][0]} "
                        f"× {item['quantity']}\n"
                    )

            if not items:
                text += "Инвентарь пока пуст.\n"

            received = val(
                """SELECT COUNT(*) FROM virtual_gifts
                   WHERE receiver=?""",
                (uid,),
            )

            text += (
                f"\n💝 Получено от друзей: {received}\n\n"
                "Поделись ссылкой для получения подарков."
            )

            url = deep("g_" + person["token"])

            await screen(
                c,
                text,
                kb(
                    [share("🎁 Подари мне сюрприз!", url)],
                    [btn("💎 Магазин", "shop")],
                    [btn("🏠 Главное меню", "home")],
                ),
            )

        elif action == "sendgift":

            target = int(parts[1])
            key = parts[2]

            if (
                target == uid
                or key not in SHOP
                or not user(target)
                or user(target)["blocked"]
            ):

                return

            with transaction():

                result = sql(
                    """UPDATE inventory
                       SET quantity=quantity-1
                       WHERE uid=? AND item=?
                       AND quantity>0""",
                    (uid, key),
                )

                if result.rowcount:

                    sql(
                        """INSERT INTO virtual_gifts
                           (sender,receiver,item,created)
                           VALUES(?,?,?,?)""",
                        (uid, target, key, ts()),
                    )

            if result.rowcount:

                await notify(
                    target,
                    "🎁 <b>Тебе отправили подарок!</b>\n\n"
                    f"{SHOP[key][0]}\n"
                    f"От: {esc(person['name'])}",
                    home(),
                )

                await screen(
                    c,
                    "✅ Подарок отправлен!",
                    home(),
                )

            else:

                await screen(
                    c,
                    "Этого подарка нет в инвентаре.",
                    home(),
                )

        elif action == "companies":

            await companies_menu(c)

        elif action == "newcompany":

            state(uid, "newcompany")

            await screen(
                c,
                "👥 Придумай название компании.\n\n"
                "От 3 до 50 символов.",
                home(),
            )

        elif action == "company":

            await company_card(c, int(parts[1]))

        elif action == "join":

            item = row(
                "SELECT * FROM companies WHERE token=?",
                (parts[1],),
            )

            if not item:

                await screen(
                    c,
                    "Ссылка устарела.",
                    home(),
                )

                return

            cid = item["id"]

            count = val(
                """SELECT COUNT(*) FROM company_members
                   WHERE company=?""",
                (cid,),
            )

            if (
                count >= member_limit(item["owner"])
                and not company_member(cid, uid)
            ):

                await screen(
                    c,
                    "В компании нет свободных мест.",
                    home(),
                )

                return

            sql(
                """INSERT OR IGNORE INTO company_members
                   (company,uid,created)
                   VALUES(?,?,?)""",
                (cid, uid, ts()),
            )

            await company_card(c, cid)

        elif action == "leave":

            cid = int(parts[1])

            sql(
                """DELETE FROM company_members
                   WHERE company=? AND uid=?
                   AND EXISTS(
                       SELECT 1 FROM companies
                       WHERE id=? AND owner!=?
                   )""",
                (cid, uid, cid, uid),
            )

            await companies_menu(c)

        elif action == "rotate":

            cid = int(parts[1])

            sql(
                """UPDATE companies SET token=?
                   WHERE id=? AND owner=?""",
                (token(), cid, uid),
            )

            await company_card(c, cid)

        elif action == "members":

            cid = int(parts[1])

            if not company_member(cid, uid):
                return

            members = rows(
                """SELECT u.name FROM users u
                   JOIN company_members m ON u.id=m.uid
                   WHERE m.company=?
                   LIMIT 40""",
                (cid,),
            )

            text = "👥 <b>Участники</b>\n\n"

            for i, member in enumerate(members, 1):

                text += (
                    f"{i}. {esc(member['name'][:40])}\n"
                )

            await screen(
                c,
                text,
                kb(
                    [btn("⬅️ Назад", f"company:{cid}")]
                ),
            )

        elif action == "polls":

            cid = int(parts[1])

            if not company_member(cid, uid):
                return

            polls = rows(
                """SELECT * FROM polls
                   WHERE company=?
                   ORDER BY id DESC LIMIT 15""",
                (cid,),
            )

            buttons = [

                [
                    btn(
                        item["question"][:36],
                        f"poll:{item['id']}",
                    )
                ]

                for item in polls
            ]

            buttons.append(
                [btn("⬅️ Компания", f"company:{cid}")]
            )

            await screen(
                c,
                "📊 <b>Голосования компании</b>",
                kb(*buttons),
            )

        elif action == "newpoll":

            cid = int(parts[1])

            if not row(
                """SELECT 1 FROM companies
                   WHERE id=? AND owner=?""",
                (cid, uid),
            ):
                return

            state(uid, "newpoll", {"cid": cid})

            await screen(
                c,
                "📊 Напиши вопрос для голосования.\n\n"
                "Варианты ответа: Да / Нет.",
                home(),
            )

        elif action == "poll":

            await poll_card(c, int(parts[1]))

        elif action == "vote":

            pid = int(parts[1])
            answer = int(parts[2])

            item = row(
                """SELECT * FROM polls
                   WHERE id=? AND closed=0""",
                (pid,),
            )

            if (
                not item
                or answer not in (0, 1)
                or not company_member(item["company"], uid)
            ):
                return

            sql(
                """INSERT INTO votes(poll,uid,answer)
                   VALUES(?,?,?)
                   ON CONFLICT(poll,uid)
                   DO UPDATE SET answer=excluded.answer""",
                (pid, uid, answer),
            )

            await poll_card(c, pid)

        elif action == "endpoll":

            pid = int(parts[1])

            sql(
                """UPDATE polls SET closed=1
                   WHERE id=? AND owner=?""",
                (pid, uid),
            )

            await poll_card(c, pid)

        elif action == "games":

            await screen(
                c,
                "🎮 <b>Игры для друзей</b>\n\n"
                "Выбирай игровой режим!",
                kb(
                    [btn("🤔 Правда", "game:truth")],
                    [btn("🎭 Действие", "game:action")],
                    [btn("😂 Кто из нас?", "game:who")],
                    [btn("🏠 Главное меню", "home")],
                ),
            )

        elif action == "game":

            kind = parts[1]

            if kind not in GAMES:
                return

            activity(uid, "game")

            task = secrets.choice(GAMES[kind])

            await screen(
                c,
                f"🎲 <b>Задание</b>\n\n{esc(task)}",
                kb(
                    [btn("🔄 Следующее", f"game:{kind}")],
                    [btn("🎮 Другие игры", "games")],
                    [btn("🏠 Главное меню", "home")],
                ),
            )

        elif action == "quiz":

            await start_quiz(c, parts[1])

        elif action == "answer":

            current, data = get_state(uid)

            if current != "quiz":
                return

            index = int(parts[2])
            answer = int(parts[3])

            if (
                parts[1] != data["session"]
                or len(data["answers"]) != index
                or not 0 <= answer < 4
            ):
                return

            data["answers"].append(answer)

            if len(data["answers"]) == 10:

                await finish_quiz(c, data)

            else:

                state(uid, "quiz", data)

                await question(c, data)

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
                """SELECT u.name,r.score
                   FROM results r
                   JOIN users u ON r.uid=u.id
                   WHERE r.quiz=?
                   ORDER BY r.score DESC
                   LIMIT 15""",
                (qid,),
            )

            text = "🏆 <b>Результаты друзей</b>\n\n"

            for i, result in enumerate(results, 1):

                text += (
                    f"{i}. {esc(result['name'][:35])} "
                    f"— {result['score']}%\n"
                )

            if not results:
                text += "Пока нет результатов."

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

        elif action == "anonymous":

            url = deep("a_" + person["token"])

            await screen(
                c,
                "💌 <b>Тайные послания</b>\n\n"
                "Отправь друзьям персональную ссылку.\n\n"
                f"<code>{esc(url)}</code>\n\n"
                "Имя отправителя не показывается получателю. "
                "Бот сохраняет ID для ограничения спама.",
                kb(
                    [share("💌 Отправь мне пожелание!", url)],
                    [btn("📬 Входящие", "inbox")],
                    [btn("🏠 Главное меню", "home")],
                ),
            )

        elif action == "wish":

            target = int(parts[1])
            index = int(parts[2])

            receiver = user(target)

            if (
                not receiver
                or receiver["blocked"]
                or not receiver["anonymous_enabled"]
                or target == uid
                or not 0 <= index < len(MESSAGES)
            ):

                return

            count = val(
                """SELECT COUNT(*) FROM wishes
                   WHERE sender=? AND day=?""",
                (uid, today()),
            )

            limit = 5 if tier(uid) == "free" else 25

            if count >= limit:

                await screen(
                    c,
                    "Лимит пожеланий на сегодня исчерпан.",
                    home(),
                )

                return

            result = sql(
                """INSERT OR IGNORE INTO wishes
                   (sender,receiver,kind,day,created)
                   VALUES(?,?,?,?,?)""",
                (uid, target, index, today(), ts()),
            )

            if not result.rowcount:

                await screen(
                    c,
                    "Сегодня ты уже отправлял "
                    "этому человеку пожелание.",
                    home(),
                )

                return

            activity(uid, "wish")

            sent = await notify(
                target,
                "💌 <b>Новое пожелание!</b>\n\n"
                + MESSAGES[index],
                home(),
            )

            if sent:

                await media(target, "letter")

            await screen(
                c,
                "💜 Пожелание сохранено!",
                home(),
            )

        elif action == "inbox":

            items = rows(
                """SELECT kind FROM wishes
                   WHERE receiver=?
                   ORDER BY id DESC LIMIT 15""",
                (uid,),
            )

            text = "📬 <b>Входящие пожелания</b>\n\n"

            for item in items:

                if 0 <= item["kind"] < len(MESSAGES):

                    text += MESSAGES[item["kind"]] + "\n\n"

            if not items:
                text += "Пока пожеланий нет."

            await screen(c, text, home())

        elif action in ("settings", "toggle"):

            fields = {
                "notifications": "🔔 Уведомления",
                "stickers": "🎁 Стикеры",
                "animations": "✨ Анимации",
                "anonymous_enabled": "💌 Пожелания",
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

            for field, name in fields.items():

                mark = (
                    "✅"
                    if current_user[field]
                    else "❌"
                )

                buttons.append(
                    [
                        btn(
                            f"{name}: {mark}",
                            f"toggle:{field}",
                        )
                    ]
                )

            buttons.append(
                [btn("🏠 Главное меню", "home")]
            )

            await screen(
                c,
                "⚙️ <b>Настройки</b>",
                kb(*buttons),
            )

        elif action == "help":

            buttons = []

            if re.fullmatch(
                r"[A-Za-z0-9_]{5,32}",
                SUPPORT,
            ):

                buttons.append(
                    [
                        link_btn(
                            "💬 Написать в поддержку",
                            f"https://t.me/{SUPPORT}",
                        )
                    ]
                )

            buttons.append(
                [btn("🏠 Главное меню", "home")]
            )

            await screen(
                c,
                "💜 <b>ДаримВместе</b>\n\n"
                "Создавай компании, играй с друзьями, "
                "собирай кристаллы и получай подарки!\n\n"
                "/start — запуск\n"
                "/menu — главное меню\n"
                "/cancel — отмена\n"
                "/id — твой ID\n\n"
                "Кристаллы не являются деньгами.\n\n"
                "Бот хранит имя, ID, результаты игр "
                "и введённые данные. Игровые имена "
                "могут отображаться в рейтингах. "
                "По вопросам удаления данных обратись "
                "в поддержку.",
                kb(*buttons),
            )

        elif action == "admin":

            await screen(
                c,
                statistics(),
                admin_keyboard(),
            )

        elif action in ("wallet", "checkwallet"):

            if action == "checkwallet":

                if ts() - YM_LAST_CHECK >= 30:

                    await screen(
                        c,
                        "🔄 Проверяю подключение ЮMoney...",
                    )

                    await check_wallet()

            await screen(
                c,
                wallet_text(),
                kb(
                    [btn("🔄 Проверить подключение", "checkwallet")],
                    [btn("📥 История операций", "operations")],
                    [btn("👑 Админ-панель", "admin")],
                ),
            )

        elif action == "operations":

            items = rows(
                """SELECT * FROM wallet_operations
                   WHERE wallet=?
                   ORDER BY operation_date DESC LIMIT 15""",
                (YM_WALLET,),
            )

            text = "💳 <b>Последние поступления</b>\n\n"

            for item in items:

                text += (
                    f"💰 {esc(item['amount'])} ₽\n"
                    f"📅 {esc(item['operation_date'])}\n\n"
                )

            if not items:
                text += "Нет сохранённых операций."

            await screen(
                c,
                text,
                kb(
                    [btn("💳 ЮMoney", "wallet")],
                    [btn("👑 Админ-панель", "admin")],
                ),
            )

        elif action in (
            "grant",
            "addcoins",
            "find",
            "ban",
            "unban",
        ):

            state(uid, action)

            text = "Введите ID пользователя."

            if action == "grant":

                text = (
                    "Введите ID, тариф и количество дней.\n\n"
                    "<code>123456789 premium 30</code>\n"
                    "<code>123456789 vip 30</code>\n"
                    "<code>123456789 business 30</code>"
                )

            elif action == "addcoins":

                text = (
                    "Введите ID и количество кристаллов.\n\n"
                    "<code>123456789 1000</code>"
                )

            await screen(c, text, home())

        elif action == "server":

            await screen(
                c,
                server_info(),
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

            path = await backup()

            await bot.send_document(
                OWNER,
                FSInputFile(path),
                caption="Резервная копия SQLite",
            )

            await screen(
                c,
                "✅ Резервная копия создана.",
                admin_keyboard(),
            )

        elif action == "design":

            await screen(
                c,
                "🎨 Проверка оформления\n\n"
                f"Pillow: {'✅' if PIL_OK else '❌'}\n"
                f"Файлов: {len(list(ASSETS.iterdir()))}",
                admin_keyboard(),
            )

            for name in (
                "welcome",
                "love",
                "tree",
                "premium",
            ):

                await media(uid, name)

                await asyncio.sleep(0.8)

            await media(uid, "confetti", True)

        await activate(uid)

    except (
        ValueError,
        IndexError,
        KeyError,
        OverflowError,
    ):

        await notify(
            uid,
            "Эта кнопка устарела. Открой /menu.",
            force=True,
        )

    except Exception as error:

        log.error(
            "Ошибка обработчика %s: %s",
            action,
            type(error).__name__,
        )

        await notify(
            uid,
            "⚠️ Не удалось выполнить действие. "
            "Попробуй открыть /menu.",
            force=True,
        )


# =========================================================
# 15. ВСТРОЕННАЯ ВЕБ-СТРАНИЦА
# =========================================================

async def web_index(request):

    page = """
<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="UTF-8">
<meta name="viewport"
content="width=device-width,initial-scale=1.0">
<title>ДаримВместе</title>
<style>
*{box-sizing:border-box}
body{
 margin:0;
 font-family:Arial,sans-serif;
 background:linear-gradient(135deg,#301058,#7635cc,#cb5dad);
 color:white;
 min-height:100vh;
}
main{
 max-width:960px;
 margin:auto;
 padding:55px 20px;
 text-align:center;
}
h1{
 font-size:clamp(30px,7vw,58px);
 margin:10px;
}
p{
 font-size:18px;
 line-height:1.6;
}
.hero{
 font-size:95px;
}
.grid{
 display:grid;
 grid-template-columns:repeat(auto-fit,minmax(220px,1fr));
 gap:18px;
 margin-top:35px;
}
.card{
 padding:24px;
 border-radius:25px;
 background:rgba(255,255,255,.14);
 border:1px solid rgba(255,255,255,.24);
}
.icon{font-size:42px}
a{
 display:inline-block;
 margin:28px 0;
 padding:18px 30px;
 border-radius:18px;
 background:#ffd95b;
 color:#351451;
 text-decoration:none;
 font-weight:bold;
}
footer{
 opacity:.8;
 margin-top:40px;
}
</style>
</head>
<body>
<main>
<div class="hero">🎁</div>
<h1>💜 ДаримВместе</h1>
<p>
Друзья. Эмоции. Подарки.<br>
Создавайте незабываемые моменты вместе!
</p>
<div class="grid">
<div class="card">
<div class="icon">👥</div>
<h2>Компании</h2>
Создавайте собственные компании друзей.
</div>
<div class="card">
<div class="icon">🎮</div>
<h2>Игры</h2>
Играйте и проверяйте дружбу.
</div>
<div class="card">
<div class="icon">🌳</div>
<h2>Дерево дружбы</h2>
Приглашайте друзей и развивайте своё дерево.
</div>
<div class="card">
<div class="icon">💎</div>
<h2>Награды</h2>
Получайте игровые подарки и достижения.
</div>
</div>
<a href="https://t.me/__BOT__">Открыть Telegram-бота</a>
<footer>
ДаримВместе — социальный развлекательный проект.
</footer>
</main>
</body>
</html>
"""

    page = page.replace("__BOT__", esc(USERNAME))

    return web.Response(
        text=page,
        content_type="text/html",
        headers={
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer",
            "Content-Security-Policy": (
                "default-src 'none'; "
                "style-src 'unsafe-inline'; "
                "frame-ancestors 'none'"
            ),
        },
    )


async def health(request):

    return web.json_response(
        {"status": "ok"}
    )


async def start_web():

    app = web.Application(
        client_max_size=1024*64
    )

    app.router.add_get("/", web_index)

    app.router.add_get("/health", health)

    runner = web.AppRunner(
        app,
        access_log=None,
    )

    await runner.setup()

    try:

        site = web.TCPSite(
            runner,
            "0.0.0.0",
            PORT,
        )

        await site.start()

    except Exception:

        await runner.cleanup()

        raise

    log.info(
        "Веб-страница запущена на порту %s",
        PORT,
    )

    return runner


# =========================================================
# 16. АВТОПИЛОТ
# =========================================================

async def autopilot():

    while True:

        try:

            day = today()

            if (
                now().hour >= REPORT_HOUR
                and setting("report5") != day
                and user(OWNER)
            ):

                delivered = await notify(
                    OWNER,
                    "🌙 <b>Ежедневный отчёт</b>\n\n"
                    + statistics()
                    + "\n\n"
                    + server_info(),
                    force=True,
                )

                if delivered:

                    save("report5", day)

            if (
                now().hour >= BACKUP_HOUR
                and setting("backup5") != day
            ):

                await backup()

                save("backup5", day)

                log.info(
                    "Создана резервная копия"
                )

            if setting("cleanup5") != day:

                sql(
                    "DELETE FROM states WHERE updated<?",
                    (ts()-86400,),
                )

                cutoff = (
                    now().date() - timedelta(days=90)
                ).isoformat()

                sql(
                    "DELETE FROM activity WHERE day<?",
                    (cutoff,),
                )

                sql(
                    """DELETE FROM rewards
                       WHERE created<?
                       AND (
                           code LIKE 'daily5:%'
                           OR code LIKE 'tree5:%'
                           OR code LIKE 'task:%'
                           OR code LIKE 'alltasks:%'
                       )""",
                    (ts()-90*86400,),
                )

                sql("PRAGMA optimize")

                save("cleanup5", day)

            expired = [
                key
                for key, moment in LAST_CLICK.items()
                if time.monotonic() - moment > 600
            ]

            for key in expired:

                LAST_CLICK.pop(key, None)

            disk = shutil.disk_usage(BASE)

            last_warning = int(
                setting("last_disk_warning5", "0")
            )

            if (
                disk.free < 700*1024**2
                and ts()-last_warning > 21600
            ):

                await notify(
                    OWNER,
                    "⚠️ <b>Заканчивается место на диске!</b>\n\n"
                    f"Осталось: {disk.free/1024**2:.0f} МБ.",
                    force=True,
                )

                save(
                    "last_disk_warning5",
                    ts(),
                )

        except Exception as error:

            log.error(
                "Ошибка автопилота: %s",
                type(error).__name__,
            )

        await asyncio.sleep(60)


# =========================================================
# 17. НАСТРОЙКА И ЗАПУСК
# =========================================================

async def configure():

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
            "💜 Игры, друзья, подарки, "
            "тесты и собственные компании!"
        )
    )

    await bot.set_my_description(
        description=(
            "💜 Добро пожаловать в ДаримВместе!\n\n"
            "👥 Создавай компании друзей\n"
            "🎮 Играй и соревнуйся\n"
            "💞 Проверяй совместимость\n"
            "💌 Получай тайные послания\n"
            "🌳 Развивай дерево дружбы\n"
            "🎁 Дари виртуальные подарки\n"
            "💎 Собирай кристаллы\n"
            "🏆 Получай достижения\n\n"
            "🌈 Вместе интереснее!\n\n"
            "👇 Нажимай «Запустить»!"
        )
    )


async def main():

    global USERNAME

    tasks = []

    runner = None

    log.info("Запуск ДаримВместе 5.0")

    try:

        me = await bot.get_me()

        USERNAME = me.username

        log.info(
            "Telegram подключён: @%s",
            USERNAME,
        )

        log.info("SQLite подключена")

        log.info(
            "Графика Pillow: %s",
            "доступна" if PIL_OK else "отключена",
        )

        try:

            await asyncio.to_thread(
                generate_assets
            )

        except Exception as error:

            log.warning(
                "Ошибка графики: %s",
                type(error).__name__,
            )

        if setting(
            f"configured5:{USERNAME}"
        ) != "1":

            try:

                await configure()

                save(
                    f"configured5:{USERNAME}",
                    "1",
                )

            except TelegramAPIError:

                log.warning(
                    "Описание бота не обновлено"
                )

        if WEB_ENABLED:

            try:

                runner = await start_web()

            except Exception as error:

                log.error(
                    "Веб-страница недоступна: %s",
                    type(error).__name__,
                )

        await bot.delete_webhook(
            drop_pending_updates=False
        )

        tasks.append(
            asyncio.create_task(
                autopilot()
            )
        )

        tasks.append(
            asyncio.create_task(
                wallet_loop()
            )
        )

        if user(OWNER):

            await notify(
                OWNER,
                "💜 <b>ДаримВместе 5.0 запущен!</b>\n\n"
                "✅ Telegram подключён\n"
                "✅ SQLite подключена\n"
                "✅ Автопилот запущен\n"
                "✅ Реферальная система активна\n\n"
                "👑 Админ-панель: /admin\n"
                "💳 Кошелёк: /wallet",
                force=True,
            )

        log.info(
            "ДаримВместе 5.0 готов к работе"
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

        if runner:

            await runner.cleanup()

        await bot.session.close()

        db.close()


if __name__ == "__main__":

    try:

        asyncio.run(main())

    except KeyboardInterrupt:

        print("Бот остановлен.")
