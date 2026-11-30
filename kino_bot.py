import asyncio
import os
import sqlite3
from aiohttp import web
from aiogram import Bot, Dispatcher, F
from aiogram.filters import CommandStart
from aiogram.types import (Message, CallbackQuery,
                           InlineKeyboardMarkup, InlineKeyboardButton)

BOT_TOKEN = os.environ["BOT_TOKEN"]
REQUIRED_CHANNELS = ["@kanllarbizda"]

bot = Bot(BOT_TOKEN)
dp = Dispatcher()

db = sqlite3.connect("movies.db")
db.execute("CREATE TABLE IF NOT EXISTS movies "
           "(code TEXT PRIMARY KEY, chat_id INTEGER, msg_id INTEGER)")
db.commit()


async def not_joined(user_id: int) -> list[str]:
    missing = []
    for ch in REQUIRED_CHANNELS:
        try:
            m = await bot.get_chat_member(ch, user_id)
            if m.status in ("left", "kicked"):
                missing.append(ch)
        except Exception:
            missing.append(ch)
    return missing


def join_kb(channels):
    rows = [[InlineKeyboardButton(text=f"➕ {ch}", url=f"https://t.me/{ch.lstrip('@')}")]
            for ch in channels]
    rows.append([InlineKeyboardButton(text="✅ Tekshirish", callback_data="check")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def ask_to_join(message: Message, missing):
    await message.answer(
        "❗ Botdan foydalanish uchun quyidagi kanallarga a'zo bo'ling:",
        reply_markup=join_kb(missing),
    )


@dp.channel_post(F.video | F.document)
async def save_movie(post: Message):
    if not post.caption:
        return
    code = post.caption.strip().split()[0]
    db.execute("INSERT OR REPLACE INTO movies VALUES (?, ?, ?)",
               (code, post.chat.id, post.message_id))
    db.commit()


@dp.message(CommandStart())
async def start(message: Message):
    missing = await not_joined(message.from_user.id)
    if missing:
        return await ask_to_join(message, missing)
    await message.answer("🎬 Xush kelibsiz! Kino kodini yuboring.")


@dp.callback_query(F.data == "check")
async def check(call: CallbackQuery):
    missing = await not_joined(call.from_user.id)
    if missing:
        await call.answer("Hali hamma kanalga a'zo bo'lmadingiz!", show_alert=True)
        return
    await call.message.edit_text("✅ Rahmat! Endi kino kodini yuboring.")


@dp.message(F.text)
async def get_movie(message: Message):
    missing = await not_joined(message.from_user.id)
    if missing:
        return await ask_to_join(message, missing)
    code = message.text.strip()
    row = db.execute("SELECT chat_id, msg_id FROM movies WHERE code=?", (code,)).fetchone()
    if not row:
        return await message.answer("❌ Bunday kodli kino topilmadi.")
    await bot.copy_message(message.chat.id, row[0], row[1])


async def health(request):
    return web.Response(text="OK")


async def main():
    app = web.Application()
    app.router.add_get("/", health)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", int(os.environ.get("PORT", 10000)))
    await site.start()
    await dp.start_polling(bot, allowed_updates=["message", "callback_query", "channel_post"])


if __name__ == "__main__":
    asyncio.run(main())
