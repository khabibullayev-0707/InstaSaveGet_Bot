"""Instagram, YouTube, TikTok, Facebook, Pinterest va X dan video, rasm hamda musiqa yuklovchi Telegram bot."""

import asyncio
import hashlib
import html
import ipaddress
import json
import logging
import math
import os
import re
import shutil
import socket
import subprocess
import sys
import sysconfig
import time
import uuid
from contextlib import ExitStack, asynccontextmanager
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit, urlunsplit

import requests
import yt_dlp
from dotenv import load_dotenv
from telegram import (
    BotCommand,
    BotCommandScopeChat,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    InputMediaPhoto,
    InputMediaVideo,
    LinkPreviewOptions,
    Update,
)
from telegram.error import BadRequest, Conflict, Forbidden, RetryAfter
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

# =========================================================
# KONFIGURATSIYA
# =========================================================

load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()

# Admin oynasidagi vaqtlar shu mintaqada ko'rsatiladi (O'zbekiston: UTC+5)
LOCAL_TZ = timezone(timedelta(hours=int(os.getenv("TZ_OFFSET_HOURS", "5"))))

# Statistika va xabar tarqatish faqat shu Telegram ID egalariga ochiq.
# O'z ID'ingizni bilish uchun botga /id yuboring.
ADMIN_IDS = {
    int(part) for part in re.split(r"[,\s]+", os.getenv("ADMIN_IDS", "")) if part.isdigit()
}

# Ovozli qidiruv: qo'shiqni tanish (AudD) va nutqni matnga aylantirish (Groq Whisper).
# Kalit berilmasa, tegishli usul o'chiq turadi.
AUDD_API_TOKEN = os.getenv("AUDD_API_TOKEN", "").strip()
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "").strip()

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DOWNLOAD_DIR = os.path.join(BASE_DIR, "downloads")
CACHE_DIR = os.path.join(BASE_DIR, "cache")
MEDIA_DB_PATH = os.path.join(CACHE_DIR, "file_ids.json")

# Diskdagi fayl keshi 2 soat saqlanadi. Qayta so'rovlar asosan Telegram
# file_id keshidan yuboriladi, disk esa bepul hostingda kichik.
CACHE_TIME = 60 * 60 * 2

# Telegram file_id keshi 30 kun saqlanadi
FILE_ID_TIME = 60 * 60 * 24 * 30

# Bir foydalanuvchi bir vaqtda nechta so'rov bajara oladi
MAX_USER_JOBS = 2

# Telegram Bot API cheklovlari
MAX_UPLOAD_SIZE = 50 * 1024 * 1024
SAFE_UPLOAD_SIZE = 48 * 1024 * 1024
MAX_PHOTO_SIZE = 10 * 1024 * 1024

# Video sifati: qisqa tomoni shu qiymatdan oshmaydi (720p)
MAX_VIDEO_SIDE = 720

# YouTube havolasi kelganda tanlanadigan sifatlar
VIDEO_QUALITIES = {"360": 360, "720": 720}
DEFAULT_QUALITY = "720"

# Ovozli xabar: shuncha soniyasi tekshiriladi
VOICE_MAX_SECONDS = 30
VOICE_MAX_FILE = 20 * 1024 * 1024

# Dumaloq video: Telegram 1 daqiqagacha va kvadrat shaklda qabul qiladi
ROUND_MAX_SECONDS = 60
ROUND_SIZE = 384

# Bot foydalanuvchidan 20 MB dan katta faylni yuklab ololmaydi (Bot API cheklovi)
MAX_INCOMING_FILE = 20 * 1024 * 1024

# Qo'shiq matni (lrclib.net — ochiq, kalitsiz baza)
LYRICS_API = "https://lrclib.net/api"
HTTP_USER_AGENT = "InstaSaveGet-Bot/1.0"
TELEGRAM_TEXT_LIMIT = 4000

# Musiqa
MAX_AUDIO_DURATION = 30 * 60
AUDIO_BITRATE = "192"

# Qidiruv
SEARCH_PAGE_SIZE = 10
SEARCH_MAX_RESULTS = 30
SEARCH_CACHE_TIME = 30 * 60
SEARCH_CACHE_LIMIT = 500
MAX_QUERY_LENGTH = 100
SEARCH_PREFIX = "🔎 "

# Oddiy rasm havolasi uchun cheklovlar
MAX_IMAGE_SIZE = 20 * 1024 * 1024
MAX_REDIRECTS = 3

VIDEO_EXTENSIONS = (".mp4", ".mkv", ".webm", ".mov", ".avi")
PHOTO_EXTENSIONS = (".jpg", ".jpeg", ".png", ".webp")
IMAGE_LINK_EXTENSIONS = PHOTO_EXTENSIONS + (".gif", ".bmp")
TEMP_EXTENSIONS = (".part", ".ytdl", ".tmp")

PLATFORM_HOSTS = {
    "instagram": ("instagram.com", "instagr.am"),
    "youtube": ("youtube.com", "youtu.be"),
    "facebook": ("facebook.com", "fb.watch", "fb.com"),
    "tiktok": ("tiktok.com",),
    "pinterest": ("pinterest.com", "pin.it"),
    "x": ("x.com", "twitter.com"),
}

# Bir nechta rasm yoki videodan iborat post bo'lishi mumkin bo'lgan saytlar
ALBUM_PLATFORMS = ("instagram", "x")

# Telegram albomida ko'pi bilan 10 ta element bo'ladi
MAX_ALBUM_ITEMS = 10

URL_PATTERN = re.compile(r"https?://\S+", re.IGNORECASE)
YOUTUBE_ID_PATTERN = re.compile(r"^[\w-]{11}$")
YOUTUBE_PATH_PATTERN = re.compile(r"^/(?:shorts|live|embed|v)/([\w-]{11})(?:/|$)")
X_STATUS_PATTERN = re.compile(r"^/(?:([^/]+)|i(?:/web)?)/status(?:es)?/(\d+)")
PINTEREST_HOST_PATTERN = re.compile(r"(?:^|\.)pinterest\.[a-z]{2,3}(?:\.[a-z]{2})?$")
CACHE_KEY_PATTERN = re.compile(r"^[0-9a-f]{32}$")

# Foydalanuvchilar ro'yxati va statistika: kesh tozalanganda o'chmasligi uchun alohida papkada
DATA_DIR = os.path.join(BASE_DIR, "data")
STATS_PATH = os.path.join(DATA_DIR, "stats.json")

os.makedirs(DOWNLOAD_DIR, exist_ok=True)
os.makedirs(CACHE_DIR, exist_ok=True)
os.makedirs(DATA_DIR, exist_ok=True)

# Windows konsoli emoji yoki boshqa alifbodagi harflarni chiqara olmasa,
# log yozish xato bermasin
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(errors="backslashreplace")

logging.basicConfig(
    format="%(asctime)s | %(levelname)s | %(message)s",
    level=logging.INFO,
)
logging.getLogger("httpx").setLevel(logging.WARNING)
log = logging.getLogger("instasave")

ytdlp_log = logging.getLogger("yt_dlp")
ytdlp_log.setLevel(logging.CRITICAL)


# =========================================================
# TASHQI DASTURLAR (ffmpeg, deno)
# =========================================================

def find_tool(name: str):
    """Dasturni PATH'dan yoki joriy Python muhitidan qidiradi."""
    path = shutil.which(name)

    if path:
        return path

    scripts_dir = sysconfig.get_path("scripts")

    for filename in (name + ".exe", name):
        candidate = os.path.join(scripts_dir, filename)

        if os.path.isfile(candidate):
            return candidate

    return None


def find_ffmpeg():
    path = find_tool("ffmpeg")

    if path:
        return path

    try:
        import imageio_ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe()

    except Exception:
        return None


# ffmpeg: video va ovozni birlashtirish hamda MP3 ga o'tkazish uchun
FFMPEG_PATH = find_ffmpeg()

# deno: YouTube himoyasini yechish uchun yt-dlp talab qiladi
DENO_PATH = find_tool("deno")


# =========================================================
# XATO TURLARI
# =========================================================

ERROR_TEXTS = {
    "private": (
        "🔒 Bu video yopiq yoki kirish talab qiladi.\n"
        "Bot faqat ochiq videolarni yuklay oladi."
    ),
    "restricted": (
        "🚫 Instagram bu postni ko'rsatmadi.\n"
        "Post o'chirilgan, profil yopiq yoki Instagram vaqtinchalik "
        "cheklov qo'ygan bo'lishi mumkin. Havolani tekshirib, "
        "birozdan keyin qayta urinib ko'ring."
    ),
    "not_found": (
        "🔍 Media topilmadi.\n"
        "Havola noto'g'ri yoki video o'chirilgan bo'lishi mumkin."
    ),
    "rate_limit": (
        "🚦 Sayt vaqtinchalik cheklov qo'ydi.\n"
        "Bir necha daqiqadan keyin qayta urinib ko'ring."
    ),
    "too_big": (
        "📦 Video eng past sifatda ham 50 MB dan katta.\n"
        "Telegram botlarga bunday faylni yuborishga ruxsat bermaydi."
    ),
    "too_long": (
        "⏱ Bu audio 30 daqiqadan uzun.\n"
        "Bot faqat 30 daqiqagacha bo'lgan musiqani yuboradi."
    ),
    "geo_blocked": (
        "🌍 Sayt bu postni bot serveri joylashgan mamlakatga ko'rsatmayapti.\n"
        "Boshqa post bilan urinib ko'ring."
    ),
    "youtube_check": (
        "🤖 YouTube bu videoni bot serveriga bermadi.\n"
        "Qo'shiq nomini yozib, ro'yxatdan boshqa variantini tanlab ko'ring."
    ),
    "no_audio": "🔇 Bu videoda ovoz yo'q.",
    "live": "🔴 Jonli efirni yuklab bo'lmaydi.",
    "unknown": (
        "❌ Yuklab bo'lmadi.\n"
        "Iltimos, keyinroq qayta urinib ko'ring."
    ),
}

GENERIC_ERROR_TEXT = "❌ Xatolik yuz berdi.\n\nIltimos, keyinroq qayta urinib ko'ring."

BUSY_TEXT = "⏳ Oldingi so'rovlaringiz hali bajarilmoqda. Biroz kuting."

EXPIRED_TEXT = "Bu xabar eskirgan. So'rovni qaytadan yuboring."

SUPPORTED_SITES_TEXT = "Instagram, YouTube, TikTok, Facebook, Pinterest yoki X (Twitter)"

UNSUPPORTED_SITE_TEXT = (
    "❌ Bu sayt qo'llab-quvvatlanmaydi.\n\n"
    f"{SUPPORTED_SITES_TEXT} havolasini yuboring "
    "yoki qo'shiq nomini yozing."
)

NOT_A_VIDEO_TEXT = (
    "🔗 Bu havola aynan videoga olib bormaydi.\n\n"
    "Kanal yoki pleylist emas, videoning o'z havolasini yuboring."
)

START_TEXT = (
    "👋 Assalomu alaykum!\n\n"
    "📥 Men video va musiqa yuklab beraman.\n\n"
    f"🎬 Video va rasm: {SUPPORTED_SITES_TEXT} havolasini yuboring.\n"
    "🎵 Musiqa: video tagidagi «🎵 Musiqa» tugmasini bosing.\n"
    "⚪️ Dumaloq video: menga oddiy video yuboring yoki yuklangan video "
    "tagidagi «⚪️ Dumaloq» tugmasini bosing (1 daqiqagacha).\n"
    "🔎 Qidiruv: ijrochi ismi, qo'shiq nomi yoki matnidan parcha yozing."
)


class DownloadFailed(Exception):
    """Yuklash amalga oshmadi; reason — ERROR_TEXTS kalitlaridan biri."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


RATE_LIMIT_PATTERN = re.compile(
    r"\brate[- ]?limit|http error 429|too many requests|try again later",
)


def classify_download_error(message: str) -> str:
    text = message.lower()

    # Faqat aniq iboralar qidiriladi: post raqamining o'zida ham 429 yoki 404 uchrashi mumkin
    rate_limited = bool(RATE_LIMIT_PATTERN.search(text))

    # Instagram ko'pincha ikkala sababni bitta xabarda aytadi
    if "login" in text and rate_limited:
        return "restricted"

    # O'chirilgan va yopiq postlar uchun Instagram bir xil javob beradi
    if "empty media response" in text:
        return "restricted"

    # TikTok va boshqalar postni ba'zi mamlakatlar yoki serverlar uchun yopadi
    if any(word in text for word in (
        "ip address is blocked", "not available in your country", "geo restrict", "geo-restrict",
    )):
        return "geo_blocked"

    # YouTube server manzilini shubhali deb topganda shunday javob beradi
    if "not a bot" in text:
        return "youtube_check"

    if any(word in text for word in (
        "login", "sign in", "private", "cookies", "authentic", "registered users",
    )):
        return "private"

    if rate_limited:
        return "rate_limit"

    if any(word in text for word in (
        "http error 404", "not found", "unsupported url", "unavailable", "no video",
    )):
        return "not_found"

    return "unknown"


# =========================================================
# HAVOLALAR BILAN ISHLASH
# =========================================================

def extract_url(text: str):
    """Xabar ichidan birinchi havolani ajratib oladi."""
    match = URL_PATTERN.search(text)

    if not match:
        return None

    url = match.group(0).rstrip(".,)!")

    try:
        urlsplit(url)
    except ValueError:
        return None

    return url


def bare_host(url_parts) -> str:
    """www., m. kabi old qo'shimchalarsiz domen nomi."""
    host = (url_parts.hostname or "").lower()

    for prefix in ("www.", "m.", "mobile.", "web.", "music."):
        if host.startswith(prefix):
            return host[len(prefix):]

    return host


def detect_platform(url: str):
    host = (urlsplit(url).hostname or "").lower()

    for platform, hosts in PLATFORM_HOSTS.items():
        if any(host == h or host.endswith("." + h) for h in hosts):
            return platform

    # pinterest.ca, pinterest.co.uk kabi mamlakat domenlari
    if PINTEREST_HOST_PATTERN.search(host):
        return "pinterest"

    return None


def normalize_simple_url(url: str) -> str:
    """Faqat manzil yo'lini qoldiradi: ?utm=..., ?is_from_webapp=... kabilar olib tashlanadi."""
    parts = urlsplit(url.strip())
    host = (parts.hostname or "").lower()

    return urlunsplit(("https", host, parts.path.rstrip("/") or "/", "", ""))


def normalize_x_url(url: str):
    """twitter.com, mobile.twitter.com, x.com havolalarini bitta ko'rinishga keltiradi."""
    match = X_STATUS_PATTERN.match(urlsplit(url.strip()).path)

    if not match:
        return None

    user = match.group(1) or "i"
    return f"https://x.com/{user}/status/{match.group(2)}"


def normalize_instagram_url(url: str) -> str:
    """?igsh=... kabi qo'shimchalarni olib tashlaydi."""
    parts = urlsplit(url.strip())
    host = (parts.hostname or "").lower()

    if host.startswith("www."):
        host = host[4:]

    return urlunsplit(("https", host, parts.path.rstrip("/"), "", ""))


def youtube_video_id(url: str):
    parts = urlsplit(url.strip())
    host = bare_host(parts)

    if host == "youtu.be":
        candidate = parts.path.strip("/").split("/")[0]

    elif parts.path.rstrip("/") == "/watch":
        candidate = parse_qs(parts.query).get("v", [""])[0]

    else:
        match = YOUTUBE_PATH_PATTERN.match(parts.path)
        candidate = match.group(1) if match else ""

    return candidate if YOUTUBE_ID_PATTERN.match(candidate) else None


def youtube_watch_url(video_id: str) -> str:
    return f"https://www.youtube.com/watch?v={video_id}"


def normalize_facebook_url(url: str) -> str:
    parts = urlsplit(url.strip())
    host = bare_host(parts)

    if host == "facebook.com":
        host = "www.facebook.com"

    # Faqat videoni aniqlaydigan parametrlar qoldiriladi
    query = parse_qs(parts.query)
    kept = {
        name: query[name][0]
        for name in ("v", "story_fbid", "id", "fbid")
        if name in query
    }

    return urlunsplit(("https", host, parts.path, urlencode(kept), ""))


def normalize_url(url: str, platform: str):
    """Bitta video turli havolalar bilan kelsa ham bir xil ko'rinishga keltiradi.

    Havola videoga olib bormasa (masalan, YouTube kanali) None qaytaradi.
    """
    if platform == "instagram":
        return normalize_instagram_url(url)

    if platform == "youtube":
        video_id = youtube_video_id(url)
        return youtube_watch_url(video_id) if video_id else None

    if platform == "facebook":
        return normalize_facebook_url(url)

    if platform in ("tiktok", "pinterest"):
        return normalize_simple_url(url)

    if platform == "x":
        return normalize_x_url(url)

    return None


def is_image_link(url: str) -> bool:
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    path = parts.path.lower()

    return (
        path.endswith(IMAGE_LINK_EXTENSIONS)
        or host == "i.imgur.com"
        or host.endswith("ibb.co")
    )


def is_public_host(url: str) -> bool:
    """Havola ichki tarmoqqa (localhost, 192.168.x.x ...) ishora qilmasligini tekshiradi."""
    parts = urlsplit(url)

    if parts.scheme not in ("http", "https") or not parts.hostname:
        return False

    try:
        infos = socket.getaddrinfo(parts.hostname, None)
    except socket.gaierror:
        return False

    for info in infos:
        address = ipaddress.ip_address(info[4][0])

        if not address.is_global:
            return False

    return True


def get_cache_key(url: str) -> str:
    return hashlib.md5(url.encode("utf-8")).hexdigest()


# =========================================================
# MATN YORDAMCHILARI
# =========================================================

def clean_query(text: str) -> str:
    """Qidiruv so'rovini bir qatorga keltiradi va uzunligini cheklaydi."""
    return " ".join(text.split())[:MAX_QUERY_LENGTH].strip()


def shorten(text: str, limit: int) -> str:
    text = " ".join(str(text).split())

    if len(text) <= limit:
        return text

    return text[: limit - 1].rstrip() + "…"


def format_duration(seconds) -> str:
    minutes, seconds = divmod(int(seconds), 60)
    hours, minutes = divmod(minutes, 60)

    if hours:
        return f"{hours}:{minutes:02}:{seconds:02}"

    return f"{minutes}:{seconds:02}"


def describe_media(info) -> dict:
    """yt-dlp ma'lumotidan audio uchun nom, ijrochi va davomiylikni oladi."""
    info = info or {}

    title = str(info.get("track") or info.get("title") or "").strip()
    performer = str(
        info.get("artist") or ", ".join(info.get("artists") or [])
    ).strip()

    # "Ijrochi - Qo'shiq" ko'rinishidagi nomni ikkiga ajratamiz
    if not performer and " - " in title:
        performer, title = (part.strip() for part in title.split(" - ", 1))

    if not performer:
        performer = str(info.get("uploader") or info.get("channel") or "").strip()

    return {
        "title": shorten(title, 64) or "Audio",
        "performer": shorten(performer, 64),
        "duration": int(info.get("duration") or 0),
    }


def audio_filename(meta: dict, filepath: str) -> str:
    name = meta["title"]

    if meta.get("performer"):
        name = f"{meta['performer']} - {name}"

    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", name).strip()[:80] or "audio"
    return name + os.path.splitext(filepath)[1]


# =========================================================
# MEDIA BAZASI (TELEGRAM FILE_ID KESHI)
# =========================================================
#
# Telegram bir marta yuklangan faylni o'z serverida saqlaydi.
# file_id ni eslab qolsak, keyingi safar faylni qayta yuklamasdan
# bir zumda yuboramiz.
#
# Har bir yozuv: url, kind, file_id (video), audio_id (musiqa),
# title, performer, duration, time.

def load_media_db() -> dict:
    try:
        with open(MEDIA_DB_PATH, "r", encoding="utf-8") as file:
            data = json.load(file)

        return data if isinstance(data, dict) else {}

    except FileNotFoundError:
        return {}

    except Exception as error:
        log.warning("Media bazasini o'qib bo'lmadi: %s", error)
        return {}


def save_media_db() -> None:
    try:
        temp_path = MEDIA_DB_PATH + ".tmp"

        with open(temp_path, "w", encoding="utf-8") as file:
            json.dump(media_db, file, ensure_ascii=False)

        os.replace(temp_path, MEDIA_DB_PATH)

    except Exception as error:
        log.warning("Media bazasini saqlab bo'lmadi: %s", error)


def update_media(key: str, **fields) -> None:
    """Yozuvni yangilaydi; None berilgan maydon o'chiriladi."""
    entry = media_db.setdefault(key, {})

    for name, value in fields.items():
        if value is None:
            entry.pop(name, None)
        else:
            entry[name] = value

    entry["time"] = time.time()
    save_media_db()


# =========================================================
# STATISTIKA
# =========================================================
#
# Faqat Telegram ID, birinchi va oxirgi kirish vaqti saqlanadi:
# ism, telefon yoki xabar matnlari yozilmaydi.

STATS_DAYS = 30

# Admin oynasi uchun: oxirgi yuklashlar va eng ko'p yuklanganlar
RECENT_LIMIT = 100
TOP_LIMIT = 500


class Stats:
    def __init__(self, path: str):
        self.path = path
        self.data = {"users": {}, "counts": {}, "daily": {}, "recent": [], "top": {}}

        try:
            with open(path, "r", encoding="utf-8") as file:
                loaded = json.load(file)

            if isinstance(loaded, dict):
                for name, default in self.data.items():
                    if isinstance(loaded.get(name), type(default)):
                        self.data[name] = loaded[name]

        except FileNotFoundError:
            pass

        except Exception as error:
            log.warning("Statistikani o'qib bo'lmadi: %s", error)

    def save(self) -> None:
        try:
            temp_path = self.path + ".tmp"

            with open(temp_path, "w", encoding="utf-8") as file:
                json.dump(self.data, file)

            os.replace(temp_path, self.path)

        except Exception as error:
            log.warning("Statistikani saqlab bo'lmadi: %s", error)

    @staticmethod
    def today() -> str:
        return datetime.now(LOCAL_TZ).strftime("%Y-%m-%d")

    def touch(self, user_id) -> None:
        """Foydalanuvchi botdan foydalandi."""
        if user_id is None:
            return

        now = int(time.time())
        user = self.data["users"].setdefault(str(user_id), {"first": now})

        # Bir soat ichida qayta yozmaslik uchun: har xabarda diskka yozilmasin
        is_new = "last" not in user
        changed = is_new or user.pop("blocked", False) or now - user["last"] > 3600
        user["last"] = now

        if is_new:
            self.count("new_users")
        elif changed:
            self.save()

    def count(self, name: str, save: bool = True) -> None:
        counts = self.data["counts"]
        counts[name] = counts.get(name, 0) + 1

        daily = self.data["daily"]
        day = daily.setdefault(self.today(), {})
        day[name] = day.get(name, 0) + 1

        # Eski kunlar o'chiriladi
        for old in sorted(daily)[:-STATS_DAYS]:
            daily.pop(old, None)

        if save:
            self.save()

    def add_download(self, platform: str, kind: str, url: str, title: str, performer: str) -> None:
        """Qaysi video yoki qo'shiq yuklanganini yozadi. Kim yuklagani yozilmaydi."""
        now = int(time.time())
        item = {"platform": platform, "kind": kind, "url": url, "title": title, "performer": performer}

        recent = self.data["recent"]
        recent.append({**item, "t": now})
        del recent[:-RECENT_LIMIT]

        top = self.data["top"]
        record = top.setdefault(f"{kind} {url}", {"count": 0})
        record.update(item, last=now)
        record["count"] += 1

        if len(top) > TOP_LIMIT:
            for name, _ in sorted(top.items(), key=lambda pair: (pair[1]["count"], pair[1]["last"]))[:len(top) - TOP_LIMIT]:
                top.pop(name, None)

        self.save()

    def mark_blocked(self, user_id) -> None:
        user = self.data["users"].get(str(user_id))

        if user is not None and not user.get("blocked"):
            user["blocked"] = True

    def user_ids(self, include_blocked=False) -> list:
        return [
            int(user_id) for user_id, user in self.data["users"].items()
            if include_blocked or not user.get("blocked")
        ]

    def report(self) -> str:
        now = time.time()
        users = self.data["users"].values()
        counts = self.data["counts"]
        today = self.data["daily"].get(self.today(), {})

        def active(seconds):
            return sum(1 for user in users if now - user.get("last", 0) <= seconds)

        def number(value):
            return f"{value:,}".replace(",", " ")

        platforms = sorted(
            ((name.split(":", 1)[1], value) for name, value in counts.items()
             if name.startswith("download:")),
            key=lambda item: -item[1],
        )
        platform_lines = "\n".join(
            f"   • {PLATFORM_NAMES.get(name, name)}: {number(value)}"
            for name, value in platforms
        ) or "   • hali yo'q"

        def today_value(name):
            if name == "download":
                return sum(v for k, v in today.items() if k.startswith("download:"))
            return today.get(name, 0)

        blocked = sum(1 for user in users if user.get("blocked"))

        return (
            "📊 Statistika\n\n"
            f"👥 Foydalanuvchilar: {number(len(self.data['users']))}\n"
            f"   • bugun yangi: {number(today_value('new_users'))}\n"
            f"   • 24 soatda faol: {number(active(86400))}\n"
            f"   • 7 kunda faol: {number(active(7 * 86400))}\n"
            f"   • botni bloklagan: {number(blocked)}\n\n"
            f"📥 Yuklashlar: {number(sum(v for _, v in platforms))} "
            f"(bugun {number(today_value('download'))})\n"
            f"{platform_lines}\n\n"
            f"🎵 Musiqa: {number(counts.get('audio', 0))} "
            f"(bugun {number(today_value('audio'))})\n"
            f"🔎 Qidiruv: {number(counts.get('search', 0))} "
            f"(bugun {number(today_value('search'))})\n"
            f"🎙 Ovozli qidiruv: {number(counts.get('voice', 0))}\n"
            f"📝 Qo'shiq matni: {number(counts.get('lyrics', 0))}\n"
            f"⚪️ Dumaloq video: {number(counts.get('round', 0))}"
        )


KIND_ICONS = {"video": "🎬", "album": "🖼", "photo": "🖼", "audio": "🎵", "image": "🖼"}


def record_download(platform: str, kind: str, url: str, key: str = None) -> None:
    entry = (media_db.get(key) or {}) if key else {}

    if kind == "video" and entry.get("album"):
        kind = "album"
    elif kind == "video" and entry.get("kind") == "photo":
        kind = "photo"

    stats.count("audio" if kind == "audio" else f"download:{platform}", save=False)
    stats.add_download(
        platform, kind, url, entry.get("title") or "", entry.get("performer") or "",
    )


def download_label(item: dict) -> str:
    title = item.get("title") or ""
    performer = item.get("performer") or ""

    if performer and title and performer.lower() not in title.lower():
        title = f"{performer} — {title}"

    return shorten(title or "nomsiz", 60)


def download_line(item: dict) -> str:
    icon = KIND_ICONS.get(item.get("kind"), "📥")
    site = PLATFORM_NAMES.get(item.get("platform"), item.get("platform") or "")
    link = f'<a href="{html.escape(item.get("url") or "", quote=True)}">{html.escape(download_label(item), quote=False)}</a>'
    return f"{icon} {html.escape(site, quote=False)} · {link}"


def recent_report(limit: int = 20) -> str:
    items = stats.data["recent"][-limit:][::-1]

    if not items:
        return "🕒 Hali hech narsa yuklanmagan."

    lines = [f"🕒 Oxirgi {len(items)} ta yuklash\n"]

    for number, item in enumerate(items, 1):
        when = datetime.fromtimestamp(item.get("t", 0), LOCAL_TZ).strftime("%d.%m %H:%M")
        lines.append(f"{number}. {when} · {download_line(item)}")

    return "\n".join(lines)


def top_report(limit: int = 15) -> str:
    items = sorted(
        stats.data["top"].values(),
        key=lambda record: (-record.get("count", 0), -record.get("last", 0)),
    )[:limit]

    if not items:
        return "🔥 Hali hech narsa yuklanmagan."

    lines = [f"🔥 Eng ko'p yuklangan {len(items)} ta\n"]

    for number, item in enumerate(items, 1):
        lines.append(f"{number}. {download_line(item)} — {item.get('count', 0)} marta")

    return "\n".join(lines)


PLATFORM_NAMES = {
    "instagram": "Instagram",
    "youtube": "YouTube",
    "facebook": "Facebook",
    "tiktok": "TikTok",
    "pinterest": "Pinterest",
    "x": "X (Twitter)",
    "image": "Rasm havolasi",
}


# =========================================================
# GLOBAL HOLAT
# =========================================================

media_db = load_media_db()

# So'rov matni -> (vaqt, natijalar)
search_cache = {}

stats = Stats(STATS_PATH)

# Xabar tarqatish uchun keyingi xabarini kutayotgan adminlar
awaiting_broadcast = set()

# Fonda ishlayotgan vazifalar (xotiradan o'chib ketmasligi uchun havolasi saqlanadi)
background_tasks = set()


class KeyedLocks:
    """Har bir kalit uchun alohida lock; ishlatib bo'lingach o'chiriladi."""

    def __init__(self):
        self._entries = {}

    @asynccontextmanager
    async def hold(self, key: str):
        entry = self._entries.setdefault(key, [asyncio.Lock(), 0])
        entry[1] += 1

        try:
            async with entry[0]:
                yield
        finally:
            entry[1] -= 1

            if entry[1] == 0:
                self._entries.pop(key, None)


class UserJobs:
    """Bir foydalanuvchining bir vaqtdagi so'rovlari sonini cheklaydi."""

    def __init__(self, limit: int):
        self.limit = limit
        self.active = {}

    def start(self, user_id) -> bool:
        count = self.active.get(user_id, 0)

        if count >= self.limit:
            return False

        self.active[user_id] = count + 1
        return True

    def finish(self, user_id) -> None:
        count = self.active.get(user_id, 0) - 1

        if count > 0:
            self.active[user_id] = count
        else:
            self.active.pop(user_id, None)


locks = KeyedLocks()
user_jobs = UserJobs(MAX_USER_JOBS)


# =========================================================
# DISK KESHI
# =========================================================

def find_cached_file(name: str):
    """Keshdan `name.<kengaytma>` faylini qaytaradi, bo'lmasa None.

    Video uchun name — kesh kaliti, audio uchun — kalit + "_audio".
    """
    try:
        for filename in os.listdir(CACHE_DIR):
            stem, extension = os.path.splitext(filename)

            # yt-dlp vaqtinchalik fayllari (kalit.f137.mp4, kalit.mp4.part) o'tkazib yuboriladi
            if stem != name or extension.lower() in TEMP_EXTENSIONS:
                continue

            filepath = os.path.join(CACHE_DIR, filename)

            if not os.path.isfile(filepath):
                continue

            if time.time() - os.path.getmtime(filepath) < CACHE_TIME:
                return filepath

            remove_file(filepath)

    except OSError as error:
        log.warning("Keshni tekshirib bo'lmadi: %s", error)

    return None


def remove_file(filepath: str) -> None:
    try:
        os.remove(filepath)
    except OSError as error:
        log.warning("Faylni o'chirib bo'lmadi (%s): %s", filepath, error)


def clean_old_cache() -> None:
    now = time.time()

    for filename in os.listdir(CACHE_DIR):
        filepath = os.path.join(CACHE_DIR, filename)

        if filepath == MEDIA_DB_PATH or not os.path.isfile(filepath):
            continue

        if now - os.path.getmtime(filepath) > CACHE_TIME:
            remove_file(filepath)
            log.info("Eski kesh o'chirildi: %s", filename)

    expired = [
        key for key, entry in media_db.items()
        if now - entry.get("time", 0) > FILE_ID_TIME
    ]

    for key in expired:
        media_db.pop(key, None)

    if expired:
        save_media_db()

    for query, (saved_at, _) in list(search_cache.items()):
        if now - saved_at > SEARCH_CACHE_TIME:
            search_cache.pop(query, None)


# =========================================================
# YT-DLP SOZLAMALARI
# =========================================================

def base_ydl_opts() -> dict:
    opts = {
        "quiet": True,
        "no_warnings": True,
        # yt-dlp xatoni o'zi chop etmasin, uni biz log qilamiz
        "logger": ytdlp_log,
        "noplaylist": True,
        "restrictfilenames": True,
        "retries": 2,
        "fragment_retries": 2,
        "socket_timeout": 30,
        # Fayl vaqti yuklangan payt bo'lsin, aks holda kesh uni eski deb o'chiradi
        "updatetime": False,
    }

    if FFMPEG_PATH:
        opts["ffmpeg_location"] = FFMPEG_PATH

    if DENO_PATH:
        opts["js_runtimes"] = {"deno": {"path": DENO_PATH}}

    return opts


def skip_live(info, *, incomplete=False):
    """Jonli efir cheksiz davom etadi, shuning uchun yuklanmaydi."""
    return "live" if info.get("is_live") else None


def skip_live_and_images(info, *, incomplete=False):
    """Karuseldagi rasmlarni o'tkazib yuboradi, ularni o'zimiz yuklaymiz.

    Aks holda yt-dlp birinchi rasmda "No video formats found" deb butun
    postni to'xtatadi: yuklash paytida ignore_no_formats_error ishlamaydi.
    """
    if info.get("is_live"):
        return "live"

    if not incomplete and not info.get("url") and not info.get("requested_formats"):
        return "image"

    return None


def skip_live_and_long(info, *, incomplete=False):
    if info.get("is_live"):
        return "live"

    if (info.get("duration") or 0) > MAX_AUDIO_DURATION:
        return "too long"

    return None


def make_youtube_selector(state: dict, max_side: int = MAX_VIDEO_SIDE):
    """50 MB ga sig'adigan eng yaxshi YouTube sifatini tanlaydi.

    YouTube yuqori sifatda video va ovozni alohida beradi, shuning uchun
    ularning umumiy hajmini hisoblab, ffmpeg bilan birlashtiramiz.
    """

    def has_video(fmt) -> bool:
        return fmt.get("vcodec") not in (None, "none")

    def has_audio(fmt) -> bool:
        return fmt.get("acodec") not in (None, "none")

    def size_of(fmt):
        return fmt.get("filesize") or fmt.get("filesize_approx")

    def short_side(fmt) -> int:
        width, height = fmt.get("width"), fmt.get("height")

        if width and height:
            return min(width, height)

        return height or 0

    def quality(candidate):
        video = candidate[0]
        return (short_side(video), video.get("tbr") or 0)

    def selector(ctx):
        # Formatlar yomondan yaxshiga qarab tartiblangan
        direct = [
            fmt for fmt in ctx.get("formats") or []
            if fmt.get("protocol") in ("https", "http")
        ]

        audios = [
            fmt for fmt in direct
            if has_audio(fmt) and not has_video(fmt) and fmt.get("ext") == "m4a"
        ]
        best_audio = audios[-1] if audios else None

        # Har bir nomzod: (video, yuklanadigan qismlar, umumiy hajm)
        candidates = []

        for fmt in direct:
            if (
                not has_video(fmt)
                or fmt.get("ext") != "mp4"
                or short_side(fmt) > max_side
            ):
                continue

            if has_audio(fmt):
                candidates.append((fmt, [fmt], size_of(fmt)))

            elif best_audio and FFMPEG_PATH:
                video_size, audio_size = size_of(fmt), size_of(best_audio)
                total = video_size + audio_size if video_size and audio_size else None
                candidates.append((fmt, [fmt, best_audio], total))

        fitting = [c for c in candidates if c[2] and c[2] <= SAFE_UPLOAD_SIZE]
        unknown = [c for c in candidates if not c[2]]

        # H.264 (avc1) hamma qurilmada ochiladi, shuning uchun u afzal
        compatible = [
            c for c in fitting
            if str(c[0].get("vcodec", "")).startswith("avc1")
        ]

        if compatible or fitting:
            choice = max(compatible or fitting, key=quality)

        elif unknown:
            choice = max(unknown, key=quality)

        else:
            state["too_big"] = bool(candidates)
            return

        parts = choice[1]

        if len(parts) == 1:
            yield parts[0]
            return

        video, audio = parts

        yield {
            "format_id": f"{video['format_id']}+{audio['format_id']}",
            "ext": "mp4",
            "requested_formats": [video, audio],
            "protocol": f"{video['protocol']}+{audio['protocol']}",
        }

    return selector


# =========================================================
# VIDEO YUKLASH
# =========================================================

def best_image_url(entry):
    """yt-dlp ro'yxatidagi eng katta rasmning manzili (rasmli postlar uchun)."""
    candidates = [
        ((thumb.get("width") or 0) * (thumb.get("height") or 0), position, thumb["url"])
        for position, thumb in enumerate(entry.get("thumbnails") or [])
        if thumb.get("url")
    ]

    # O'lchami bir xil bo'lsa, yt-dlp ro'yxatda keyinroq turgani yaxshiroq
    return max(candidates)[2] if candidates else None


def save_image_sync(image_url: str, name: str, headers=None) -> str:
    """Rasmni keshga `name.<kengaytma>` nomi bilan saqlaydi."""
    with requests.get(
        image_url,
        headers={"User-Agent": "Mozilla/5.0", **(headers or {})},
        timeout=30,
        stream=True,
    ) as response:
        response.raise_for_status()

        content_type = response.headers.get("Content-Type", "").lower()
        extension = {"image/png": ".png", "image/webp": ".webp"}.get(
            content_type.split(";")[0].strip(), ".jpg",
        )

        target = os.path.join(CACHE_DIR, name + extension)
        temp_path = target + ".part"
        size = 0

        try:
            with open(temp_path, "wb") as file:
                for chunk in response.iter_content(chunk_size=64 * 1024):
                    size += len(chunk)

                    if size > MAX_PHOTO_SIZE:
                        raise DownloadFailed("too_big")

                    file.write(chunk)

        except BaseException:
            if os.path.exists(temp_path):
                remove_file(temp_path)
            raise

    os.replace(temp_path, target)
    return target


def download_post_sync(url: str, key: str, platform: str, max_side: int = MAX_VIDEO_SIDE):
    """Postdagi video va rasmlarni keshga yuklaydi.

    (elementlar, audio ma'lumoti) qaytaradi; har bir element — (fayl yo'li, turi).
    Oddiy postda bitta element bo'ladi, karuselda esa 10 tagacha.
    """
    state = {}
    album = platform in ALBUM_PLATFORMS

    # Rasmli postlar faqat shu saytlarda bo'ladi. Boshqalarida "format yo'q"
    # xatosini yashirsak, yopiq video o'rniga uning muqovasi yuborilib qolardi.
    allow_images = platform in ("instagram", "x", "pinterest")

    opts = base_ydl_opts()
    opts.update({
        "format": (
            make_youtube_selector(state, max_side)
            if platform == "youtube"
            else "b[ext=mp4]/bv*[ext=mp4]+ba[ext=m4a]/b/bv*+ba"
        ),
        # Karusel elementlari: kalit_1.mp4, kalit_2.mp4 ...; oddiy post: kalit.mp4
        "outtmpl": os.path.join(CACHE_DIR, key + "%(playlist_index&_{}|)s.%(ext)s"),
        "merge_output_format": "mp4",
        "max_filesize": MAX_UPLOAD_SIZE,
        "match_filter": skip_live_and_images if allow_images else skip_live,
        "noplaylist": not album,
        "playlist_items": f"1-{MAX_ALBUM_ITEMS}",
        "ignore_no_formats_error": allow_images,
    })

    log.info("Yuklanmoqda (%s): %s", platform, url)

    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=True) or {}

    except yt_dlp.utils.DownloadError as error:
        if state.get("too_big"):
            raise DownloadFailed("too_big") from error

        log.warning("Yuklash xatosi (%s): %s", url, error)
        raise DownloadFailed(classify_download_error(str(error))) from error

    if info.get("is_live"):
        raise DownloadFailed("live")

    is_playlist = info.get("_type") == "playlist"
    entries = [entry for entry in (info.get("entries") or []) if entry] if is_playlist else [info]

    items = []
    too_big = 0

    for position, entry in enumerate(entries[:MAX_ALBUM_ITEMS], 1):
        name = f"{key}_{entry.get('playlist_index') or position}" if is_playlist else key
        filepath = find_cached_file(name)

        if filepath:
            if os.path.getsize(filepath) > MAX_UPLOAD_SIZE:
                remove_file(filepath)
                too_big += 1
                continue

            items.append((filepath, detect_kind(filepath)))
            continue

        if entry.get("formats"):
            # Video bor edi, lekin yuklanmadi: odatda hajm cheklovidan oshgani uchun
            too_big += 1
            continue

        image_url = best_image_url(entry) if allow_images else None

        if not image_url:
            continue

        try:
            filepath = save_image_sync(image_url, name, entry.get("http_headers"))
        except DownloadFailed:
            too_big += 1
            continue
        except requests.RequestException as error:
            log.warning("Rasmni yuklab bo'lmadi (%s): %s", url, error)
            continue

        items.append((filepath, "photo"))

    if not items:
        raise DownloadFailed("too_big" if too_big else "not_found")

    log.info("Yuklandi: %d ta element (%s)", len(items), url)
    return items, describe_media(entries[0] if entries else info)


# =========================================================
# MUSIQA (AUDIO)
# =========================================================

def extract_audio_sync(video_path: str, key: str) -> str:
    """Keshdagi videoning ovozini MP3 qilib ajratadi (tarmoqsiz)."""
    target = os.path.join(CACHE_DIR, key + "_audio.mp3")
    temp_path = target + ".part"

    command = [
        FFMPEG_PATH, "-y", "-loglevel", "error",
        "-i", video_path,
        "-vn",
        "-c:a", "libmp3lame", "-b:a", AUDIO_BITRATE + "k",
        "-f", "mp3", temp_path,
    ]

    try:
        result = subprocess.run(command, capture_output=True, timeout=300)

    except (OSError, subprocess.TimeoutExpired) as error:
        log.warning("ffmpeg ishga tushmadi: %s", error)
        raise DownloadFailed("unknown") from error

    if (
        result.returncode != 0
        or not os.path.isfile(temp_path)
        or os.path.getsize(temp_path) == 0
    ):
        if os.path.exists(temp_path):
            remove_file(temp_path)

        details = result.stderr.decode("utf-8", "replace").strip()[-300:]
        log.warning("Ovozni ajratib bo'lmadi (%s): %s", video_path, details)
        raise DownloadFailed("no_audio")

    os.replace(temp_path, target)
    return target


def download_audio_sync(url: str, key: str):
    """Ovozni manbadan yuklaydi; (fayl yo'li, audio ma'lumoti) qaytaradi."""
    name = key + "_audio"

    opts = base_ydl_opts()
    opts.update({
        "format": "bestaudio[ext=m4a]/bestaudio/best",
        "outtmpl": os.path.join(CACHE_DIR, name + ".%(ext)s"),
        "max_filesize": MAX_UPLOAD_SIZE,
        "match_filter": skip_live_and_long,
    })

    if FFMPEG_PATH:
        opts["postprocessors"] = [{
            "key": "FFmpegExtractAudio",
            "preferredcodec": "mp3",
            "preferredquality": AUDIO_BITRATE,
        }]

    log.info("Musiqa yuklanmoqda: %s", url)

    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=True) or {}

    except yt_dlp.utils.DownloadError as error:
        log.warning("Musiqa yuklash xatosi (%s): %s", url, error)
        raise DownloadFailed(classify_download_error(str(error))) from error

    if info.get("is_live"):
        raise DownloadFailed("live")

    if (info.get("duration") or 0) > MAX_AUDIO_DURATION:
        raise DownloadFailed("too_long")

    filepath = find_cached_file(name)

    if not filepath:
        raise DownloadFailed("not_found")

    if os.path.getsize(filepath) > MAX_UPLOAD_SIZE:
        remove_file(filepath)
        raise DownloadFailed("too_long")

    log.info("Musiqa tayyor: %s", filepath)
    return filepath, describe_media(info)


# =========================================================
# QIDIRUV
# =========================================================

def search_sync(query: str) -> list:
    """YouTube'dan qidiradi; faqat 30 daqiqagacha bo'lgan videolar qoladi."""
    opts = base_ydl_opts()
    opts.update({
        "extract_flat": True,
        "skip_download": True,
    })

    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(
                f"ytsearch{SEARCH_MAX_RESULTS}:{query}",
                download=False,
            ) or {}

    except yt_dlp.utils.DownloadError as error:
        log.warning("Qidiruv xatosi (%s): %s", query, error)
        raise DownloadFailed("unknown") from error

    results = []

    for entry in info.get("entries") or []:
        video_id = str((entry or {}).get("id") or "")
        duration = (entry or {}).get("duration")

        # Davomiyligi yo'q natijalar — jonli efir, kanal yoki pleylist
        if not YOUTUBE_ID_PATTERN.match(video_id) or not duration:
            continue

        if duration > MAX_AUDIO_DURATION:
            continue

        results.append({
            "id": video_id,
            "title": entry.get("title") or "Nomsiz",
            "duration": int(duration),
        })

    return results


async def get_search_results(query: str) -> list:
    cache_key = query.lower()

    async with locks.hold("search:" + cache_key):
        cached = search_cache.get(cache_key)

        if cached and time.time() - cached[0] < SEARCH_CACHE_TIME:
            return cached[1]

        results = await asyncio.to_thread(search_sync, query)

        if len(search_cache) >= SEARCH_CACHE_LIMIT:
            search_cache.clear()

        search_cache[cache_key] = (time.time(), results)
        return results


def build_search_page(query: str, results: list, page: int):
    """Natijalar sahifasi uchun matn va tugmalarni tayyorlaydi."""
    pages = max(1, math.ceil(len(results) / SEARCH_PAGE_SIZE))
    page = min(max(page, 1), pages)

    start = (page - 1) * SEARCH_PAGE_SIZE
    items = results[start:start + SEARCH_PAGE_SIZE]

    # So'rov birinchi qatorda turadi: sahifa almashganda shu yerdan o'qiladi
    lines = [SEARCH_PREFIX + query, ""]

    for number, item in enumerate(items, 1):
        lines.append(
            f"{number}. {shorten(item['title'], 60)} — "
            f"{format_duration(item['duration'])}"
        )

    lines += ["", f"📄 Sahifa {page}/{pages}"]

    number_buttons = [
        InlineKeyboardButton(str(number), callback_data=f"s:{item['id']}")
        for number, item in enumerate(items, 1)
    ]

    rows = [number_buttons[:5], number_buttons[5:]]

    navigation = []

    if page > 1:
        navigation.append(InlineKeyboardButton("⬅️", callback_data=f"pg:{page - 1}"))

    navigation.append(InlineKeyboardButton("❌", callback_data="x"))

    if page < pages:
        navigation.append(InlineKeyboardButton("➡️", callback_data=f"pg:{page + 1}"))

    rows.append(navigation)

    return "\n".join(lines), InlineKeyboardMarkup([row for row in rows if row])


def parse_search_query(text):
    """Natijalar xabarining birinchi qatoridan so'rovni qayta o'qiydi."""
    first_line = (text or "").split("\n", 1)[0]

    if not first_line.startswith(SEARCH_PREFIX):
        return None

    return clean_query(first_line[len(SEARCH_PREFIX):]) or None


# =========================================================
# ODDIY RASM YUKLASH
# =========================================================

def download_image_sync(url: str) -> str:
    session = requests.Session()
    response = None

    try:
        # Har bir yo'naltirishni (redirect) alohida tekshiramiz
        for _ in range(MAX_REDIRECTS + 1):

            if not is_public_host(url):
                raise DownloadFailed("not_found")

            response = session.get(
                url,
                timeout=30,
                stream=True,
                allow_redirects=False,
                headers={"User-Agent": "Mozilla/5.0"},
            )

            if response.is_redirect:
                url = urljoin(url, response.headers.get("Location", ""))
                response.close()
                continue

            break

        else:
            raise DownloadFailed("not_found")

        response.raise_for_status()

        content_type = response.headers.get("Content-Type", "").lower()

        if not content_type.startswith("image/"):
            raise DownloadFailed("not_found")

        extension = os.path.splitext(urlsplit(url).path)[1].lower()

        if extension not in IMAGE_LINK_EXTENSIONS:
            extension = ".jpg"

        # Noyob nom: ikki foydalanuvchining fayli to'qnashmaydi
        filepath = os.path.join(DOWNLOAD_DIR, uuid.uuid4().hex + extension)
        size = 0

        try:
            with open(filepath, "wb") as file:
                for chunk in response.iter_content(chunk_size=64 * 1024):
                    size += len(chunk)

                    if size > MAX_IMAGE_SIZE:
                        raise DownloadFailed("too_big")

                    file.write(chunk)

        except BaseException:
            if os.path.exists(filepath):
                remove_file(filepath)
            raise

        return filepath

    except requests.RequestException as error:
        log.warning("Rasm yuklash xatosi (%s): %s", url, error)
        raise DownloadFailed("not_found") from error

    finally:
        if response is not None:
            response.close()

        session.close()


# =========================================================
# TELEGRAM'GA YUBORISH
# =========================================================

SEND_TIMEOUTS = {"read_timeout": 300, "write_timeout": 300}


def detect_kind(filepath: str) -> str:
    extension = os.path.splitext(filepath)[1].lower()

    if extension in VIDEO_EXTENSIONS:
        return "video"

    if extension in PHOTO_EXTENSIONS and os.path.getsize(filepath) <= MAX_PHOTO_SIZE:
        return "photo"

    return "document"


def music_markup(key: str, kind: str):
    """Video tagidagi «Musiqa» va «Dumaloq» tugmalari."""
    if kind != "video":
        return None

    return InlineKeyboardMarkup([[
        InlineKeyboardButton("🎵 Musiqa", callback_data=f"mus:{key}"),
        InlineKeyboardButton("⚪️ Dumaloq", callback_data=f"rnd:{key}"),
    ]])


async def send_media(bot, chat_id, kind: str, media, caption="✅ Tayyor!", markup=None):
    """Media yuboradi va Telegram bergan file_id ni qaytaradi.

    media — ochiq fayl yoki avval saqlangan file_id.
    """
    common = {
        "chat_id": chat_id,
        "caption": caption,
        "reply_markup": markup,
        **SEND_TIMEOUTS,
    }

    if kind == "video":
        sent = await bot.send_video(video=media, supports_streaming=True, **common)
        result = sent.video or sent.animation or sent.document

    elif kind == "photo":
        sent = await bot.send_photo(photo=media, **common)
        result = sent.photo[-1] if sent.photo else sent.document

    else:
        sent = await bot.send_document(document=media, **common)
        result = sent.document or sent.video or sent.animation

    return result.file_id if result else None


async def send_file(bot, chat_id, filepath: str, caption="✅ Tayyor!", markup=None):
    with open(filepath, "rb") as file:
        return await send_media(
            bot, chat_id, detect_kind(filepath), file, caption, markup,
        )


def lyrics_markup(key: str):
    """Musiqa tagidagi «Qo'shiq matni» tugmasi."""
    return InlineKeyboardMarkup([[
        InlineKeyboardButton("📝 Qo'shiq matni", callback_data=f"ly:{key}"),
    ]])


async def send_audio_file(bot, chat_id, filepath: str, meta: dict, markup=None):
    with open(filepath, "rb") as file:
        sent = await bot.send_audio(
            chat_id=chat_id,
            audio=file,
            filename=audio_filename(meta, filepath),
            title=meta["title"],
            performer=meta.get("performer") or None,
            duration=meta.get("duration") or None,
            reply_markup=markup,
            **SEND_TIMEOUTS,
        )

    result = sent.audio or sent.document or sent.voice
    return result.file_id if result else None


async def safe_edit(message, text: str) -> None:
    try:
        await message.edit_text(text)
    except Exception as error:
        log.warning("Xabarni tahrirlab bo'lmadi: %s", error)


async def safe_delete(message) -> None:
    try:
        await message.delete()
    except Exception as error:
        log.warning("Xabarni o'chirib bo'lmadi: %s", error)


async def safe_answer(query, text=None, alert=False) -> None:
    """Tugma bosilganiga javob; eskirgan so'rovda xato bermaydi."""
    try:
        await query.answer(text=text, show_alert=alert)
    except Exception as error:
        log.warning("Tugmaga javob berib bo'lmadi: %s", error)


# =========================================================
# ALBOM (KARUSEL)
# =========================================================

def input_media(kind: str, media, caption=None):
    if kind == "video":
        return InputMediaVideo(media=media, caption=caption, supports_streaming=True)

    return InputMediaPhoto(media=media, caption=caption)


async def send_album(bot, chat_id, items, caption="✅ Tayyor!"):
    """Rasm va videolarni albom qilib yuboradi.

    items — [(turi, fayl yoki file_id)]. Telegram bergan [(turi, file_id)] qaytadi.
    Albomga sig'maydigan hujjatlar alohida yuboriladi.
    """
    media_items = [item for item in items if item[0] in ("photo", "video")]
    documents = [item for item in items if item[0] not in ("photo", "video")]
    album = []

    for start in range(0, len(media_items), MAX_ALBUM_ITEMS):
        chunk = media_items[start:start + MAX_ALBUM_ITEMS]
        first_caption = caption if start == 0 else None

        # Telegram albomida kamida 2 ta element bo'lishi kerak
        if len(chunk) == 1:
            kind, value = chunk[0]
            file_id = await send_media(bot, chat_id, kind, value, first_caption)
            album.append([kind, file_id])
            continue

        sent = await bot.send_media_group(
            chat_id=chat_id,
            media=[
                input_media(kind, value, first_caption if position == 0 else None)
                for position, (kind, value) in enumerate(chunk)
            ],
            **SEND_TIMEOUTS,
        )

        for message in sent:
            if message.video:
                album.append(["video", message.video.file_id])
            elif message.photo:
                album.append(["photo", message.photo[-1].file_id])

    for kind, value in documents:
        file_id = await send_media(bot, chat_id, "document", value, None)
        album.append(["document", file_id])

    return album


async def send_album_files(bot, chat_id, items):
    """items — [(fayl yo'li, turi)] ko'rinishidagi yuklangan fayllar."""
    with ExitStack() as stack:
        opened = [(kind, stack.enter_context(open(path, "rb"))) for path, kind in items]
        return await send_album(bot, chat_id, opened)


# =========================================================
# VIDEO HAVOLASI
# =========================================================

def video_cache_key(url: str, quality: str = DEFAULT_QUALITY) -> str:
    # 720p kaliti avvalgi versiya keshi bilan mos qolishi uchun qo'shimchasiz
    return get_cache_key(url if quality == DEFAULT_QUALITY else f"{url}#{quality}")


def quality_markup(video_id: str):
    """YouTube havolasidan keyin chiqadigan sifat tanlash tugmalari."""
    return InlineKeyboardMarkup([[
        InlineKeyboardButton("🎬 360p", callback_data=f"q:360:{video_id}"),
        InlineKeyboardButton("🎬 720p", callback_data=f"q:720:{video_id}"),
        InlineKeyboardButton("🎵 MP3", callback_data=f"q:mp3:{video_id}"),
    ]])


async def deliver_video(bot, chat_id, url: str, platform: str, status, quality: str = DEFAULT_QUALITY):
    """Videoni (yoki karuselni) eng tez yo'l bilan yuboradi.

    Tartib: Telegram file_id -> diskdagi fayl -> manba sayt.
    status — "⏳" xabari: muvaffaqiyatda o'chiriladi, xatoda xato matniga almashadi.
    """
    key = video_cache_key(url, quality)

    try:
        # Bir xil video bir vaqtda faqat bir marta yuklanadi
        async with locks.hold(key):
            entry = media_db.get(key) or {}

            # 1. Telegram file_id keshi — eng tez yo'l
            if entry.get("album"):
                try:
                    await send_album(bot, chat_id, [tuple(item) for item in entry["album"]])

                except Exception as error:
                    log.warning("Albom file_id lari ishlamadi, qayta yuklanadi: %s", error)
                    update_media(key, album=None)

                else:
                    log.info("Albom file_id keshidan yuborildi: %s", url)
                    record_download(platform, "video", url, key)
                    await safe_delete(status)
                    return

            elif entry.get("file_id"):
                kind = entry.get("kind") or "video"

                try:
                    await send_media(
                        bot, chat_id, kind, entry["file_id"],
                        markup=music_markup(key, kind),
                    )

                except Exception as error:
                    log.warning("file_id ishlamadi, qayta yuklanadi: %s", error)
                    update_media(key, file_id=None)

                else:
                    log.info("file_id keshidan yuborildi: %s", url)

                    if not entry.get("url"):
                        update_media(key, url=url)

                    record_download(platform, "video", url, key)
                    await safe_delete(status)
                    return

            # 2. Disk keshi yoki manba sayt
            meta = {}
            filepath = find_cached_file(key)

            if filepath:
                log.info("Disk keshidan olindi: %s", url)
                items = [(filepath, detect_kind(filepath))]
            else:
                items, meta = await asyncio.to_thread(
                    download_post_sync, url, key, platform,
                    VIDEO_QUALITIES.get(quality, MAX_VIDEO_SIDE),
                )

            if len(items) == 1:
                filepath, kind = items[0]

                # Tugma ishlashi uchun havola yuborishdan oldin saqlanadi
                update_media(key, url=url, kind=kind, **meta)

                file_id = await send_file(
                    bot, chat_id, filepath, markup=music_markup(key, kind),
                )
                update_media(key, file_id=file_id)

            else:
                update_media(key, url=url, **meta)
                album = await send_album_files(bot, chat_id, items)
                update_media(key, album=album)

                # Albom qayta so'ralsa file_id lardan yuboriladi, fayllar endi kerak emas
                for path, _ in items:
                    remove_file(path)

        record_download(platform, "video", url, key)
        await safe_delete(status)

    except DownloadFailed as error:
        await safe_edit(status, ERROR_TEXTS[error.reason])

    except Exception:
        log.exception("Havola so'rovida xatolik: %s", url)
        await safe_edit(status, GENERIC_ERROR_TEXT)


async def handle_link(update: Update, context: ContextTypes.DEFAULT_TYPE, url: str, platform: str):
    message = update.effective_message
    is_short = platform == "youtube" and "/shorts/" in urlsplit(url).path

    url = normalize_url(url, platform)

    if not url:
        await message.reply_text(NOT_A_VIDEO_TEXT)
        return

    # Oddiy YouTube videosida avval sifat so'raladi; Shorts qisqa, darhol yuklanadi
    if platform == "youtube" and not is_short:
        await message.reply_text(
            "🎬 Qaysi formatda yuklab beray?",
            reply_markup=quality_markup(youtube_video_id(url)),
        )
        return

    status = await message.reply_text("⏳")
    await deliver_video(context.bot, message.chat_id, url, platform, status)


# =========================================================
# MUSIQA YUBORISH
# =========================================================

async def deliver_audio(bot, chat_id, key: str, url: str) -> None:
    """Musiqani eng tez yo'l bilan yuboradi.

    Tartib: Telegram file_id -> diskdagi MP3 -> keshdagi videodan ajratish
    -> manbadan yuklash.
    """
    status = None

    try:
        async with locks.hold("audio:" + key):
            entry = media_db.get(key) or {}

            if entry.get("audio_id"):
                try:
                    await bot.send_audio(
                        chat_id=chat_id,
                        audio=entry["audio_id"],
                        reply_markup=lyrics_markup(key),
                    )

                except Exception as error:
                    log.warning("audio_id ishlamadi, qayta tayyorlanadi: %s", error)
                    update_media(key, audio_id=None)

                else:
                    log.info("Musiqa file_id keshidan yuborildi: %s", url)
                    record_download(detect_platform(url) or "youtube", "audio", url, key)
                    return

            status = await bot.send_message(chat_id, "⏳")

            meta = None
            filepath = find_cached_file(key + "_audio")

            if filepath:
                log.info("Musiqa disk keshidan olindi: %s", url)

            else:
                video_path = find_cached_file(key) if FFMPEG_PATH else None

                if video_path and video_path.lower().endswith(VIDEO_EXTENSIONS):
                    log.info("Musiqa keshdagi videodan ajratilmoqda: %s", url)
                    filepath = await asyncio.to_thread(
                        extract_audio_sync, video_path, key,
                    )
                else:
                    filepath, meta = await asyncio.to_thread(
                        download_audio_sync, url, key,
                    )

            if not meta:
                meta = {
                    "title": entry.get("title") or "Audio",
                    "performer": entry.get("performer") or "",
                    "duration": entry.get("duration") or 0,
                }

            audio_id = await send_audio_file(
                bot, chat_id, filepath, meta, markup=lyrics_markup(key),
            )
            update_media(key, url=url, audio_id=audio_id, **meta)

        record_download(detect_platform(url) or "youtube", "audio", url, key)
        await safe_delete(status)

    except DownloadFailed as error:
        text = ERROR_TEXTS[error.reason]

        if status:
            await safe_edit(status, text)
        else:
            await bot.send_message(chat_id, text)

    except Exception:
        log.exception("Musiqa so'rovida xatolik: %s", url)

        if status:
            await safe_edit(status, GENERIC_ERROR_TEXT)


# =========================================================
# QIDIRUV SO'ROVI
# =========================================================

async def handle_search(update: Update, context: ContextTypes.DEFAULT_TYPE, query: str):
    status = await update.effective_message.reply_text("🔎")
    await show_search_results(status, query)


async def show_search_results(status, query: str) -> None:
    """Qidiruv natijalarini status xabari o'rniga ko'rsatadi."""
    stats.count("search")

    try:
        results = await get_search_results(query)

    except DownloadFailed:
        await safe_edit(
            status,
            "❌ Qidiruvda xatolik yuz berdi.\n\nBirozdan keyin qayta urinib ko'ring.",
        )
        return

    if not results:
        await safe_edit(
            status,
            f"😕 «{query}» bo'yicha hech narsa topilmadi.\n\n"
            "Boshqacha yozib ko'ring.",
        )
        return

    log.info("Qidiruv: %s (%d ta natija)", query, len(results))

    text, markup = build_search_page(query, results, 1)

    try:
        await status.edit_text(
            text,
            reply_markup=markup,
            link_preview_options=LinkPreviewOptions(is_disabled=True),
        )
    except Exception:
        log.exception("Qidiruv natijasini ko'rsatib bo'lmadi: %s", query)
        await safe_edit(status, GENERIC_ERROR_TEXT)


# =========================================================
# ODDIY RASM HAVOLASI
# =========================================================

async def handle_image(update: Update, context: ContextTypes.DEFAULT_TYPE, url: str):
    message = update.effective_message
    status = await message.reply_text("⏳")
    filepath = None

    try:
        filepath = await asyncio.to_thread(download_image_sync, url)
        await send_file(context.bot, message.chat_id, filepath, "✅ Rasm tayyor!")
        stats.count("download:image", save=False)
        stats.add_download("image", "image", url, "Rasm havolasi", "")
        await safe_delete(status)

    except DownloadFailed as error:
        text = (
            "📦 Rasm 20 MB dan katta."
            if error.reason == "too_big"
            else "❌ Rasmni yuklab bo'lmadi."
        )
        await safe_edit(status, text)

    except Exception:
        log.exception("Rasm so'rovida xatolik: %s", url)
        await safe_edit(status, "❌ Rasmni yuklashda xatolik.")

    finally:
        # Oddiy rasm keshlanmaydi, shuning uchun o'chiramiz
        if filepath and os.path.exists(filepath):
            remove_file(filepath)


# =========================================================
# QO'SHIQ MATNI
# =========================================================

TITLE_NOISE = re.compile(
    r"\([^)]*\)|\[[^\]]*\]|\b(?:official|music|video|videoklip|klip|clip|lyrics?|"
    r"audio|hd|4k|remaster(?:ed)?|premyera|premiere|visualizer|mood video)\b",
    re.IGNORECASE,
)


def clean_song_title(text: str) -> str:
    """YouTube nomidagi "(Official Video)", "/ Video Klip" kabi qo'shimchalarni olib tashlaydi."""
    text = re.split(r"\s[/|]\s", text or "")[0]
    text = TITLE_NOISE.sub(" ", text)
    return " ".join(text.split()).strip(" -–—")


def fetch_lyrics_sync(title: str, performer: str):
    """lrclib.net'dan qo'shiq matnini qidiradi.

    {"artist", "title", "lyrics"} yoki {"instrumental": True} yoki None qaytaradi.
    """
    title, performer = clean_song_title(title), clean_song_title(performer)

    if not title:
        return None

    attempts = []

    if performer:
        attempts.append({"track_name": title, "artist_name": performer})

    attempts.append({"q": f"{performer} {title}".strip()})
    instrumental = False

    for params in attempts:
        try:
            response = requests.get(
                f"{LYRICS_API}/search",
                params=params,
                headers={"User-Agent": HTTP_USER_AGENT},
                timeout=15,
            )
            response.raise_for_status()
            results = response.json()

        except (requests.RequestException, ValueError) as error:
            log.warning("Qo'shiq matnini olib bo'lmadi: %s", error)
            continue

        for item in results if isinstance(results, list) else []:
            lyrics = (item.get("plainLyrics") or "").strip()

            if lyrics:
                return {
                    "artist": item.get("artistName") or performer,
                    "title": item.get("trackName") or title,
                    "lyrics": lyrics,
                }

            instrumental = instrumental or bool(item.get("instrumental"))

    return {"instrumental": True} if instrumental else None


def split_text(text: str, limit: int = TELEGRAM_TEXT_LIMIT) -> list:
    """Uzun matnni qatorlar bo'yicha Telegram xabariga sig'adigan bo'laklarga ajratadi."""
    chunks, current = [], ""

    for line in text.split("\n"):
        while len(line) > limit:
            chunks.append(line[:limit])
            line = line[limit:]

        if len(current) + len(line) + 1 > limit:
            chunks.append(current)
            current = ""

        current = f"{current}\n{line}" if current else line

    if current:
        chunks.append(current)

    return chunks


async def deliver_lyrics(bot, chat_id, key: str) -> None:
    entry = media_db.get(key) or {}
    status = await bot.send_message(chat_id, "📝 Matn qidirilmoqda...")

    try:
        found = await asyncio.to_thread(
            fetch_lyrics_sync, entry.get("title") or "", entry.get("performer") or "",
        )

    except Exception:
        log.exception("Qo'shiq matni so'rovida xatolik: %s", key)
        await safe_edit(status, GENERIC_ERROR_TEXT)
        return

    if not found:
        await safe_edit(
            status,
            "😕 Bu qo'shiqning matni topilmadi.\n\n"
            "Matnlar ochiq bazadan olinadi, unda hamma qo'shiq ham bor emas.",
        )
        return

    if found.get("instrumental"):
        await safe_edit(status, "🎼 Bu qo'shiq so'zsiz (instrumental).")
        return

    stats.count("lyrics")
    chunks = split_text(f"📝 {found['artist']} — {found['title']}\n\n{found['lyrics']}")

    await safe_edit(status, chunks[0])

    for chunk in chunks[1:3]:
        await bot.send_message(chat_id, chunk)


# =========================================================
# OVOZLI QIDIRUV
# =========================================================

def prepare_voice_clip_sync(source: str) -> str:
    """Ovozli xabarning boshini kichik MP3 ga aylantiradi (16 kHz, mono)."""
    if not FFMPEG_PATH:
        raise DownloadFailed("unknown")

    target = os.path.splitext(source)[0] + ".mp3"

    result = subprocess.run(
        [
            FFMPEG_PATH, "-y", "-loglevel", "error",
            "-i", source,
            "-t", str(VOICE_MAX_SECONDS),
            "-vn", "-ac", "1", "-ar", "16000",
            "-c:a", "libmp3lame", "-b:a", "64k",
            target,
        ],
        capture_output=True,
        timeout=120,
    )

    if result.returncode != 0 or not os.path.isfile(target):
        log.warning("Ovozni tayyorlab bo'lmadi: %s", result.stderr.decode("utf-8", "replace")[-300:])
        raise DownloadFailed("no_audio")

    return target


def recognize_song_sync(path: str):
    """AudD: yangrab turgan qo'shiqni taniydi. {"artist", "title"} yoki None."""
    try:
        with open(path, "rb") as file:
            response = requests.post(
                "https://api.audd.io/",
                data={"api_token": AUDD_API_TOKEN},
                files={"file": file},
                timeout=40,
            )
        response.raise_for_status()
        data = response.json()

    except (requests.RequestException, ValueError) as error:
        log.warning("AudD so'rovida xatolik: %s", error)
        return None

    if data.get("status") != "success":
        log.warning("AudD xatosi: %s", data.get("error"))
        return None

    result = data.get("result") or {}

    if isinstance(result, dict) and result.get("artist") and result.get("title"):
        return {"artist": result["artist"], "title": result["title"]}

    return None


def transcribe_sync(path: str):
    """Groq Whisper: ovozdagi gapni matnga aylantiradi."""
    try:
        with open(path, "rb") as file:
            response = requests.post(
                "https://api.groq.com/openai/v1/audio/transcriptions",
                headers={"Authorization": f"Bearer {GROQ_API_KEY}"},
                data={"model": "whisper-large-v3-turbo", "response_format": "json"},
                files={"file": ("voice.mp3", file, "audio/mpeg")},
                timeout=60,
            )
        response.raise_for_status()
        return (response.json().get("text") or "").strip()

    except (requests.RequestException, ValueError) as error:
        log.warning("Nutqni matnga aylantirib bo'lmadi: %s", error)
        return ""


async def handle_voice(update: Update, context: ContextTypes.DEFAULT_TYPE, media):
    message = update.effective_message

    if not (AUDD_API_TOKEN or GROQ_API_KEY):
        await message.reply_text("🎙 Ovozli qidiruv hozircha yoqilmagan. Qo'shiq nomini yozib yuboring.")
        return

    if (media.file_size or 0) > VOICE_MAX_FILE:
        await message.reply_text("📦 Fayl juda katta. 30 soniyagacha ovozli xabar yuboring.")
        return

    stats.count("voice")
    status = await message.reply_text("🎧 Tinglayapman...")
    base = os.path.join(DOWNLOAD_DIR, uuid.uuid4().hex)
    source = base + ".input"

    try:
        telegram_file = await context.bot.get_file(media.file_id)
        await telegram_file.download_to_drive(source)
        clip = await asyncio.to_thread(prepare_voice_clip_sync, source)

        query = label = None

        # 1. Yangrab turgan qo'shiq (Shazam kabi)
        if AUDD_API_TOKEN:
            song = await asyncio.to_thread(recognize_song_sync, clip)

            if song:
                query = clean_query(f"{song['artist']} {song['title']}")
                label = f"🎵 Topildi: {song['artist']} — {song['title']}"

        # 2. Qo'shiq nomi yoki matni aytilgan bo'lsa
        if not query and GROQ_API_KEY:
            text = clean_query(await asyncio.to_thread(transcribe_sync, clip))

            if len(text) >= 2:
                query = text
                label = f"🗣 Eshitganim: «{text}»"

        if not query:
            await safe_edit(
                status,
                "😕 Qo'shiqni taniy olmadim.\n\n"
                "Qo'shiq aniq eshitiladigan joyda 10–15 soniya yozib yuboring "
                "yoki nomini aytib (yozib) ko'ring.",
            )
            return

        log.info("Ovozli qidiruv: %s", query)
        await safe_edit(status, label)
        results_status = await message.reply_text("🔎")
        await show_search_results(results_status, query)

    except DownloadFailed as error:
        await safe_edit(status, ERROR_TEXTS[error.reason])

    except Exception:
        log.exception("Ovozli qidiruvda xatolik")
        await safe_edit(status, GENERIC_ERROR_TEXT)

    finally:
        for extension in (".input", ".mp3"):
            if os.path.exists(base + extension):
                remove_file(base + extension)


# =========================================================
# DUMALOQ VIDEO
# =========================================================

# Videoni qayta kodlash serverni band qiladi, shuning uchun bittadan bajariladi
round_slots = asyncio.Semaphore(1)


def make_round_sync(source: str, target: str) -> None:
    """Videoning o'rtasidan kvadrat kesib, 1 daqiqagacha qisqartiradi."""
    if not FFMPEG_PATH:
        raise DownloadFailed("unknown")

    command = [
        FFMPEG_PATH, "-y", "-loglevel", "error",
        "-i", source,
        "-t", str(ROUND_MAX_SECONDS),
        "-map", "0:v:0", "-map", "0:a:0?",
        "-vf", (
            "crop='min(iw,ih)':'min(iw,ih)',"
            f"scale={ROUND_SIZE}:{ROUND_SIZE},setsar=1,fps=30,format=yuv420p"
        ),
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "27",
        "-c:a", "aac", "-b:a", "96k", "-ac", "2",
        "-movflags", "+faststart",
        target,
    ]

    try:
        result = subprocess.run(command, capture_output=True, timeout=600)

    except (OSError, subprocess.TimeoutExpired) as error:
        log.warning("Dumaloq video tayyorlanmadi: %s", error)
        raise DownloadFailed("unknown") from error

    if result.returncode != 0 or not os.path.isfile(target) or not os.path.getsize(target):
        details = result.stderr.decode("utf-8", "replace").strip()[-300:]
        log.warning("Dumaloq video tayyorlanmadi (%s): %s", source, details)
        raise DownloadFailed("unknown")


async def send_round(bot, chat_id, source: str):
    """Faylni dumaloq video qilib yuboradi va file_id ni qaytaradi."""
    target = os.path.join(DOWNLOAD_DIR, uuid.uuid4().hex + "_round.mp4")

    try:
        async with round_slots:
            await asyncio.to_thread(make_round_sync, source, target)

        with open(target, "rb") as file:
            sent = await bot.send_video_note(
                chat_id=chat_id, video_note=file, length=ROUND_SIZE, **SEND_TIMEOUTS,
            )

        result = sent.video_note or sent.video or sent.document
        return result.file_id if result else None

    finally:
        if os.path.exists(target):
            remove_file(target)


async def finish_round(bot, chat_id, status, work) -> None:
    """work() ni bajarib, natija yoki xato xabarini ko'rsatadi."""
    try:
        duration = await work()

    except DownloadFailed as error:
        text = (
            "❌ Bu videoni dumaloq qilib bo'lmadi."
            if error.reason == "unknown" else ERROR_TEXTS[error.reason]
        )
        await safe_edit(status, text)
        return

    except BadRequest as error:
        log.warning("Dumaloq video yuborilmadi: %s", error)
        # Premium foydalanuvchilar dumaloq video qabul qilishni yopib qo'yishi mumkin
        forbidden = "forbidden" in str(error).lower()
        await safe_edit(status, (
            "🔒 Telegram sozlamalaringizda ovozli va dumaloq xabarlar yopilgan.\n"
            "Maxfiylik bo'limida ruxsat berib, qayta urinib ko'ring."
        ) if forbidden else GENERIC_ERROR_TEXT)
        return

    except Exception:
        log.exception("Dumaloq videoda xatolik")
        await safe_edit(status, GENERIC_ERROR_TEXT)
        return

    stats.count("round")

    if duration > ROUND_MAX_SECONDS:
        await safe_edit(
            status,
            "✂️ Dumaloq video 1 daqiqadan uzun bo'la olmaydi, "
            "shuning uchun birinchi daqiqasi olindi.",
        )
    else:
        await safe_delete(status)


async def handle_round(update: Update, context: ContextTypes.DEFAULT_TYPE, media):
    """Foydalanuvchi yuborgan oddiy videoni dumaloq qilib qaytaradi."""
    message = update.effective_message

    if (media.file_size or 0) > MAX_INCOMING_FILE:
        await message.reply_text(
            "📦 Video 20 MB dan katta, Telegram botga uni olishga ruxsat bermaydi.\n"
            "Qisqaroq yoki siqilgan video yuboring."
        )
        return

    status = await message.reply_text("⚪️ Dumaloq video tayyorlanmoqda...")

    async def work():
        source = os.path.join(DOWNLOAD_DIR, uuid.uuid4().hex + ".input")

        try:
            telegram_file = await context.bot.get_file(media.file_id)
            await telegram_file.download_to_drive(source)
            await send_round(context.bot, message.chat_id, source)
        finally:
            if os.path.exists(source):
                remove_file(source)

        return seconds(getattr(media, "duration", None) or 0)

    await finish_round(context.bot, message.chat_id, status, work)


async def deliver_round(bot, chat_id, key: str, url: str) -> None:
    """Yuklangan video tagidagi «Dumaloq» tugmasi."""
    status = await bot.send_message(chat_id, "⚪️ Dumaloq video tayyorlanmoqda...")

    async def work():
        async with locks.hold("round:" + key):
            entry = media_db.get(key) or {}
            duration = entry.get("duration") or 0

            if entry.get("round_id"):
                try:
                    await bot.send_video_note(chat_id=chat_id, video_note=entry["round_id"])
                    return duration
                except Exception as error:
                    log.warning("round_id ishlamadi, qayta tayyorlanadi: %s", error)
                    update_media(key, round_id=None)

            source = find_cached_file(key)

            if not source:
                # Dumaloq video kichik, shuning uchun past sifatlisi yetarli
                small_key = video_cache_key(url, "360")

                async with locks.hold(small_key):
                    source = find_cached_file(small_key)

                    if not source:
                        items, _ = await asyncio.to_thread(
                            download_post_sync, url, small_key,
                            detect_platform(url), VIDEO_QUALITIES["360"],
                        )
                        source = next((path for path, kind in items if kind == "video"), None)

            if not source:
                raise DownloadFailed("not_found")

            round_id = await send_round(bot, chat_id, source)
            update_media(key, round_id=round_id)
            return duration

    await finish_round(bot, chat_id, status, work)


# =========================================================
# ADMIN: STATISTIKA VA XABAR TARQATISH
# =========================================================

BROADCAST_DELAY = 0.05  # Telegram cheklovi: sekundiga ~30 xabar


def is_admin(update: Update) -> bool:
    user = update.effective_user
    allowed = bool(user) and user.id in ADMIN_IDS

    if user and not allowed and update.effective_message and update.effective_message.text:
        # Sozlashda yordam beradi: kim admin buyrug'ini yozgani logda ko'rinadi
        log.info("Admin buyrug'i rad etildi (ID %s, adminlar: %s)", user.id, sorted(ADMIN_IDS))

    return allowed


PUBLIC_COMMANDS = [
    ("start", "Botni ishga tushirish"),
    ("id", "Telegram ID raqamingiz"),
]

ADMIN_COMMANDS = PUBLIC_COMMANDS + [
    ("stats", "Statistika"),
    ("oxirgi", "Oxirgi yuklangan videolar"),
    ("top", "Eng ko'p yuklanganlar"),
    ("xabar", "Hammaga xabar yuborish"),
    ("bekor", "Xabar tarqatishni bekor qilish"),
]


async def setup_command_menu(bot) -> None:
    """Telegram'dagi "/" menyusi: hammaga oddiy buyruqlar, adminlarga qo'shimchalari."""
    try:
        await bot.set_my_commands([BotCommand(*item) for item in PUBLIC_COMMANDS])

        for admin_id in ADMIN_IDS:
            await bot.set_my_commands(
                [BotCommand(*item) for item in ADMIN_COMMANDS],
                scope=BotCommandScopeChat(admin_id),
            )

    except Exception as error:
        log.warning("Buyruqlar menyusini o'rnatib bo'lmadi: %s", error)


async def show_id(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user

    if user:
        await update.effective_message.reply_text(f"🆔 Sizning Telegram ID raqamingiz: {user.id}")


ADMIN_VIEWS = {
    "stats": lambda: (stats.report(), None),
    "recent": lambda: (recent_report(), "HTML"),
    "top": lambda: (top_report(), "HTML"),
}


def admin_markup():
    return InlineKeyboardMarkup([[
        InlineKeyboardButton("📊 Statistika", callback_data="adm:stats"),
        InlineKeyboardButton("🕒 Oxirgilar", callback_data="adm:recent"),
        InlineKeyboardButton("🔥 Top", callback_data="adm:top"),
    ]])


async def send_admin_view(update: Update, view: str) -> None:
    if not is_admin(update):
        return

    text, parse_mode = ADMIN_VIEWS[view]()
    await update.effective_message.reply_text(
        text,
        parse_mode=parse_mode,
        reply_markup=admin_markup(),
        link_preview_options=LinkPreviewOptions(is_disabled=True),
    )


async def show_stats(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await send_admin_view(update, "stats")


async def show_recent(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await send_admin_view(update, "recent")


async def show_top(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await send_admin_view(update, "top")


async def start_broadcast(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update):
        return

    awaiting_broadcast.add(update.effective_user.id)
    await update.effective_message.reply_text(
        "✍️ Barcha foydalanuvchilarga yuboriladigan xabarni yuboring: "
        "matn, rasm, video yoki boshqa.\n\nBekor qilish: /bekor"
    )


async def cancel_broadcast(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user and update.effective_user.id in awaiting_broadcast:
        awaiting_broadcast.discard(update.effective_user.id)
        await update.effective_message.reply_text("❌ Bekor qilindi.")


async def receive_broadcast_draft(update: Update) -> None:
    """Admin yuborgan xabar uchun tasdiqlash tugmalarini chiqaradi."""
    message = update.effective_message
    awaiting_broadcast.discard(update.effective_user.id)
    count = len(stats.user_ids())

    await message.reply_text(
        f"📣 Shu xabar {count} kishiga yuboriladi. Tasdiqlaysizmi?",
        reply_markup=InlineKeyboardMarkup([[
            InlineKeyboardButton(
                "✅ Yuborish",
                callback_data=f"bc:go:{message.chat_id}:{message.message_id}",
            ),
            InlineKeyboardButton("❌ Bekor", callback_data="bc:no"),
        ]]),
    )


def seconds(value) -> float:
    return value.total_seconds() if hasattr(value, "total_seconds") else float(value)


async def run_broadcast(bot, from_chat_id: int, message_id: int, report_message) -> None:
    sent = blocked = failed = 0
    users = stats.user_ids()

    for position, user_id in enumerate(users, 1):
        for _ in range(2):
            try:
                await bot.copy_message(
                    chat_id=user_id, from_chat_id=from_chat_id, message_id=message_id,
                )
                sent += 1

            except RetryAfter as error:
                await asyncio.sleep(seconds(error.retry_after) + 1)
                continue

            except Forbidden:
                blocked += 1
                stats.mark_blocked(user_id)

            except Exception as error:
                failed += 1
                log.warning("Xabar yetmadi (%s): %s", user_id, error)

            break

        await asyncio.sleep(BROADCAST_DELAY)

        if position % 200 == 0:
            await safe_edit(report_message, f"📤 Yuborilmoqda... {position}/{len(users)}")

    stats.save()
    await safe_edit(
        report_message,
        "✅ Xabar tarqatildi.\n\n"
        f"📨 Yetkazildi: {sent}\n"
        f"🚫 Botni bloklagan: {blocked}\n"
        f"⚠️ Boshqa xato: {failed}",
    )


def run_in_background(coroutine) -> None:
    task = asyncio.create_task(coroutine)
    background_tasks.add(task)
    task.add_done_callback(background_tasks.discard)


# =========================================================
# HANDLERLAR
# =========================================================

def user_id_of(update: Update):
    if update.effective_user:
        return update.effective_user.id

    return update.effective_chat.id if update.effective_chat else None


async def run_job(update: Update, reply, handler, *args) -> None:
    """Foydalanuvchining bir vaqtdagi so'rovlarini cheklab, ishni bajaradi."""
    user_id = user_id_of(update)

    if not user_jobs.start(user_id):
        await reply(BUSY_TEXT)
        return

    try:
        await handler(*args)
    finally:
        user_jobs.finish(user_id)


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    stats.touch(user_id_of(update))
    await update.effective_message.reply_text(START_TEXT)


async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    message = update.effective_message

    if not message or not message.text:
        return

    stats.touch(user_id_of(update))

    if update.effective_user and update.effective_user.id in awaiting_broadcast:
        await receive_broadcast_draft(update)
        return

    text = message.text.strip()
    url = extract_url(text)

    if url:
        platform = detect_platform(url)

        if platform:
            job = (handle_link, update, context, url, platform)

        elif is_image_link(url):
            job = (handle_image, update, context, url)

        else:
            await message.reply_text(UNSUPPORTED_SITE_TEXT)
            return

    else:
        # Guruhlarda har bir xabarni qidiruv deb qabul qilmaymiz
        if message.chat.type != "private":
            return

        query = clean_query(text)

        if len(query) < 2:
            await message.reply_text(
                "🔎 Qidirish uchun ijrochi ismi yoki qo'shiq nomini yozing."
            )
            return

        job = (handle_search, update, context, query)

    await run_job(update, message.reply_text, *job)


async def handle_media_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Ovozli xabar va audio qidiruvga, oddiy video dumaloq qilishga boradi.

    Admin xabar tarqatayotgan bo'lsa, bu tarqatiladigan xabar hisoblanadi.
    """
    message = update.effective_message

    if not message:
        return

    stats.touch(user_id_of(update))

    if update.effective_user and update.effective_user.id in awaiting_broadcast:
        await receive_broadcast_draft(update)
        return

    if message.chat.type != "private":
        return

    video = message.video or message.animation

    if not video and message.document and (message.document.mime_type or "").startswith("video/"):
        video = message.document

    if video:
        await run_job(update, message.reply_text, handle_round, update, context, video)
        return

    media = message.voice or message.audio or message.video_note

    if not media:
        return

    await run_job(update, message.reply_text, handle_voice, update, context, media)


async def handle_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    chat = update.effective_chat

    if not query or not chat:
        return

    data = query.data or ""
    stats.touch(user_id_of(update))

    async def alert(text):
        await safe_answer(query, text, alert=True)

    async def notify(text):
        await context.bot.send_message(chat.id, text)

    # --- Natijalar xabarini yopish ---
    if data == "x":
        await safe_answer(query)

        try:
            await query.delete_message()
        except Exception as error:
            log.warning("Xabarni o'chirib bo'lmadi: %s", error)

        return

    # --- Qidiruv sahifasini almashtirish ---
    if data.startswith("pg:"):
        search_query = parse_search_query(getattr(query.message, "text", None))

        if not search_query or not data[3:].isdigit():
            await alert(EXPIRED_TEXT)
            return

        try:
            results = await get_search_results(search_query)
        except DownloadFailed:
            await alert("Qidiruvda xatolik. Qayta urinib ko'ring.")
            return

        await safe_answer(query)
        text, markup = build_search_page(search_query, results, int(data[3:]))

        try:
            await query.edit_message_text(
                text,
                reply_markup=markup,
                link_preview_options=LinkPreviewOptions(is_disabled=True),
            )
        except BadRequest as error:
            # Xuddi shu sahifa qayta so'ralsa, Telegram "not modified" deydi
            if "not modified" not in str(error).lower():
                log.warning("Sahifani yangilab bo'lmadi: %s", error)

        return

    # --- YouTube sifatini tanlash ---
    if data.startswith("q:"):
        _, quality, video_id = (data.split(":", 2) + ["", ""])[:3]

        if quality not in (*VIDEO_QUALITIES, "mp3") or not YOUTUBE_ID_PATTERN.match(video_id):
            await safe_answer(query)
            return

        url = youtube_watch_url(video_id)

        if quality == "mp3":
            await safe_answer(query, "⏳ Musiqa tayyorlanmoqda...")
            await run_job(
                update, notify, deliver_audio,
                context.bot, chat.id, video_cache_key(url), url,
            )
            return

        await safe_answer(query, f"⏳ {quality}p tayyorlanmoqda...")

        async def send_video():
            status = await context.bot.send_message(chat.id, "⏳")
            await deliver_video(context.bot, chat.id, url, "youtube", status, quality)

        await run_job(update, notify, send_video)
        return

    # --- Qo'shiq matni ---
    if data.startswith("ly:") and CACHE_KEY_PATTERN.match(data[3:]):
        if not (media_db.get(data[3:]) or {}).get("title"):
            await alert(EXPIRED_TEXT)
            return

        await safe_answer(query)
        await run_job(update, notify, deliver_lyrics, context.bot, chat.id, data[3:])
        return

    # --- Admin oynasi: statistika / oxirgilar / top ---
    if data.startswith("adm:"):
        view = data[4:]

        if not is_admin(update) or view not in ADMIN_VIEWS:
            await safe_answer(query)
            return

        await safe_answer(query)
        text, parse_mode = ADMIN_VIEWS[view]()

        try:
            await query.edit_message_text(
                text,
                parse_mode=parse_mode,
                reply_markup=admin_markup(),
                link_preview_options=LinkPreviewOptions(is_disabled=True),
            )
        except BadRequest as error:
            if "not modified" not in str(error).lower():
                log.warning("Admin oynasini yangilab bo'lmadi: %s", error)

        return

    # --- Xabar tarqatishni tasdiqlash (faqat admin) ---
    if data.startswith("bc:"):
        if not is_admin(update):
            await safe_answer(query)
            return

        parts = data.split(":")

        if parts[1] == "go" and len(parts) == 4 and all(p.lstrip("-").isdigit() for p in parts[2:]):
            await safe_answer(query, "📤 Yuborish boshlandi")

            try:
                report = await query.edit_message_text("📤 Yuborilmoqda...")
            except Exception:
                report = await context.bot.send_message(chat.id, "📤 Yuborilmoqda...")

            run_in_background(run_broadcast(context.bot, int(parts[2]), int(parts[3]), report))
        else:
            await safe_answer(query, "Bekor qilindi")
            await safe_edit(query.message, "❌ Xabar tarqatish bekor qilindi.")

        return

    # --- Dumaloq video ---
    if data.startswith("rnd:") and CACHE_KEY_PATTERN.match(data[4:]):
        url = (media_db.get(data[4:]) or {}).get("url")

        if not url:
            await alert(EXPIRED_TEXT)
            return

        await safe_answer(query)
        await run_job(update, notify, deliver_round, context.bot, chat.id, data[4:], url)
        return

    # --- Musiqa: qidiruv natijasi yoki video tagidagi tugma ---
    if data.startswith("s:") and YOUTUBE_ID_PATTERN.match(data[2:]):
        url = youtube_watch_url(data[2:])
        key = get_cache_key(url)

    elif data.startswith("mus:") and CACHE_KEY_PATTERN.match(data[4:]):
        key = data[4:]
        url = (media_db.get(key) or {}).get("url")

        if not url:
            await alert(EXPIRED_TEXT)
            return

    else:
        await safe_answer(query)
        return

    await safe_answer(query, "⏳ Musiqa tayyorlanmoqda...")
    await run_job(update, notify, deliver_audio, context.bot, chat.id, key, url)


async def error_handler(update: object, context: ContextTypes.DEFAULT_TYPE):
    error = context.error

    # Kompyuter uxlab turganda navbat serverga o'tgan bo'lishi mumkin: qaytarib olamiz
    if isinstance(error, Conflict) and "webhook" in str(error).lower() and not webhook_settings():
        log.info("Navbat serverda ekan, kompyuterga qaytarilmoqda")
        await context.bot.delete_webhook()
        return

    log.error("Bot xatosi", exc_info=error)


# =========================================================
# KESH TOZALOVCHI
# =========================================================

async def cache_cleaner():
    while True:
        try:
            clean_old_cache()
        except Exception:
            log.exception("Kesh tozalashda xatolik")

        # Har 30 daqiqada tekshiradi
        await asyncio.sleep(60 * 30)


WATCHED_FILES = (os.path.abspath(__file__), os.path.join(BASE_DIR, ".env"))


def file_versions() -> dict:
    return {path: os.path.getmtime(path) for path in WATCHED_FILES if os.path.exists(path)}


async def restart_on_change(application: Application):
    """Kod yoki .env yangilansa, botni to'xtatadi: hosting uni yangi fayllar bilan qayta yoqadi.

    Hostingda bot boshqa serverda ishlaydi, shuning uchun SSH orqali uni to'xtatib bo'lmaydi.
    """
    started = file_versions()

    while True:
        await asyncio.sleep(30)

        if file_versions() != started:
            log.info("Kod yoki sozlama yangilandi, bot qayta ishga tushadi")
            application.stop_running()
            return


async def post_init(application: Application):
    # Vazifaga havola saqlanadi, aks holda u xotiradan o'chib ketishi mumkin
    application.bot_data["cache_cleaner"] = asyncio.create_task(cache_cleaner())
    log.info("Adminlar: %s", sorted(ADMIN_IDS) or "yo'q")

    if webhook_settings():
        application.bot_data["restart_watcher"] = asyncio.create_task(restart_on_change(application))
    await setup_command_menu(application.bot)


# =========================================================
# MAIN
# =========================================================

def webhook_settings():
    """WEBHOOK_URL va port berilgan bo'lsa, run_webhook sozlamalarini qaytaradi.

    Aks holda None: bot oddiy polling rejimida ishlaydi.
    """
    base_url = os.getenv("WEBHOOK_URL", "").strip().rstrip("/")
    port = os.getenv("PORT") or os.getenv("ALWAYSDATA_HTTPD_PORT")

    if not base_url or not port:
        return None

    # Manzil oxiridagi maxfiy qism: begona so'rovlar botga yetib bormaydi
    secret = hashlib.sha256(BOT_TOKEN.encode("utf-8")).hexdigest()[:32]

    return {
        "listen": os.getenv("IP") or os.getenv("ALWAYSDATA_HTTPD_IP") or "0.0.0.0",
        "port": int(port),
        "url_path": secret,
        "webhook_url": f"{base_url}/{secret}",
        "secret_token": secret,
    }


def server_has_turn(webhook_url: str) -> bool:
    """Navbat serverdami? Webhook o'chiq bo'lsa, bot kompyuterda ishlayapti.

    Navbatni serverga takeover.py o'tkazadi.
    """
    try:
        response = requests.get(
            f"https://api.telegram.org/bot{BOT_TOKEN}/getWebhookInfo", timeout=20,
        )
        return response.json()["result"].get("url") == webhook_url

    except Exception as error:
        # Xato matnida token bo'lishi mumkin
        log.warning("Navbatni tekshirib bo'lmadi: %s", type(error).__name__)
        return False


def main():
    if not BOT_TOKEN:
        sys.exit(
            "BOT_TOKEN topilmadi. .env.example faylidan nusxa olib, "
            ".env fayliga tokenni yozing."
        )

    if not FFMPEG_PATH:
        log.warning("ffmpeg topilmadi: YouTube sifati past bo'ladi, MP3 ishlamaydi")

    if not DENO_PATH:
        log.warning("deno topilmadi: YouTube'dan yuklash ishlamasligi mumkin")

    application = (
        Application
        .builder()
        .token(BOT_TOKEN)
        .concurrent_updates(True)
        .post_init(post_init)
        .build()
    )

    if not ADMIN_IDS:
        log.warning("ADMIN_IDS berilmagan: /stats va /xabar buyruqlari ishlamaydi")

    application.add_handler(CommandHandler(["start", "help"], start))
    application.add_handler(CommandHandler("id", show_id))
    application.add_handler(CommandHandler("stats", show_stats))
    application.add_handler(CommandHandler("oxirgi", show_recent))
    application.add_handler(CommandHandler("top", show_top))
    application.add_handler(CommandHandler("xabar", start_broadcast))
    application.add_handler(CommandHandler("bekor", cancel_broadcast))
    application.add_handler(CallbackQueryHandler(handle_callback))
    application.add_handler(
        MessageHandler(
            filters.TEXT & ~filters.COMMAND & filters.UpdateType.MESSAGE,
            handle_message,
        )
    )
    application.add_handler(
        MessageHandler(
            filters.UpdateType.MESSAGE & ~filters.TEXT & ~filters.COMMAND & (
                filters.VOICE | filters.AUDIO | filters.VIDEO_NOTE
                | filters.PHOTO | filters.VIDEO | filters.ANIMATION | filters.Document.ALL
            ),
            handle_media_message,
        )
    )
    application.add_error_handler(error_handler)

    webhook = webhook_settings()

    if webhook:
        if not server_has_turn(webhook["webhook_url"]):
            log.info("Bot kompyuterda ishlayapti, server kutib turadi")
            return

        # Hosting dasturni veb-sayt sifatida ishga tushirganda: Telegram
        # xabarlarni o'zi shu manzilga yuboradi va uxlab qolgan botni uyg'otadi
        log.info("Bot webhook rejimida ishga tushdi (port %s)", webhook["port"])
        application.run_webhook(**webhook)
    else:
        log.info("Bot ishga tushdi")
        application.run_polling()


if __name__ == "__main__":
    main()
