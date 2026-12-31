# InstaSaveGet Bot

Instagram, YouTube, TikTok, Facebook, Pinterest va X (Twitter) dan video, rasm
hamda musiqa yuklab beruvchi Telegram bot.

## Imkoniyatlar

- **Video va rasm yuklash**: Instagram, YouTube (Shorts ham), TikTok, Facebook,
  Pinterest yoki X havolasi yuborilsa, bot videoni yoki rasmni yuklab beradi.
- **Karusel**: bir nechta rasm yoki videodan iborat Instagram va X postlari
  bitta albom bo'lib keladi (10 tagacha).
- **Sifat tanlash**: YouTube havolasida avval 360p, 720p yoki faqat MP3
  tugmalari chiqadi. Shorts esa darhol yuklanadi.
- **«🎵 Musiqa» tugmasi**: har bir video tagida turadi; bosilsa, o'sha
  videoning ovozi MP3 bo'lib keladi.
- **Dumaloq video**: botga oddiy video yuborilsa (20 MB gacha) yoki yuklangan
  video tagidagi «⚪️ Dumaloq» tugmasi bosilsa, dumaloq video bo'lib keladi.
  1 daqiqadan uzun videoning birinchi daqiqasi olinadi.
- **Qo'shiq qidirish**: ijrochi ismi, qo'shiq nomi yoki matnidan parcha
  yozilsa, bot 10 tadan natija ko'rsatadi (⬅️ ➡️ bilan sahifalanadi).
  Tanlangan qo'shiq MP3 bo'lib keladi.
- **«📝 Qo'shiq matni» tugmasi**: har bir MP3 tagida turadi; matn ochiq
  [lrclib.net](https://lrclib.net) bazasidan olinadi.
- **Ovozli qidiruv**: ovozli xabar yuborilsa, bot yangrab turgan qo'shiqni
  taniydi (AudD) yoki aytilgan nom va so'zlarni matnga aylantirib (Groq
  Whisper) qidiradi. Kalitlar berilmasa, bu imkoniyat o'chiq turadi.
- **Admin uchun**: `/stats` statistika, `/oxirgi` oxirgi yuklangan 20 ta
  video yoki qo'shiq (havolasi bilan), `/top` eng ko'p yuklanganlar,
  `/xabar` barcha foydalanuvchilarga xabar tarqatish (`/bekor` bekor qiladi).
  O'z Telegram ID'ingizni `/id` buyrug'i ko'rsatadi.

Statistika uchun faqat foydalanuvchining Telegram ID raqami va oxirgi kirish
vaqti saqlanadi (`data/stats.json`); ism va xabar matnlari yozilmaydi.
Yuklashlar ro'yxatida qaysi video yuklangani bor, lekin uni kim yuklagani yo'q.

## O'rnatish

1. Python 3.10 yoki undan yangisini o'rnating.
2. Kutubxonalarni o'rnating:

   ```
   pip install -r requirements.txt
   ```

   `ffmpeg` va `deno` ham shu buyruq bilan o'rnatiladi, ularni alohida
   yuklash shart emas.

3. `.env.example` faylidan nusxa olib, nomini `.env` qiling va ichiga
   [@BotFather](https://t.me/BotFather) bergan tokenni yozing:

   ```
   BOT_TOKEN=123456:ABC...
   ```

4. Botni ishga tushiring:

   ```
   python main.py
   ```

## Windows'da doimiy ishlatish

`start_bot.cmd` faylini ikki marta bosing va oynasini ochiq qoldiring. Bot
to'xtab qolsa, 10 soniyadan keyin o'zi qayta yoqiladi, ikkinchi nusxasi esa
yoqilmaydi. Yozuvlar `data/bot.log` faylida.

## Hostingda ishga tushirish (webhook rejimi)

Bot sukut bo'yicha polling rejimida ishlaydi. Uni dasturni veb-sayt sifatida
ishga tushiradigan va bo'sh turganda uxlatib qo'yadigan hostingga (masalan,
alwaysdata "User program" sayti) joylash uchun muhit o'zgaruvchisini bering:

```
WEBHOOK_URL=https://sizning-manzilingiz
```

Port va IP hosting bergan `PORT` va `IP` o'zgaruvchilaridan olinadi. Shunda
Telegram xabarlarni shu manzilga o'zi yuboradi va uxlab qolgan botni uyg'otadi.

## Kompyuter va server navbat bilan

Bitta token bilan bot bir vaqtda faqat bitta joyda ishlaydi. Kompyuterdagi bot
yoqilsa, navbat unga o'tadi. U o'chsa, serverda har 5 daqiqada ishga tushadigan
`takeover.py` javobsiz xabarni ko'rib, navbatni serverga qaytaradi. Buning uchun
serverdagi `.env` faylida `WEBHOOK_URL` ham bo'lishi kerak.

## Qanday ishlaydi

- Video va musiqa `yt-dlp` orqali yuklanadi, qidiruv YouTube'da bajariladi.
- Yuklangan fayllar `cache/` papkasida 6 soat saqlanadi.
- Telegram bergan `file_id` 30 kun eslab qolinadi, shuning uchun bir xil
  video yoki qo'shiq qayta so'ralsa, bot uni bir zumda yuboradi.
- YouTube videosi 50 MB ga sig'adigan eng yaxshi sifatda (720p gacha) olinadi.
- Bir foydalanuvchi bir vaqtda ko'pi bilan 2 ta so'rov bajara oladi.

## Cheklovlar

- Yopiq profil va yopiq videolar yuklanmaydi.
- 50 MB dan katta fayllar yuborilmaydi (Telegram Bot API cheklovi).
- Musiqa 30 daqiqadan uzun bo'lmasligi kerak.
- Jonli efirlar yuklanmaydi.
- Instagram'dagi bir nechta rasm yoki videodan iborat postlardan (karusel)
  hozircha faqat bittasi yuklanadi.

## Yuklash ishlamay qolsa

Saytlar tez-tez o'zgaradi. Yuklash to'xtab qolsa, avval `yt-dlp` ni yangilang:

```
pip install -U "yt-dlp[default]"
```
