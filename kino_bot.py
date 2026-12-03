import asyncio
import os
import sqlite3
from aiohttp import web
from aiogram import Bot, Dispatcher, F
from aiogram.filters import CommandStart, Command
from aiogram.types import (Message, CallbackQuery,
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
db.commit()

# chat_id -> nom
CH = {}


async def setup_channels():
    for handle, name in CHANNELS:
        try:
            chat = await bot.get_chat(handle)
            CH[chat.id] = name
        except Exception as e:
            print("Kanal topilmadi:", handle, e)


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
    rows = [[InlineKeyboardButton(text=f"➕ {CH[c]}", callback_data=f"req:{c}")]
            for c in missing]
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
            "1) Kanallarga «a'zo bo'lish» tugmasini bosing (so'rov yuboriladi)\n"
            "2) Instagramga obuna bo'ling\n"
            "So'ng «Tekshirish» ni bosing.",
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


# ---------- So'rov yuborish (bot ichida) ----------
@dp.callback_query(F.data.startswith("req:"))
async def send_request(call: CallbackQuery):
    chat_id = int(call.data.split(":")[1])
    if chat_id not in CH:
        return await call.answer()
    user = call.from_user
    name = user.full_name + (f" (@{user.username})" if user.username else "")
    exists = db.execute("SELECT 1 FROM requests WHERE user_id=? AND chat_id=?",
                        (user.id, chat_id)).fetchone()
    if not exists:
        db.execute("INSERT INTO requests VALUES (?, ?, ?, 'pending')",
                   (user.id, chat_id, name))
        db.commit()
        kb = InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="✅ Qabul qilish",
                                 callback_data=f"ap:{chat_id}:{user.id}")]])
        try:
            await bot.send_message(
                ADMIN_ID, f"🆕 So'rov: {name}\nKanal: {CH[chat_id]}", reply_markup=kb)
        except Exception:
            pass
    await call.answer("✅ So'rovingiz yuborildi!", show_alert=True)
    missing = await missing_channels(user.id)
    try:
        await call.message.edit_reply_markup(
            reply_markup=join_kb(missing, not ig_done(user.id)))
    except Exception:
        pass


async def approve(chat_id: int, user_id: int) -> bool:
    try:
        inv = await bot.create_chat_invite_link(chat_id, member_limit=1)
        kb = InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="📢 Kanalga kirish", url=inv.invite_link)]])
        await bot.send_message(
            user_id, f"✅ So'rovingiz qabul qilindi! {CH.get(chat_id, '')}ga kiring:",
            reply_markup=kb)
    except Exception:
        return False
    db.execute("UPDATE requests SET status='approved' WHERE user_id=? AND chat_id=?",
               (user_id, chat_id))
    db.commit()
    return True


@dp.callback_query(F.data.startswith("ap:"))
async def approve_one(call: CallbackQuery):
    if call.from_user.id != ADMIN_ID:
        return await call.answer()
    _, chat_id, user_id = call.data.split(":")
    ok = await approve(int(chat_id), int(user_id))
    if ok:
        await call.message.edit_text(call.message.text + "\n\n✅ Qabul qilindi")
    else:
        await call.answer("Xato: bot kanalda admin emas yoki user botni bloklagan",
                          show_alert=True)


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
    done = 0
    for uid, cid in rows:
        if await approve(cid, uid):
            done += 1
        await asyncio.sleep(0.1)
    await call.message.edit_text(f"✅ {done}/{len(rows)} ta so'rov qabul qilindi.")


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
        bot, allowed_updates=["message", "callback_query", "channel_post"])


if __name__ == "__main__":
    asyncio.run(main())
