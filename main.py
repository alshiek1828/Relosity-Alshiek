#!/usr/bin/env python3
# news_forwarder_bot_v6.py - Updated for python-telegram-bot==21.3
# Requires: pip install python-telegram-bot==21.3 feedparser apscheduler python-dotenv requests pytz

# Railway deployment optimizations
import signal
import sys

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

# Load environment variables (Railway compatible)
try:
    load_dotenv()
except Exception as e:
    print(f"Warning: Could not load .env file: {e}")
    print("Continuing with system environment variables...")

# ---------------------------
# Config (ضع القيم في .env أو متغيرات البيئة)
# ---------------------------
BOT_TOKEN = os.getenv("BOT_TOKEN")
OWNER_ID = int(os.getenv("OWNER_ID", "7124431342"))
DB_PATH = os.getenv("DB_PATH", "news_forwarder_bot_v4.db")
LOG_FILE = os.getenv("LOG_FILE", "news_forwarder_bot_v4.log")
CHECK_INTERVAL_SECONDS = int(os.getenv("CHECK_INTERVAL_SECONDS", "300"))

# Railway environment detection
RAILWAY_ENVIRONMENT = os.getenv("RAILWAY_ENVIRONMENT") is not None
if RAILWAY_ENVIRONMENT:
    print("🚂 Running on Railway - Production mode")
else:
    print("💻 Running locally - Development mode")

# Default sources (editable)
DEFAULT_SOURCES = [
    {"url": "https://www.aljazeera.net/xml/rss/all.xml", "name": "الجزيرة"},
    {"url": "https://www.wafa.ps/rss.aspx", "name": "وفا"},
    {"url": "https://www.maannews.net/rss/ar/all.xml", "name": "معا"},
    {"url": "https://arabic.rt.com/rss/", "name": "RT العربية"},
    {"url": "https://www.france24.com/ar/rss", "name": "فرانس 24 العربية"}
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

# ---------------------------
# Database Lock
# ---------------------------
db_lock = threading.Lock()

# ---------------------------
# Database Schema
# ---------------------------
def init_db():
    """Initialize the database with tables"""
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.execute("PRAGMA journal_mode=WAL")
    
    # Create tables
    conn.execute("""
        CREATE TABLE IF NOT EXISTS channels (
            chat_id INTEGER PRIMARY KEY,
            title TEXT NOT NULL,
            blocked INTEGER DEFAULT 0,
            added_by INTEGER,
            added_at TEXT DEFAULT (datetime('now'))
        )
    """)

    conn.execute("""
        CREATE TABLE IF NOT EXISTS sources (
            url TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            enabled INTEGER DEFAULT 1
        )
    """)

    conn.execute("""
        CREATE TABLE IF NOT EXISTS admins (
            user_id INTEGER PRIMARY KEY,
            username TEXT,
            permissions TEXT DEFAULT 'all',
            added_at TEXT DEFAULT (datetime('now'))
        )
    """)

    conn.execute("""
        CREATE TABLE IF NOT EXISTS sent_articles (
            url TEXT PRIMARY KEY,
            title TEXT,
            sent_at TEXT DEFAULT (datetime('now'))
        )
    """)

    conn.execute("""
        CREATE TABLE IF NOT EXISTS settings (
            key TEXT PRIMARY KEY,
            value TEXT
        )
    """)

    conn.execute("""
        CREATE TABLE IF NOT EXISTS logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            level TEXT,
            message TEXT,
            timestamp TEXT DEFAULT (datetime('now'))
        )
    """)

    conn.execute("""
        CREATE TABLE IF NOT EXISTS banned_users (
            user_id INTEGER PRIMARY KEY,
            banned_at TEXT DEFAULT (datetime('now'))
        )
    """)

    conn.commit()
    
    # Insert default data
    with db_lock:
        # Add owner as admin
        conn.execute("INSERT OR IGNORE INTO admins (user_id, username, permissions) VALUES (?, 'Owner', 'all')", (OWNER_ID,))
        
        # Add default settings
        default_settings = [
            ('global_enabled', 'true'),
            ('auto_add_channels', 'true'), 
            ('notify_owner', 'true'),
            ('check_interval', '300')
        ]
        for key, value in default_settings:
            conn.execute("INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)", (key, value))
        
        # Add default sources if none exist
        if conn.execute("SELECT COUNT(*) FROM sources").fetchone()[0] == 0:
            for source in DEFAULT_SOURCES:
                conn.execute("INSERT INTO sources (url, name, enabled) VALUES (?, ?, 1)", (source["url"], source["name"]))
        
        conn.commit()
    
    return conn

# Global connection
db = init_db()

# ---------------------------
# Helper functions (moved up to be used early)
# ---------------------------
def encode_id(s: str) -> str:
    """Encode string to base64 for safe use in callback data"""
    try:
        return base64.urlsafe_b64encode(s.encode()).decode()[:10]  # Limit to 10 chars
    except Exception:
        return str(hash(s))[:10]  # Fallback to hash if encoding fails

def decode_id(s: str) -> str:
    """Decode base64 string back to original"""
    try:
        return base64.urlsafe_b64decode(s.encode()).decode()
    except Exception:
        return s  # Return as-is if decoding fails

def html_escape(text: str) -> str:
    """Escape HTML characters"""
    return text.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')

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
        cur.execute("INSERT OR REPLACE INTO channels (chat_id, title, added_by) VALUES (?, ?, ?)", (chat_id, title, added_by))
        db.commit()

def remove_channel_db(chat_id):
    with db_lock:
        cur = db.cursor()
        cur.execute("DELETE FROM channels WHERE chat_id = ?", (chat_id,))
        db.commit()

def set_channel_blocked(chat_id, blocked):
    with db_lock:
        cur = db.cursor()
        cur.execute("UPDATE channels SET blocked = ? WHERE chat_id = ?", (1 if blocked else 0, chat_id))
        db.commit()

def list_sources_db():
    with db_lock:
        cur = db.cursor()
        cur.execute("SELECT url, name, enabled FROM sources")
        return cur.fetchall()

def add_source_db(url, name):
    with db_lock:
        cur = db.cursor()
        cur.execute("INSERT OR REPLACE INTO sources (url, name, enabled) VALUES (?, ?, 1)", (url, name))
        db.commit()

def remove_source_db(url):
    with db_lock:
        cur = db.cursor()
        cur.execute("DELETE FROM sources WHERE url = ?", (url,))
        db.commit()

def set_source_enabled(url, enabled):
    with db_lock:
        cur = db.cursor()
        cur.execute("UPDATE sources SET enabled = ? WHERE url = ?", (1 if enabled else 0, url))
        db.commit()

def list_admins_db():
    with db_lock:
        cur = db.cursor()
        cur.execute("SELECT user_id, username, permissions, added_at FROM admins")
        return cur.fetchall()

def add_admin_db(user_id, username):
    with db_lock:
        cur = db.cursor()
        cur.execute("INSERT OR REPLACE INTO admins (user_id, username, permissions) VALUES (?, ?, 'all')", (user_id, username))
        db.commit()

def remove_admin_db(user_id):
    with db_lock:
        cur = db.cursor()
        cur.execute("DELETE FROM admins WHERE user_id = ?", (user_id,))
        db.commit()

def is_admin(user_id):
    with db_lock:
        cur = db.cursor()
        cur.execute("SELECT user_id FROM admins WHERE user_id = ?", (user_id,))
        return cur.fetchone() is not None

def get_setting(key, default=''):
    with db_lock:
        cur = db.cursor()
        cur.execute("SELECT value FROM settings WHERE key = ?", (key,))
        row = cur.fetchone()
        return row[0] if row else default

def set_setting(key, value):
    with db_lock:
        cur = db.cursor()
        cur.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", (key, value))
        db.commit()

def push_log(level, message):
    with db_lock:
        cur = db.cursor()
        cur.execute("INSERT INTO logs (level, message) VALUES (?, ?)", (level, message))
        # Keep only last 1000 logs
        cur.execute("DELETE FROM logs WHERE id NOT IN (SELECT id FROM logs ORDER BY timestamp DESC LIMIT 1000)")
        db.commit()

def get_logs(limit=100):
    with db_lock:
        cur = db.cursor()
        cur.execute("SELECT level, message, timestamp FROM logs ORDER BY timestamp DESC LIMIT ?", (limit,))
        return cur.fetchall()

def clear_logs():
    with db_lock:
        cur = db.cursor()
        cur.execute("DELETE FROM logs")
        db.commit()

def article_sent(url, title):
    with db_lock:
        cur = db.cursor()
        cur.execute("SELECT url FROM sent_articles WHERE url = ?", (url,))
        return cur.fetchone() is not None

def mark_article_sent(url, title):
    with db_lock:
        cur = db.cursor()
        cur.execute("INSERT OR REPLACE INTO sent_articles (url, title) VALUES (?, ?)", (url, title))
        db.commit()

def ban_user(user_id):
    with db_lock:
        cur = db.cursor()
        cur.execute("INSERT OR REPLACE INTO banned_users (user_id) VALUES (?)", (user_id,))
        db.commit()

def unban_user(user_id):
    with db_lock:
        cur = db.cursor()
        cur.execute("DELETE FROM banned_users WHERE user_id = ?", (user_id,))
        db.commit()

def is_banned(user_id):
    with db_lock:
        cur = db.cursor()
        cur.execute("SELECT user_id FROM banned_users WHERE user_id = ?", (user_id,))
        return cur.fetchone() is not None

# ---------------------------
# RSS Processing
# ---------------------------
async def check_rss_feeds():
    """Check all enabled RSS feeds for new articles"""
    if not get_setting("global_enabled", "true") == "true":
        push_log("INFO", "RSS checking disabled globally")
        return
    
    try:
        with db_lock:
            cur = db.cursor()
            cur.execute("SELECT url, name FROM sources WHERE enabled = 1")
            sources = cur.fetchall()
            
            cur.execute("SELECT chat_id FROM channels WHERE blocked = 0")
            channels = [row[0] for row in cur.fetchall()]
        
        if not sources:
            push_log("INFO", "No enabled sources found")
            return
            
        if not channels:
            push_log("INFO", "No active channels found")
            return
        
        push_log("INFO", f"Checking {len(sources)} sources for {len(channels)} channels")
        
        for url, name in sources:
            try:
                push_log("INFO", f"📡 Checking RSS: {name}")
                
                # Add headers to avoid bot detection
                headers = {
                    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'
                }
                response = requests.get(url, timeout=15, headers=headers)
                response.raise_for_status()
                
                feed = feedparser.parse(response.content)
                
                if not feed.entries:
                    push_log("WARN", f"No entries found in feed: {name}")
                    continue
                
                new_articles_count = 0
                for entry in feed.entries[:5]:  # Check last 5 entries
                    title = entry.get('title', 'عنوان غير محدد')
                    link = entry.get('link', '')
                    
                    if link and not article_sent(link, title):
                        # Clean title from HTML tags
                        import re
                        clean_title = re.sub('<.*?>', '', title)
                        
                        # Send to all channels
                        message_text = f"📰 <b>{html_escape(name)}</b>\n\n<b>{html_escape(clean_title)}</b>\n\n{link}"
                        
                        sent_success = 0
                        for chat_id in channels:
                            try:
                                if application and application.bot:
                                    await application.bot.send_message(
                                        chat_id=chat_id,
                                        text=message_text,
                                        parse_mode=ParseMode.HTML,
                                        disable_web_page_preview=False
                                    )
                                    sent_success += 1
                                await asyncio.sleep(1)  # Rate limiting
                            except Exception as e:
                                error_msg = str(e).lower()
                                if "chat not found" in error_msg or "forbidden" in error_msg:
                                    # Channel no longer accessible, mark as blocked
                                    set_channel_blocked(chat_id, True)
                                    push_log("WARN", f"Channel {chat_id} blocked due to access error")
                                else:
                                    push_log("ERROR", f"Failed to send to {chat_id}: {e}")
                        
                        if sent_success > 0:
                            mark_article_sent(link, clean_title)
                            push_log("INFO", f"✅ Sent article to {sent_success} channels: {clean_title[:50]}...")
                            new_articles_count += 1
                
                if new_articles_count > 0:
                    push_log("INFO", f"📰 {name}: {new_articles_count} new articles sent")
                else:
                    push_log("INFO", f"📰 {name}: No new articles")
                    
            except requests.exceptions.Timeout:
                push_log("ERROR", f"⏰ Timeout checking {name}")
            except requests.exceptions.ConnectionError:
                push_log("ERROR", f"🌐 Connection error checking {name}")
            except Exception as e:
                push_log("ERROR", f"❌ Error checking {name}: {e}")
                
    except Exception as e:
        push_log("ERROR", f"❌ Fatal error in RSS checker: {e}")
        import traceback
        push_log("ERROR", f"Traceback: {traceback.format_exc()}")

# ---------------------------
# Bot Commands
# ---------------------------
async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    
    if is_banned(user_id):
        return
    
    welcome_msg = """
🤖 مرحباً! أنا بوت توزيع الأخبار التلقائي

📰 أرسل الأخبار من مصادر RSS إلى القنوات تلقائياً
🔧 لوحة تحكم شاملة للإدارة
⚡ تفعيل تلقائي عند إضافة البوت للمجموعات

📋 الأوامر:
/admin - لوحة التحكم (للأدمن فقط)
/activate - تفعيل البوت في المجموعة
/تفعيل - تفعيل البوت في المجموعة

🔗 أضفني لمجموعتك أو قناتك وسأبدأ بإرسال الأخبار تلقائياً!
"""
    
    await update.message.reply_text(welcome_msg, parse_mode=ParseMode.HTML)

async def admin_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    
    if not is_admin(user_id):
        await update.message.reply_text("❌ ليس لديك صلاحية للوصول لوحة التحكم")
        return
    
    keyboard = build_main_panel()
    await update.message.reply_text("🔧 لوحة التحكم الرئيسية:", reply_markup=keyboard)

async def activate_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat = update.effective_chat
    user = update.effective_user
    
    if chat.type == "private":
        await update.message.reply_text("❌ هذا الأمر يعمل فقط في المجموعات والقنوات")
        return
    
    try:
        # Check if user is admin in the chat
        member = await context.bot.get_chat_member(chat.id, user.id)
        if member.status not in ['creator', 'administrator']:
            await update.message.reply_text("❌ يجب أن تكون أدمن في المجموعة لتفعيل البوت")
            return
        
        # Check if bot is admin
        bot_member = await context.bot.get_chat_member(chat.id, context.bot.id)
        if bot_member.status not in ['administrator']:
            await update.message.reply_text("❌ يجب إضافة البوت كأدمن مع صلاحية إرسال الرسائل")
            return
        
        # Add channel
        chat_title = chat.title or f"Chat {chat.id}"
        add_channel_db(chat.id, chat_title, user.id)
        
        await update.message.reply_text(
            f"✅ تم تفعيل البوت بنجاح!\n\n"
            f"📢 المجموعة: {chat_title}\n"
            f"🆔 المعرف: {chat.id}\n"
            f"📰 سيتم إرسال الأخبار تلقائياً من المصادر المفعلة"
        )
        
        # Notify owner
        await owner_notify(
            f"🆕 <b>تم تفعيل البوت في مجموعة جديدة!</b>\n\n"
            f"📢 <b>المجموعة:</b> {chat_title}\n"
            f"🆔 <b>المعرف:</b> <code>{chat.id}</code>\n"
            f"👤 <b>فعله:</b> {user.full_name} (@{user.username or 'بدون معرف'})"
        )
        
    except Exception as e:
        await update.message.reply_text(f"❌ خطأ في التفعيل: {e}")

async def تفعيل_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Arabic version of activate command"""
    await activate_command(update, context)

# ---------------------------
# Admin Panel Callbacks
# ---------------------------
async def panel_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    user_id = query.from_user.id
    
    if not is_admin(user_id):
        await query.answer("❌ ليس لديك صلاحية", show_alert=True)
        return
    
    await query.answer()
    data = query.data
    
    try:
        if data == "panel:main":
            keyboard = build_main_panel()
            await query.edit_message_text("🔧 لوحة التحكم الرئيسية:", reply_markup=keyboard)
            return
        
        elif data == "panel:sources":
            await render_sources_panel(query)
            return
        
        elif data == "panel:channels":
            await render_channels_panel(query)
            return
        
        elif data == "panel:admins":
            await render_admins_panel(query)
            return
        
        elif data == "panel:settings":
            await render_settings_panel(query)
            return
        
        elif data == "panel:maintenance":
            await render_maintenance_panel(query)
            return
        
        elif data == "panel:logs":
            await render_logs_panel(query)
            return
        
        elif data == "panel:close":
            await query.delete_message()
            return
        
        elif data == "noop":
            await query.answer()
            return
        
        # Sources actions
        elif data.startswith("src_toggle:"):
            url = decode_id(data.split(":",1)[1])
            with db_lock:
                cur = db.cursor()
                cur.execute("SELECT enabled FROM sources WHERE url = ?", (url,))
                r = cur.fetchone()
            if r:
                set_source_enabled(url, not bool(r[0]))
                await query.answer("تم التبديل")
                await render_sources_panel(query)
            else:
                await query.answer("المصدر غير موجود", show_alert=True)
            return
        
        elif data == "src_toggle_all":
            with db_lock:
                cur = db.cursor()
                cur.execute("SELECT url, enabled FROM sources")
                rows = cur.fetchall()
            any_enabled = any(r[1]==1 for r in rows)
            for r in rows:
                set_source_enabled(r[0], not any_enabled)
            await query.answer("تم تبديل حالة كل المصادر")
            await render_sources_panel(query)
            return
        
        elif data == "src_add":
            await query.edit_message_text("أرسل الرابط واسم المصدر مفصول بمسافة (مثال):\nhttps://site/rss.xml اسم الموقع")
            if context.user_data is not None:
                context.user_data['awaiting_add_source'] = True
            return
        
        # Channels actions
        elif data.startswith("ch_block:"):
            chat_id = int(decode_id(data.split(":",1)[1]))
            set_channel_blocked(chat_id, True)
            await query.answer("تم حظر القناة")
            await render_channels_panel(query)
            return
        
        elif data.startswith("ch_unblock:"):
            chat_id = int(decode_id(data.split(":",1)[1]))
            set_channel_blocked(chat_id, False)
            await query.answer("تم إلغاء حظر القناة")
            await render_channels_panel(query)
            return
        
        elif data.startswith("ch_remove:"):
            chat_id = int(decode_id(data.split(":",1)[1]))
            remove_channel_db(chat_id)
            await query.answer("تم حذف القناة")
            await render_channels_panel(query)
            return
        
        elif data == "ch_add":
            await query.edit_message_text("أرسل معرف القناة أو اسم المستخدم:\n(مثال: -1001234567890 أو @channelname)")
            if context.user_data is not None:
                context.user_data['awaiting_add_channel'] = True
            return
        
        elif data == "ch_block_all":
            channels = list_channels_db()
            for chat_id, _, _, _, _ in channels:
                set_channel_blocked(chat_id, True)
            await query.answer("تم حظر كل القنوات")
            await render_channels_panel(query)
            return
        
        # Admin actions
        elif data.startswith("adm_remove:"):
            admin_id = int(data.split(":",1)[1])
            if admin_id == OWNER_ID:
                await query.answer("لا يمكن حذف المالك", show_alert=True)
            else:
                remove_admin_db(admin_id)
                await query.answer("تم حذف الأدمن")
                await render_admins_panel(query)
            return
        
        elif data == "adm_add":
            await query.edit_message_text("أرسل معرف المستخدم والصلاحيات:\n(مثال: 123456789 all)")
            if context.user_data is not None:
                context.user_data['awaiting_add_admin'] = True
            return
        
        # Settings actions  
        elif data.startswith("setting_toggle:"):
            key = data.split(":",1)[1]
            current = get_setting(key, "false")
            new_value = "false" if current == "true" else "true"
            set_setting(key, new_value)
            await query.answer("تم تغيير الإعداد")
            await render_settings_panel(query)
            return
        
        # Maintenance actions
        elif data == "maint_clear_logs":
            clear_logs()
            await query.answer("تم مسح السجلات")
            return
        
        elif data == "maint_check_rss":
            await query.answer("جاري فحص RSS...")
            await check_rss_feeds()
            await query.answer("تم فحص RSS")
            return
    
    except Exception as e:
        push_log("ERROR", f"Panel callback error: {e}")
        await query.answer(f"خطأ: {e}", show_alert=True)

# Panel render functions
async def render_sources_panel(query):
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
    
    await query.edit_message_text("📰 المصادر:", reply_markup=InlineKeyboardMarkup(kb))

async def render_channels_panel(query):
    channels = list_channels_db()
    kb = []
    
    for chat_id, title, blocked, added_by, added_at in channels:
        status = "🚫" if blocked else "✅"
        label = f"{status} {title}"
        kb.append([InlineKeyboardButton(label, callback_data="noop")])
        
        # Action buttons
        actions = []
        if blocked:
            actions.append(InlineKeyboardButton("إلغاء حظر", callback_data=f"ch_unblock:{encode_id(str(chat_id))}"))
        else:
            actions.append(InlineKeyboardButton("حظر", callback_data=f"ch_block:{encode_id(str(chat_id))}"))
        actions.append(InlineKeyboardButton("حذف", callback_data=f"ch_remove:{encode_id(str(chat_id))}"))
        kb.append(actions)
    
    kb.append([InlineKeyboardButton("إضافة قناة", callback_data="ch_add")])
    kb.append([InlineKeyboardButton("حظر الكل", callback_data="ch_block_all")])
    kb.append([InlineKeyboardButton("عودة", callback_data="panel:main")])
    
    await query.edit_message_text("📢 القنوات:", reply_markup=InlineKeyboardMarkup(kb))

async def render_admins_panel(query):
    keyboard = build_admins_panel_buttons()
    await query.edit_message_text("👥 الأدمن:", reply_markup=keyboard)

async def render_settings_panel(query):
    settings = [
        ("global_enabled", "تفعيل البوت عالمياً"),
        ("auto_add_channels", "إضافة القنوات تلقائياً"),
        ("notify_owner", "إشعار المالك")
    ]
    
    kb = []
    for key, desc in settings:
        value = get_setting(key, "false")
        status = "✅" if value == "true" else "❌"
        kb.append([InlineKeyboardButton(f"{status} {desc}", callback_data=f"setting_toggle:{key}")])
    
    kb.append([InlineKeyboardButton("عودة", callback_data="panel:main")])
    
    await query.edit_message_text("⚙️ الإعدادات:", reply_markup=InlineKeyboardMarkup(kb))

async def render_maintenance_panel(query):
    kb = [
        [InlineKeyboardButton("مسح السجلات", callback_data="maint_clear_logs")],
        [InlineKeyboardButton("فحص RSS الآن", callback_data="maint_check_rss")],
        [InlineKeyboardButton("عودة", callback_data="panel:main")]
    ]
    
    await query.edit_message_text("🔧 أدوات الصيانة:", reply_markup=InlineKeyboardMarkup(kb))

async def render_logs_panel(query):
    logs = get_logs(10)
    log_text = "📋 السجلات الأخيرة:\n\n"
    
    for level, message, timestamp in logs:
        log_text += f"{timestamp} | {level} | {message}\n"
    
    if not logs:
        log_text += "لا توجد سجلات"
    
    kb = [[InlineKeyboardButton("عودة", callback_data="panel:main")]]
    
    await query.edit_message_text(log_text[:4000], reply_markup=InlineKeyboardMarkup(kb))

# ---------------------------
# Message Handler
# ---------------------------
async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    
    if is_banned(user_id):
        return
    
    if not is_admin(user_id):
        return
    
    if context.user_data and context.user_data.get('awaiting_add_source'):
        text = update.message.text.strip()
        parts = text.split(' ', 1)
        
        if len(parts) < 2:
            await update.message.reply_text("❌ أرسل الرابط والاسم مفصول بمسافة")
            return
        
        url, name = parts
        add_source_db(url, name)
        await update.message.reply_text(f"✅ تم إضافة المصدر: {name}")
        context.user_data.pop('awaiting_add_source', None)
        return

    if context.user_data and context.user_data.get('awaiting_add_channel'):
        text = update.message.text.strip()
        
        try:
            # Clean the input - remove @ if present for usernames
            channel_input = text.replace('@', '') if text.startswith('@') else text
            
            # Try to get chat info
            chat = await context.bot.get_chat(channel_input)
            
            # Check if bot is admin in the channel
            try:
                bot_member = await context.bot.get_chat_member(chat.id, context.bot.id)
                if bot_member.status not in ['administrator', 'creator']:
                    await update.message.reply_text(
                        f"⚠️ تحذير: البوت ليس أدمن في القناة {chat.title or chat.id}\n"
                        f"تم إضافة القناة لكن قد لا يتمكن من إرسال الرسائل.\n"
                        f"يرجى إضافة البوت كأدمن مع صلاحية إرسال الرسائل."
                    )
            except Exception:
                # Ignore admin check errors, proceed with adding
                pass
            
            add_channel_db(chat.id, chat.title or f"Chat {chat.id}", user_id)
            await update.message.reply_text(
                f"✅ تم إضافة القناة بنجاح!\n"
                f"📢 الاسم: {chat.title or 'غير محدد'}\n"
                f"🆔 المعرف: {chat.id}\n"
                f"📝 النوع: {chat.type}"
            )
            
        except Exception as e:
            error_msg = str(e).lower()
            if "chat not found" in error_msg:
                await update.message.reply_text(
                    f"❌ لم يتم العثور على القناة!\n\n"
                    f"💡 تأكد من:\n"
                    f"• المعرف صحيح (مثال: -1001234567890)\n"
                    f"• اسم المستخدم صحيح (مثال: @channelusername)\n"
                    f"• القناة موجودة وعامة أو البوت عضو فيها\n"
                    f"• إضافة البوت للقناة أولاً كأدمن\n\n"
                    f"🔍 المُدخل: {text}"
                )
            elif "forbidden" in error_msg:
                await update.message.reply_text(
                    f"❌ لا يمكن الوصول للقناة!\n\n"
                    f"السبب: القناة خاصة أو البوت محظور منها\n"
                    f"الحل: تأكد من إضافة البوت للقناة كأدمن أولاً"
                )
            else:
                await update.message.reply_text(
                    f"❌ خطأ في إضافة القناة: {e}\n\n"
                    f"💡 تأكد من إضافة البوت للقناة كأدمن مع صلاحيات الإرسال"
                )
        
        context.user_data.pop('awaiting_add_channel', None)
        return

    if context.user_data and context.user_data.get('awaiting_add_admin'):
        text = update.message.text.strip()
        parts = text.split(' ', 1)
        
        try:
            admin_user_id = int(parts[0])
            add_admin_db(admin_user_id, parts[1] if len(parts) > 1 else None)
            await update.message.reply_text(f"✅ تم إضافة الأدمن: {admin_user_id}")
        except ValueError:
            await update.message.reply_text("❌ أرسل معرف المستخدم رقم صحيح")
        
        context.user_data.pop('awaiting_add_admin', None)
        return

# ---------------------------
# Chat member handler (for auto-add feature)
# ---------------------------
async def handle_my_chat_member(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle bot being added/removed from chats for auto-activation"""
    if not update.my_chat_member or not update.effective_chat:
        return
    
    chat = update.effective_chat
    my_chat_member = update.my_chat_member
    old_member = my_chat_member.old_chat_member
    new_member = my_chat_member.new_chat_member
    
    if not new_member or not new_member.user:
        return
    
    try:
        # Check if bot was added to a group/channel
        if (new_member.status in ["member", "administrator"] and 
            old_member.status in ["left", "kicked"] and 
            get_setting("auto_add_channels", "true") == "true"):
            
            if chat.type in ["group", "supergroup", "channel"]:
                chat_title = chat.title or f"Chat {chat.id}"
                added_by_user_id = my_chat_member.from_user.id if my_chat_member.from_user else 0
                
                # Add channel to database
                add_channel_db(chat.id, chat_title, added_by_user_id)
                
                # Send welcome message to the chat
                welcome_msg = (
                    f"👋 مرحباً! أنا بوت الأخبار التلقائي\n\n"
                    f"✅ تم تفعيل البوت في: {chat_title}\n"
                    f"📰 سأرسل الأخبار من المصادر العربية الموثوقة تلقائياً\n\n"
                    f"🔧 للتحكم في البوت، اتصل بالأدمن أو استخدم الأوامر المتاحة"
                )
                
                try:
                    if application and application.bot:
                        await application.bot.send_message(
                            chat_id=chat.id,
                            text=welcome_msg,
                            parse_mode=ParseMode.HTML
                        )
                except Exception as e:
                    # If can't send message, still log the addition
                    push_log("WARN", f"Could not send welcome message to {chat.id}: {e}")
                
                # Notify owner
                await owner_notify(
                    f"🆕 <b>تم إضافة البوت تلقائياً!</b>\n\n"
                    f"📢 <b>القناة:</b> {chat_title}\n"
                    f"🆔 <b>المعرف:</b> <code>{chat.id}</code>\n"
                    f"📝 <b>النوع:</b> {chat.type}\n"
                    f"👤 <b>أضافه:</b> {my_chat_member.from_user.full_name if my_chat_member.from_user else 'غير معروف'}"
                )
                
                push_log("INFO", f"✅ Bot auto-added to {chat_title} ({chat.id})")
        
        elif new_member.status in ["left", "kicked"]:
            # Bot was removed
            chat_title = chat.title or f"Chat {chat.id}"
            remove_channel_db(chat.id)
            
            await owner_notify(
                f"❌ <b>تم إزالة البوت من القناة</b>\n\n"
                f"📢 <b>القناة:</b> {chat_title}\n"
                f"🆔 <b>المعرف:</b> <code>{chat.id}</code>\n"
                f"👤 <b>أزاله:</b> {my_chat_member.from_user.full_name if my_chat_member.from_user else 'غير معروف'}"
            )
            
            push_log("INFO", f"❌ Bot removed from {chat_title} ({chat.id})")
            
    except Exception as e:
        push_log("ERROR", f"Error in chat member handler: {e}")
        import traceback
        push_log("ERROR", f"Traceback: {traceback.format_exc()}")

# ---------------------------
# Helper functions
# ---------------------------
async def owner_notify(text):
    if get_setting("notify_owner", "true") == "true":
        try:
            if application and application.bot:
                await application.bot.send_message(chat_id=OWNER_ID, text=text, parse_mode=ParseMode.HTML)
        except Exception as e:
            push_log("ERROR", f"Owner notify failed: {e}")

# Inline admin panel (main)
# ---------------------------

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
# Railway Signal Handlers for Graceful Shutdown
# ---------------------------
shutdown_event = threading.Event()

def signal_handler(signum, frame):
    global scheduler, application
    print(f"\n🔄 Received signal {signum}, shutting down gracefully...")
    shutdown_event.set()
    
    if scheduler and scheduler.running:
        scheduler.shutdown()
        print("✅ Scheduler stopped")
    
    if application and application.running:
        print("✅ Bot stopped")
    
    sys.exit(0)

# Register signal handlers for Railway
signal.signal(signal.SIGTERM, signal_handler)
signal.signal(signal.SIGINT, signal_handler)

# ---------------------------
# Main Application
# ---------------------------
application = None

def main():
    global application
    
    print("🚀 Starting News Forwarder Bot...")
    
    # Validate bot token
    if not BOT_TOKEN:
        print("⚠️  CRITICAL ERROR: BOT_TOKEN not found!")
        print("\nFor Railway deployment:")
        print("1. Go to your Railway project dashboard")
        print("2. Click on 'Variables' tab")
        print("3. Add BOT_TOKEN with your bot token from @BotFather")
        print("4. Add OWNER_ID with your Telegram user ID")
        print("5. Redeploy the service")
        print("\nFor local testing:")
        print("1. Create a .env file with your bot token")
        print("2. Set BOT_TOKEN=your_bot_token_here")
        return
    
    # Validate token format
    if not (':' in BOT_TOKEN and len(BOT_TOKEN) > 30):
        print(f"⚠️  INVALID BOT_TOKEN format: {BOT_TOKEN[:10]}...")
        print("Bot token should be in format: 1234567890:ABCDEFGHIJKLMNOPQRSTUVWXYZ")
        return
    
    print(f"✅ Bot token validated: {BOT_TOKEN[:10]}...{BOT_TOKEN[-10:]}")
    print(f"✅ Owner ID: {OWNER_ID}")
    print(f"✅ Database: {DB_PATH}")
    print(f"✅ Check interval: {CHECK_INTERVAL_SECONDS} seconds")

    # Initialize application with error handling
    try:
        application = Application.builder().token(BOT_TOKEN).build()
        print("✅ Telegram application initialized")
    except Exception as e:
        print(f"⚠️  Failed to initialize Telegram application: {e}")
        push_log("ERROR", f"Failed to initialize application: {e}")
        return

    # Add handlers
    application.add_handler(CommandHandler("start", start_command))
    application.add_handler(CommandHandler("admin", admin_command))
    application.add_handler(CommandHandler("activate", activate_command))
    # NOTE: python-telegram-bot CommandHandler does not accept non-ASCII command names.
    # Instead of registering CommandHandler("تفعيل", ...), we register a MessageHandler
    # that listens for either the plain Arabic word "تفعيل" or the slash-command "/تفعيل".
    application.add_handler(MessageHandler(filters.Regex(r'^(?:/تفعيل|تفعيل)$'), تفعيل_command))
    
    application.add_handler(CallbackQueryHandler(panel_callback))
    application.add_handler(ChatMemberHandler(handle_my_chat_member, ChatMemberHandler.MY_CHAT_MEMBER))
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))

    # Initialize database and start scheduler
    try:
        init_db()
        print("✅ Database initialized")
        start_scheduler()
        print("✅ Scheduler started")
    except Exception as e:
        print(f"⚠️  Failed to start scheduler: {e}")
        push_log("ERROR", f"Failed to start scheduler: {e}")
        return

    push_log("INFO", "🚀 Bot started successfully")
    print("🚀 Bot started successfully - Listening for messages...")
    
    # Start the bot with error handling
    try:
        # Use synchronous run_polling for python-telegram-bot v21.3
        print("📈 Starting polling...")
        application.run_polling(
            poll_interval=1.0,
            timeout=30,
            read_timeout=30,
            write_timeout=30,
            connect_timeout=30
        )
    except Exception as e:
        print(f"⚠️  Bot polling failed: {e}")
        push_log("ERROR", f"Bot polling failed: {e}")
        raise

if __name__ == "__main__":
    try:
        # For Railway: Print startup info
        if RAILWAY_ENVIRONMENT:
            print("🚂 Railway Environment Detected")
            print(f"📝 Environment variables loaded:")
            print(f"   - BOT_TOKEN: {'✅ Set' if BOT_TOKEN else '❌ Missing'}")
            print(f"   - OWNER_ID: {OWNER_ID}")
            print(f"   - DB_PATH: {DB_PATH}")
            print(f"   - LOG_FILE: {LOG_FILE}")
            
        # Run main function (synchronous for PTB v21.3)
        main()
        
    except KeyboardInterrupt:
        push_log("INFO", "Bot stopped by user (Ctrl+C)")
        print("\n🛑 Bot stopped by user")
        
    except Exception as e:
        # Enhanced error reporting for Railway
        import traceback
        error_details = traceback.format_exc()
        
        push_log("ERROR", f"Bot crashed: {e}")
        push_log("ERROR", f"Full traceback: {error_details}")
        
        print(f"\n💥 CRITICAL ERROR: Bot crashed!")
        print(f"📝 Error: {e}")
        print(f"📋 Full details:\n{error_details}")
        
        if RAILWAY_ENVIRONMENT:
            print("\n🚂 Railway Debugging Tips:")
            print("1. Check that BOT_TOKEN is set in Railway Variables")
            print("2. Verify your bot token is valid with @BotFather")
            print("3. Ensure OWNER_ID is your correct Telegram user ID")
            print("4. Check Railway logs for more details")
        
        # Don't raise in production to prevent restart loops
        if not RAILWAY_ENVIRONMENT:
            raise
        else:
            print("🔄 Exiting gracefully to prevent restart loop...")
            sys.exit(1)
