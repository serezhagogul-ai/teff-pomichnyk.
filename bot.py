import os
import sqlite3
import secrets
import logging
from datetime import datetime, timezone

from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command, CommandStart
from aiogram.types import (
    Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton,
    ReplyKeyboardMarkup, KeyboardButton
)
from aiogram.utils.deep_linking import create_start_link
from aiogram.enums import ContentType

BOT_TOKEN = os.environ["BOT_TOKEN"]
ADMIN_ID = int(os.environ["ADMIN_ID"])
DB_PATH = os.getenv("DB_PATH", "teff_pomichnyk.sqlite3")

OBJECTS = [
    "Західний Буг",
    "TB Fruit Pro",
    "Відродження",
    "Міронівка",
    "Буковина",
    "Vit Agro Energy",
    "Vit Agro Воловськ",
]

logging.basicConfig(level=logging.INFO)
bot = Bot(BOT_TOKEN)
dp = Dispatcher()

def db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    with db() as c:
        c.execute("""CREATE TABLE IF NOT EXISTS users(
            user_id INTEGER PRIMARY KEY, role TEXT NOT NULL, joined_at TEXT NOT NULL
        )""")
        c.execute("""CREATE TABLE IF NOT EXISTS invites(
            code TEXT PRIMARY KEY, role TEXT NOT NULL, created_at TEXT NOT NULL,
            used_by INTEGER
        )""")
        c.execute("""CREATE TABLE IF NOT EXISTS files(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            object_name TEXT NOT NULL, section TEXT NOT NULL,
            file_id TEXT NOT NULL, file_type TEXT NOT NULL,
            file_name TEXT, uploader_id INTEGER NOT NULL,
            created_at TEXT NOT NULL
        )""")
        c.execute("INSERT OR IGNORE INTO users(user_id, role, joined_at) VALUES(?, 'admin', ?)",
                  (ADMIN_ID, datetime.now(timezone.utc).isoformat()))

def role_of(user_id):
    if user_id == ADMIN_ID:
        return "admin"
    with db() as c:
        row = c.execute("SELECT role FROM users WHERE user_id=?", (user_id,)).fetchone()
    return row["role"] if row else None

def main_menu(role):
    rows = [
        [KeyboardButton(text="Табель-звіт")],
        [KeyboardButton(text="Креслення")],
    ]
    if role in ("admin", "foreman"):
        rows.append([KeyboardButton(text="Завантажити табель PDF")])
        rows.append([KeyboardButton(text="Завантажити креслення PDF")])
    rows.append([KeyboardButton(text="Медія")])
    rows.append([KeyboardButton(text="Додати медіа")])
    if role == "admin":
        rows.append([KeyboardButton(text="Адміністратор")])
    return ReplyKeyboardMarkup(keyboard=rows, resize_keyboard=True)

def object_keyboard(prefix):
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=name, callback_data=f"{prefix}:{i}")]
        for i, name in enumerate(OBJECTS)
    ])

def file_keyboard(section, object_index):
    with db() as c:
        rows = c.execute(
            "SELECT id, file_name, file_type, created_at FROM files "
            "WHERE section=? AND object_name=? ORDER BY id DESC LIMIT 50",
            (section, OBJECTS[object_index])
        ).fetchall()
    buttons = []
    for row in rows:
        label = row["file_name"] or f'{row["file_type"]} • {row["created_at"][:10]}'
        label = label[:55]
        buttons.append([InlineKeyboardButton(
            text=label, callback_data=f"get:{row['id']}"
        )])
    if not buttons:
        buttons = [[InlineKeyboardButton(text="Поки немає файлів", callback_data="noop")]]
    return InlineKeyboardMarkup(inline_keyboard=buttons)

@dp.message(CommandStart())
async def start(message: Message):
    user_id = message.from_user.id
    payload = (message.text or "").partition(" ")[2].strip()
    role = role_of(user_id)
    if role is None and payload.startswith("invite_"):
        code = payload.removeprefix("invite_")
        with db() as c:
            invite = c.execute(
                "SELECT role, used_by FROM invites WHERE code=?", (code,)
            ).fetchone()
            if invite and invite["used_by"] is None:
                c.execute("INSERT OR REPLACE INTO users(user_id, role, joined_at) VALUES(?,?,?)",
                          (user_id, invite["role"], datetime.now(timezone.utc).isoformat()))
                c.execute("UPDATE invites SET used_by=? WHERE code=?", (user_id, code))
                role = invite["role"]
    if role is None:
        await message.answer("Доступ закритий. Попросіть адміністратора надіслати вам запрошення.")
        return
    await message.answer(
        "Вітаю у teff-помічник!\nОберіть потрібний розділ у меню.",
        reply_markup=main_menu(role)
    )

@dp.message(F.text.in_({"Табель-звіт", "Креслення", "Медія"}))
async def browse_section(message: Message):
    role = role_of(message.from_user.id)
    if not role:
        return
    section = {"Табель-звіт": "timesheet", "Креслення": "drawings", "Медія": "media"}[message.text]
    await message.answer("Оберіть об'єкт:", reply_markup=object_keyboard(f"browse_{section}"))

@dp.callback_query(F.data.startswith("browse_"))
async def browse_object(callback: CallbackQuery):
    role = role_of(callback.from_user.id)
    if not role:
        await callback.answer("Немає доступу", show_alert=True)
        return
    prefix, index = callback.data.rsplit(":", 1)
    section = prefix.removeprefix("browse_")
    idx = int(index)
    title = {"timesheet": "Табель-звіт", "drawings": "Креслення", "media": "Медія"}[section]
    await callback.message.answer(
        f"{title} — {OBJECTS[idx]}\nОберіть файл:",
        reply_markup=file_keyboard(section, idx)
    )
    await callback.answer()

@dp.callback_query(F.data.startswith("get:"))
async def get_file(callback: CallbackQuery):
    if not role_of(callback.from_user.id):
        await callback.answer("Немає доступу", show_alert=True)
        return
    file_pk = int(callback.data.split(":")[1])
    with db() as c:
        row = c.execute("SELECT * FROM files WHERE id=?", (file_pk,)).fetchone()
    if not row:
        await callback.answer("Файл не знайдено", show_alert=True)
        return
    if row["file_type"] == "photo":
        await callback.message.answer_photo(row["file_id"], caption=row["file_name"] or "")
    elif row["file_type"] == "video":
        await callback.message.answer_video(row["file_id"], caption=row["file_name"] or "")
    else:
        await callback.message.answer_document(row["file_id"], caption=row["file_name"] or "")
    await callback.answer()

@dp.message(F.text.in_({"Завантажити табель PDF", "Завантажити креслення PDF", "Додати медіа"}))
async def upload_start(message: Message):
    role = role_of(message.from_user.id)
    if not role:
        return
    if message.text == "Завантажити табель PDF" and role not in ("admin", "foreman"):
        return
    if message.text == "Завантажити креслення PDF" and role not in ("admin", "foreman"):
        return
    section = {
        "Завантажити табель PDF": "timesheet",
        "Завантажити креслення PDF": "drawings",
        "Додати медіа": "media",
    }[message.text]
    await message.answer("Оберіть об'єкт для завантаження:",
                         reply_markup=object_keyboard(f"upload_{section}"))

@dp.callback_query(F.data.startswith("upload_"))
async def choose_upload_object(callback: CallbackQuery):
    role = role_of(callback.from_user.id)
    if not role:
        await callback.answer("Немає доступу", show_alert=True)
        return
    prefix, index = callback.data.rsplit(":", 1)
    section = prefix.removeprefix("upload_")
    if section in ("timesheet", "drawings") and role not in ("admin", "foreman"):
        await callback.answer("Завантаження доступне лише бригадирам", show_alert=True)
        return
    idx = int(index)
    pending[callback.from_user.id] = (section, OBJECTS[idx])
    prompt = {
        "timesheet": "Надішліть PDF-файл табеля.",
        "drawings": "Надішліть PDF-файл креслення.",
        "media": "Надішліть фото або відео.",
    }[section]
    await callback.message.answer(f"{OBJECTS[idx]}\n{prompt}")
    await callback.answer()

pending = {}

@dp.message(F.document | F.photo | F.video)
async def receive_file(message: Message):
    role = role_of(message.from_user.id)
    target = pending.get(message.from_user.id)
    if not role or not target:
        return
    section, object_name = target
    file_id, file_type, file_name = None, None, None
    if message.document:
        if section in ("timesheet", "drawings"):
            if message.document.mime_type != "application/pdf":
                await message.answer("Потрібен саме PDF-файл.")
                return
        elif section == "media":
            mime = message.document.mime_type or ""
            if not (mime.startswith("image/") or mime.startswith("video/")):
                await message.answer("У розділ «Медія» можна додавати фото або відео.")
                return
        file_id = message.document.file_id
        file_type = "document"
        file_name = message.document.file_name
    elif message.photo and section == "media":
        file_id = message.photo[-1].file_id
        file_type = "photo"
        file_name = message.caption or "Фото"
    elif message.video and section == "media":
        file_id = message.video.file_id
        file_type = "video"
        file_name = message.caption or "Відео"
    else:
        await message.answer("Для цього розділу такий тип файлу не підходить.")
        return
    with db() as c:
        c.execute(
            "INSERT INTO files(object_name, section, file_id, file_type, file_name, uploader_id, created_at) "
            "VALUES(?,?,?,?,?,?,?)",
            (object_name, section, file_id, file_type, file_name,
             message.from_user.id, datetime.now(timezone.utc).isoformat())
        )
    pending.pop(message.from_user.id, None)
    await message.answer("Файл збережено. Попередні файли залишилися доступними.")

@dp.message(F.text == "Адміністратор")
async def admin_menu(message: Message):
    if role_of(message.from_user.id) != "admin":
        return
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="Запросити користувача", callback_data="invite:user")],
        [InlineKeyboardButton(text="Запросити бригадира", callback_data="invite:foreman")],
        [InlineKeyboardButton(text="Список користувачів", callback_data="users:list")],
    ])
    await message.answer("Панель адміністратора:", reply_markup=kb)

@dp.callback_query(F.data.startswith("invite:"))
async def create_invite(callback: CallbackQuery):
    if role_of(callback.from_user.id) != "admin":
        await callback.answer("Лише адміністратор", show_alert=True)
        return
    role = callback.data.split(":")[1]
    code = secrets.token_urlsafe(8)
    with db() as c:
        c.execute("INSERT INTO invites(code, role, created_at) VALUES(?,?,?)",
                  (code, role, datetime.now(timezone.utc).isoformat()))
    link = await create_start_link(bot, f"invite_{code}", encode=False)
    label = "бригадира" if role == "foreman" else "користувача"
    await callback.message.answer(f"Запрошення для {label}:\n{link}\nПосилання можна використати один раз.")
    await callback.answer()

@dp.callback_query(F.data == "users:list")
async def list_users(callback: CallbackQuery):
    if role_of(callback.from_user.id) != "admin":
        await callback.answer("Лише адміністратор", show_alert=True)
        return
    with db() as c:
        rows = c.execute("SELECT user_id, role FROM users ORDER BY role, user_id").fetchall()
    text = "\n".join(f'{r["user_id"]} — {r["role"]}' for r in rows) or "Немає користувачів"
    await callback.message.answer(text)
    await callback.answer()

@dp.callback_query(F.data == "noop")
async def noop(callback: CallbackQuery):
    await callback.answer()

@dp.message(Command("id"))
async def show_id(message: Message):
    await message.answer(f"Ваш Telegram ID: {message.from_user.id}")

async def main():
    init_db()
    await dp.start_polling(bot)

if __name__ == "__main__":
    import asyncio
    asyncio.run(main())
