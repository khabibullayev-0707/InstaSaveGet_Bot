"""Kompyuterdagi bot o'chiq bo'lsa, navbatni serverga o'tkazadi.

Hostingda bir necha daqiqada bir ishga tushiriladi. Bitta token bilan bot faqat
bitta joyda ishlay oladi, shuning uchun:

- kompyuterdagi bot yoqilganda webhook o'chadi va xabarlarni o'zi oladi;
- u o'chsa, xabarlar Telegram'da yig'ilib qoladi. Shunda bu dastur webhook'ni
  qayta o'rnatadi va Telegram serverdagi botni uyg'otadi.
"""

import hashlib
import json
import os
import sys
import time
import urllib.parse
import urllib.request

API = os.getenv("TELEGRAM_API", "https://api.telegram.org")

# Bir lahzalik navbatni "bot o'chiq" deb o'ylamaslik uchun ikki marta tekshiriladi
CHECK_PAUSE = float(os.getenv("TAKEOVER_PAUSE", "15"))


def read_env(path: str) -> dict:
    values = {}

    with open(path, encoding="utf-8") as file:
        for line in file:
            name, sign, value = line.strip().partition("=")

            if sign and not name.startswith("#"):
                values[name.strip()] = value.strip().strip("\"'")

    return values


def call(token: str, method: str, **params) -> dict:
    data = urllib.parse.urlencode(params).encode() if params else None

    with urllib.request.urlopen(f"{API}/bot{token}/{method}", data=data, timeout=20) as response:
        return json.load(response)["result"]


def nobody_answers(token: str) -> bool:
    info = call(token, "getWebhookInfo")
    return not info.get("url") and info.get("pending_update_count", 0) > 0


def main() -> str:
    env = read_env(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"))
    token, base_url = env.get("BOT_TOKEN", ""), env.get("WEBHOOK_URL", "").rstrip("/")

    if not token or not base_url:
        return "BOT_TOKEN yoki WEBHOOK_URL .env faylida yo'q"

    # --now: tekshirmasdan, navbatni darhol serverga beradi
    if "--now" not in sys.argv:
        if not nobody_answers(token):
            return "hammasi joyida"

        time.sleep(CHECK_PAUSE)

        if not nobody_answers(token):
            return "hammasi joyida"

    # main.py dagi webhook_settings() bilan bir xil manzil
    secret = hashlib.sha256(token.encode("utf-8")).hexdigest()[:32]
    call(token, "setWebhook", url=f"{base_url}/{secret}", secret_token=secret)
    return "navbat serverga o'tdi"


if __name__ == "__main__":
    try:
        print(main())
    except Exception as error:
        # Xato matnida token bo'lishi mumkin, shuning uchun faqat turi yoziladi
        sys.exit(f"Tekshirib bo'lmadi: {type(error).__name__}")
