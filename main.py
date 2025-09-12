#!/usr/bin/env python3
# news_forwarder_bot_v5.py - Updated for modern python-telegram-bot
# Requires:
# pip install python-telegram-bot feedparser apscheduler python-dotenv requests

import os
import json
import sqlite3
import logging
import traceback
import base64
import requests
import asyncio
from datetime import datetime, timedelta
from hashlib import sha256
from functools import wraps
import threading

import feedparser
import pytz
from apscheduler.schedulers.background import BackgroundScheduler
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import Application, CommandHandler, CallbackQueryHandler, ContextTypes, ChatMemberHandler, MessageHandler, filters
from telegram.constants import ParseMode

from dotenv import load_dotenv
load_dotenv()

# ---------------------------
# Config (ضع القيم في .env)
# ---------------------------
BOT_TOKEN = os.getenv("BOT_TOKEN")
OWNER_ID = int(os.getenv("OWNER_ID", "7124431342"))
DB_PATH = os.getenv("DB_PATH", "news_forwarder_bot_v4.db")
LOG_FILE = os.getenv("LOG_FILE", "news_forwarder_bot_v4.log")
CHECK_INTERVAL_SECONDS = int(os.getenv("CHECK_INTERVAL_SECONDS", "300"))

# Default sources (editable)
DEFAULT_SOURCES = [
    {"url": "https://www.aljazeera.net/xml/rss/all.xml", "name": "Al Jazeera"},
    {"url": "https://www.wafa.ps/rss.aspx", "name": "WAFA"},
    {"url": "https://www.maannews.net/rss/ar/all.xml", "name": "Maan"},
    {"url": "https://arabic.rt.com/rss/", "name": "RT Arabic"},
    {"url": "https://www.france24.com/ar/rss", "name": "France24 Arabic"}
]

# ---------------------------
# Logging
# ---------------------------
logging.basicConfig(
    filename=LOG_FILE,
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger(__name__)

# Thread-safe database lock
db_lock = threading.Lock()

def push_log(level, message):
    if level == "INFO":
        logger.info(message)
    else:
        logger.error(message)
    try:
        with db_lock:
            cur = db.cursor()
            cur.execute("INSERT INTO events (ts, level, message) VALUES (?, ?, ?)",
                        (datetime.now().isoformat(), level, message[:2000]))
            db.commit()
    except Exception as e:
        logger.error("Failed to write event to DB: %s", e)

def get_recent_logs(limit=50):
    """Get recent log entries from database"""
    try:
        with db_lock:
            cur = db.cursor()
            cur.execute("SELECT ts, level, message FROM events ORDER BY id DESC LIMIT ?", (limit,))
            rows = cur.fetchall()
        
        logs = []
        for ts, level, message in rows:
            # Format timestamp for display
            try:
                dt = datetime.fromisoformat(ts.replace('Z', '+00:00')) if ts else datetime.now()
                time_str = dt.strftime("%Y-%m-%d %H:%M:%S")
            except:
                time_str = ts or "Unknown"
            
            logs.append(f"[{time_str}] {level}: {message}")
        
        return logs
    except Exception as e:
        return [f"خطأ في قراءة السجلات: {e}"]

def clear_logs():
    """Clear all log entries from database"""
    try:
        with db_lock:
            cur = db.cursor()
            cur.execute("DELETE FROM events")
            db.commit()
        push_log("INFO", "تم مسح جميع السجلات من قاعدة البيانات")
    except Exception as e:
        push_log("ERROR", f"خطأ في مسح السجلات: {e}")

# ---------------------------
# DB init
# ---------------------------
def init_db():
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    c = conn.cursor()
    # channels
    c.execute("""
    CREATE TABLE IF NOT EXISTS channels (
        chat_id TEXT PRIMARY KEY,
        title TEXT,
        added_by INTEGER,
        added_at TEXT,
        blocked INTEGER DEFAULT 0
    )""")
    # admins
    c.execute("""
    CREATE TABLE IF NOT EXISTS admins (
        user_id INTEGER PRIMARY KEY,
        username TEXT,
        permissions TEXT,
        added_at TEXT
    )""")
    # sources
    c.execute("""
    CREATE TABLE IF NOT EXISTS sources (
        url TEXT PRIMARY KEY,
        name TEXT,
        enabled INTEGER DEFAULT 1,
        added_at TEXT
    )""")
    # sent articles (hashes to avoid duplication)
    c.execute("""
    CREATE TABLE IF NOT EXISTS sent_articles (
        hash TEXT PRIMARY KEY,
        url TEXT,
        title TEXT,
        sent_at TEXT
    )""")
    # events/logs
    c.execute("""
    CREATE TABLE IF NOT EXISTS events (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        ts TEXT,
        level TEXT,
        message TEXT
    )""")
    # settings
    c.execute("""
    CREATE TABLE IF NOT EXISTS settings (
        key TEXT PRIMARY KEY,
        value TEXT
    )""")
    # banned_users
    c.execute("""
    CREATE TABLE IF NOT EXISTS banned_users (
        user_id INTEGER PRIMARY KEY,
        username TEXT,
        reason TEXT,
        banned_at TEXT
    )""")
    conn.commit()
    
    # Add default sources if none exist
    c.execute("SELECT COUNT(*) FROM sources")
    if c.fetchone()[0] == 0:
        for source in DEFAULT_SOURCES:
            c.execute("INSERT INTO sources (url, name, added_at) VALUES (?, ?, ?)",
                     (source["url"], source["name"], datetime.now().isoformat()))
        conn.commit()
    
    # Ensure owner is admin
    c.execute("SELECT COUNT(*) FROM admins WHERE user_id = ?", (OWNER_ID,))
    if c.fetchone()[0] == 0:
        c.execute("INSERT INTO admins (user_id, username, permissions, added_at) VALUES (?, ?, ?, ?)",
                 (OWNER_ID, "Owner", "full", datetime.now().isoformat()))
        conn.commit()
    
    return conn

# Global connection
db = init_db()

# ---------------------------
# DB helpers
# ---------------------------
def list_channels_db():
    with db_lock:
        cur = db.cursor()
        cur.execute("SELECT chat_id, title, blocked, added_by, added_at FROM channels")
        return cur.fetchall()

def add_channel_db(chat_id, title, added_by):
    with db_lock:
        cur = db.cursor()
        cur.execute("INSERT OR REPLACE INTO channels (chat_id, title, added_by, added_at, blocked) VALUES (?, ?, ?, ?, 0)",
                   (str(chat_id), title, added_by, datetime.now().isoformat()))
        db.commit()

def remove_channel_db(chat_id):
    with db_lock:
        cur = db.cursor()
        cur.execute("DELETE FROM channels WHERE chat_id = ?", (str(chat_id),))
        db.commit()

def list_admins_db():
    with db_lock:
        cur = db.cursor()
        cur.execute("SELECT user_id, username, permissions, added_at FROM admins")
        return cur.fetchall()

def add_admin_db(user_id, username, permissions="basic"):
    with db_lock:
        cur = db.cursor()
        cur.execute("INSERT OR REPLACE INTO admins (user_id, username, permissions, added_at) VALUES (?, ?, ?, ?)",
                   (user_id, username, permissions, datetime.now().isoformat()))
        db.commit()

def remove_admin_db(user_id):
    with db_lock:
        cur = db.cursor()
        cur.execute("DELETE FROM admins WHERE user_id = ?", (user_id,))
        db.commit()

def is_admin(user_id):
    with db_lock:
        cur = db.cursor()
        cur.execute("SELECT permissions FROM admins WHERE user_id = ?", (user_id,))
        result = cur.fetchone()
    return result is not None

def is_banned(user_id):
    with db_lock:
        cur = db.cursor()
        cur.execute("SELECT 1 FROM banned_users WHERE user_id = ?", (user_id,))
        result = cur.fetchone()
    return result is not None

def ban_user(user_id, username="", reason=""):
    with db_lock:
        cur = db.cursor()
        cur.execute("INSERT OR REPLACE INTO banned_users (user_id, username, reason, banned_at) VALUES (?, ?, ?, ?)",
                   (user_id, username, reason, datetime.now().isoformat()))
        db.commit()

def unban_user(user_id):
    with db_lock:
        cur = db.cursor()
        cur.execute("DELETE FROM banned_users WHERE user_id = ?", (user_id,))
        db.commit()

def get_setting(key, default=None):
    try:
        with db_lock:
            cur = db.cursor()
            cur.execute("SELECT value FROM settings WHERE key = ?", (key,))
            result = cur.fetchone()
        if result:
            return json.loads(result[0])
        return default
    except:
        return default

def set_setting(key, value):
    with db_lock:
        cur = db.cursor()
        cur.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)",
                   (key, json.dumps(value)))
        db.commit()

def set_source_enabled(url, enabled):
    with db_lock:
        cur = db.cursor()
        cur.execute("UPDATE sources SET enabled = ? WHERE url = ?", (1 if enabled else 0, url))
        db.commit()

def article_sent(url, title):
    content = f"{url}|{title}"
    h = sha256(content.encode()).hexdigest()
    with db_lock:
        cur = db.cursor()
        cur.execute("SELECT 1 FROM sent_articles WHERE hash = ?", (h,))
        if cur.fetchone():
            return True
        cur.execute("INSERT INTO sent_articles (hash, url, title, sent_at) VALUES (?, ?, ?, ?)",
                   (h, url, title, datetime.now().isoformat()))
        db.commit()
        return False

# ---------------------------
# Decorators
# ---------------------------
def admin_only(func):
    @wraps(func)
    async def wrapper(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not update.effective_user:
            return
        user_id = update.effective_user.id
        if not is_admin(user_id):
            if update.message:
                await update.message.reply_text("⛔ غير مسموح - للأدمنز فقط")
            return
        return await func(update, context)
    return wrapper

def not_banned(func):
    @wraps(func)
    async def wrapper(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not update.effective_user:
            return
        user_id = update.effective_user.id
        if is_banned(user_id):
            if update.message:
                await update.message.reply_text("⛔ تم حظرك من استخدام البوت")
            return
        return await func(update, context)
    return wrapper

# ---------------------------
# RSS Processing
# ---------------------------
async def check_rss_feeds():
    """Check all enabled RSS feeds for new articles"""
    if not get_setting("global_enabled", True):
        return
    
    with db_lock:
        cur = db.cursor()
        cur.execute("SELECT url, name FROM sources WHERE enabled = 1")
        sources = cur.fetchall()
        
        cur.execute("SELECT chat_id FROM channels WHERE blocked = 0")
        channels = [row[0] for row in cur.fetchall()]
    
    if not sources or not channels:
        return
    
    for url, name in sources:
        try:
            push_log("INFO", f"Checking RSS: {name}")
            response = requests.get(url, timeout=10)
            response.raise_for_status()
            
            feed = feedparser.parse(response.content)
            
            for entry in feed.entries[:5]:  # Check last 5 entries
                title = entry.get('title', 'No title')
                link = entry.get('link', '')
                
                if not article_sent(link, title):
                    # Send to all channels
                    message_text = f"📰 *{name}*\n\n*{title}*\n\n{link}"
                    
                    for chat_id in channels:
                        try:
                            if application and application.bot:
                                await application.bot.send_message(
                                    chat_id=chat_id,
                                    text=message_text,
                                    parse_mode=ParseMode.MARKDOWN,
                                    disable_web_page_preview=False
                                )
                            await asyncio.sleep(1)  # Rate limiting
                        except Exception as e:
                            push_log("ERROR", f"Failed to send to {chat_id}: {e}")
                    
                    push_log("INFO", f"Sent article: {title}")
                    
        except Exception as e:
            push_log("ERROR", f"Error checking {name}: {e}")

# ---------------------------
# Bot Commands
# ---------------------------
@not_banned
async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message or not update.effective_user:
        return
    
    user_id = update.effective_user.id
    username = update.effective_user.username or ""
    
    message = "👋 مرحباً! أنا بوت أخبار تلقائي\n\n"
    
    if is_admin(user_id):
        message += "🔧 أنت أدمن - يمكنك استخدام /admin للوحة التحكم\n"
    else:
        message += "📢 يمكنك إضافة البوت لقناتك أو جروبك باستخدام:\n"
        message += "• /تفعيل - لتفعيل البوت في القناة/الجروب\n"
        message += "• /activate - للتفعيل بالإنجليزية\n\n"
        message += "ℹ️ البوت سيرسل الأخبار تلقائياً من مصادر عربية موثوقة"
    
    await update.message.reply_text(message)

@not_banned
async def activate_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message or not update.effective_chat or not update.effective_user:
        return
    
    chat = update.effective_chat
    user = update.effective_user
    
    # Only allow in groups/channels
    if chat.type == "private":
        await update.message.reply_text("⚠️ هذا الأمر يعمل فقط في المجموعات والقنوات")
        return
    
    # Check if user is admin in the chat
    try:
        chat_member = await context.bot.get_chat_member(chat.id, user.id)
        if chat_member.status not in ["administrator", "creator"]:
            await update.message.reply_text("⚠️ يجب أن تكون أدمن في هذه المجموعة/القناة لتفعيل البوت")
            return
    except Exception as e:
        await update.message.reply_text(f"⚠️ خطأ في التحقق من الصلاحيات: {e}")
        return
    
    # Add channel to database
    chat_title = chat.title or f"Chat {chat.id}"
    add_channel_db(chat.id, chat_title, user.id)
    
    await update.message.reply_text(
        f"✅ تم تفعيل البوت بنجاح!\n\n"
        f"📢 القناة/المجموعة: {chat_title}\n"
        f"🆔 المعرف: {chat.id}\n\n"
        f"🔄 سيتم إرسال الأخبار تلقائياً من المصادر المفعلة"
    )
    
    await owner_notify(f"✅ تم تفعيل البوت في قناة جديدة:\n"
                      f"📢 {chat_title}\n"
                      f"🆔 {chat.id}\n"
                      f"👤 بواسطة: {user.full_name} (@{user.username})")

# Arabic alias for activate
async def تفعيل_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await activate_command(update, context)

@admin_only
async def admin_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message:
        return
    
    kb = build_main_panel()
    await update.message.reply_text("🎛️ لوحة التحكم - اختر قسم:", reply_markup=kb)

# ---------------------------
# Callback Query Handler
# ---------------------------
async def panel_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    if not query or not query.data:
        return
    
    data = query.data
    user = query.from_user
    
    if not user or not is_admin(user.id):
        await query.answer("⛔ غير مسموح", show_alert=True)
        return
    
    try:
        if data == "panel:close":
            await query.edit_message_text("تم الإغلاق.")
            await query.answer()
            return

        if data == "panel:main":
            await query.edit_message_text("لوحة التحكم - اختر قسم:", reply_markup=build_main_panel())
            await query.answer()
            return

        if data == "panel:sources":
            with db_lock:
                cur = db.cursor()
                cur.execute("SELECT url, name, enabled FROM sources")
                rows = cur.fetchall()
            kb = []
            for url, name, enabled in rows:
                label = f"{'✅' if enabled else '❌'} {name}"
                cb = "src_toggle:" + encode_id(url)
                kb.append([InlineKeyboardButton(label, callback_data=cb)])
            kb.append([InlineKeyboardButton("إضافة مصدر جديد", callback_data="src_add")])
            kb.append([InlineKeyboardButton("تعطيل/تفعيل الكل", callback_data="src_toggle_all")])
            kb.append([InlineKeyboardButton("عودة", callback_data="panel:main")])
            await query.edit_message_text("المصادر:", reply_markup=InlineKeyboardMarkup(kb))
            await query.answer()
            return

        if data.startswith("src_toggle:"):
            url = decode_id(data.split(":",1)[1])
            with db_lock:
                cur = db.cursor()
                cur.execute("SELECT enabled FROM sources WHERE url = ?", (url,))
                r = cur.fetchone()
            if r:
                set_source_enabled(url, not bool(r[0]))
                await query.answer("تم التبديل")
            else:
                await query.answer("المصدر غير موجود")
            # Refresh sources panel
            data = "panel:sources"

        if data == "src_toggle_all":
            with db_lock:
                cur = db.cursor()
                cur.execute("SELECT url, enabled FROM sources")
                rows = cur.fetchall()
            any_enabled = any(r[1]==1 for r in rows)
            for r in rows:
                set_source_enabled(r[0], not any_enabled)
            await query.answer("تم تبديل حالة كل المصادر")
            # Refresh sources panel
            data = "panel:sources"

        if data == "src_add":
            await query.answer()
            await query.edit_message_text("أرسل الرابط واسم المصدر مفصول بمسافة (مثال):\nhttps://site/rss.xml اسم الموقع")
            context.user_data['awaiting_add_source'] = True
            return

        if data == "panel:channels":
            rows = list_channels_db()
            kb = []
            for chat_id, title, blocked, added_by, added_at in rows:
                label = f"{chat_id} | {'🔒' if blocked else '🔓'} {title or ''}"
                enc = encode_id(str(chat_id))
                kb.append([InlineKeyboardButton(label, callback_data="noop")])
                kb.append([
                    InlineKeyboardButton("حظر/إلغاء", callback_data=("ch_block:" + enc if not blocked else "ch_unblock:" + enc)),
                    InlineKeyboardButton("حذف", callback_data="ch_remove:" + enc)
                ])
            kb.append([InlineKeyboardButton("➕ إضافة قناة/جروب", callback_data="ch_add")])
            kb.append([InlineKeyboardButton("حظر كل القنوات مؤقتاً", callback_data="ch_block_all")])
            kb.append([InlineKeyboardButton("عودة", callback_data="panel:main")])
            await query.edit_message_text("قنوات مضافة:", reply_markup=InlineKeyboardMarkup(kb))
            await query.answer()
            return

        if data.startswith("ch_block:") or data.startswith("ch_unblock:"):
            enc = data.split(":",1)[1]
            chat_id = decode_id(enc)
            with db_lock:
                cur = db.cursor()
                if data.startswith("ch_block:"):
                    cur.execute("UPDATE channels SET blocked = 1 WHERE chat_id = ?", (chat_id,))
                    push_log("INFO", f"Channel blocked via panel: {chat_id}")
                else:
                    cur.execute("UPDATE channels SET blocked = 0 WHERE chat_id = ?", (chat_id,))
                    push_log("INFO", f"Channel unblocked via panel: {chat_id}")
                db.commit()
            await query.answer("تم")
            # Refresh channels panel
            data = "panel:channels"

        if data.startswith("ch_remove:"):
            chat_id = decode_id(data.split(":",1)[1])
            remove_channel_db(chat_id)
            await query.answer("تم الحذف")
            # Refresh channels panel
            data = "panel:channels"

        if data == "ch_add":
            await query.answer()
            await query.edit_message_text("📝 أرسل معرف القناة أو اسم المستخدم:\n\n📌 أمثلة:\n• -1001234567890\n• @channelusername\n\n⚠️ تأكد من إضافة البوت للقناة كأدمن أولاً!")
            context.user_data['awaiting_add_channel'] = True
            return

        if data == "ch_block_all":
            with db_lock:
                cur = db.cursor()
                cur.execute("UPDATE channels SET blocked = 1")
                db.commit()
            push_log("INFO", "All channels blocked via panel")
            await query.answer("تم حظر جميع القنوات مؤقتاً")
            # Refresh channels panel
            data = "panel:channels"

        if data == "panel:admins":
            kb_markup = build_admins_panel_buttons()
            await query.edit_message_text("الأدمنز:", reply_markup=kb_markup)
            await query.answer()
            return

        if data == "panel:logs":
            kb = [
                [InlineKeyboardButton("📋 عرض آخر السجلات", callback_data="logs_recent")],
                [InlineKeyboardButton("📤 تصدير السجلات", callback_data="logs_export")],
                [InlineKeyboardButton("🗑️ مسح السجلات", callback_data="logs_clear")],
                [InlineKeyboardButton("عودة", callback_data="panel:main")]
            ]
            await query.edit_message_text("📜 إدارة السجلات:", reply_markup=InlineKeyboardMarkup(kb))
            await query.answer()
            return

        if data == "logs_recent":
            # Show last 20 log entries
            logs = get_recent_logs(20)
            if logs:
                text = "📋 آخر 20 سجل:\n\n" + "\n".join(logs)
                if len(text) > 4000:
                    text = text[:4000] + "..."
            else:
                text = "📋 لا توجد سجلات حالياً"
            
            kb = [[InlineKeyboardButton("عودة", callback_data="panel:logs")]]
            await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(kb))
            await query.answer()
            return

        if data == "logs_export":
            await query.answer("📤 جاري تصدير السجلات...")
            # Export logs to file
            logs = get_recent_logs(1000)  # Get more logs for export
            if logs:
                log_text = "\n".join(logs)
                # Send logs as message (simplified version)
                if len(log_text) > 4000:
                    log_text = log_text[:4000] + "\n\n... (السجلات مقطوعة)"
                await query.edit_message_text(f"📄 السجلات:\n\n{log_text}")
            else:
                await query.edit_message_text("📄 لا توجد سجلات للتصدير")
            return

        if data == "logs_clear":
            clear_logs()
            await query.answer("🗑️ تم مسح السجلات")
            # Refresh logs panel
            data = "panel:logs"

        if data == "adm_add":
            await query.answer()
            await query.edit_message_text("أرسل user_id واسم المستخدم (اختياري) مفصول بمسافة:\nمثال: 123456789 username")
            context.user_data['awaiting_add_admin'] = True
            return

        if data.startswith("adm_remove:"):
            uid = int(data.split(":",1)[1])
            
            # Protect super admin (OWNER_ID) from being removed
            if uid == OWNER_ID:
                await query.answer("⛔ لا يمكن حذف السوبر أدمن", show_alert=True)
                return
            
            remove_admin_db(uid)
            await query.answer("تمت إزالة الأدمن")
            # Refresh admins panel
            data = "panel:admins"

        if data == "panel:settings":
            st = {
                "global_enabled": get_setting("global_enabled", True),
                "download_media": get_setting("download_media", True),
                "auto_add_channels": get_setting("auto_add_channels", True),
                "notify_owner": get_setting("notify_owner", True)
            }
            kb = []
            for k, v in st.items():
                label = ("✅" if v else "❌") + " " + k
                kb.append([InlineKeyboardButton(label, callback_data="set_setting:" + k)])
            kb.append([InlineKeyboardButton("تعطيل البوت (stop all posting)", callback_data="set_setting:global_enabled_force_off")])
            kb.append([InlineKeyboardButton("عودة", callback_data="panel:main")])
            await query.edit_message_text("إعدادات:", reply_markup=InlineKeyboardMarkup(kb))
            await query.answer()
            return

        if data.startswith("set_setting:"):
            setting_key = data.split(":",1)[1]
            if setting_key == "global_enabled_force_off":
                set_setting("global_enabled", False)
                await query.answer("تم تعطيل البوت")
            else:
                current_val = get_setting(setting_key, True)
                set_setting(setting_key, not current_val)
                await query.answer("تم التبديل")
            # Refresh settings panel
            data = "panel:settings"

        if data == "panel:maintenance":
            mm = get_setting("maintenance_mode", {"on": False, "reason": "", "until": None})
            kb = [
                [InlineKeyboardButton(f"{'✅' if mm['on'] else '❌'} Maintenance mode", callback_data="mg_toggle")],
                [InlineKeyboardButton("🚫 Ban user", callback_data="ban_menu")],
                [InlineKeyboardButton("✅ Unban user", callback_data="unban_menu")],
                [InlineKeyboardButton("📊 Stats", callback_data="stats")],
                [InlineKeyboardButton("عودة", callback_data="panel:main")]
            ]
            await query.edit_message_text("أدوات الصيانة:", reply_markup=InlineKeyboardMarkup(kb))
            await query.answer()
            return

        if data == "mg_toggle":
            mm = get_setting("maintenance_mode", {"on": False})
            mm["on"] = not mm["on"]
            set_setting("maintenance_mode", mm)
            await query.answer("تم تبديل وضع الصيانة")
            data = "panel:maintenance"

        if data == "ban_menu":
            kb = [
                [InlineKeyboardButton("حظر بواسطة user_id", callback_data="ban_by_id")],
                [InlineKeyboardButton("حظر بواسطة @username", callback_data="ban_by_username")],
                [InlineKeyboardButton("عودة", callback_data="panel:maintenance")]
            ]
            await query.edit_message_text("اختر نوع الحظر:", reply_markup=InlineKeyboardMarkup(kb))
            await query.answer()
            return

        if data == "ban_by_id":
            await query.answer()
            await query.edit_message_text("أرسل user_id للحظر:")
            context.user_data['awaiting_ban_id'] = True
            return

        if data == "ban_by_username":
            await query.answer()
            await query.edit_message_text("أرسل @username للحظر:")
            context.user_data['awaiting_ban_username'] = True
            return

        if data == "unban_menu":
            await query.answer()
            await query.edit_message_text("أرسل user_id لرفع الحظر أو اضغط 'قائمة المحظورين' لإظهارهم.", reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("قائمة المحظورين", callback_data="show_bans")],
                [InlineKeyboardButton("عودة", callback_data="panel:maintenance")]
            ]))
            context.user_data['awaiting_unban'] = True
            return

        if data == "show_bans":
            with db_lock:
                cur = db.cursor()
                cur.execute("SELECT user_id, username, reason FROM banned_users")
                bans = cur.fetchall()
            
            if bans:
                text = "📋 قائمة المحظورين:\n\n"
                for user_id, username, reason in bans:
                    text += f"🆔 {user_id}\n👤 {username or 'N/A'}\n📝 {reason or 'No reason'}\n\n"
            else:
                text = "📋 لا توجد أي حظورات"
            
            kb = [[InlineKeyboardButton("عودة", callback_data="unban_menu")]]
            await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(kb))
            await query.answer()
            return

        if data == "stats":
            with db_lock:
                cur = db.cursor()
                cur.execute("SELECT COUNT(*) FROM channels")
                channels_count = cur.fetchone()[0]
                cur.execute("SELECT COUNT(*) FROM admins")
                admins_count = cur.fetchone()[0]
                cur.execute("SELECT COUNT(*) FROM sources WHERE enabled = 1")
                active_sources = cur.fetchone()[0]
                cur.execute("SELECT COUNT(*) FROM sent_articles")
                sent_count = cur.fetchone()[0]
                cur.execute("SELECT COUNT(*) FROM banned_users")
                banned_count = cur.fetchone()[0]
            
            text = f"📊 إحصائيات البوت:\n\n"
            text += f"📢 القنوات: {channels_count}\n"
            text += f"👥 الأدمنز: {admins_count}\n"
            text += f"📰 المصادر المفعلة: {active_sources}\n"
            text += f"📤 المقالات المرسلة: {sent_count}\n"
            text += f"🚫 المحظورين: {banned_count}\n"
            
            kb = [[InlineKeyboardButton("عودة", callback_data="panel:maintenance")]]
            await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(kb))
            await query.answer()
            return

        # Handle any unprocessed callbacks
        await query.answer()
    except Exception as e:
        push_log("ERROR", f"panel_callback error: {traceback.format_exc()}")
        try:
            await query.answer("حدث خطأ داخلي.")
        except:
            pass  # Ignore if query already answered

# ---------------------------
# Message handlers for admin input
# ---------------------------
async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message or not update.effective_user:
        return
    
    user_id = update.effective_user.id
    
    if not is_admin(user_id):
        return
    
    # Handle admin inputs
    if context.user_data.get('awaiting_add_source'):
        text = update.message.text.strip()
        parts = text.split(' ', 1)
        if len(parts) != 2:
            await update.message.reply_text("❌ تنسيق خاطئ. أرسل: URL اسم_المصدر")
            return
        
        url, name = parts
        with db_lock:
            cur = db.cursor()
            cur.execute("INSERT OR REPLACE INTO sources (url, name, enabled, added_at) VALUES (?, ?, 1, ?)",
                       (url, name, datetime.now().isoformat()))
            db.commit()
        
        await update.message.reply_text(f"✅ تم إضافة المصدر: {name}")
        context.user_data.pop('awaiting_add_source', None)
        return

    if context.user_data.get('awaiting_add_channel'):
        text = update.message.text.strip()
        
        try:
            # Try to get chat info
            chat = await context.bot.get_chat(text)
            add_channel_db(chat.id, chat.title or f"Chat {chat.id}", user_id)
            await update.message.reply_text(f"✅ تم إضافة القناة: {chat.title}")
        except Exception as e:
            await update.message.reply_text(f"❌ خطأ في إضافة القناة: {e}")
        
        context.user_data.pop('awaiting_add_channel', None)
        return

    if context.user_data.get('awaiting_add_admin'):
        text = update.message.text.strip()
        parts = text.split(' ', 1)
        
        try:
            user_id_to_add = int(parts[0])
            username = parts[1] if len(parts) > 1 else ""
            
            # Protect against adding super admin permissions to others
            if user_id_to_add == OWNER_ID and user_id != OWNER_ID:
                await update.message.reply_text("⛔ لا يمكن تعديل صلاحيات السوبر أدمن")
                return
            
            add_admin_db(user_id_to_add, username)
            await update.message.reply_text(f"✅ تم إضافة الأدمن: {user_id_to_add}")
        except ValueError:
            await update.message.reply_text("❌ تنسيق خاطئ. أرسل: user_id username")
        except Exception as e:
            await update.message.reply_text(f"❌ خطأ: {e}")
        
        context.user_data.pop('awaiting_add_admin', None)
        return

    if context.user_data.get('awaiting_ban_id'):
        try:
            ban_user_id = int(update.message.text.strip())
            
            # Protect super admin from being banned
            if ban_user_id == OWNER_ID:
                await update.message.reply_text("⛔ لا يمكن حظر السوبر أدمن")
                return
            
            ban_user(ban_user_id, reason="Banned by admin")
            await update.message.reply_text(f"✅ تم حظر المستخدم: {ban_user_id}")
        except ValueError:
            await update.message.reply_text("❌ أرسل رقم صحيح")
        
        context.user_data.pop('awaiting_ban_id', None)
        return

    if context.user_data.get('awaiting_ban_username'):
        username = update.message.text.strip().replace('@', '')
        try:
            # This is a simplified approach - in practice you'd need to resolve username to user_id
            await update.message.reply_text(f"⚠️ لحظر @{username}, نحتاج user_id. استخدم 'حظر بواسطة user_id'")
        except Exception as e:
            await update.message.reply_text(f"❌ خطأ: {e}")
        
        context.user_data.pop('awaiting_ban_username', None)
        return

    if context.user_data.get('awaiting_unban'):
        try:
            unban_user_id = int(update.message.text.strip())
            unban_user(unban_user_id)
            await update.message.reply_text(f"✅ تم رفع الحظر عن: {unban_user_id}")
        except ValueError:
            await update.message.reply_text("❌ أرسل رقم صحيح")
        
        context.user_data.pop('awaiting_unban', None)
        return

# ---------------------------
# Chat member handler (for auto-add feature)
# ---------------------------
async def handle_my_chat_member(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.my_chat_member or not update.effective_chat:
        return
    
    chat = update.effective_chat
    my_chat_member = update.my_chat_member
    new_member = my_chat_member.new_chat_member
    
    if not new_member or not new_member.user:
        return
    
    # Check if bot was added to a group/channel
    if new_member.status in ["member", "administrator"] and get_setting("auto_add_channels", True):
        if chat.type in ["group", "supergroup", "channel"]:
            chat_title = chat.title or f"Chat {chat.id}"
            add_channel_db(chat.id, chat_title, my_chat_member.from_user.id if my_chat_member.from_user else 0)
            
            await owner_notify(f"🆕 تم إضافة البوت تلقائياً للقناة:\n"
                              f"📢 {chat_title}\n"
                              f"🆔 {chat.id}")
    
    elif new_member.status in ["left", "kicked"]:
        # Bot was removed
        remove_channel_db(chat.id)
        await owner_notify(f"❌ تم إزالة البوت من القناة:\n"
                          f"📢 {chat.title or 'Unknown'}\n"
                          f"🆔 {chat.id}")

# ---------------------------
# Helper functions
# ---------------------------
async def owner_notify(text):
    if get_setting("notify_owner", True):
        try:
            if application and application.bot:
                await application.bot.send_message(chat_id=OWNER_ID, text=text, parse_mode=ParseMode.HTML)
        except Exception as e:
            push_log("ERROR", f"Owner notify failed: {e}")

# Inline admin panel (main)
# ---------------------------
def encode_id(s: str) -> str:
    return base64.urlsafe_b64encode(s.encode()).decode()

def decode_id(s: str) -> str:
    return base64.urlsafe_b64decode(s.encode()).decode()

def build_main_panel():
    kb = [
        [InlineKeyboardButton("المصادر (Sources)", callback_data="panel:sources")],
        [InlineKeyboardButton("القنوات (Channels)", callback_data="panel:channels")],
        [InlineKeyboardButton("الأدمن (Admins)", callback_data="panel:admins")],
        [InlineKeyboardButton("إعدادات البوت (Bot Settings)", callback_data="panel:settings")],
        [InlineKeyboardButton("أدوات الصيانة (Maintenance Tools)", callback_data="panel:maintenance")],
        [InlineKeyboardButton("السجلات (Logs)", callback_data="panel:logs")],
        [InlineKeyboardButton("إغلاق", callback_data="panel:close")]
    ]
    return InlineKeyboardMarkup(kb)

def build_admins_panel_buttons():
    admins = list_admins_db()
    kb = []
    for user_id, username, permissions, added_at in admins:
        if user_id == OWNER_ID:
            # Super admin protection - show but don't allow removal
            label = f"👑 {user_id} ({username or 'Owner'}) - Protected"
            kb.append([InlineKeyboardButton(label, callback_data="noop")])
        else:
            label = f"👤 {user_id} ({username or 'N/A'})"
            kb.append([InlineKeyboardButton(label, callback_data="noop")])
            kb.append([InlineKeyboardButton("❌ حذف", callback_data=f"adm_remove:{user_id}")])
    
    kb.append([InlineKeyboardButton("➕ إضافة أدمن", callback_data="adm_add")])
    kb.append([InlineKeyboardButton("عودة", callback_data="panel:main")])
    return InlineKeyboardMarkup(kb)

# ---------------------------
# Scheduler
# ---------------------------
scheduler = BackgroundScheduler(timezone=pytz.timezone('UTC'))

def start_scheduler():
    # Schedule RSS checking
    scheduler.add_job(
        func=lambda: asyncio.create_task(check_rss_feeds()),
        trigger="interval",
        seconds=CHECK_INTERVAL_SECONDS,
        id='rss_check'
    )
    scheduler.start()
    push_log("INFO", f"Scheduler started - checking every {CHECK_INTERVAL_SECONDS} seconds")

# ---------------------------
# Main Application
# ---------------------------
application = None

async def main():
    global application
    
    if not BOT_TOKEN:
        print("⚠️  ERROR: BOT_TOKEN not found!")
        print("Please set your Telegram Bot Token in the environment variables:")
        print("1. Create a bot with @BotFather on Telegram")
        print("2. Set BOT_TOKEN environment variable with your bot token")
        print("3. Restart the bot")
        return

    # Initialize application
    application = Application.builder().token(BOT_TOKEN).build()

    # Add handlers
    application.add_handler(CommandHandler("start", start_command))
    application.add_handler(CommandHandler("admin", admin_command))
    application.add_handler(CommandHandler("activate", activate_command))
    application.add_handler(CommandHandler("تفعيل", تفعيل_command))
    
    application.add_handler(CallbackQueryHandler(panel_callback))
    application.add_handler(ChatMemberHandler(handle_my_chat_member, ChatMemberHandler.MY_CHAT_MEMBER))
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))

    # Start scheduler
    start_scheduler()

    push_log("INFO", "🚀 Bot started successfully")
    print("🚀 Bot started successfully")
    
    # Start the bot
    await application.run_polling(allowed_updates=Update.ALL_TYPES)

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        push_log("INFO", "Bot stopped by user")
        print("Bot stopped")
    except Exception as e:
        push_log("ERROR", f"Bot crashed: {e}")
        print(f"Bot crashed: {e}")
        raise
