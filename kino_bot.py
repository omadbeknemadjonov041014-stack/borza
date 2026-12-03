import asyncio
import os
import sqlite3
from aiohttp import web
from aiogram import Bot, Dispatcher, F
from aiogram.filters import CommandStart, Command
from aiogram.types import (Message, CallbackQuery, ChatJoinRequest,
                           InlineKeyboardMarkup, InlineKeyboardButton)

BOT_TOKEN = os.environ["BOT_TOKEN"]
ADMIN_ID = int(os.environ.get("ADMIN_ID", "7578734259"))

# Yangi kanal qo'shish: shu ro'yxatga qo'shing
CHANNELS = [
    ("@kanllarbizda", "Birinchi kanal"),
    # ("@ikkinchi_kanal", "Ikkinchi kanal"),
]
INSTAGRAM_URL = "https://www.instagram.com/kinolar.suu?knvt=ZTZzNHlqOG56cWZ4"

bot = Bot(BOT_TOKEN)
dp = Dispatcher()

db = sqlite3.connect("movies.db")
db.execute("CREATE TABLE IF NOT EXISTS movies "
           "(code TEXT PRIMARY KEY, chat_id INTEGER, msg_id INTEGER)")
db.execute("CREATE TABLE IF NOT EXISTS requests "
           "(user_id INTEGER, chat_id INTEGER, name TEXT, status TEXT, "
           "PRIMARY KEY (user_id, chat_id))")
db.execute("CREATE TABLE IF NOT EXISTS ig_ok (user_id INTEGER PRIMARY KEY)")
db.execute("CREATE TABLE IF NOT EXISTS links (chat_id INTEGER PRIMARY KEY, link TEXT)")
db.commit()

# chat_id -> (nom, link)
CH = {}


async def setup_channels():
    for handle, name in CHANNELS:
        chat = await bot.get_chat(handle)
        # eski linkni bekor qilamiz
        row = db.execute("SELECT link FROM links WHERE chat_id=?", (chat.id,)).fetchone()
        if row:
            try:
                await bot.revoke_chat_invite_link(chat.id, row[0])
            except Exception:
                pass
        # har safar YANGI, so'rov bilan keladigan link yaratamiz
        inv = await bot.create_chat_invite_link(
            chat.id, name="bot-so'rov", creates_join_request=True)
        print("Yangi link:", inv.creates_join_request)
        db.execute("INSERT OR REPLACE INTO links VALUES (?, ?)", (chat.id, inv.invite_link))
        db.commit()
        CH[chat.id] = (name, inv.invite_link)


async def missing_channels(user_id: int):
    missing = []
    for chat_id in CH:
        r = db.execute("SELECT 1 FROM requests WHERE user_id=? AND chat_id=?",
                       (user_id, chat_id)).fetchone()
        if r:
            continue
        try:
            m = await bot.get_chat_member(chat_id, user_id)
            if m.status in ("left", "kicked"):
                missing.append(chat_id)
        except Exception:
            missing.append(chat_id)
    return missing


def ig_done(user_id: int) -> bool:
    return db.execute("SELECT 1 FROM ig_ok WHERE user_id=?", (user_id,)).fetchone() is not None


def join_kb(missing, need_ig):
    rows = [[InlineKeyboardButton(text=f"➕ {CH[c][0]}", url=CH[c][1])] for c in missing]
    if need_ig:
        rows.append([InlineKeyboardButton(text="📸 Instagram", url=INSTAGRAM_URL)])
    rows.append([InlineKeyboardButton(text="✅ Tekshirish", callback_data="check")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def gate(message: Message) -> bool:
    uid = message.chat.id
    missing = await missing_channels(uid)
    need_ig = not ig_done(uid)
    if missing or need_ig:
        await message.answer(
            "❗ Botdan foydalanish uchun:\n"
            "1) Kanal tugmasini bosing va «So'rov yuborish» ni bosing\n"
            "2) Instagramga obuna bo'ling\n"
            "So'ng botga qaytib «Tekshirish» ni bosing.",
            reply_markup=join_kb(missing, need_ig))
        return False
    return True


@dp.channel_post(F.video | F.document)
async def save_movie(post: Message):
    if not post.caption:
        return
    code = post.caption.strip().split()[0]
    db.execute("INSERT OR REPLACE INTO movies VALUES (?, ?, ?)",
               (code, post.chat.id, post.message_id))
    db.commit()


# ---------- Qo'shilish so'rovlari ----------
@dp.chat_join_request()
async def on_join_request(req: ChatJoinRequest):
    if req.chat.id not in CH:
        return
    user = req.from_user
    name = user.full_name + (f" (@{user.username})" if user.username else "")
    db.execute("INSERT OR REPLACE INTO requests VALUES (?, ?, ?, 'pending')",
               (user.id, req.chat.id, name))
    db.commit()
    kb = InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="✅ Qabul qilish",
                             callback_data=f"ap:{req.chat.id}:{user.id}")]])
    await bot.send_message(
        ADMIN_ID, f"🆕 So'rov: {name}\nKanal: {CH[req.chat.id][0]}", reply_markup=kb)
    try:
        await bot.send_message(
            req.user_chat_id,
            "✅ So'rovingiz yuborildi. Instagramga ham obuna bo'lib, "
            "botga qaytib «Tekshirish» ni bosing.")
    except Exception:
        pass


async def approve(chat_id: int, user_id: int) -> bool:
    try:
        await bot.approve_chat_join_request(chat_id, user_id)
    except Exception:
        pass  # allaqachon qabul qilingan yoki so'rov bekor qilingan
    db.execute("UPDATE requests SET status='approved' WHERE user_id=? AND chat_id=?",
               (user_id, chat_id))
    db.commit()
    return True


@dp.callback_query(F.data.startswith("ap:"))
async def approve_one(call: CallbackQuery):
    if call.from_user.id != ADMIN_ID:
        return await call.answer()
    _, chat_id, user_id = call.data.split(":")
    await approve(int(chat_id), int(user_id))
    await call.message.edit_text(call.message.text + "\n\n✅ Qabul qilindi")


@dp.message(Command("requests"))
async def list_requests(message: Message):
    if message.from_user.id != ADMIN_ID:
        return
    rows = db.execute(
        "SELECT user_id, chat_id, name FROM requests WHERE status='pending'").fetchall()
    if not rows:
        return await message.answer("Kutayotgan so'rov yo'q.")
    kb = [[InlineKeyboardButton(text=f"✅ Hammasini qabul qilish ({len(rows)})",
                                callback_data="apall")]]
    for uid, cid, name in rows[:20]:
        kb.append([InlineKeyboardButton(text=f"✅ {name[:40]}",
                                        callback_data=f"ap:{cid}:{uid}")])
    await message.answer(f"Kutayotgan so'rovlar: {len(rows)}",
                         reply_markup=InlineKeyboardMarkup(inline_keyboard=kb))


@dp.callback_query(F.data == "apall")
async def approve_all(call: CallbackQuery):
    if call.from_user.id != ADMIN_ID:
        return await call.answer()
    rows = db.execute("SELECT user_id, chat_id FROM requests WHERE status='pending'").fetchall()
    await call.message.edit_text("⏳ Qabul qilinmoqda...")
    for uid, cid in rows:
        await approve(uid, cid)
        await asyncio.sleep(0.1)
    await call.message.edit_text(f"✅ {len(rows)} ta so'rov qabul qilindi.")


# ---------- Asosiy bot ----------
@dp.message(CommandStart())
async def start(message: Message):
    if await gate(message):
        await message.answer("🎬 Xush kelibsiz! Kino kodini yuboring.")


@dp.callback_query(F.data == "check")
async def check(call: CallbackQuery):
    missing = await missing_channels(call.from_user.id)
    if missing:
        return await call.answer("Avval kanallarga so'rov yuboring!", show_alert=True)
    db.execute("INSERT OR IGNORE INTO ig_ok VALUES (?)", (call.from_user.id,))
    db.commit()
    await call.message.edit_text("✅ Rahmat! Endi kino kodini yuboring.")


@dp.message(F.text)
async def get_movie(message: Message):
    if not await gate(message):
        return
    code = message.text.strip()
    row = db.execute("SELECT chat_id, msg_id FROM movies WHERE code=?", (code,)).fetchone()
    if not row:
        return await message.answer("❌ Bunday kodli kino topilmadi.")
    await bot.copy_message(message.chat.id, row[0], row[1])


async def health(request):
    return web.Response(text="OK")


async def main():
    await setup_channels()
    app = web.Application()
    app.router.add_get("/", health)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", int(os.environ.get("PORT", 10000)))
    await site.start()
    await dp.start_polling(
        bot, allowed_updates=["message", "callback_query",
                              "channel_post", "chat_join_request"])


if __name__ == "__main__":
    asyncio.run(main())
