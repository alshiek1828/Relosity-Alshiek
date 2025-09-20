#!/usr/bin/env python3
# Iraqi News Bot - Optimized for Speed and Performance (Fixed)
# بوت الأخبار العراقية المحسن للسرعة والأداء - نسخة مصححة مع fallback للـ JobQueue

import os
import sys
import json
import sqlite3
import logging
import asyncio
import requests
import feedparser
from datetime import datetime, timedelta
from hashlib import md5
import threading
import time
from collections import defaultdict, deque
import re

# Telegram imports
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import Application, CommandHandler, CallbackQueryHandler, ContextTypes, ChatMemberHandler, MessageHandler, filters
from telegram.constants import ParseMode
import telegram.error

from dotenv import load_dotenv

# Load environment variables
load_dotenv()

# Configuration
BOT_TOKEN = os.getenv("BOT_TOKEN")
OWNER_ID = int(os.getenv("OWNER_ID", "7124431342"))
DB_PATH = os.getenv("DB_PATH", "iraqi_news_bot.db")
CHECK_INTERVAL = int(os.getenv("CHECK_INTERVAL", "3"))  # Very fast checking - default 3 seconds
MAX_ARTICLES_PER_CYCLE = int(os.getenv("MAX_ARTICLES_PER_CYCLE", "5"))  # More articles per cycle

if not BOT_TOKEN:
    print("ERROR: BOT_TOKEN not found!")
    sys.exit(1)

# Iraqi News Sources - Comprehensive list
IRAQI_NEWS_SOURCES = [
    {"url": "https://www.alsumaria.tv/rss.xml", "name": "السومرية نيوز", "type": "rss"},
    {"url": "https://www.iraqinews.com/feed/", "name": "عراق نيوز", "type": "rss"},
    {"url": "https://rudaw.net/arabic/rss", "name": "رووداو", "type": "rss"},
    {"url": "https://www.alsabaah.iq/rss.xml", "name": "صحيفة الصباح", "type": "rss"},
    {"url": "https://www.shafaq.com/ar/rss.xml", "name": "شفق نيوز", "type": "rss"},
    {"url": "https://www.basnews.com/ar/rss.xml", "name": "باس نيوز", "type": "rss"},
    {"url": "https://www.dijlah.tv/rss", "name": "قناة دجلة", "type": "rss"},
    {"url": "https://www.baghdadtoday.news/rss.xml", "name": "بغداد اليوم", "type": "rss"},
    {"url": "https://www.almirbad.com/rss", "name": "المربد", "type": "rss"},
    {"url": "https://www.almadapress.com/rss", "name": "المدى", "type": "rss"},
    {"url": "https://pmo.iq/rss", "name": "رئاسة الوزراء العراقية", "type": "rss"},
    {"url": "https://presidency.iq/rss", "name": "رئاسة الجمهورية", "type": "rss"},
    {"url": "https://www.kurdistan24.net/ar/rss", "name": "كردستان 24", "type": "rss"},
    {"url": "https://www.pukmedia.com/AR/rss", "name": "PUK Media", "type": "rss"},
    {"url": "https://www.nrttv.com/Ar/rss.aspx", "name": "NRT Arabic", "type": "rss"},
    {"url": "https://www.almaalomah.com/rss", "name": "وكالة المعلومة", "type": "rss"},
    {"url": "https://elaph.com/rss/iraq.xml", "name": "إيلاف - العراق", "type": "rss"},
    {"url": "https://newsapi.org/v2/top-headlines?country=iq&apiKey=", "name": "أخبار العراق API", "type": "api"},
]

# Global variables
db = None
db_lock = threading.RLock()
application = None
article_cache = deque(maxlen=10000)  # Cache for fast dedup
source_cache = defaultdict(lambda: {"last_check": 0, "interval": CHECK_INTERVAL})

# Logging setup
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s"
)
logger = logging.getLogger(__name__)

def log(level, message):
    """Enhanced logging with timestamp"""
    timestamp = datetime.now().strftime("%H:%M:%S")
    print(f"[{timestamp}] {level}: {message}")
    if db:
        try:
            with db_lock:
                cur = db.cursor()
                cur.execute("INSERT INTO logs (level, message) VALUES (?, ?)", (level, message))
                cur.execute("DELETE FROM logs WHERE id NOT IN (SELECT id FROM logs ORDER BY timestamp DESC LIMIT 500)")
                db.commit()
        except Exception:
            pass

def init_db():
    """Initialize optimized database for Iraqi news"""
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA cache_size=10000")
    conn.execute("PRAGMA temp_store=MEMORY")
    
    # Streamlined tables for speed
    tables = [
        """CREATE TABLE IF NOT EXISTS channels (
            chat_id INTEGER PRIMARY KEY,
            title TEXT NOT NULL,
            active INTEGER DEFAULT 1,
            added_at TEXT DEFAULT (datetime('now'))
        )""",
        
        """CREATE TABLE IF NOT EXISTS sources (
            url TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            enabled INTEGER DEFAULT 1,
            last_check TEXT DEFAULT (datetime('now')),
            check_count INTEGER DEFAULT 0
        )""",
        
        """CREATE TABLE IF NOT EXISTS sent_articles (
            chat_id INTEGER,
            url_hash TEXT,
            title TEXT,
            sent_at TEXT DEFAULT (datetime('now')),
            PRIMARY KEY (chat_id, url_hash)
        )""",
        
        """CREATE TABLE IF NOT EXISTS admins (
            user_id INTEGER PRIMARY KEY,
            username TEXT,
            added_at TEXT DEFAULT (datetime('now'))
        )""",
        
        """CREATE TABLE IF NOT EXISTS logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            level TEXT,
            message TEXT,
            timestamp TEXT DEFAULT (datetime('now'))
        )""",
        
        """CREATE TABLE IF NOT EXISTS settings (
            key TEXT PRIMARY KEY,
            value TEXT
        )"""
    ]
    
    for table_sql in tables:
        conn.execute(table_sql)
    
    # Add owner as admin
    conn.execute("INSERT OR IGNORE INTO admins (user_id, username) VALUES (?, 'Owner')", (OWNER_ID,))
    
    # Add Iraqi sources
    for source in IRAQI_NEWS_SOURCES:
        conn.execute("INSERT OR IGNORE INTO sources (url, name, enabled) VALUES (?, ?, 1)", 
                    (source["url"], source["name"]))
    
    # Default settings for high performance
    settings = [
        ('global_enabled', 'true'),
        ('max_articles_per_source', str(MAX_ARTICLES_PER_CYCLE)),
        ('check_interval', str(CHECK_INTERVAL)),
        ('require_approval', 'false'),
        ('filter_iraqi_only', 'true')
    ]
    
    for key, value in settings:
        conn.execute("INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)", (key, value))
    
    conn.commit()
    return conn

def is_iraqi_content(title, description=""):
    """Check if content is related to Iraq using keywords"""
    iraqi_keywords = [
        'عراق', 'العراق', 'بغداد', 'البصرة', 'الموصل', 'أربيل', 'كركوك', 'النجف', 'كربلاء',
        'الأنبار', 'ديالى', 'بابل', 'واسط', 'ميسان', 'ذي قار', 'المثنى', 'القادسية',
        'صلاح الدين', 'نينوى', 'كردستان', 'السليمانية', 'دهوك',
        'عراقي', 'عراقية', 'العراقي', 'العراقية',
        'حكومة عراقية', 'البرلمان العراقي', 'الحكومة العراقية',
        'حشد شعبي', 'داعش', 'الحشد الشعبي'
    ]
    
    content = f"{title} {description}".lower()
    return any(keyword in content for keyword in iraqi_keywords)

def generate_hash(url):
    """Generate hash for URL deduplication"""
    clean_url = url.split('?')[0].split('#')[0].lower().strip('/')
    return md5(clean_url.encode()).hexdigest()[:12]

def is_duplicate(chat_id, url):
    """Fast duplicate checking using cache and database"""
    url_hash = generate_hash(url)
    cache_key = f"{chat_id}:{url_hash}"
    if cache_key in article_cache:
        return True
    try:
        with db_lock:
            cur = db.cursor()
            cur.execute("SELECT 1 FROM sent_articles WHERE chat_id = ? AND url_hash = ?", 
                       (chat_id, url_hash))
            if cur.fetchone():
                article_cache.append(cache_key)
                return True
    except Exception:
        pass
    return False

def mark_as_sent(chat_id, url, title):
    """Mark article as sent"""
    url_hash = generate_hash(url)
    cache_key = f"{chat_id}:{url_hash}"
    article_cache.append(cache_key)
    try:
        with db_lock:
            cur = db.cursor()
            cur.execute("INSERT OR REPLACE INTO sent_articles (chat_id, url_hash, title) VALUES (?, ?, ?)", 
                       (chat_id, url_hash, title[:200]))
            db.commit()
    except Exception as e:
        log("ERROR", f"Failed to mark article as sent: {e}")

async def send_message_safe(bot, chat_id, text, photo=None):
    """Safe message sending with rate limiting"""
    try:
        if photo:
            await bot.send_photo(chat_id=chat_id, photo=photo, caption=text[:1000], parse_mode=ParseMode.HTML)
        else:
            await bot.send_message(chat_id=chat_id, text=text[:4000], parse_mode=ParseMode.HTML, 
                                 disable_web_page_preview=False)
        return True
    except telegram.error.RetryAfter as e:
        log("WARN", f"Rate limit hit, waiting {e.retry_after}s")
        await asyncio.sleep(e.retry_after + 1)
        return False
    except telegram.error.Forbidden:
        log("WARN", f"Bot blocked in chat {chat_id}")
        # mark channel inactive
        try:
            with db_lock:
                cur = db.cursor()
                cur.execute("UPDATE channels SET active = 0 WHERE chat_id = ?", (chat_id,))
                db.commit()
        except: pass
        return False
    except Exception as e:
        log("ERROR", f"Send failed to {chat_id}: {e}")
        return False

async def fetch_rss_feed(url, name):
    """Fetch RSS feed with timeout and error handling"""
    try:
        response = await asyncio.to_thread(
            requests.get, url, timeout=8, 
            headers={'User-Agent': 'Mozilla/5.0 Iraqi News Bot'}
        )
        response.raise_for_status()
        feed = await asyncio.to_thread(feedparser.parse, response.content)
        log("INFO", f"✅ {name}: Found {len(feed.entries)} entries")
        return feed.entries
    except asyncio.TimeoutError:
        log("ERROR", f"⏰ Timeout: {name}")
        return []
    except Exception as e:
        log("ERROR", f"❌ Error fetching {name}: {e}")
        return []

async def process_news_article(entry, source_name, chat_id, bot):
    """Process and send individual news article"""
    try:
        title = entry.get('title', '').strip()
        link = entry.get('link', '').strip()
        description = entry.get('summary', '').strip() if entry.get('summary') else entry.get('description','').strip()
        if not title or not link:
            return False
        title = re.sub(r'<[^>]+>', '', title)
        description = re.sub(r'<[^>]+>', '', description)
        if get_setting("filter_iraqi_only", "true") == "true":
            if not is_iraqi_content(title, description):
                return False
        if is_duplicate(chat_id, link):
            return False
        image_url = None
        try:
            if hasattr(entry, 'media_thumbnail') and entry.media_thumbnail:
                image_url = entry.media_thumbnail[0].get('url')
            elif hasattr(entry, 'enclosures') and entry.enclosures:
                for enc in entry.enclosures:
                    if enc.get('type', '').startswith('image'):
                        image_url = enc.get('href'); break
        except:
            pass
        message = f"<b>{title}</b>"
        if description and len(description) > 20:
            message += f"\n\n{description[:200]}..."
        message += f"\n\n🔗 <a href='{link}'>اقرأ المزيد</a>\n📰 المصدر: {source_name}"
        success = await send_message_safe(bot, chat_id, message, image_url)
        if success:
            mark_as_sent(chat_id, link, title)
            log("INFO", f"📤 Sent: {title[:50]}... to {chat_id}")
            return True
        return False
    except Exception as e:
        log("ERROR", f"Failed to process article: {e}")
        return False

def get_setting(key, default=""):
    try:
        with db_lock:
            cur = db.cursor()
            cur.execute("SELECT value FROM settings WHERE key=?", (key,))
            r = cur.fetchone()
            return r[0] if r else default
    except Exception:
        return default

async def check_iraqi_news():
    """Main news checking function - optimized for speed"""
    global application, db
    if not db or not application:
        return
    try:
        with db_lock:
            cur = db.cursor()
            cur.execute("SELECT chat_id, title FROM channels WHERE active = 1")
            channels = cur.fetchall()
            cur.execute("SELECT url, name FROM sources WHERE enabled = 1")
            sources = cur.fetchall()
        if not channels:
            log("INFO", "No active channels")
            return
        if not sources:
            log("INFO", "No enabled sources")
            return
        log("INFO", f"🚀 Fast check: {len(sources)} sources, {len(channels)} channels")
        total_sent = 0
        bot = application.bot
        tasks = []
        src_list = []
        for url, name in sources:
            now = time.time()
            if now - source_cache[url]["last_check"] < source_cache[url]["interval"]:
                continue
            source_cache[url]["last_check"] = now
            src_list.append((url, name))
            tasks.append(fetch_rss_feed(url, name))
        if not tasks:
            return
        results = await asyncio.gather(*tasks, return_exceptions=True)
        for i, entries in enumerate(results):
            url, source_name = src_list[i]
            if isinstance(entries, Exception) or not entries:
                continue
            limit = int(get_setting("max_articles_per_source", str(MAX_ARTICLES_PER_CYCLE)))
            for entry in entries[:limit]:
                for chat_id, channel_title in channels:
                    try:
                        success = await process_news_article(entry, source_name, chat_id, bot)
                        if success:
                            total_sent += 1
                            await asyncio.sleep(0.08)
                    except Exception as e:
                        log("ERROR", f"Failed to send to {chat_id}: {e}")
                        continue
        if total_sent > 0:
            log("INFO", f"🎉 Sent {total_sent} Iraqi news articles")
        # adjust intervals (kept simple here)
        for url, name in sources:
            source_cache[url]["interval"] = CHECK_INTERVAL
    except Exception as e:
        log("ERROR", f"Fatal error in news checking: {e}")

# ----- Scheduling helper with fallback -----
def schedule_jobs(app):
    try:
        interval = int(get_setting("check_interval", str(CHECK_INTERVAL)))
        if getattr(app, "job_queue", None):
            # cancel old jobs with same name
            try:
                for job in app.job_queue.get_jobs_by_name("iraqi_news_checker"):
                    job.schedule_removal()
                app.job_queue.run_repeating(lambda ctx: asyncio.create_task(check_iraqi_news()),
                                           interval=interval, first=5, name="iraqi_news_checker")
                log("INFO", f"Scheduled RSS checker every {interval}s via JobQueue")
                return
            except Exception as e:
                log("WARN", f"JobQueue scheduling failed: {e}")
        # fallback: background thread with its own asyncio loop
        log("WARN", "JobQueue not available — starting internal background loop for RSS checks")
        def _bg_thread(interval_seconds):
            try:
                loop = asyncio.new_event_loop()
                asyncio.set_event_loop(loop)
                async def _runner():
                    await asyncio.sleep(5)
                    while True:
                        try:
                            await check_iraqi_news()
                        except Exception as e:
                            log("ERROR", f"bg rss loop error: {e}")
                        await asyncio.sleep(interval_seconds)
                loop.run_until_complete(_runner())
            except Exception as e:
                log("ERROR", f"Background thread failed: {e}")
        t = threading.Thread(target=_bg_thread, args=(interval,), daemon=True)
        t.start()
        log("INFO", f"Started internal bg thread for RSS check every {interval}s")
    except Exception as e:
        log("WARN", f"Job scheduling failed completely: {e}")

# Bot Commands
async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    welcome_msg = """
🇮🇶 مرحباً! أنا بوت الأخبار العراقية

📰 أرسل آخر الأخبار العراقية مباشرة من مصادر موثوقة
⚡ تحديث سريع كل few seconds (قابل للضبط)
🎯 أخبار عراقية فقط - مفلترة ومختارة بعناية

🔧 للإدارة: /admin
📊 الإحصائيات: /stats

🔗 أضفني لقناتك أو مجموعتك وسأبدأ النشر فوراً!
"""
    await update.message.reply_text(welcome_msg)

async def admin_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id != OWNER_ID:
        await update.message.reply_text("❌ ليس لديك صلاحية")
        return
    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton("📊 الإحصائيات", callback_data="admin:stats"),
         InlineKeyboardButton("📢 القنوات", callback_data="admin:channels")],
        [InlineKeyboardButton("📡 المصادر", callback_data="admin:sources"),
         InlineKeyboardButton("⚙️ الإعدادات", callback_data="admin:settings")],
        [InlineKeyboardButton("🔧 صيانة", callback_data="admin:maintenance")]
    ])
    await update.message.reply_text("🔧 لوحة التحكم:", reply_markup=keyboard)

async def stats_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        with db_lock:
            cur = db.cursor()
            cur.execute("SELECT COUNT(*) FROM channels WHERE active = 1")
            active_channels = cur.fetchone()[0]
            cur.execute("SELECT COUNT(*) FROM sources WHERE enabled = 1")
            enabled_sources = cur.fetchone()[0]
            cur.execute("SELECT COUNT(*) FROM sent_articles WHERE sent_at > datetime('now', '-1 day')")
            articles_24h = cur.fetchone()[0]
            cur.execute("SELECT COUNT(*) FROM sent_articles WHERE sent_at > datetime('now', '-1 hour')")
            articles_1h = cur.fetchone()[0]
        stats_msg = (f"📊 إحصائيات بوت الأخبار العراقية\n\n"
                     f"📢 القنوات النشطة: {active_channels}\n"
                     f"📡 المصادر المفعلة: {enabled_sources}\n"
                     f"⚡ فترة التحديث: {CHECK_INTERVAL} ثانية\n\n"
                     f"📈 آخر ساعة: {articles_1h} خبر\n"
                     f"📈 آخر 24 ساعة: {articles_24h} خبر\n"
                     f"⏰ آخر تحديث: {datetime.now().strftime('%H:%M:%S')}")
        await update.message.reply_text(stats_msg)
    except Exception as e:
        await update.message.reply_text(f"❌ خطأ في جلب الإحصائيات: {e}")

# Chat member handler for auto-joining
async def chat_member_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        result = update.my_chat_member
        if not result:
            return
        chat = result.chat
        new_status = result.new_chat_member.status
        old_status = result.old_chat_member.status
        if new_status in ['administrator', 'member'] and old_status in ['left', 'kicked']:
            log("INFO", f"Bot added to: {chat.title} ({chat.id})")
            try:
                with db_lock:
                    cur = db.cursor()
                    cur.execute("INSERT OR REPLACE INTO channels (chat_id, title, active) VALUES (?, ?, 1)", 
                               (chat.id, chat.title or f"Chat {chat.id}"))
                    db.commit()
                await context.bot.send_message(
                    chat_id=chat.id,
                    text="🇮🇶 مرحباً! تم تفعيل بوت الأخبار العراقية بنجاح!\n\n⚡ سيتم إرسال الأخبار حسب الإعدادات."
                )
                log("INFO", f"✅ Channel activated: {chat.title}")
            except Exception as e:
                log("ERROR", f"Failed to activate channel: {e}")
        elif new_status in ['left', 'kicked'] and old_status in ['administrator', 'member']:
            log("INFO", f"Bot removed from: {chat.title} ({chat.id})")
            with db_lock:
                cur = db.cursor()
                cur.execute("UPDATE channels SET active = 0 WHERE chat_id = ?", (chat.id,))
                db.commit()
    except Exception as e:
        log("ERROR", f"Chat member handler error: {e}")

async def admin_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    if query.from_user.id != OWNER_ID:
        await query.answer("❌ ليس لديك صلاحية")
        return
    await query.answer()
    try:
        if query.data == "admin:stats":
            with db_lock:
                cur = db.cursor()
                cur.execute("SELECT COUNT(*) FROM channels WHERE active = 1")
                channels = cur.fetchone()[0]
                cur.execute("SELECT COUNT(*) FROM sources WHERE enabled = 1")
                sources = cur.fetchone()[0]
                cur.execute("SELECT COUNT(*) FROM sent_articles WHERE sent_at > datetime('now', '-1 hour')")
                recent = cur.fetchone()[0]
            text = (f"📊 الإحصائيات المفصلة\n\n📢 القنوات النشطة: {channels}\n"
                    f"📡 المصادر: {sources}\n📈 أخبار آخر ساعة: {recent}\n⚡ السرعة: كل {CHECK_INTERVAL} ثانية")
            back_btn = InlineKeyboardMarkup([[InlineKeyboardButton("🔙 رجوع", callback_data="admin:back")]])
            await query.edit_message_text(text, reply_markup=back_btn)
        elif query.data == "admin:channels":
            with db_lock:
                cur = db.cursor()
                cur.execute("SELECT chat_id, title, active FROM channels ORDER BY active DESC LIMIT 10")
                channels = cur.fetchall()
            text = "📢 القنوات المسجلة:\n\n"
            for chat_id, title, active in channels:
                status = "🟢" if active else "🔴"
                text += f"{status} {title}\n   ID: {chat_id}\n\n"
            back_btn = InlineKeyboardMarkup([[InlineKeyboardButton("🔙 رجوع", callback_data="admin:back")]])
            await query.edit_message_text(text, reply_markup=back_btn)
        elif query.data == "admin:sources":
            with db_lock:
                cur = db.cursor()
                cur.execute("SELECT name, enabled FROM sources LIMIT 10")
                sources = cur.fetchall()
            text = "📡 المصادر العراقية:\n\n"
            for name, enabled in sources:
                status = "🟢" if enabled else "🔴"
                text += f"{status} {name}\n"
            back_btn = InlineKeyboardMarkup([[InlineKeyboardButton("🔙 رجوع", callback_data="admin:back")]])
            await query.edit_message_text(text, reply_markup=back_btn)
        elif query.data == "admin:settings":
            text = (f"⚙️ الإعدادات الحالية:\n\n⚡ فترة التحديث: {CHECK_INTERVAL} ثانية\n"
                    f"📰 المقالات لكل دورة: {MAX_ARTICLES_PER_CYCLE}\n🇮🇶 الفلترة: أخبار عراقية فقط\n🚀 الموافقة التلقائية: مفعلة")
            back_btn = InlineKeyboardMarkup([[InlineKeyboardButton("🔙 رجوع", callback_data="admin:back")]])
            await query.edit_message_text(text, reply_markup=back_btn)
        elif query.data == "admin:maintenance":
            with db_lock:
                cur = db.cursor()
                cur.execute("DELETE FROM sent_articles WHERE sent_at < datetime('now', '-7 days')")
                cur.execute("DELETE FROM logs WHERE timestamp < datetime('now', '-1 day')")
                db.commit()
            text = ("🔧 تم تنظيف قاعدة البيانات بنجاح!\n\n✅ حذف المقالات القديمة (أكثر من 7 أيام)\n"
                    "✅ حذف السجلات القديمة (أكثر من يوم)\n✅ تحسين الأداء")
            back_btn = InlineKeyboardMarkup([[InlineKeyboardButton("🔙 رجوع", callback_data="admin:back")]])
            await query.edit_message_text(text, reply_markup=back_btn)
        elif query.data == "admin:back":
            keyboard = InlineKeyboardMarkup([
                [InlineKeyboardButton("📊 الإحصائيات", callback_data="admin:stats"),
                 InlineKeyboardButton("📢 القنوات", callback_data="admin:channels")],
                [InlineKeyboardButton("📡 المصادر", callback_data="admin:sources"),
                 InlineKeyboardButton("⚙️ الإعدادات", callback_data="admin:settings")],
                [InlineKeyboardButton("🔧 صيانة", callback_data="admin:maintenance")]
            ])
            await query.edit_message_text("🔧 لوحة التحكم:", reply_markup=keyboard)
    except Exception as e:
        log("ERROR", f"Admin callback error: {e}")

def main():
    """Main function with high-performance setup"""
    global application, db
    print("🇮🇶 Starting Iraqi News Bot - High Performance Version")
    try:
        db = init_db()
        log("INFO", "✅ Database initialized")
    except Exception as e:
        log("ERROR", f"Database init failed: {e}")
        sys.exit(1)
    application = Application.builder().token(BOT_TOKEN).build()
    application.add_handler(CommandHandler("start", start_command))
    application.add_handler(CommandHandler("admin", admin_command))
    application.add_handler(CommandHandler("stats", stats_command))
    application.add_handler(CallbackQueryHandler(admin_callback))
    application.add_handler(ChatMemberHandler(chat_member_handler, ChatMemberHandler.MY_CHAT_MEMBER))
    # schedule jobs safely (will fallback if job_queue missing)
    schedule_jobs(application)
    log("INFO", f"🚀 Iraqi News Bot started - scheduling news check (interval ~ {CHECK_INTERVAL}s)")
    log("INFO", f"📡 Monitoring {len(IRAQI_NEWS_SOURCES)} Iraqi news sources")
    try:
        application.run_polling(drop_pending_updates=True)
    except KeyboardInterrupt:
        log("INFO", "🛑 Bot stopped by user")
    except Exception as e:
        log("ERROR", f"Bot crashed: {e}")
    finally:
        if db:
            db.close()

if __name__ == "__main__":
    main()
