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
BOT_TOKEN = os.getenv("BOT_TOKEN", "PUT_YOUR_TOKEN_HERE")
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
                        (datetime.utcnow().isoformat(), level, message[:2000]))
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
    # sent links
    c.execute("""
    CREATE TABLE IF NOT EXISTS sent_links (
        link_hash TEXT PRIMARY KEY,
        url TEXT,
        posted_at TEXT
    )""")
    # bans (perm or temp)
    c.execute("""
    CREATE TABLE IF NOT EXISTS bans (
        user_id INTEGER PRIMARY KEY,
        username TEXT,
        reason TEXT,
        expires_at TEXT,
        banned_at TEXT
    )""")
    # events logs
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
    conn.commit()
    return conn

db = init_db()

# ---------------------------
# Settings helpers
# ---------------------------
def set_setting(k, v):
    with db_lock:
        cur = db.cursor()
        cur.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", (k, json.dumps(v)))
        db.commit()

def get_setting(k, default=None):
    with db_lock:
        cur = db.cursor()
        cur.execute("SELECT value FROM settings WHERE key = ?", (k,))
        r = cur.fetchone()
        if not r:
            return default
        return json.loads(r[0])

# default settings
if get_setting("global_enabled") is None:
    set_setting("global_enabled", True)
if get_setting("auto_add_channels") is None:
    set_setting("auto_add_channels", True)
if get_setting("download_media") is None:
    set_setting("download_media", True)
if get_setting("notify_owner") is None:
    set_setting("notify_owner", True)
if get_setting("maintenance_mode") is None:
    set_setting("maintenance_mode", {"on": False, "reason": "", "until": None})

# ---------------------------
# Utility functions
# ---------------------------
def hash_link(link):
    return sha256(link.encode()).hexdigest()

def link_was_sent(link):
    h = hash_link(link)
    with db_lock:
        cur = db.cursor()
        cur.execute("SELECT 1 FROM sent_links WHERE link_hash = ?", (h,))
        return cur.fetchone() is not None

def add_sent_link(link):
    h = hash_link(link)
    with db_lock:
        cur = db.cursor()
        cur.execute("INSERT OR IGNORE INTO sent_links (link_hash, url, posted_at) VALUES (?, ?, ?)",
                    (h, link, datetime.utcnow().isoformat()))
        db.commit()

def count_sent_links():
    with db_lock:
        cur = db.cursor()
        cur.execute("SELECT COUNT(*) FROM sent_links")
        return cur.fetchone()[0]

# ---------------------------
# DB actions for channels/sources/admins/bans
# ---------------------------
def add_channel_db(chat_id, title, added_by):
    with db_lock:
        cur = db.cursor()
        cur.execute("INSERT OR REPLACE INTO channels (chat_id, title, added_by, added_at) VALUES (?, ?, ?, ?)",
                    (str(chat_id), title or "", added_by, datetime.utcnow().isoformat()))
        db.commit()
        push_log("INFO", f"Channel added: {chat_id} by {added_by}")

def remove_channel_db(chat_id):
    with db_lock:
        cur = db.cursor()
        cur.execute("DELETE FROM channels WHERE chat_id = ?", (str(chat_id),))
        db.commit()
        push_log("INFO", f"Channel removed: {chat_id}")

def list_channels_db():
    with db_lock:
        cur = db.cursor()
        cur.execute("SELECT chat_id, title, blocked, added_by, added_at FROM channels")
        return cur.fetchall()

def add_source(url, name=None):
    with db_lock:
        cur = db.cursor()
        cur.execute("INSERT OR REPLACE INTO sources (url, name, enabled, added_at) VALUES (?, ?, ?, ?)",
                    (url, name or url, 1, datetime.utcnow().isoformat()))
        db.commit()
        push_log("INFO", f"Source added: {url}")

def remove_source(url):
    with db_lock:
        cur = db.cursor()
        cur.execute("DELETE FROM sources WHERE url = ?", (url,))
        db.commit()
        push_log("INFO", f"Source removed: {url}")

def get_enabled_sources():
    with db_lock:
        cur = db.cursor()
        cur.execute("SELECT url, name FROM sources WHERE enabled = 1")
        return cur.fetchall()

def set_source_enabled(url, enabled):
    with db_lock:
        cur = db.cursor()
        cur.execute("UPDATE sources SET enabled = ? WHERE url = ?", (1 if enabled else 0, url))
        db.commit()
        push_log("INFO", f"Source {'enabled' if enabled else 'disabled'}: {url}")

def add_admin_db(user_id, username, perms=None):
    if perms is None:
        perms = ["*"]
    with db_lock:
        cur = db.cursor()
        cur.execute("INSERT OR REPLACE INTO admins (user_id, username, permissions, added_at) VALUES (?, ?, ?, ?)",
                    (user_id, username or "", json.dumps(perms), datetime.utcnow().isoformat()))
        db.commit()
        push_log("INFO", f"Admin added: {user_id} ({username}) perms={perms}")

def remove_admin_db(user_id):
    with db_lock:
        cur = db.cursor()
        cur.execute("DELETE FROM admins WHERE user_id = ?", (user_id,))
        db.commit()
        push_log("INFO", f"Admin removed: {user_id}")

def list_admins_db():
    with db_lock:
        cur = db.cursor()
        cur.execute("SELECT user_id, username, permissions, added_at FROM admins")
        return cur.fetchall()

def ban_user_db(user_id, username="", reason="", expires_at=None):
    with db_lock:
        cur = db.cursor()
        cur.execute("INSERT OR REPLACE INTO bans (user_id, username, reason, expires_at, banned_at) VALUES (?, ?, ?, ?, ?)",
                    (user_id, username or "", reason or "", expires_at, datetime.utcnow().isoformat()))
        db.commit()
        push_log("INFO", f"User banned: {user_id} username={username} reason={reason} expires_at={expires_at}")

def unban_user_db(user_id):
    with db_lock:
        cur = db.cursor()
        cur.execute("DELETE FROM bans WHERE user_id = ?", (user_id,))
        db.commit()
    push_log("INFO", f"User unbanned: {user_id}")

def is_banned(user_id):
    with db_lock:
        cur = db.cursor()
        cur.execute("SELECT expires_at FROM bans WHERE user_id = ?", (user_id,))
        r = cur.fetchone()
        if not r:
            return False
        expires = r[0]
        if expires is None:
            return True
        try:
            expires_dt = datetime.fromisoformat(expires)
            if datetime.utcnow() >= expires_dt:
                # expired -> remove - need to release lock first
                pass  # Will handle this after checking
            else:
                return True
        except Exception:
            return True
    # Handle expired ban removal outside of lock to avoid deadlock
    if 'expires_dt' in locals() and datetime.utcnow() >= expires_dt:
        unban_user_db(user_id)
        return False
    return True

# ---------------------------
# Ensure owner exists as admin
# ---------------------------
add_admin_db(OWNER_ID, "owner", ["*"])

# ensure default sources exist
for s in DEFAULT_SOURCES:
    add_source(s["url"], s["name"])

# ---------------------------
# Bot init
# ---------------------------
application = None

async def initialize_bot():
    global application
    application = Application.builder().token(BOT_TOKEN).build()
    return application

async def owner_notify(text):
    if get_setting("notify_owner", True):
        try:
            if application and application.bot:
                await application.bot.send_message(chat_id=OWNER_ID, text=text, parse_mode=ParseMode.HTML)
        except Exception as e:
            push_log("ERROR", f"Owner notify failed: {e}")

# ---------------------------
# Permission system (advanced)
# ---------------------------
PERMISSIONS_LIST = {
    "add_channel": "إضافة قناة/جروب",
    "remove_channel": "حذف قناة/جروب",
    "list_channels": "عرض القنوات",
    "add_source": "إضافة مصدر RSS/API",
    "remove_source": "حذف مصدر",
    "toggle_source": "تفعيل/تعطيل مصدر",
    "toggle_all_sources": "تعطيل/تفعيل كل المصادر دفعة واحدة",
    "post_manual": "نشر يدوي (send_manual)",
    "block_channel": "حظر قناة من النشر",
    "unblock_channel": "فك حظر قناة",
    "add_admin": "إضافة أدمن",
    "remove_admin": "حذف أدمن",
    "list_admins": "عرض الأدمنز",
    "grant_perm": "منح صلاحية لأدمن",
    "revoke_perm": "سحب صلاحية من أدمن",
    "ban_user": "حظر مستخدم",
    "unban_user": "رفع حظر مستخدم",
    "view_logs": "عرض السجلات (Logs)",
    "clean_links": "تنظيف sent_links",
    "toggle_global": "تشغيل/إيقاف البوت العام",
    "toggle_maintenance": "تشغيل/إيقاف وضع الصيانة",
    "export_logs": "تصدير السجلات",
    "manage_settings": "تعديل الإعدادات العامة",
    "manage_media": "تفعيل/تعطيل تنزيل الوسائط",
    "manage_notifications": "تفعيل/تعطيل إشعارات المالك"
}

PRESET_ROLES = {
    "owner": list(PERMISSIONS_LIST.keys()),
    "manager": ["add_channel","remove_channel","add_source","remove_source","toggle_source","post_manual","list_channels","list_admins","view_logs","export_logs"],
    "moderator": ["block_channel","unblock_channel","ban_user","unban_user","post_manual"],
    "editor": ["add_source","toggle_source","post_manual","manage_media"],
    "viewer": ["list_channels","list_admins","view_logs"]
}

def get_admin_permissions(user_id):
    with db_lock:
        cur = db.cursor()
        cur.execute("SELECT permissions FROM admins WHERE user_id = ?", (user_id,))
        r = cur.fetchone()
        if not r:
            return []
        try:
            perms = json.loads(r[0])
            if perms == ["*"]:
                return list(PERMISSIONS_LIST.keys())
            return perms
        except Exception:
            return []

def set_admin_permissions(user_id, perms_list):
    with db_lock:
        cur = db.cursor()
        cur.execute("UPDATE admins SET permissions = ? WHERE user_id = ?", (json.dumps(perms_list), user_id))
        db.commit()
        push_log("INFO", f"Permissions set for admin {user_id}: {perms_list}")
        # Don't await here since this function is not async
        # owner_notify will be called asynchronously elsewhere if needed

def add_permission_to_admin(user_id, perm):
    perms = get_admin_permissions(user_id)
    if perm not in PERMISSIONS_LIST:
        return False, "Permission unknown"
    if "*" in perms:
        return True, "Already has all perms"
    if perm in perms:
        return True, "Already has permission"
    perms.append(perm)
    set_admin_permissions(user_id, perms)
    return True, "Permission granted"

def remove_permission_from_admin(user_id, perm):
    perms = get_admin_permissions(user_id)
    if "*" in perms:
        perms = list(PERMISSIONS_LIST.keys())
    if perm not in perms:
        return False, "Admin does not have this permission"
    perms.remove(perm)
    set_admin_permissions(user_id, perms)
    return True, "Permission revoked"

def set_preset_for_admin(user_id, preset_name):
    if preset_name not in PRESET_ROLES:
        return False, "Preset not found"
    perms = PRESET_ROLES[preset_name]
    set_admin_permissions(user_id, perms)
    return True, f"Preset {preset_name} applied"

def require_permission(permission):
    def decorator(func):
        @wraps(func)
        async def wrapper(update: Update, context: ContextTypes.DEFAULT_TYPE, *a, **kw):
            user = update.effective_user
            # owner bypass
            if user and user.id == OWNER_ID:
                return await func(update, context, *a, **kw)
            # check admin record
            with db_lock:
                cur = db.cursor()
                cur.execute("SELECT permissions FROM admins WHERE user_id = ?", (user.id,))
                r = cur.fetchone()
            if not r:
                try:
                    if update.effective_message:
                        await update.effective_message.reply_text("ما عندك صلاحية لتنفيذ هذا الإجراء.")
                except:
                    pass
                return
            try:
                perms = json.loads(r[0])
            except:
                perms = []
            if "*" in perms or permission in perms:
                return await func(update, context, *a, **kw)
            try:
                if update.effective_message:
                    await update.effective_message.reply_text("محجوز: ما عندك صلاحية كافية لتنفيذ هذا الإجراء.")
            except:
                pass
            push_log("INFO", f"Unauthorized attempt by {user.id} to run {permission}")
            return
        return wrapper
    return decorator

# ---------------------------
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
    rows = list_admins_db()
    kb = []
    for uid, username, perms, added_at in rows:
        label = f"{uid} | @{username}" if username else str(uid)
        kb.append([InlineKeyboardButton(label, callback_data="adm_view:" + str(uid))])
    kb.append([InlineKeyboardButton("إضافة أدمن", callback_data="adm_add")])
    kb.append([InlineKeyboardButton("عودة", callback_data="panel:main")])
    return InlineKeyboardMarkup(kb)

# ---------------------------
# Handlers: admin panel & callbacks
# ---------------------------
def restricted(func):
    @wraps(func)
    async def wrapper(update: Update, context: ContextTypes.DEFAULT_TYPE):
        user = update.effective_user
        if is_banned(user.id):
            await update.message.reply_text("ممنوع من استخدام البوت (محظور).")
            return
        if user.id == OWNER_ID:
            return await func(update, context)
        with db_lock:
            cur = db.cursor()
            cur.execute("SELECT permissions FROM admins WHERE user_id = ?", (user.id,))
            r = cur.fetchone()
        if not r:
            await update.message.reply_text("ما عندك صلاحية لذلك.")
            return
        return await func(update, context)
    return wrapper

@restricted
async def cmd_adminpanel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("لوحة التحكم - اختر قسم:", reply_markup=build_main_panel())

# New command for regular users to activate bot in their groups/channels
async def cmd_activate_news(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Allow regular users to activate bot for news in their channels/groups"""
    user = update.effective_user
    chat = update.effective_chat
    
    # Check if user is banned
    if is_banned(user.id):
        await update.message.reply_text("ممنوع من استخدام البوت (محظور).")
        return
    
    # Only work in groups/channels, not private chats
    if chat.type == 'private':
        await update.message.reply_text(
            "يجب استخدام هذا الأمر في المجموعات أو القنوات فقط.\n"
            "أضف البوت إلى مجموعتك أو قناتك واكتب /تفعيل هناك."
        )
        return
    
    try:
        # Check if user is admin in the chat  
        if not application or not application.bot:
            await update.message.reply_text("خطأ في إعداد البوت.")
            return
        member = await application.bot.get_chat_member(chat.id, user.id)
        if member.status not in ['administrator', 'creator']:
            await update.message.reply_text(
                "يجب أن تكون مدير في هذه المجموعة/القناة لتتمكن من تفعيل البوت."
            )
            return
        
        # Add channel to database
        add_channel_db(chat.id, chat.title, user.id)
        
        await update.message.reply_text(
            f"✅ تم تفعيل البوت بنجاح!\n\n"
            f"📢 سيتم نشر الأخبار في: {chat.title or 'هذه المجموعة/القناة'}\n"
            f"🔧 تمت الإضافة بواسطة: {user.full_name}\n\n"
            f"ستبدأ الأخبار بالوصول خلال دقائق قليلة."
        )
        
        # Notify owner about new channel activation
        if get_setting("notify_owner", True):
            try:
                await owner_notify(
                    f"🆕 <b>تفعيل بوت جديد</b>\n\n"
                    f"📢 القناة/المجموعة: {chat.title or 'غير معروف'}\n"
                    f"🆔 المعرف: <code>{chat.id}</code>\n"
                    f"👤 بواسطة: {user.full_name} (<code>{user.id}</code>)"
                )
            except:
                pass
                
    except Exception as e:
        push_log("ERROR", f"Error in cmd_activate_news: {e}")
        await update.message.reply_text(
            "حدث خطأ أثناء محاولة تفعيل البوت. تأكد من أن البوت لديه الصلاحيات المطلوبة."
        )

async def admin_panel_callback_adm_view(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    data = query.data
    if not data.startswith("adm_view:"):
        return False
    
    uid = int(data.split(":",1)[1])
    
    # SUPER ADMIN PROTECTION: Prevent modifying super admin permissions
    current_user = update.effective_user
    if uid == OWNER_ID and current_user.id != OWNER_ID:
        await query.answer("⛔ لا يمكنك تعديل صلاحيات المالك الأساسي!", show_alert=True)
        return True
    
    with db_lock:
        cur = db.cursor()
        cur.execute("SELECT user_id, username, permissions, added_at FROM admins WHERE user_id = ?", (uid,))
        r = cur.fetchone()
    
    if not r:
        await query.answer("الأدمن غير موجود")
        return True
    try:
        perms = json.loads(r[2])
    except:
        perms = []
    
    kb = []
    # Show protection notice for super admin
    if uid == OWNER_ID:
        kb.append([InlineKeyboardButton("🔒 المالك الأساسي (محمي)", callback_data="noop")])
    
    for perm_key, perm_desc in PERMISSIONS_LIST.items():
        state = "✅" if (perm_key in perms or perms==["*"]) else "❌"
        # Disable permission editing for super admin
        if uid == OWNER_ID:
            kb.append([InlineKeyboardButton(f"🔒 {state} {perm_desc}", callback_data="noop")])
        else:
            kb.append([InlineKeyboardButton(f"{state} {perm_desc}", callback_data=f"adm_perm_toggle:{uid}:{perm_key}")])
    
    if uid != OWNER_ID:  # Don't show preset options for super admin
        preset_row = []
        for p in PRESET_ROLES.keys():
            preset_row.append(InlineKeyboardButton(p, callback_data=f"adm_preset:{uid}:{p}"))
        kb.append(preset_row)
        kb.append([InlineKeyboardButton("سحب كل الصلاحيات (revoke all)", callback_data=f"adm_revoke_all:{uid}")])
    
    kb.append([InlineKeyboardButton("عودة", callback_data="panel:admins")])
    
    title = f"صلاحيات الأدمن {uid}:"
    if uid == OWNER_ID:
        title += "\n🔒 محمي من التعديل"
    
    await query.edit_message_text(title, reply_markup=InlineKeyboardMarkup(kb))
    await query.answer()
    return True

async def admin_permissions_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    data = query.data or ""
    current_user = update.effective_user
    
    try:
        if data.startswith("adm_perm_toggle:"):
            _, uid_str, perm_key = data.split(":",2)
            uid = int(uid_str)
            
            # SUPER ADMIN PROTECTION
            if uid == OWNER_ID:
                await query.answer("⛔ لا يمكن تعديل صلاحيات المالك الأساسي!", show_alert=True)
                return
            
            perms = get_admin_permissions(uid)
            if perm_key in perms:
                ok, msg = remove_permission_from_admin(uid, perm_key)
            else:
                ok, msg = add_permission_to_admin(uid, perm_key)
            await query.answer(msg)
            await admin_panel_callback_adm_view(update, context)
            return
            
        if data.startswith("adm_preset:"):
            _, uid_str, preset = data.split(":",2)
            uid = int(uid_str)
            
            # SUPER ADMIN PROTECTION
            if uid == OWNER_ID:
                await query.answer("⛔ لا يمكن تعديل صلاحيات المالك الأساسي!", show_alert=True)
                return
            
            ok, msg = set_preset_for_admin(uid, preset)
            await query.answer(msg)
            await admin_panel_callback_adm_view(update, context)
            return
            
        if data.startswith("adm_revoke_all:"):
            uid = int(data.split(":",1)[1])
            
            # SUPER ADMIN PROTECTION
            if uid == OWNER_ID:
                await query.answer("⛔ لا يمكن سحب صلاحيات المالك الأساسي!", show_alert=True)
                return
            
            set_admin_permissions(uid, [])
            await query.answer("تمت سحب كل الصلاحيات")
            await admin_panel_callback_adm_view(update, context)
            return
            
    except Exception as e:
        push_log("ERROR", f"admin_permissions_callback error: {traceback.format_exc()}")
        await query.answer("خطأ داخلي في تعديل الصلاحيات")

async def panel_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    data = query.data or ""
    user = query.from_user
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
            # Refresh sources panel instead of recursive call
            context.drop_callback_data(query)
            updated_query = update.copy()
            updated_query.callback_query.data = "panel:sources"
            await panel_callback(updated_query, context)
            return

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
            data = "panel:sources"  # Change data to refresh sources panel
            # Continue to sources panel code below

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
                
                # Send as file if too large, otherwise as message
                if len(log_text) > 4000:
                    try:
                        import io
                        log_file = io.BytesIO(log_text.encode('utf-8'))
                        log_file.name = f"bot_logs_{datetime.now().strftime('%Y%m%d_%H%M%S')}.txt"
                        if query.message:
                            await context.bot.send_document(chat_id=query.message.chat_id, document=log_file, caption="📄 سجلات البوت")
                        else:
                            await query.edit_message_text("❌ خطأ في تصدير السجلات")
                            return
                    except Exception as e:
                        await query.edit_message_text(f"❌ خطأ في تصدير السجلات: {e}")
                        return
                else:
                    await query.edit_message_text(f"📄 السجلات:\n\n{log_text}")
                    return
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
            remove_admin_db(uid)
            await query.answer("تمت إزالة الأدمن")
            await panel_callback(update, context)
            return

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
            query.edit_message_text("إعدادات:", reply_markup=InlineKeyboardMarkup(kb))
            query.answer()
            return

        if data.startswith("set_setting:"):
            arg = data.split(":",1)[1]
            if arg == "global_enabled_force_off":
                set_setting("global_enabled", False)
                query.answer("تم إيقاف البوت (global_disabled)")
                panel_callback(update, context)
                return
            cur_val = get_setting(arg, True)
            set_setting(arg, not cur_val)
            query.answer("تم التبديل")
            panel_callback(update, context)
            return

        if data == "panel:maintenance":
            mm = get_setting("maintenance_mode", {"on": False, "reason": "", "until": None})
            kb = [
                [InlineKeyboardButton(f"{'✅' if mm['on'] else '❌'} Maintenance mode", callback_data="mg_toggle")],
                [InlineKeyboardButton("ضبط وضع الصيانة (مع سبب ومدة)", callback_data="mg_set")],
                [InlineKeyboardButton("حظر مؤقت (Temp ban)", callback_data="ban_menu")],
                [InlineKeyboardButton("رفع حظر (Unban)", callback_data="unban_menu")],
                [InlineKeyboardButton("تنظيف sent_links (Clean old links)", callback_data="clean_links")],
                [InlineKeyboardButton("تصدير السجلات (Export Logs)", callback_data="export_logs")],
                [InlineKeyboardButton("عودة", callback_data="panel:main")]
            ]
            query.edit_message_text("أدوات الصيانة:", reply_markup=InlineKeyboardMarkup(kb))
            query.answer()
            return

        if data == "mg_toggle":
            mm = get_setting("maintenance_mode", {"on": False, "reason": "", "until": None})
            mm['on'] = not mm.get('on', False)
            if not mm['on']:
                mm['reason'] = ""
                mm['until'] = None
            set_setting("maintenance_mode", mm)
            query.answer("تم التبديل")
            panel_callback(update, context)
            return

        if data == "mg_set":
            query.answer()
            query.edit_message_text("أرسل سبب الصيانة ثم مدة بالساعة (مثال):\n`سبب الصيانة | 2`  <- يعني 2 ساعة", parse_mode=ParseMode.MARKDOWN)
            context.user_data['awaiting_set_maintenance'] = True
            return

        if data == "ban_menu":
            kb = [
                [InlineKeyboardButton("حظر بواسطة user_id", callback_data="ban_by_id")],
                [InlineKeyboardButton("حظر بواسطة @username", callback_data="ban_by_username")],
                [InlineKeyboardButton("عودة", callback_data="panel:maintenance")]
            ]
            query.edit_message_text("اختر نوع الحظر:", reply_markup=InlineKeyboardMarkup(kb))
            query.answer()
            return

        if data == "ban_by_id":
            query.answer()
            query.edit_message_text("أرسل: user_id مدة_بالدقائق سبب_اختياري\nمثال: `123456789 60 تسبب بإزعاج`", parse_mode=ParseMode.MARKDOWN)
            context.user_data['awaiting_ban_by_id'] = True
            return

        if data == "ban_by_username":
            query.answer()
            query.edit_message_text("أرسل: @username مدة_بالدقائق سبب_اختياري\nمثال: `@someuser 1440 سبام`", parse_mode=ParseMode.MARKDOWN)
            context.user_data['awaiting_ban_by_username'] = True
            return

        if data == "unban_menu":
            query.answer()
            query.edit_message_text("أرسل user_id لرفع الحظر أو اضغط 'قائمة المحظورين' لإظهارهم.", reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("قائمة المحظورين", callback_data="show_bans")],
                [InlineKeyboardButton("عودة", callback_data="panel:maintenance")]
            ]))
            context.user_data['awaiting_unban'] = True
            return

        if data == "show_bans":
            with db_lock:
                cur = db.cursor()
                cur.execute("SELECT user_id, username, reason, expires_at, banned_at FROM bans")
                rows = cur.fetchall()
            if not rows:
                query.edit_message_text("لا يوجد محظورين.")
                query.answer()
                return
            text = "<b>قائمة المحظورين:</b>\n"
            for r in rows:
                text += f"- {r[0]} @{r[1]} | reason: {r[2]} | until: {r[3]} | banned_at: {r[4]}\n"
            query.edit_message_text(text, parse_mode=ParseMode.HTML)
            query.answer()
            return

        if data == "clean_links":
            query.answer()
            query.edit_message_text("أرسل عدد الأيام: سيتم حذف روابط أقدم من هذا (مثال: 30)")
            context.user_data['awaiting_clean_links'] = True
            return

        if data == "export_logs":
            with db_lock:
                cur = db.cursor()
                cur.execute("SELECT ts, level, message FROM events ORDER BY id DESC LIMIT 200")
                rows = cur.fetchall()
            if not rows:
                query.answer("لا سجلات")
                return
            msg = "آخر السجلات:\n"
            for r in rows[::-1]:
                msg += f"{r[0]} | {r[1]} | {r[2][:400]}\n"
            if len(msg) < 4000:
                await application.bot.send_message(chat_id=user.id, text=msg)
            else:
                fname = f"logs_export_{datetime.utcnow().strftime('%Y%m%d%H%M%S')}.txt"
                with open(fname, "w", encoding="utf-8") as f:
                    f.write(msg)
                await application.bot.send_document(chat_id=user.id, document=open(fname, "rb"))
                try:
                    os.remove(fname)
                except:
                    pass
            query.answer("تم إرسال السجلات لك بالخاص")
            return

        # Handle any unprocessed callbacks
        await query.answer()
    except Exception as e:
        push_log("ERROR", f"panel_callback error: {traceback.format_exc()}")
        try:
            await query.answer("حدث خطأ داخلي.")
        except:
            pass  # Ignore if query already answered

# Register callbacks specific to admin perms before the generic panel handler
# Handlers are now registered in setup_handlers function

# ---------------------------
# Message handlers for awaited flows
# ---------------------------
async def text_message_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    if is_banned(user.id):
        await update.message.reply_text("ممنوع من استخدام البوت (محظور).")
        return

    if context.user_data.get('awaiting_add_source'):
        text = update.message.text.strip()
        parts = text.split(maxsplit=1)
        url = parts[0]
        name = parts[1] if len(parts) > 1 else url
        add_source(url, name)
        await update.message.reply_text(f"تمت إضافة المصدر: {name}\n{url}")
        context.user_data['awaiting_add_source'] = False
        return

    if context.user_data.get('awaiting_add_channel'):
        text = update.message.text.strip()
        try:
            chat = await context.bot.get_chat(text)
            add_channel_db(chat.id, chat.title or chat.username or "", user.id)
            await update.message.reply_text(f"تمت إضافة القناة/جروب: {chat.id} - {chat.title or chat.username}")
            await owner_notify(f"Channel added by {user.id} ({user.username}) -> {chat.id}")
        except Exception as e:
            error_msg = str(e)
            if "Chat not found" in error_msg or "chat not found" in error_msg.lower():
                await update.message.reply_text("❌ القناة غير موجودة أو البوت غير مضاف إليها.\n\nتأكد من:\n• معرف القناة صحيح\n• البوت مضاف للقناة كأدمن\n• القناة عامة أو البوت له صلاحية الوصول")
            else:
                await update.message.reply_text(f"خطأ بجلب القناة: {error_msg}")
        context.user_data['awaiting_add_channel'] = False
        return

    if context.user_data.get('awaiting_add_admin'):
        text = update.message.text.strip()
        parts = text.split(maxsplit=1)
        try:
            uid = int(parts[0])
            uname = parts[1] if len(parts) > 1 else ""
            add_admin_db(uid, uname, ["*"])
            await update.message.reply_text(f"تمت إضافة أدمن: {uid}")
        except Exception as e:
            await update.message.reply_text(f"خطأ: تأكد من user_id صحيح. {e}")
        context.user_data['awaiting_add_admin'] = False
        return

    if context.user_data.get('awaiting_set_maintenance'):
        text = update.message.text.strip()
        if '|' in text:
            reason, hours = [p.strip() for p in text.split('|',1)]
            try:
                hrs = float(hours)
                until = (datetime.utcnow() + timedelta(hours=hrs)).isoformat()
                mm = {"on": True, "reason": reason, "until": until}
                set_setting("maintenance_mode", mm)
                await update.message.reply_text(f"تم تفعيل وضع الصيانة حتى {until} UTC مع السبب: {reason}")
                await owner_notify(f"Maintenance ON by {user.id}: {reason} until {until}")
            except Exception as e:
                await update.message.reply_text("خطأ بالمدة. استخدم ساعات رقمية مثل: 2 أو 0.5")
        else:
            await update.message.reply_text("اكتب: سبب الصيانة | عدد_الساعات  (مثال: تحديثات | 2)")
        context.user_data['awaiting_set_maintenance'] = False
        return

    if context.user_data.get('awaiting_ban_by_id'):
        text = update.message.text.strip()
        parts = text.split(maxsplit=2)
        try:
            uid = int(parts[0])
            mins = int(parts[1]) if len(parts) > 1 else 0
            reason = parts[2] if len(parts) > 2 else ""
            expires = None
            if mins > 0:
                expires = (datetime.utcnow() + timedelta(minutes=mins)).isoformat()
            ban_user_db(uid, "", reason, expires)
            await update.message.reply_text(f"تم حظر {uid} مدة {mins} دقيقة سبب: {reason}")
            await owner_notify(f"User {uid} banned by {user.id} minutes={mins} reason={reason}")
        except Exception as e:
            await update.message.reply_text(f"خطأ بصيغة الحظر: {e}")
        context.user_data['awaiting_ban_by_id'] = False
        return

    if context.user_data.get('awaiting_ban_by_username'):
        text = update.message.text.strip()
        parts = text.split(maxsplit=2)
        try:
            uname = parts[0].lstrip("@")
            mins = int(parts[1]) if len(parts) > 1 else 0
            reason = parts[2] if len(parts) > 2 else ""
            try:
                user_obj = await context.bot.get_chat("@" + uname)
                uid = user_obj.id
            except Exception:
                uid = None
            expires = None
            if mins > 0:
                expires = (datetime.utcnow() + timedelta(minutes=mins)).isoformat()
            if uid:
                ban_user_db(uid, uname, reason, expires)
                await update.message.reply_text(f"تم حظر @{uname} ({uid}) مدة {mins} دقيقة سبب: {reason}")
                await owner_notify(f"User @{uname} ({uid}) banned by {user.id} minutes={mins} reason={reason}")
            else:
                ban_user_db(0, uname, reason, expires)
                await update.message.reply_text(f"تمت إضافة @{uname} للقائمة (لم نتحصل على ID). سينظر النظام عندما يحاول المستخدم التفاعل.")
                await owner_notify(f"User @{uname} (no id resolved) banned record by {user.id} minutes={mins} reason={reason}")
        except Exception as e:
            await update.message.reply_text(f"خطأ: {e}")
        context.user_data['awaiting_ban_by_username'] = False
        return

    if context.user_data.get('awaiting_clean_links'):
        text = update.message.text.strip()
        try:
            days = int(text)
            cutoff = (datetime.utcnow() - timedelta(days=days)).isoformat()
            with db_lock:
                cur = db.cursor()
                cur.execute("DELETE FROM sent_links WHERE posted_at < ?", (cutoff,))
                deleted = cur.rowcount
                db.commit()
            await update.message.reply_text(f"تم حذف روابط أقدم من {days} يوم. المحذوف: {deleted}")
            push_log("INFO", f"Cleaned sent_links older than {days} days. deleted={deleted}")
        except Exception as e:
            await update.message.reply_text(f"خطأ: {e}")
        context.user_data['awaiting_clean_links'] = False
        return

    await update.message.reply_text("استعمل /adminpanel للوصول للوحة التحكم.")

# Message handler is now registered in setup_handlers function

# --------------------------------
# my_chat_member to auto-add channel, detect admin promotion
# --------------------------------
async def my_chat_member(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        chat = update.my_chat_member.chat
        new_status = update.my_chat_member.new_chat_member
        by_user = update.my_chat_member.from_user
        push_log("INFO", f"my_chat_member update: {chat.id} status={new_status.status} by {by_user.id}")
        if get_setting("auto_add_channels", True):
            add_channel_db(chat.id, chat.title or chat.username or "", by_user.id)
            if get_setting("notify_owner", True):
                await owner_notify(f"تمت إضافة البوت لقناة/جروب: {chat.id} ({chat.title or chat.username}) by {by_user.id}")
    except Exception as e:
        push_log("ERROR", f"my_chat_member error: {traceback.format_exc()}")

# ChatMemberHandler is now registered in setup_handlers function

# ---------------------------
# Fetch & forward logic
# ---------------------------
async def fetch_and_forward_once():
    try:
        mm = get_setting("maintenance_mode", {"on": False, "reason": "", "until": None})
        if mm.get("on"):
            until = mm.get("until")
            if until:
                try:
                    until_str = str(until) if until else ""
                    until_dt = datetime.fromisoformat(until_str)
                    if datetime.utcnow() >= until_dt:
                        mm = {"on": False, "reason": "", "until": None}
                        set_setting("maintenance_mode", mm)
                        push_log("INFO", "Maintenance expired -> turned off automatically")
                        await owner_notify("Maintenance mode auto-disabled (expired).")
                    else:
                        push_log("INFO", "Maintenance active -> skipping fetch")
                        return
                except Exception:
                    push_log("INFO", "Maintenance active (no valid until) -> skipping fetch")
                    return
            else:
                push_log("INFO", "Maintenance active (no until) -> skipping fetch")
                return

        if not get_setting("global_enabled", True):
            push_log("INFO", "Global disabled - skipping fetch")
            return

        sources = get_enabled_sources()
        channels = [row[0] for row in list_channels_db() if row[2] == 0]  # not blocked
        if not channels:
            push_log("INFO", "No target channels configured - skipping fetch")
            return

        for url, name in sources:
            try:
                feed = feedparser.parse(url)
                entries = feed.entries or []
                for entry in entries[::-1]:
                    link = getattr(entry, "link", None) or getattr(entry, "id", None)
                    if not link:
                        continue
                    if link_was_sent(link):
                        continue
                    title = getattr(entry, "title", "بدون عنوان")
                    summary = getattr(entry, "summary", "") or ""
                    message = f"📰 <b>{title}</b>\n\n{summary[:800]}\n\n🔗 {link}\n\n🗂️ <i>المصدر: {name}</i>"
                    medias = []
                    if hasattr(entry, "media_content"):
                        for m in entry.media_content:
                            medias.append(m.get("url"))
                    if hasattr(entry, "links"):
                        for l in entry.links:
                            if l.get("rel") == "enclosure" and l.get("href"):
                                medias.append(l.get("href"))

                    for chat_id in channels:
                        try:
                            if medias and get_setting("download_media", True):
                                sent_any = False
                                for murl in medias[:2]:
                                    try:
                                        r = requests.get(murl, stream=True, timeout=15)
                                        r.raise_for_status()
                                        ctype = r.headers.get("Content-Type", "")
                                        if "image" in ctype:
                                            await application.bot.send_photo(chat_id=chat_id, photo=r.content, caption=message, parse_mode=ParseMode.HTML)
                                        else:
                                            await application.bot.send_document(chat_id=chat_id, document=r.content, filename=murl.split("/")[-1], caption=message, parse_mode=ParseMode.HTML)
                                        sent_any = True
                                    except Exception as e:
                                        push_log("ERROR", f"Media send failed {murl} -> {chat_id}: {e}")
                                if not sent_any:
                                    await application.bot.send_message(chat_id=chat_id, text=message, parse_mode=ParseMode.HTML)
                            else:
                                await application.bot.send_message(chat_id=chat_id, text=message, parse_mode=ParseMode.HTML)
                            push_log("INFO", f"Posted new item from {name} to {chat_id}: {title}")
                        except Exception as e:
                            push_log("ERROR", f"Failed to post to {chat_id}: {e}")
                    add_sent_link(link)
            except Exception as e:
                push_log("ERROR", f"Failed to process source {url}: {e}")
    except Exception as e:
        push_log("ERROR", f"fetch outer error: {traceback.format_exc()}")
        if get_setting("notify_owner", True):
            await owner_notify(f"<b>fetch error</b>\n<pre>{traceback.format_exc()[:1000]}</pre>")

# ---------------------------
# Periodic job: expire temp bans, housekeeping
# ---------------------------
async def expire_checks():
    try:
        with db_lock:
            cur = db.cursor()
            cur.execute("SELECT user_id, expires_at FROM bans WHERE expires_at IS NOT NULL")
            rows = cur.fetchall()
        for uid, expires in rows:
            try:
                if expires and datetime.fromisoformat(expires) <= datetime.utcnow():
                    unban_user_db(uid)
                    await owner_notify(f"تم رفع الحظر المؤقت عن: {uid} (انتهى الوقت)")
            except Exception as e:
                push_log("ERROR", f"Expire check error for {uid}: {e}")
    except Exception as e:
        push_log("ERROR", f"expire_checks outer error: {traceback.format_exc()}")

# ---------------------------
# Admin commands for permissions (grant/revoke/set_perms)
# ---------------------------
@require_permission("grant_perm")
async def cmd_grant(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args or len(context.args) < 2:
        await update.message.reply_text("استخدام: /grant <user_id> <perm1,perm2,...>")
        return
    try:
        uid = int(context.args[0])
        
        # SUPER ADMIN PROTECTION
        if uid == OWNER_ID:
            await update.message.reply_text("⛔ لا يمكن تعديل صلاحيات المالك الأساسي!")
            return
        
        perms = ",".join(context.args[1:]).split(",")
        for p in perms:
            p = p.strip()
            if p:
                add_permission_to_admin(uid, p)
        await update.message.reply_text("تم منح الصلاحيات.")
    except Exception as e:
        await update.message.reply_text(f"خطأ: {e}")

@require_permission("revoke_perm")
async def cmd_revoke(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args or len(context.args) < 2:
        await update.message.reply_text("استخدام: /revoke <user_id> <perm1,perm2,...>")
        return
    try:
        uid = int(context.args[0])
        
        # SUPER ADMIN PROTECTION
        if uid == OWNER_ID:
            await update.message.reply_text("⛔ لا يمكن سحب صلاحيات المالك الأساسي!")
            return
        
        perms = ",".join(context.args[1:]).split(",")
        for p in perms:
            p = p.strip()
            if p:
                remove_permission_from_admin(uid, p)
        await update.message.reply_text("تم سحب الصلاحيات.")
    except Exception as e:
        await update.message.reply_text(f"خطأ: {e}")

@require_permission("add_admin")
async def cmd_set_perms(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args or len(context.args) < 2:
        await update.message.reply_text("استخدام: /set_perms <user_id> <perm1,perm2,...> (اكتب * للصلاحيات الكاملة)")
        return
    try:
        uid = int(context.args[0])
        
        # SUPER ADMIN PROTECTION
        if uid == OWNER_ID:
            await update.message.reply_text("⛔ لا يمكن تعديل صلاحيات المالك الأساسي!")
            return
        
        raw = " ".join(context.args[1:])
        perms = [p.strip() for p in raw.split(",") if p.strip()]
        if "*" in perms:
            perms = ["*"]
        set_admin_permissions(uid, perms)
        await update.message.reply_text(f"تم تعيين صلاحيات للمستخدم {uid}: {perms}")
    except Exception as e:
        await update.message.reply_text(f"خطأ: {e}")

# Commands will be added to application later

# ---------------------------
# Simple command handlers
# ---------------------------
async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "👋 مرحبا بك في بوت الأخبار!\n\n"
        "🔧 للمدراء: استخدم /adminpanel\n"
        "📢 لتفعيل البوت في قناتك: استخدم /تفعيل"
    )

async def cmd_status(update: Update, context: ContextTypes.DEFAULT_TYPE):
    channels_count = len(list_channels_db())
    sources_count = len(get_enabled_sources())
    sent_count = count_sent_links()
    await update.message.reply_text(
        f"📊 حالة البوت:\n\n"
        f"📢 القنوات: {channels_count}\n"
        f"📰 المصادر الفعالة: {sources_count}\n"
        f"📈 الأخبار المنشورة: {sent_count}"
    )

async def cmd_help(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    is_admin = user.id == OWNER_ID or get_admin_permissions(user.id) != []
    
    help_text = "🆘 مساعدة بوت الأخبار:\n\n"
    
    if is_admin:
        help_text += "🔧 <b>أوامر الإدارة:</b>\n"
        help_text += "• /adminpanel - لوحة التحكم الرئيسية\n"
        help_text += "• /status - حالة البوت\n\n"
    
    help_text += "📢 <b>للمستخدمين:</b>\n"
    help_text += "• /تفعيل - تفعيل البوت في قناتك أو مجموعتك"
    
    await update.message.reply_text(help_text, parse_mode=ParseMode.HTML)

# ---------------------------
# Initialize and run bot
# ---------------------------
async def setup_handlers(app):
    """Setup all command and callback handlers"""
    # Command handlers
    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("adminpanel", cmd_adminpanel))
    app.add_handler(CommandHandler("تفعيل", cmd_activate_news))  # Arabic activation command
    app.add_handler(CommandHandler("activate", cmd_activate_news))  # English alias
    app.add_handler(CommandHandler("status", cmd_status))
    app.add_handler(CommandHandler("help", cmd_help))
    app.add_handler(CommandHandler("grant", cmd_grant))
    app.add_handler(CommandHandler("revoke", cmd_revoke))
    app.add_handler(CommandHandler("set_perms", cmd_set_perms))
    
    # Callback query handlers - handle admin permissions first (more specific patterns)
    app.add_handler(CallbackQueryHandler(admin_permissions_callback, pattern=r"^adm_perm_toggle:"))
    app.add_handler(CallbackQueryHandler(admin_permissions_callback, pattern=r"^adm_preset:"))
    app.add_handler(CallbackQueryHandler(admin_permissions_callback, pattern=r"^adm_revoke_all:"))
    app.add_handler(CallbackQueryHandler(admin_panel_callback_adm_view, pattern=r"^adm_view:"))
    app.add_handler(CallbackQueryHandler(panel_callback, pattern=r"^panel:"))
    app.add_handler(CallbackQueryHandler(panel_callback, pattern=r"^src_"))
    app.add_handler(CallbackQueryHandler(panel_callback, pattern=r"^ch_"))
    app.add_handler(CallbackQueryHandler(panel_callback, pattern=r"^adm_add"))
    app.add_handler(CallbackQueryHandler(panel_callback, pattern=r"^noop"))
    
    # Message handler for text input
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, text_message_handler))
    
    # Chat member handler for auto-adding channels
    app.add_handler(ChatMemberHandler(my_chat_member, ChatMemberHandler.MY_CHAT_MEMBER))
    
async def setup_scheduler():
    """Setup background scheduler for news fetching"""
    # Note: BackgroundScheduler can't handle async functions directly
    # We'll use a wrapper to run async functions in the scheduler
    def run_async_fetch():
        try:
            import asyncio
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            loop.run_until_complete(fetch_and_forward_once())
            loop.close()
        except Exception as e:
            push_log("ERROR", f"Scheduler fetch error: {e}")
    
    def run_async_expire():
        try:
            import asyncio
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            loop.run_until_complete(expire_checks())
            loop.close()
        except Exception as e:
            push_log("ERROR", f"Scheduler expire error: {e}")
    
    scheduler = BackgroundScheduler(timezone=pytz.UTC)
    scheduler.add_job(run_async_fetch, 'interval', seconds=CHECK_INTERVAL_SECONDS, next_run_time=datetime.utcnow())
    scheduler.add_job(run_async_expire, 'interval', seconds=60, next_run_time=datetime.utcnow())
    scheduler.start()
    return scheduler

async def main():
    """Main function to run the bot"""
    try:
        # Initialize bot and application
        global application
        application = await initialize_bot()
        
        # Setup handlers
        await setup_handlers(application)
        
        # Setup scheduler
        scheduler = await setup_scheduler()
        
        # Log startup
        push_log("INFO", "Bot v5 started")
        try:
            await owner_notify("🚀 <b>News Forwarder Bot v5 started</b>")
        except:
            pass
        
        # Start polling
        await application.run_polling(allowed_updates=Update.ALL_TYPES)
        
    except Exception as e:
        push_log("ERROR", f"Bot startup error: {traceback.format_exc()}")
        print(f"Bot startup error: {e}")
        raise

# ---------------------------
# Entry point
# ---------------------------
if __name__ == "__main__":
    # Check for BOT_TOKEN
    if BOT_TOKEN == "PUT_YOUR_TOKEN_HERE" or not BOT_TOKEN:
        print("\n⚠️  ERROR: BOT_TOKEN not found!")
        print("Please set your Telegram Bot Token in the environment variables:")
        print("1. Create a bot with @BotFather on Telegram")
        print("2. Set BOT_TOKEN environment variable with your bot token")
        print("3. Restart the bot\n")
        exit(1)
    
    try:
        print("🤖 Starting Telegram News Bot...")
        asyncio.run(main())
    except KeyboardInterrupt:
        push_log("INFO", "Stopped by KeyboardInterrupt")
        print("Bot stopped by user")
    except Exception as e:
        push_log("ERROR", f"Bot crashed: {traceback.format_exc()}")
        print(f"Bot crashed: {e}")
        print(traceback.format_exc())
        try:
            # Try to notify owner if possible
            if application:
                asyncio.run(owner_notify(f"<b>Bot crashed</b>\n<pre>{traceback.format_exc()[:1500]}</pre>"))
        except:
            pass
