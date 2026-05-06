import logging
import aiosqlite
import asyncio
from aiogram import Bot, Dispatcher, executor, types
from aiogram.contrib.fsm_storage.memory import MemoryStorage
from aiogram.dispatcher import FSMContext
from aiogram.dispatcher.filters.state import State, StatesGroup
from aiogram.utils.exceptions import MessageNotModified

# ================= SOZLAMALAR =================
TOKEN = "8760765401:AAGY5f_BJJqTKCzkOL5-gP0y0lq3KdXxaAk"
ADMIN_ID = 8274938812          # O'z ID raqamingizni yozing
GROUP_ID = -1003943941996     # Maxfiy guruh ID-si (bot admin bo'lishi shart)
PAYNET_NUMBER = "+998 93 004 11 16" # Paynet raqamingiz
DB_PATH = 'kino_baza.db'

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")

bot = Bot(token=TOKEN, parse_mode=types.ParseMode.HTML)
dp = Dispatcher(bot, storage=MemoryStorage())

# ================= BAZA VA HOLATLAR =================
class AdminStates(StatesGroup):
    waiting_for_name = State()
    waiting_for_part = State()

class PaymentState(StatesGroup):
    waiting_for_receipt = State()

async def init_db():
    async with aiosqlite.connect(DB_PATH) as db:
        # size (hajm) ustuni qo'shilgan yangi baza
        await db.execute('''CREATE TABLE IF NOT EXISTS movies
                         (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT, part INTEGER, file_id TEXT, size REAL)''')
        await db.execute('''CREATE TABLE IF NOT EXISTS purchases
                         (user_id INTEGER, movie_id INTEGER)''')
        await db.commit()

# ================= 1. ADMIN: KINO QO'SHISH VA O'CHIRISH =================

@dp.message_handler(content_types=['video'], user_id=ADMIN_ID)
async def start_add_movie(message: types.Message, state: FSMContext):
    # Kinoni serverga yuklamaymiz, faqat ID va hajmini (MB) xotiraga olamiz
    file_id = message.video.file_id
    size_mb = message.video.file_size / (1024 * 1024) if message.video.file_size else 0

    await state.update_data(file_id=file_id, size=size_mb)
    await AdminStates.waiting_for_name.set()
    await message.reply("🎬 Video qabul qilindi.\n\nIltimos, kino nomini yozing (Masalan: <i>Forsaj</i>):")

@dp.message_handler(state=AdminStates.waiting_for_name, user_id=ADMIN_ID)
async def get_movie_name(message: types.Message, state: FSMContext):
    await state.update_data(movie_name=message.text.strip())
    await AdminStates.waiting_for_part.set()
    await message.reply(f"🔢 <b>{message.text}</b> - ajoyib.\nEndi qismini yozing (Faqat raqam, masalan: <i>1</i>):")

@dp.message_handler(state=AdminStates.waiting_for_part, user_id=ADMIN_ID)
async def get_movie_part(message: types.Message, state: FSMContext):
    if not message.text.isdigit():
        return await message.reply("❌ Iltimos, qismni faqat raqamda yozing!")

    data = await state.get_data()
    m_name = data['movie_name']
    m_part = int(message.text)
    f_id = data['file_id']
    m_size = data['size']

    # Bazaga saqlash
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("INSERT INTO movies (name, part, file_id, size) VALUES (?, ?, ?, ?)",
                         (m_name, m_part, f_id, m_size))
        await db.commit()

    # Maxfiy guruhga yuborish
    try:
        await bot.send_video(GROUP_ID, f_id, caption=f"📦 Baza: <b>{m_name}</b> | {m_part}-qism")
        group_status = "Guruhga yuborildi."
    except Exception as e:
        group_status = f"Guruhga ketmadi (Xatolik yoki bot guruhda yo'q): {e}"

    await message.reply(f"✅ Tayyor!\n<b>{m_name}</b> ({m_part}-qism, {round(m_size, 1)} MB) bazaga qo'shildi.\n{group_status}")
    await state.finish()

@dp.message_handler(commands=['del'], user_id=ADMIN_ID)
async def delete_movie_cmd(message: types.Message):
    args = message.get_args()
    if not args.isdigit():
        return await message.reply("Kino ID raqamini yozing. Masalan: /del 5")

    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM movies WHERE id = ?", (int(args),))
        await db.commit()
    await message.reply("🗑 Kino bazadan o'chirildi.")

# ================= 2. USER: ASOSIY MENYU VA QISMLARNI TANLASH =================

@dp.message_handler(commands=['start'], state='*')
async def start_handler(message: types.Message, state: FSMContext):
    await state.finish() # Qolib ketgan jarayonlarni tozalash

    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT DISTINCT name FROM movies") as cursor:
            movies = await cursor.fetchall()

    if not movies:
        return await message.answer("🎬 Hozircha bazada kinolar yo'q.")

    markup = types.InlineKeyboardMarkup(row_width=2)
    for movie in movies:
        # name uzun bo'lsa callback xato bermasligi uchun qisqartirib olinadi
        markup.insert(types.InlineKeyboardButton(text=f"🎬 {movie[0]}", callback_data=f"list:{movie[0][:40]}"))

    await message.answer("<b>Assalomu alaykum!</b>\nKo'rmoqchi bo'lgan kinongizni tanlang:", reply_markup=markup)

@dp.callback_query_handler(lambda c: c.data.startswith('list:'))
async def list_parts(callback: types.CallbackQuery):
    movie_name = callback.data.split(':', 1)[1]
    user_id = callback.from_user.id

    async with aiosqlite.connect(DB_PATH) as db:
        # Kinoni nomi bilan qidirish (LIKE ishlatiladi, chunki nomi qisqartirilgan bo'lishi mumkin)
        async with db.execute("SELECT id, part FROM movies WHERE name LIKE ? ORDER BY part", (f"{movie_name}%",)) as cursor:
            parts = await cursor.fetchall()
        async with db.execute("SELECT movie_id FROM purchases WHERE user_id=?", (user_id,)) as cursor:
            bought = [row[0] for row in await cursor.fetchall()]

    markup = types.InlineKeyboardMarkup(row_width=1)
    is_multi = len(parts) > 1

    for m_id, p_num in parts:
        if m_id in bought:
            btn_text = f"✅ {p_num}-qism (Sizda bor)"
            action = f"get:{m_id}"
        elif not is_multi or p_num > 2:
            btn_text = f"🔒 {p_num}-qism (1,000 so'm)"
            action = f"buy:{m_id}"
        else:
            btn_text = f"📥 {p_num}-qism (Bepul)"
            action = f"get:{m_id}"

        markup.add(types.InlineKeyboardButton(text=btn_text, callback_data=action))

    markup.add(types.InlineKeyboardButton(text="⬅️ Orqaga", callback_data="back_to_main"))

    try:
        await callback.message.edit_text(f"🎥 <b>{movie_name}</b>\nQismlarni tanlang:", reply_markup=markup)
    except MessageNotModified:
        pass

@dp.callback_query_handler(text="back_to_main")
async def back_to_main(callback: types.CallbackQuery, state: FSMContext):
    await start_handler(callback.message, state)
    await callback.message.delete()

# ================= 3. USER: YUKLASH VA HAJM NAZORATI =================

@dp.callback_query_handler(lambda c: c.data.startswith('get:'))
async def check_size_and_send(callback: types.CallbackQuery):
    m_id = callback.data.split(':')[1]

    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT file_id, name, part, size FROM movies WHERE id=?", (m_id,)) as cursor:
            res = await cursor.fetchone()

    if res:
        f_id, name, part, size = res
        if size and size > 100: # Agar 100 MB dan katta bo'lsa
            markup = types.InlineKeyboardMarkup()
            markup.add(types.InlineKeyboardButton("✅ Ha, yuboravering", callback_data=f"force_get:{m_id}"))
            markup.add(types.InlineKeyboardButton("❌ Yo'q, keyinroq", callback_data="back_to_main"))

            await callback.message.answer(
                f"⚠️ <b>Diqqat!</b>\nBu kinoning hajmi <b>{round(size, 1)} MB</b>. Trafikingiz ko'p ketmasligi uchun <b>Wi-Fi</b> tarmog'iga ulanganda yuklab olishni maslahat beramiz.\n\nShunga qaramay, sizga yuboraymi?",
                reply_markup=markup
            )
            await callback.answer()
        else:
            await bot.send_video(callback.from_user.id, f_id, caption=f"🎬 <b>{name}</b> | {part}-qism")
            await callback.answer("Yuborilmoqda...")
    else:
        await callback.answer("Kino topilmadi", show_alert=True)

@dp.callback_query_handler(lambda c: c.data.startswith('force_get:'))
async def force_send(callback: types.CallbackQuery):
    m_id = callback.data.split(':')[1]
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT file_id, name, part FROM movies WHERE id=?", (m_id,)) as cursor:
            res = await cursor.fetchone()

    if res:
        await bot.send_video(callback.from_user.id, res[0], caption=f"🎬 <b>{res[1]}</b> | {res[2]}-qism")
        await callback.message.delete()
    await callback.answer()

# ================= 4. USER: TO'LOV TIZIMI =================

@dp.callback_query_handler(lambda c: c.data.startswith('buy:'))
async def process_buy(callback: types.CallbackQuery, state: FSMContext):
    m_id = callback.data.split(':')[1]
    await PaymentState.waiting_for_receipt.set()
    await state.update_data(mid=m_id)

    text = (f"💰 <b>To'lov miqdori: 1,000 so'm</b>\n\n"
            f"To'lov uchun raqam (Paynet):\n"
            f"📞 <code>{PAYNET_NUMBER}</code>\n\n"
            f"To'lov qilganingizdan so'ng, chekni (skrinshotni) menga rasm qilib yuboring.")
    await callback.message.answer(text)
    await callback.answer()

@dp.message_handler(state=PaymentState.waiting_for_receipt, content_types=['photo'])
async def check_sent(message: types.Message, state: FSMContext):
    data = await state.get_data()
    m_id = data.get('mid')

    markup = types.InlineKeyboardMarkup()
    markup.add(
        types.InlineKeyboardButton("✅ Tasdiqlash", callback_data=f"adm_ok:{message.from_user.id}:{m_id}"),
        types.InlineKeyboardButton("❌ Rad etish", callback_data=f"adm_no:{message.from_user.id}")
    )

    await bot.send_photo(ADMIN_ID, message.photo[-1].file_id,
                         caption=f"💸 <b>Yangi to'lov!</b>\nUser: <a href='tg://user?id={message.from_user.id}'>{message.from_user.full_name}</a>\nID: {message.from_user.id}",
                         reply_markup=markup)

    await message.answer("⏳ Chek qabul qilindi, admin tasdiqlashini kuting. Tasdiqlanishi bilanoq kino yuboriladi.")
    await state.finish()

# ================= 5. ADMIN: TASDIQLASH YOKI RAD ETISH =================

@dp.callback_query_handler(lambda c: c.data.startswith('adm_'), user_id=ADMIN_ID)
async def admin_decision(callback: types.CallbackQuery):
    parts = callback.data.split(':')
    action = parts[0]
    u_id = int(parts[1])

    if action == "adm_ok":
        m_id = parts[2]
        async with aiosqlite.connect(DB_PATH) as db:
            await db.execute("INSERT INTO purchases (user_id, movie_id) VALUES (?, ?)", (u_id, m_id))
            await db.commit()
            async with db.execute("SELECT file_id, name, part FROM movies WHERE id=?", (m_id,)) as cursor:
                res = await cursor.fetchone()

        await bot.send_message(u_id, "✅ To'lovingiz tasdiqlandi. Kino tayyor!")
        if res:
            await bot.send_video(u_id, res[0], caption=f"🎬 <b>{res[1]}</b> | {res[2]}-qism")
        await callback.message.edit_caption("✅ Tasdiqlandi va kino uzatildi.")
    else:
        await bot.send_message(u_id, "❌ To'lovingiz rad etildi. Chek xato yuborilgan yoki mablag' tushmagan bo'lishi mumkin.")
        await callback.message.edit_caption("❌ Rad etildi.")

# ================= 6. SO'ROV (QIDIRUV YOKI XAT) YUBORISH =================

@dp.message_handler(content_types=['text'])
async def user_request(message: types.Message):
    if message.text.startswith('/'): return

    await message.answer("🔍 Bu kino yoki matn hozircha bazamizda yo'q. Sizning xabaringiz adminga yetkazildi!")
    await bot.send_message(ADMIN_ID, f"❓ <b>Yangi so'rov/xabar:</b>\n👤 User: {message.from_user.full_name}\n💬 Matn: {message.text}")

# ================= ISHGA TUSHIRISH =================
if __name__ == '__main__':
    loop = asyncio.get_event_loop()
    loop.run_until_complete(init_db())
    executor.start_polling(dp, skip_updates=True)
