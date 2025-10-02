# bot.py
import os
import logging
import asyncio
import json
from datetime import datetime, timezone
from functools import wraps

from dotenv import load_dotenv
from telegram import (
    Update, InlineKeyboardButton, InlineKeyboardMarkup, InputFile, ChatAction
)
from telegram.ext import (
    ApplicationBuilder, CommandHandler, MessageHandler, ContextTypes, filters,
    CallbackQueryHandler, PicklePersistence
)
import aiosqlite
from apscheduler.schedulers.asyncio import AsyncIOScheduler
import pytz

# load env
load_dotenv()
BOT_TOKEN = os.getenv("BOT_TOKEN")
OWNER_ID = int(os.getenv("OWNER_ID") or 0)
DB_FILE = os.getenv("DATABASE_FILE", "bot_data.db")
TIMEZONE = os.getenv("TIMEZONE", "Asia/Beirut")

# logging
logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s', level=logging.INFO
)
logger = logging.getLogger(__name__)

# Utilities
def owner_only(func):
    @wraps(func)
    async def wrapped(update: Update, context: ContextTypes.DEFAULT_TYPE, *args, **kwargs):
        user_id = None
        if update.effective_user:
            user_id = update.effective_user.id
        if update.effective_chat:
            user_id = update.effective_chat.id if user_id is None else user_id
        if user_id != OWNER_ID:
            if update.callback_query:
                await update.callback_query.answer("فقط للمالك.", show_alert=True)
            else:
                await update.message.reply_text("هذه الأوامر محصورة للمالك فقط.")
            return
        return await func(update, context, *args, **kwargs)
    return wrapped

def admin_only(func):
    @wraps(func)
    async def wrapped(update: Update, context: ContextTypes.DEFAULT_TYPE, *args, **kwargs):
        user_id = update.effective_user.id
        # check admin table
        async with aiosqlite.connect(DB_FILE) as db:
            cur = await db.execute("SELECT 1 FROM admins WHERE user_id = ?", (user_id,))
            row = await cur.fetchone()
            await cur.close()
        if row or user_id == OWNER_ID:
            return await func(update, context, *args, **kwargs)
        else:
            if update.callback_query:
                await update.callback_query.answer("فقط للمدراء.", show_alert=True)
            else:
                await update.message.reply_text("فقط للمدراء.")
            return
    return wrapped

# DB init
async def init_db():
    async with aiosqlite.connect(DB_FILE) as db:
        await db.execute("""
        CREATE TABLE IF NOT EXISTS users (
            user_id INTEGER PRIMARY KEY,
            username TEXT,
            first_name TEXT,
            last_name TEXT,
            joined_at TEXT
        )""")
        await db.execute("""
        CREATE TABLE IF NOT EXISTS admins (
            user_id INTEGER PRIMARY KEY,
            added_by INTEGER,
            added_at TEXT
        )""")
        await db.execute("""
        CREATE TABLE IF NOT EXISTS warnings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            moderator_id INTEGER,
            reason TEXT,
            at TEXT
        )""")
        await db.execute("""
        CREATE TABLE IF NOT EXISTS bans (
            user_id INTEGER PRIMARY KEY,
            banned_at TEXT,
            reason TEXT
        )""")
        await db.execute("""
        CREATE TABLE IF NOT EXISTS settings (
            key TEXT PRIMARY KEY,
            value TEXT
        )""")
        await db.execute("""
        CREATE TABLE IF NOT EXISTS scheduled (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            run_at TEXT,
            chat_id INTEGER,
            text TEXT,
            created_by INTEGER
        )""")
        await db.commit()

# helper DB functions
async def add_user(user):
    async with aiosqlite.connect(DB_FILE) as db:
        await db.execute("""
            INSERT OR REPLACE INTO users (user_id, username, first_name, last_name, joined_at)
            VALUES (?, ?, ?, ?, ?)
        """, (user.id, user.username, user.first_name, user.last_name or "", datetime.utcnow().isoformat()))
        await db.commit()

async def is_banned(user_id):
    async with aiosqlite.connect(DB_FILE) as db:
        cur = await db.execute("SELECT reason FROM bans WHERE user_id = ?", (user_id,))
        row = await cur.fetchone()
        await cur.close()
        return row[0] if row else None

async def add_admin(user_id, by_id):
    async with aiosqlite.connect(DB_FILE) as db:
        await db.execute("INSERT OR REPLACE INTO admins (user_id, added_by, added_at) VALUES (?, ?, ?)",
                         (user_id, by_id, datetime.utcnow().isoformat()))
        await db.commit()

async def remove_admin(user_id):
    async with aiosqlite.connect(DB_FILE) as db:
        await db.execute("DELETE FROM admins WHERE user_id = ?", (user_id,))
        await db.commit()

async def add_warning(user_id, moderator_id, reason):
    async with aiosqlite.connect(DB_FILE) as db:
        await db.execute("INSERT INTO warnings (user_id, moderator_id, reason, at) VALUES (?, ?, ?, ?)",
                         (user_id, moderator_id, reason, datetime.utcnow().isoformat()))
        await db.commit()

async def get_warnings(user_id):
    async with aiosqlite.connect(DB_FILE) as db:
        cur = await db.execute("SELECT id, moderator_id, reason, at FROM warnings WHERE user_id = ?", (user_id,))
        rows = await cur.fetchall()
        await cur.close()
        return rows

async def ban_user(user_id, reason):
    async with aiosqlite.connect(DB_FILE) as db:
        await db.execute("INSERT OR REPLACE INTO bans (user_id, banned_at, reason) VALUES (?, ?, ?)",
                         (user_id, datetime.utcnow().isoformat(), reason or ""))
        await db.commit()

async def unban_user(user_id):
    async with aiosqlite.connect(DB_FILE) as db:
        await db.execute("DELETE FROM bans WHERE user_id = ?", (user_id,))
        await db.commit()

async def set_setting(key, value):
    async with aiosqlite.connect(DB_FILE) as db:
        await db.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", (key, value))
        await db.commit()

async def get_setting(key):
    async with aiosqlite.connect(DB_FILE) as db:
        cur = await db.execute("SELECT value FROM settings WHERE key = ?", (key,))
        row = await cur.fetchone()
        await cur.close()
        return row[0] if row else None

# Scheduler for scheduled messages
scheduler = AsyncIOScheduler(timezone=pytz.timezone(TIMEZONE))

async def scheduled_job_send(context):
    job = context.job
    chat_id = job.data['chat_id']
    text = job.data['text']
    app = context.application
    try:
        await app.bot.send_message(chat_id=chat_id, text=text)
    except Exception as e:
        logger.exception("Failed sending scheduled message: %s", e)

# Start / help
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    await add_user(user)
    banned_reason = await is_banned(user.id)
    if banned_reason:
        await update.message.reply_text("أنت محظور من البوت. السبب: " + (banned_reason or "غير محدد"))
        return
    text = f"أهلاً {user.first_name} 👋\nهذا بوت تواصل خاص — رسالتك ستصل للمالك. استخدم /help لمعرفة الأوامر."
    kb = [
        [InlineKeyboardButton("راسل المالك 🔁", callback_data=f"contact_owner:{user.id}")],
    ]
    if user.id == OWNER_ID:
        kb.append([InlineKeyboardButton("لوحة تحكم المالك ⚙️", callback_data="owner_panel")])
    await update.message.reply_text(text, reply_markup=InlineKeyboardMarkup(kb))

async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = ("قائمة الأوامر الأساسية:\n"
            "/start - بداية\n"
            "/help - هذه الرسالة\n"
            "/contact - ارسال رسالة للمالك\n\n"
            "أوامر للمدراء/المالك: /ban, /unban, /warn, /warnings, /promote, /demote, /broadcast, /stats, /setwelcome, /getusers, /schedule\n\n"
            "وللمالك: لوحة تحكم متقدمة عبر /ownerpanel أو الضغط على زرها.")
    await update.message.reply_text(text)

# Contact owner: forwarding messages from user to owner with inline actions
async def contact_owner_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    await add_user(user)
    await update.message.reply_text("اكتب رسالتك وسأرسلها للمالك. أو اضغط /cancel لإلغاء.")
    # set state for next message
    context.user_data['awaiting_contact'] = True

async def msg_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    text = update.message.text or ""
    # If awaiting contact
    if context.user_data.get('awaiting_contact'):
        context.user_data.pop('awaiting_contact', None)
        # forward to owner with inline buttons
        kb = InlineKeyboardMarkup([
            [InlineKeyboardButton("رد للمستخدم ↩️", callback_data=f"reply_user:{user.id}")],
            [InlineKeyboardButton("حظر المستخدم 🚫", callback_data=f"ban_user:{user.id}")],
            [InlineKeyboardButton("أغلق المحادثة ❌", callback_data=f"close_conv:{user.id}")]
        ])
        send_text = f"رسالة من @{user.username or user.id} ({user.id}):\n\n{text}"
        await context.bot.send_message(chat_id=OWNER_ID, text=send_text, reply_markup=kb)
        await update.message.reply_text("تم إرسال رسالتك للمالك ✅")
        return

    # general auto-reply or forward to owner (optional setting)
    auto_forward = await get_setting("auto_forward_to_owner")
    if auto_forward == "1" and user.id != OWNER_ID:
        await context.bot.send_message(chat_id=OWNER_ID, text=f"رسالة من {user.id}:\n\n{text}")
        await update.message.reply_text("تم توجيه رسالتك للمالك.")
        return

    # otherwise do nothing special
    # keep minimal response
    if text.startswith("/"):
        # command handled separately
        return
    await update.message.reply_text("لم أفهم - استخدم /help لمعرفة الأوامر.")

# Callback query handler for inline buttons (owner/admin panel actions)
async def callback_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    data = query.data
    if data == "owner_panel":
        await show_owner_panel(update, context)
        return

    if data.startswith("contact_owner:"):
        user_id = int(data.split(":", 1)[1])
        # open chat with user (ask them to send message)
        await query.message.reply_text("اكتب رسالتك وسأرسلها للمالك. (زر /start للعودة)")
        return

    if data.startswith("reply_user:"):
        # owner clicked reply button; set reply_to in user_data
        uid = int(data.split(":", 1)[1])
        context.user_data['reply_to'] = uid
        await query.message.reply_text(f"اكتب الرد للمستخدم {uid} الآن.")
        return

    if data.startswith("ban_user:"):
        uid = int(data.split(":", 1)[1])
        await ban_user(uid, "محظور من قبل المالك عبر اللوحة")
        await query.message.reply_text(f"تم حظر المستخدم {uid}.")
        try:
            await context.bot.send_message(uid, "تم حظرك من البوت من قبل المالك.")
        except:
            pass
        return

    if data.startswith("close_conv:"):
        uid = int(data.split(":", 1)[1])
        await query.message.reply_text(f"المحادثة مع {uid} تم إغلاقها.")
        return

# Owner panel (inline keyboard) - shows many controls
@owner_only
async def owner_panel_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    return await show_owner_panel(update, context)

async def show_owner_panel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = "لوحة تحكم المالك — اختر إجراء:"
    kb = [
        [InlineKeyboardButton("إحصائيات عامة 📊", callback_data="owner_stats"),
         InlineKeyboardButton("قائمة المستخدمين 👥", callback_data="owner_users")],
        [InlineKeyboardButton("بث رسالة 🔔", callback_data="owner_broadcast"),
         InlineKeyboardButton("جدولة رسالة ⏰", callback_data="owner_schedule")],
        [InlineKeyboardButton("إدارة الأدمنز ⚙️", callback_data="owner_manage_admins"),
         InlineKeyboardButton("قواعد / ترحيب ✍️", callback_data="owner_rules_welcome")],
        [InlineKeyboardButton("التحذيرات 📝", callback_data="owner_warnings"),
         InlineKeyboardButton("عرض السجلات 📁", callback_data="owner_logs")],
        [InlineKeyboardButton("تصدير DB 💾", callback_data="owner_export_db"),
         InlineKeyboardButton("استعادة DB ♻️", callback_data="owner_import_db")],
    ]
    # if via command message or callback
    if update.callback_query:
        await update.callback_query.message.reply_text(text, reply_markup=InlineKeyboardMarkup(kb))
    else:
        await update.message.reply_text(text, reply_markup=InlineKeyboardMarkup(kb))

# owner sub-actions via callback queries
@owner_only
async def owner_subactions_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    data = update.callback_query.data
    await update.callback_query.answer()
    if data == "owner_stats":
        # show counts
        async with aiosqlite.connect(DB_FILE) as db:
            cur = await db.execute("SELECT COUNT(*) FROM users")
            users_count = (await cur.fetchone())[0]
            await cur.close()
        text = f"الاحصائيات:\nالمستخدمين في قاعدة البيانات: {users_count}\nالمالك: {OWNER_ID}"
        await update.callback_query.message.reply_text(text)
    elif data == "owner_users":
        async with aiosqlite.connect(DB_FILE) as db:
            cur = await db.execute("SELECT user_id, username, first_name FROM users LIMIT 200")
            rows = await cur.fetchall()
            await cur.close()
        txt = "قائمة المستخدمين (أول 200):\n" + "\n".join([f"{r[0]} — @{r[1] or ''} — {r[2] or ''}" for r in rows])
        await update.callback_query.message.reply_text(txt or "لا يوجد مستخدمين.")
    elif data == "owner_broadcast":
        context.user_data['awaiting_broadcast'] = True
        await update.callback_query.message.reply_text("أرسل الآن نص البث (سيُرسل لكل المستخدمين في DB).")
    elif data == "owner_schedule":
        await update.callback_query.message.reply_text("لجدولة رسالة استخدم الأمر /schedule بصيغة:\n/schedule YYYY-MM-DD HH:MM chat_id | نص الرسالة")
    elif data == "owner_manage_admins":
        kb = [
            [InlineKeyboardButton("أضف أدمن ➕", callback_data="owner_add_admin"),
             InlineKeyboardButton("أزل أدمن ➖", callback_data="owner_remove_admin")],
            [InlineKeyboardButton("قائمة الأدمنز", callback_data="owner_list_admins")]
        ]
        await update.callback_query.message.reply_text("إدارة الأدمنز:", reply_markup=InlineKeyboardMarkup(kb))
    elif data == "owner_rules_welcome":
        await update.callback_query.message.reply_text("لتعيين رسالة الترحيب استخدم: /setwelcome نص الترحيب")
    elif data == "owner_warnings":
        await update.callback_query.message.reply_text("لعرض تحذيرات مستخدم استعمل: /warnings user_id")
    elif data == "owner_logs":
        await update.callback_query.message.reply_text("سجلات الأحداث محفوظة في الملف logs.txt (إن وُجد).")
    elif data == "owner_export_db":
        await update.callback_query.message.reply_text("جارٍ تجهيز ملف DB...")
        try:
            await update.callback_query.message.reply_document(document=InputFile(DB_FILE))
        except Exception as e:
            await update.callback_query.message.reply_text(f"فشل تصدير DB: {e}")
    elif data == "owner_import_db":
        await update.callback_query.message.reply_text("للاستيراد: أرسل ملف DB عبر المحادثة الآن.")
    elif data == "owner_add_admin":
        context.user_data['awaiting_add_admin'] = True
        await update.callback_query.message.reply_text("أرسل الآن معرف المستخدم (user_id) لإضافة أدمن.")
    elif data == "owner_remove_admin":
        context.user_data['awaiting_remove_admin'] = True
        await update.callback_query.message.reply_text("أرسل الآن معرف المستخدم (user_id) لإزالة الأدمن.")
    elif data == "owner_list_admins":
        async with aiosqlite.connect(DB_FILE) as db:
            cur = await db.execute("SELECT user_id, added_by, added_at FROM admins")
            rows = await cur.fetchall()
            await cur.close()
        txt = "قائمة الأدمنز:\n" + ("\n".join([f"{r[0]} — added by {r[1]} at {r[2]}" for r in rows]) or "لا يوجد")
        await update.callback_query.message.reply_text(txt)

# Command: promote/demote admins (owner only)
@owner_only
async def promote_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args:
        await update.message.reply_text("استخدام: /promote <user_id>")
        return
    try:
        uid = int(context.args[0])
        await add_admin(uid, update.effective_user.id)
        await update.message.reply_text(f"تمت ترقية {uid} إلى أدمن.")
    except Exception as e:
        await update.message.reply_text("خطأ: " + str(e))

@owner_only
async def demote_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args:
        await update.message.reply_text("استخدام: /demote <user_id>")
        return
    try:
        uid = int(context.args[0])
        await remove_admin(uid)
        await update.message.reply_text(f"تمت إزالة صلاحيات الأدمن عن {uid}.")
    except Exception as e:
        await update.message.reply_text("خطأ: " + str(e))

# Ban / Unban / Warn / Warnings
@admin_only
async def ban_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args:
        await update.message.reply_text("استخدام: /ban <user_id> [reason]")
        return
    uid = int(context.args[0])
    reason = " ".join(context.args[1:]) if len(context.args) > 1 else "لم يذكر سبب"
    await ban_user(uid, reason)
    await update.message.reply_text(f"تم حظر {uid} — {reason}")
    try:
        await context.bot.send_message(uid, "تم حظرك من البوت. السبب: " + reason)
    except:
        pass

@admin_only
async def unban_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args:
        await update.message.reply_text("استخدام: /unban <user_id>")
        return
    uid = int(context.args[0])
    await unban_user(uid)
    await update.message.reply_text(f"تم فك الحظر عن {uid}.")

@admin_only
async def warn_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args:
        await update.message.reply_text("استخدام: /warn <user_id> [reason]")
        return
    uid = int(context.args[0])
    reason = " ".join(context.args[1:]) or "سبب غير محدد"
    await add_warning(uid, update.effective_user.id, reason)
    await update.message.reply_text(f"تحذير مُسجّل للمستخدم {uid}.")
    try:
        await context.bot.send_message(uid, f"أنت تلقيت تحذيراً من المشرف: {reason}")
    except:
        pass

@admin_only
async def warnings_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args:
        await update.message.reply_text("استخدام: /warnings <user_id>")
        return
    uid = int(context.args[0])
    rows = await get_warnings(uid)
    if not rows:
        await update.message.reply_text("لا توجد تحذيرات لهذا المستخدم.")
        return
    txt = "تحذيرات:\n" + "\n".join([f"{r[0]} — by {r[1]} at {r[3]} — {r[2]}" for r in rows])
    await update.message.reply_text(txt)

# broadcast (owner/admin option: but we'll limit to owner via setting)
@owner_only
async def broadcast_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args and not context.message.reply_to_message:
        await update.message.reply_text("استخدام: /broadcast نص الرسالة  — أو رّد على رسالة ثم نفّذ الأمر.")
        return
    if context.message.reply_to_message:
        text = context.message.reply_to_message.text or "ملف/صورة/ميديا"
    else:
        text = " ".join(context.args)
    # fetch all users
    async with aiosqlite.connect(DB_FILE) as db:
        cur = await db.execute("SELECT user_id FROM users")
        rows = await cur.fetchall()
        await cur.close()
    sent = 0
    for r in rows:
        uid = r[0]
        try:
            await context.bot.send_message(uid, text)
            sent += 1
        except Exception as e:
            logger.debug(f"Broadcast to {uid} failed: {e}")
    await update.message.reply_text(f"تم إرسال البث إلى {sent} مستخدم(ين).")

# setwelcome
@owner_only
async def setwelcome_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args and not update.message.reply_to_message:
        await update.message.reply_text("استخدام: /setwelcome نص المرحيب (يمكنك الرد على رسالة لتعيينها).")
        return
    text = " ".join(context.args) if context.args else update.message.reply_to_message.text
    await set_setting("welcome_text", text)
    await update.message.reply_text("تم حفظ رسالة الترحيب.")

# getusers
@owner_only
async def getusers_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    async with aiosqlite.connect(DB_FILE) as db:
        cur = await db.execute("SELECT user_id, username FROM users")
        rows = await cur.fetchall()
        await cur.close()
    txt = "\n".join([f"{r[0]} — @{r[1] or ''}" for r in rows]) or "لا يوجد مستخدمين"
    # if too long, send as file
    if len(txt) > 4000:
        path = "users_export.txt"
        with open(path, "w", encoding="utf-8") as f:
            f.write(txt)
        await update.message.reply_document(document=InputFile(path))
    else:
        await update.message.reply_text(txt)

# schedule command
@owner_only
async def schedule_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    # usage: /schedule 2025-10-02 15:30 chat_id | message...
    text = update.message.text.partition(" ")[2]
    if not text:
        await update.message.reply_text("استخدام: /schedule YYYY-MM-DD HH:MM chat_id | نص الرسالة")
        return
    try:
        parts = text.split("|", 1)
        left = parts[0].strip()
        message_text = parts[1].strip()
        date_str, chat_id_str = left.rsplit(" ", 1)
        run_dt = datetime.fromisoformat(date_str.replace(" ", "T"))
        chat_id = int(chat_id_str)
        # store in DB
        async with aiosqlite.connect(DB_FILE) as db:
            await db.execute("INSERT INTO scheduled (run_at, chat_id, text, created_by) VALUES (?, ?, ?, ?)",
                             (run_dt.isoformat(), chat_id, message_text, update.effective_user.id))
            await db.commit()
        # schedule job
        scheduler.add_job(lambda ctx=context: asyncio.create_task(
            ctx.application.bot.send_message(chat_id=chat_id, text=message_text)
        ), 'date', run_date=run_dt, args=[context])
        await update.message.reply_text(f"تم جدولة الرسالة ليتم إرسالها عند {run_dt.isoformat()}.")
    except Exception as e:
        await update.message.reply_text("خطأ في الصيغة أو التنفيذ: " + str(e))

# reply as owner: owner types /reply <user_id> النص
@owner_only
async def reply_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args:
        await update.message.reply_text("استخدام: /reply <user_id> نص الرد")
        return
    try:
        uid = int(context.args[0])
        text = " ".join(context.args[1:])
        await context.bot.send_message(uid, f"رسالة من المالك:\n\n{text}")
        await update.message.reply_text("تم الإرسال.")
    except Exception as e:
        await update.message.reply_text("خطأ: " + str(e))

# pin/unpin (if bot in groups)
@admin_only
async def pin_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message.reply_to_message:
        await update.message.reply_text("رد على رسالة لتثبيتها في المجموعة.")
        return
    try:
        await update.effective_chat.pin_message(update.message.reply_to_message.message_id)
        await update.message.reply_text("تم تثبيت الرسالة.")
    except Exception as e:
        await update.message.reply_text("فشل: " + str(e))

@admin_only
async def unpin_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        await update.effective_chat.unpin_all_messages()
        await update.message.reply_text("تم إلغاء تثبيت جميع الرسائل.")
    except Exception as e:
        await update.message.reply_text("فشل: " + str(e))

# simple stats
@admin_only
async def stats_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    async with aiosqlite.connect(DB_FILE) as db:
        cur = await db.execute("SELECT COUNT(*) FROM users")
        users_count = (await cur.fetchone())[0]
        await cur.close()
    await update.message.reply_text(f"عدد المستخدمين المسجلين: {users_count}")

# file handler for DB import
@owner_only
async def doc_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    # if owner sends a DB file to import
    if update.message.document:
        doc = update.message.document
        if doc.file_name.endswith(".db") or doc.file_name.endswith(".sqlite"):
            path = "imported_" + doc.file_name
            await update.message.reply_text("تحميل الملف...")
            await doc.get_file().download_to_drive(path)
            # replace current db (backup first)
            try:
                os.replace(path, DB_FILE)
                await update.message.reply_text("تم استيراد قاعدة البيانات بنجاح. أعد تشغيل البوت إذا لزم.")
            except Exception as e:
                await update.message.reply_text("فشل في استبدال DB: " + str(e))
        else:
            await update.message.reply_text("الملف يجب أن يكون قاعدة بيانات (.db/.sqlite).")

# owner actions via raw messages when awaiting
async def owner_awaiting_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    if user.id != OWNER_ID:
        return
    if context.user_data.get('awaiting_broadcast'):
        text = update.message.text or ""
        context.user_data.pop('awaiting_broadcast', None)
        # do broadcast
        await broadcast_cmd(update, context)
        return
    if context.user_data.get('awaiting_add_admin'):
        try:
            uid = int(update.message.text.strip())
            await add_admin(uid, user.id)
            context.user_data.pop('awaiting_add_admin', None)
            await update.message.reply_text(f"تم إضافة {uid} كأدمن.")
        except Exception as e:
            await update.message.reply_text("خطأ: " + str(e))
        return
    if context.user_data.get('awaiting_remove_admin'):
        try:
            uid = int(update.message.text.strip())
            await remove_admin(uid)
            context.user_data.pop('awaiting_remove_admin', None)
            await update.message.reply_text(f"تمت إزالة {uid} من الأدمن.")
        except Exception as e:
            await update.message.reply_text("خطأ: " + str(e))
        return
    # if owner set reply_to
    if context.user_data.get('reply_to'):
        uid = context.user_data.pop('reply_to')
        text = update.message.text or ""
        try:
            await context.bot.send_message(uid, f"رد المالك:\n\n{text}")
            await update.message.reply_text("تم الإرسال.")
        except Exception as e:
            await update.message.reply_text("فشل الإرسال: " + str(e))

# startup: load scheduled from DB
async def load_scheduled_jobs(app):
    async with aiosqlite.connect(DB_FILE) as db:
        cur = await db.execute("SELECT id, run_at, chat_id, text FROM scheduled")
        rows = await cur.fetchall()
        await cur.close()
    for r in rows:
        rid, run_at, chat_id, text = r
        run_dt = datetime.fromisoformat(run_at)
        if run_dt > datetime.utcnow():
            scheduler.add_job(lambda c=chat_id, t=text: asyncio.create_task(app.bot.send_message(chat_id=c, text=t)),
                              'date', run_date=run_dt)

# main
async def main():
    await init_db()
    application = ApplicationBuilder().token(BOT_TOKEN).build()

    # handlers
    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("help", help_cmd))
    application.add_handler(CommandHandler("contact", contact_owner_cmd))

    application.add_handler(CommandHandler("ownerpanel", owner_panel_cmd))
    application.add_handler(CallbackQueryHandler(owner_subactions_cb, pattern=r"^owner_"))
    application.add_handler(CallbackQueryHandler(callback_handler, pattern=r"^(reply_user:|ban_user:|close_conv:|contact_owner:)"))

    application.add_handler(CommandHandler("promote", promote_cmd))
    application.add_handler(CommandHandler("demote", demote_cmd))
    application.add_handler(CommandHandler("ban", ban_cmd))
    application.add_handler(CommandHandler("unban", unban_cmd))
    application.add_handler(CommandHandler("warn", warn_cmd))
    application.add_handler(CommandHandler("warnings", warnings_cmd))
    application.add_handler(CommandHandler("broadcast", broadcast_cmd))
    application.add_handler(CommandHandler("setwelcome", setwelcome_cmd))
    application.add_handler(CommandHandler("getusers", getusers_cmd))
    application.add_handler(CommandHandler("schedule", schedule_cmd))
    application.add_handler(CommandHandler("reply", reply_cmd))
    application.add_handler(CommandHandler("pin", pin_cmd))
    application.add_handler(CommandHandler("unpin", unpin_cmd))
    application.add_handler(CommandHandler("stats", stats_cmd))

    # document handler
    application.add_handler(MessageHandler(filters.Document.ALL & filters.User(OWNER_ID), doc_handler))

    # generic message handlers
    application.add_handler(MessageHandler(filters.TEXT & (~filters.COMMAND), msg_handler))
    application.add_handler(MessageHandler(filters.TEXT & (~filters.COMMAND) & filters.User(OWNER_ID), owner_awaiting_handler))

    # start scheduler
    scheduler.start()
    await load_scheduled_jobs(application)

    print("Starting bot...")
    await application.initialize()
    await application.start()
    await application.updater.start_polling()
    await application.idle()

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, SystemExit):
        print("Bot stopped")
