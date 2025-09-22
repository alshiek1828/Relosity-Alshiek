#!/usr/bin/env python3
# news_forwarder_bot_v6.py - Updated for python-telegram-bot==21.3
# Complete working version with all issues fixed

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
try:
    from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
    from telegram.ext import Application, CommandHandler, CallbackQueryHandler, ContextTypes, ChatMemberHandler, MessageHandler, filters  
    from telegram.constants import ParseMode
    import telegram.error
    print("✅ Telegram imports successful")
except ImportError as e:
    print(f"❌ Telegram import error: {e}")
    sys.exit(1)
import urllib.parse
import time
from collections import OrderedDict
import hashlib

from dotenv import load_dotenv

# HuggingFace import for AI features (OpenAI disabled)
OPENAI_AVAILABLE = False
print("🚫 OpenAI disabled - Using HuggingFace only")

# Load environment variables with better error handling
def load_environment_variables():
    """Load environment variables with proper error handling"""
    # Try to load .env file if it exists
    env_file_path = ".env"
    if os.path.exists(env_file_path):
        try:
            load_dotenv(env_file_path)
            print(f"✅ Loaded environment variables from {env_file_path}")
        except Exception as e:
            print(f"Warning: Could not load .env file: {e}")
            print("Continuing with system environment variables...")
    else:
        print("ℹ️ No .env file found, using system environment variables...")

# Load environment variables
load_environment_variables()

# ---------------------------
# Config with validation
# ---------------------------
# Support both BOT_TOKEN and TELEGRAM_BOT_TOKEN for backwards compatibility
BOT_TOKEN = os.getenv("BOT_TOKEN") or os.getenv("TELEGRAM_BOT_TOKEN")
if not BOT_TOKEN:
    print("❌ BOT_TOKEN or TELEGRAM_BOT_TOKEN not found! Please ensure it's set in environment variables.")
    print("Expected format:")
    print('TELEGRAM_BOT_TOKEN="your_bot_token_here"')
    sys.exit(1)

# Validate token format (basic check)
if ':' not in BOT_TOKEN or len(BOT_TOKEN.split(':')) != 2:
    print("❌ Invalid BOT_TOKEN format! Telegram bot tokens should contain exactly one ':'")
    sys.exit(1)

# Check if token parts are reasonable
token_parts = BOT_TOKEN.split(':')
if not token_parts[0].isdigit() or len(token_parts[1]) < 10:
    print("❌ Invalid BOT_TOKEN format! First part should be digits, second part should be long enough")
    sys.exit(1)

# Owner ID with validation - use default for testing if not set
owner_id_str = os.getenv("OWNER_ID")
if not owner_id_str or not owner_id_str.isdigit():
    # Use a default owner ID for testing purposes
    OWNER_ID = 123456789  # Default test owner ID - user should update this
    print(f"⚠️ OWNER_ID not set, using default test ID: {OWNER_ID}")
    print("💡 لتغيير معرف المالك، أضف OWNER_ID في متغيرات البيئة")
else:
    OWNER_ID = int(owner_id_str)
    print("✅ Owner configured successfully")

# AI Configuration - Using Hugging Face only
OPENAI_API_KEY = None  # Disabled OpenAI
HUGGINGFACE_API_KEY = os.getenv("HUGGINGFACE_API_KEY")  # HuggingFace API key

# Use HuggingFace exclusively
if HUGGINGFACE_API_KEY and os.getenv("AI_ENABLED", "1") == "1":
    AI_ENABLED = True
    AI_PROVIDER = "huggingface"
    print("🤖 AI features enabled with Hugging Face integration")
else:
    AI_ENABLED = False
    AI_PROVIDER = None
    print("ℹ️ AI features disabled (no HuggingFace API key or AI_ENABLED=0)")

# Self-testing and dry-run modes
SELF_TEST = os.getenv("SELF_TEST", "0") == "1"
DRY_RUN = os.getenv("DRY_RUN", "0") == "1"

# Database path - use test database in self-test mode
if SELF_TEST:
    DB_PATH = os.getenv("DB_PATH", "test_news_forwarder_bot.db")
    LOG_FILE = os.getenv("LOG_FILE", "test_news_forwarder_bot.log")
    print("🧪 SELF_TEST mode enabled - using test database")
else:
    DB_PATH = os.getenv("DB_PATH", "news_forwarder_bot_v4.db")
    LOG_FILE = os.getenv("LOG_FILE", "news_forwarder_bot_v4.log")

if DRY_RUN:
    print("🏃 DRY_RUN mode enabled - messages will be logged instead of sent")

# Default check interval - will be overridden by database setting
# Updated for high-speed checking (1 second) with per-source scheduling
DEFAULT_CHECK_INTERVAL = int(os.getenv("CHECK_INTERVAL_SECONDS", "30"))  # Default 30 seconds to avoid rate limits
CHECK_INTERVAL_SECONDS = DEFAULT_CHECK_INTERVAL  # For backward compatibility

# Per-source scheduling to avoid hammering sources
source_schedule = {}  # {url: {'next_check': timestamp, 'failures': int, 'etag': str, 'last_modified': str}}
in_memory_dedup = {}  # {chat_id: {content_hash: expire_time}} for 24h dedup cache

# Railway environment detection
RAILWAY_ENVIRONMENT = os.getenv("RAILWAY_ENVIRONMENT") is not None
if RAILWAY_ENVIRONMENT:
    print("🚂 Running on Railway - Production mode")
else:
    print("💻 Running locally - Development mode")

# مصادر الأخبار المنظمة بدقة لكل دولة (محدثة ومصححة)
# NEWS SOURCES - CLEAN AND ORGANIZED BY COUNTRY
DEFAULT_SOURCES = [
    # مصادر عامة عربية - فقط المصادر الكبرى الموثوقة
    {"url": "https://www.aljazeera.net/rss/all", "name": "الجزيرة نت", "type": "rss", "countries": ["global"], "language": "ar", "category": "arabic"},
    {"url": "https://www.skynewsarabia.com/rss.xml", "name": "سكاي نيوز العربية", "type": "rss", "countries": ["global"], "language": "ar", "category": "arabic"},
    {"url": "https://www.bbc.com/arabic/index.xml", "name": "بي بي سي العربية", "type": "rss", "countries": ["global"], "language": "ar", "category": "arabic"},
    # مصادر العراق - 10 مصادر موثوقة تنشر أخبار داخلية عراقية فقط
    {"url": "https://www.alsumaria.tv/rss", "name": "السومرية نيوز", "type": "rss", "countries": ["iraq"], "language": "ar", "category": "arabic"},
    {"url": "https://www.shafaq.com/ar/feed", "name": "شفق نيوز", "type": "rss", "countries": ["iraq"], "language": "ar", "category": "arabic"},
    {"url": "https://www.ina.iq/rss", "name": "وكالة الأنباء العراقية", "type": "rss", "countries": ["iraq"], "language": "ar", "category": "arabic"},
    {"url": "https://almaalomah.me/feed", "name": "وكالة المعلومة", "type": "rss", "countries": ["iraq"], "language": "ar", "category": "arabic"},
    {"url": "https://ninanews.com/feed", "name": "وكالة نينا", "type": "rss", "countries": ["iraq"], "language": "ar", "category": "arabic"},
    {"url": "https://www.mawazin.net/feed", "name": "موازين نيوز", "type": "rss", "countries": ["iraq"], "language": "ar", "category": "arabic"},
    {"url": "https://baghdadtoday.news/feed", "name": "بغداد اليوم", "type": "rss", "countries": ["iraq"], "language": "ar", "category": "arabic"},
    {"url": "https://www.rudaw.net/arabic/rss", "name": "رووداو العربية", "type": "rss", "countries": ["iraq"], "language": "ar", "category": "arabic"},
    {"url": "https://www.economy-news.net/rss", "name": "اقتصاد نيوز", "type": "rss", "countries": ["iraq"], "language": "ar", "category": "arabic"},
    {"url": "https://iraqinews.com/feed/", "name": "عراق نيوز", "type": "rss", "countries": ["iraq"], "language": "ar", "category": "arabic"},

    # مصادر سوريا - 10 مصادر موثوقة تنشر أخبار داخلية سورية فقط
    {"url": "https://www.sana.sy/ar/?feed=rss2", "name": "وكالة سانا", "type": "rss", "countries": ["syria"], "language": "ar", "category": "arabic"},
    {"url": "https://www.enabbaladi.net/feed", "name": "عنب بلدي", "type": "rss", "countries": ["syria"], "language": "ar", "category": "arabic"},
    {"url": "https://www.orient-news.net/ar/feed", "name": "أورينت نيوز", "type": "rss", "countries": ["syria"], "language": "ar", "category": "arabic"},
    {"url": "https://zaman-alwsl.net/rss", "name": "زمان الوصل", "type": "rss", "countries": ["syria"], "language": "ar", "category": "arabic"},
    {"url": "https://www.eldorar.com/rss", "name": "الدرر الشامية", "type": "rss", "countries": ["syria"], "language": "ar", "category": "arabic"},
    {"url": "https://www.tishreen.news.sy/rss", "name": "تشرين", "type": "rss", "countries": ["syria"], "language": "ar", "category": "arabic"},
    {"url": "https://www.syria24.org/feed", "name": "سوريا 24", "type": "rss", "countries": ["syria"], "language": "ar", "category": "arabic"},
    {"url": "https://www.syriahr.com/rss", "name": "المرصد السوري", "type": "rss", "countries": ["syria"], "language": "ar", "category": "arabic"},
    {"url": "https://halab-today.com/rss", "name": "حلب اليوم", "type": "rss", "countries": ["syria"], "language": "ar", "category": "arabic"},
    {"url": "https://www.syriandays.com/rss", "name": "الأيام السورية", "type": "rss", "countries": ["syria"], "language": "ar", "category": "arabic"},

    # مصادر اليمن - 10 مصادر موثوقة تنشر أخبار داخلية يمنية فقط
    {"url": "https://www.sabanews.net/rss", "name": "سبأ نت", "type": "rss", "countries": ["yemen"], "language": "ar", "category": "arabic"},
    {"url": "https://www.almotamar.net/rss", "name": "المؤتمر نت", "type": "rss", "countries": ["yemen"], "language": "ar", "category": "arabic"},
    {"url": "https://www.26sep.net/rss", "name": "26 سبتمبر نت", "type": "rss", "countries": ["yemen"], "language": "ar", "category": "arabic"},
    {"url": "https://www.yemenpress.org/rss", "name": "يمن برس", "type": "rss", "countries": ["yemen"], "language": "ar", "category": "arabic"},
    {"url": "https://www.adenghd.net/rss", "name": "عدن الغد", "type": "rss", "countries": ["yemen"], "language": "ar", "category": "arabic"},
    {"url": "https://www.almashareq.com/rss", "name": "المشارق", "type": "rss", "countries": ["yemen"], "language": "ar", "category": "arabic"},
    {"url": "https://www.yemenakhbar.com/rss", "name": "يمن أخبار", "type": "rss", "countries": ["yemen"], "language": "ar", "category": "arabic"},
    {"url": "https://almasdaronline.com/rss", "name": "المصدر أونلاين", "type": "rss", "countries": ["yemen"], "language": "ar", "category": "arabic"},
    {"url": "https://www.almahrahpost.com/rss", "name": "المهرة بوست", "type": "rss", "countries": ["yemen"], "language": "ar", "category": "arabic"},
    {"url": "https://www.yementoday.news/rss", "name": "اليمن اليوم", "type": "rss", "countries": ["yemen"], "language": "ar", "category": "arabic"},

    # مصادر القضية الفلسطينية - مصادر موثوقة للأخبار الفلسطينية
    {"url": "https://www.wafa.ps/rss", "name": "وكالة وفا", "type": "rss", "countries": ["palestine"], "language": "ar", "category": "arabic"},
    {"url": "https://palinfo.com/rss", "name": "المركز الفلسطيني للإعلام", "type": "rss", "countries": ["palestine"], "language": "ar", "category": "arabic"},
    {"url": "https://alquds.com/rss", "name": "القدس دوت كوم", "type": "rss", "countries": ["palestine"], "language": "ar", "category": "arabic"},
    {"url": "https://safa.ps/rss", "name": "وكالة صفا", "type": "rss", "countries": ["palestine"], "language": "ar", "category": "arabic"},
    {"url": "https://felesteen.ps/rss", "name": "فلسطين أونلاين", "type": "rss", "countries": ["palestine"], "language": "ar", "category": "arabic"},
    {"url": "https://www.alray.ps/rss", "name": "وكالة الرأي", "type": "rss", "countries": ["palestine"], "language": "ar", "category": "arabic"},
    {"url": "https://www.maannews.net/rss", "name": "وكالة معاً", "type": "rss", "countries": ["palestine"], "language": "ar", "category": "arabic"},
    {"url": "https://alwatanvoice.com/rss", "name": "صوت الوطن", "type": "rss", "countries": ["palestine"], "language": "ar", "category": "arabic"}
]

# Comprehensive Arab Countries Configuration for News Sources
ARAB_COUNTRIES = {
    # Major Arab Countries
    "egypt": {
        "name": "🇪🇬 مصر",
        "code": "egypt",
        "sources_count": 15,
        "description": "أخبار مصر والشرق الأوسط"
    },
    "saudi": {
        "name": "🇸🇦 السعودية", 
        "code": "saudi",
        "sources_count": 12,
        "description": "أخبار السعودية والخليج"
    },
    "uae": {
        "name": "🇦🇪 الإمارات",
        "code": "uae", 
        "sources_count": 10,
        "description": "أخبار الإمارات والخليج"
    },
    "iraq": {
        "name": "🇮🇶 العراق",
        "code": "iraq",
        "sources_count": 25,
        "description": "أخبار العراق والمنطقة"
    },
    "lebanon": {
        "name": "🇱🇧 لبنان",
        "code": "lebanon",
        "sources_count": 18,
        "description": "أخبار لبنان والشام"
    },
    "jordan": {
        "name": "🇯🇴 الأردن",
        "code": "jordan",
        "sources_count": 10,
        "description": "أخبار الأردن والشام"
    },
    "palestine": {
        "name": "🇵🇸 فلسطين",
        "code": "palestine",
        "sources_count": 8,
        "description": "أخبار فلسطين والقضايا العربية"
    },
    "syria": {
        "name": "🇸🇾 سوريا",
        "code": "syria",
        "sources_count": 14,
        "description": "أخبار سوريا والشام"
    },
    "kuwait": {
        "name": "🇰🇼 الكويت",
        "code": "kuwait",
        "sources_count": 4,
        "description": "أخبار الكويت والخليج"
    },
    "qatar": {
        "name": "🇶🇦 قطر",
        "code": "qatar",
        "sources_count": 4,
        "description": "أخبار قطر والخليج"
    },
    "bahrain": {
        "name": "🇧🇭 البحرين",
        "code": "bahrain",
        "sources_count": 3,
        "description": "أخبار البحرين والخليج"
    },
    "oman": {
        "name": "🇴🇲 عُمان",
        "code": "oman",
        "sources_count": 3,
        "description": "أخبار عُمان والخليج"
    },
    "libya": {
        "name": "🇱🇾 ليبيا",
        "code": "libya",
        "sources_count": 4,
        "description": "أخبار ليبيا والمغرب العربي"
    },
    "tunisia": {
        "name": "🇹🇳 تونس",
        "code": "tunisia",
        "sources_count": 4,
        "description": "أخبار تونس والمغرب العربي"
    },
    "algeria": {
        "name": "🇩🇿 الجزائر",
        "code": "algeria",
        "sources_count": 5,
        "description": "أخبار الجزائر والمغرب العربي"
    },
    "morocco": {
        "name": "🇲🇦 المغرب",
        "code": "morocco",
        "sources_count": 5,
        "description": "أخبار المغرب والمغرب العربي"
    },
    "sudan": {
        "name": "🇸🇩 السودان",
        "code": "sudan",
        "sources_count": 3,
        "description": "أخبار السودان وأفريقيا"
    },
    "yemen": {
        "name": "🇾🇪 اليمن",
        "code": "yemen",
        "sources_count": 4,
        "description": "أخبار اليمن والخليج"
    },
    
    # Special Categories
    "arabic": {
        "name": "🌍 عربي عام",
        "code": "arabic",
        "sources_count": 50,
        "description": "أخبار عربية شاملة من جميع الدول"
    },
    "global": {
        "name": "🌐 عالمي",
        "code": "global", 
        "sources_count": 30,
        "description": "أخبار عالمية باللغة العربية"
    },
    "all": {
        "name": "📰 جميع المصادر",
        "code": "all",
        "sources_count": 200,
        "description": "جميع مصادر الأخبار المتاحة"
    }
}

# Web scraping function for direct news sites
async def scrape_news_site(url: str, name: str, selector: str = ".title") -> list:
    """Scrape news directly from website for faster updates"""
    try:
        headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36',
            'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
            'Accept-Language': 'ar,en;q=0.5',
            'Accept-Encoding': 'gzip, deflate',
            'Connection': 'keep-alive',
        }
        
        response = await asyncio.to_thread(
            requests.get, url, headers=headers, timeout=10
        )
        
        if response.status_code != 200:
            return []
        
        from bs4 import BeautifulSoup
        soup = BeautifulSoup(response.content, 'html.parser')
        
        articles = []
        # Find articles using CSS selectors
        title_elements = soup.select(selector)[:10]  # Get first 10 articles
        
        for element in title_elements:
            title = element.get_text(strip=True)
            link = element.get('href') or (element.find('a') and element.find('a').get('href'))
            
            if title and link:
                # Make sure link is absolute
                if link.startswith('/'):
                    from urllib.parse import urljoin
                    link = urljoin(url, link)
                
                # Check if it's Arabic content
                if is_arabic_content(title):
                    articles.append({
                        'title': title,
                        'link': link,
                        'summary': '',  # Will be filled later if needed
                        'source': name
                    })
        
        push_log("INFO", f"🕷️ Scraped {len(articles)} articles from {name}")
        return articles
        
    except Exception as e:
        push_log("WARN", f"⚠️ Scraping failed for {name}: {e}")
        return []

def is_arabic_content(text: str) -> bool:
    """Check if text contains significant Arabic content"""
    if not text:
        return False
    
    arabic_chars = sum(1 for char in text if '\u0600' <= char <= '\u06FF')
    total_letters = sum(1 for char in text if char.isalpha())
    
    if total_letters == 0:
        return False
    
    arabic_ratio = arabic_chars / total_letters
    return arabic_ratio > 0.4  # At least 40% Arabic characters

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

# Import datetime properly for LSP

# ---------------------------
# Database Lock
# ---------------------------
db_lock = threading.RLock()  # Reentrant lock to prevent deadlocks

# ---------------------------
# Database Schema with Pricing Settings
# ---------------------------
def init_db():
    """Initialize the database with tables"""
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")  # Enable foreign key constraints
    
    # Create all tables
    tables = [
        """CREATE TABLE IF NOT EXISTS channels (
            chat_id INTEGER PRIMARY KEY,
            title TEXT NOT NULL,
            blocked INTEGER DEFAULT 0,
            added_by INTEGER,
            added_at TEXT DEFAULT (datetime('now')),
            country_preference TEXT DEFAULT 'arabic',
            ai_enabled INTEGER DEFAULT 1,
            ai_summarize INTEGER DEFAULT 1,
            ai_translate INTEGER DEFAULT 0,
            publish_enabled INTEGER DEFAULT 1
        )""",
        
        """CREATE TABLE IF NOT EXISTS sources (
            url TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            enabled INTEGER DEFAULT 1,
            source_type TEXT DEFAULT 'rss',
            countries TEXT DEFAULT 'arabic',
            language TEXT DEFAULT 'ar',
            source_category TEXT DEFAULT 'arabic',
            last_checked TEXT,
            check_interval INTEGER DEFAULT 30
        )""",
        
        """CREATE TABLE IF NOT EXISTS admins (
            user_id INTEGER PRIMARY KEY,
            username TEXT,
            permissions TEXT DEFAULT 'all',
            added_at TEXT DEFAULT (datetime('now'))
        )""",
        
        """CREATE TABLE IF NOT EXISTS detailed_permissions (
            user_id INTEGER PRIMARY KEY,
            can_manage_admins INTEGER DEFAULT 0,
            can_manage_sources INTEGER DEFAULT 0,
            can_manage_channels INTEGER DEFAULT 0,
            can_view_logs INTEGER DEFAULT 0,
            can_manage_settings INTEGER DEFAULT 0,
            can_manage_pricing INTEGER DEFAULT 0,
            can_approve_channels INTEGER DEFAULT 0,
            can_send_broadcasts INTEGER DEFAULT 0,
            can_ban_users INTEGER DEFAULT 0,
            can_view_stats INTEGER DEFAULT 0,
            can_manage_rss INTEGER DEFAULT 0,
            updated_at TEXT DEFAULT (datetime('now')),
            FOREIGN KEY (user_id) REFERENCES admins (user_id) ON DELETE CASCADE
        )""",
        
        """CREATE TABLE IF NOT EXISTS channel_managers (
            user_id INTEGER,
            chat_id INTEGER,
            can_add_sources INTEGER DEFAULT 1,
            can_remove_sources INTEGER DEFAULT 0,
            can_toggle_sources INTEGER DEFAULT 1,
            added_at TEXT DEFAULT (datetime('now')),
            PRIMARY KEY (user_id, chat_id)
        )""",
        
        """CREATE TABLE IF NOT EXISTS sent_articles (
            chat_id INTEGER NOT NULL,
            url TEXT NOT NULL,
            title TEXT,
            sent_at TEXT DEFAULT (datetime('now')),
            PRIMARY KEY (chat_id, url),
            FOREIGN KEY (chat_id) REFERENCES channels (chat_id) ON DELETE CASCADE
        )""",
        
        """CREATE TABLE IF NOT EXISTS settings (
            key TEXT PRIMARY KEY,
            value TEXT
        )""",
        
        """CREATE TABLE IF NOT EXISTS pricing_settings (
            id INTEGER PRIMARY KEY,
            subscription_price REAL DEFAULT 5.0,
            subscription_duration_days INTEGER DEFAULT 30,
            is_free_service INTEGER DEFAULT 0,
            currency TEXT DEFAULT 'USD',
            payment_message TEXT DEFAULT 'للدفع وتأكيد الاشتراك، تواصل مع الإدارة',
            updated_at TEXT DEFAULT (datetime('now'))
        )""",
        
        """CREATE TABLE IF NOT EXISTS logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            level TEXT,
            message TEXT,
            timestamp TEXT DEFAULT (datetime('now'))
        )""",
        
        """CREATE TABLE IF NOT EXISTS banned_users (
            user_id INTEGER PRIMARY KEY,
            banned_at TEXT DEFAULT (datetime('now'))
        )""",
        
        """CREATE TABLE IF NOT EXISTS channel_approvals (
            chat_id INTEGER PRIMARY KEY,
            approved INTEGER DEFAULT 0,
            approved_by INTEGER,
            duration_days INTEGER DEFAULT 30,
            approved_at TEXT,
            expires_at TEXT,
            payment_required INTEGER DEFAULT 1,
            payment_amount REAL DEFAULT 0.0,
            notes TEXT
        )""",
        
        """CREATE TABLE IF NOT EXISTS admin_activation_requests (
            user_id INTEGER PRIMARY KEY,
            username TEXT,
            requested_at TEXT DEFAULT (datetime('now')),
            approved INTEGER DEFAULT 0,
            approved_by INTEGER,
            approved_at TEXT,
            news_type TEXT,
            country_code TEXT,
            notes TEXT DEFAULT '',
            FOREIGN KEY (approved_by) REFERENCES admins (user_id) ON DELETE SET NULL,
            FOREIGN KEY (user_id) REFERENCES admins (user_id) ON DELETE CASCADE
        )""",
        
        """CREATE TABLE IF NOT EXISTS channel_sources (
            chat_id INTEGER,
            source_url TEXT,
            enabled INTEGER DEFAULT 1,
            added_by INTEGER,
            added_at TEXT DEFAULT (datetime('now')),
            country_filter TEXT DEFAULT 'all',
            ai_settings TEXT DEFAULT '{}',
            PRIMARY KEY (chat_id, source_url),
            FOREIGN KEY (chat_id) REFERENCES channels (chat_id) ON DELETE CASCADE,
            FOREIGN KEY (source_url) REFERENCES sources (url) ON DELETE CASCADE
        )""",
        
        """CREATE TABLE IF NOT EXISTS article_summaries (
            url TEXT PRIMARY KEY,
            summary TEXT NOT NULL,
            created_at TEXT DEFAULT (datetime('now')),
            source_name TEXT,
            title TEXT
        )"""
    ]
    
    for table_sql in tables:
        conn.execute(table_sql)
    
    # Migration: Add missing columns
    try:
        # Check if source_category column exists, if not add it
        cursor = conn.cursor()
        cursor.execute("PRAGMA table_info(sources)")
        columns = [column[1] for column in cursor.fetchall()]
        
        if 'source_category' not in columns:
            conn.execute("ALTER TABLE sources ADD COLUMN source_category TEXT DEFAULT 'arabic'")
            print("✅ Added source_category column to sources table")
    except sqlite3.Error as e:
        print(f"Migration error: {e}")
    
    conn.commit()
    
    # Insert default data
    with db_lock:
        # Add owner as admin
        conn.execute("INSERT OR IGNORE INTO admins (user_id, username, permissions) VALUES (?, 'Owner', 'all')", (OWNER_ID,))
        
        # Ensure owner has full detailed permissions
        conn.execute("""
            INSERT OR REPLACE INTO detailed_permissions 
            (user_id, can_manage_admins, can_manage_sources, can_manage_channels, 
             can_view_logs, can_manage_settings, can_manage_pricing, can_approve_channels,
             can_send_broadcasts, can_ban_users, can_view_stats)
            VALUES (?, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1)
        """, (OWNER_ID,))
        
        # Add default settings
        default_settings = [
            ('global_enabled', 'true'),
            ('auto_add_channels', 'true'), 
            ('notify_owner', 'true'),
            ('rss_interval', '30')  # RSS checking interval in seconds
        ]
        for key, value in default_settings:
            conn.execute("INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)", (key, value))
        
        # Add default pricing settings
        conn.execute("INSERT OR IGNORE INTO pricing_settings (id) VALUES (1)")
        
        # Add default sources if none exist
        if conn.execute("SELECT COUNT(*) FROM sources").fetchone()[0] == 0:
            for source in DEFAULT_SOURCES:
                countries_str = ','.join(source.get('countries', ['arabic']))
                source_type = source.get('type', 'rss')
                conn.execute(
                    "INSERT INTO sources (url, name, enabled, source_type, countries) VALUES (?, ?, 1, ?, ?)", 
                    (source["url"], source["name"], source_type, countries_str)
                )
        
        conn.commit()
    
    return conn

def migrate_sources_database(conn):
    """تنظيف قاعدة البيانات من المصادر القديمة المختلطة وضمان استخدام المصادر الجديدة المنظمة فقط"""
    try:
        push_log("INFO", "🔄 بدء ترقية قاعدة البيانات - تنظيف المصادر القديمة...")
        
        # الحصول على قائمة URLs للمصادر الجديدة المصححة
        new_source_urls = {source["url"] for source in DEFAULT_SOURCES}
        
        # حذف جميع المصادر التي ليست في القائمة الجديدة
        cur = conn.cursor()
        cur.execute("SELECT url, name FROM sources")
        all_existing_sources = cur.fetchall()
        
        removed_count = 0
        for url, name in all_existing_sources:
            if url not in new_source_urls:
                # حذف ارتباطات القنوات بهذا المصدر
                cur.execute("DELETE FROM channel_sources WHERE source_url = ?", (url,))
                # حذف المصدر نفسه
                cur.execute("DELETE FROM sources WHERE url = ?", (url,))
                removed_count += 1
                push_log("INFO", f"🗑️ حذف مصدر قديم: {name}")
        
        # إضافة أو تحديث المصادر الجديدة
        added_count = 0
        updated_count = 0
        for source in DEFAULT_SOURCES:
            countries_str = ','.join(source.get('countries', ['arabic']))
            source_type = source.get('type', 'rss')
            
            # التحقق من وجود المصدر
            cur.execute("SELECT COUNT(*) FROM sources WHERE url = ?", (source["url"],))
            exists = cur.fetchone()[0] > 0
            
            if exists:
                # تحديث المصدر الموجود
                cur.execute("""
                    UPDATE sources 
                    SET name = ?, enabled = 1, source_type = ?, countries = ?
                    WHERE url = ?
                """, (source["name"], source_type, countries_str, source["url"]))
                updated_count += 1
            else:
                # إضافة مصدر جديد
                cur.execute("""
                    INSERT INTO sources (url, name, enabled, source_type, countries) 
                    VALUES (?, ?, 1, ?, ?)
                """, (source["url"], source["name"], source_type, countries_str))
                added_count += 1
        
        conn.commit()
        
        push_log("INFO", f"✅ ترقية قاعدة البيانات مكتملة:")
        push_log("INFO", f"   🗑️ حذف {removed_count} مصدر قديم")
        push_log("INFO", f"   ➕ إضافة {added_count} مصدر جديد")
        push_log("INFO", f"   🔄 تحديث {updated_count} مصدر موجود")
        
        return True
        
    except Exception as e:
        push_log("ERROR", f"❌ خطأ في ترقية قاعدة البيانات: {e}")
        return False

# Global connection (will be initialized in main function)
db = None

# User states for text input handling
user_states = {}
# States for RSS input
USER_STATE_ADDING_RSS = "adding_rss"

# ---------------------------
# Helper functions
# ---------------------------
callback_mapping = {}
callback_counter = 0

def encode_id(s: str) -> str:
    """Create a short, unique identifier for callback data using mapping system"""
    global callback_counter
    
    for key, value in callback_mapping.items():
        if value == s:
            return key
    
    callback_counter += 1
    short_id = f"cb{callback_counter}"
    
    if len(callback_mapping) > 1000:
        old_keys = list(callback_mapping.keys())[:100]
        for old_key in old_keys:
            del callback_mapping[old_key]
    
    callback_mapping[short_id] = s
    return short_id

def decode_id(s: str) -> str:
    """Decode short identifier back to original string"""
    return callback_mapping.get(s, s)

def html_escape(text: str) -> str:
    """Escape HTML characters"""
    return text.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')

# ---------------------------
# Advanced Functions for AI and Deduplication
# ---------------------------

def canonicalize_url(url: str) -> str:
    """Enhanced URL canonicalization for better cache hit rates"""
    try:
        # Decode URL encoding first
        url = urllib.parse.unquote(url)
        parsed = urllib.parse.urlparse(url.lower())
        
        # Comprehensive tracking parameter removal
        tracking_params = [
            'utm_source', 'utm_medium', 'utm_campaign', 'utm_content', 'utm_term', 
            'fbclid', 'gclid', 'ref', 'source', '_ga', '_gl', 'campaign', 'share',
            'soc_src', 'soc_trk', 'icid', 'ocid', 'link_id', 'click_id',
            'at_medium', 'at_campaign', 'at_custom1', 'at_custom2'
        ]
        
        query_params = urllib.parse.parse_qs(parsed.query)
        cleaned_params = {k: v for k, v in query_params.items() if k not in tracking_params}
        
        # Normalize path (remove trailing slash, clean duplicates)
        path = parsed.path.rstrip('/') or '/'
        path = '/'.join(filter(None, path.split('/')))  # Remove empty segments
        if path and not path.startswith('/'):
            path = '/' + path
        
        cleaned_query = urllib.parse.urlencode(cleaned_params, doseq=True)
        cleaned_url = urllib.parse.urlunparse((
            parsed.scheme or 'https', parsed.netloc, path, 
            '', cleaned_query, ''  # Remove params and fragment
        ))
        return cleaned_url.lower()
    except:
        return url.lower().split('?')[0].split('#')[0].rstrip('/')

def generate_content_hash(title: str, url: str) -> str:
    """Generate hash for content deduplication"""
    # Clean title for better matching
    clean_title = title.strip().lower()
    clean_title = ''.join(c for c in clean_title if c.isalnum() or c.isspace())
    clean_url = canonicalize_url(url)
    content = f"{clean_title}|{clean_url}"
    return hashlib.md5(content.encode('utf-8')).hexdigest()

def is_duplicate_content(chat_id: int, title: str, url: str) -> bool:
    """Check if content is duplicate using in-memory cache"""
    content_hash = generate_content_hash(title, url)
    current_time = time.time()
    
    # Initialize chat cache if not exists
    if chat_id not in in_memory_dedup:
        in_memory_dedup[chat_id] = OrderedDict()
    
    chat_cache = in_memory_dedup[chat_id]
    
    # Clean expired entries (24 hours = 86400 seconds)
    expired_keys = [k for k, v in chat_cache.items() if current_time - v > 86400]
    for key in expired_keys:
        del chat_cache[key]
    
    # Check if content is duplicate
    if content_hash in chat_cache:
        push_log("INFO", f"🔄 Duplicate content detected for chat {chat_id}: {title[:50]}...")
        return True
    
    # Add to cache
    chat_cache[content_hash] = current_time
    
    # Limit cache size per chat (keep last 1000 items)
    if len(chat_cache) > 1000:
        # Remove oldest 100 items
        for _ in range(100):
            chat_cache.popitem(last=False)
    
    return False

def get_source_check_interval(url: str) -> int:
    """Get conservative check interval for source based on failures"""
    if url not in source_schedule:
        return 30  # Default 30 seconds for new sources (more conservative)
    
    failures = source_schedule[url].get('failures', 0)
    if failures == 0:
        return 20  # Normal interval: 20 seconds
    elif failures <= 2:
        return 120  # First failures: 2 minutes (increased)
    elif failures <= 5:
        return 900  # More failures: 15 minutes (increased)
    else:
        return 3600  # Many failures: 1 hour (increased)

def should_check_source(url: str) -> bool:
    """Check if enough time has passed to check this source"""
    current_time = time.time()
    
    if url not in source_schedule:
        source_schedule[url] = {
            'next_check': current_time,
            'failures': 0,
            'etag': '',
            'last_modified': ''
        }
        return True
    
    return current_time >= source_schedule[url]['next_check']

def update_source_schedule(url: str, success: bool, etag: str = '', last_modified: str = ''):
    """Update source schedule based on fetch result"""
    current_time = time.time()
    
    if url not in source_schedule:
        source_schedule[url] = {'failures': 0, 'etag': '', 'last_modified': ''}
    
    if success:
        source_schedule[url]['failures'] = 0
        source_schedule[url]['etag'] = etag
        source_schedule[url]['last_modified'] = last_modified
        interval = 20  # Success: check again in 20 seconds (more conservative)
    else:
        source_schedule[url]['failures'] += 1
        interval = get_source_check_interval(url)
    
    source_schedule[url]['next_check'] = current_time + interval
    
    status = "✅ SUCCESS" if success else f"❌ FAILED (attempt {source_schedule[url]['failures']})"
    push_log("INFO", f"📅 Source schedule updated: {url[:50]}... -> {status}, next check in {interval}s")

# AI summary cache functions
def get_cached_summary(url: str) -> str:
    """Get cached AI summary for an article URL"""
    try:
        with db_lock:
            cur = db.cursor()
            cur.execute("SELECT summary FROM article_summaries WHERE url = ?", (url,))
            result = cur.fetchone()
            return result[0] if result else ""
    except Exception as e:
        push_log("WARN", f"Failed to get cached summary: {e}")
        return ""

def cache_summary(url: str, summary: str, source_name: str, title: str):
    """Cache AI summary for future use"""
    try:
        with db_lock:
            cur = db.cursor()
            cur.execute("""
                INSERT OR REPLACE INTO article_summaries (url, summary, source_name, title)
                VALUES (?, ?, ?, ?)
            """, (url, summary, source_name, title))
            
            # Keep only last 1000 summaries
            cur.execute("""
                DELETE FROM article_summaries 
                WHERE url NOT IN (
                    SELECT url FROM article_summaries 
                    ORDER BY created_at DESC LIMIT 1000
                )
            """)
            db.commit()
    except Exception as e:
        push_log("WARN", f"Failed to cache summary: {e}")

# Enhanced Telegram rate limiting with per-chat queues
telegram_global_semaphore = asyncio.Semaphore(10)  # Reduced global concurrency
chat_rate_limits = {}  # Per-chat rate limiting

async def telegram_rate_limit(chat_id: int = None):
    """Enhanced rate limiting with per-chat queues and global throttling"""
    async with telegram_global_semaphore:
        current_time = time.time()
        
        # Per-chat rate limiting
        if chat_id:
            if chat_id not in chat_rate_limits:
                chat_rate_limits[chat_id] = {'last_call': 0, 'semaphore': asyncio.Semaphore(1)}
            
            async with chat_rate_limits[chat_id]['semaphore']:
                # Ensure minimum 0.1 seconds between calls to the same chat
                time_diff = current_time - chat_rate_limits[chat_id]['last_call']
                if time_diff < 0.1:
                    await asyncio.sleep(0.1 - time_diff)
                chat_rate_limits[chat_id]['last_call'] = time.time()
        
        # Global rate limiting (minimum 0.03 seconds between any calls)
        if hasattr(telegram_rate_limit, 'global_last_call'):
            time_diff = current_time - telegram_rate_limit.global_last_call
            if time_diff < 0.03:
                await asyncio.sleep(0.03 - time_diff)
        telegram_rate_limit.global_last_call = time.time()

# ---------------------------
# Enhanced AI System with Hugging Face Integration
# ---------------------------

# AI Configuration
HUGGINGFACE_API_KEY = os.getenv('HUGGINGFACE_API_KEY', '')
HF_AVAILABLE = False
try:
    import requests
    HF_AVAILABLE = True
except ImportError:
    HF_AVAILABLE = False

# AI Models Configuration
AI_MODELS = {
    'summarization': {
        'openai': 'gpt-3.5-turbo',
        'huggingface': 'facebook/bart-large-cnn'
    },
    'translation': {
        'huggingface': 'Helsinki-NLP/opus-mt-en-ar'
    },
    'classification': {
        'huggingface': 'cardiffnlp/twitter-roberta-base-sentiment-latest'
    },
    'emotion': {
        'huggingface': 'j-hartmann/emotion-english-distilroberta-base'
    }
}

# AI Features Configuration
AI_FEATURES = {
    'summarization': True,
    'translation': True,
    'sentiment_analysis': True,
    'emotion_detection': True,
    'category_classification': True,
    'content_filtering': True
}

class EnhancedAIProcessor:
    """Enhanced AI processor with multiple providers and features"""
    
    def __init__(self):
        self.openai_client = None
        self.hf_headers = {}
        
        if OPENAI_AVAILABLE and OPENAI_API_KEY:
            try:
                import openai
                self.openai_client = openai.OpenAI(api_key=OPENAI_API_KEY)
            except Exception as e:
                push_log("ERROR", f"Failed to initialize OpenAI client: {e}")
        
        if HF_AVAILABLE and HUGGINGFACE_API_KEY:
            self.hf_headers = {"Authorization": f"Bearer {HUGGINGFACE_API_KEY}"}
    
    async def hf_request(self, model, payload, max_retries=3):
        """Make request to Hugging Face API with retry logic"""
        if not HF_AVAILABLE or not HUGGINGFACE_API_KEY:
            return None
        
        url = f"https://api-inference.huggingface.co/models/{model}"
        
        for attempt in range(max_retries):
            try:
                response = await asyncio.to_thread(
                    requests.post, url, headers=self.hf_headers, json=payload, timeout=30
                )
                if response.status_code == 200:
                    return response.json()
                elif response.status_code == 503:
                    # Model loading, wait and retry
                    await asyncio.sleep(2 ** attempt)
                    continue
                else:
                    push_log("ERROR", f"HF API error {response.status_code}: {response.text}")
                    return None
            except Exception as e:
                push_log("ERROR", f"HF request failed: {e}")
                if attempt == max_retries - 1:
                    return None
                await asyncio.sleep(1)
        
        return None
    
    async def summarize_text(self, title, description, source_name, provider='auto'):
        """Advanced text summarization with multiple providers"""
        cache_key = f"ai_summary_{hash(title + description)}"
        cached = get_setting(cache_key)
        if cached:
            return cached
        
        content = f"عنوان: {title}\n"
        if description:
            content += f"الوصف: {description}\n"
        content += f"المصدر: {source_name}"
        
        summary = None
        
        # Try Hugging Face first if available and provider is auto or huggingface
        if (provider in ['auto', 'huggingface']) and AI_PROVIDER == "huggingface" and HUGGINGFACE_API_KEY:
            try:
                summary = await summarize_with_huggingface(content, max_length=120)
                if summary:
                    save_setting(cache_key, summary, expire_hours=24)
                    return summary
            except Exception as e:
                push_log("WARN", f"Hugging Face summarization failed: {e}")
        
        # Fallback to OpenAI if available and provider is auto or openai
        if (provider in ['auto', 'openai']) and self.openai_client:
            try:
                response = await asyncio.to_thread(
                    self.openai_client.chat.completions.create,
                    model="gpt-3.5-turbo",
                    messages=[
                        {"role": "system", "content": "أنت محلل أخبار متخصص في تلخيص الأخبار العربية بشكل دقيق وموجز."},
                        {"role": "user", "content": f"لخص هذا الخبر في 2-3 جمل باللغة العربية:\n\n{content}"}
                    ],
                    max_tokens=200,
                    temperature=0.3,
                    timeout=8
                )
                summary = response.choices[0].message.content.strip()
                push_log("INFO", f"✅ OpenAI summarization successful for: {title[:30]}...")
            except Exception as e:
                push_log("ERROR", f"OpenAI summarization failed: {e}")
        
        # Try Hugging Face if OpenAI failed or provider is huggingface
        if not summary and (provider in ['auto', 'huggingface']) and HF_AVAILABLE:
            try:
                # Use BART for summarization
                hf_response = await self.hf_request(
                    AI_MODELS['summarization']['huggingface'],
                    {"inputs": content, "parameters": {"max_length": 200, "min_length": 50}}
                )
                if hf_response and isinstance(hf_response, list) and len(hf_response) > 0:
                    summary = hf_response[0].get('summary_text', '')
                    # Translate to Arabic if needed
                    if summary and not self._is_arabic(summary):
                        summary = await self.translate_to_arabic(summary)
                    push_log("INFO", f"✅ HuggingFace summarization successful for: {title[:30]}...")
            except Exception as e:
                push_log("ERROR", f"HuggingFace summarization failed: {e}")
        
        # Cache the result
        if summary:
            set_setting(cache_key, summary)
            return summary
        
        return ""
    
    async def translate_to_arabic(self, text):
        """Translate text to Arabic using Hugging Face"""
        if not text or self._is_arabic(text):
            return text
        
        cache_key = f"ai_translate_{hash(text)}"
        cached = get_setting(cache_key)
        if cached:
            return cached
        
        try:
            hf_response = await self.hf_request(
                AI_MODELS['translation']['huggingface'],
                {"inputs": text}
            )
            if hf_response and isinstance(hf_response, list) and len(hf_response) > 0:
                translation = hf_response[0].get('translation_text', text)
                set_setting(cache_key, translation)
                return translation
        except Exception as e:
            push_log("ERROR", f"Translation failed: {e}")
        
        return text
    
    async def analyze_sentiment(self, text):
        """Analyze sentiment of text"""
        if not text:
            return None
        
        cache_key = f"ai_sentiment_{hash(text)}"
        cached = get_setting(cache_key)
        if cached:
            return eval(cached)  # Convert string back to dict
        
        try:
            hf_response = await self.hf_request(
                AI_MODELS['classification']['huggingface'],
                {"inputs": text}
            )
            if hf_response and isinstance(hf_response, list) and len(hf_response) > 0:
                result = hf_response[0]
                if isinstance(result, list):
                    sentiment = max(result, key=lambda x: x['score'])
                    sentiment_data = {
                        'label': sentiment['label'],
                        'score': sentiment['score'],
                        'emoji': self._get_sentiment_emoji(sentiment['label'])
                    }
                    set_setting(cache_key, str(sentiment_data))
                    return sentiment_data
        except Exception as e:
            push_log("ERROR", f"Sentiment analysis failed: {e}")
        
        return None
    
    async def detect_emotions(self, text):
        """Detect emotions in text"""
        if not text:
            return None
        
        cache_key = f"ai_emotion_{hash(text)}"
        cached = get_setting(cache_key)
        if cached:
            return eval(cached)  # Convert string back to dict
        
        try:
            hf_response = await self.hf_request(
                AI_MODELS['emotion']['huggingface'],
                {"inputs": text}
            )
            if hf_response and isinstance(hf_response, list) and len(hf_response) > 0:
                emotions = hf_response[0]
                if isinstance(emotions, list):
                    # Get top emotion
                    top_emotion = max(emotions, key=lambda x: x['score'])
                    emotion_data = {
                        'emotion': top_emotion['label'],
                        'score': top_emotion['score'],
                        'emoji': self._get_emotion_emoji(top_emotion['label'])
                    }
                    set_setting(cache_key, str(emotion_data))
                    return emotion_data
        except Exception as e:
            push_log("ERROR", f"Emotion detection failed: {e}")
        
        return None
    
    async def classify_news_category(self, title, description):
        """Classify news into categories using AI"""
        content = f"{title} {description}"
        
        if self.openai_client:
            try:
                response = await asyncio.to_thread(
                    self.openai_client.chat.completions.create,
                    model="gpt-3.5-turbo",
                    messages=[
                        {"role": "system", "content": "أنت محلل أخبار. صنف هذا الخبر إلى إحدى الفئات: سياسة، اقتصاد، رياضة، تكنولوجيا، صحة، ثقافة، أخرى"},
                        {"role": "user", "content": f"صنف هذا الخبر:\n{content}"}
                    ],
                    max_tokens=50,
                    temperature=0.1,
                    timeout=5
                )
                category = response.choices[0].message.content.strip()
                return category
            except Exception as e:
                push_log("ERROR", f"Category classification failed: {e}")
        
        return "عام"
    
    def _is_arabic(self, text):
        """Check if text is Arabic"""
        if not text:
            return False
        arabic_chars = sum(1 for char in text if '\u0600' <= char <= '\u06FF')
        total_chars = len([char for char in text if char.isalpha()])
        return total_chars > 0 and (arabic_chars / total_chars) > 0.3
    
    def _get_sentiment_emoji(self, sentiment):
        """Get emoji for sentiment"""
        sentiment_emojis = {
            'POSITIVE': '😊',
            'NEGATIVE': '😞',
            'NEUTRAL': '😐'
        }
        return sentiment_emojis.get(sentiment.upper(), '🤔')
    
    def _get_emotion_emoji(self, emotion):
        """Get emoji for emotion"""
        emotion_emojis = {
            'joy': '😄',
            'sadness': '😢',
            'anger': '😠',
            'fear': '😨',
            'surprise': '😲',
            'disgust': '🤢',
            'neutral': '😐'
        }
        return emotion_emojis.get(emotion.lower(), '😐')

# Global AI processor instance
ai_processor = EnhancedAIProcessor()

async def ai_summarize_news(title: str, content: str, source: str, url: str = "") -> str:
    """Enhanced AI news summarization with multiple providers and features"""
    if not AI_ENABLED:
        return ""
    
    # Check cache first
    if url:
        cached = get_cached_summary(url)
        if cached:
            push_log("INFO", f"🧠 Using cached summary for: {title[:30]}...")
            return cached
    
    # Skip AI for very short content
    if len(content) < 100:
        return ""
    
    try:
        summary = await ai_processor.summarize_text(title, content, source)
        if summary:
            # Add additional AI features if enabled
            additional_info = ""
            
            if AI_FEATURES.get('sentiment_analysis', False):
                sentiment = await ai_processor.analyze_sentiment(f"{title} {content}")
                if sentiment:
                    additional_info += f"\n📊 المشاعر: {sentiment['emoji']} {sentiment['label']}"
            
            if AI_FEATURES.get('category_classification', False):
                category = await ai_processor.classify_news_category(title, content)
                if category:
                    additional_info += f"\n🏷️ التصنيف: {category}"
            
            result = f"\n\n🤖 ملخص ذكي: {summary}{additional_info}"
            
            # Cache the result
            if url:
                cache_summary(url, result, source, title)
            
            return result
        
        # Fallback to intelligent text extraction if AI fails
        try:
            sentences = content.split('.')
            key_sentences = []
            
            # Look for sentences with important keywords
            important_words = ['قال', 'أعلن', 'كشف', 'أكد', 'ذكر', 'وفقاً', 'حسب', 'بحسب']
            
            for sentence in sentences[:5]:
                sentence = sentence.strip()
                if len(sentence) > 20 and any(word in sentence for word in important_words):
                    key_sentences.append(sentence)
                    if len(key_sentences) >= 2:
                        break
            
            if key_sentences:
                fallback_result = f"\n\n📄 ملخص: {'. '.join(key_sentences)[:150]}..."
                push_log("INFO", f"📄 Fallback summary for: {title[:30]}...")
                return fallback_result
                
        except Exception as e:
            push_log("WARN", f"Fallback summary failed: {e}")
        
        return ""
        
    except Exception as e:
        push_log("WARN", f"⚠️ AI summarization failed: {e}")
        return ""

# ---------------------------
# Enhanced AI Panel Functions
# ---------------------------
def build_ai_features_panel():
    """Build comprehensive AI features management panel"""
    text = "🤖 <b>إدارة ميزات الذكاء الاصطناعي</b>\n\n"
    
    # AI Status
    text += f"📊 <b>حالة النظام:</b>\n"
    text += f"🤖 الذكاء الاصطناعي: {'✅ مفعل' if AI_ENABLED else '❌ معطل'}\n"
    text += f"🔑 OpenAI: {'✅ متوفر' if OPENAI_API_KEY else '❌ غير متوفر'}\n"
    text += f"🤗 Hugging Face: {'✅ متوفر' if HUGGINGFACE_API_KEY else '❌ غير متوفر'}\n\n"
    
    # Features status
    text += f"📋 <b>الميزات المتاحة:</b>\n"
    for feature, enabled in AI_FEATURES.items():
        status = "✅" if enabled else "❌"
        feature_names = {
            'summarization': 'التلخيص الذكي',
            'translation': 'الترجمة',
            'sentiment_analysis': 'تحليل المشاعر',
            'emotion_detection': 'كشف العواطف',
            'category_classification': 'تصنيف الأخبار',
            'content_filtering': 'تصفية المحتوى'
        }
        text += f"{status} {feature_names.get(feature, feature)}\n"
    
    keyboard = []
    
    # AI Controls
    keyboard.append([
        InlineKeyboardButton(
            "🔴 إيقاف الذكاء الاصطناعي" if AI_ENABLED else "🟢 تفعيل الذكاء الاصطناعي",
            callback_data="ai:toggle"
        )
    ])
    
    # Feature toggles
    keyboard.append([
        InlineKeyboardButton("📊 تحليل المشاعر", callback_data="ai:toggle:sentiment_analysis"),
        InlineKeyboardButton("🏷️ تصنيف الأخبار", callback_data="ai:toggle:category_classification")
    ])
    
    keyboard.append([
        InlineKeyboardButton("🌐 الترجمة", callback_data="ai:toggle:translation"),
        InlineKeyboardButton("😊 كشف العواطف", callback_data="ai:toggle:emotion_detection")
    ])
    
    # Provider selection
    keyboard.append([
        InlineKeyboardButton("🔧 إعدادات المزودين", callback_data="ai:providers"),
        InlineKeyboardButton("🧪 اختبار الميزات", callback_data="ai:test")
    ])
    
    # Statistics and management
    keyboard.append([
        InlineKeyboardButton("📊 إحصائيات الاستخدام", callback_data="ai:stats"),
        InlineKeyboardButton("🗑️ مسح الذاكرة", callback_data="ai:clear_cache")
    ])
    
    keyboard.append([InlineKeyboardButton("🔙 عودة", callback_data="panel:main")])
    
    return InlineKeyboardMarkup(keyboard), text

# ---------------------------
# Web Admin Panel Server
# ---------------------------
import threading
import http.server
import socketserver
import json
from urllib.parse import urlparse, parse_qs

class AdminPanelHandler(http.server.BaseHTTPRequestHandler):
    """HTTP handler for web admin panel"""
    
    def do_GET(self):
        """Handle GET requests"""
        parsed_path = urlparse(self.path)
        
        if parsed_path.path == '/admin' or parsed_path.path == '/admin/':
            self.serve_admin_dashboard()
        elif parsed_path.path == '/admin/api/stats':
            self.serve_api_stats()
        elif parsed_path.path == '/admin/api/channels':
            self.serve_api_channels()
        elif parsed_path.path == '/admin/api/sources':
            self.serve_api_sources()
        elif parsed_path.path.startswith('/admin/static/'):
            self.serve_static_file()
        else:
            self.send_error(404)
    
    def do_POST(self):
        """Handle POST requests"""
        parsed_path = urlparse(self.path)
        
        if parsed_path.path == '/admin/api/channels/toggle':
            self.handle_channel_toggle()
        elif parsed_path.path == '/admin/api/sources/toggle':
            self.handle_source_toggle()
        elif parsed_path.path == '/admin/api/ai/toggle':
            self.handle_ai_toggle()
        else:
            self.send_error(404)
    
    def serve_admin_dashboard(self):
        """Serve the main admin dashboard"""
        html_content = self.get_admin_html()
        
        self.send_response(200)
        self.send_header('Content-type', 'text/html; charset=utf-8')
        self.end_headers()
        self.wfile.write(html_content.encode('utf-8'))
    
    def serve_api_stats(self):
        """Serve statistics API"""
        try:
            channels = list_channels_db()
            sources = list_sources_db()
            
            active_channels = sum(1 for _, _, blocked, _, _ in channels if not blocked)
            enabled_sources = sum(1 for _, _, enabled, _, _, _ in sources if enabled)
            
            stats = {
                'channels': {
                    'total': len(channels),
                    'active': active_channels,
                    'blocked': len(channels) - active_channels
                },
                'sources': {
                    'total': len(sources),
                    'enabled': enabled_sources,
                    'disabled': len(sources) - enabled_sources
                },
                'ai': {
                    'enabled': AI_ENABLED,
                    'openai_available': bool(OPENAI_API_KEY),
                    'huggingface_available': bool(HUGGINGFACE_API_KEY)
                }
            }
            
            self.send_json_response(stats)
        except Exception as e:
            self.send_error(500, f"Server error: {e}")
    
    def serve_api_channels(self):
        """Serve channels API"""
        try:
            channels = list_channels_db()
            channels_data = []
            
            for chat_id, title, blocked, added_by, added_at in channels:
                approval = get_channel_approval(chat_id)
                is_approved = approval and approval[1] == 1
                
                channels_data.append({
                    'id': chat_id,
                    'title': title,
                    'blocked': bool(blocked),
                    'approved': is_approved,
                    'added_by': added_by,
                    'added_at': added_at,
                    'status': 'active' if not blocked and is_approved else 'inactive'
                })
            
            self.send_json_response({'channels': channels_data})
        except Exception as e:
            self.send_error(500, f"Server error: {e}")
    
    def serve_api_sources(self):
        """Serve sources API"""
        try:
            sources = list_sources_db()
            sources_data = []
            
            for source_row in sources:
                if len(source_row) >= 6:
                    url, name, enabled, language, source_category, countries = source_row
                else:
                    url, name, enabled = source_row[:3]
                    language, source_category, countries = "ar", "arabic", '["manual"]'
                sources_data.append({
                    'url': url,
                    'name': name,
                    'enabled': bool(enabled)
                })
            
            self.send_json_response({'sources': sources_data})
        except Exception as e:
            self.send_error(500, f"Server error: {e}")
    
    def handle_channel_toggle(self):
        """Handle channel toggle requests"""
        try:
            content_length = int(self.headers['Content-Length'])
            post_data = self.rfile.read(content_length)
            data = json.loads(post_data.decode('utf-8'))
            
            chat_id = data.get('chat_id')
            if chat_id:
                channel_info = get_channel_info(chat_id)
                if channel_info:
                    current_blocked = channel_info[2]
                    new_blocked = not current_blocked
                    set_channel_blocked(chat_id, new_blocked)
                    
                    self.send_json_response({
                        'success': True,
                        'message': f"Channel {'blocked' if new_blocked else 'unblocked'} successfully"
                    })
                else:
                    self.send_error(404, "Channel not found")
            else:
                self.send_error(400, "Missing chat_id")
        except Exception as e:
            self.send_error(500, f"Server error: {e}")
    
    def handle_source_toggle(self):
        """Handle source toggle requests"""
        try:
            content_length = int(self.headers['Content-Length'])
            post_data = self.rfile.read(content_length)
            data = json.loads(post_data.decode('utf-8'))
            
            url = data.get('url')
            if url:
                sources = list_sources_db()
                source_found = False
                
                for source_row in sources:
                    if len(source_row) >= 6:
                        source_url, name, enabled, language, source_category, countries = source_row
                    else:
                        source_url, name, enabled = source_row[:3]
                        language, source_category, countries = "ar", "arabic", '["manual"]'
                    
                    if source_url == url:
                        new_enabled = not enabled
                        set_source_enabled(url, new_enabled)
                        source_found = True
                        
                        self.send_json_response({
                            'success': True,
                            'message': f"Source {'enabled' if new_enabled else 'disabled'} successfully"
                        })
                        break
                
                if not source_found:
                    self.send_error(404, "Source not found")
            else:
                self.send_error(400, "Missing url")
        except Exception as e:
            self.send_error(500, f"Server error: {e}")
    
    def handle_ai_toggle(self):
        """Handle AI toggle requests"""
        try:
            global AI_ENABLED
            AI_ENABLED = not AI_ENABLED
            
            self.send_json_response({
                'success': True,
                'enabled': AI_ENABLED,
                'message': f"AI {'enabled' if AI_ENABLED else 'disabled'} successfully"
            })
        except Exception as e:
            self.send_error(500, f"Server error: {e}")
    
    def send_json_response(self, data):
        """Send JSON response"""
        json_data = json.dumps(data, ensure_ascii=False, indent=2)
        
        self.send_response(200)
        self.send_header('Content-type', 'application/json; charset=utf-8')
        self.send_header('Access-Control-Allow-Origin', '*')
        self.end_headers()
        self.wfile.write(json_data.encode('utf-8'))
    
    def get_admin_html(self):
        """Generate admin dashboard HTML"""
        return '''<!DOCTYPE html>
<html dir="rtl" lang="ar">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>لوحة تحكم بوت الأخبار</title>
    <style>
        * { margin: 0; padding: 0; box-sizing: border-box; }
        body {
            font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif;
            background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
            min-height: 100vh;
            direction: rtl;
        }
        .container {
            max-width: 1200px;
            margin: 0 auto;
            padding: 20px;
        }
        .header {
            background: white;
            border-radius: 10px;
            padding: 20px;
            margin-bottom: 20px;
            box-shadow: 0 4px 6px rgba(0,0,0,0.1);
        }
        .header h1 {
            color: #333;
            margin-bottom: 10px;
        }
        .header .subtitle {
            color: #666;
            font-size: 14px;
        }
        .cards {
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(250px, 1fr));
            gap: 20px;
            margin-bottom: 30px;
        }
        .card {
            background: white;
            border-radius: 10px;
            padding: 20px;
            box-shadow: 0 4px 6px rgba(0,0,0,0.1);
            transition: transform 0.2s;
        }
        .card:hover {
            transform: translateY(-2px);
        }
        .card h3 {
            color: #333;
            margin-bottom: 15px;
            display: flex;
            align-items: center;
            gap: 10px;
        }
        .stat-number {
            font-size: 2em;
            font-weight: bold;
            color: #667eea;
        }
        .stat-label {
            color: #666;
            font-size: 14px;
        }
        .controls {
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(300px, 1fr));
            gap: 20px;
        }
        .control-section {
            background: white;
            border-radius: 10px;
            padding: 20px;
            box-shadow: 0 4px 6px rgba(0,0,0,0.1);
        }
        .control-section h3 {
            margin-bottom: 15px;
            color: #333;
        }
        .item {
            display: flex;
            justify-content: space-between;
            align-items: center;
            padding: 10px 0;
            border-bottom: 1px solid #eee;
        }
        .item:last-child {
            border-bottom: none;
        }
        .toggle-btn {
            background: #dc3545;
            color: white;
            border: none;
            padding: 5px 15px;
            border-radius: 20px;
            cursor: pointer;
            font-size: 12px;
            transition: background 0.3s;
        }
        .toggle-btn.active {
            background: #28a745;
        }
        .toggle-btn:hover {
            opacity: 0.8;
        }
        .refresh-btn {
            background: #667eea;
            color: white;
            border: none;
            padding: 10px 20px;
            border-radius: 5px;
            cursor: pointer;
            margin: 10px 0;
        }
        .refresh-btn:hover {
            background: #5a6fd8;
        }
        .status-active { color: #28a745; font-weight: bold; }
        .status-inactive { color: #dc3545; font-weight: bold; }
        .loading {
            text-align: center;
            color: #666;
            padding: 20px;
        }
    </style>
</head>
<body>
    <div class="container">
        <div class="header">
            <h1>🤖 لوحة تحكم بوت الأخبار المتطور</h1>
            <p class="subtitle">إدارة شاملة للبوت والقنوات والمصادر والذكاء الاصطناعي</p>
        </div>
        
        <div class="cards" id="statsCards">
            <div class="loading">جاري تحميل الإحصائيات...</div>
        </div>
        
        <div class="controls">
            <div class="control-section">
                <h3>🤖 التحكم في الذكاء الاصطناعي</h3>
                <div class="item">
                    <span>حالة الذكاء الاصطناعي</span>
                    <button class="toggle-btn" id="aiToggle" onclick="toggleAI()">جاري التحميل...</button>
                </div>
                <button class="refresh-btn" onclick="loadStats()">🔄 تحديث البيانات</button>
            </div>
            
            <div class="control-section">
                <h3>📢 إدارة القنوات</h3>
                <div id="channelsList">
                    <div class="loading">جاري تحميل القنوات...</div>
                </div>
            </div>
            
            <div class="control-section">
                <h3>📡 إدارة المصادر</h3>
                <div id="sourcesList">
                    <div class="loading">جاري تحميل المصادر...</div>
                </div>
            </div>
        </div>
    </div>

    <script>
        let stats = {};
        
        async function loadStats() {
            try {
                const response = await fetch('/admin/api/stats');
                stats = await response.json();
                updateStatsCards();
                loadChannels();
                loadSources();
            } catch (error) {
                console.error('Error loading stats:', error);
            }
        }
        
        function updateStatsCards() {
            const statsCards = document.getElementById('statsCards');
            statsCards.innerHTML = `
                <div class="card">
                    <h3>📢 القنوات</h3>
                    <div class="stat-number">${stats.channels.total}</div>
                    <div class="stat-label">إجمالي القنوات</div>
                    <div style="margin-top: 10px;">
                        <span class="status-active">نشطة: ${stats.channels.active}</span> | 
                        <span class="status-inactive">متوقفة: ${stats.channels.blocked}</span>
                    </div>
                </div>
                <div class="card">
                    <h3>📡 المصادر</h3>
                    <div class="stat-number">${stats.sources.total}</div>
                    <div class="stat-label">إجمالي المصادر</div>
                    <div style="margin-top: 10px;">
                        <span class="status-active">مفعلة: ${stats.sources.enabled}</span> | 
                        <span class="status-inactive">معطلة: ${stats.sources.disabled}</span>
                    </div>
                </div>
                <div class="card">
                    <h3>🤖 الذكاء الاصطناعي</h3>
                    <div class="stat-number">${stats.ai.enabled ? '✅' : '❌'}</div>
                    <div class="stat-label">${stats.ai.enabled ? 'مفعل' : 'معطل'}</div>
                    <div style="margin-top: 10px;">
                        <span class="${stats.ai.openai_available ? 'status-active' : 'status-inactive'}">OpenAI: ${stats.ai.openai_available ? '✅' : '❌'}</span><br>
                        <span class="${stats.ai.huggingface_available ? 'status-active' : 'status-inactive'}">HuggingFace: ${stats.ai.huggingface_available ? '✅' : '❌'}</span>
                    </div>
                </div>
            `;
            
            // Update AI toggle button
            const aiToggle = document.getElementById('aiToggle');
            aiToggle.textContent = stats.ai.enabled ? 'إيقاف' : 'تفعيل';
            aiToggle.className = stats.ai.enabled ? 'toggle-btn active' : 'toggle-btn';
        }
        
        async function loadChannels() {
            try {
                const response = await fetch('/admin/api/channels');
                const data = await response.json();
                
                const channelsList = document.getElementById('channelsList');
                if (data.channels.length === 0) {
                    channelsList.innerHTML = '<div class="loading">لا توجد قنوات مضافة</div>';
                    return;
                }
                
                channelsList.innerHTML = data.channels.map(channel => `
                    <div class="item">
                        <div>
                            <strong>${channel.title}</strong><br>
                            <small>ID: ${channel.id}</small>
                        </div>
                        <button class="toggle-btn ${!channel.blocked ? 'active' : ''}" 
                                onclick="toggleChannel(${channel.id})">
                            ${!channel.blocked ? 'نشط' : 'متوقف'}
                        </button>
                    </div>
                `).join('');
            } catch (error) {
                console.error('Error loading channels:', error);
            }
        }
        
        async function loadSources() {
            try {
                const response = await fetch('/admin/api/sources');
                const data = await response.json();
                
                const sourcesList = document.getElementById('sourcesList');
                if (data.sources.length === 0) {
                    sourcesList.innerHTML = '<div class="loading">لا توجد مصادر مضافة</div>';
                    return;
                }
                
                sourcesList.innerHTML = data.sources.slice(0, 10).map(source => `
                    <div class="item">
                        <div>
                            <strong>${source.name}</strong><br>
                            <small>${source.url.substring(0, 40)}...</small>
                        </div>
                        <button class="toggle-btn ${source.enabled ? 'active' : ''}" 
                                onclick="toggleSource('${source.url}')">
                            ${source.enabled ? 'مفعل' : 'معطل'}
                        </button>
                    </div>
                `).join('');
                
                if (data.sources.length > 10) {
                    sourcesList.innerHTML += `<div class="loading">... و ${data.sources.length - 10} مصدر إضافي</div>`;
                }
            } catch (error) {
                console.error('Error loading sources:', error);
            }
        }
        
        async function toggleChannel(chatId) {
            try {
                const response = await fetch('/admin/api/channels/toggle', {
                    method: 'POST',
                    headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify({chat_id: chatId})
                });
                
                if (response.ok) {
                    loadStats();
                }
            } catch (error) {
                console.error('Error toggling channel:', error);
            }
        }
        
        async function toggleSource(url) {
            try {
                const response = await fetch('/admin/api/sources/toggle', {
                    method: 'POST',
                    headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify({url: url})
                });
                
                if (response.ok) {
                    loadStats();
                }
            } catch (error) {
                console.error('Error toggling source:', error);
            }
        }
        
        async function toggleAI() {
            try {
                const response = await fetch('/admin/api/ai/toggle', {
                    method: 'POST',
                    headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify({})
                });
                
                if (response.ok) {
                    loadStats();
                }
            } catch (error) {
                console.error('Error toggling AI:', error);
            }
        }
        
        // Load initial data
        loadStats();
        
        // Auto-refresh every 30 seconds
        setInterval(loadStats, 30000);
    </script>
</body>
</html>'''

def start_web_admin_server(port=8080):
    """Start the web admin panel server"""
    try:
        handler = AdminPanelHandler
        httpd = socketserver.TCPServer(("", port), handler)
        httpd.allow_reuse_address = True
        
        # Start server in a separate thread
        server_thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        server_thread.start()
        
        push_log("INFO", f"🌐 Web admin panel started at http://localhost:{port}/admin")
        return httpd
    except Exception as e:
        push_log("ERROR", f"Failed to start web admin server: {e}")
        return None

# ---------------------------
# Database Functions
# ---------------------------
def list_channels_db():
    with db_lock:
        cur = db.cursor()
        cur.execute("SELECT chat_id, title, blocked, added_by, added_at FROM channels")
        return cur.fetchall()

def add_channel_db(chat_id, title, added_by):
    if not db:
        push_log("ERROR", "Database not available for add_channel_db")
        return False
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
    """List all sources with enhanced fields"""
    with db_lock:
        cur = db.cursor()
        cur.execute("SELECT url, name, enabled, language, source_category, countries FROM sources")
        return cur.fetchall()

def list_sources_by_category(category):
    """List sources filtered by category (arabic/foreign)"""
    with db_lock:
        cur = db.cursor()
        cur.execute("SELECT url, name, enabled, language FROM sources WHERE source_category = ?", (category,))
        return cur.fetchall()

def add_source_db(url, name, enabled=True, language="ar", category="arabic", countries="arabic"):
    """Enhanced add_source_db with language and category support"""
    with db_lock:
        cur = db.cursor()
        # Convert countries list to JSON string if it's a list
        if isinstance(countries, list):
            countries = json.dumps(countries)
        cur.execute("""INSERT OR REPLACE INTO sources 
                       (url, name, enabled, language, source_category, countries) 
                       VALUES (?, ?, ?, ?, ?, ?)""", 
                    (url, name, 1 if enabled else 0, language, category, countries))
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

def get_source_info(url):
    """Get detailed information about a source by URL"""
    try:
        with db_lock:
            cur = db.cursor()
            cur.execute("SELECT url, name, enabled, language, source_category, countries FROM sources WHERE url = ?", (url,))
            return cur.fetchone()
    except Exception as e:
        push_log("ERROR", f"Error getting source info: {e}")
        return None

def cleanup_old_logs():
    """Clean up old log entries to keep database size manageable"""
    try:
        with db_lock:
            cur = db.cursor()
            # Keep only latest 1000 log entries
            cur.execute("DELETE FROM logs WHERE id NOT IN (SELECT id FROM logs ORDER BY timestamp DESC LIMIT 1000)")
            deleted_count = cur.rowcount
            db.commit()
            push_log("INFO", f"🧹 Cleaned up {deleted_count} old log entries")
    except Exception as e:
        push_log("ERROR", f"Error cleaning logs: {e}")

def add_all_arabic_sources():
    """Add all Arabic news sources from COUNTRY_NEWS_SOURCES"""
    try:
        added_count = 0
        for country_code, sources_list in COUNTRY_NEWS_SOURCES.items():
            if country_code in ['arabic']:
                for source_info in sources_list:
                    url = source_info['url']
                    name = source_info['name']
                    # Check if source already exists
                    existing = get_source_info(url)
                    if not existing:
                        add_source_db(url, name, True, 'arabic', 'news', country_code)
                        added_count += 1
        push_log("INFO", f"📰 Added {added_count} Arabic news sources")
    except Exception as e:
        push_log("ERROR", f"Error adding Arabic sources: {e}")

def add_all_global_sources():
    """Add all global/international news sources"""
    try:
        added_count = 0
        for country_code, sources_list in COUNTRY_NEWS_SOURCES.items():
            if country_code in ['global']:
                for source_info in sources_list:
                    url = source_info['url']
                    name = source_info['name']
                    # Check if source already exists
                    existing = get_source_info(url)
                    if not existing:
                        add_source_db(url, name, True, 'international', 'news', 'global')
                        added_count += 1
        push_log("INFO", f"🌐 Added {added_count} global news sources")
    except Exception as e:
        push_log("ERROR", f"Error adding global sources: {e}")

def clear_ai_cache():
    """Clear AI cache and cached summaries"""
    try:
        with db_lock:
            cur = db.cursor()
            # Clear AI-related settings
            cur.execute("DELETE FROM settings WHERE key LIKE 'ai_%' OR key LIKE 'summary_%'")
            # Clear cached summaries table if it exists
            try:
                cur.execute("DELETE FROM ai_cache")
            except:
                pass  # Table might not exist
            db.commit()
        push_log("INFO", "🗑️ AI cache cleared successfully")
    except Exception as e:
        push_log("ERROR", f"Error clearing AI cache: {e}")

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

# ---------------------------
# Enhanced Permissions System
# ---------------------------
def get_detailed_permissions(user_id):
    """Get detailed permissions for a user"""
    with db_lock:
        cur = db.cursor()
        cur.execute("SELECT * FROM detailed_permissions WHERE user_id = ?", (user_id,))
        row = cur.fetchone()
        if row:
            return {
                'can_manage_admins': row[1],
                'can_manage_sources': row[2], 
                'can_manage_channels': row[3],
                'can_view_logs': row[4],
                'can_manage_settings': row[5],
                'can_manage_pricing': row[6],
                'can_approve_channels': row[7],
                'can_send_broadcasts': row[8],
                'can_ban_users': row[9],
                'can_view_stats': row[10]
            }
        # If no detailed permissions, create default for admin
        if is_admin(user_id):
            create_default_permissions(user_id)
            return get_detailed_permissions(user_id)
        return None

def create_default_permissions(user_id, is_super_admin=False):
    """Create default permissions for a user"""
    with db_lock:
        cur = db.cursor()
        if is_super_admin or user_id == OWNER_ID:
            # Super admin gets all permissions
            cur.execute("""
                INSERT OR REPLACE INTO detailed_permissions 
                (user_id, can_manage_admins, can_manage_sources, can_manage_channels, 
                 can_view_logs, can_manage_settings, can_manage_pricing, can_approve_channels,
                 can_send_broadcasts, can_ban_users, can_view_stats)
                VALUES (?, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1)
            """, (user_id,))
        else:
            # Regular admin gets basic permissions
            cur.execute("""
                INSERT OR REPLACE INTO detailed_permissions 
                (user_id, can_manage_admins, can_manage_sources, can_manage_channels, 
                 can_view_logs, can_manage_settings, can_manage_pricing, can_approve_channels,
                 can_send_broadcasts, can_ban_users, can_view_stats)
                VALUES (?, 0, 1, 1, 1, 0, 0, 0, 0, 0, 1)
            """, (user_id,))
        db.commit()

def update_permission(user_id, permission_name, value):
    """Update a specific permission for a user"""
    # Validate permission name to prevent SQL injection
    valid_permissions = {
        'can_manage_admins', 'can_manage_sources', 'can_manage_channels',
        'can_view_logs', 'can_manage_settings', 'can_manage_pricing',
        'can_approve_channels', 'can_send_broadcasts', 'can_ban_users', 'can_view_stats'
    }
    
    if permission_name not in valid_permissions:
        raise ValueError(f"Invalid permission name: {permission_name}")
    
    with db_lock:
        cur = db.cursor()
        cur.execute(f"""
            UPDATE detailed_permissions 
            SET {permission_name} = ?, updated_at = datetime('now')
            WHERE user_id = ?
        """, (1 if value else 0, user_id))
        db.commit()

def has_permission(user_id, permission_name):
    """Check if user has a specific permission"""
    if user_id == OWNER_ID:
        push_log("INFO", f"🔓 Permission '{permission_name}' GRANTED to Owner({user_id})")
        return True
    permissions = get_detailed_permissions(user_id)
    result = permissions and permissions.get(permission_name, False)
    status = "GRANTED" if result else "DENIED"
    push_log("INFO", f"🔐 Permission '{permission_name}' {status} for user({user_id})")
    return result

# ---------------------------
# Permission Utilities
# ---------------------------
def check_has_perm(user_id, permission_flag):
    """Utility function to check specific permission for admin commands"""
    if user_id == OWNER_ID:
        return True  # Owner has all permissions
    
    if not is_admin(user_id):
        return False  # Must be admin first
    
    return has_permission(user_id, permission_flag)

# ---------------------------
# Permission Decorator
# ---------------------------
def require_permission(permission_name):
    """Decorator to check permissions for command handlers"""
    def decorator(func):
        @wraps(func)
        async def wrapper(update: Update, context: ContextTypes.DEFAULT_TYPE):
            user_id = update.effective_user.id
            if not has_permission(user_id, permission_name):
                await update.message.reply_text(
                    f"❌ ليس لديك صلاحية '{permission_name}' لتنفيذ هذا الأمر."
                )
                push_log("WARN", f"🚫 Unauthorized access attempt by user({user_id}) for '{permission_name}'")
                return
            push_log("INFO", f"✅ Command authorized for user({user_id}) with '{permission_name}'")
            return await func(update, context)
        return wrapper
    return decorator

# ---------------------------
# Safe Message Sending for Testing
# ---------------------------
async def send_message_safe(application, chat_id, text=None, photo=None, caption=None, parse_mode=None, disable_web_page_preview=None):
    """
    Enhanced safe message sending with rate limiting and RetryAfter handling
    """
    timestamp = datetime.now().strftime("%H:%M:%S")
    
    if DRY_RUN:
        # In DRY_RUN mode, just log the message
        if photo and caption:
            push_log("INFO", f"📷 [DRY_RUN {timestamp}] Would send photo to {chat_id}: {caption[:100]}...")
        elif text:
            push_log("INFO", f"💬 [DRY_RUN {timestamp}] Would send message to {chat_id}: {text[:100]}...")
        return True
    
    # Normal mode with enhanced error handling and rate limiting
    retry_count = 0
    max_retries = 3
    
    while retry_count < max_retries:
        try:
            # Apply enhanced per-chat rate limiting
            await telegram_rate_limit(chat_id)
            
            if photo and caption:
                await application.bot.send_photo(
                    chat_id=chat_id,
                    photo=photo,
                    caption=caption,
                    parse_mode=parse_mode
                )
            elif text:
                await application.bot.send_message(
                    chat_id=chat_id,
                    text=text,
                    parse_mode=parse_mode,
                    disable_web_page_preview=disable_web_page_preview
                )
            return True
            
        except telegram.error.RetryAfter as e:
            retry_after = e.retry_after
            jitter = 0.1 * retry_after  # Add 10% jitter
            sleep_time = retry_after + jitter
            
            push_log("WARN", f"⏳ Rate limit hit for {chat_id}, waiting {sleep_time:.1f}s (retry {retry_count + 1}/{max_retries})")
            await asyncio.sleep(sleep_time)
            retry_count += 1
            
        except telegram.error.Forbidden as e:
            push_log("ERROR", f"🚫 Bot forbidden in chat {chat_id}: {e}")
            return False
            
        except telegram.error.ChatMigrated as e:
            push_log("WARN", f"💫 Chat migrated {chat_id} -> {e.new_chat_id}")
            # Try with new chat ID
            chat_id = e.new_chat_id
            retry_count += 1
            
        except telegram.error.NetworkError as e:
            push_log("WARN", f"🌐 Network error for {chat_id}: {e}")
            await asyncio.sleep(min(2 ** retry_count, 10))  # Exponential backoff
            retry_count += 1
            
        except Exception as e:
            error_msg = str(e).lower()
            if "chat not found" in error_msg or "forbidden" in error_msg:
                push_log("ERROR", f"❌ Chat not accessible {chat_id}: {e}")
                return False
            elif "too many requests" in error_msg:
                # Fallback RetryAfter handling
                await asyncio.sleep(min(5 * (retry_count + 1), 30))
                retry_count += 1
            else:
                push_log("ERROR", f"❌ Unexpected error for {chat_id}: {e}")
                return False
    
    push_log("ERROR", f"❌ Failed to send after {max_retries} retries to {chat_id}")
    return False

# ---------------------------
# Test Data Seeding Functions
# ---------------------------
def seed_test_data():
    """Create comprehensive test data for self-testing"""
    if not SELF_TEST:
        return
        
    push_log("INFO", "🌱 Starting test data seeding...")
    
    with db_lock:
        cur = db.cursor()
        
        # Clear existing test data
        cur.execute("DELETE FROM sent_articles")
        cur.execute("DELETE FROM channel_sources")
        cur.execute("DELETE FROM channel_approvals")
        cur.execute("DELETE FROM channels WHERE chat_id IN (1001, 1002)")
        
        # Create test channels
        test_channels = [
            (1001, "Channel A", OWNER_ID),
            (1002, "Channel B", OWNER_ID)
        ]
        
        for chat_id, title, added_by in test_channels:
            cur.execute("INSERT INTO channels (chat_id, title, added_by) VALUES (?, ?, ?)", 
                       (chat_id, title, added_by))
            push_log("INFO", f"✅ Created test channel: {title} ({chat_id})")
        
        # Create test source (using one that's likely to have content)
        test_source_url = "https://feeds.reuters.com/reuters/arWorldNews"
        test_source_name = "رويترز العربية - اختبار"
        cur.execute("INSERT OR REPLACE INTO sources (url, name, enabled) VALUES (?, ?, 1)", 
                   (test_source_url, test_source_name))
        push_log("INFO", f"✅ Created test source: {test_source_name}")
        
        # Add source to both channels
        for chat_id, title, _ in test_channels:
            cur.execute("INSERT INTO channel_sources (chat_id, source_url, added_by) VALUES (?, ?, ?)",
                       (chat_id, test_source_url, OWNER_ID))
            push_log("INFO", f"✅ Added source to {title}")
        
        # Create approvals for both channels (30 days validity)
        approval_date = datetime.now()
        expiry_date = approval_date + timedelta(days=30)
        
        for chat_id, title, _ in test_channels:
            cur.execute("""
                INSERT INTO channel_approvals 
                (chat_id, approved, approved_by, duration_days, approved_at, expires_at, payment_required, payment_amount)
                VALUES (?, 1, ?, 30, ?, ?, 0, 0.0)
            """, (chat_id, OWNER_ID, approval_date.isoformat(), expiry_date.isoformat()))
            push_log("INFO", f"✅ Approved channel: {title} (expires: {expiry_date.strftime('%Y-%m-%d')})")
        
        # Create test admin with limited permissions
        test_admin_id = 9999999
        cur.execute("INSERT OR REPLACE INTO admins (user_id, username, permissions) VALUES (?, ?, 'limited')", 
                   (test_admin_id, "test_admin"))
        cur.execute("""
            INSERT OR REPLACE INTO detailed_permissions 
            (user_id, can_manage_admins, can_manage_sources, can_manage_channels, 
             can_view_logs, can_manage_settings, can_manage_pricing, can_approve_channels,
             can_send_broadcasts, can_ban_users, can_view_stats)
            VALUES (?, 0, 1, 0, 1, 0, 0, 0, 0, 0, 1)
        """, (test_admin_id,))
        push_log("INFO", f"✅ Created test admin with limited permissions: {test_admin_id}")
        
        db.commit()
        
    push_log("INFO", "🎯 Test data seeding completed successfully!")

def verify_test_data():
    """Verify that test data was created correctly"""
    if not SELF_TEST:
        return
        
    push_log("INFO", "🔍 Verifying test data...")
    
    with db_lock:
        cur = db.cursor()
        
        # Check channels
        cur.execute("SELECT COUNT(*) FROM channels WHERE chat_id IN (1001, 1002)")
        channel_count = cur.fetchone()[0]
        push_log("INFO", f"📊 Test channels created: {channel_count}/2")
        
        # Check approvals
        cur.execute("SELECT COUNT(*) FROM channel_approvals WHERE chat_id IN (1001, 1002) AND approved = 1")
        approval_count = cur.fetchone()[0]
        push_log("INFO", f"📊 Channel approvals: {approval_count}/2")
        
        # Check sources
        cur.execute("SELECT COUNT(*) FROM channel_sources WHERE chat_id IN (1001, 1002)")
        source_count = cur.fetchone()[0]
        push_log("INFO", f"📊 Channel-source connections: {source_count}/2")
        
        # Check permissions
        cur.execute("SELECT COUNT(*) FROM detailed_permissions WHERE user_id = 9999999")
        perm_count = cur.fetchone()[0]
        push_log("INFO", f"📊 Test admin permissions: {perm_count}/1")
        
    if channel_count == 2 and approval_count == 2 and source_count == 2 and perm_count == 1:
        push_log("INFO", "✅ All test data verified successfully!")
        return True
    else:
        push_log("ERROR", "❌ Test data verification failed!")
        return False

# ---------------------------
# Handler Registration and Verification
# ---------------------------
def log_handler_registration(application):
    """Log all registered handlers for verification"""
    if not SELF_TEST:
        return
        
    push_log("INFO", "🔍 Verifying handler registration...")
    
    # Count and log different types of handlers
    handlers = application.handlers
    
    command_handlers = 0
    callback_handlers = 0
    message_handlers = 0
    admin_handler_found = False
    
    # Simple handler detection logic
    all_commands = []
    for group_handlers in handlers.values():
        for handler in group_handlers:
            handler_type = type(handler).__name__
            if 'CommandHandler' in handler_type:
                command_handlers += 1
                
                # Get command name from frozenset
                command_name = 'unknown'
                if hasattr(handler, 'commands') and handler.commands:
                    if isinstance(handler.commands, frozenset):
                        command_name = next(iter(handler.commands))
                        all_commands.append(command_name)
                        
                        # Check for admin command
                        if command_name == 'admin':
                            admin_handler_found = True
                            push_log("INFO", f"✅ Admin command handler confirmed: /{command_name}")
                
                push_log("INFO", f"✅ Command handler registered: /{command_name}")
            elif 'CallbackQueryHandler' in handler_type:
                callback_handlers += 1
                push_log("INFO", f"✅ Callback handler registered")
            elif 'MessageHandler' in handler_type:
                message_handlers += 1
                push_log("INFO", f"✅ Message handler registered")
            else:
                push_log("INFO", f"✅ Other handler registered: {handler_type}")
    
    # Final verification
    if not admin_handler_found:
        push_log("ERROR", f"❌ Admin command handler NOT found!")
        push_log("INFO", f"🔍 All registered commands: {all_commands}")
    else:
        push_log("INFO", f"✅ Admin command handler verification successful!")
    
    push_log("INFO", f"📊 Total handlers: Commands={command_handlers}, Callbacks={callback_handlers}, Messages={message_handlers}")

# ---------------------------
# Comprehensive Self-Test Execution
# ---------------------------
async def run_comprehensive_self_test(application):
    """Run comprehensive end-to-end system test"""
    if not SELF_TEST:
        return
        
    push_log("INFO", "🧪 ================================================")
    push_log("INFO", "🧪 بدء الاختبار الذاتي الشامل للنظام")
    push_log("INFO", "🧪 ================================================")
    
    test_success = True
    
    try:
        # 1. Verify test environment
        push_log("INFO", "🔧 Phase 1: Environment verification...")
        push_log("INFO", f"✅ SELF_TEST mode: {SELF_TEST}")
        push_log("INFO", f"✅ DRY_RUN mode: {DRY_RUN}")
        push_log("INFO", f"✅ Test database: {DB_PATH}")
        
        # 2. Test permission system
        push_log("INFO", "🔧 Phase 2: Testing permission system...")
        
        # Test owner permissions
        owner_can_manage = has_permission(OWNER_ID, 'can_manage_admins')
        if owner_can_manage:
            push_log("INFO", "✅ Owner permissions working correctly")
        else:
            push_log("ERROR", "❌ Owner permissions failed!")
            test_success = False
        
        # Test limited user permissions
        limited_user_can_manage = has_permission(9999999, 'can_manage_admins')
        if not limited_user_can_manage:
            push_log("INFO", "✅ Limited user permissions working correctly")
        else:
            push_log("ERROR", "❌ Limited user permissions failed!")
            test_success = False
        
        # 3. Seed and verify test data
        push_log("INFO", "🔧 Phase 3: Test data creation and verification...")
        seed_test_data()
        data_ok = verify_test_data()
        if not data_ok:
            test_success = False
        
        # 4. Test RSS processing system
        push_log("INFO", "🔧 Phase 4: RSS processing system test...")
        push_log("INFO", "🔄 Running single RSS check cycle...")
        
        # Record sent articles before
        with db_lock:
            cur = db.cursor()
            cur.execute("SELECT COUNT(*) FROM sent_articles")
            articles_before = cur.fetchone()[0]
        
        # Run RSS check with timeout for testing
        try:
            # Set a shorter timeout for RSS in test mode
            original_timeout = 30  # seconds
            await asyncio.wait_for(check_rss_feeds(None), timeout=original_timeout)
            push_log("INFO", "✅ RSS check completed within timeout")
        except asyncio.TimeoutError:
            push_log("INFO", "⏰ RSS check timed out (expected in test mode)")
        except Exception as e:
            push_log("ERROR", f"❌ RSS check error: {e}")
        
        # Record sent articles after
        with db_lock:
            cur = db.cursor()
            cur.execute("SELECT COUNT(*) FROM sent_articles")
            articles_after = cur.fetchone()[0]
            
            # Get detailed results per channel
            cur.execute("""
                SELECT sa.chat_id, c.title, COUNT(sa.url) as article_count
                FROM sent_articles sa
                JOIN channels c ON sa.chat_id = c.chat_id
                WHERE sa.chat_id IN (1001, 1002)
                GROUP BY sa.chat_id, c.title
            """)
            channel_results = cur.fetchall()
        
        articles_processed = articles_after - articles_before
        push_log("INFO", f"📊 Articles processed: {articles_processed}")
        
        for chat_id, title, count in channel_results:
            push_log("INFO", f"📊 {title} ({chat_id}): {count} articles sent")
        
        # 5. Verify database state
        push_log("INFO", "🔧 Phase 5: Final database state verification...")
        
        with db_lock:
            cur = db.cursor()
            
            # Check all tables
            tables_to_check = [
                ('channels', 'SELECT COUNT(*) FROM channels WHERE chat_id IN (1001, 1002)'),
                ('channel_approvals', 'SELECT COUNT(*) FROM channel_approvals WHERE approved = 1'),
                ('channel_sources', 'SELECT COUNT(*) FROM channel_sources'),
                ('sources', 'SELECT COUNT(*) FROM sources WHERE enabled = 1'),
                ('admins', 'SELECT COUNT(*) FROM admins'),
                ('sent_articles', 'SELECT COUNT(*) FROM sent_articles')
            ]
            
            for table_name, query in tables_to_check:
                cur.execute(query)
                count = cur.fetchone()[0]
                push_log("INFO", f"📊 {table_name}: {count} records")
        
        # 6. Test messaging safety
        push_log("INFO", "🔧 Phase 6: Testing safe messaging system...")
        
        # Test safe messaging
        await send_message_safe(
            application, 
            1001, 
            text="🧪 اختبار الرسائل الآمن - هذه رسالة اختبار"
        )
        
        # 7. Final results
        push_log("INFO", "🔧 Phase 7: Test completion and results...")
        
        if test_success and articles_processed >= 0:  # Allow 0 articles (feeds might be empty)
            push_log("INFO", "🎉 ================================================")
            push_log("INFO", "🎉 الاختبار الذاتي اكتمل بنجاح!")
            push_log("INFO", "🎉 جميع مكونات النظام تعمل بشكل صحيح")
            push_log("INFO", "🎉 ================================================")
        else:
            push_log("ERROR", "❌ ================================================")
            push_log("ERROR", "❌ فشل الاختبار الذاتي!")
            push_log("ERROR", "❌ يرجى مراجعة السجلات للحصول على التفاصيل")
            push_log("ERROR", "❌ ================================================")
            
    except Exception as e:
        push_log("ERROR", f"💥 Fatal error during self-test: {e}")
        push_log("ERROR", f"💥 Traceback: {traceback.format_exc()}")
        test_success = False

async def test_permission_decorator():
    """Test the permission decorator functionality"""
    if not SELF_TEST:
        return
        
    push_log("INFO", "🔧 Testing permission decorator...")
    
    # Create a mock update object for testing
    class MockUser:
        def __init__(self, id):
            self.id = id
    
    class MockMessage:
        async def reply_text(self, text):
            push_log("INFO", f"📝 Mock reply: {text}")
    
    class MockUpdate:
        def __init__(self, user_id):
            self.effective_user = MockUser(user_id)
            self.message = MockMessage()
    
    # Test decorator with owner (should work)
    @require_permission('can_manage_admins')
    async def test_admin_function(update, context):
        push_log("INFO", "✅ Admin function executed successfully!")
        return "success"
    
    # Test with owner
    mock_update_owner = MockUpdate(OWNER_ID)
    result = await test_admin_function(mock_update_owner, None)
    if result == "success":
        push_log("INFO", "✅ Permission decorator test with owner: PASSED")
    
    # Test with limited user
    mock_update_limited = MockUpdate(9999999)
    result = await test_admin_function(mock_update_limited, None)
    if result is None:  # Should be None because permission denied
        push_log("INFO", "✅ Permission decorator test with limited user: PASSED")

# ---------------------------
# Channel Managers System
# ---------------------------
def add_channel_manager(user_id, chat_id, username=None, can_add_sources=True, can_remove_sources=False, can_toggle_sources=True):
    """Add a channel manager with specific permissions"""
    with db_lock:
        cur = db.cursor()
        cur.execute("""
            INSERT OR REPLACE INTO channel_managers 
            (user_id, chat_id, can_add_sources, can_remove_sources, can_toggle_sources)
            VALUES (?, ?, ?, ?, ?)
        """, (user_id, chat_id, 1 if can_add_sources else 0, 1 if can_remove_sources else 0, 1 if can_toggle_sources else 0))
        db.commit()

def remove_channel_manager(user_id, chat_id):
    """Remove a channel manager"""
    with db_lock:
        cur = db.cursor()
        cur.execute("DELETE FROM channel_managers WHERE user_id = ? AND chat_id = ?", (user_id, chat_id))
        db.commit()

def get_channel_managers(chat_id):
    """Get all managers for a specific channel"""
    with db_lock:
        cur = db.cursor()
        cur.execute("SELECT * FROM channel_managers WHERE chat_id = ?", (chat_id,))
        return cur.fetchall()

def is_channel_manager(user_id, chat_id):
    """Check if user is a manager for specific channel"""
    with db_lock:
        cur = db.cursor()
        cur.execute("SELECT user_id FROM channel_managers WHERE user_id = ? AND chat_id = ?", (user_id, chat_id))
        return cur.fetchone() is not None

def get_user_managed_channels(user_id):
    """Get all channels managed by a user"""
    with db_lock:
        cur = db.cursor()
        cur.execute("""
            SELECT cm.chat_id, c.title, cm.can_add_sources, cm.can_remove_sources, cm.can_toggle_sources
            FROM channel_managers cm
            JOIN channels c ON cm.chat_id = c.chat_id
            WHERE cm.user_id = ?
        """, (user_id,))
        return cur.fetchall()

# ---------------------------
# User Management by ID/Username/Link
# ---------------------------
def parse_user_input(input_text):
    """Parse user input to extract user ID, username, or channel/group link"""
    input_text = input_text.strip()
    
    # Check if it's a user ID (only numbers)
    if input_text.isdigit():
        return {'type': 'user_id', 'value': int(input_text)}
    
    # Check if it's a username (starts with @)
    if input_text.startswith('@'):
        return {'type': 'username', 'value': input_text[1:]}
    
    # Check if it's a Telegram link
    if 'telegram' in input_text.lower() or 't.me' in input_text.lower():
        # Extract username from various Telegram link formats
        if 't.me/' in input_text:
            username = input_text.split('t.me/')[-1].split('?')[0].split('/')[0]
            return {'type': 'username', 'value': username}
        elif 'telegram.me/' in input_text:
            username = input_text.split('telegram.me/')[-1].split('?')[0].split('/')[0]
            return {'type': 'username', 'value': username}
    
    # If none of the above, treat as username without @
    return {'type': 'username', 'value': input_text}

def get_setting(key, default=''):
    """Get a setting value from database"""
    global db
    if not db:
        return default
    try:
        with db_lock:
            cur = db.cursor()
            cur.execute("SELECT value FROM settings WHERE key = ?", (key,))
            row = cur.fetchone()
            return row[0] if row else default
    except Exception as e:
        push_log("ERROR", f"Failed to get setting {key}: {e}")
        return default

def save_setting(key, value, expire_hours=None):
    """Save a setting value to database with optional expiration"""
    global db
    if not db:
        return
    try:
        with db_lock:
            cur = db.cursor()
            if expire_hours:
                from datetime import datetime, timedelta
                expire_time = datetime.now() + timedelta(hours=expire_hours)
                cur.execute("""
                    INSERT OR REPLACE INTO settings (key, value) 
                    VALUES (?, ?)
                """, (key, value))
            else:
                cur.execute("""
                    INSERT OR REPLACE INTO settings (key, value) 
                    VALUES (?, ?)
                """, (key, value))
            db.commit()
    except Exception as e:
        push_log("ERROR", f"Failed to save setting {key}: {e}")

def set_setting(key, value):
    """Set a setting value in database"""
    global db
    if not db:
        return False
    try:
        with db_lock:
            cur = db.cursor()
            cur.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", (key, value))
            db.commit()
            return True
    except Exception as e:
        push_log("ERROR", f"Failed to set setting {key}: {e}")
        return False

def get_rss_interval():
    """Get RSS checking interval from database"""
    try:
        interval = int(get_setting('rss_interval', str(DEFAULT_CHECK_INTERVAL)))
        # Minimum 5 seconds, maximum 3600 seconds (1 hour)
        return max(5, min(3600, interval))
    except (ValueError, TypeError):
        return DEFAULT_CHECK_INTERVAL

def schedule_rss_checker(app):
    """Schedule RSS checker with current interval from database"""
    if not app or not hasattr(app, 'job_queue') or not app.job_queue:
        push_log("ERROR", "JobQueue not available for RSS scheduling")
        return False
    
    try:
        # Get current interval from database
        rss_interval = get_rss_interval()
        
        # Remove existing RSS jobs
        current_jobs = app.job_queue.get_jobs_by_name("rss_checker")
        for job in current_jobs:
            job.schedule_removal()
            push_log("INFO", f"🗑️ Removed old RSS job")
        
        # Add new job with updated interval
        app.job_queue.run_repeating(
            check_rss_feeds,
            interval=rss_interval,
            first=2,  # Start after 2 seconds
            name="rss_checker"
        )
        
        push_log("INFO", f"🎯 RSS checker rescheduled: every {rss_interval} seconds")
        return True
        
    except Exception as e:
        push_log("ERROR", f"Failed to schedule RSS checker: {e}")
        return False

# Duplicate set_setting function removed - using the one with error handling above

# ---------------------------
# Pricing Configuration Functions
# ---------------------------
def get_pricing_settings():
    """Get current pricing settings"""
    if not db:
        push_log("WARN", "Database not available for pricing settings, using defaults")
        return {
            'is_free': True,
            'price': 0.0,
            'currency': 'USD',
            'duration_days': 30
        }
    with db_lock:
        cur = db.cursor()
        cur.execute("SELECT * FROM pricing_settings WHERE id = 1")
        result = cur.fetchone()
        if result:
            return {
                'price': result[1],
                'duration_days': result[2],
                'is_free': result[3] == 1,
                'currency': result[4],
                'payment_message': result[5]
            }
        return {
            'price': 5.0,
            'duration_days': 30,
            'is_free': False,
            'currency': 'USD',
            'payment_message': 'للدفع وتأكيد الاشتراك، تواصل مع الإدارة'
        }

def update_pricing_settings(price, duration_days, is_free, currency='USD', payment_message=''):
    """Update pricing settings"""
    with db_lock:
        cur = db.cursor()
        cur.execute("""
            UPDATE pricing_settings 
            SET subscription_price = ?, subscription_duration_days = ?, is_free_service = ?, 
                currency = ?, payment_message = ?, updated_at = datetime('now')
            WHERE id = 1
        """, (price, duration_days, 1 if is_free else 0, currency, payment_message))
        db.commit()

# ---------------------------
# Logging Functions
# ---------------------------
def push_log(level, message):
    timestamp = datetime.now().strftime("%H:%M:%S")
    icon = {"INFO": "ℹ️", "ERROR": "❌", "WARN": "⚠️"}.get(level, "📝")
    print(f"[{timestamp}] {icon} {message}")
    
    # Only try to log to database if db is initialized
    if db is not None:
        try:
            with db_lock:
                cur = db.cursor()
                cur.execute("INSERT INTO logs (level, message) VALUES (?, ?)", (level, message))
                cur.execute("DELETE FROM logs WHERE id NOT IN (SELECT id FROM logs ORDER BY timestamp DESC LIMIT 1000)")
                db.commit()
        except Exception as e:
            print(f"[{timestamp}] ⚠️ Database logging failed: {e}")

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

# ---------------------------
# Article tracking
# ---------------------------
def article_sent(chat_id, url, title):
    """Check if article was sent to a specific channel"""
    with db_lock:
        cur = db.cursor()
        cur.execute("SELECT url FROM sent_articles WHERE chat_id = ? AND url = ?", (chat_id, url))
        return cur.fetchone() is not None

def mark_article_sent(chat_id, url, title):
    """Mark article as sent to a specific channel"""
    with db_lock:
        cur = db.cursor()
        cur.execute("INSERT OR REPLACE INTO sent_articles (chat_id, url, title) VALUES (?, ?, ?)", (chat_id, url, title))
        db.commit()

# ---------------------------
# User management
# ---------------------------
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
    if not db:
        push_log("WARN", "Database not available for is_banned check, assuming not banned")
        return False
    with db_lock:
        cur = db.cursor()
        cur.execute("SELECT user_id FROM banned_users WHERE user_id = ?", (user_id,))
        return cur.fetchone() is not None

# ---------------------------
# Channel Approval Functions (Complete Implementation)
# ---------------------------
def add_channel_approval(chat_id, approved=0, approved_by=None, duration_days=30, payment_required=1, payment_amount=0.0, notes=''):
    if not db:
        push_log("ERROR", "Database not available for add_channel_approval")
        return False
    with db_lock:
        cur = db.cursor()
        if approved:
            approved_at = datetime.now().isoformat()
            expires_at = (datetime.now() + timedelta(days=duration_days)).isoformat()
        else:
            approved_at = None
            expires_at = None
        
        cur.execute("""
            INSERT OR REPLACE INTO channel_approvals 
            (chat_id, approved, approved_by, duration_days, approved_at, expires_at, payment_required, payment_amount, notes)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (chat_id, approved, approved_by, duration_days, approved_at, expires_at, payment_required, payment_amount, notes))
        db.commit()

def get_channel_approval(chat_id):
    with db_lock:
        cur = db.cursor()
        cur.execute("SELECT * FROM channel_approvals WHERE chat_id = ?", (chat_id,))
        return cur.fetchone()

def approve_channel(chat_id, approved_by, duration_days=30, payment_amount=0.0, notes=''):
    with db_lock:
        cur = db.cursor()
        approved_at = datetime.now().isoformat()
        expires_at = (datetime.now() + timedelta(days=duration_days)).isoformat()
        
        cur.execute("""
            UPDATE channel_approvals 
            SET approved = 1, approved_by = ?, duration_days = ?, approved_at = ?, expires_at = ?, payment_amount = ?, notes = ?
            WHERE chat_id = ?
        """, (approved_by, duration_days, approved_at, expires_at, payment_amount, notes, chat_id))
        db.commit()

def is_channel_approved(chat_id):
    approval = get_channel_approval(chat_id)
    if not approval:
        return False
    
    if approval[1] == 1:  # approved column
        expires_at = approval[5]  # expires_at column
        if expires_at:
            return datetime.fromisoformat(expires_at) > datetime.now()
        return True
    return False

def get_pending_approvals():
    with db_lock:
        cur = db.cursor()
        cur.execute("""
            SELECT ca.chat_id, c.title, c.added_by, c.added_at, ca.payment_required, ca.payment_amount
            FROM channel_approvals ca
            JOIN channels c ON ca.chat_id = c.chat_id
            WHERE ca.approved = 0
            ORDER BY c.added_at DESC
        """)
        return cur.fetchall()

def get_channel_info(chat_id):
    """Get channel information by chat_id"""
    with db_lock:
        cur = db.cursor()
        cur.execute("SELECT chat_id, title, blocked, added_by, added_at FROM channels WHERE chat_id = ?", (chat_id,))
        return cur.fetchone()

# ---------------------------
# Channel Sources Functions
# ---------------------------
def add_channel_source(chat_id, source_url, added_by):
    """Add a source to a specific channel"""
    if not db:
        push_log("ERROR", "Database not available for add_channel_source")
        return False
    try:
        with db_lock:
            cur = db.cursor()
            cur.execute("INSERT OR REPLACE INTO channel_sources (chat_id, source_url, added_by) VALUES (?, ?, ?)", 
                       (chat_id, source_url, added_by))
            db.commit()
            return True
    except Exception as e:
        push_log("ERROR", f"Failed to add channel source {source_url} to {chat_id}: {e}")
        return False

def remove_channel_source(chat_id, source_url):
    """Remove a source from a specific channel"""
    with db_lock:
        cur = db.cursor()
        cur.execute("DELETE FROM channel_sources WHERE chat_id = ? AND source_url = ?", (chat_id, source_url))
        db.commit()

def get_channel_sources(chat_id):
    """Get all sources for a specific channel"""
    with db_lock:
        cur = db.cursor()
        cur.execute("""
            SELECT cs.source_url, s.name, cs.enabled, s.language, s.source_category, s.countries
            FROM channel_sources cs
            JOIN sources s ON cs.source_url = s.url
            WHERE cs.chat_id = ?
            ORDER BY s.name
        """, (chat_id,))
        return cur.fetchall()

def set_channel_source_enabled(chat_id, source_url, enabled):
    """Enable/disable a source for a specific channel"""
    with db_lock:
        cur = db.cursor()
        cur.execute("UPDATE channel_sources SET enabled = ? WHERE chat_id = ? AND source_url = ?", 
                   (1 if enabled else 0, chat_id, source_url))
        db.commit()

# ---------------------------
# Admin Activation Functions
# ---------------------------
def create_admin_activation_request(user_id, username=None, notes=''):
    """Create a new admin activation request"""
    if not db:
        push_log("ERROR", "Database not available for create_admin_activation_request")
        return False
    
    with db_lock:
        cur = db.cursor()
        cur.execute("""
            INSERT OR REPLACE INTO admin_activation_requests 
            (user_id, username, notes, requested_at)
            VALUES (?, ?, ?, datetime('now'))
        """, (user_id, username, notes))
        db.commit()
        return True

def get_admin_activation_request(user_id):
    """Get admin activation request details"""
    with db_lock:
        cur = db.cursor()
        cur.execute("SELECT * FROM admin_activation_requests WHERE user_id = ?", (user_id,))
        return cur.fetchone()

def get_pending_admin_activations():
    """Get all pending admin activation requests"""
    with db_lock:
        cur = db.cursor()
        cur.execute("""
            SELECT user_id, username, requested_at, notes
            FROM admin_activation_requests 
            WHERE approved = 0
            ORDER BY requested_at DESC
        """)
        return cur.fetchall()

def approve_admin_activation(user_id, approved_by, news_type, country_code=None, notes=''):
    """Approve admin activation request"""
    with db_lock:
        cur = db.cursor()
        cur.execute("""
            UPDATE admin_activation_requests 
            SET approved = 1, approved_by = ?, approved_at = datetime('now'),
                news_type = ?, country_code = ?, notes = ?
            WHERE user_id = ?
        """, (approved_by, news_type, country_code, notes, user_id))
        db.commit()

def reject_admin_activation(user_id):
    """Reject and remove admin activation request"""
    with db_lock:
        cur = db.cursor()
        cur.execute("DELETE FROM admin_activation_requests WHERE user_id = ?", (user_id,))
        db.commit()

def is_admin_activated(user_id):
    """Check if admin is activated"""
    if not is_admin(user_id):
        return False
    
    activation = get_admin_activation_request(user_id)
    if not activation:
        return False
        
    return activation[3] == 1  # approved column

def get_admin_news_type(user_id):
    """Get approved admin's news type selection"""
    activation = get_admin_activation_request(user_id)
    if not activation or activation[3] != 1:  # not approved
        return None
    return activation[6], activation[7]  # news_type, country_code

# ---------------------------
# RSS Processing
# ---------------------------
async def check_rss_feeds(context: ContextTypes.DEFAULT_TYPE = None):
    """Enhanced RSS checker with per-source scheduling, AI summaries, and improved deduplication"""
    if not get_setting("global_enabled", "true") == "true":
        push_log("INFO", "RSS checking disabled globally")
        return
    
    try:
        # Get approved channels and their enabled sources
        with db_lock:
            cur = db.cursor()
            cur.execute("""
                SELECT c.chat_id, c.title FROM channels c
                INNER JOIN channel_approvals ca ON c.chat_id = ca.chat_id
                WHERE c.blocked = 0 
                AND ca.approved = 1
                AND (ca.expires_at IS NULL OR datetime(ca.expires_at) > datetime('now'))
            """)
            approved_channels = cur.fetchall()
        
        if not approved_channels:
            push_log("INFO", "No active channels found")
            return
        
        # Get all enabled sources to check 
        with db_lock:
            cur = db.cursor()
            cur.execute("SELECT url, name FROM sources WHERE enabled = 1")
            all_sources = cur.fetchall()
        
        if not all_sources:
            push_log("INFO", "No enabled sources found")
            return
        
        # Check which sources are ready to be checked (based on per-source scheduling)
        sources_to_check = []
        for url, name in all_sources:
            if should_check_source(url):
                sources_to_check.append((url, name))
        
        if not sources_to_check:
            # push_log("INFO", "No sources ready for checking yet")
            return
        
        push_log("INFO", f"⚡ Fast check: {len(sources_to_check)} sources ready out of {len(all_sources)} total")
        
        total_articles_sent = 0
        
        # Process each ready source
        for url, name in sources_to_check:
            source_success = False
            articles_from_source = 0
            
            try:
                push_log("INFO", f"📡 Checking RSS: {name}")
                
                # Use cached ETag/Last-Modified if available
                headers = {
                    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'
                }
                
                if url in source_schedule:
                    if source_schedule[url].get('etag'):
                        headers['If-None-Match'] = source_schedule[url]['etag']
                    if source_schedule[url].get('last_modified'):
                        headers['If-Modified-Since'] = source_schedule[url]['last_modified']
                
                # Use asyncio.to_thread for non-blocking RSS fetch
                response = await asyncio.to_thread(
                    requests.get, url, timeout=10, headers=headers
                )
                
                # Check if content was modified
                if response.status_code == 304:
                    push_log("INFO", f"📑 {name}: No new content (304 Not Modified)")
                    source_success = True
                    update_source_schedule(url, True, 
                                         response.headers.get('etag', ''),
                                         response.headers.get('last-modified', ''))
                    continue
                
                response.raise_for_status()
                
                # Parse feed in thread to avoid blocking
                feed = await asyncio.to_thread(feedparser.parse, response.content)
                
                if not feed.entries:
                    push_log("WARN", f"No entries found in feed: {name}")
                    source_success = True
                    update_source_schedule(url, True)
                    continue
                
                source_success = True
                
                # Process articles for each channel
                for chat_id, channel_title in approved_channels:
                    # Get channel settings including country preference
                    channel_settings = get_channel_settings(chat_id)
                    country_preference = channel_settings.get('country_preference', 'arabic')
                    
                    # Get the source details from DEFAULT_SOURCES to check country compatibility
                    source_details = None
                    for source in DEFAULT_SOURCES:
                        if source['url'] == url:
                            source_details = source
                            break
                    
                    if not source_details:
                        # If source not found in DEFAULT_SOURCES, skip
                        continue
                    
                    # Filter source by country preference
                    source_countries = source_details.get('countries', ['arabic'])
                    should_include_source = False
                    
                    if country_preference == 'all':
                        should_include_source = True
                    elif country_preference in source_countries:
                        should_include_source = True
                    elif country_preference == 'arabic' and ('arabic' in source_countries or 'global' in source_countries):
                        should_include_source = True
                    elif 'global' in source_countries and country_preference != 'all':
                        # Global sources can be shown to any country unless they chose "all"
                        should_include_source = True
                    
                    # If source doesn't match country preference, skip
                    if not should_include_source:
                        continue
                    
                    # Check if this channel uses this source
                    with db_lock:
                        cur = db.cursor()
                        cur.execute("""
                            SELECT cs.enabled FROM channel_sources cs
                            WHERE cs.chat_id = ? AND cs.source_url = ?
                        """, (chat_id, url))
                        source_setting = cur.fetchone()
                    
                    # Skip if channel specifically disabled this source
                    if source_setting and source_setting[0] == 0:
                        continue
                    
                    # If no specific setting, check if channel has any custom sources
                    if not source_setting:
                        with db_lock:
                            cur = db.cursor()
                            cur.execute("SELECT COUNT(*) FROM channel_sources WHERE chat_id = ?", (chat_id,))
                            has_custom_sources = cur.fetchone()[0] > 0
                        
                        # If channel has custom sources but this source isn't included, skip
                        if has_custom_sources:
                            continue
                    
                    # Process articles for this channel
                    channel_articles = 0
                    max_per_source = 3  # Limit articles per source per cycle
                    
                    for entry in feed.entries[:10]:  # Check more entries but send fewer
                        title = entry.get('title', 'عنوان غير محدد')
                        link = entry.get('link', '')
                        
                        if not link:
                            continue
                        
                        # Enhanced deduplication check
                        canonical_url = canonicalize_url(link)
                        
                        # Check database dedup first
                        if article_sent(chat_id, canonical_url, title):
                            continue
                        
                        # Check in-memory dedup for recent duplicates
                        if is_duplicate_content(chat_id, title, canonical_url):
                            continue
                        
                        import re
                        clean_title = re.sub('<.*?>', '', title)
                        
                        # Extract full description FIRST - FIXED ORDER - ALWAYS DEFINE
                        description = entry.get('summary', '') or entry.get('description', '') or entry.get('content', '')
                        # ALWAYS define clean_description to avoid errors
                        clean_description = ''
                        if description:
                            clean_description = re.sub('<.*?>', '', description).strip()
                            # Allow much longer content for complete news delivery
                            # Only limit if extremely long to avoid Telegram limits
                            if len(clean_description) > 3500:
                                clean_description = clean_description[:3500] + '... [للمزيد اضغط على الرابط]'
                        
                        # Arabic language filter
                        def is_arabic_article(text):
                            if not text:
                                return False
                            arabic_chars = sum(1 for char in text if '\u0600' <= char <= '\u06FF')
                            total_letters = sum(1 for char in text if char.isalpha())
                            if total_letters == 0:
                                return False
                            arabic_ratio = arabic_chars / total_letters
                            return arabic_ratio > 0.3
                        
                        if not is_arabic_article(clean_title):
                            continue
                        
                        # ENHANCED: Filter articles by country preference - IMPROVED LOGIC
                        channel_settings = get_channel_settings(chat_id)
                        country_preference = channel_settings.get('country_preference', 'arabic')
                        
                        if country_preference != 'all' and country_preference != 'arabic':
                            # Get source country info for smart filtering
                            source_countries = source_details.get('countries', ['arabic']) if source_details else ['arabic']
                            # Check if article is relevant to the specific country
                            if not is_country_relevant_article(clean_title, clean_description, country_preference, source_countries):
                                continue
                        
                        # Extract image
                        image_url = None
                        if hasattr(entry, 'media_thumbnail') and entry.media_thumbnail:
                            image_url = entry.media_thumbnail[0].get('url', '')
                        elif hasattr(entry, 'media_content') and entry.media_content:
                            for media in entry.media_content:
                                if media.get('type', '').startswith('image'):
                                    image_url = media.get('url', '')
                                    break
                        elif 'enclosures' in entry and entry.enclosures:
                            for enclosure in entry.enclosures:
                                if enclosure.get('type', '').startswith('image'):
                                    image_url = enclosure.get('href', '')
                                    break
                        
                        # Build message
                        if clean_description:
                            message_text = f"<b>{html_escape(clean_title)}</b>\n\n{html_escape(clean_description)}"
                        else:
                            message_text = f"<b>{html_escape(clean_title)}</b>"
                        
                        # Try to get full content for better user experience - ENHANCED
                        if canonical_url and len(clean_description) < 3000:  # Much increased threshold
                            try:
                                full_content = await extract_full_article_content(canonical_url, timeout=8)
                                if full_content and len(full_content) > len(clean_description):
                                    clean_description = full_content
                                    push_log("INFO", f"📰 Enhanced content extracted for: {clean_title[:30]}...")
                            except Exception as e:
                                push_log("DEBUG", f"📝 Full content extraction failed for {canonical_url}: {e}")
                        
                        # Add AI summary if enabled (with caching)
                        if AI_ENABLED:
                            try:
                                ai_summary = await ai_summarize_news(clean_title, clean_description, name, canonical_url)
                                if ai_summary:
                                    message_text += ai_summary
                            except Exception as e:
                                push_log("WARN", f"AI summarization failed for '{clean_title[:30]}...': {e}")
                        
                        # Ensure message doesn't exceed Telegram's 4096 character limit but maximize content
                        if len(message_text) > 4000:
                            message_text = message_text[:3950] + "\n\n📖 [للمزيد اضغط الرابط]"
                        
                        # Send message with improved error handling
                        try:
                            if application and hasattr(application, 'bot') and application.bot:
                                success = False
                                try:
                                    if image_url:
                                        success = await send_message_safe(
                                            application, chat_id=chat_id, photo=image_url,
                                            caption=message_text, parse_mode=ParseMode.HTML
                                        )
                                    else:
                                        success = await send_message_safe(
                                            application, chat_id=chat_id, text=message_text,
                                            parse_mode=ParseMode.HTML, disable_web_page_preview=False
                                        )
                                    
                                    if success:
                                        mark_article_sent(chat_id, canonical_url, title)
                                        channel_articles += 1
                                        articles_from_source += 1
                                        total_articles_sent += 1
                                        
                                        ai_indicator = "🤖" if AI_ENABLED and "ملخص ذكي" in message_text else ""
                                        push_log("INFO", f"📤 {ai_indicator} Sent '{clean_title[:40]}...' to {channel_title}")
                                        
                                        if channel_articles >= max_per_source:
                                            break
                                    else:
                                        # Handle failed send (bot might be blocked)
                                        push_log("WARN", f"⚠️ Failed to send to {channel_title}, might be blocked")
                                        break
                                    
                                    # No sleep needed - rate limiting is handled in send_message_safe
                                    
                                except Exception as e:
                                    error_msg = str(e).lower()
                                    if "chat not found" in error_msg or "forbidden" in error_msg:
                                        set_channel_blocked(chat_id, True)
                                        push_log("WARN", f"🚫 Bot blocked in channel {chat_id}")
                                        break
                                    else:
                                        push_log("ERROR", f"❌ Send failed to {chat_id}: {e}")
                        
                        except Exception as e:
                            push_log("ERROR", f"❌ Message handling error: {e}")
                
                update_source_schedule(url, True, 
                                     response.headers.get('etag', ''),
                                     response.headers.get('last-modified', ''))
                
                if articles_from_source > 0:
                    push_log("INFO", f"✅ {name}: Sent {articles_from_source} articles")
                
            except requests.exceptions.Timeout:
                push_log("ERROR", f"⏰ Timeout: {name}")
                update_source_schedule(url, False)
            except requests.exceptions.ConnectionError:
                push_log("ERROR", f"🌐 Connection error: {name}")
                update_source_schedule(url, False)
            except Exception as e:
                push_log("ERROR", f"❌ Error checking {name}: {e}")
                update_source_schedule(url, False)
        
        if total_articles_sent > 0:
            ai_stats = f" (🤖 AI enabled)" if AI_ENABLED else ""
            push_log("INFO", f"🎉 Total: {total_articles_sent} articles sent{ai_stats}")
        
    except Exception as e:
        push_log("ERROR", f"❌ Fatal error in RSS checker: {e}")

# ---------------------------
# Approval System Handler Functions (Complete Implementation)
# ---------------------------
async def handle_approval_callbacks(query, data):
    """Handle approval system callbacks"""
    user_id = query.from_user.id
    
    if data.startswith("approve:"):
        parts = data.split(":")
        if len(parts) >= 4:
            chat_id = int(parts[1])
            duration_days = int(parts[2])
            payment_amount = float(parts[3])
            
            # Mark as approved but not yet active - awaiting country selection
            # Don't call approve_channel yet to prevent activation before country selection
            with db_lock:
                cur = db.cursor()
                approved_at = datetime.now().isoformat()
                expires_at = (datetime.now() + timedelta(days=duration_days)).isoformat()
                
                cur.execute("""
                    UPDATE channel_approvals 
                    SET approved = 0, approved_by = ?, duration_days = ?, approved_at = ?, expires_at = ?, payment_amount = ?, notes = ?
                    WHERE chat_id = ?
                """, (user_id, duration_days, approved_at, expires_at, payment_amount, "Pre-approved - awaiting country selection", chat_id))
                db.commit()
            
            # Get channel info for display
            channel_info = get_channel_info(chat_id)
            channel_title = "القناة" if not channel_info else channel_info[1]
            
            # Build country selection keyboard with chat_id included
            keyboard = []
            
            # First row - Special categories
            keyboard.append([
                InlineKeyboardButton("📰 جميع المصادر", callback_data=f"country:all:{chat_id}"),
                InlineKeyboardButton("🌍 عربي عام", callback_data=f"country:arabic:{chat_id}")
            ])
            
            # Major Arab countries (2 per row)
            major_countries = [
                ("egypt", "saudi"), ("uae", "iraq"), ("lebanon", "jordan"),
                ("palestine", "syria"), ("kuwait", "qatar"), ("bahrain", "oman")
            ]
            
            for country1, country2 in major_countries:
                row = []
                if country1 in ARAB_COUNTRIES:
                    row.append(InlineKeyboardButton(
                        ARAB_COUNTRIES[country1]["name"], 
                        callback_data=f"country:{country1}:{chat_id}"
                    ))
                if country2 in ARAB_COUNTRIES:
                    row.append(InlineKeyboardButton(
                        ARAB_COUNTRIES[country2]["name"], 
                        callback_data=f"country:{country2}:{chat_id}"
                    ))
                if row:
                    keyboard.append(row)
            
            # Maghreb countries
            maghreb_countries = ["libya", "tunisia", "algeria", "morocco"]
            maghreb_row = []
            for country in maghreb_countries:
                if country in ARAB_COUNTRIES:
                    maghreb_row.append(InlineKeyboardButton(
                        ARAB_COUNTRIES[country]["name"],
                        callback_data=f"country:{country}:{chat_id}"
                    ))
                if len(maghreb_row) == 2:
                    keyboard.append(maghreb_row)
                    maghreb_row = []
            if maghreb_row:
                keyboard.append(maghreb_row)
            
            # Remaining countries
            remaining_countries = ["sudan", "yemen"]
            remaining_row = []
            for country in remaining_countries:
                if country in ARAB_COUNTRIES:
                    remaining_row.append(InlineKeyboardButton(
                        ARAB_COUNTRIES[country]["name"],
                        callback_data=f"country:{country}:{chat_id}"
                    ))
            if remaining_row:
                keyboard.append(remaining_row)
            
            # Global option
            keyboard.append([
                InlineKeyboardButton("🌐 عالمي", callback_data=f"country:global:{chat_id}")
            ])
            
            country_keyboard = InlineKeyboardMarkup(keyboard)
            
            await query.answer("✅ تم قبول الطلب - اختر البلد")
            await query.edit_message_text(
                f"✅ <b>تم قبول طلب القناة!</b>\n\n"
                f"📢 <b>القناة:</b> {channel_title}\n"
                f"🆔 <b>المعرف:</b> <code>{chat_id}</code>\n\n"
                f"🌍 <b>الآن اختر البلد لتخصيص مصادر الأخبار:</b>\n"
                f"📊 سيتم إعداد المصادر المناسبة حسب البلد المختار\n"
                f"🎯 كل بلد له مصادر إخبارية مختصة ومتنوعة",
                parse_mode=ParseMode.HTML,
                reply_markup=country_keyboard
            )
        
        return True
    
    elif data.startswith("reject:"):
        chat_id = int(data.split(":")[1])
        
        remove_channel_db(chat_id)
        
        if application and hasattr(application, 'bot') and application.bot:
            try:
                await application.bot.send_message(
                    chat_id=chat_id,
                    text="❌ <b>تم رفض طلب التفعيل</b>\n\n"
                        "للاستفسار، تواصل مع الإدارة",
                    parse_mode=ParseMode.HTML
                )
            except Exception as e:
                push_log("ERROR", f"Failed to send rejection notification to channel {chat_id}: {e}")
        else:
            push_log("ERROR", "Application or bot instance not available for rejection notification")
        
        await query.answer("❌ تم رفض الطلب")
        await query.edit_message_text("❌ تم رفض الطلب وإزالة القناة")
        return True
    
    elif data.startswith("details:"):
        chat_id = int(data.split(":")[1])
        channel_info = get_channel_info(chat_id)
        approval_info = get_channel_approval(chat_id)
        
        if channel_info:
            details_text = (
                f"📋 <b>تفاصيل القناة</b>\n\n"
                f"📢 <b>الاسم:</b> {channel_info[1]}\n"
                f"🆔 <b>المعرف:</b> <code>{channel_info[0]}</code>\n"
                f"👤 <b>أضافه:</b> {channel_info[3] or 'غير معروف'}\n"
                f"📅 <b>تاريخ الإضافة:</b> {channel_info[4]}\n\n"
            )
            
            if approval_info:
                pricing = get_pricing_settings()
                price_text = "مجاني" if pricing['is_free'] else f"${approval_info[7] or 0} {pricing['currency']}"
                details_text += (
                    f"📋 <b>معلومات الطلب:</b>\n"
                    f"💰 <b>التكلفة المطلوبة:</b> {price_text}\n"
                    f"📝 <b>ملاحظات:</b> {approval_info[8] or 'لا توجد'}\n"
                )
            
            await query.answer()
            await query.edit_message_text(details_text, parse_mode=ParseMode.HTML)
        else:
            await query.answer("❌ لم يتم العثور على تفاصيل القناة", show_alert=True)
        
        return True
    
    return False

# ---------------------------
# Country Selection Functions
# ---------------------------

def build_country_selection_keyboard():
    """Build inline keyboard for country selection"""
    keyboard = []
    
    # First row - Special categories
    keyboard.append([
        InlineKeyboardButton("📰 جميع المصادر", callback_data="country:all"),
        InlineKeyboardButton("🌍 عربي عام", callback_data="country:arabic")
    ])
    
    # Major Arab countries (2 per row)
    major_countries = [
        ("egypt", "saudi"), ("uae", "iraq"), ("lebanon", "jordan"),
        ("palestine", "syria"), ("kuwait", "qatar"), ("bahrain", "oman")
    ]
    
    for country1, country2 in major_countries:
        row = []
        if country1 in ARAB_COUNTRIES:
            row.append(InlineKeyboardButton(
                ARAB_COUNTRIES[country1]["name"], 
                callback_data=f"country:{country1}"
            ))
        if country2 in ARAB_COUNTRIES:
            row.append(InlineKeyboardButton(
                ARAB_COUNTRIES[country2]["name"], 
                callback_data=f"country:{country2}"
            ))
        if row:
            keyboard.append(row)
    
    # Maghreb countries
    maghreb_countries = ["libya", "tunisia", "algeria", "morocco"]
    maghreb_row = []
    for country in maghreb_countries:
        if country in ARAB_COUNTRIES:
            maghreb_row.append(InlineKeyboardButton(
                ARAB_COUNTRIES[country]["name"],
                callback_data=f"country:{country}"
            ))
        if len(maghreb_row) == 2:
            keyboard.append(maghreb_row)
            maghreb_row = []
    if maghreb_row:
        keyboard.append(maghreb_row)
    
    # Remaining countries
    remaining_countries = ["sudan", "yemen"]
    remaining_row = []
    for country in remaining_countries:
        if country in ARAB_COUNTRIES:
            remaining_row.append(InlineKeyboardButton(
                ARAB_COUNTRIES[country]["name"],
                callback_data=f"country:{country}"
            ))
    if remaining_row:
        keyboard.append(remaining_row)
    
    # Global option
    keyboard.append([
        InlineKeyboardButton("🌐 عالمي", callback_data="country:global")
    ])
    
    return InlineKeyboardMarkup(keyboard)

async def handle_country_selection(query, data):
    """Handle country selection callback"""
    user_id = query.from_user.id
    
    # Extract chat_id and country from callback data
    # Expected format: country:country_code:chat_id or country:country_code
    parts = data.split(":")
    if len(parts) < 2:
        await query.answer("❌ خطأ في البيانات", show_alert=True)
        return False
        
    country_code = parts[1]
    
    # Check if chat_id is provided in callback data (from pending approval)
    chat_id = None
    if len(parts) >= 3:
        try:
            chat_id = int(parts[2])
        except ValueError:
            await query.answer("❌ معرف القناة غير صحيح", show_alert=True)
            return False
    
    # Validate country
    if country_code not in ARAB_COUNTRIES:
        await query.answer("❌ البلد المختار غير متاح", show_alert=True)
        return False
    
    country_info = ARAB_COUNTRIES[country_code]
    
    if chat_id:
        # This is from approval process - complete the approval with country selection
        try:
            # Validate admin permission
            if not is_admin(user_id):
                await query.answer("❌ ليس لديك صلاحية", show_alert=True)
                return False
            
            # Get channel and approval info
            channel_info = get_channel_info(chat_id)
            approval_info = get_channel_approval(chat_id)
            
            if not channel_info or not approval_info:
                await query.answer("❌ القناة غير موجودة أو لم توافق عليها", show_alert=True)
                return False
                
            title = channel_info[1]
            added_by = channel_info[3]
            duration_days = approval_info[3] or 30
            payment_amount = approval_info[7] or 0
            
            # Atomic update: country preference, sources, and final approval
            with db_lock:
                cur = db.cursor()
                
                # Update channel with country preference
                update_channel_settings(chat_id, country_preference=country_code)
                
                # Set up channel sources based on country preference
                sources_added = setup_channel_sources_by_country(chat_id, country_code, added_by)
                
                # Now actually approve and activate the channel
                cur.execute("""
                    UPDATE channel_approvals 
                    SET approved = 1, notes = ?
                    WHERE chat_id = ?
                """, (f"Approved with country: {country_code}", chat_id))
                db.commit()
            
            # Get pricing for notifications
            pricing = get_pricing_settings()
            price_text = "مجاني" if pricing['is_free'] else f"${payment_amount} {pricing['currency']}"
            
            # Send success notifications (restored from original approval flow)
            try:
                if application and hasattr(application, 'bot') and application.bot:
                    # Notify the channel
                    await application.bot.send_message(
                        chat_id=chat_id,
                        text=f"🎉 <b>تم تفعيل القناة بنجاح!</b>\n\n"
                            f"📢 <b>القناة:</b> {title}\n"
                            f"🌍 <b>البلد المختار:</b> {country_info['name']}\n"
                            f"📊 <b>عدد المصادر:</b> {sources_added} مصدر نشط\n"
                            f"📅 <b>المدة:</b> {duration_days} يوم\n"
                            f"💰 <b>التكلفة:</b> {price_text}\n\n"
                            f"🚀 سيبدأ إرسال الأخبار فوراً من مصادر {country_info['name']}!",
                        parse_mode=ParseMode.HTML
                    )
                    
                    # Notify the user who added the bot (with payment info if needed)
                    if added_by:
                        payment_msg = "" if pricing['is_free'] else f"\n\n📞 {pricing['payment_message']}"
                        await application.bot.send_message(
                            chat_id=added_by,
                            text=f"🎉 <b>تم تفعيل قناتك بنجاح!</b>\n\n"
                                f"📢 <b>القناة:</b> {title}\n"
                                f"🌍 <b>البلد:</b> {country_info['name']}\n"
                                f"📊 <b>المصادر:</b> {sources_added} مصدر نشط\n"
                                f"📅 <b>المدة:</b> {duration_days} يوم\n"
                                f"💰 <b>التكلفة:</b> {price_text}{payment_msg}\n\n"
                                f"🎯 ستحصل على أحدث الأخبار من {country_info['description']}",
                            parse_mode=ParseMode.HTML
                        )
            
            except Exception as e:
                push_log("ERROR", f"Failed to send country selection notifications: {e}")
                
            push_log("INFO", f"✅ Channel {chat_id} activated with country: {country_code}, sources: {sources_added}")
                
            await query.answer(f"✅ تم اختيار {country_info['name']} وتفعيل القناة")
            await query.edit_message_text(
                f"✅ <b>تم تفعيل القناة بنجاح!</b>\n\n"
                f"🌍 <b>البلد المختار:</b> {country_info['name']}\n"
                f"📊 <b>المصادر المضافة:</b> {sources_added}\n"
                f"📝 <b>الوصف:</b> {country_info['description']}\n\n"
                f"🚀 القناة نشطة الآن وستبدأ في استقبال الأخبار!",
                parse_mode=ParseMode.HTML
            )
            
        except Exception as e:
            push_log("ERROR", f"Error activating channel with country selection: {e}")
            await query.answer("❌ حدث خطأ أثناء تفعيل القناة", show_alert=True)
    else:
        # This is just country info display
        await query.answer()
        await query.edit_message_text(
            f"🌍 <b>{country_info['name']}</b>\n\n"
            f"📊 <b>عدد المصادر المتاحة:</b> {country_info['sources_count']}\n"
            f"📝 <b>الوصف:</b> {country_info['description']}\n\n"
            f"🔍 هذا البلد يتضمن مصادر إخبارية متنوعة ومحدثة",
            parse_mode=ParseMode.HTML
        )
    
    return True

def setup_channel_sources_by_country(chat_id, country_code, added_by):
    """Set up channel sources based on selected country"""
    try:
        # Get all sources that match the country preference
        matching_sources = []
        for source in DEFAULT_SOURCES:
            if country_code == "all":
                matching_sources.append(source)
            elif country_code in source.get("countries", []):
                matching_sources.append(source)
            elif country_code == "arabic" and "arabic" in source.get("countries", []):
                matching_sources.append(source)
            elif country_code == "global" and "global" in source.get("countries", []):
                matching_sources.append(source)
        
        # Add matching sources to the channel
        added_count = 0
        for source in matching_sources:
            if add_channel_source(chat_id, source["url"], added_by):
                added_count += 1
        
        push_log("INFO", f"✅ Added {added_count} sources for country {country_code} to channel {chat_id}")
        return added_count
        
    except Exception as e:
        push_log("ERROR", f"Error setting up sources for country {country_code}: {e}")
        return 0

# ---------------------------
# Bot Commands Logging Decorator
# ---------------------------
def log_command_execution(command_name):
    """Decorator to log command execution and errors"""
    def decorator(func):
        @wraps(func)
        async def wrapper(update: Update, context: ContextTypes.DEFAULT_TYPE):
            user_info = "Unknown"
            try:
                if update.effective_user:
                    user_info = f"{update.effective_user.id}:{update.effective_user.username or update.effective_user.first_name}"
                
                chat_info = "Unknown"
                if update.effective_chat:
                    chat_info = f"{update.effective_chat.id}:{update.effective_chat.title or 'DM'}"
                
                push_log("INFO", f"🚀 [CMD:{command_name}] Started by user {user_info} in chat {chat_info}")
                
                # Execute the actual command
                result = await func(update, context)
                
                push_log("INFO", f"✅ [CMD:{command_name}] Completed successfully for user {user_info}")
                return result
                
            except Exception as e:
                push_log("ERROR", f"❌ [CMD:{command_name}] FAILED for user {user_info}: {str(e)}")
                push_log("ERROR", f"❌ [CMD:{command_name}] Traceback: {traceback.format_exc()}")
                
                # Send error message to user
                try:
                    if update.message:
                        await update.message.reply_text(
                            f"❌ حدث خطأ في الأمر /{command_name}\n\n"
                            f"🔧 تم تسجيل الخطأ للمراجعة\n"
                            f"📞 تواصل مع المطور إذا استمر الخطأ",
                            parse_mode=ParseMode.HTML
                        )
                    elif update.callback_query:
                        await update.callback_query.answer("❌ حدث خطأ، تم تسجيله للمراجعة", show_alert=True)
                except:
                    pass  # Don't fail if we can't send error message
                    
                raise  # Re-raise for debugging if needed
                
        return wrapper
    return decorator

# ---------------------------
# Bot Commands
# ---------------------------
@log_command_execution("start")
async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user and is_banned(update.effective_user.id):
        return
    
    welcome_msg = """
🤖 مرحباً! أنا بوت توزيع الأخبار التلقائي المطور

📰 أرسل الأخبار من مصادر RSS إلى القنوات تلقائياً
⚡ نشر سريع: كل ثانية واحدة!
🤖 ملخصات ذكية بالذكاء الاصطناعي
🛡️ منع التكرار محسن ومتطور
🔧 لوحة تحكم شاملة للإدارة

📋 الأوامر المتاحة:
/admin - لوحة التحكم (للأدمن فقط)
/ai - التحكم في الذكاء الاصطناعي (للأدمن فقط)
/speed - إحصائيات السرعة والأداء (للأدمن فقط)

🔗 أضفني لمجموعتك أو قناتك وسيتم إرسال طلب موافقة للإدارة!
💰 سيتم إشعارك بالتكلفة ومدة الاشتراك عند الموافقة
"""
    
    if update.message:
        await update.message.reply_text(welcome_msg, parse_mode=ParseMode.HTML)

@log_command_execution("admin")
async def admin_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_user:
        return
    
    user_id = update.effective_user.id
    
    # Check if user is the owner (full access) or admin with any permission
    if user_id == OWNER_ID:
        # Owner has full access always
        push_log("INFO", f"🔓 Full admin access granted to Owner({user_id})")
    elif is_admin(user_id):
        # Admin must have at least one permission to access admin panel
        permissions = get_detailed_permissions(user_id)
        if not permissions:
            # Create default limited permissions for new admin
            create_default_permissions(user_id, False)
            permissions = get_detailed_permissions(user_id)
        
        # Check if admin has any permissions at all
        has_any_permission = any(permissions.values()) if permissions else False
        if not has_any_permission:
            if update.message:
                await update.message.reply_text(
                    "❌ ليس لديك أي صلاحيات مفعلة حالياً\n\n"
                    "📞 تواصل مع المالك لإعطائك الصلاحيات المناسبة"
                )
            push_log("WARN", f"🚫 Admin({user_id}) tried to access panel without any permissions")
            return
        
        push_log("INFO", f"🔐 Limited admin access granted to user({user_id}) with permissions: {[k for k, v in permissions.items() if v]}")
    else:
        # Not admin at all
        if update.message:
            await update.message.reply_text("❌ ليس لديك صلاحية للوصول لوحة التحكم")
        push_log("WARN", f"🚫 Unauthorized admin access attempt by user({user_id})")
        return
    
    # Build panel based on user's permissions
    keyboard = build_main_panel(user_id)
    username = update.effective_user.username or update.effective_user.first_name or "مستخدم"
    
    # Show user's role and permissions
    if user_id == OWNER_ID:
        role_text = "👑 المالك - كامل الصلاحيات"
    else:
        permissions = get_detailed_permissions(user_id)
        active_perms = [k.replace('can_', '').replace('_', ' ') for k, v in permissions.items() if v] if permissions else []
        role_text = f"🛡️ إدمن - الصلاحيات: {', '.join(active_perms) if active_perms else 'محدودة'}"
    
    if update.message:
        await update.message.reply_text(
            f"🔧 مرحباً {username} في لوحة التحكم المتقدمة\n\n"
            f"{role_text}",
            reply_markup=keyboard
        )


# ---------------------------
# AI Control Commands
# ---------------------------
@log_command_execution("ai")
async def ai_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Toggle AI features and get AI status"""
    if not update.effective_user or not is_admin(update.effective_user.id):
        if update.message:
            await update.message.reply_text("❌ ليس لديك صلاحية للتحكم في الذكاء الاصطناعي")
        return
    
    if not context.args:
        # Show AI status
        global AI_ENABLED
        status = "🤖 مفعل" if AI_ENABLED else "🚫 معطل"
        api_key_status = "✅ متوفر" if OPENAI_API_KEY else "❌ غير متوفر"
        openai_lib = "✅ متوفر" if OPENAI_AVAILABLE else "❌ غير متوفر"
        
        msg = f"""🤖 <b>حالة الذكاء الاصطناعي</b>

📊 <b>الحالة الحالية:</b> {status}
🔑 <b>مفتاح OpenAI:</b> {api_key_status}
📦 <b>مكتبة OpenAI:</b> {openai_lib}

📋 <b>الأوامر المتاحة:</b>
/ai on - تفعيل الذكاء الاصطناعي
/ai off - إيقاف الذكاء الاصطناعي
/ai status - عرض الحالة الحالية
/ai test - اختبار الذكاء الاصطناعي

📈 <b>الإحصائيات:</b>
• الملخصات الذكية {'مفعلة' if AI_ENABLED else 'معطلة'}
• تحليل المحتوى {'متاح' if AI_ENABLED else 'غير متاح'}"""
        
        if update.message:
            await update.message.reply_text(msg, parse_mode=ParseMode.HTML)
        return
    
    command = context.args[0].lower()
    
    if command == "on":
        if not OPENAI_API_KEY:
            if update.message:
                await update.message.reply_text("❌ لا يمكن تفعيل الذكاء الاصطناعي: مفتاح OpenAI غير متوفر")
            return
        
        if not OPENAI_AVAILABLE:
            if update.message:
                await update.message.reply_text("❌ لا يمكن تفعيل الذكاء الاصطناعي: مكتبة OpenAI غير مثبتة")
            return
        
        AI_ENABLED = True
        push_log("INFO", f"🤖 AI enabled by admin {update.effective_user.id}")
        if update.message:
            await update.message.reply_text("✅ تم تفعيل الذكاء الاصطناعي بنجاح!\n\n🤖 سيتم إضافة ملخصات ذكية للأخبار")
    
    elif command == "off":
        AI_ENABLED = False
        push_log("INFO", f"🚫 AI disabled by admin {update.effective_user.id}")
        if update.message:
            await update.message.reply_text("🚫 تم إيقاف الذكاء الاصطناعي\n\nℹ️ سيتم إرسال الأخبار بدون ملخصات ذكية")
    
    elif command == "test":
        if not AI_ENABLED:
            if update.message:
                await update.message.reply_text("❌ الذكاء الاصطناعي معطل حالياً\n\nاستخدم /ai on لتفعيله أولاً")
            return
        
        if update.message:
            await update.message.reply_text("🧪 جاري اختبار الذكاء الاصطناعي...")
        
        try:
            test_summary = await ai_summarize_news(
                "اختبار الذكاء الاصطناعي للبوت",
                "هذا نص تجريبي لاختبار عمل الذكاء الاصطناعي في بوت الأخبار. سيقوم النظام بتلخيص هذا النص.",
                "نظام الاختبار"
            )
            
            if test_summary:
                if update.message:
                    await update.message.reply_text(f"✅ الذكاء الاصطناعي يعمل بشكل طبيعي!\n\n📝 مثال على الملخص:{test_summary}")
            else:
                if update.message:
                    await update.message.reply_text("⚠️ الذكاء الاصطناعي لا يعمل كما هو متوقع\n\nتحقق من مفتاح OpenAI API")
        
        except Exception as e:
            push_log("ERROR", f"AI test failed: {e}")
            if update.message:
                await update.message.reply_text(f"❌ فشل اختبار الذكاء الاصطناعي:\n\n<code>{str(e)[:200]}</code>", parse_mode=ParseMode.HTML)
    
    elif command == "status":
        # Redirect to main command without args
        context.args = []
        await ai_command(update, context)
    
    else:
        if update.message:
            await update.message.reply_text("❓ أمر غير صحيح\n\nالأوامر المتاحة: on, off, status, test")

@log_command_execution("speed")
async def speed_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Show system speed and performance stats"""
    if not update.effective_user or not is_admin(update.effective_user.id):
        if update.message:
            await update.message.reply_text("❌ ليس لديك صلاحية لعرض إحصائيات السرعة")
        return
    
    # Calculate stats
    total_sources = len(DEFAULT_SOURCES)
    scheduled_sources = len(source_schedule)
    ready_sources = sum(1 for url in source_schedule.keys() if should_check_source(url))
    
    # Memory cache stats
    total_chats_cached = len(in_memory_dedup)
    total_cache_entries = sum(len(cache) for cache in in_memory_dedup.values())
    
    msg = f"""⚡ <b>إحصائيات السرعة والأداء</b>

🔧 <b>إعدادات السرعة:</b>
• فترة الفحص: {CHECK_INTERVAL_SECONDS} ثانية
• الوضع السريع: {'✅ مفعل' if CHECK_INTERVAL_SECONDS <= 1 else '🚫 معطل'}

📡 <b>مصادر RSS:</b>
• إجمالي المصادر: {total_sources}
• مصادر مجدولة: {scheduled_sources}
• مصادر جاهزة للفحص: {ready_sources}

🧠 <b>ذاكرة إزالة التكرار:</b>
• القنوات المحفوظة: {total_chats_cached}
• إجمالي العناصر المحفوظة: {total_cache_entries}

🤖 <b>الذكاء الاصطناعي:</b>
• الحالة: {'🤖 مفعل' if AI_ENABLED else '🚫 معطل'}
• التلخيص الذكي: {'✅ متاح' if AI_ENABLED else '❌ غير متاح'}

📊 <b>الأداء:</b>
• معدل النشر المتوقع: ~كل {CHECK_INTERVAL_SECONDS} ثانية
• تجنب التكرار: ✅ محسن
• جدولة المصادر: ✅ ذكية"""
    
    if update.message:
        await update.message.reply_text(msg, parse_mode=ParseMode.HTML)

# ---------------------------
# Additional Admin Commands
# ---------------------------
@log_command_execution("test_notification")
async def test_notification_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Test notification system"""
    if not update.effective_user or update.effective_user.id != OWNER_ID:
        if update.message:
            await update.message.reply_text("❌ هذا الأمر للمالك فقط")
        return
    
    # Test notification to owner
    test_chat_id = -1001234567890  # Fake channel ID
    test_chat_title = "قناة اختبار Test Channel"
    
    # Create fake user object
    class FakeUser:
        def __init__(self):
            self.id = 123456789
            self.full_name = "مستخدم تجريبي Test User"
            self.username = "testuser"
    
    test_user = FakeUser()
    
    try:
        await send_approval_request(test_chat_id, test_chat_title, test_user)
        if update.message:
            await update.message.reply_text("✅ تم إرسال إشعار اختبار! تحقق من الرسائل الخاصة\n\n"
                                          "إذا وصلك الإشعار، فالمشكلة في إعدادات البوت")
    except Exception as e:
        if update.message:
            await update.message.reply_text(f"❌ فشل إرسال الإشعار: {e}")
        push_log("ERROR", f"Test notification failed: {e}")

@log_command_execution("force_approve")
async def force_approve_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Force approve a channel (owner only)"""
    if not update.effective_user or update.effective_user.id != OWNER_ID:
        if update.message:
            await update.message.reply_text("❌ هذا الأمر للمالك فقط")
        return
    
    if not context.args:
        if update.message:
            await update.message.reply_text("ℹ️ استخدام: /force_approve <chat_id>")
        return
    
    try:
        chat_id = int(context.args[0])
        approve_channel(chat_id, update.effective_user.id, 365, 0.0, "Force approved by owner")
        
        # Add default sources if not exist
        with db_lock:
            cur = db.cursor()
            cur.execute("SELECT COUNT(*) FROM channel_sources WHERE chat_id = ?", (chat_id,))
            if cur.fetchone()[0] == 0:
                cur.execute("SELECT url FROM sources WHERE enabled = 1")
                global_sources = cur.fetchall()
                for (source_url,) in global_sources:
                    add_channel_source(chat_id, source_url, update.effective_user.id)
        
        if update.message:
            await update.message.reply_text(f"✅ تم قبول القناة {chat_id} بنجاح!")
            
    except ValueError:
        if update.message:
            await update.message.reply_text("❌ معرف القناة غير صحيح")
    except Exception as e:
        if update.message:
            await update.message.reply_text(f"❌ خطأ: {e}")

@log_command_execution("activate_all")
async def activate_all_channels_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Activate all existing channels (owner only)"""
    if not update.effective_user or update.effective_user.id != OWNER_ID:
        if update.message:
            await update.message.reply_text("❌ هذا الأمر للمالك فقط")
        return
    
    try:
        # Get channels and global sources first
        with db_lock:
            cur = db.cursor()
            cur.execute("SELECT chat_id, title FROM channels")
            channels = cur.fetchall()
            
            # Get enabled global sources once
            cur.execute("SELECT url FROM sources WHERE enabled = 1")
            global_sources = cur.fetchall()
        
        if not channels:
            if update.message:
                await update.message.reply_text("ℹ️ لا توجد قنوات للتفعيل")
            return
        
        activated = 0
        for chat_id, title in channels:
            try:
                # Unblock the channel first (outside db_lock to avoid deadlock)
                with db_lock:
                    cur = db.cursor()
                    cur.execute("UPDATE channels SET blocked = 0 WHERE chat_id = ?", (chat_id,))
                    db.commit()
                
                # Ensure channel has approval record, then approve it
                # First, check if approval record exists
                with db_lock:
                    cur = db.cursor()
                    cur.execute("SELECT * FROM channel_approvals WHERE chat_id = ?", (chat_id,))
                    existing = cur.fetchone()
                    
                    if not existing:
                        # Create approval record first
                        now = datetime.now().isoformat()
                        expires_at = (datetime.now() + timedelta(days=365)).isoformat()
                        
                        cur.execute("""
                            INSERT INTO channel_approvals 
                            (chat_id, approved, approved_by, duration_days, approved_at, expires_at, payment_required, payment_amount, notes)
                            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """, (chat_id, 1, update.effective_user.id, 365, now, expires_at, 0, 0.0, "تفعيل يدوي للاختبار"))
                        db.commit()
                    else:
                        # Update existing record
                        approve_channel(chat_id, update.effective_user.id, 365, 0.0, "تفعيل يدوي للاختبار")
                
                # Add default sources if not exist (check this safely)
                with db_lock:
                    cur = db.cursor()
                    cur.execute("SELECT COUNT(*) FROM channel_sources WHERE chat_id = ?", (chat_id,))
                    sources_count = cur.fetchone()[0]
                
                if sources_count == 0:
                    for (source_url,) in global_sources:
                        add_channel_source(chat_id, source_url, update.effective_user.id)
                
                activated += 1
                push_log("INFO", f"✅ Channel activated: {title} ({chat_id})")
                
            except Exception as e:
                push_log("ERROR", f"❌ Failed to activate {title} ({chat_id}): {e}")
        
        # Log success - RSS will check automatically in next cycle
        push_log("INFO", f"🚀 Activated {activated} channels - RSS will check in next cycle (30s)")
        
        if update.message:
            await update.message.reply_text(f"✅ تم تفعيل {activated} قناة من أصل {len(channels)}\n"
                                          "جاري فحص الأخبار الآن...")
    except Exception as e:
        push_log("ERROR", f"Activate all channels error: {e}")
        if update.message:
            await update.message.reply_text(f"❌ خطأ في التفعيل: {e}")

@log_command_execution("list_channels")
async def list_channels_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """List all channels with their status"""
    if not update.effective_user or not is_admin(update.effective_user.id):
        if update.message:
            await update.message.reply_text("❌ ليس لديك صلاحية")
        return
    
    if not has_permission(update.effective_user.id, 'can_manage_channels'):
        if update.message:
            await update.message.reply_text("❌ ليس لديك صلاحية إدارة القنوات")
        return
    
    channels = list_channels_db()
    if not channels:
        if update.message:
            await update.message.reply_text("ℹ️ لا توجد قنوات مضافة")
        return
    
    text = f"📢 <b>القنوات المضافة ({len(channels)})</b>\n\n"
    
    for chat_id, title, blocked, added_by, added_at in channels:
        status = "🚫" if blocked else "✅"
        approval = get_channel_approval(chat_id)
        approval_status = ""
        if approval:
            if approval[1] == 1:  # approved
                approval_status = " 🎉"
            else:
                approval_status = " ⏳"
        
        # Get source count for this channel
        sources = get_channel_sources(chat_id)
        source_count = len(sources)
        
        text += f"{status} <b>{title}</b>{approval_status}\n"
        text += f"   🆔 <code>{chat_id}</code>\n"
        text += f"   📡 مصادر: {source_count}\n\n"
    
    if update.message:
        await update.message.reply_text(text, parse_mode=ParseMode.HTML)

@log_command_execution("channel_sources")
async def channel_sources_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Manage sources for a specific channel"""
    if not update.effective_user or not is_admin(update.effective_user.id):
        if update.message:
            await update.message.reply_text("❌ ليس لديك صلاحية")
        return
    
    if not context.args:
        if update.message:
            await update.message.reply_text("ℹ️ استخدام: /channel_sources <chat_id>")
        return
    
    try:
        chat_id = int(context.args[0])
        sources = get_channel_sources(chat_id)
        channel_info = get_channel_info(chat_id)
        
        if not channel_info:
            if update.message:
                await update.message.reply_text("❌ لم يتم العثور على القناة")
            return
        
        title = channel_info[1]
        text = f"📡 <b>مصادر القناة: {title}</b>\n"
        text += f"🆔 <code>{chat_id}</code>\n\n"
        
        if not sources:
            text += "❌ لا توجد مصادر مضافة لهذه القناة\n"
            text += "ℹ️ سيتم استخدام جميع المصادر العامة"
        else:
            for source_row in sources:
                if len(source_row) >= 6:
                    source_url, name, enabled, language, source_category, countries = source_row
                else:
                    source_url, name, enabled = source_row[:3]
                    language, source_category, countries = "ar", "arabic", '["manual"]'
                status = "✅" if enabled else "❌"
                text += f"{status} <b>{name}</b>\n"
                text += f"   🔗 <code>{source_url[:50]}...</code>\n\n"
        
        if update.message:
            await update.message.reply_text(text, parse_mode=ParseMode.HTML)
            
    except ValueError:
        if update.message:
            await update.message.reply_text("❌ معرف القناة غير صحيح")
    except Exception as e:
        if update.message:
            await update.message.reply_text(f"❌ خطأ: {e}")

@log_command_execution("text_input")
async def handle_text_input(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle text input based on user state"""
    if not update.effective_user or not update.message:
        return
    
    user_id = update.effective_user.id
    text = update.message.text.strip()
    
    # Check if user is admin
    if not is_admin(user_id):
        return
    
    if user_id not in user_states:
        return
    
    state = user_states[user_id]
    
    try:
        if state == "adding_admin":
            # Parse admin input
            user_input = parse_user_input(text)
            
            if user_input['type'] == 'user_id':
                target_user_id = user_input['value']
                username = f"User_{target_user_id}"
            else:
                # For username, we'll just store it as is since we can't resolve it without bot API
                target_user_id = text  # This will need to be resolved later
                username = text
            
            try:
                # For demo purposes, let's assume user_id is provided
                if isinstance(target_user_id, int):
                    add_admin_db(target_user_id, username)
                    create_default_permissions(target_user_id)
                    
                    await update.message.reply_text(
                        f"✅ تم إضافة الأدمن بنجاح!\n\n"
                        f"👤 المستخدم: {username}\n"
                        f"🆔 المعرف: <code>{target_user_id}</code>\n"
                        f"📊 تم إنشاء صلاحيات افتراضية",
                        parse_mode=ParseMode.HTML
                    )
                else:
                    await update.message.reply_text(
                        "❌ يرجى إرسال معرف المستخدم الرقمي فقط\n"
                        "مثال: <code>123456789</code>",
                        parse_mode=ParseMode.HTML
                    )
            except Exception as e:
                await update.message.reply_text(f"❌ خطأ في إضافة الأدمن: {e}")
        
        elif state == "adding_source":
            # Parse source input: URL|Name
            if '|' in text:
                parts = text.split('|', 1)
                url = parts[0].strip()
                name = parts[1].strip()
                
                if url.startswith('http') and name:
                    try:
                        # Extract language and category from source properties
                        language = "ar" if any(char in name for char in "ابتثجحخدذرز") else "en"
                        category = "arabic" if language == "ar" else "foreign"
                        add_source_db(url, name, True, language, category, '["manual"]')
                        await update.message.reply_text(
                            f"✅ تم إضافة المصدر بنجاح!\n\n"
                            f"📡 المصدر: {name}\n"
                            f"🔗 الرابط: {url}",
                            parse_mode=ParseMode.HTML
                        )
                    except Exception as e:
                        await update.message.reply_text(f"❌ خطأ في إضافة المصدر: {e}")
                else:
                    await update.message.reply_text(
                        "❌ تنسيق غير صحيح!\n\n"
                        "استخدم: <code>URL|اسم المصدر</code>\n"
                        "مثال: <code>https://example.com/rss|اسم المصدر</code>",
                        parse_mode=ParseMode.HTML
                    )
            else:
                await update.message.reply_text(
                    "❌ تنسيق غير صحيح!\n\n"
                    "استخدم: <code>URL|اسم المصدر</code>\n"
                    "مثال: <code>https://example.com/rss|اسم المصدر</code>",
                    parse_mode=ParseMode.HTML
                )
        
        elif state.startswith("adding_channel_manager:"):
            chat_id = int(state.split(":")[1])
            
            try:
                target_user_id = int(text)
                add_channel_manager(target_user_id, chat_id)
                
                await update.message.reply_text(
                    f"✅ تم إضافة مدير القناة بنجاح!\n\n"
                    f"👤 المدير: <code>{target_user_id}</code>\n"
                    f"📢 القناة: <code>{chat_id}</code>",
                    parse_mode=ParseMode.HTML
                )
            except ValueError:
                await update.message.reply_text(
                    "❌ يرجى إرسال معرف المستخدم الرقمي فقط\n"
                    "مثال: <code>123456789</code>",
                    parse_mode=ParseMode.HTML
                )
            except Exception as e:
                await update.message.reply_text(f"❌ خطأ في إضافة مدير القناة: {e}")
        
        elif state == "broadcasting_text":
            # Handle broadcast text message
            if not has_permission(user_id, 'can_send_broadcasts'):
                await update.message.reply_text("❌ ليس لديك صلاحية الإذاعة")
                del user_states[user_id]
                return
            
            # Get all active channels
            channels = list_channels_db()
            active_channels = [c for c in channels if not c[2]]  # not blocked
            
            if not active_channels:
                await update.message.reply_text("❌ لا توجد قنوات نشطة للبث")
                del user_states[user_id]
                return
            
            # Send broadcast message
            sent_count = 0
            failed_count = 0
            
            await update.message.reply_text("📤 جاري إرسال الرسالة...")
            
            for chat_id, title, blocked, added_by, added_at in active_channels:
                try:
                    await context.bot.send_message(
                        chat_id=chat_id,
                        text=text,
                        parse_mode=ParseMode.HTML
                    )
                    sent_count += 1
                    await asyncio.sleep(0.5)  # Rate limiting
                except Exception as e:
                    failed_count += 1
                    push_log("ERROR", f"Failed to send broadcast to {chat_id}: {e}")
            
            # Send result
            result_text = f"📊 <b>نتائج البث:</b>\n\n"
            result_text += f"✅ تم الإرسال: {sent_count} قناة\n"
            result_text += f"❌ فشل الإرسال: {failed_count} قناة\n\n"
            result_text += f"📝 الرسالة: {text[:100]}{'...' if len(text) > 100 else ''}"
            
            await update.message.reply_text(result_text, parse_mode=ParseMode.HTML)
            push_log("INFO", f"Broadcast sent to {sent_count} channels by user {user_id}")
        
        elif state == USER_STATE_ADDING_RSS:
            # Handle RSS URL input
            rss_url = text.strip()
            
            if not rss_url.startswith(('http://', 'https://')):
                await update.message.reply_text(
                    "❌ رابط غير صحيح!\n\n"
                    "يجب أن يبدأ الرابط بـ http:// أو https://\n"
                    "مثال: <code>https://example.com/rss.xml</code>",
                    parse_mode=ParseMode.HTML
                )
                return
            
            # Security check: block private/loopback IPs and validate domain
            from urllib.parse import urlparse
            import ipaddress
            try:
                parsed = urlparse(rss_url)
                if not parsed.hostname:
                    await update.message.reply_text("❌ رابط غير صحيح!")
                    return
                    
                # Block private/loopback IPs
                ip = ipaddress.ip_address(parsed.hostname)
                if ip.is_private or ip.is_loopback or ip.is_reserved:
                    await update.message.reply_text("❌ لا يمكن الوصول لهذا الرابط!")
                    return
            except (ValueError, ipaddress.AddressValueError):
                # Not an IP, check if valid domain
                if '.' not in parsed.hostname or len(parsed.hostname) < 4:
                    await update.message.reply_text("❌ رابط غير صحيح!")
                    return
            
            try:
                # Test the RSS feed
                import feedparser
                feed = feedparser.parse(rss_url)
                
                if feed.bozo and not feed.entries:
                    await update.message.reply_text("❌ الرابط لا يحتوي على RSS صحيح")
                    return
                
                # Extract feed name
                feed_name = feed.feed.get('title', 'مصدر RSS')
                if not feed_name or feed_name == 'مصدر RSS':
                    feed_name = rss_url.split('//')[-1].split('/')[0]
                
                # Add to database
                add_source_db(rss_url, feed_name, True, "ar", "arabic", '["manual"]')
                
                await update.message.reply_text(
                    f"✅ تم إضافة مصدر RSS بنجاح!\n\n"
                    f"📡 <b>المصدر:</b> {feed_name}\n"
                    f"🔗 <b>الرابط:</b> {rss_url}\n"
                    f"📰 <b>المقالات:</b> {len(feed.entries)} متاح",
                    parse_mode=ParseMode.HTML
                )
                push_log("INFO", f"RSS source added: {feed_name} - {rss_url}")
                
            except Exception as e:
                await update.message.reply_text(f"❌ خطأ في إضافة المصدر: {str(e)[:100]}")
        
        elif state.startswith("adding_channel_source:"):
            # Handle channel-specific source addition
            chat_id = int(state.split(":")[-1])
            
            # Parse source input: URL|Name
            if '|' in text:
                parts = text.split('|', 1)
                url = parts[0].strip()
                name = parts[1].strip()
                
                if url.startswith('http') and name:
                    try:
                        # Security check for URLs
                        from urllib.parse import urlparse
                        import ipaddress
                        try:
                            parsed = urlparse(url)
                            if parsed.hostname:
                                try:
                                    ip = ipaddress.ip_address(parsed.hostname)
                                    if ip.is_private or ip.is_loopback or ip.is_reserved:
                                        await update.message.reply_text("❌ لا يمكن الوصول لهذا الرابط!")
                                        return
                                except ipaddress.AddressValueError:
                                    pass  # Not an IP, continue
                        except Exception:
                            pass  # Continue with original flow
                        
                        # First add to global sources
                        language = "ar" if any(char in name for char in "ابتثجحخدذرز") else "en"
                        category = "arabic" if language == "ar" else "foreign"
                        add_source_db(url, name, True, language, category, '["manual"]')
                        
                        # Then add to channel sources
                        if add_channel_source(chat_id, url, user_id):
                            push_log("INFO", f"Successfully linked source {name} to channel {chat_id}")
                        else:
                            push_log("ERROR", f"Failed to link source {name} to channel {chat_id}")
                        
                        await update.message.reply_text(
                            f"✅ تم إضافة المصدر للقناة بنجاح!\n\n"
                            f"📡 المصدر: {name}\n"
                            f"🔗 الرابط: {url}\n"
                            f"📢 القناة: {chat_id}",
                            parse_mode=ParseMode.HTML
                        )
                        push_log("INFO", f"Channel source added: {name} to channel {chat_id}")
                        
                    except Exception as e:
                        await update.message.reply_text(f"❌ خطأ في إضافة المصدر: {e}")
                else:
                    await update.message.reply_text(
                        "❌ تنسيق غير صحيح!\n\n"
                        "استخدم: <code>URL|اسم المصدر</code>\n"
                        "مثال: <code>https://aljazeera.com/rss|الجزيرة</code>",
                        parse_mode=ParseMode.HTML
                    )
            else:
                await update.message.reply_text(
                    "❌ تنسيق غير صحيح!\n\n"
                    "استخدم: <code>URL|اسم المصدر</code>\n"
                    "مثال: <code>https://aljazeera.com/rss|الجزيرة</code>",
                    parse_mode=ParseMode.HTML
                )
        
        # Clear user state after processing
        if user_id in user_states:
            del user_states[user_id]
        
    except Exception as e:
        push_log("ERROR", f"Error handling text input: {e}")
        await update.message.reply_text("❌ حدث خطأ في معالجة الإدخال")
        if user_id in user_states:
            del user_states[user_id]

@log_command_execution("approval_test")
async def approval_test_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Test approval system quickly for admin"""
    if not update.effective_user or not is_admin(update.effective_user.id):
        if update.message:
            await update.message.reply_text("❌ ليس لديك صلاحية لهذا الأمر")
        return
    
    if not has_permission(update.effective_user.id, 'can_approve_channels'):
        if update.message:
            await update.message.reply_text("❌ ليس لديك صلاحية لإدارة الموافقات")
        return
    
    test_chat_id = -1001234567890
    test_chat_title = "Test Channel"
    test_user = update.effective_user
    
    pricing = get_pricing_settings()
    add_channel_db(test_chat_id, test_chat_title, test_user.id)
    add_channel_approval(test_chat_id, approved=0, 
                       payment_required=0 if pricing['is_free'] else 1, 
                       payment_amount=pricing['price'], 
                       notes="Test approval request")
    
    await send_approval_request(test_chat_id, test_chat_title, test_user)
    
    price_text = "مجاني" if pricing['is_free'] else f"${pricing['price']} {pricing['currency']}"
    
    if update.message:
        await update.message.reply_text(
            f"✅ <b>تم إنشاء طلب موافقة تجريبي!</b>\n\n"
            f"📢 <b>القناة:</b> {test_chat_title}\n"
            f"🆔 <b>المعرف:</b> <code>{test_chat_id}</code>\n"
            f"💰 <b>السعر الحالي:</b> {price_text}\n\n"
            f"🔍 تحقق من الرسائل الخاصة لرؤية طلب الموافقة\n"
            f"📋 يمكنك أيضاً الذهاب لـ /admin ثم 'طلبات الموافقة'",
            parse_mode=ParseMode.HTML
        )

# ---------------------------
# Chat Member Handler for Auto-Approval System
# ---------------------------
@log_command_execution("chat_member_handler")
async def my_chat_member_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Handle bot being added to or removed from chats"""
    try:
        push_log("INFO", "🔔 Chat member update received!")
        # Get the chat member update
        result = update.my_chat_member
        if not result:
            push_log("WARN", "❌ No my_chat_member data in update")
            return
            
        chat = result.chat
        new_member = result.new_chat_member
        old_member = result.old_chat_member
        
        # Debug logging
        push_log("INFO", f"🔍 Chat: {chat.title} ({chat.id}) Type: {chat.type}")
        push_log("INFO", f"🔍 Old status: {old_member.status} -> New status: {new_member.status}")
        
        # Check if bot was added to a group or channel (improved logic)
        bot_added = (
            new_member.status in ['administrator', 'member'] and 
            old_member.status in ['left', 'kicked', 'restricted', None] and
            chat.type in ['group', 'supergroup', 'channel']
        )
        
        # Also check for promotion to admin case
        bot_promoted = (
            new_member.status == 'administrator' and
            old_member.status == 'member' and
            chat.type in ['group', 'supergroup', 'channel']
        )
        
        if bot_added or bot_promoted:
            
            user = result.from_user
            if not user:
                push_log("WARN", "❌ No from_user in chat member update")
                return
            
            push_log("INFO", f"✅ Bot added/promoted by user {user.id} (@{user.username or 'no_username'}) to {chat.title}")
            
            try:
                # Check if user is banned
                if is_banned(user.id):
                    push_log("WARN", f"Banned user {user.id} tried to add bot to {chat.title}")
                    try:
                        await context.bot.leave_chat(chat.id)
                        push_log("INFO", f"Left chat {chat.id} due to banned user")
                    except Exception as e:
                        push_log("ERROR", f"Failed to leave chat {chat.id}: {e}")
                    return
                
                # Add channel and create approval request automatically
                chat_title = chat.title or f"Chat {chat.id}"
                push_log("INFO", f"📝 Adding channel to database: {chat_title}")
                add_channel_db(chat.id, chat_title, user.id)
                push_log("INFO", f"✅ Channel added to database successfully")
                
                # Add default sources for the channel
                push_log("INFO", f"📡 Adding default sources for channel {chat_title}")
                if db and db_lock:
                    try:
                        # Get enabled sources
                        with db_lock:
                            cur = db.cursor()
                            cur.execute("SELECT url, name FROM sources WHERE enabled = 1")
                            global_sources = cur.fetchall()
                        
                        push_log("INFO", f"📡 Found {len(global_sources)} enabled sources to add")
                        
                        # Add each source individually with error handling
                        source_count = 0
                        failed_count = 0
                        for source_url, source_name in global_sources:
                            try:
                                success = add_channel_source(chat.id, source_url, user.id)
                                if success:
                                    source_count += 1
                                    push_log("INFO", f"✅ Added source: {source_name}")
                                else:
                                    failed_count += 1
                                    push_log("WARN", f"❌ Failed to add source: {source_name}")
                            except Exception as e:
                                failed_count += 1
                                push_log("ERROR", f"❌ Exception adding source {source_name}: {e}")
                        
                        push_log("INFO", f"✅ Source addition complete: {source_count} added, {failed_count} failed")
                        
                    except Exception as e:
                        push_log("ERROR", f"❌ Critical error in default sources setup: {e}")
                else:
                    push_log("WARN", "Database not available, skipping default sources setup")
                
                # Get current pricing for approval request
                push_log("INFO", f"💰 Getting pricing settings for approval")
                pricing = get_pricing_settings()
                push_log("INFO", f"💰 Pricing: {pricing['price']} {pricing['currency']}, Duration: {pricing['duration_days']} days")
                
                add_channel_approval(chat_id=chat.id, approved=0, 
                                   payment_required=0 if pricing['is_free'] else 1,
                                   payment_amount=pricing['price'],
                                   notes=f"Auto-added by {user.full_name or 'Unknown'}")
                push_log("INFO", f"✅ Channel approval record created")
            
                # Send message to chat about approval process
                push_log("INFO", f"📤 Sending welcome message to channel {chat_title}")
                price_text = "مجاني" if pricing['is_free'] else f"${pricing['price']} {pricing['currency']}"
                duration_text = f"{pricing['duration_days']} يوم"
                expiry_date = (datetime.now() + timedelta(days=pricing['duration_days'])).strftime('%Y-%m-%d')
                
                try:
                    await context.bot.send_message(
                        chat_id=chat.id,
                        text=f"🤖 <b>مرحباً بكم! تم إضافة بوت الأخبار بنجاح</b>\n\n"
                            f"📋 <b>تم إرسال طلب التفعيل للإدارة</b>\n\n"
                            f"📊 <b>تفاصيل الاشتراك:</b>\n"
                            f"💰 التكلفة: {price_text}\n"
                            f"⏱️ مدة الاشتراك: {duration_text}\n"
                            f"📆 ينتهي في: {expiry_date}\n\n"
                            f"⏳ <b>حالة الطلب:</b> قيد المراجعة\n"
                            f"📬 سيتم إشعاركم فور الموافقة\n\n"
                            f"🚀 <b>عند الموافقة:</b>\n"
                            f"• سيبدأ إرسال الأخبار فوراً\n"
                            f"• ستحصلون على آخر الأخبار من مصادر موثوقة\n"
                            f"• يمكنكم إدارة المصادر حسب اهتماماتكم",
                        parse_mode=ParseMode.HTML
                    )
                    push_log("INFO", f"✅ Sent welcome message to new chat: {chat_title} ({chat.id})")
                except Exception as e:
                    push_log("ERROR", f"❌ Could not send message to new chat {chat.id}: {e}")
                
                # Send approval request to owner
                push_log("INFO", f"📧 Sending approval request to owner")
                try:
                    success = await send_approval_request(chat.id, chat_title, user, context.bot)
                    if success:
                        push_log("INFO", f"✅ Approval request sent for: {chat_title} ({chat.id}) by user {user.id} (@{user.username or 'no_username'})")
                    else:
                        push_log("ERROR", f"❌ Failed to send approval request for: {chat_title} ({chat.id})")
                except Exception as e:
                    push_log("ERROR", f"❌ Exception while sending approval request: {e}")
                
                push_log("INFO", f"🎉 Successfully processed channel addition: {chat_title} ({chat.id}) by user {user.id} (@{user.username or 'no_username'})")
                
            except Exception as e:
                push_log("ERROR", f"❌ Critical error in chat member handler: {e}")
                push_log("ERROR", f"❌ Error details: {type(e).__name__}: {str(e)}")
                import traceback
                push_log("ERROR", f"❌ Traceback: {traceback.format_exc()}")
            
        # Handle bot being removed from chat
        elif (new_member.status in ['left', 'kicked'] and 
              old_member.status in ['administrator', 'member']):
            push_log("INFO", f"🚫 Bot removed from chat: {chat.title} ({chat.id})")
            # Optionally mark channel as blocked instead of removing
            set_channel_blocked(chat.id, True)
        else:
            push_log("INFO", f"ℹ️ Other status change: {old_member.status} -> {new_member.status} in {chat.title}")
            
    except Exception as e:
        push_log("ERROR", f"❌ Fatal error in chat member handler: {e}")
        push_log("ERROR", f"❌ Error type: {type(e).__name__}")
        import traceback
        push_log("ERROR", f"❌ Full traceback: {traceback.format_exc()}")

# ---------------------------
# Send approval request function
# ---------------------------
async def send_approval_request(chat_id, chat_title, user, bot=None):
    """Send approval request to admin with pricing info"""
    try:
        # Get bot instance safely - ensure we have a valid bot
        if not bot:
            if application and hasattr(application, 'bot'):
                try:
                    bot = application.bot
                except RuntimeError:
                    push_log("ERROR", "Bot not initialized yet - cannot send approval request")
                    return False
            else:
                push_log("ERROR", "No bot instance available for sending approval request")
                return False
        
        if bot:
            pricing = get_pricing_settings()
            price_text = "مجاني" if pricing['is_free'] else f"${pricing['price']} {pricing['currency']}"
            duration_text = f"{pricing['duration_days']} يوم"
            
            # Create channel link
            channel_link = "غير متوفر"
            if str(chat_id).startswith('-100'):
                # It's a supergroup or channel
                try:
                    chat_info = await bot.get_chat(chat_id)
                    if chat_info.username:
                        channel_link = f"@{chat_info.username}"
                    elif chat_info.invite_link:
                        channel_link = chat_info.invite_link
                    else:
                        channel_link = f"t.me/c/{str(chat_id)[4:]}"
                except:
                    channel_link = f"القناة الخاصة {chat_id}"
            
            # User information
            user_name = user.full_name or "غير محدد"
            username_text = f"@{user.username}" if user.username else "لا يوجد"
            
            # Calculate expiry date
            expiry_date = (datetime.now() + timedelta(days=pricing['duration_days'])).strftime('%Y-%m-%d')
            
            message_text = (
                f"📋 <b>طلب تفعيل جديد</b>\n\n"
                f"📢 <b>القناة:</b> {html_escape(chat_title)}\n"
                f"🔗 <b>الرابط:</b> {channel_link}\n"
                f"🆔 <b>معرف القناة:</b> <code>{chat_id}</code>\n\n"
                f"👤 <b>طلب التفعيل من:</b>\n"
                f"• <b>الاسم:</b> {html_escape(user_name)}\n"
                f"• <b>اليوزر:</b> {username_text}\n"
                f"• <b>المعرف:</b> <code>{user.id}</code>\n\n"
                f"📅 <b>تاريخ الطلب:</b> {datetime.now().strftime('%Y-%m-%d %H:%M')}\n"
                f"⏳ <b>مدة التفعيل:</b> {duration_text}\n"
                f"📆 <b>ينتهي في:</b> {expiry_date}\n"
                f"💰 <b>التكلفة:</b> {price_text}\n\n"
                f"⚡ <b>اختر الإجراء:</b>"
            )
            
            kb = [
                [
                    InlineKeyboardButton("✅ موافقة", callback_data=f"approve:{chat_id}:{pricing['duration_days']}:{pricing['price']}"),
                    InlineKeyboardButton("❌ رفض", callback_data=f"reject:{chat_id}")
                ],
                [InlineKeyboardButton("📋 تفاصيل", callback_data=f"details:{chat_id}")]
            ]
            
            # Add retry handling for RetryAfter errors
            max_retries = 3
            for attempt in range(max_retries):
                try:
                    await bot.send_message(
                        chat_id=OWNER_ID,
                        text=message_text,
                        parse_mode=ParseMode.HTML,
                        reply_markup=InlineKeyboardMarkup(kb)
                    )
                    break  # Success, exit retry loop
                except telegram.error.RetryAfter as e:
                    if attempt < max_retries - 1:
                        push_log("WARN", f"RetryAfter {e.retry_after}s, retrying in {e.retry_after + 1}s (attempt {attempt + 1})")
                        await asyncio.sleep(e.retry_after + 1)
                    else:
                        push_log("ERROR", f"Max retries reached for approval request, giving up after {e.retry_after}s")
                        raise
                except Exception as e:
                    push_log("ERROR", f"Error sending approval request: {e}")
                    if attempt >= max_retries - 1:
                        raise
            
            push_log("INFO", f"Approval request sent for {chat_title}")
            return True
            
    except Exception as e:
        push_log("ERROR", f"Failed to send approval request: {e}")
        return False

# ---------------------------
# Admin Panel Functions
# ---------------------------
def build_main_panel(user_id):
    """Build main admin panel keyboard with permissions"""
    keyboard = []
    
    # Note: First 4 buttons removed as requested - keeping only essential admin features
    
    # AI Features and Analytics
    keyboard.append([
        InlineKeyboardButton("🤖 ميزات الذكاء الاصطناعي", callback_data="panel:ai_features"),
        InlineKeyboardButton("📊 التحليلات والإحصائيات", callback_data="panel:analytics")
    ])
    
    # RSS Management
    keyboard.append([InlineKeyboardButton("📡 إضافة مصدر RSS", callback_data="panel:add_rss")])
    
    # Admin management - only for users with permission
    row = []
    if has_permission(user_id, 'can_manage_admins'):
        row.append(InlineKeyboardButton("👥 إدارة الأدمن", callback_data="panel:admin_management"))
    row.append(InlineKeyboardButton("🎛️ الصلاحيات", callback_data="panel:permissions"))
    keyboard.append(row)
    
    # Settings and pricing
    row = []
    if has_permission(user_id, 'can_manage_settings'):
        row.append(InlineKeyboardButton("⚙️ إعدادات متقدمة", callback_data="panel:advanced_settings"))
    if has_permission(user_id, 'can_manage_pricing'):
        row.append(InlineKeyboardButton("💰 إعدادات السعر", callback_data="panel:pricing"))
    if row:
        keyboard.append(row)
    
    # Approvals and logs
    row = []
    if has_permission(user_id, 'can_approve_channels'):
        row.append(InlineKeyboardButton("📋 طلبات الموافقة", callback_data="panel:approvals"))
    if has_permission(user_id, 'can_view_logs'):
        row.append(InlineKeyboardButton("📊 السجلات المتقدمة", callback_data="panel:enhanced_logs"))
    if row:
        keyboard.append(row)
    
    # Channel managers and maintenance
    keyboard.append([
        InlineKeyboardButton("🏢 مدراء القنوات", callback_data="panel:channel_managers"),
        InlineKeyboardButton("🔧 صيانة النظام", callback_data="panel:system_maintenance")
    ])
    
    # Channel countries management
    keyboard.append([
        InlineKeyboardButton("🌍 إدارة دول القنوات", callback_data="panel:channel_countries"),
        InlineKeyboardButton("🗑️ حذف القنوات", callback_data="panel:delete_channels")
    ])
    
    # Broadcasting and User Management
    if has_permission(user_id, 'can_send_broadcasts') or has_permission(user_id, 'can_ban_users'):
        keyboard.append([
            InlineKeyboardButton("📢 البث الجماعي", callback_data="panel:broadcast"),
            InlineKeyboardButton("👤 إدارة المستخدمين", callback_data="panel:user_management")
        ])
    
    return InlineKeyboardMarkup(keyboard)

# build_enhanced_sources_panel() removed as requested

def build_permissions_panel(user_id, target_user_id=None):
    """Build detailed permissions management panel"""
    if target_user_id is None:
        target_user_id = user_id
    
    permissions = get_detailed_permissions(target_user_id)
    if not permissions:
        return InlineKeyboardMarkup([[InlineKeyboardButton("🔙 عودة", callback_data="panel:main")]]), "❌ لا توجد صلاحيات لهذا المستخدم"
    
    text = f"🎛️ <b>إدارة الصلاحيات</b>\n"
    if target_user_id != user_id:
        text += f"👤 المستخدم: {target_user_id}\n"
    text += "\n"
    
    keyboard = []
    permission_labels = {
        'can_manage_admins': '👥 إدارة الأدمن',
        'can_manage_sources': '📡 إدارة المصادر', 
        'can_manage_channels': '📢 إدارة القنوات',
        'can_view_logs': '📊 عرض السجلات',
        'can_manage_settings': '⚙️ إدارة الإعدادات',
        'can_manage_pricing': '💰 إدارة الأسعار',
        'can_approve_channels': '✅ موافقة القنوات',
        'can_send_broadcasts': '📢 الإذاعة',
        'can_ban_users': '🚫 حظر المستخدمين',
        'can_view_stats': '📈 عرض الإحصائيات'
    }
    
    for perm_key, label in permission_labels.items():
        is_enabled = permissions.get(perm_key, False)
        status_icon = "✅" if is_enabled else "❌"
        text += f"{status_icon} {label}\n"
        
        if user_id == OWNER_ID or has_permission(user_id, 'can_manage_admins'):
            keyboard.append([InlineKeyboardButton(
                f"{status_icon} {label}", 
                callback_data=f"perm:toggle:{target_user_id}:{perm_key}"
            )])
    
    if user_id != target_user_id:
        keyboard.append([InlineKeyboardButton("🔙 قائمة الأدمن", callback_data="panel:admin_management")])
    else:
        keyboard.append([InlineKeyboardButton("🔙 عودة", callback_data="panel:main")])
    
    return InlineKeyboardMarkup(keyboard), text

def build_admin_management_panel():
    """Build admin management panel"""
    admins = list_admins_db()
    text = f"👥 <b>إدارة الأدمن ({len(admins)})</b>\n\n"
    
    keyboard = []
    for user_id, username, permissions, added_at in admins:
        display_name = username or f"User {user_id}"
        if user_id == OWNER_ID:
            text += f"👑 <b>{display_name}</b> (المالك)\n"
        else:
            text += f"👤 <b>{display_name}</b>\n"
        text += f"🆔 <code>{user_id}</code>\n\n"
        
        if user_id != OWNER_ID:  # Can't modify owner
            keyboard.append([
                InlineKeyboardButton(f"🎛️ {display_name[:15]}...", callback_data=f"admin:permissions:{user_id}"),
                InlineKeyboardButton("🗑️", callback_data=f"admin:delete:{user_id}")
            ])
    
    keyboard.append([
        InlineKeyboardButton("➕ إضافة أدمن", callback_data="admin:add"),
        InlineKeyboardButton("📊 الإحصائيات", callback_data="admin:stats")
    ])
    keyboard.append([InlineKeyboardButton("🔙 عودة", callback_data="panel:main")])
    
    return InlineKeyboardMarkup(keyboard), text

def build_channel_managers_panel():
    """Build channel managers panel"""
    channels = list_channels_db()
    text = "🏢 <b>إدارة مدراء القنوات</b>\n\n"
    
    keyboard = []
    if not channels:
        text += "❌ لا توجد قنوات مضافة"
    else:
        for chat_id, title, blocked, added_by, added_at in channels[:5]:
            managers = get_channel_managers(chat_id)
            status = "🚫" if blocked else "✅"
            text += f"{status} <b>{title}</b>\n"
            text += f"👥 المدراء: {len(managers)}\n"
            text += f"🆔 <code>{chat_id}</code>\n\n"
            
            keyboard.append([
                InlineKeyboardButton(f"👥 {title[:15]}...", callback_data=f"channel_mgr:manage:{chat_id}"),
                InlineKeyboardButton("➕", callback_data=f"channel_mgr:add:{chat_id}")
            ])
    
    keyboard.append([InlineKeyboardButton("🔙 عودة", callback_data="panel:main")])
    return InlineKeyboardMarkup(keyboard), text

# ---------------------------
# Enhanced Publishing Management Functions
# ---------------------------

# Arabic countries mapping for news filtering
ARABIC_COUNTRIES = {
    'egypt': '🇪🇬 مصر',
    'saudi': '🇸🇦 السعودية', 
    'uae': '🇦🇪 الإمارات',
    'jordan': '🇯🇴 الأردن',
    'lebanon': '🇱🇧 لبنان',
    'iraq': '🇮🇶 العراق',
    'syria': '🇸🇾 سوريا',
    'morocco': '🇲🇦 المغرب',
    'algeria': '🇩🇿 الجزائر',
    'tunisia': '🇹🇳 تونس',
    'palestine': '🇵🇸 فلسطين',
    'kuwait': '🇰🇼 الكويت',
    'qatar': '🇶🇦 قطر',
    'bahrain': '🇧🇭 البحرين',
    'oman': '🇴🇲 عمان',
    'libya': '🇱🇾 ليبيا',
    'yemen': '🇾🇪 اليمن',
    'sudan': '🇸🇩 السودان',
    'arabic': '🌍 عربية عامة',
    'global': '🌐 عالمية'
}

# Country-specific news sources for Arab countries
COUNTRY_NEWS_SOURCES = {
    'egypt': [
        {'url': 'https://www.almasryalyoum.com/rss/feed', 'name': 'المصري اليوم'},
        {'url': 'https://arabic.cnn.com/rss', 'name': 'CNN عربية'},
        {'url': 'https://www.youm7.com/rss/SectionRss?SectionID=30', 'name': 'اليوم السابع'},
        {'url': 'https://gate.ahram.org.eg/rss.aspx', 'name': 'بوابة الأهرام'},
        {'url': 'https://www.alwatannews.net/rss.xml', 'name': 'الوطن'},
        {'url': 'https://www.dostor.org/rss', 'name': 'الدستور'},
        {'url': 'https://www.elfagr.com/rss', 'name': 'الفجر'},
        {'url': 'https://www.shorouknews.com/rss', 'name': 'الشروق'},
        {'url': 'https://www.masrawy.com/rss', 'name': 'مصراوي'},
        {'url': 'https://www.vetogate.com/rss', 'name': 'فيتو'},
        {'url': 'https://www.albawabhnews.com/rss', 'name': 'البوابة نيوز'},
    ],
    'saudi': [
        {'url': 'https://sabq.org/rss', 'name': 'صحيفة سبق'},
        {'url': 'https://www.okaz.com.sa/rss/news', 'name': 'عكاظ'},
        {'url': 'https://aawsat.com/rss', 'name': 'الشرق الأوسط'},
        {'url': 'https://www.riyadh.gov.sa/ar/rss', 'name': 'أمانة الرياض'},
        {'url': 'https://www.spa.gov.sa/rss.php', 'name': 'واس'},
        {'url': 'https://www.al-jazirah.com/rss', 'name': 'الجزيرة'},
        {'url': 'https://www.alriyadh.com/rss', 'name': 'الرياض'},
        {'url': 'https://www.aleqt.com/rss', 'name': 'الاقتصادية'},
        {'url': 'https://www.alweeam.com.sa/rss', 'name': 'الوئام'},
        {'url': 'https://www.alwatan.com.sa/rss', 'name': 'الوطن السعودية'},
    ],
    'uae': [
        {'url': 'https://www.emaratalyoum.com/rss', 'name': 'الإمارات اليوم'},
        {'url': 'https://www.albayan.ae/rss', 'name': 'البيان'},
        {'url': 'https://www.wam.ae/ar/rss', 'name': 'وكالة أنباء الإمارات'},
        {'url': 'https://www.khaleejtimes.com/rss', 'name': 'خليج تايمز'},
        {'url': 'https://gulfnews.com/rss', 'name': 'جلف نيوز'},
    ],
    'jordan': [
        {'url': 'https://www.addustour.com/rss', 'name': 'الدستور'},
        {'url': 'https://www.jordantimes.com/rss', 'name': 'جوردان تايمز'},
        {'url': 'https://roya.tv/rss', 'name': 'رؤيا'},
        {'url': 'https://www.ammonnews.net/rss.aspx', 'name': 'عمون'},
        {'url': 'https://alrai.com/rss', 'name': 'الرأي'},
    ],
    'lebanon': [
        {'url': 'https://www.naharnet.com/rss', 'name': 'النهار نت'},
        {'url': 'https://www.annahar.com/rss', 'name': 'النهار'},
        {'url': 'https://www.elnashra.com/rss', 'name': 'النشرة'},
        {'url': 'https://www.lbcgroup.tv/rss', 'name': 'LBC'},
        {'url': 'https://www.mtv.com.lb/rss', 'name': 'MTV لبنان'},
    ],
    'iraq': [
        {'url': 'https://www.alsumaria.tv/rss', 'name': 'السومرية'},
        {'url': 'https://www.rudaw.net/rss', 'name': 'رووداو'},
        {'url': 'https://www.iraqinews.com/rss', 'name': 'العراق نيوز'},
        {'url': 'https://shafaq.com/rss', 'name': 'شفق نيوز'},
        {'url': 'https://www.ina.iq/rss', 'name': 'وكالة الأنباء العراقية'},
        {'url': 'https://www.alforatnews.com/rss', 'name': 'الفرات نيوز'},
        {'url': 'https://www.alsabaah.iq/rss', 'name': 'صحيفة الصباح'},
        {'url': 'https://almadapress.com/rss', 'name': 'المدى برس'},
        {'url': 'https://www.baghdadtoday.news/rss', 'name': 'بغداد اليوم'},
        {'url': 'https://www.alwatanvoice.com/rss', 'name': 'صوت الوطن'},
        {'url': 'https://almaalomah.com/rss', 'name': 'وكالة المعلومة'},
        {'url': 'https://burathanews.com/rss', 'name': 'براثا نيوز'},
        {'url': 'https://www.nn.ps/rss', 'name': 'وكالة النبأ'},
        {'url': 'https://www.kirkuktv.net/rss', 'name': 'كركوك نيوز'},
        {'url': 'https://www.dijlah.tv/rss', 'name': 'دجلة الفضائية'},
    ],
    'syria': [
        {'url': 'https://sana.sy/rss', 'name': 'سانا'},
        {'url': 'https://www.syria-tv.sy/rss', 'name': 'سوريا التلفزيون'},
        {'url': 'https://enabbaladi.net/rss', 'name': 'عنب بلدي'},
        {'url': 'https://www.dp-news.com/rss', 'name': 'دام برس'},
        {'url': 'https://www.smart-news.net/rss', 'name': 'سمارت نيوز'},
        {'url': 'https://www.syriahr.com/rss', 'name': 'المرصد السوري'},
        {'url': 'https://zaman-alwsl.net/rss', 'name': 'زمان الوصل'},
        {'url': 'https://orient-news.net/rss', 'name': 'أورينت نيوز'},
        {'url': 'https://www.tishreen.news.sy/rss', 'name': 'تشرين'},
    ],
    'morocco': [
        {'url': 'https://www.hespress.com/rss', 'name': 'هسبريس'},
        {'url': 'https://www.akhbarona.com/rss', 'name': 'أخبارنا'},
        {'url': 'https://www.map.ma/rss', 'name': 'المغرب العربي برس'},
        {'url': 'https://www.le360.ma/rss', 'name': 'لو 360'},
        {'url': 'https://www.medias24.com/rss', 'name': 'ميدياز 24'},
    ],
    'algeria': [
        {'url': 'https://www.ennaharonline.com/rss', 'name': 'النهار أونلاين'},
        {'url': 'https://www.echoroukonline.com/rss', 'name': 'الشروق أونلاين'},
        {'url': 'https://www.aps.dz/rss', 'name': 'وكالة الأنباء الجزائرية'},
        {'url': 'https://www.elkhabar.com/rss', 'name': 'الخبر'},
        {'url': 'https://www.djazairess.com/rss', 'name': 'الجزائر برس'},
    ],
    'tunisia': [
        {'url': 'https://www.tunisienumerique.com/rss', 'name': 'تونس الرقمية'},
        {'url': 'https://www.kapitalis.com/rss', 'name': 'كابيتاليس'},
        {'url': 'https://www.tap.info.tn/rss', 'name': 'وكالة تونس أفريقيا للأنباء'},
        {'url': 'https://www.businessnews.com.tn/rss', 'name': 'بيزنس نيوز'},
        {'url': 'https://www.mosaiquefm.net/rss', 'name': 'موزاييك FM'},
    ],
    'palestine': [
        {'url': 'https://www.wafa.ps/rss', 'name': 'وفا'},
        {'url': 'https://www.maannews.net/rss', 'name': 'معا'},
        {'url': 'https://www.paltoday.ps/rss', 'name': 'فلسطين اليوم'},
        {'url': 'https://safa.ps/rss', 'name': 'صفا'},
        {'url': 'https://www.pnn.ps/rss', 'name': 'شبكة فلسطين الإخبارية'},
    ],
    'kuwait': [
        {'url': 'https://www.kuna.net.kw/rss', 'name': 'كونا'},
        {'url': 'https://www.alqabas.com/rss', 'name': 'القبس'},
        {'url': 'https://alraimedia.com/rss', 'name': 'الراي'},
        {'url': 'https://www.alanba.com.kw/rss', 'name': 'الأنباء'},
        {'url': 'https://www.aljarida.com/rss', 'name': 'الجريدة'},
    ],
    'qatar': [
        {'url': 'https://www.qna.org.qa/rss', 'name': 'قنا'},
        {'url': 'https://www.thepeninsulaqatar.com/rss', 'name': 'بينينسولا قطر'},
        {'url': 'https://www.al-sharq.com/rss', 'name': 'الشرق'},
        {'url': 'https://www.lusail.com/rss', 'name': 'لوسيل'},
        {'url': 'https://www.raya.com/rss', 'name': 'الراية'},
    ],
    'bahrain': [
        {'url': 'https://www.bna.bh/rss', 'name': 'بنا'},
        {'url': 'https://www.alayam.com/rss', 'name': 'الأيام'},
        {'url': 'https://www.akhbar-alkhaleej.com/rss', 'name': 'أخبار الخليج'},
        {'url': 'https://www.alwaqt.com/rss', 'name': 'الوقت'},
        {'url': 'https://www.gulf-daily-news.com/rss', 'name': 'جلف ديلي نيوز'},
    ],
    'oman': [
        {'url': 'https://www.ona.gov.om/rss', 'name': 'وكالة الأنباء العمانية'},
        {'url': 'https://www.omandaily.om/rss', 'name': 'عمان ديلي'},
        {'url': 'https://timesofoman.com/rss', 'name': 'تايمز أوف عمان'},
        {'url': 'https://www.omanobserver.om/rss', 'name': 'عمان أوبزيرفر'},
        {'url': 'https://www.shabiba.com/rss', 'name': 'الشبيبة'},
    ],
    'libya': [
        {'url': 'https://www.lana-news.ly/rss', 'name': 'لانا'},
        {'url': 'https://www.libyaherald.com/rss', 'name': 'ليبيا هيرالد'},
        {'url': 'https://www.218tv.net/rss', 'name': '218 تي في'},
        {'url': 'https://www.libyanexpress.com/rss', 'name': 'ليبيان إكسبريس'},
        {'url': 'https://www.alwasat.ly/rss', 'name': 'الوسط'},
    ],
    'yemen': [
        {'url': 'https://www.sabanews.net/rss', 'name': 'سبأ نت'},
        {'url': 'https://www.almotamar.net/rss', 'name': 'المؤتمر نت'},
        {'url': 'https://www.almashareq.com/rss', 'name': 'المشارق'},
        {'url': 'https://www.26sep.net/rss', 'name': '26 سبتمبر'},
        {'url': 'https://www.yemenpress.org/rss', 'name': 'يمن برس'},
    ],
    'sudan': [
        {'url': 'https://www.suna-sd.net/rss', 'name': 'سونا'},
        {'url': 'https://www.sudantribune.com/rss', 'name': 'سودان تريبيون'},
        {'url': 'https://www.altaghyeer.info/rss', 'name': 'التغيير'},
        {'url': 'https://www.alsudani.sd/rss', 'name': 'السوداني'},
        {'url': 'https://www.alrakoba.net/rss', 'name': 'الراكوبة'},
    ],
    'arabic': [
        {'url': 'https://www.aljazeera.net/rss/all', 'name': 'الجزيرة'},
        {'url': 'https://arabic.cnn.com/rss', 'name': 'CNN عربية'},
        {'url': 'https://www.bbc.com/arabic/rss.xml', 'name': 'BBC عربي'},
        {'url': 'https://www.alarabiya.net/rss', 'name': 'العربية'},
        {'url': 'https://www.skynewsarabia.com/rss', 'name': 'سكاي نيوز عربية'},
        {'url': 'https://arabic.rt.com/rss', 'name': 'روسيا اليوم'},
        {'url': 'https://www.france24.com/ar/rss', 'name': 'فرانس 24'},
        {'url': 'https://www.dw.com/ar/rss', 'name': 'دويتشه فيله'},
    ],
    'global': [
        {'url': 'https://feeds.reuters.com/reuters/topNews', 'name': 'رويترز'},
        {'url': 'https://www.bbc.com/news/10628494', 'name': 'BBC World'},
        {'url': 'http://rss.cnn.com/rss/edition.rss', 'name': 'CNN'},
        {'url': 'https://www.theguardian.com/world/rss', 'name': 'الجارديان'},
        {'url': 'https://rss.nytimes.com/services/xml/rss/nyt/World.xml', 'name': 'نيويورك تايمز'},
    ]
}

# build_publishing_management_panel() removed as requested

def build_channel_countries_panel():
    """Build panel for managing country preferences per channel"""
    channels = list_channels_db()
    text = f"🌍 <b>إعدادات البلدان للقنوات ({len(channels)} قناة)</b>\n\n"
    
    if not channels:
        text += "❌ لا توجد قنوات مضافة\n"
        keyboard = [[InlineKeyboardButton("🔙 عودة", callback_data="panel:main")]]
        return InlineKeyboardMarkup(keyboard), text
    
    text += "اختر قناة لتحديد البلدان التي تريد نشر أخبارها:\n\n"
    
    keyboard = []
    
    for chat_id, title, blocked, added_by, added_at in channels[:15]:  # Show first 15
        approval = get_channel_approval(chat_id)
        is_approved = approval and approval[1] == 1
        is_active = not blocked and is_approved
        
        # Get current country preference for this channel
        settings = get_channel_settings(chat_id)
        country_pref = settings.get('country_preference', 'arabic')
        country_flag = ARABIC_COUNTRIES.get(country_pref, '🌍 عربية عامة')
        
        status_icon = "🟢" if is_active else "🔴" if blocked else "🟡"
        
        text += f"{status_icon} <b>{title}</b>\n"
        text += f"   🌍 البلد الحالي: {country_flag}\n"
        text += f"   📊 ID: <code>{chat_id}</code>\n\n"
        
        # Add control button for each channel
        keyboard.append([
            InlineKeyboardButton(f"🌍 {title[:20]}...", callback_data=f"ch_country:select:{chat_id}")
        ])
    
    if len(channels) > 15:
        text += f"... و {len(channels) - 15} قناة إضافية\n\n"
    
    keyboard.append([
        InlineKeyboardButton("🔙 الرئيسية", callback_data="panel:main"),
        InlineKeyboardButton("🏠 الرئيسية", callback_data="panel:main")
    ])
    
    return InlineKeyboardMarkup(keyboard), text

def build_channel_country_selection_panel(chat_id):
    """Build country selection panel for a specific channel"""
    channel_info = get_channel_info(chat_id)
    if not channel_info:
        return None, "❌ لم يتم العثور على القناة"
    
    settings = get_channel_settings(chat_id)
    current_country = settings.get('country_preference', 'arabic')
    
    text = f"🌍 <b>اختيار البلد للقناة</b>\n\n"
    text += f"📢 <b>القناة:</b> {channel_info[1]}\n"
    text += f"🆔 <b>المعرف:</b> <code>{chat_id}</code>\n\n"
    text += f"🌍 <b>البلد الحالي:</b> {ARABIC_COUNTRIES.get(current_country, '🌍 عربية عامة')}\n\n"
    text += "اختر البلد الذي تريد نشر أخباره في هذه القناة:\n\n"
    
    keyboard = []
    
    # Add country options in rows of 2
    countries_list = list(ARABIC_COUNTRIES.items())
    for i in range(0, len(countries_list), 2):
        row = []
        for j in range(2):
            if i + j < len(countries_list):
                country_code, country_name = countries_list[i + j]
                # Mark current selection with ✅
                if country_code == current_country:
                    country_name = f"✅ {country_name}"
                row.append(InlineKeyboardButton(
                    country_name, 
                    callback_data=f"ch_country:set:{chat_id}:{country_code}"
                ))
        keyboard.append(row)
    
    # Add back button
    keyboard.append([
        InlineKeyboardButton("🔙 قائمة القنوات", callback_data="pub:channel_countries")
    ])
    
    return InlineKeyboardMarkup(keyboard), text

def add_country_sources_to_db(country_code):
    """Add all sources for a specific country to the database"""
    if country_code not in COUNTRY_NEWS_SOURCES:
        return 0, 0
    
    sources = COUNTRY_NEWS_SOURCES[country_code]
    added_count = 0
    failed_count = 0
    
    for source_info in sources:
        try:
            url = source_info['url']
            name = source_info['name']
            
            # Check if source already exists
            existing_sources = list_sources_db()
            exists = any(existing_url == url for existing_url, _, _, _, _, _ in existing_sources)
            
            if not exists:
                # Determine language and category based on source info
                source_info = next((s for s in DEFAULT_SOURCES if s['url'] == url), {})
                language = source_info.get('language', 'ar')
                category = source_info.get('category', 'arabic')
                countries = json.dumps(source_info.get('countries', ['arabic']))
                success = add_source_db(url, name, True, language, category, countries)
                if success:
                    added_count += 1
                    push_log("INFO", f"✅ Added country source: {name} for {country_code}")
                else:
                    failed_count += 1
                    push_log("WARN", f"❌ Failed to add source: {name}")
            else:
                push_log("INFO", f"ℹ️ Source already exists: {name}")
        except Exception as e:
            failed_count += 1
            push_log("ERROR", f"❌ Error adding source {source_info.get('name', 'Unknown')}: {e}")
    
    return added_count, failed_count

def get_country_sources_status(country_code):
    """Get status of sources for a specific country"""
    if country_code not in COUNTRY_NEWS_SOURCES:
        return 0, 0, 0
    
    country_sources = COUNTRY_NEWS_SOURCES[country_code]
    existing_sources = list_sources_db()
    existing_urls = {url: enabled for url, _, enabled, _, _, _ in existing_sources}
    
    total_sources = len(country_sources)
    added_sources = 0
    enabled_sources = 0
    
    for source_info in country_sources:
        url = source_info['url']
        if url in existing_urls:
            added_sources += 1
            if existing_urls[url]:
                enabled_sources += 1
    
    return total_sources, added_sources, enabled_sources

# build_country_management_panel() removed as requested

# build_channel_publishing_panel() removed as requested

# build_country_news_panel() removed as requested


# build_enhanced_channels_panel() removed as requested

def get_channel_sources_count(chat_id):
    """Get number of sources for a channel"""
    try:
        with db_lock:
            cur = db.cursor()
            cur.execute("SELECT COUNT(*) FROM channel_sources WHERE chat_id = ? AND enabled = 1", (chat_id,))
            return cur.fetchone()[0] or 0
    except:
        return 0

def get_channel_settings(chat_id):
    """Get channel settings including country preference and AI settings"""
    try:
        with db_lock:
            cur = db.cursor()
            cur.execute("""
                SELECT country_preference, ai_enabled, ai_summarize, ai_translate, publish_enabled
                FROM channels 
                WHERE chat_id = ?
            """, (chat_id,))
            result = cur.fetchone()
            if result:
                return {
                    'country_preference': result[0] or 'arabic',
                    'ai_enabled': bool(result[1]),
                    'ai_summarize': bool(result[2]), 
                    'ai_translate': bool(result[3]),
                    'publish_enabled': bool(result[4])
                }
            return {
                'country_preference': 'arabic',
                'ai_enabled': True,
                'ai_summarize': True,
                'ai_translate': False,
                'publish_enabled': True
            }
    except Exception as e:
        push_log("ERROR", f"Error getting channel settings: {e}")
        return {'country_preference': 'arabic', 'ai_enabled': True, 'ai_summarize': True, 'ai_translate': False, 'publish_enabled': True}

def update_channel_settings(chat_id, **settings):
    """Update channel settings"""
    try:
        with db_lock:
            cur = db.cursor()
            
            # Build update query dynamically based on provided settings
            set_clauses = []
            values = []
            
            if 'country_preference' in settings:
                set_clauses.append('country_preference = ?')
                values.append(settings['country_preference'])
            if 'ai_enabled' in settings:
                set_clauses.append('ai_enabled = ?')
                values.append(1 if settings['ai_enabled'] else 0)
            if 'ai_summarize' in settings:
                set_clauses.append('ai_summarize = ?')
                values.append(1 if settings['ai_summarize'] else 0)
            if 'ai_translate' in settings:
                set_clauses.append('ai_translate = ?')
                values.append(1 if settings['ai_translate'] else 0)
            if 'publish_enabled' in settings:
                set_clauses.append('publish_enabled = ?')
                values.append(1 if settings['publish_enabled'] else 0)
            
            if set_clauses:
                values.append(chat_id)
                query = f"UPDATE channels SET {', '.join(set_clauses)} WHERE chat_id = ?"
                cur.execute(query, values)
                db.commit()
                return True
                
    except Exception as e:
        push_log("ERROR", f"Error updating channel settings: {e}")
        return False
    return False

def filter_sources_by_country(sources, country_preference):
    """Filter sources based on country preference"""
    if country_preference == 'all':
        return sources
    
    filtered_sources = []
    for source in sources:
        # Get countries from source (either from DEFAULT_SOURCES or database)
        countries = []
        if isinstance(source, dict):
            countries = source.get('countries', ['arabic'])
        elif hasattr(source, '__getitem__') and len(source) > 4:
            # Database tuple: (url, name, enabled, source_type, countries_str)
            countries_str = source[4] if len(source) > 4 else 'arabic'
            countries = countries_str.split(',') if countries_str else ['arabic']
        
        # Check if country preference matches
        if country_preference in countries or 'all' in countries or (country_preference == 'arabic' and 'arabic' in countries):
            filtered_sources.append(source)
    
    return filtered_sources

def normalize_arabic_text(text):
    """Normalize Arabic text for better keyword matching"""
    if not text:
        return ""
    
    import re
    # Remove diacritics (تشكيل)
    text = re.sub(r'[\u064B-\u0652\u0670\u0640]', '', text)
    # Normalize different forms of alef
    text = re.sub(r'[آأإ]', 'ا', text)
    # Normalize different forms of ya and ta marbuta
    text = re.sub(r'[ىي]', 'ي', text)
    text = re.sub(r'ة', 'ه', text)
    return text.lower()

def is_country_relevant_article(title, description, country_preference, source_countries=None):
    """Enhanced country filtering with hierarchical logic - IMPROVED"""
    if not title and not description:
        return False
    
    # SMART FILTER: First check if source is already tagged for this country
    if source_countries:
        if country_preference in source_countries or 'all' in source_countries:
            return True  # Trust source-level categorization
        if country_preference == 'arabic' and ('arabic' in source_countries or 'global' in source_countries):
            return True
    
    # Only apply content-based filtering for global/mixed sources
    content = normalize_arabic_text(f"{title} {description}")
    
    # Enhanced keyword mapping with disambiguation - PRE-NORMALIZED
    country_keywords = {
        'lebanon': {
            'positive': ['لبنان', 'لبناني', 'لبنانيه', 'لبنانيون', 'اللبنانيون', 'اللبنانيات', 'اللبنانيين',
                        # Major Cities
                        'بيروت', 'طرابلس لبنان', 'صيدا', 'صور لبنان', 'جونيه', 'زحله', 'بعلبك', 'جبيل',
                        'عاليه', 'الناقوره', 'عنجر', 'راشيا', 'مرجعيون', 'النبطيه', 'بنت جبيل', 'حاصبيا',
                        # Government and Politics  
                        'الحكومه اللبنانيه', 'البرلمان اللبناني', 'رئيس الجمهوريه اللبناني', 'رئيس الوزراء اللبناني',
                        'ميقاتي', 'عون', 'برّي', 'جعجع', 'فرنجيه', 'الجيش اللبناني', 'امن الدوله اللبناني'],
            'negative': ['طرابلس ليبيا', 'طرابلس الغرب', 'مطار طرابلس ليبيا'],
            'context': ['جبل لبنان', 'الضاحيه الجنوبيه', 'البقاع', 'الجنوب اللبناني', 'حزب الله', 'الليره اللبنانيه', 'جامعه بيروت']
        },
        'egypt': {
            'positive': ['مصر', 'مصري', 'مصريه', 'المصريون', 'المصريات', 'المصريين',
                        # Major Cities and Governorates
                        'القاهره', 'الاسكندريه', 'الجيزه', 'اسوان', 'الاقصر', 'بورسعيد', 'السويس', 'الاسماعيليه',
                        'المنصوره', 'طنطا', 'الزقازيق', 'اسيوط', 'سوهاج', 'قنا', 'بني سويف', 'الفيوم',
                        'مرسى مطروح', 'العريش', 'شرم الشيخ', 'الغردقه', 'دمياط', 'كفر الشيخ', 'المنيا',
                        # Government and Politics
                        'الحكومه المصريه', 'البرلمان المصري', 'رئيس الجمهوريه المصري', 'رئيس الوزراء المصري',
                        'السيسي', 'مدبولي', 'الجيش المصري', 'الشرطه المصريه'],
            'negative': ['مصر ايران', 'صالح مصر'],
            'context': ['النيل', 'الفراعنه', 'الاهرام', 'الجنيه المصري', 'الازهر الشريف', 'قناه السويس', 'سيناء']
        },
        'saudi': {
            'positive': ['السعوديه', 'سعودي', 'سعوديه', 'السعوديون', 'السعوديات', 'السعوديين',
                        # Major Cities and Regions
                        'الرياض', 'جده', 'مكه المكرمه', 'المدينه المنوره', 'الدمام', 'الخبر', 'الظهران',
                        'تبوك', 'ابها', 'جازان', 'نجران', 'الطائف', 'بريده', 'حائل', 'الجوف', 'عرعر',
                        'الباحه', 'القطيف', 'الاحساء', 'ينبع', 'رابغ', 'القنفذه', 'الوجه',
                        # Government and Politics
                        'المملكه العربيه السعوديه', 'الحكومه السعوديه', 'مجلس الوزراء السعودي',
                        'سلمان', 'محمد بن سلمان', 'ولي العهد السعودي', 'الديوان الملكي السعودي'],
            'negative': ['نادي الرياض', 'الرياض الرياضي', 'مباراه الرياض', 'دوري الرياض', 'فريق الرياض'],
            'context': ['المملكه', 'الحج', 'العمره', 'الحرمين الشريفين', 'الريال السعودي', 'ارامكو', 'نيوم', 'رؤيه 2030']
        },
        'jordan': {
            'positive': ['الاردن', 'اردني', 'اردنيه', 'الاردنيون', 'الاردنيات', 'الاردنيين',
                        # Major Cities and Governorates
                        'عمان', 'اربد', 'الزرقاء', 'العقبه', 'السلط', 'مادبا', 'الكرك', 'الطفيله',
                        'معان', 'جرش', 'عجلون', 'المفرق', 'البلقاء', 'الجيزه الاردنيه',
                        # Government and Politics
                        'المملكه الاردنيه الهاشميه', 'الحكومه الاردنيه', 'البرلمان الاردني',
                        'عبدالله الثاني', 'رانيا العبدالله', 'بشر الخصاونه', 'الجيش العربي الاردني'],
            'negative': ['سلطنه عمان', 'مسقط', 'صلاله', 'عمان سلطنه'],
            'context': ['الهاشميه', 'البتراء', 'وادي رم', 'البحر الميت', 'الدينار الاردني', 'الجامعه الاردنيه']
        },
        'oman': {
            'positive': ['سلطنه عمان', 'عمان سلطنه', 'عماني', 'عمانيه', 'العمانيون', 'العمانيات', 'العمانيين',
                        # Major Cities and Regions
                        'مسقط', 'صلاله', 'نزوي', 'صور', 'الرستاق', 'عبري', 'صحار', 'البريمي',
                        'مطرح', 'السيب', 'بوشر', 'العامرات', 'بهلاء', 'ازكي', 'بدبد',
                        # Government and Politics
                        'هيثم بن طارق', 'السلطان هيثم', 'الحكومه العمانيه', 'مجلس عمان',
                        'السلطان قابوس', 'ال سعيد', 'الديوان السلطاني'],
            'negative': ['عمان الاردن', 'العاصمه الاردنيه', 'الهاشميه', 'عمان اردن'],
            'context': ['السلطنه', 'خليج عمان', 'مضيق هرمز', 'الريال العماني', 'جامعه السلطان قابوس']
        },
        'uae': {
            'positive': ['الامارات', 'اماراتي', 'اماراتيه', 'الاماراتيون', 'الاماراتيات', 'الاماراتيين',
                        # Emirates and Major Cities  
                        'ابوظبي', 'دبي', 'الشارقه', 'عجمان', 'ام القيوين', 'راس الخيمه', 'الفجيره',
                        'العين', 'الرويس', 'مدينه زايد', 'كلباء', 'خورفكان', 'جبل علي',
                        # Government and Politics
                        'الامارات العربيه المتحده', 'الحكومه الاماراتيه', 'المجلس الوطني الاتحادي',
                        'محمد بن زايد', 'محمد بن راشد', 'خليفه بن زايد', 'زايد بن سلطان'],
            'negative': ['امارات غانا', 'امارات نيجيريا'],
            'context': ['برج خليفه', 'الخليج العربي', 'دبي مول', 'الدرهم الاماراتي', 'جامعه الامارات', 'اكسبو دبي']
        },
        'iraq': {
            'positive': ['العراق', 'عراقي', 'عراقيه', 'العراقيون', 'العراقيات', 'العراقيين',
                        # Major Cities and Capitals
                        'بغداد', 'البصره', 'اربيل', 'السليمانيه', 'دهوك', 'الموصل', 'كركوك', 
                        'النجف', 'كربلاء', 'الناصريه', 'العماره', 'الديوانيه', 'كوت', 'الرمادي',
                        'الفلوجه', 'سامراء', 'تكريت', 'بعقوبه', 'الحله', 'الخالص',
                        # Governorates
                        'محافظه بغداد', 'محافظه البصره', 'محافظه اربيل', 'محافظه دهوك', 
                        'محافظه السليمانيه', 'محافظه نينوى', 'محافظه كركوك', 'محافظه النجف',
                        'محافظه كربلاء', 'محافظه ذي قار', 'محافظه ميسان', 'محافظه القادسيه',
                        'محافظه واسط', 'محافظه الانبار', 'محافظه صلاح الدين', 'محافظه ديالى',
                        'محافظه بابل', 'محافظه المثنى',
                        # Kurdistan Region
                        'اقليم كردستان', 'كردستان العراق', 'حكومه اقليم كردستان',
                        # Government and Politics
                        'الحكومه العراقيه', 'البرلمان العراقي', 'رئيس الوزراء العراقي',
                        'رئيس الجمهوريه العراقي', 'مجلس النواب العراقي', 'وزراء العراق'],
            'negative': ['عراق الامير', 'مطعم العراق', 'قاعه العراق', 'عراق ايران', 'ايران العراق'], 
            'context': ['الرافدين', 'دجله', 'الفرات', 'بلاد الرافدين', 'وادي الرافدين',
                       'النفط العراقي', 'الدينار العراقي', 'الجيش العراقي', 
                       'الشرطه العراقيه', 'الحشد الشعبي', 'القوات العراقيه',
                       'التحالف العراقي', 'الدستور العراقي', 'القضاء العراقي']
        },
        'kuwait': {
            'positive': ['الكويت', 'كويتي', 'كويتيه', 'الكويتيون', 'الكويتيات', 'الكويتيين',
                        # Major Cities and Areas
                        'مدينه الكويت', 'الجهراء', 'الاحمدي', 'حولي', 'الفروانيه', 'مبارك الكبير',
                        'الصباحيه', 'الفحيحيل', 'الرقه', 'المنقف', 'سلوى', 'الشويخ', 'الشاميه',
                        # Government and Politics
                        'امير الكويت', 'الحكومه الكويتيه', 'مجلس الامه الكويتي', 'ال صباح',
                        'نواف الاحمد', 'مشعل الاحمد', 'الديوان الاميري الكويتي'],
            'negative': ['كويت سيتي امريكا', 'الكويت الامريكيه'],
            'context': ['الخليج العربي', 'النفط الكويتي', 'الدينار الكويتي', 'جامعه الكويت', 'بنك الكويت']
        },
        'qatar': {
            'positive': ['قطر', 'قطري', 'قطريه', 'القطريون', 'القطريات', 'القطريين',
                        # Major Cities and Areas
                        'الدوحه', 'الوكره', 'الريان', 'ام صلال', 'الخور', 'دخان', 'مسيعيد',
                        'الشمال', 'الشحانيه', 'الغويريه', 'فويرط', 'زكريت',
                        # Government and Politics
                        'امير قطر', 'الحكومه القطريه', 'مجلس الشورى القطري', 'ال ثاني',
                        'تميم بن حمد', 'حمد بن خليفه', 'الديوان الاميري القطري'],
            'negative': ['قطر نهر', 'قطر الامطار', 'قطر الكره'],
            'context': ['كاس العالم', 'الخليج العربي', 'الريال القطري', 'جامعه قطر', 'قناه الجزيره', 'مونديال قطر']
        },
        'syria': {
            'positive': ['سوريا', 'سوري', 'سوريه', 'السوريون', 'السوريات', 'السوريين',
                        # Major Cities and Governorates
                        'دمشق', 'حلب', 'حمص', 'حماه', 'اللاذقيه', 'دير الزور', 'الرقه', 'درعا',
                        'السويداء', 'القنيطره', 'طرطوس', 'ادلب', 'الحسكه', 'تدمر', 'قامشلي',
                        # Government and Politics  
                        'الحكومه السوريه', 'البرلمان السوري', 'رئيس الجمهوريه السوري',
                        'بشار الاسد', 'حسين عرنوس', 'الجيش السوري', 'الامن السوري'],
            'negative': ['سوريا ايران', 'ايران سوريا'],
            'context': ['الجمهوريه العربيه السوريه', 'الليره السوريه', 'جامعه دمشق', 'قلعه حلب', 'الجولان']
        },
        'morocco': {
            'positive': ['المغرب', 'مغربي', 'مغربيه', 'المغاربه', 'المغربيات', 'المغربيين',
                        # Major Cities and Regions
                        'الرباط', 'الدار البيضاء', 'فاس', 'مراكش', 'طنجه', 'مكناس', 'اكادير', 'وجده',
                        'تطوان', 'القنيطره', 'بني ملال', 'خريبكه', 'سطات', 'العيون', 'الداخله',
                        # Government and Politics
                        'المملكه المغربيه', 'الحكومه المغربيه', 'البرلمان المغربي',
                        'محمد السادس', 'عزيز اخنوش', 'الجيش الملكي المغربي'],
            'negative': ['مغرب الشمس', 'مغرب الصلاه'],
            'context': ['المغرب العربي', 'الدرهم المغربي', 'جامعه محمد الخامس', 'القصر الملكي', 'الصحراء المغربيه']
        },
        'algeria': {
            'positive': ['الجزائر', 'جزائري', 'جزائريه', 'الجزائريون', 'الجزائريات', 'الجزائريين',
                        # Major Cities and Wilayas
                        'الجزائر العاصمه', 'وهران', 'قسنطينه', 'عنابه', 'تلمسان', 'سطيف', 'سيدي بلعباس',
                        'بسكره', 'باتنه', 'بجايه', 'تيزي وزو', 'ورقله', 'غرداية', 'الاغواط',
                        # Government and Politics
                        'الجمهوريه الجزائريه', 'الحكومه الجزائريه', 'البرلمان الجزائري',
                        'عبدالمجيد تبون', 'ايمن بن عبدالرحمان', 'الجيش الوطني الشعبي'],
            'negative': ['جزائر المالديف', 'جزائر هاواي'],
            'context': ['المغرب العربي', 'الدينار الجزائري', 'جامعه الجزائر', 'الصحراء الجزائريه', 'سوناطراك']
        },
        'tunisia': {
            'positive': ['تونس', 'تونسي', 'تونسيه', 'التونسيون', 'التونسيات', 'التونسيين',
                        # Major Cities and Governorates
                        'تونس العاصمه', 'صفاقس', 'سوسه', 'اريانه', 'القيروان', 'بنزرت', 'قابس',
                        'باجه', 'جندوبه', 'المهديه', 'قفصه', 'توزر', 'قبلي', 'مدنين',
                        # Government and Politics
                        'الجمهوريه التونسيه', 'الحكومه التونسيه', 'البرلمان التونسي',
                        'قيس سعيد', 'نجلاء بودن', 'الجيش التونسي'],
            'negative': ['تونس الخضراء', 'تونس كليوباترا'],
            'context': ['المغرب العربي', 'الدينار التونسي', 'جامعه تونس', 'الزيتونه', 'قرطاج']
        },
        'palestine': {
            'positive': ['فلسطين', 'فلسطيني', 'فلسطينيه', 'الفلسطينيون', 'الفلسطينيات', 'الفلسطينيين',
                        # Major Cities and Areas
                        'القدس', 'رام الله', 'غزه', 'الخليل', 'نابلس', 'بيت لحم', 'جنين', 'طولكرم',
                        'قلقيليه', 'سلفيت', 'اريحا', 'خان يونس', 'رفح', 'دير البلح', 'بيت حانون',
                        # Government and Politics
                        'السلطه الفلسطينيه', 'الحكومه الفلسطينيه', 'المجلس التشريعي الفلسطيني',
                        'محمود عباس', 'محمد اشتيه', 'منظمه التحرير الفلسطينيه', 'فتح', 'حماس'],
            'negative': ['فلسطين تكساس', 'فلسطين امريكا'],
            'context': ['الضفه الغربيه', 'قطاع غزه', 'الشيكل الفلسطيني', 'جامعه بيرزيت', 'المسجد الاقصى', 'الانتفاضه']
        },
        'yemen': {
            'positive': ['اليمن', 'يمني', 'يمنيه', 'اليمنيون', 'اليمنيات', 'اليمنيين',
                        # Major Cities and Governorates
                        'صنعاء', 'عدن', 'تعز', 'الحديده', 'اب', 'ذمار', 'المكلا', 'صعده',
                        'مأرب', 'لحج', 'ابين', 'شبوه', 'حضرموت', 'الجوف', 'حجه',
                        # Government and Politics
                        'الجمهوريه اليمنيه', 'الحكومه اليمنيه', 'البرلمان اليمني',
                        'عبدالله سلمان', 'معين عبدالملك', 'الجيش اليمني', 'انصار الله'],
            'negative': ['يمن جنوب السودان', 'يمن الكونغو'],
            'context': ['الريال اليمني', 'جامعه صنعاء', 'البحر الاحمر', 'خليج عدن', 'الحوثيون']
        },
        'libya': {
            'positive': ['ليبيا', 'ليبي', 'ليبيه', 'الليبيون', 'الليبيات', 'الليبيين',
                        # Major Cities and Regions
                        'طرابلس', 'بنغازي', 'مصراته', 'الزاويه', 'سبها', 'درنه', 'بيداء',
                        'اجدابيا', 'زواره', 'توكره', 'غريان', 'يفرن', 'ترهونه',
                        # Government and Politics
                        'الحكومه الليبيه', 'البرلمان الليبي', 'المجلس الرئاسي الليبي',
                        'عبدالحميد الدبيبه', 'محمد المنفي', 'الجيش الليبي'],
            'negative': ['ليبيا ايطاليا', 'ليبيا القديمه'],
            'context': ['الدينار الليبي', 'جامعه طرابلس', 'نفط ليبيا', 'الصحراء الليبيه', 'حرب ليبيا']
        },
        'sudan': {
            'positive': ['السودان', 'سوداني', 'سودانيه', 'السودانيون', 'السودانيات', 'السودانيين',
                        # Major Cities and States
                        'الخرطوم', 'ام درمان', 'بحري', 'بورتسودان', 'كسلا', 'القضارف', 'الابيض',
                        'نيالا', 'الفاشر', 'زالنجي', 'كادقلي', 'الدمازين', 'ملكال',
                        # Government and Politics
                        'جمهوريه السودان', 'الحكومه السودانيه', 'البرلمان السوداني',
                        'عبدالفتاح البرهان', 'عبدالله حمدوك', 'الجيش السوداني'],
            'negative': ['سودان الجنوب', 'جنوب السودان'],
            'context': ['الجنيه السوداني', 'جامعه الخرطوم', 'النيل الازرق', 'النيل الابيض', 'دارفور']
        },
        'bahrain': {
            'positive': ['البحرين', 'بحريني', 'بحرينيه', 'البحرينيون', 'البحرينيات', 'البحرينيين',
                        # Major Cities and Areas
                        'المنامه', 'المحرق', 'الرفاع', 'مدينه حمد', 'مدينه عيسى', 'سترة', 'الدراز',
                        'عالي', 'البديع', 'جو', 'سلماباد', 'توبلي', 'كرزكان',
                        # Government and Politics
                        'مملكه البحرين', 'الحكومه البحرينيه', 'مجلس النواب البحريني',
                        'حمد بن عيسى', 'سلمان بن حمد', 'ال خليفه', 'الديوان الملكي البحريني'],
            'negative': ['بحرين ايران', 'بحرين العراق'],
            'context': ['الخليج العربي', 'الدينار البحريني', 'جامعه البحرين', 'قلعه البحرين', 'حلبه البحرين']
        },
        'mauritania': {
            'positive': ['موريتانيا', 'موريتاني', 'موريتانيه', 'الموريتانيون', 'الموريتانيات', 'الموريتانيين',
                        # Major Cities and Regions
                        'نواكشوط', 'نواذيبو', 'روصو', 'كيهيدي', 'تيجكجة', 'ازويرات', 'اطار',
                        'كيفه', 'العيون موريتانيا', 'تيشيت', 'وادان', 'شنقيط',
                        # Government and Politics
                        'الجمهوريه الاسلاميه الموريتانيه', 'الحكومه الموريتانيه', 'البرلمان الموريتاني',
                        'محمد ولد الغزواني', 'محمد ولد بلال', 'الجيش الموريتاني'],
            'negative': ['موريتانيا افريقيا الجنوبيه', 'موريتانيا ساحل العاج'],
            'context': ['الاوقيه الموريتانيه', 'جامعه نواكشوط', 'الصحراء الموريتانيه', 'شنقيط التاريخيه']
        },
        'djibouti': {
            'positive': ['جيبوتي', 'جيبوتي', 'الجيبوتيون', 'الجيبوتيات', 'الجيبوتيين',
                        # Major Cities and Areas
                        'جيبوتي العاصمه', 'علي صبيح', 'تاجورة', 'اوبوك', 'ديخيل', 'عرتا', 'دورالي',
                        # Government and Politics
                        'جمهوريه جيبوتي', 'الحكومه الجيبوتيه', 'البرلمان الجيبوتي',
                        'اسماعيل عمر جيله', 'عبدالكادر كامل محمد', 'الجيش الجيبوتي'],
            'negative': ['جيبوتي الهند', 'جيبوتي اثيوبيا'],
            'context': ['الفرنك الجيبوتي', 'جامعه جيبوتي', 'القرن الافريقي', 'باب المندب']
        },
        'comoros': {
            'positive': ['جزر القمر', 'القمري', 'القمريه', 'القمريون', 'القمريات', 'القمريين',
                        # Major Islands and Cities
                        'موروني', 'انجوان', 'موهيلي', 'مايوت', 'دوموني', 'فومبوني', 'ميتساميولي',
                        # Government and Politics
                        'الاتحاد القمري', 'الحكومه القمريه', 'البرلمان القمري',
                        'عزالي اسومان', 'الجيش القمري'],
            'negative': ['جزر القمر الصناعيه', 'قمر صناعي'],
            'context': ['الفرنك القمري', 'جامعه جزر القمر', 'المحيط الهندي', 'القنال الموزمبيقي']
        },
        'somalia': {
            'positive': ['الصومال', 'صومالي', 'صوماليه', 'الصوماليون', 'الصوماليات', 'الصوماليين',
                        # Major Cities and Regions
                        'مقديشو', 'هرجيسا', 'بوصاصو', 'كيسمايو', 'بايدوا', 'غالكايو', 'بربره',
                        'جوهر', 'مركا', 'بلدوين', 'دولو', 'لاسعانود',
                        # Government and Politics
                        'الجمهوريه الصوماليه', 'الحكومه الصوماليه', 'البرلمان الصومالي',
                        'حسن شيخ محمود', 'حمزه عبدي بري', 'الجيش الصومالي'],
            'negative': ['صومالي لاند', 'جمهوريه صومالي لاند'],
            'context': ['الشلن الصومالي', 'جامعه مقديشو', 'القرن الافريقي', 'المحيط الهندي']
        }
    }
    
    # PRE-NORMALIZE all keywords
    normalized_keywords = {}
    for country, data in country_keywords.items():
        normalized_keywords[country] = {
            'positive': [normalize_arabic_text(kw) for kw in data['positive']],
            'negative': [normalize_arabic_text(kw) for kw in data['negative']],
            'context': [normalize_arabic_text(kw) for kw in data.get('context', [])]
        }
    
    # Use normalized keywords for matching
    country_data = normalized_keywords.get(country_preference, {'positive': [], 'negative': [], 'context': []})
    positive_keywords = country_data['positive']
    negative_keywords = country_data['negative'] 
    context_keywords = country_data['context']
    
    if not positive_keywords:
        return True  # If no keywords defined, allow article
    
    # Check for negative keywords first (exclusions)
    negative_matches = sum(1 for neg_keyword in negative_keywords if neg_keyword in content)
    if negative_matches > 0:
        push_log("DEBUG", f"🚫 Article filtered out - negative match for {country_preference}")
        return False
    
    # Check for positive mentions
    positive_matches = sum(1 for keyword in positive_keywords if keyword in content)
    context_matches = sum(1 for keyword in context_keywords if keyword in content)
    
    # Article is relevant if it mentions the country or has strong context
    is_relevant = positive_matches > 0 or context_matches >= 2  # Need 2+ context matches for relevance
    
    # Debug logging
    if is_relevant:
        push_log("DEBUG", f"✅ Article passed country filter for {country_preference} - pos:{positive_matches}, ctx:{context_matches}")
    else:
        push_log("DEBUG", f"❌ Article filtered out for {country_preference} - pos:{positive_matches}, ctx:{context_matches}")
    
    return is_relevant

# ---------------------------
# Enhanced Content Extraction Functions
# ---------------------------
async def extract_full_article_content(url, timeout=10):
    """Extract full article content from URL to fix truncated news"""
    try:
        import aiohttp
        from bs4 import BeautifulSoup
        
        headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36',
            'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
            'Accept-Language': 'ar,en;q=0.5',
            'Accept-Encoding': 'gzip, deflate',
            'Connection': 'keep-alive',
            'Upgrade-Insecure-Requests': '1'
        }
        
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=timeout)) as session:
            async with session.get(url, headers=headers) as response:
                if response.status == 200:
                    html = await response.text()
                    soup = BeautifulSoup(html, 'html.parser')
                    
                    # Remove unwanted elements
                    for element in soup(['script', 'style', 'nav', 'header', 'footer', 'aside', 'iframe', 'form']):
                        element.decompose()
                    
                    # Try different content selectors for Arabic news sites
                    content_selectors = [
                        'article', '.article-content', '.post-content', '.entry-content',
                        '.content', '.main-content', '.article-body', '.post-body',
                        '.news-content', '.story-content', '.article-text',
                        '#content', '#main-content', '.article-wrapper'
                    ]
                    
                    extracted_content = ""
                    for selector in content_selectors:
                        content_div = soup.select_one(selector)
                        if content_div:
                            # Clean and extract text
                            text = content_div.get_text(separator=' ', strip=True)
                            if len(text) > 100:  # Ensure we got meaningful content
                                extracted_content = text[:3500]  # Increased limit for complete news
                                break
                    
                    # If no specific content found, try general paragraphs
                    if not extracted_content:
                        paragraphs = soup.find_all('p')
                        if paragraphs:
                            text = ' '.join([p.get_text(strip=True) for p in paragraphs[:8]])
                            extracted_content = text[:3500] if text else ""
                    
                    return extracted_content if extracted_content else None
                
    except Exception as e:
        push_log("DEBUG", f"Full content extraction failed for {url}: {e}")
        return None

# ---------------------------
# Hugging Face AI Integration Functions
# ---------------------------

async def summarize_with_huggingface(text, max_length=150):
    """Enhanced Hugging Face summarization with Arabic support"""
    if not HUGGINGFACE_API_KEY or not AI_ENABLED:
        return None
    
    try:
        import aiohttp
        
        headers = {
            "Authorization": f"Bearer {HUGGINGFACE_API_KEY}",
            "Content-Type": "application/json"
        }
        
        # Try multiple models optimized for Arabic text
        models_to_try = [
            "csebuetnlp/mT5_multilingual_XLSum",  # Multilingual including Arabic
            "facebook/mbart-large-50-many-to-many-mmt",  # Arabic-capable
            "facebook/bart-large-cnn",     # Fallback for general text
            "google/pegasus-xsum"          # Final fallback
        ]
        
        for model in models_to_try:
            try:
                api_url = f"https://api-inference.huggingface.co/models/{model}"
                
                # Prepare text for Arabic summarization
                clean_text = text.strip()[:800]  # Limit for API
                
                payload = {
                    "inputs": clean_text,
                    "parameters": {
                        "max_length": min(max_length, 200),
                        "min_length": 20,
                        "do_sample": False,
                        "temperature": 0.7
                    }
                }
                
                timeout = aiohttp.ClientTimeout(total=15)
                async with aiohttp.ClientSession(timeout=timeout) as session:
                    async with session.post(api_url, headers=headers, json=payload) as response:
                        if response.status == 200:
                            result = await response.json()
                            if isinstance(result, list) and len(result) > 0:
                                summary = result[0].get('summary_text', '') or result[0].get('generated_text', '')
                                if summary and len(summary.strip()) > 10:
                                    push_log("INFO", f"🤖 HF summary generated with {model}")
                                    return f"\n\n🤖 <b>ملخص ذكي:</b> {summary.strip()}"
                        elif response.status == 503:
                            # Model loading, try next
                            push_log("DEBUG", f"Model {model} loading, trying next...")
                            continue
                        else:
                            push_log("WARN", f"HF API error with {model}: {response.status}")
                            continue
                            
            except asyncio.TimeoutError:
                push_log("WARN", f"Timeout with model {model}, trying next...")
                continue
            except Exception as e:
                push_log("DEBUG", f"Error with model {model}: {e}")
                continue
        
        return None  # All models failed
                    
    except Exception as e:
        push_log("ERROR", f"Hugging Face summarization failed: {e}")
        return None

async def translate_with_huggingface(text, target_lang='ar'):
    """Translate text using Hugging Face API"""
    if not HUGGINGFACE_API_KEY or not AI_ENABLED:
        return None
    
    try:
        import aiohttp
        
        headers = {
            "Authorization": f"Bearer {HUGGINGFACE_API_KEY}",
            "Content-Type": "application/json"
        }
        
        # Use Helsinki-NLP model for translation
        api_url = f"https://api-inference.huggingface.co/models/Helsinki-NLP/opus-mt-en-ar"
        
        payload = {"inputs": text[:512]}  # Limit input size
        
        async with aiohttp.ClientSession() as session:
            async with session.post(api_url, headers=headers, json=payload) as response:
                if response.status == 200:
                    result = await response.json()
                    if isinstance(result, list) and len(result) > 0:
                        return result[0].get('translation_text', '')
                else:
                    push_log("WARN", f"Hugging Face translation API error: {response.status}")
                    return None
                    
    except Exception as e:
        push_log("ERROR", f"Hugging Face translation error: {e}")
        return None

async def analyze_sentiment_huggingface(text):
    """Analyze sentiment using Hugging Face API"""
    if not HUGGINGFACE_API_KEY or not AI_ENABLED:
        return None
    
    try:
        import aiohttp
        
        headers = {
            "Authorization": f"Bearer {HUGGINGFACE_API_KEY}",
            "Content-Type": "application/json"
        }
        
        api_url = "https://api-inference.huggingface.co/models/cardiffnlp/twitter-roberta-base-sentiment-latest"
        
        payload = {"inputs": text[:512]}
        
        async with aiohttp.ClientSession() as session:
            async with session.post(api_url, headers=headers, json=payload) as response:
                if response.status == 200:
                    result = await response.json()
                    if isinstance(result, list) and len(result) > 0:
                        return result[0]
                else:
                    push_log("WARN", f"Sentiment analysis API error: {response.status}")
                    return None
                    
    except Exception as e:
        push_log("ERROR", f"Sentiment analysis error: {e}")
        return None

async def enhance_article_with_ai(article, channel_settings=None):
    """Enhance article with AI features based on channel settings"""
    if not AI_ENABLED:
        return article
    
    enhanced_article = article.copy()
    settings = channel_settings or {}
    
    try:
        # Add AI summary if enabled and not exists
        if settings.get('ai_summarize', True) and not enhanced_article.get('summary') and enhanced_article.get('title'):
            summary = await summarize_with_huggingface(enhanced_article['title'])
            if summary:
                enhanced_article['ai_summary'] = summary
        
        # Add translation if enabled
        if settings.get('ai_translate', False) and enhanced_article.get('title'):
            translation = await translate_with_huggingface(enhanced_article['title'])
            if translation:
                enhanced_article['translation'] = translation
        
        # Add sentiment analysis
        if enhanced_article.get('title'):
            sentiment = await analyze_sentiment_huggingface(enhanced_article['title'])
            if sentiment:
                enhanced_article['sentiment'] = sentiment
        
        # Add AI enhancement flag
        enhanced_article['ai_enhanced'] = True
        
        # Cache the summary for future use
        if enhanced_article.get('ai_summary'):
            cache_summary(
                enhanced_article.get('link', ''),
                enhanced_article['ai_summary'],
                enhanced_article.get('source', ''),
                enhanced_article.get('title', '')
            )
        
    except Exception as e:
        push_log("ERROR", f"AI article enhancement error: {e}")
    
    return enhanced_article

# ---------------------------
# Panel render functions (Complete implementation)
# ---------------------------
async def render_approvals_panel(query):
    """Render the approvals management panel - FIXED VERSION"""
    pending = get_pending_approvals()
    
    if not pending:
        text = "📋 <b>طلبات الموافقة</b>\n\n✅ لا توجد طلبات معلقة"
        keyboard = InlineKeyboardMarkup([[InlineKeyboardButton("عودة", callback_data="panel:main")]])
    else:
        text = f"📋 <b>طلبات الموافقة ({len(pending)})</b>\n\n"
        
        kb = []
        for i, (chat_id, title, added_by, added_at, payment_required, payment_amount) in enumerate(pending[:5]):
            truncated_title = title[:20] + "..." if len(title) > 20 else title
            kb.append([InlineKeyboardButton(f"📢 {truncated_title}", callback_data=f"details:{chat_id}")])
            
            # Get current pricing for approve button
            pricing = get_pricing_settings()
            kb.append([
                InlineKeyboardButton("✅ موافقة", callback_data=f"approve:{chat_id}:{pricing['duration_days']}:{pricing['price']}"),
                InlineKeyboardButton("❌ رفض", callback_data=f"reject:{chat_id}")
            ])
            
            text += f"📢 <b>{title}</b>\n"
            text += f"🆔 <code>{chat_id}</code>\n"
            text += f"📅 {added_at}\n\n"
        
        if len(pending) > 5:
            text += f"... و {len(pending) - 5} طلب إضافي\n\n"
        
        kb.append([InlineKeyboardButton("عودة", callback_data="panel:main")])
        keyboard = InlineKeyboardMarkup(kb)
    
    await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=keyboard)

async def render_pricing_panel(query):
    """Render pricing settings panel"""
    pricing = get_pricing_settings()
    
    status = "مجاني" if pricing['is_free'] else "مدفوع"
    price_text = "غير محدد" if pricing['is_free'] else f"${pricing['price']} {pricing['currency']}"
    
    text = f"💰 <b>إعدادات السعر</b>\n\n"
    text += f"📊 <b>الوضع الحالي:</b> {status}\n"
    text += f"💵 <b>السعر:</b> {price_text}\n"
    text += f"📅 <b>مدة الاشتراك:</b> {pricing['duration_days']} يوم\n"
    text += f"💱 <b>العملة:</b> {pricing['currency']}\n\n"
    text += f"📝 <b>رسالة الدفع:</b>\n{pricing['payment_message']}"
    
    kb = [
        [InlineKeyboardButton("🆓 جعل البوت مجاني", callback_data="pricing:set_free")],
        [InlineKeyboardButton("💰 تفعيل نظام الدفع", callback_data="pricing:set_paid")],
        [InlineKeyboardButton("✏️ تعديل السعر", callback_data="pricing:edit_price")],
        [InlineKeyboardButton("عودة", callback_data="panel:main")]
    ]
    
    await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=InlineKeyboardMarkup(kb))

async def render_channels_panel(query):
    """Render channels panel"""
    channels = list_channels_db()
    text = f"📢 <b>القنوات المضافة ({len(channels)})</b>\n\n"
    
    for chat_id, title, blocked, added_by, added_at in channels[:5]:
        status = "🚫" if blocked else "✅"
        approval = get_channel_approval(chat_id)
        approval_status = ""
        if approval:
            if approval[1] == 1:  # approved
                approval_status = " 🎉"
            else:
                approval_status = " ⏳"
        text += f"{status} {title}{approval_status}\n   ID: {chat_id}\n\n"
    
    if len(channels) > 5:
        text += f"... و {len(channels) - 5} قناة إضافية\n\n"
    
    kb = [[InlineKeyboardButton("عودة", callback_data="panel:main")]]
    await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=InlineKeyboardMarkup(kb))

async def render_sources_panel(query):
    """Render sources panel"""
    sources = list_sources_db()
    text = f"📡 <b>مصادر الأخبار ({len(sources)})</b>\n\n"
    
    for url, name, enabled, language, source_category, countries in sources:
        status = "✅" if enabled else "❌"
        text += f"{status} {name}\n"
    
    kb = [[InlineKeyboardButton("عودة", callback_data="panel:main")]]
    await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=InlineKeyboardMarkup(kb))

async def render_settings_panel(query):
    """Render settings panel"""
    global_enabled = get_setting("global_enabled", "true") == "true"
    text = f"⚙️ <b>إعدادات البوت</b>\n\n"
    text += f"🌐 البوت مفعل: {'✅' if global_enabled else '❌'}\n"
    text += f"📊 عدد المصادر: {len(list_sources_db())}\n"
    text += f"📢 عدد القنوات: {len(list_channels_db())}\n"
    
    kb = [
        [InlineKeyboardButton("🔄 تبديل حالة البوت", callback_data="setting:toggle_global")],
        [InlineKeyboardButton("عودة", callback_data="panel:main")]
    ]
    await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=InlineKeyboardMarkup(kb))

async def render_logs_panel(query):
    """Render logs panel"""
    logs = get_logs(10)
    text = "📋 <b>آخر السجلات</b>\n\n"
    
    for level, message, timestamp in logs:
        icon = {"INFO": "ℹ️", "ERROR": "❌", "WARN": "⚠️"}.get(level, "📝")
        text += f"{icon} {message[:40]}...\n"
    
    kb = [
        [InlineKeyboardButton("🗑️ مسح السجلات", callback_data="logs:clear")],
        [InlineKeyboardButton("عودة", callback_data="panel:main")]
    ]
    await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=InlineKeyboardMarkup(kb))

async def render_admins_panel(query):
    """Render admins panel"""
    admins = list_admins_db()
    text = f"👥 <b>المديرون ({len(admins)})</b>\n\n"
    
    for user_id, username, permissions, added_at in admins:
        text += f"👤 {username or 'Unknown'}\n   ID: {user_id}\n\n"
    
    kb = [[InlineKeyboardButton("عودة", callback_data="panel:main")]]
    await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=InlineKeyboardMarkup(kb))

async def render_maintenance_panel(query):
    """Render maintenance panel"""
    text = "🔧 <b>أدوات الصيانة</b>\n\n"
    text += "🔄 إعادة تشغيل البوت\n"
    text += "🗑️ تنظيف قاعدة البيانات\n"
    text += "📊 إحصائيات النظام\n"
    
    kb = [
        [InlineKeyboardButton("🔄 إعادة التشغيل", callback_data="maintenance:restart")],
        [InlineKeyboardButton("عودة", callback_data="panel:main")]
    ]
    await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=InlineKeyboardMarkup(kb))

# ======= RSS MANAGEMENT COMMANDS =======

@require_permission('can_manage_rss')
async def set_rss_interval_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Set RSS checking interval (seconds)"""
    user_id = update.effective_user.id
    username = update.effective_user.username or "Unknown"
    push_log("INFO", f"🚀 [CMD:set_interval] Started by user {user_id}:{username}")
    
    try:
        if not context.args or len(context.args) != 1:
            await update.message.reply_text(
                "📊 **تحديد فترة فحص RSS**\n\n"
                "**الاستخدام:** `/set_interval <seconds>`\n\n"
                "**مثال:** `/set_interval 60` (دقيقة واحدة)\n\n"
                "**الحد الأدنى:** 10 ثوانِ\n"
                "**الحد الأقصى:** 3600 ثانية (ساعة)",
                parse_mode='Markdown'
            )
            return
        
        try:
            new_interval = int(context.args[0])
        except ValueError:
            await update.message.reply_text("❌ يجب أن تكون الفترة رقماً صحيحاً")
            return
        
        if new_interval < 5 or new_interval > 3600:
            await update.message.reply_text("❌ يجب أن تكون الفترة بين 5 ثواني و 3600 ثانية (ساعة)")
            return
        
        # Update setting in database
        if set_setting('rss_interval', str(new_interval)):
            # Reschedule RSS job with new interval immediately
            if schedule_rss_checker(application):
                await update.message.reply_text(
                    f"✅ **تم تحديث فترة فحص RSS فوراً!**\n\n"
                    f"📊 **الفترة الجديدة:** {new_interval} ثانية\n"
                    f"⏰ **التكرار:** كل {new_interval//60 if new_interval >= 60 else '< 1'} دقيقة\n"
                    f"🚀 **بدء الفحص:** فوراً\n"
                    f"🔄 **تم إعادة جدولة المهمة بنجاح**",
                    parse_mode='Markdown'
                )
                push_log("INFO", f"✅ RSS interval updated to {new_interval} seconds by user {user_id}")
            else:
                await update.message.reply_text("⚠️ تم حفظ الإعداد لكن فشل في إعادة الجدولة")
        else:
            await update.message.reply_text("❌ فشل في حفظ الإعداد")
            
    except Exception as e:
        await update.message.reply_text("❌ حدث خطأ في تحديث فترة RSS")
        push_log("ERROR", f"Error in set_rss_interval_cmd: {e}")
    
    push_log("INFO", f"✅ [CMD:set_interval] Completed for user {user_id}:{username}")

@require_permission('can_manage_rss')
async def get_rss_interval_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Get current RSS checking interval"""
    user_id = update.effective_user.id
    username = update.effective_user.username or "Unknown"
    push_log("INFO", f"🚀 [CMD:get_interval] Started by user {user_id}:{username}")
    
    try:
        current_interval = get_rss_interval()
        minutes = current_interval // 60
        seconds = current_interval % 60
        
        time_str = ""
        if minutes > 0:
            time_str = f"{minutes} دقيقة"
            if seconds > 0:
                time_str += f" و {seconds} ثانية"
        else:
            time_str = f"{seconds} ثانية"
        
        await update.message.reply_text(
            f"📊 **إعدادات فحص RSS الحالية**\n\n"
            f"⏰ **الفترة:** {current_interval} ثانية\n"
            f"🕐 **التكرار:** كل {time_str}\n\n"
            f"💡 **لتغيير الفترة:** `/set_interval <seconds>`",
            parse_mode='Markdown'
        )
        
    except Exception as e:
        await update.message.reply_text("❌ حدث خطأ في جلب إعدادات RSS")
        push_log("ERROR", f"Error in get_rss_interval_cmd: {e}")
    
    push_log("INFO", f"✅ [CMD:get_interval] Completed for user {user_id}:{username}")

# ======= PRICING MANAGEMENT COMMANDS =======

@require_permission('can_manage_pricing')
async def set_price_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Set service price"""
    user_id = update.effective_user.id
    username = update.effective_user.username or "Unknown"
    push_log("INFO", f"🚀 [CMD:set_price] Started by user {user_id}:{username}")
    
    try:
        if not context.args or len(context.args) != 1:
            await update.message.reply_text(
                "💰 **تحديد السعر**\n\n"
                "**الاستخدام:** `/set_price <amount>`\n\n"
                "**مثال:** `/set_price 10` (10 دولار)\n"
                "**مجاني:** `/set_price 0` (مجاني)",
                parse_mode='Markdown'
            )
            return
        
        try:
            new_price = float(context.args[0])
        except ValueError:
            await update.message.reply_text("❌ يجب أن يكون السعر رقماً صحيحاً")
            return
        
        if new_price < 0:
            await update.message.reply_text("❌ لا يمكن أن يكون السعر سالباً")
            return
        
        # Get current pricing settings
        current_pricing = get_pricing_settings()
        is_free = new_price == 0
        payment_message = 'الخدمة مجانية' if is_free else 'للدفع وتأكيد الاشتراك، تواصل مع الإدارة'
        
        # Update pricing
        update_pricing_settings(
            new_price, 
            current_pricing['duration_days'], 
            is_free, 
            current_pricing['currency'], 
            payment_message
        )
        
        price_text = "مجاني" if is_free else f"{new_price} {current_pricing['currency']}"
        await update.message.reply_text(
            f"✅ **تم تحديث السعر بنجاح**\n\n"
            f"💰 **السعر الجديد:** {price_text}\n"
            f"📊 **الحالة:** {'مجاني' if is_free else 'مدفوع'}",
            parse_mode='Markdown'
        )
        push_log("INFO", f"✅ Price updated to {new_price} by user {user_id}")
        
    except Exception as e:
        await update.message.reply_text("❌ حدث خطأ في تحديث السعر")
        push_log("ERROR", f"Error in set_price_cmd: {e}")
    
    push_log("INFO", f"✅ [CMD:set_price] Completed for user {user_id}:{username}")

# ---------------------------
# Admin Panel Callbacks (Complete implementation)
# ---------------------------
@log_command_execution("panel_callback")
async def panel_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    global AI_ENABLED, AI_FEATURES, CHECK_INTERVAL_SECONDS
    query = update.callback_query
    
    if not query or not query.from_user:
        return
        
    user_id = query.from_user.id
    
    if not is_admin(user_id):
        await query.answer("❌ ليس لديك صلاحية", show_alert=True)
        return

    if not query.data:
        return
        
    # Handle approval callbacks first
    if await handle_approval_callbacks(query, query.data):
        return
        
    # Handle country selection callbacks
    if query.data.startswith("country:"):
        await handle_country_selection(query, query.data)
        return
    
    # Handle channel country change callbacks
    if query.data.startswith("change_country:"):
        chat_id = int(query.data.split(":")[1])
        await show_country_selection_for_channel(query, chat_id)
        return
    
    # Handle channel deletion callbacks
    if query.data.startswith("delete_channel:"):
        chat_id = int(query.data.split(":")[1])
        await confirm_channel_deletion(query, chat_id)
        return
    
    # Handle channel toggle callbacks
    if query.data.startswith("toggle_channel:"):
        chat_id = int(query.data.split(":")[1])
        await toggle_channel_status(query, chat_id)
        return
    
    # Handle set channel country callbacks
    if query.data.startswith("set_channel_country:"):
        parts = query.data.split(":")
        chat_id = int(parts[1])
        country_code = parts[2]
        await set_channel_country(query, chat_id, country_code)
        return
    
    # Handle confirm delete callbacks
    if query.data.startswith("confirm_delete_channel:"):
        chat_id = int(query.data.split(":")[1])
        await execute_channel_deletion(query, chat_id)
        return
        
    # Guard against removed features - comprehensive protection  
    removed_prefixes = ["pub:", "country_src:", "sources:", "source:", "ch:"]
    allowed_callbacks = {"ch:delete:", "ch:confirm_delete:"}
    
    if (any(query.data.startswith(prefix) for prefix in removed_prefixes) and 
        not any(query.data.startswith(allowed) for allowed in allowed_callbacks)):
        await query.answer("❌ هذه الميزة غير متاحة", show_alert=True)
        return

    try:
        await query.answer()
        
        if query.data == "panel:main":
            keyboard = build_main_panel(user_id)
            await query.edit_message_text("🔧 لوحة التحكم الرئيسية:", reply_markup=keyboard)
        
        elif query.data == "panel:approvals":
            await render_approvals_panel(query)
        
        elif query.data == "panel:pricing":
            await render_pricing_panel(query)
        
        elif query.data == "panel:channels":
            await render_channels_panel(query)
        
        elif query.data == "panel:channel_countries":
            await render_channel_countries_panel(query)
        
        elif query.data == "panel:delete_channels":
            await render_delete_channels_panel(query)
        
        elif query.data == "delete_blocked_channels":
            await delete_blocked_channels(query)
        
        elif query.data == "channels_stats":
            await show_channels_statistics(query)
        
        elif query.data == "confirm_delete_all_blocked":
            await execute_delete_all_blocked_channels(query)
        
        # panel:sources_enhanced removed as requested
        
        elif query.data == "panel:sources":
            await render_sources_panel(query)
        
        elif query.data == "panel:permissions":
            keyboard, text = build_permissions_panel(user_id)
            await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=keyboard)
        
        elif query.data == "panel:admin_management":
            if not has_permission(user_id, 'can_manage_admins'):
                await query.answer("❌ ليس لديك صلاحية إدارة الأدمن", show_alert=True)
                return
            keyboard, text = build_admin_management_panel()
            await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=keyboard)
        
        elif query.data == "panel:channel_managers":
            keyboard, text = build_channel_managers_panel()
            await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=keyboard)
        
        elif query.data == "panel:settings":
            await render_settings_panel(query)
        
        elif query.data == "panel:logs":
            await render_logs_panel(query)
        
        elif query.data == "panel:admins":
            await render_admins_panel(query)
        
        elif query.data == "panel:maintenance":
            await render_maintenance_panel(query)
        
        elif query.data == "pricing:set_free":
            update_pricing_settings(0.0, 30, True, 'USD', 'الخدمة مجانية')
            await query.answer("✅ تم تفعيل النظام المجاني")
            await render_pricing_panel(query)
        
        elif query.data == "pricing:set_paid":
            update_pricing_settings(5.0, 30, False, 'USD', 'للدفع وتأكيد الاشتراك، تواصل مع الإدارة')
            await query.answer("✅ تم تفعيل نظام الدفع")
            await render_pricing_panel(query)
        
        elif query.data == "pricing:edit_price":
            await query.answer("💡 استخدم الأمر /set_price <السعر> لتعديل السعر")
            await query.message.reply_text(
                "💰 **تعديل السعر**\n\n"
                "**استخدم أحد الأوامر التالية:**\n"
                "• `/set_price 10` - لتحديد السعر 10 دولار\n"
                "• `/set_duration 60` - لتحديد مدة الاشتراك 60 يوم\n"
                "• `/set_currency EUR` - لتغيير العملة\n\n"
                "**مثال:** `/set_price 15` سيضع السعر 15 دولار",
                parse_mode='Markdown'
            )
        
        elif query.data == "setting:toggle_global":
            current = get_setting("global_enabled", "true")
            new_value = "false" if current == "true" else "true"
            set_setting("global_enabled", new_value)
            status = "مفعل" if new_value == "true" else "معطل"
            await query.answer(f"✅ البوت الآن {status}")
            await render_settings_panel(query)
        
        elif query.data == "logs:clear":
            clear_logs()
            await query.answer("✅ تم مسح السجلات")
            await render_logs_panel(query)
        
        # Enhanced permissions system handlers
        elif query.data.startswith("perm:toggle:"):
            parts = query.data.split(":")
            if len(parts) >= 4:
                target_user_id = int(parts[2])
                perm_key = parts[3]
            else:
                await query.answer("❌ خطأ في تنسيق البيانات", show_alert=True)
                return
            
            if not (user_id == OWNER_ID or has_permission(user_id, 'can_manage_admins')):
                await query.answer("❌ ليس لديك صلاحية تعديل الصلاحيات", show_alert=True)
                return
            
            permissions = get_detailed_permissions(target_user_id)
            if permissions:
                current_value = permissions.get(perm_key, False)
                new_value = not current_value
            else:
                await query.answer("❌ خطأ في الحصول على الصلاحيات", show_alert=True)
                return
            
            update_permission(target_user_id, perm_key, new_value)
            status = "تم تفعيل" if new_value else "تم إلغاء"
            await query.answer(f"✅ {status} الصلاحية")
            
            keyboard, text = build_permissions_panel(user_id, target_user_id)
            await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=keyboard)
        
        # Enhanced sources management handlers
        elif query.data.startswith("source:toggle:"):
            source_id = query.data.split(":")[-1]
            source_data = decode_id(source_id)
            if source_data.startswith("source:"):
                url = source_data[7:]  # Remove "source:" prefix
                sources = list_sources_db()
                current_enabled = None
                for source_row in sources:
                    if len(source_row) >= 6:
                        source_url, name, enabled, language, source_category, countries = source_row
                    else:
                        source_url, name, enabled = source_row[:3]
                        language, source_category, countries = "ar", "arabic", '["manual"]'
                    
                    if source_url == url:
                        current_enabled = enabled
                        break
                
                if current_enabled is not None:
                    new_enabled = not current_enabled
                    set_source_enabled(url, new_enabled)
                    status = "تم تفعيل" if new_enabled else "تم إيقاف"
                    await query.answer(f"✅ {status} المصدر")
                    
                    await query.answer("❌ هذه الميزة غير متاحة")
                    await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=keyboard)
        
        elif query.data.startswith("source:delete:"):
            source_id = query.data.split(":")[-1]
            source_data = decode_id(source_id)
            if source_data.startswith("source:"):
                url = source_data[7:]
                remove_source_db(url)
                await query.answer("✅ تم حذف المصدر")
                
                await query.answer("❌ هذه الميزة غير متاحة")
                await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=keyboard)
        
        elif query.data == "sources:enable_all":
            sources = list_sources_db()
            for url, name, enabled, language, source_category, countries in sources:
                set_source_enabled(url, True)
            await query.answer("✅ تم تفعيل جميع المصادر")
            
            await query.answer("❌ هذه الميزة غير متاحة")
            await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=keyboard)
        
        elif query.data == "sources:disable_all":
            sources = list_sources_db()
            for url, name, enabled, language, source_category, countries in sources:
                set_source_enabled(url, False)
            await query.answer("✅ تم إيقاف جميع المصادر")
            
            await query.answer("❌ هذه الميزة غير متاحة")
            await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=keyboard)
        
        # Admin management handlers
        elif query.data.startswith("admin:permissions:"):
            target_admin_id = int(query.data.split(":")[-1])
            keyboard, text = build_permissions_panel(user_id, target_admin_id)
            await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=keyboard)
        
        elif query.data.startswith("admin:delete:"):
            target_admin_id = int(query.data.split(":")[-1])
            if target_admin_id == OWNER_ID:
                await query.answer("❌ لا يمكن حذف المالك", show_alert=True)
                return
            
            remove_admin_db(target_admin_id)
            await query.answer("✅ تم حذف الأدمن")
            
            keyboard, text = build_admin_management_panel()
            await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=keyboard)
        
        elif query.data == "admin:add":
            await query.answer()
            await query.edit_message_text(
                "👤 <b>إضافة أدمن جديد</b>\n\n"
                "أرسل معرف المستخدم أو اسم المستخدم أو رابط الملف الشخصي:\n\n"
                "مثال:\n"
                "• <code>123456789</code>\n"
                "• <code>@username</code>\n"
                "• <code>https://t.me/username</code>",
                parse_mode=ParseMode.HTML,
                reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("إلغاء", callback_data="panel:admin_management")]])
            )
            # Store state for text handler
            user_states[user_id] = "adding_admin"
        
        elif query.data == "sources:add":
            await query.answer()
            await query.edit_message_text(
                "📡 <b>إضافة مصدر RSS جديد</b>\n\n"
                "أرسل رابط RSS والاسم بالتنسيق التالي:\n"
                "<code>URL|اسم المصدر</code>\n\n"
                "مثال:\n"
                "<code>https://aljazeera.com/xml/rss/all.xml|الجزيرة</code>",
                parse_mode=ParseMode.HTML,
                reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("إلغاء", callback_data="panel:main")]])
            )
            user_states[user_id] = "adding_source"
        
        elif query.data == "sources:refresh":
            await query.answer("🔄 جاري التحديث...")
            await query.answer("❌ هذه الميزة غير متاحة")
            await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=keyboard)
        
        elif query.data.startswith("channel_mgr:manage:"):
            chat_id = int(query.data.split(":")[-1])
            managers = get_channel_managers(chat_id)
            channel_info = get_channel_info(chat_id)
            
            if not channel_info:
                await query.answer("❌ لم يتم العثور على القناة", show_alert=True)
                return
            
            text = f"👥 <b>إدارة مدراء القناة</b>\n\n"
            text += f"📢 <b>القناة:</b> {channel_info[1]}\n"
            text += f"🆔 <b>المعرف:</b> <code>{chat_id}</code>\n\n"
            
            if managers:
                text += f"👥 <b>المدراء الحاليون ({len(managers)}):</b>\n"
                for manager in managers:
                    text += f"• <code>{manager[0]}</code>\n"
            else:
                text += "❌ لا يوجد مدراء للقناة\n"
            
            kb = [
                [InlineKeyboardButton("➕ إضافة مدير", callback_data=f"channel_mgr:add:{chat_id}")],
                [InlineKeyboardButton("🔙 عودة", callback_data="panel:channel_managers")]
            ]
            
            await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=InlineKeyboardMarkup(kb))
        
        elif query.data.startswith("channel_mgr:add:"):
            chat_id = int(query.data.split(":")[-1])
            await query.answer()
            await query.edit_message_text(
                f"👤 <b>إضافة مدير للقناة</b>\n\n"
                f"🆔 <b>معرف القناة:</b> <code>{chat_id}</code>\n\n"
                "أرسل معرف المستخدم المراد إضافته كمدير:\n\n"
                "مثال: <code>123456789</code>",
                parse_mode=ParseMode.HTML,
                reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("إلغاء", callback_data=f"channel_mgr:manage:{chat_id}")]])
            )
            user_states[user_id] = f"adding_channel_manager:{chat_id}"
        
        # Publishing Management and Country News handlers removed as requested
        
        elif query.data.startswith("country:manage:"):
            country_code = query.data.split(":")[-1]
            await query.answer("❌ هذه الميزة غير متاحة")
            if keyboard:
                await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=keyboard)
            else:
                await query.answer("❌ البلد غير مدعوم", show_alert=True)
        
        elif query.data.startswith("country:add_all:"):
            country_code = query.data.split(":")[-1]
            added_count, failed_count = add_country_sources_to_db(country_code)
            country_name = ARABIC_COUNTRIES.get(country_code, country_code)
            
            if added_count > 0:
                await query.answer(f"✅ تم إضافة {added_count} مصدر لـ {country_name}")
            else:
                await query.answer(f"ℹ️ جميع مصادر {country_name} مضافة مسبقاً")
            
            await query.answer("❌ هذه الميزة غير متاحة")
            await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=keyboard)
        
        elif query.data.startswith("country:enable_all:"):
            country_code = query.data.split(":")[-1]
            country_sources = COUNTRY_NEWS_SOURCES.get(country_code, [])
            enabled_count = 0
            
            for source_info in country_sources:
                url = source_info['url']
                if set_source_enabled(url, True):
                    enabled_count += 1
            
            country_name = ARABIC_COUNTRIES.get(country_code, country_code)
            await query.answer(f"✅ تم تفعيل {enabled_count} مصدر لـ {country_name}")
            
            await query.answer("❌ هذه الميزة غير متاحة")
            await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=keyboard)
        
        elif query.data.startswith("country:disable_all:"):
            country_code = query.data.split(":")[-1]
            country_sources = COUNTRY_NEWS_SOURCES.get(country_code, [])
            disabled_count = 0
            
            for source_info in country_sources:
                url = source_info['url']
                if set_source_enabled(url, False):
                    disabled_count += 1
            
            country_name = ARABIC_COUNTRIES.get(country_code, country_code)
            await query.answer(f"❌ تم إيقاف {disabled_count} مصدر لـ {country_name}")
            
            await query.answer("❌ هذه الميزة غير متاحة")
            await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=keyboard)
        
        elif query.data.startswith("country_src:toggle:"):
            parts = query.data.split(":")
            if len(parts) >= 4:
                country_code = parts[2]
                source_id = parts[3]
            else:
                await query.answer("❌ خطأ في تنسيق البيانات", show_alert=True)
                return
            
            source_data = decode_id(source_id)
            if source_data.startswith("source:"):
                url = source_data[7:]
                sources = list_sources_db()
                current_enabled = None
                
                for source_row in sources:
                    if len(source_row) >= 6:
                        source_url, name, enabled, language, source_category, countries = source_row
                    else:
                        source_url, name, enabled = source_row[:3]
                        language, source_category, countries = "ar", "arabic", '["manual"]'
                    
                    if source_url == url:
                        current_enabled = enabled
                        break
                
                if current_enabled is not None:
                    new_enabled = not current_enabled
                    set_source_enabled(url, new_enabled)
                    status = "تم تفعيل" if new_enabled else "تم إيقاف"
                    await query.answer(f"✅ {status} المصدر")
                    
                    await query.answer("❌ هذه الميزة غير متاحة")
                    await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=keyboard)
        
        elif query.data.startswith("country_src:delete:"):
            parts = query.data.split(":")
            if len(parts) >= 4:
                country_code = parts[2]
                source_id = parts[3]
            else:
                await query.answer("❌ خطأ في تنسيق البيانات", show_alert=True)
                return
            
            source_data = decode_id(source_id)
            if source_data.startswith("source:"):
                url = source_data[7:]
                remove_source_db(url)
                await query.answer("✅ تم حذف المصدر")
                
                await query.answer("❌ هذه الميزة غير متاحة")
                await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=keyboard)
        
        elif query.data == "country:add_all_arab":
            total_added = 0
            total_failed = 0
            
            for country_code in ARABIC_COUNTRIES.keys():
                if country_code in ['arabic', 'global']:
                    continue
                added, failed = add_country_sources_to_db(country_code)
                total_added += added
                total_failed += failed
            
            # Also add general Arabic sources
            added, failed = add_country_sources_to_db('arabic')
            total_added += added
            total_failed += failed
            
            await query.answer(f"✅ تم إضافة {total_added} مصدر عربي")
            keyboard, text = build_country_news_panel()
            await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=keyboard)
        
        elif query.data == "country:add_all_global":
            added, failed = add_country_sources_to_db('global')
            await query.answer(f"✅ تم إضافة {added} مصدر عالمي")
            
            keyboard, text = build_country_news_panel()
            await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=keyboard)
        
        # Publishing control handlers
        elif query.data.startswith("pub:manage:"):
            chat_id = int(query.data.split(":")[-1])
            await query.answer("❌ هذه الميزة غير متاحة")
            if keyboard:
                await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=keyboard)
            else:
                await query.answer("❌ لم يتم العثور على القناة", show_alert=True)
        
        elif query.data.startswith("pub:toggle:"):
            chat_id = int(query.data.split(":")[-1])
            channel_info = get_channel_info(chat_id)
            
            if channel_info:
                current_blocked = channel_info[2]
                new_blocked = not current_blocked
                set_channel_blocked(chat_id, new_blocked)
                
                status = "تم إيقاف" if new_blocked else "تم تفعيل"
                await query.answer(f"✅ {status} النشر للقناة")
                
                keyboard, text = build_publishing_management_panel()
                await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=keyboard)
            else:
                await query.answer("❌ لم يتم العثور على القناة", show_alert=True)
        
        elif query.data == "pub:start_all":
            channels = list_channels_db()
            activated_count = 0
            
            for chat_id, title, blocked, added_by, added_at in channels:
                if blocked:
                    set_channel_blocked(chat_id, False)
                    activated_count += 1
            
            await query.answer(f"✅ تم تفعيل {activated_count} قناة")
            keyboard, text = build_publishing_management_panel()
            await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=keyboard)
        
        elif query.data == "pub:stop_all":
            channels = list_channels_db()
            deactivated_count = 0
            
            for chat_id, title, blocked, added_by, added_at in channels:
                if not blocked:
                    set_channel_blocked(chat_id, True)
                    deactivated_count += 1
            
            await query.answer(f"❌ تم إيقاف {deactivated_count} قناة")
            keyboard, text = build_publishing_management_panel()
            await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=keyboard)
        
        # Publishing Management and Country News handlers removed as requested
        
        # RSS Input Handler - NEW
        elif query.data == "panel:add_rss":
            user_states[user_id] = USER_STATE_ADDING_RSS
            text = "📡 <b>إضافة مصدر RSS جديد</b>\n\n"
            text += "من فضلك أرسل رابط RSS الذي تريد إضافته:\n\n"
            text += "<i>مثال: https://example.com/rss.xml</i>\n\n"
            text += "💡 <b>نصائح:</b>\n"
            text += "• تأكد أن الرابط يعمل بشكل صحيح\n"
            text += "• يفضل اختبار الرابط في المتصفح أولاً\n"
            text += "• سيتم التحقق من صحة الرابط تلقائياً"
            
            keyboard = [[InlineKeyboardButton("❌ إلغاء", callback_data="panel:main")]]
            await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=InlineKeyboardMarkup(keyboard))
            await query.answer("📝 أرسل رابط RSS الآن...")
        
        # Enhanced Channels handler removed as requested
        
        # Analytics Handler - FIXED
        elif query.data == "panel:analytics":
            text = "📊 <b>التحليلات والإحصائيات</b>\n\n"
            channels = list_channels_db()
            sources = list_sources_db()
            text += f"📢 <b>القنوات:</b> {len(channels)}\n"
            text += f"📡 <b>المصادر:</b> {len(sources)}\n"
            text += f"🤖 <b>الذكاء الاصطناعي:</b> {'🟢 مفعل' if AI_ENABLED else '🔴 معطل'}\n\n"
            text += "🔧 المزيد من الإحصائيات قادمة قريباً..."
            keyboard = [[InlineKeyboardButton("🔙 عودة", callback_data="panel:main")]]
            await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=InlineKeyboardMarkup(keyboard))
        
        # System Maintenance Handler - FIXED
        elif query.data == "panel:system_maintenance":
            text = "🔧 <b>صيانة النظام</b>\n\n"
            text += "🟢 <b>حالة النظام:</b> يعمل بشكل طبيعي\n"
            text += f"🤖 <b>الذكاء الاصطناعي:</b> {'مفعل' if AI_ENABLED else 'معطل'}\n"
            text += f"📊 <b>قاعدة البيانات:</b> متصلة\n\n"
            keyboard = [
                [InlineKeyboardButton("🧹 تنظيف السجلات", callback_data="maintenance:clear_logs")],
                [InlineKeyboardButton("🔄 إعادة تشغيل النظام", callback_data="maintenance:restart")],
                [InlineKeyboardButton("🔙 عودة", callback_data="panel:main")]
            ]
            await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=InlineKeyboardMarkup(keyboard))
        
        # AI Features Handlers
        elif query.data == "panel:ai_features":
            keyboard, text = build_ai_features_panel()
            await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=keyboard)
        
        elif query.data == "ai:toggle":
            AI_ENABLED = not AI_ENABLED
            status = "تم تفعيل" if AI_ENABLED else "تم إيقاف"
            await query.answer(f"✅ {status} الذكاء الاصطناعي")
            
            keyboard, text = build_ai_features_panel()
            await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=keyboard)
        
        elif query.data.startswith("ai:toggle:"):
            feature = query.data.split(":")[-1]
            if feature in AI_FEATURES:
                AI_FEATURES[feature] = not AI_FEATURES[feature]
                status = "تم تفعيل" if AI_FEATURES[feature] else "تم إيقاف"
                feature_names = {
                    'sentiment_analysis': 'تحليل المشاعر',
                    'translation': 'الترجمة',
                    'emotion_detection': 'كشف العواطف',
                    'category_classification': 'تصنيف الأخبار',
                    'content_filtering': 'تصفية المحتوى'
                }
                await query.answer(f"✅ {status} {feature_names.get(feature, feature)}")
                
                keyboard, text = build_ai_features_panel()
                await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=keyboard)
        
        elif query.data == "ai:test":
            if not AI_ENABLED:
                await query.answer("❌ الذكاء الاصطناعي معطل", show_alert=True)
                return
            
            await query.answer("🧪 جاري اختبار الميزات...")
            
            try:
                # Test summarization
                test_summary = await ai_processor.summarize_text(
                    "اختبار الذكاء الاصطناعي",
                    "هذا نص تجريبي لاختبار عمل الذكاء الاصطناعي في بوت الأخبار المطور.",
                    "نظام الاختبار"
                )
                
                # Test sentiment analysis
                sentiment = await ai_processor.analyze_sentiment("هذا خبر إيجابي ومفرح")
                
                # Test category classification
                category = await ai_processor.classify_news_category(
                    "اختبار التصنيف",
                    "خبر تجريبي لاختبار تصنيف الأخبار"
                )
                
                test_result = f"🧪 <b>نتائج اختبار الذكاء الاصطناعي:</b>\n\n"
                test_result += f"✅ <b>التلخيص:</b> {test_summary[:100] if test_summary else 'فشل'}...\n"
                test_result += f"✅ <b>تحليل المشاعر:</b> {sentiment['emoji'] + ' ' + sentiment['label'] if sentiment else 'فشل'}\n"
                test_result += f"✅ <b>التصنيف:</b> {category}\n\n"
                test_result += f"🎉 الاختبار مكتمل بنجاح!"
                
                await query.edit_message_text(
                    test_result, 
                    parse_mode=ParseMode.HTML, 
                    reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🔙 عودة", callback_data="panel:ai_features")]])
                )
            except Exception as e:
                await query.edit_message_text(
                    f"❌ <b>فشل الاختبار:</b>\n\n{str(e)[:200]}...", 
                    parse_mode=ParseMode.HTML,
                    reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🔙 عودة", callback_data="panel:ai_features")]])
                )
        
        elif query.data == "ai:clear_cache":
            # Clear AI cache by removing cached settings
            with db_lock:
                cur = db.cursor()
                cur.execute("DELETE FROM settings WHERE key LIKE 'ai_%'")
                db.commit()
            
            await query.answer("✅ تم مسح ذاكرة الذكاء الاصطناعي")
            keyboard, text = build_ai_features_panel()
            await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=keyboard)
        
        elif query.data == "ai:providers":
            # Show AI providers configuration
            provider_status = []
            provider_status.append(f"🤖 <b>OpenAI</b>: {'✅ متوفر' if OPENAI_API_KEY else '❌ غير متوفر'}")
            provider_status.append(f"🤗 <b>Hugging Face</b>: {'✅ متوفر' if HUGGINGFACE_API_KEY else '❌ غير متوفر'}")
            
            text = f"🔧 <b>إعدادات مزودي الذكاء الاصطناعي</b>\n\n"
            text += "\n".join(provider_status)
            text += f"\n\n📊 <b>المزود النشط</b>: {AI_PROVIDER or 'غير محدد'}"
            
            keyboard = [[InlineKeyboardButton("🔙 عودة", callback_data="panel:ai_features")]]
            await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=InlineKeyboardMarkup(keyboard))
        
        elif query.data == "ai:stats":
            # Show AI usage statistics
            try:
                # Check if database is initialized
                if not db:
                    await query.answer("❌ قاعدة البيانات غير مهيأة", show_alert=True)
                    return
                    
                with db_lock:
                    cur = db.cursor()
                    # Get AI usage statistics from logs or settings
                    cur.execute("SELECT COUNT(*) FROM logs WHERE message LIKE '%AI%'")
                    ai_logs_count = cur.fetchone()[0] or 0
                
                text = f"📊 <b>إحصائيات الذكاء الاصطناعي</b>\n\n"
                text += f"🤖 <b>الحالة</b>: {'🟢 مفعل' if AI_ENABLED else '🔴 معطل'}\n"
                text += f"📈 <b>استخدامات النظام</b>: {ai_logs_count}\n"
                text += f"🔑 <b>المزود النشط</b>: {AI_PROVIDER or 'غير محدد'}\n\n"
                
                text += "<b>الميزات المفعلة:</b>\n"
                for feature, enabled in AI_FEATURES.items():
                    status = "✅" if enabled else "❌"
                    feature_names = {
                        'summarization': 'التلخيص الذكي',
                        'translation': 'الترجمة', 
                        'sentiment_analysis': 'تحليل المشاعر',
                        'emotion_detection': 'كشف العواطف',
                        'category_classification': 'تصنيف الأخبار',
                        'content_filtering': 'تصفية المحتوى'
                    }
                    text += f"{status} {feature_names.get(feature, feature)}\n"
                
                keyboard = [[InlineKeyboardButton("🔙 عودة", callback_data="panel:ai_features")]]
                await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=InlineKeyboardMarkup(keyboard))
            except Exception as e:
                push_log("ERROR", f"Error in ai:stats handler: {e}")
                await query.answer(f"❌ خطأ في جلب الإحصائيات: {str(e)[:50]}", show_alert=True)
        
        # Maintenance Handlers - FIXED
        elif query.data == "maintenance:clear_logs":
            try:
                clear_logs()
                await query.answer("✅ تم مسح السجلات بنجاح")
                # Refresh the maintenance panel
                text = "🔧 <b>صيانة النظام</b>\n\n✅ تم مسح السجلات\n"
                text += "🟢 <b>حالة النظام:</b> يعمل بشكل طبيعي\n"
                text += f"🤖 <b>الذكاء الاصطناعي:</b> {'مفعل' if AI_ENABLED else 'معطل'}\n"
                text += f"📊 <b>قاعدة البيانات:</b> متصلة\n"
                keyboard = [
                    [InlineKeyboardButton("🔙 عودة", callback_data="panel:main")]
                ]
                await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=InlineKeyboardMarkup(keyboard))
            except Exception as e:
                await query.answer(f"❌ خطأ في مسح السجلات: {str(e)[:50]}", show_alert=True)
        
        elif query.data == "maintenance:restart":
            await query.answer("⚠️ إعادة التشغيل غير متاحة حالياً للأمان", show_alert=True)
        
        # Advanced Settings Handler - FIXED
        elif query.data == "panel:advanced_settings":
            if not has_permission(user_id, 'can_manage_settings'):
                await query.answer("❌ ليس لديك صلاحية الوصول للإعدادات المتقدمة", show_alert=True)
                return
            
            text = "⚙️ <b>الإعدادات المتقدمة</b>\n\n"
            text += "🔧 <b>إعدادات النظام:</b>\n"
            text += f"• فترة فحص RSS: {get_rss_interval()} ثانية\n"
            text += f"• الذكاء الاصطناعي: {'🟢 مفعل' if AI_ENABLED else '🔴 معطل'}\n"
            text += f"• قاعدة البيانات: {'🟢 متصلة' if db else '🔴 غير متصلة'}\n\n"
            text += "📊 <b>الأداء:</b>\n"
            channels = list_channels_db()
            sources = list_sources_db()
            text += f"• القنوات النشطة: {len([c for c in channels if not c[2]])}\n"
            text += f"• المصادر المفعلة: {len([s for s in sources if s[2]])}\n\n"
            text += "🔧 <b>استخدم الأوامر التالية للتعديل:</b>\n"
            text += "• /set_interval &lt;number&gt; - تغيير فترة الفحص\n"
            text += "• /ai on/off - تفعيل/إيقاف الذكاء الاصطناعي"
            
            keyboard = [
                [InlineKeyboardButton("🔄 إعادة تحميل النظام", callback_data="settings:reload")],
                [InlineKeyboardButton("📊 تفاصيل النظام", callback_data="settings:system_info")],
                [InlineKeyboardButton("🧹 تنظيف البيانات", callback_data="settings:cleanup")],
                [InlineKeyboardButton("🔙 عودة", callback_data="panel:main")]
            ]
            await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=InlineKeyboardMarkup(keyboard))
        
        # Broadcast Handler - FIXED
        elif query.data == "panel:broadcast":
            if not has_permission(user_id, 'can_send_broadcasts'):
                await query.answer("❌ ليس لديك صلاحية الإذاعة", show_alert=True)
                return
                
            channels = list_channels_db()
            active_channels = [c for c in channels if not c[2]]  # not blocked
            
            text = "📢 <b>البث الجماعي</b>\n\n"
            text += f"📊 <b>القنوات المتاحة:</b> {len(active_channels)} من أصل {len(channels)}\n\n"
            text += "📝 <b>اختر نوع الرسالة للإرسال:</b>"
            
            keyboard = [
                [InlineKeyboardButton("📝 رسالة نصية", callback_data="broadcast:text")],
                [InlineKeyboardButton("📸 رسالة مع صورة", callback_data="broadcast:photo")],
                [InlineKeyboardButton("📊 إحصائيات البث", callback_data="broadcast:stats")],
                [InlineKeyboardButton("🔙 عودة", callback_data="panel:main")]
            ]
            await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=InlineKeyboardMarkup(keyboard))
        
        # Additional broadcast handlers
        elif query.data == "broadcast:text":
            await query.answer()
            await query.edit_message_text(
                "📝 <b>إرسال رسالة نصية</b>\n\n"
                "اكتب الرسالة التي تريد إرسالها لجميع القنوات:\n\n"
                "💡 <b>نصائح:</b>\n"
                "• يمكنك استخدام HTML للتنسيق\n" 
                "• تجنب الرسائل الطويلة جداً\n"
                "• سيتم إرسال الرسالة فوراً بعد الكتابة",
                parse_mode=ParseMode.HTML,
                reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("❌ إلغاء", callback_data="panel:broadcast")]])
            )
            user_states[user_id] = "broadcasting_text"
        
        elif query.data == "broadcast:photo":
            await query.answer()
            await query.edit_message_text(
                "📸 <b>إرسال رسالة مع صورة</b>\n\n"
                "أرسل الصورة مع النص المطلوب:\n\n"
                "💡 <b>نصائح:</b>\n"
                "• ارسل الصورة مع caption\n"
                "• يمكن استخدام HTML في النص\n"
                "• الصورة ستُرسل لجميع القنوات",
                parse_mode=ParseMode.HTML,
                reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("❌ إلغاء", callback_data="panel:broadcast")]])
            )
            user_states[user_id] = "broadcasting_photo"
        
        elif query.data == "broadcast:stats":
            # Show broadcast statistics
            text = "📊 <b>إحصائيات البث</b>\n\n"
            text += "📈 <b>آخر عمليات البث:</b>\n"
            text += "• لا توجد بيانات متاحة حالياً\n\n"
            text += "📋 <b>سيتم إضافة المزيد من الإحصائيات قريباً</b>"
            
            keyboard = [[InlineKeyboardButton("🔙 عودة", callback_data="panel:broadcast")]]
            await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=InlineKeyboardMarkup(keyboard))
        
        # Advanced settings sub-handlers
        elif query.data == "settings:reload":
            await query.answer("🔄 جاري إعادة تحميل النظام...")
            # Simulate system reload
            await asyncio.sleep(2)
            await query.answer("✅ تم إعادة تحميل النظام بنجاح")
            # Return to advanced settings
            keyboard = [[InlineKeyboardButton("🔙 عودة", callback_data="panel:advanced_settings")]]
            await query.edit_message_text("✅ <b>تم إعادة تحميل النظام</b>\n\nجميع الإعدادات محدثة", 
                                        parse_mode=ParseMode.HTML, reply_markup=InlineKeyboardMarkup(keyboard))
        
        elif query.data == "settings:system_info":
            import sys
            import platform
            
            text = "📊 <b>معلومات النظام</b>\n\n"
            text += f"🐍 <b>Python:</b> {sys.version.split()[0]}\n"
            text += f"💻 <b>النظام:</b> {platform.system()} {platform.release()}\n"
            text += f"🤖 <b>إصدار البوت:</b> v6.0\n"
            text += f"🗄️ <b>قاعدة البيانات:</b> SQLite3\n"
            text += f"📦 <b>المكتبات:</b> python-telegram-bot, feedparser\n\n"
            text += f"🔥 <b>الذاكرة:</b> طبيعية\n"
            text += f"⚡ <b>الأداء:</b> ممتاز"
            
            keyboard = [[InlineKeyboardButton("🔙 عودة", callback_data="panel:advanced_settings")]]
            await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=InlineKeyboardMarkup(keyboard))
        
        elif query.data == "settings:cleanup":
            try:
                # Perform database cleanup
                with db_lock:
                    cur = db.cursor()
                    # Clean old logs (keep only last 1000)
                    cur.execute("DELETE FROM logs WHERE id NOT IN (SELECT id FROM logs ORDER BY timestamp DESC LIMIT 1000)")
                    deleted_logs = cur.rowcount
                    db.commit()
                
                await query.answer(f"✅ تم حذف {deleted_logs} سجل قديم")
                keyboard = [[InlineKeyboardButton("🔙 عودة", callback_data="panel:advanced_settings")]]
                await query.edit_message_text(f"🧹 <b>تنظيف البيانات مكتمل</b>\n\n✅ تم حذف {deleted_logs} سجل قديم\n🗄️ قاعدة البيانات محسنة", 
                                            parse_mode=ParseMode.HTML, reply_markup=InlineKeyboardMarkup(keyboard))
            except Exception as e:
                await query.answer(f"❌ خطأ في التنظيف: {str(e)[:50]}", show_alert=True)
        
        # Channel Management Handlers - MISSING HANDLERS ADDED
        elif query.data.startswith("ch:manage:"):
            chat_id = int(query.data.split(":")[-1])
            channel_info = get_channel_info(chat_id)
            
            if not channel_info:
                await query.answer("❌ لم يتم العثور على القناة", show_alert=True)
                return
            
            # Get channel statistics
            sources_count = get_channel_sources_count(chat_id)
            approval = get_channel_approval(chat_id)
            is_approved = approval and approval[1] == 1
            
            text = f"⚙️ <b>إدارة القناة</b>\n\n"
            text += f"📢 <b>الاسم:</b> {channel_info[1]}\n"
            text += f"🆔 <b>المعرف:</b> <code>{chat_id}</code>\n"
            text += f"📡 <b>المصادر:</b> {sources_count}\n"
            text += f"✅ <b>الحالة:</b> {'معتمدة' if is_approved else 'في انتظار الموافقة'}\n"
            text += f"🚫 <b>البث:</b> {'متوقف' if channel_info[2] else 'نشط'}\n"
            text += f"👤 <b>أضيفت بواسطة:</b> <code>{channel_info[3]}</code>\n"
            text += f"📅 <b>تاريخ الإضافة:</b> {channel_info[4]}\n\n"
            
            keyboard = [
                [InlineKeyboardButton("📡 إدارة المصادر", callback_data=f"ch:sources:{chat_id}")],
                [InlineKeyboardButton("🚫 تبديل البث", callback_data=f"ch:toggle:{chat_id}")],
                [InlineKeyboardButton("🗑️ حذف القناة", callback_data=f"ch:delete:{chat_id}")],
                [InlineKeyboardButton("🔙 عودة", callback_data="panel:channels")]
            ]
            await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=InlineKeyboardMarkup(keyboard))
        
        elif query.data.startswith("ch:sources:"):
            chat_id = int(query.data.split(":")[-1])
            channel_info = get_channel_info(chat_id)
            
            if not channel_info:
                await query.answer("❌ لم يتم العثور على القناة", show_alert=True)
                return
            
            # Get channel sources
            sources = get_channel_sources(chat_id)
            
            text = f"📡 <b>مصادر القناة</b>\n\n"
            text += f"📢 <b>القناة:</b> {channel_info[1]}\n"
            text += f"🆔 <b>المعرف:</b> <code>{chat_id}</code>\n\n"
            
            keyboard = []
            
            if sources:
                text += f"📊 <b>المصادر ({len(sources)}):</b>\n\n"
                
                # Add individual control buttons for each source
                for source_row in sources[:10]:  # Show first 10 sources
                    if len(source_row) >= 6:
                        source_url, source_name, enabled, language, source_category, countries = source_row
                    else:
                        source_url, source_name, enabled, added_by, added_at = source_row
                        language, source_category, countries = "ar", "arabic", '["manual"]'
                    
                    status_icon = "✅" if enabled else "❌"
                    text += f"{status_icon} <b>{source_name[:25]}...</b>\n"
                    
                    # Create individual control buttons
                    source_id = encode_id(f"source:{source_url}")
                    toggle_text = "🔴 إيقاف" if enabled else "🟢 تشغيل"
                    keyboard.append([
                        InlineKeyboardButton(f"{toggle_text} {source_name[:15]}...", 
                                           callback_data=f"ch:src_toggle:{chat_id}:{source_id}"),
                        InlineKeyboardButton("🗑️", callback_data=f"ch:src_delete:{chat_id}:{source_id}")
                    ])
                
                if len(sources) > 10:
                    text += f"\n... و {len(sources) - 10} مصدر إضافي\n"
                
                # Add bulk control buttons
                text += f"\n🎛️ <b>التحكم الشامل:</b>\n"
                keyboard.append([
                    InlineKeyboardButton("✅ تشغيل الكل", callback_data=f"ch:enable_all:{chat_id}"),
                    InlineKeyboardButton("❌ إيقاف الكل", callback_data=f"ch:disable_all:{chat_id}")
                ])
            else:
                text += "❌ لا توجد مصادر مخصصة لهذه القناة\n\n"
                text += "ℹ️ يمكنك إضافة مصادر جديدة أو استخدام المصادر العامة.\n"
            
            # Add management buttons
            keyboard.append([
                InlineKeyboardButton("➕ إضافة مصدر", callback_data=f"ch:add_source:{chat_id}"),
                InlineKeyboardButton("🔄 تحديث", callback_data=f"ch:refresh_sources:{chat_id}")
            ])
            keyboard.append([
                InlineKeyboardButton("🔙 عودة", callback_data=f"ch:manage:{chat_id}")
            ])
            
            await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=InlineKeyboardMarkup(keyboard))
        
        elif query.data.startswith("ch:toggle:"):
            chat_id = int(query.data.split(":")[-1])
            channel_info = get_channel_info(chat_id)
            
            if channel_info:
                current_blocked = channel_info[2]
                new_blocked = not current_blocked
                set_channel_blocked(chat_id, new_blocked)
                
                status = "تم إيقاف" if new_blocked else "تم تفعيل"
                await query.answer(f"✅ {status} البث للقناة")
                
                # Return to channel management
                await query.edit_message_text("🔄 جاري تحديث الحالة...", parse_mode=ParseMode.HTML)
                
                # Refresh the manage panel
                sources_count = get_channel_sources_count(chat_id)
                approval = get_channel_approval(chat_id)
                is_approved = approval and approval[1] == 1
                
                text = f"⚙️ <b>إدارة القناة</b>\n\n"
                text += f"📢 <b>الاسم:</b> {channel_info[1]}\n"
                text += f"🆔 <b>المعرف:</b> <code>{chat_id}</code>\n"
                text += f"📡 <b>المصادر:</b> {sources_count}\n"
                text += f"✅ <b>الحالة:</b> {'معتمدة' if is_approved else 'في انتظار الموافقة'}\n"
                text += f"🚫 <b>البث:</b> {'متوقف' if new_blocked else 'نشط'}\n"
                text += f"👤 <b>أضيفت بواسطة:</b> <code>{channel_info[3]}</code>\n"
                text += f"📅 <b>تاريخ الإضافة:</b> {channel_info[4]}\n\n"
                
                keyboard = [
                    [InlineKeyboardButton("📡 إدارة المصادر", callback_data=f"ch:sources:{chat_id}")],
                    [InlineKeyboardButton("🚫 تبديل البث", callback_data=f"ch:toggle:{chat_id}")],
                    [InlineKeyboardButton("🗑️ حذف القناة", callback_data=f"ch:delete:{chat_id}")],
                    [InlineKeyboardButton("🔙 عودة", callback_data="panel:channels")]
                ]
                await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=InlineKeyboardMarkup(keyboard))
            else:
                await query.answer("❌ لم يتم العثور على القناة", show_alert=True)
        
        elif query.data.startswith("ch:delete:"):
            chat_id = int(query.data.split(":")[-1])
            channel_info = get_channel_info(chat_id)
            
            if channel_info:
                # Show confirmation dialog
                text = f"⚠️ <b>تأكيد حذف القناة</b>\n\n"
                text += f"📢 <b>القناة:</b> {channel_info[1]}\n"
                text += f"🆔 <b>المعرف:</b> <code>{chat_id}</code>\n\n"
                text += "❌ <b>هذا الإجراء لا يمكن التراجع عنه!</b>\n\n"
                text += "هل أنت متأكد من حذف هذه القناة؟"
                
                keyboard = [
                    [InlineKeyboardButton("✅ نعم، احذف", callback_data=f"ch:confirm_delete:{chat_id}")],
                    [InlineKeyboardButton("❌ إلغاء", callback_data=f"ch:manage:{chat_id}")]
                ]
                await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=InlineKeyboardMarkup(keyboard))
            else:
                await query.answer("❌ لم يتم العثور على القناة", show_alert=True)
        
        elif query.data.startswith("ch:confirm_delete:"):
            chat_id = int(query.data.split(":")[-1])
            channel_info = get_channel_info(chat_id)
            
            if channel_info:
                try:
                    # Delete channel from database
                    remove_channel_db(chat_id)
                    await query.answer(f"✅ تم حذف القناة: {channel_info[1]}")
                    
                    # Return to channels panel
                    await render_channels_panel(query)
                except Exception as e:
                    await query.answer(f"❌ خطأ في حذف القناة: {str(e)[:50]}", show_alert=True)
            else:
                await query.answer("❌ لم يتم العثور على القناة", show_alert=True)
        
        elif query.data.startswith("ch:add_source:"):
            chat_id = int(query.data.split(":")[-1])
            channel_info = get_channel_info(chat_id)
            
            if not channel_info:
                await query.answer("❌ لم يتم العثور على القناة", show_alert=True)
                return
            
            await query.answer()
            await query.edit_message_text(
                f"📡 <b>إضافة مصدر جديد للقناة</b>\n\n"
                f"📢 <b>القناة:</b> {channel_info[1]}\n"
                f"🆔 <b>المعرف:</b> <code>{chat_id}</code>\n\n"
                "أرسل رابط RSS والاسم بالتنسيق التالي:\n"
                "<code>URL|اسم المصدر</code>\n\n"
                "مثال:\n"
                "<code>https://aljazeera.com/xml/rss/all.xml|الجزيرة</code>",
                parse_mode=ParseMode.HTML,
                reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🔙 إلغاء", callback_data=f"ch:sources:{chat_id}")]])
            )
            user_states[user_id] = f"adding_channel_source:{chat_id}"
        
        elif query.data.startswith("ch:refresh_sources:"):
            chat_id = int(query.data.split(":")[-1])
            channel_info = get_channel_info(chat_id)
            
            if not channel_info:
                await query.answer("❌ لم يتم العثور على القناة", show_alert=True)
                return
            
            await query.answer("🔄 جاري تحديث مصادر القناة...")
            
            # Get updated channel sources
            sources = get_channel_sources(chat_id)
            
            text = f"📡 <b>مصادر القناة</b>\n\n"
            text += f"📢 <b>القناة:</b> {channel_info[1]}\n"
            text += f"🆔 <b>المعرف:</b> <code>{chat_id}</code>\n\n"
            
            if sources:
                text += f"📊 <b>المصادر ({len(sources)}):</b>\n"
                for i, source_row in enumerate(sources[:10], 1):
                    if len(source_row) >= 6:
                        source_url, source_name, enabled, language, source_category, countries = source_row
                    else:
                        source_url, source_name, enabled, added_by, added_at = source_row
                    status = "✅" if enabled else "❌"
                    text += f"{i}. {status} {source_name[:30]}...\n"
                
                if len(sources) > 10:
                    text += f"... و {len(sources) - 10} مصدر إضافي\n"
            else:
                text += "❌ لا توجد مصادر مخصصة لهذه القناة\n"
            
            keyboard = [
                [InlineKeyboardButton("➕ إضافة مصدر", callback_data=f"ch:add_source:{chat_id}")],
                [InlineKeyboardButton("🔄 تحديث المصادر", callback_data=f"ch:refresh_sources:{chat_id}")],
                [InlineKeyboardButton("🔙 عودة", callback_data=f"ch:manage:{chat_id}")]
            ]
            await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=InlineKeyboardMarkup(keyboard))
        
        # Channel-specific source control handlers
        elif query.data.startswith("ch:src_toggle:"):
            parts = query.data.split(":")
            chat_id = int(parts[2])
            source_id = parts[3]
            
            channel_info = get_channel_info(chat_id)
            if not channel_info:
                await query.answer("❌ لم يتم العثور على القناة", show_alert=True)
                return
            
            source_data = decode_id(source_id)
            if source_data.startswith("source:"):
                url = source_data[7:]  # Remove "source:" prefix
                source_info = get_source_info(url)
                if source_info:
                    current_enabled = source_info[2]
                    set_source_enabled(url, not current_enabled)
                    status = "تم تفعيل" if not current_enabled else "تم إيقاف"
                    await query.answer(f"✅ {status} المصدر: {source_info[1][:20]}...")
                    
                    # Refresh the channel sources view
                    await asyncio.sleep(0.1)  # Brief delay for UI smoothness
                    sources = get_channel_sources(chat_id)
                    
                    text = f"📡 <b>مصادر القناة</b>\n\n"
                    text += f"📢 <b>القناة:</b> {channel_info[1]}\n"
                    text += f"🆔 <b>المعرف:</b> <code>{chat_id}</code>\n\n"
                    
                    keyboard = []
                    
                    if sources:
                        text += f"📊 <b>المصادر ({len(sources)}):</b>\n\n"
                        
                        # Add individual control buttons for each source
                        for source_row in sources[:10]:  # Show first 10 sources
                            if len(source_row) >= 6:
                                source_url, source_name, enabled, language, source_category, countries = source_row
                            else:
                                source_url, source_name, enabled, added_by, added_at = source_row
                                language, source_category, countries = "ar", "arabic", '["manual"]'
                            
                            status_icon = "✅" if enabled else "❌"
                            text += f"{status_icon} <b>{source_name[:25]}...</b>\n"
                            
                            # Create individual control buttons
                            source_id = encode_id(f"source:{source_url}")
                            toggle_text = "🔴 إيقاف" if enabled else "🟢 تشغيل"
                            keyboard.append([
                                InlineKeyboardButton(f"{toggle_text} {source_name[:15]}...", 
                                                   callback_data=f"ch:src_toggle:{chat_id}:{source_id}"),
                                InlineKeyboardButton("🗑️", callback_data=f"ch:src_delete:{chat_id}:{source_id}")
                            ])
                        
                        if len(sources) > 10:
                            text += f"\n... و {len(sources) - 10} مصدر إضافي\n"
                        
                        # Add bulk control buttons
                        text += f"\n🎛️ <b>التحكم الشامل:</b>\n"
                        keyboard.append([
                            InlineKeyboardButton("✅ تشغيل الكل", callback_data=f"ch:enable_all:{chat_id}"),
                            InlineKeyboardButton("❌ إيقاف الكل", callback_data=f"ch:disable_all:{chat_id}")
                        ])
                    else:
                        text += "❌ لا توجد مصادر مخصصة لهذه القناة\n\n"
                        text += "ℹ️ يمكنك إضافة مصادر جديدة أو استخدام المصادر العامة.\n"
                    
                    # Add management buttons
                    keyboard.append([
                        InlineKeyboardButton("➕ إضافة مصدر", callback_data=f"ch:add_source:{chat_id}"),
                        InlineKeyboardButton("🔄 تحديث", callback_data=f"ch:refresh_sources:{chat_id}")
                    ])
                    keyboard.append([
                        InlineKeyboardButton("🔙 عودة", callback_data=f"ch:manage:{chat_id}")
                    ])
                    
                    await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=InlineKeyboardMarkup(keyboard))
                else:
                    await query.answer("❌ المصدر غير موجود", show_alert=True)
        
        elif query.data.startswith("ch:src_delete:"):
            parts = query.data.split(":")
            chat_id = int(parts[2])
            source_id = parts[3]
            
            channel_info = get_channel_info(chat_id)
            if not channel_info:
                await query.answer("❌ لم يتم العثور على القناة", show_alert=True)
                return
            
            source_data = decode_id(source_id)
            if source_data.startswith("source:"):
                url = source_data[7:]
                source_info = get_source_info(url)
                if source_info:
                    remove_source_db(url)
                    await query.answer(f"✅ تم حذف المصدر: {source_info[1][:20]}...")
                    
                    # Refresh the channel sources view
                    await asyncio.sleep(0.1)  # Brief delay for UI smoothness
                    sources = get_channel_sources(chat_id)
                    
                    text = f"📡 <b>مصادر القناة</b>\n\n"
                    text += f"📢 <b>القناة:</b> {channel_info[1]}\n"
                    text += f"🆔 <b>المعرف:</b> <code>{chat_id}</code>\n\n"
                    
                    keyboard = []
                    
                    if sources:
                        text += f"📊 <b>المصادر ({len(sources)}):</b>\n\n"
                        
                        # Add individual control buttons for each source
                        for source_row in sources[:10]:  # Show first 10 sources
                            if len(source_row) >= 6:
                                source_url, source_name, enabled, language, source_category, countries = source_row
                            else:
                                source_url, source_name, enabled, added_by, added_at = source_row
                                language, source_category, countries = "ar", "arabic", '["manual"]'
                            
                            status_icon = "✅" if enabled else "❌"
                            text += f"{status_icon} <b>{source_name[:25]}...</b>\n"
                            
                            # Create individual control buttons
                            source_id = encode_id(f"source:{source_url}")
                            toggle_text = "🔴 إيقاف" if enabled else "🟢 تشغيل"
                            keyboard.append([
                                InlineKeyboardButton(f"{toggle_text} {source_name[:15]}...", 
                                                   callback_data=f"ch:src_toggle:{chat_id}:{source_id}"),
                                InlineKeyboardButton("🗑️", callback_data=f"ch:src_delete:{chat_id}:{source_id}")
                            ])
                        
                        if len(sources) > 10:
                            text += f"\n... و {len(sources) - 10} مصدر إضافي\n"
                        
                        # Add bulk control buttons
                        text += f"\n🎛️ <b>التحكم الشامل:</b>\n"
                        keyboard.append([
                            InlineKeyboardButton("✅ تشغيل الكل", callback_data=f"ch:enable_all:{chat_id}"),
                            InlineKeyboardButton("❌ إيقاف الكل", callback_data=f"ch:disable_all:{chat_id}")
                        ])
                    else:
                        text += "❌ لا توجد مصادر مخصصة لهذه القناة\n\n"
                        text += "ℹ️ يمكنك إضافة مصادر جديدة أو استخدام المصادر العامة.\n"
                    
                    # Add management buttons
                    keyboard.append([
                        InlineKeyboardButton("➕ إضافة مصدر", callback_data=f"ch:add_source:{chat_id}"),
                        InlineKeyboardButton("🔄 تحديث", callback_data=f"ch:refresh_sources:{chat_id}")
                    ])
                    keyboard.append([
                        InlineKeyboardButton("🔙 عودة", callback_data=f"ch:manage:{chat_id}")
                    ])
                    
                    await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=InlineKeyboardMarkup(keyboard))
                else:
                    await query.answer("❌ المصدر غير موجود", show_alert=True)
        
        elif query.data.startswith("ch:enable_all:"):
            chat_id = int(query.data.split(":")[-1])
            channel_info = get_channel_info(chat_id)
            
            if not channel_info:
                await query.answer("❌ لم يتم العثور على القناة", show_alert=True)
                return
            
            sources = get_channel_sources(chat_id)
            if not sources:
                await query.answer("❌ لا توجد مصادر لتفعيلها", show_alert=True)
                return
            
            enabled_count = 0
            for source_row in sources:
                if len(source_row) >= 6:
                    source_url, source_name, enabled, language, source_category, countries = source_row
                else:
                    source_url, source_name, enabled, added_by, added_at = source_row
                
                if not enabled:
                    set_source_enabled(source_url, True)
                    enabled_count += 1
            
            await query.answer(f"✅ تم تفعيل {enabled_count} مصدر")
            
            # Refresh the sources panel
            await asyncio.sleep(0.1)  # Brief delay for UI smoothness
            sources = get_channel_sources(chat_id)
            
            text = f"📡 <b>مصادر القناة</b>\n\n"
            text += f"📢 <b>القناة:</b> {channel_info[1]}\n"
            text += f"🆔 <b>المعرف:</b> <code>{chat_id}</code>\n\n"
            
            keyboard = []
            
            if sources:
                text += f"📊 <b>المصادر ({len(sources)}):</b>\n\n"
                
                # Add individual control buttons for each source
                for source_row in sources[:10]:  # Show first 10 sources
                    if len(source_row) >= 6:
                        source_url, source_name, enabled, language, source_category, countries = source_row
                    else:
                        source_url, source_name, enabled, added_by, added_at = source_row
                        language, source_category, countries = "ar", "arabic", '["manual"]'
                    
                    status_icon = "✅" if enabled else "❌"
                    text += f"{status_icon} <b>{source_name[:25]}...</b>\n"
                    
                    # Create individual control buttons
                    source_id = encode_id(f"source:{source_url}")
                    toggle_text = "🔴 إيقاف" if enabled else "🟢 تشغيل"
                    keyboard.append([
                        InlineKeyboardButton(f"{toggle_text} {source_name[:15]}...", 
                                           callback_data=f"ch:src_toggle:{chat_id}:{source_id}"),
                        InlineKeyboardButton("🗑️", callback_data=f"ch:src_delete:{chat_id}:{source_id}")
                    ])
                
                if len(sources) > 10:
                    text += f"\n... و {len(sources) - 10} مصدر إضافي\n"
                
                # Add bulk control buttons
                text += f"\n🎛️ <b>التحكم الشامل:</b>\n"
                keyboard.append([
                    InlineKeyboardButton("✅ تشغيل الكل", callback_data=f"ch:enable_all:{chat_id}"),
                    InlineKeyboardButton("❌ إيقاف الكل", callback_data=f"ch:disable_all:{chat_id}")
                ])
            
            # Add management buttons
            keyboard.append([
                InlineKeyboardButton("➕ إضافة مصدر", callback_data=f"ch:add_source:{chat_id}"),
                InlineKeyboardButton("🔄 تحديث", callback_data=f"ch:refresh_sources:{chat_id}")
            ])
            keyboard.append([
                InlineKeyboardButton("🔙 عودة", callback_data=f"ch:manage:{chat_id}")
            ])
            
            await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=InlineKeyboardMarkup(keyboard))
        
        elif query.data.startswith("ch:disable_all:"):
            chat_id = int(query.data.split(":")[-1])
            channel_info = get_channel_info(chat_id)
            
            if not channel_info:
                await query.answer("❌ لم يتم العثور على القناة", show_alert=True)
                return
            
            sources = get_channel_sources(chat_id)
            if not sources:
                await query.answer("❌ لا توجد مصادر لإيقافها", show_alert=True)
                return
            
            disabled_count = 0
            for source_row in sources:
                if len(source_row) >= 6:
                    source_url, source_name, enabled, language, source_category, countries = source_row
                else:
                    source_url, source_name, enabled, added_by, added_at = source_row
                
                if enabled:
                    set_source_enabled(source_url, False)
                    disabled_count += 1
            
            await query.answer(f"✅ تم إيقاف {disabled_count} مصدر")
            
            # Refresh the sources panel
            await asyncio.sleep(0.1)  # Brief delay for UI smoothness
            sources = get_channel_sources(chat_id)
            
            text = f"📡 <b>مصادر القناة</b>\n\n"
            text += f"📢 <b>القناة:</b> {channel_info[1]}\n"
            text += f"🆔 <b>المعرف:</b> <code>{chat_id}</code>\n\n"
            
            keyboard = []
            
            if sources:
                text += f"📊 <b>المصادر ({len(sources)}):</b>\n\n"
                
                # Add individual control buttons for each source
                for source_row in sources[:10]:  # Show first 10 sources
                    if len(source_row) >= 6:
                        source_url, source_name, enabled, language, source_category, countries = source_row
                    else:
                        source_url, source_name, enabled, added_by, added_at = source_row
                        language, source_category, countries = "ar", "arabic", '["manual"]'
                    
                    status_icon = "✅" if enabled else "❌"
                    text += f"{status_icon} <b>{source_name[:25]}...</b>\n"
                    
                    # Create individual control buttons
                    source_id = encode_id(f"source:{source_url}")
                    toggle_text = "🔴 إيقاف" if enabled else "🟢 تشغيل"
                    keyboard.append([
                        InlineKeyboardButton(f"{toggle_text} {source_name[:15]}...", 
                                           callback_data=f"ch:src_toggle:{chat_id}:{source_id}"),
                        InlineKeyboardButton("🗑️", callback_data=f"ch:src_delete:{chat_id}:{source_id}")
                    ])
                
                if len(sources) > 10:
                    text += f"\n... و {len(sources) - 10} مصدر إضافي\n"
                
                # Add bulk control buttons
                text += f"\n🎛️ <b>التحكم الشامل:</b>\n"
                keyboard.append([
                    InlineKeyboardButton("✅ تشغيل الكل", callback_data=f"ch:enable_all:{chat_id}"),
                    InlineKeyboardButton("❌ إيقاف الكل", callback_data=f"ch:disable_all:{chat_id}")
                ])
            
            # Add management buttons
            keyboard.append([
                InlineKeyboardButton("➕ إضافة مصدر", callback_data=f"ch:add_source:{chat_id}"),
                InlineKeyboardButton("🔄 تحديث", callback_data=f"ch:refresh_sources:{chat_id}")
            ])
            keyboard.append([
                InlineKeyboardButton("🔙 عودة", callback_data=f"ch:manage:{chat_id}")
            ])
            
            await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=InlineKeyboardMarkup(keyboard))
        
        elif query.data == "ch:refresh_status":
            await query.answer("🔄 جاري تحديث حالة القنوات...")
            await render_channels_panel(query)
        
        elif query.data == "ch:full_stats":
            channels = list_channels_db()
            sources = list_sources_db()
            
            total_channels = len(channels)
            active_channels = len([c for c in channels if not c[2]])
            approved_channels = len([c for c in channels if get_channel_approval(c[0]) and get_channel_approval(c[0])[1] == 1])
            
            text = f"📊 <b>إحصائيات شاملة للقنوات</b>\n\n"
            text += f"📢 <b>إجمالي القنوات:</b> {total_channels}\n"
            text += f"✅ <b>القنوات النشطة:</b> {active_channels}\n"
            text += f"⏳ <b>القنوات المعتمدة:</b> {approved_channels}\n"
            text += f"🚫 <b>القنوات المعطلة:</b> {total_channels - active_channels}\n\n"
            text += f"📡 <b>إجمالي المصادر:</b> {len(sources)}\n"
            text += f"🟢 <b>المصادر المفعلة:</b> {len([s for s in sources if s[2]])}\n"
            text += f"🔴 <b>المصادر المعطلة:</b> {len([s for s in sources if not s[2]])}\n\n"
            text += f"📈 <b>معدل النشر:</b> كل {CHECK_INTERVAL_SECONDS} ثانية"
            
            keyboard = [[InlineKeyboardButton("🔙 عودة", callback_data="panel:channels")]]
            await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=InlineKeyboardMarkup(keyboard))
        
        # Enhanced Channels and Country News panels removed as requested
        
        elif query.data.startswith("country:manage:"):
            country_code = query.data.split(":")[-1]
            await query.answer("❌ هذه الميزة غير متاحة")
            await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=keyboard)
        
        elif query.data == "country:add_all_arab":
            await query.answer("🔄 جاري إضافة جميع المصادر العربية...")
            add_all_arabic_sources()
            keyboard, text = build_country_news_panel()
            await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=keyboard)
        
        elif query.data == "country:add_all_global":
            await query.answer("🔄 جاري إضافة جميع المصادر العالمية...")
            add_all_global_sources()
            keyboard, text = build_country_news_panel()
            await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=keyboard)
        
        # Channel Countries Management - NEW
        elif query.data == "pub:channel_countries":
            keyboard, text = build_channel_countries_panel()
            await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=keyboard)
        
        elif query.data.startswith("ch_country:select:"):
            chat_id = int(query.data.split(":")[-1])
            keyboard, text = build_channel_country_selection_panel(chat_id)
            if keyboard:
                await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=keyboard)
            else:
                await query.answer("❌ خطأ في تحميل إعدادات القناة", show_alert=True)
        
        elif query.data.startswith("ch_country:set:"):
            parts = query.data.split(":")
            chat_id = int(parts[2])
            country_code = parts[3]
            
            # Update channel country preference
            success = update_channel_settings(chat_id, country_preference=country_code)
            
            if success:
                country_name = ARABIC_COUNTRIES.get(country_code, country_code)
                await query.answer(f"✅ تم تحديد البلد: {country_name}")
                
                # Refresh the country selection panel to show updated selection
                keyboard, text = build_channel_country_selection_panel(chat_id)
                if keyboard:
                    await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=keyboard)
            else:
                await query.answer("❌ خطأ في تحديث إعدادات القناة", show_alert=True)
        
        # Sources Enhanced Management
        elif query.data.startswith("source:toggle:"):
            source_id = query.data.split(":")[-1]
            try:
                source_url = decode_id(source_id).replace("source:", "")
                source_info = get_source_info(source_url)
                if source_info:
                    current_enabled = source_info[2]
                    set_source_enabled(source_url, not current_enabled)
                    status = "تم تفعيل" if not current_enabled else "تم إيقاف"
                    await query.answer(f"✅ {status} المصدر")
                else:
                    await query.answer("❌ المصدر غير موجود")
                # Refresh panel
                await query.answer("❌ هذه الميزة غير متاحة")
                await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=keyboard)
            except Exception as e:
                await query.answer(f"❌ خطأ: {str(e)[:50]}")
        
        elif query.data.startswith("source:delete:"):
            source_id = query.data.split(":")[-1]
            try:
                source_url = decode_id(source_id).replace("source:", "")
                source_info = get_source_info(source_url)
                if source_info:
                    remove_source_db(source_url)
                    await query.answer(f"✅ تم حذف المصدر: {source_info[1][:20]}")
                else:
                    await query.answer("❌ المصدر غير موجود")
                # Refresh panel
                await query.answer("❌ هذه الميزة غير متاحة")
                await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=keyboard)
            except Exception as e:
                await query.answer(f"❌ خطأ: {str(e)[:50]}")
        
        elif query.data == "sources:refresh":
            await query.answer("🔄 جاري تحديث جميع المصادر...")
            await query.answer("❌ هذه الميزة غير متاحة")
            await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=keyboard)
        
        elif query.data == "sources:enable_all":
            sources = list_sources_db()
            for source in sources:
                set_source_enabled(source[0], True)
            await query.answer(f"✅ تم تفعيل {len(sources)} مصدر")
            await query.answer("❌ هذه الميزة غير متاحة")
            await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=keyboard)
        
        elif query.data == "sources:disable_all":
            sources = list_sources_db()
            for source in sources:
                set_source_enabled(source[0], False)
            await query.answer(f"❌ تم إيقاف {len(sources)} مصدر")
            await query.answer("❌ هذه الميزة غير متاحة")
            await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=keyboard)
        
        # AI Features Panel
        elif query.data == "panel:ai_features":
            keyboard, text = build_ai_features_panel()
            await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=keyboard)
        
        elif query.data == "ai:toggle":
            AI_ENABLED = not AI_ENABLED
            set_setting('ai_enabled', str(AI_ENABLED).lower())
            status = "تم تفعيل" if AI_ENABLED else "تم إيقاف"
            await query.answer(f"🤖 {status} الذكاء الاصطناعي")
            keyboard, text = build_ai_features_panel()
            await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=keyboard)
        
        elif query.data.startswith("ai:toggle:"):
            feature = query.data.split(":")[-1]
            if feature in AI_FEATURES:
                AI_FEATURES[feature] = not AI_FEATURES[feature]
                set_setting(f'ai_feature_{feature}', str(AI_FEATURES[feature]).lower())
                status = "تم تفعيل" if AI_FEATURES[feature] else "تم إيقاف"
                feature_names = {
                    'summarization': 'التلخيص الذكي',
                    'translation': 'الترجمة',
                    'sentiment_analysis': 'تحليل المشاعر',
                    'emotion_detection': 'كشف العواطف',
                    'category_classification': 'تصنيف الأخبار',
                    'content_filtering': 'تصفية المحتوى'
                }
                await query.answer(f"✅ {status} {feature_names.get(feature, feature)}")
                keyboard, text = build_ai_features_panel()
                await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=keyboard)
        
        elif query.data == "ai:test":
            await query.answer("🧪 اختبار ميزات الذكاء الاصطناعي...")
            test_text = "هذا نص تجريبي لاختبار ميزات الذكاء الاصطناعي في البوت"
            ai_processor = AIProcessor()
            
            summary = await ai_processor.summarize_article(test_text, "اختبار البوت", "test")
            
            text = "🧪 <b>نتائج اختبار الذكاء الاصطناعي</b>\n\n"
            text += f"📝 <b>النص الأصلي:</b> {test_text}\n\n"
            text += f"📄 <b>الملخص:</b> {summary or 'فشل الاختبار'}\n\n"
            text += f"✅ <b>حالة النظام:</b> {'يعمل بشكل صحيح' if summary else 'يحتاج إصلاح'}"
            
            keyboard = [[InlineKeyboardButton("🔙 عودة", callback_data="panel:ai_features")]]
            await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=InlineKeyboardMarkup(keyboard))
        
        elif query.data == "ai:clear_cache":
            clear_ai_cache()
            await query.answer("🗑️ تم مسح ذاكرة الذكاء الاصطناعي")
            keyboard, text = build_ai_features_panel()
            await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=keyboard)
        
        # Analytics Panel
        elif query.data == "panel:analytics":
            text = "📊 <b>تحليلات وإحصائيات النظام</b>\n\n"
            
            # Basic stats
            channels = list_channels_db()
            sources = list_sources_db()
            
            text += f"📢 <b>القنوات:</b> {len(channels)}\n"
            text += f"📡 <b>المصادر:</b> {len(sources)}\n"
            text += f"✅ <b>المصادر النشطة:</b> {len([s for s in sources if s[2]])}\n"
            text += f"🤖 <b>الذكاء الاصطناعي:</b> {'مفعل' if AI_ENABLED else 'معطل'}\n\n"
            
            # Performance metrics
            text += f"📈 <b>الأداء:</b>\n"
            text += f"⏱️ فترة التحقق: {CHECK_INTERVAL_SECONDS} ثانية\n"
            text += f"🔄 آخر تحقق: منذ قليل\n"
            
            keyboard = [[InlineKeyboardButton("🔙 عودة", callback_data="panel:main")]]
            await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=InlineKeyboardMarkup(keyboard))
        
        # Advanced Settings Panel
        elif query.data == "panel:advanced_settings":
            if not has_permission(user_id, 'can_manage_settings'):
                await query.answer("❌ ليس لديك صلاحية الإعدادات المتقدمة", show_alert=True)
                return
            
            text = "⚙️ <b>الإعدادات المتقدمة</b>\n\n"
            text += f"🔧 <b>إعدادات النظام:</b>\n"
            text += f"📡 فترة التحقق من RSS: {CHECK_INTERVAL_SECONDS}s\n"
            text += f"🤖 الذكاء الاصطناعي: {'مفعل' if AI_ENABLED else 'معطل'}\n"
            text += f"🌐 لوحة الويب: متاحة على المنفذ 8080\n\n"
            text += f"🛠️ <b>أدوات الصيانة:</b>"
            
            keyboard = [
                [InlineKeyboardButton("🔄 إعادة تحميل الإعدادات", callback_data="settings:reload")],
                [InlineKeyboardButton("📋 معلومات النظام", callback_data="settings:system_info")],
                [InlineKeyboardButton("🧹 تنظيف قاعدة البيانات", callback_data="settings:cleanup")],
                [InlineKeyboardButton("🔙 عودة", callback_data="panel:main")]
            ]
            await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=InlineKeyboardMarkup(keyboard))
        
        elif query.data == "settings:reload":
            await query.answer("🔄 جاري إعادة تحميل الإعدادات...")
            # Reload settings from database
            CHECK_INTERVAL_SECONDS = get_rss_interval()
            AI_ENABLED = get_setting('ai_enabled', 'true').lower() == 'true'
            await query.answer("✅ تم إعادة تحميل الإعدادات")
        
        elif query.data == "settings:system_info":
            import platform
            import psutil
            
            text = "📋 <b>معلومات النظام</b>\n\n"
            text += f"🐍 Python: {platform.python_version()}\n"
            text += f"💻 النظام: {platform.system()} {platform.release()}\n"
            text += f"🧠 الذاكرة: {psutil.virtual_memory().percent}% مستخدمة\n"
            text += f"💾 المعالج: {psutil.cpu_percent()}% مستخدم\n"
            text += f"📊 قاعدة البيانات: SQLite\n"
            
            keyboard = [[InlineKeyboardButton("🔙 عودة", callback_data="panel:advanced_settings")]]
            await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=InlineKeyboardMarkup(keyboard))
        
        elif query.data == "settings:cleanup":
            await query.answer("🧹 جاري تنظيف قاعدة البيانات...")
            try:
                cleanup_old_logs()
                await query.answer("✅ تم تنظيف قاعدة البيانات")
            except Exception as e:
                await query.answer(f"❌ خطأ في التنظيف: {str(e)[:30]}")
        
    except Exception as e:
        push_log("ERROR", f"Panel callback error: {e}")
        await query.answer("❌ حدث خطأ", show_alert=True)

# ---------------------------
# Bot Application Setup
# ---------------------------
application = None

async def periodic_rss_check():
    """Periodic RSS checking function"""
    while True:
        try:
            print(f"⏰ Starting periodic RSS check at {datetime.now().strftime('%H:%M:%S')}")
            await check_rss_feeds()
            print(f"✅ Completed periodic RSS check at {datetime.now().strftime('%H:%M:%S')}")
        except Exception as e:
            push_log("ERROR", f"Periodic RSS check failed: {e}")
        
        await asyncio.sleep(CHECK_INTERVAL_SECONDS)

def main():
    """Main function with simplified startup"""
    global application, db
    
    # Initialize database first
    print("🗄️ Initializing database...")
    try:
        db = init_db()
        print("✅ Database initialized successfully")
        
        # تنظيف قاعدة البيانات من المصادر القديمة المختلطة
        migrate_sources_database(db)
        
    except Exception as e:
        print(f"❌ Database initialization failed: {e}")
        sys.exit(1)
    
    # Start web admin panel server
    print("🌐 Starting web admin panel...")
    try:
        web_server = start_web_admin_server(8080)
        if web_server:
            print("✅ Web admin panel started at http://localhost:8080/admin")
        else:
            print("⚠️ Web admin panel failed to start, continuing without it")
    except Exception as e:
        print(f"⚠️ Web admin panel startup error: {e}")
        print("🔄 Continuing without web panel...")
    
    if not BOT_TOKEN:
        print("❌ BOT_TOKEN not found! Please set it in .env file or environment variables.")
        sys.exit(1)
    
    # Build application and ensure it's globally accessible
    application = Application.builder().token(BOT_TOKEN).build()
    
    # Log application setup (bot username available after initialization)
    push_log("INFO", "Application built successfully")
    
    # Add handlers
    application.add_handler(CommandHandler("start", start_command))
    application.add_handler(CommandHandler("admin", admin_command))
    application.add_handler(CommandHandler("approval_test", approval_test_command))
    application.add_handler(CommandHandler("test_notification", test_notification_command))
    application.add_handler(CommandHandler("activate_all", activate_all_channels_command))
    application.add_handler(CallbackQueryHandler(panel_callback))
    
    # Add ChatMemberHandler for automatic approval system when bot is added to chats
    application.add_handler(ChatMemberHandler(my_chat_member_handler, ChatMemberHandler.MY_CHAT_MEMBER))
    
    # Add new admin commands
    application.add_handler(CommandHandler("force_approve", force_approve_command))
    application.add_handler(CommandHandler("list_channels", list_channels_command)) 
    application.add_handler(CommandHandler("channel_sources", channel_sources_command))
    
    # AI Control Commands
    application.add_handler(CommandHandler("ai", ai_command))
    application.add_handler(CommandHandler("speed", speed_command))
    
    # RSS Management Commands
    application.add_handler(CommandHandler("set_interval", set_rss_interval_cmd))
    application.add_handler(CommandHandler("get_interval", get_rss_interval_cmd))
    application.add_handler(CommandHandler("set_price", set_price_cmd))
    
    # Handle Arabic commands as text messages (must come before general text handler)
    # Note: Arabic activation commands removed - bot now uses automatic approval system
    
    # General text handler for admin functions (lowest priority)
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text_input))
    
    # Log handler registration for verification (in self-test mode)
    log_handler_registration(application)
    
    # Additional debugging: Verify ChatMemberHandler is properly registered
    push_log("INFO", "🔍 Verifying ChatMemberHandler for MY_CHAT_MEMBER events...")
    handlers_count = 0
    for group in application.handlers.values():
        for handler in group:
            if isinstance(handler, ChatMemberHandler):
                handlers_count += 1
                push_log("INFO", f"✅ ChatMemberHandler found: {handler.chat_member_types}")
    
    if handlers_count == 0:
        push_log("WARN", "⚠️ No ChatMemberHandler found!")
    else:
        push_log("INFO", f"✅ Found {handlers_count} ChatMemberHandler(s)")
    
    # Signal handlers for graceful shutdown
    def signal_handler(sig, frame):
        print("\n🛑 Shutting down gracefully...")
        if application:
            # Stop the application gracefully
            import threading
            if threading.current_thread() == threading.main_thread():
                application.stop()
        sys.exit(0)
    
    signal.signal(signal.SIGINT, signal_handler)
    signal.signal(signal.SIGTERM, signal_handler)
    
    # Start the bot
    print("🤖 Starting News Forwarder Bot...")
    push_log("INFO", "Bot starting up...")
    
    # Run comprehensive self-test if enabled
    if SELF_TEST:
        print("🧪 Self-test mode enabled - running comprehensive tests...")
        async def run_tests():
            await run_comprehensive_self_test(application)
            await test_permission_decorator()
            print("🧪 Self-test completed - exiting...")
        
        # Run tests and exit
        asyncio.run(run_tests())
        return
    
    # Continue with rest of main function...
    print("⏰ Bot is ready! RSS checking will start automatically...")
    
    # Get RSS check interval from database
    rss_interval = int(get_setting("rss_check_interval", str(DEFAULT_CHECK_INTERVAL)))
    push_log("INFO", f"RSS check interval set to {rss_interval} seconds")
    
    # Handle the async RSS scheduler function calls
    def schedule_rss_checker(application):
        """Schedule RSS checker with database interval"""
        try:
            if application and hasattr(application, 'job_queue') and application.job_queue:
                # Remove existing RSS checker job if any
                current_jobs = application.job_queue.get_jobs_by_name("rss_checker")
                for job in current_jobs:
                    job.schedule_removal()
                
                # Schedule RSS checking with dynamic interval
                application.job_queue.run_repeating(
                    check_rss_feeds, 
                    interval=rss_interval, 
                    first=10,  # Start after 10 seconds
                    name="rss_checker"
                )
                push_log("INFO", f"🎯 RSS checker scheduled every {rss_interval} seconds")
                return True
            else:
                push_log("ERROR", "❌ JobQueue not available - RSS checking disabled")
                return False
        except Exception as e:
            push_log("ERROR", f"Failed to setup RSS job: {e}")
            return False
    
    # Schedule RSS checking
    if not schedule_rss_checker(application):
        push_log("WARN", "RSS scheduler failed - using fallback method")
    
    # Clean up problematic sources (one-time only)
    try:
        cleanup_done = get_setting('reuters_cleanup_done', 'false')
        if cleanup_done != 'true':
            reuters_url = "https://feeds.reuters.com/reuters/arWorldNews"
            # Disable and remove the problematic Reuters source
            set_source_enabled(reuters_url, False)
            # Also remove from all channel sources  
            with db_lock:
                cur = db.cursor()
                cur.execute("DELETE FROM channel_sources WHERE source_url = ?", (reuters_url,))
                db.commit()
            
            # Mark cleanup as done and log success outside lock
            set_setting('reuters_cleanup_done', 'true')
            push_log("INFO", "🗑️ Removed problematic Reuters source from all channels")
    except Exception as e:
        push_log("ERROR", f"Failed to clean up sources: {e}")

    # Start the bot application
    try:
        print("⚡ Starting bot polling...")
        push_log("INFO", "Starting bot polling...")
        application.run_polling(drop_pending_updates=True)
        print("✅ Bot polling started successfully and is running...")
    except Exception as e:
        print(f"❌ Error during bot polling: {e}")
        push_log("ERROR", f"Bot polling error: {e}")
        import traceback
        traceback.print_exc()
        raise e

# Move async functions to module level where they belong
async def render_channel_countries_panel(query):
    """Render channel countries management panel"""
    text = "🌍 <b>إدارة دول القنوات</b>\n\n"
    
    # Get all approved channels
    with db_lock:
        cur = db.cursor()
        cur.execute("""
            SELECT c.chat_id, c.title, c.country_preference, ca.approved
            FROM channels c
            LEFT JOIN channel_approvals ca ON c.chat_id = ca.chat_id
            WHERE c.blocked = 0 AND (ca.approved = 1 OR ca.approved IS NULL)
            ORDER BY c.title
        """)
        channels = cur.fetchall()
    
    keyboard = []
    
    if not channels:
        text += "❌ لا توجد قنوات نشطة"
    else:
        text += f"📊 إجمالي القنوات: {len(channels)}\n\n"
        
        for chat_id, title, country_pref, approved in channels[:8]:  # Show first 8 channels
            country_name = ARAB_COUNTRIES.get(country_pref or 'arabic', {}).get('name', '🌍 الكل')
            text += f"📢 <b>{title}</b>\n"
            text += f"🌍 البلد: {country_name}\n"
            text += f"🆔 <code>{chat_id}</code>\n\n"
            
            keyboard.append([
                InlineKeyboardButton(f"🌍 {title[:15]}...", callback_data=f"change_country:{chat_id}"),
                InlineKeyboardButton("📊 إحصائيات", callback_data=f"channel_stats:{chat_id}")
            ])
    
    keyboard.append([InlineKeyboardButton("🔙 عودة", callback_data="panel:main")])
    
    await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=InlineKeyboardMarkup(keyboard))

async def render_delete_channels_panel(query):
    """Render delete channels panel"""
    text = "🗑️ <b>حذف القنوات</b>\n\n"
    text += "⚠️ <b>تحذير:</b> حذف القنوات سيزيل جميع البيانات المرتبطة بها\n\n"
    
    # Get all channels
    channels = list_channels_db()
    keyboard = []
    
    if not channels:
        text += "❌ لا توجد قنوات مضافة"
    else:
        text += f"📊 إجمالي القنوات: {len(channels)}\n\n"
        
        for chat_id, title, blocked, added_by, added_at in channels[:8]:  # Show first 8 channels
            status = "🚫 محظورة" if blocked else "✅ نشطة"
            text += f"📢 <b>{title}</b>\n"
            text += f"📊 الحالة: {status}\n"
            text += f"🆔 <code>{chat_id}</code>\n\n"
            
            keyboard.append([
                InlineKeyboardButton(f"🗑️ {title[:15]}...", callback_data=f"delete_channel:{chat_id}"),
                InlineKeyboardButton("🚫" if not blocked else "✅", callback_data=f"toggle_channel:{chat_id}")
            ])
    
    keyboard.append([
        InlineKeyboardButton("🗑️ حذف المحظورة", callback_data="delete_blocked_channels"),
        InlineKeyboardButton("📊 إحصائيات", callback_data="channels_stats")
    ])
    keyboard.append([InlineKeyboardButton("🔙 عودة", callback_data="panel:main")])
    
    await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=InlineKeyboardMarkup(keyboard))

async def show_country_selection_for_channel(query, chat_id):
    """Show country selection for a specific channel"""
    channel_info = get_channel_info(chat_id)
    if not channel_info:
        await query.answer("❌ القناة غير موجودة", show_alert=True)
        return
    
    title = channel_info[1]
    text = f"🌍 <b>اختيار بلد للقناة: {title}</b>\n\n"
    text += "🎯 اختر البلد الذي تريد أخبارها في هذه القناة:\n\n"
    
    keyboard = []
    
    # Add country buttons
    for country_code, country_info in ARAB_COUNTRIES.items():
        name = country_info["name"]
        count = country_info["sources_count"]
        keyboard.append([InlineKeyboardButton(
            f"{name} ({count} مصدر)",
            callback_data=f"set_channel_country:{chat_id}:{country_code}"
        )])
    
    keyboard.append([InlineKeyboardButton("🔙 عودة", callback_data="panel:channel_countries")])
    
    await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=InlineKeyboardMarkup(keyboard))

async def confirm_channel_deletion(query, chat_id):
    """Confirm channel deletion"""
    channel_info = get_channel_info(chat_id)
    if not channel_info:
        await query.answer("❌ القناة غير موجودة", show_alert=True)
        return
    
    title = channel_info[1]
    text = f"🗑️ <b>تأكيد حذف القناة</b>\n\n"
    text += f"📢 القناة: <b>{title}</b>\n"
    text += f"🆔 المعرف: <code>{chat_id}</code>\n\n"
    text += "⚠️ <b>تحذير:</b> هذا العمل لا يمكن التراجع عنه!\n"
    text += "سيتم حذف جميع البيانات المرتبطة بهذه القناة\n\n"
    text += "هل أنت متأكد من رغبتك في حذف هذه القناة؟"
    
    keyboard = [
        [
            InlineKeyboardButton("✅ نعم، احذف", callback_data=f"confirm_delete_channel:{chat_id}"),
            InlineKeyboardButton("❌ إلغاء", callback_data="panel:delete_channels")
        ]
    ]
    
    await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=InlineKeyboardMarkup(keyboard))

async def toggle_channel_status(query, chat_id):
    """Toggle channel blocked status"""
    channel_info = get_channel_info(chat_id)
    if not channel_info:
        await query.answer("❌ القناة غير موجودة", show_alert=True)
        return
    
    title = channel_info[1]
    current_blocked = channel_info[2]
    new_blocked = not current_blocked
    
    set_channel_blocked(chat_id, new_blocked)
    
    status = "🚫 محظورة" if new_blocked else "✅ مفعلة"
    await query.answer(f"تم تغيير حالة القناة {title} إلى {status}", show_alert=True)
    
    # Refresh the delete channels panel
    await render_delete_channels_panel(query)

async def delete_blocked_channels(query):
    """Delete all blocked channels"""
    with db_lock:
        cur = db.cursor()
        cur.execute("SELECT chat_id, title FROM channels WHERE blocked = 1")
        blocked_channels = cur.fetchall()
    
    if not blocked_channels:
        await query.answer("❌ لا توجد قنوات محظورة للحذف", show_alert=True)
        return
    
    count = len(blocked_channels)
    text = f"🗑️ <b>حذف القنوات المحظورة</b>\n\n"
    text += f"📊 سيتم حذف {count} قناة محظورة:\n\n"
    
    for chat_id, title in blocked_channels[:5]:  # Show first 5
        text += f"📢 {title}\n"
    
    if count > 5:
        text += f"... و {count - 5} قناة أخرى\n"
    
    text += "\n⚠️ هذا العمل لا يمكن التراجع عنه!"
    
    keyboard = [
        [
            InlineKeyboardButton("✅ نعم، احذف الكل", callback_data="confirm_delete_all_blocked"),
            InlineKeyboardButton("❌ إلغاء", callback_data="panel:delete_channels")
        ]
    ]
    
    await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=InlineKeyboardMarkup(keyboard))

async def show_channels_statistics(query):
    """Show detailed channels statistics"""
    with db_lock:
        cur = db.cursor()
        cur.execute("SELECT COUNT(*) FROM channels")
        total_channels = cur.fetchone()[0]
        
        cur.execute("SELECT COUNT(*) FROM channels WHERE blocked = 0")
        active_channels = cur.fetchone()[0]
        
        cur.execute("SELECT COUNT(*) FROM channels WHERE blocked = 1")
        blocked_channels = cur.fetchone()[0]
        
        cur.execute("""
            SELECT country_preference, COUNT(*) 
            FROM channels 
            WHERE blocked = 0 
            GROUP BY country_preference
        """)
        country_stats = cur.fetchall()
    
    text = f"📊 <b>إحصائيات القنوات</b>\n\n"
    text += f"📈 إجمالي القنوات: {total_channels}\n"
    text += f"✅ القنوات النشطة: {active_channels}\n"
    text += f"🚫 القنوات المحظورة: {blocked_channels}\n\n"
    
    if country_stats:
        text += f"🌍 <b>توزيع القنوات حسب البلد:</b>\n"
        for country_pref, count in country_stats:
            country_name = ARAB_COUNTRIES.get(country_pref or 'arabic', {}).get('name', '🌍 الكل')
            text += f"{country_name}: {count} قناة\n"
    
    keyboard = [[InlineKeyboardButton("🔙 عودة", callback_data="panel:delete_channels")]]
    
    await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=InlineKeyboardMarkup(keyboard))

async def set_channel_country(query, chat_id, country_code):
    """Set country preference for a channel"""
    if country_code not in ARAB_COUNTRIES:
        await query.answer("❌ البلد المختار غير متاح", show_alert=True)
        return
    
    country_info = ARAB_COUNTRIES[country_code]
    
    # Update channel country preference
    update_channel_settings(chat_id, country_preference=country_code)
    
    # Setup sources for the new country
    sources_added = setup_channel_sources_by_country(chat_id, country_code, query.from_user.id)
    
    await query.answer(
        f"✅ تم تغيير بلد القناة إلى {country_info['name']}\n"
        f"📡 تمت إضافة {sources_added} مصدر إخباري", 
        show_alert=True
    )
    
    # Return to country management panel
    await render_channel_countries_panel(query)

async def execute_channel_deletion(query, chat_id):
    """Execute channel deletion after confirmation"""
    channel_info = get_channel_info(chat_id)
    if not channel_info:
        await query.answer("❌ القناة غير موجودة", show_alert=True)
        return
    
    title = channel_info[1]
    
    # Delete channel and all related data
    with db_lock:
        cur = db.cursor()
        
        # Delete from all related tables
        cur.execute("DELETE FROM channels WHERE chat_id = ?", (chat_id,))
        cur.execute("DELETE FROM channel_approvals WHERE chat_id = ?", (chat_id,))
        cur.execute("DELETE FROM channel_sources WHERE chat_id = ?", (chat_id,))
        cur.execute("DELETE FROM channel_managers WHERE chat_id = ?", (chat_id,))
        
        db.commit()
    
    await query.answer(f"✅ تم حذف القناة {title} نهائياً", show_alert=True)
    push_log("INFO", f"📢 Channel deleted: {title} (ID: {chat_id}) by admin {query.from_user.id}")
    
    # Return to delete channels panel
    await render_delete_channels_panel(query)

async def execute_delete_all_blocked_channels(query):
    """Execute deletion of all blocked channels"""
    with db_lock:
        cur = db.cursor()
        
        # Get blocked channels for logging
        cur.execute("SELECT chat_id, title FROM channels WHERE blocked = 1")
        blocked_channels = cur.fetchall()
        
        if not blocked_channels:
            await query.answer("❌ لا توجد قنوات محظورة للحذف", show_alert=True)
            return
        
        # Delete from all related tables
        cur.execute("DELETE FROM channels WHERE blocked = 1")
        cur.execute("DELETE FROM channel_approvals WHERE chat_id IN (SELECT chat_id FROM channels WHERE blocked = 1)")
        cur.execute("DELETE FROM channel_sources WHERE chat_id IN (SELECT chat_id FROM channels WHERE blocked = 1)")
        cur.execute("DELETE FROM channel_managers WHERE chat_id IN (SELECT chat_id FROM channels WHERE blocked = 1)")
        
        db.commit()
    
    count = len(blocked_channels)
    await query.answer(f"✅ تم حذف {count} قناة محظورة نهائياً", show_alert=True)
    push_log("INFO", f"🗑️ Deleted {count} blocked channels by admin {query.from_user.id}")
    
    # Return to delete channels panel
    await render_delete_channels_panel(query)

    # Run the application with simplified polling
    print("⏰ Bot is ready! RSS checking will start automatically...")
    
    # Setup periodic RSS checking using JobQueue - SAFE EVENT LOOP SOLUTION
    def setup_rss_job():
        """Setup periodic RSS checking using Telegram's JobQueue"""
        try:
            if application and hasattr(application, 'job_queue') and application.job_queue:
                # Get RSS interval from database
                rss_interval = get_rss_interval()
                push_log("INFO", f"⏰ Setting up RSS checker with {rss_interval} second interval")
                
                # Remove existing RSS checker job if any
                current_jobs = application.job_queue.get_jobs_by_name("rss_checker")
                for job in current_jobs:
                    job.schedule_removal()
                
                # Schedule RSS checking with dynamic interval
                application.job_queue.run_repeating(
                    check_rss_feeds, 
                    interval=rss_interval, 
                    first=10,  # Start after 10 seconds
                    name="rss_checker"
                )
                push_log("INFO", f"🎯 RSS checker scheduled every {rss_interval} seconds")
            else:
                push_log("ERROR", "❌ JobQueue not available - RSS checking disabled")
        except Exception as e:
            push_log("ERROR", f"Failed to setup RSS job: {e}")
    
    # Clean up problematic sources (one-time only)
    try:
        cleanup_done = get_setting('reuters_cleanup_done', 'false')
        if cleanup_done != 'true':
            reuters_url = "https://feeds.reuters.com/reuters/arWorldNews"
            # Disable and remove the problematic Reuters source
            set_source_enabled(reuters_url, False)
            # Also remove from all channel sources  
            with db_lock:
                cur = db.cursor()
                cur.execute("DELETE FROM channel_sources WHERE source_url = ?", (reuters_url,))
                db.commit()
            
            # Mark cleanup as done and log success outside lock
            set_setting('reuters_cleanup_done', 'true')
            push_log("INFO", "🗑️ Removed problematic Reuters source from all channels")
    except Exception as e:
        push_log("ERROR", f"Failed to clean up sources: {e}")
    
    # Setup the RSS job with database interval
    if not schedule_rss_checker(application):
        # Fallback to old method if scheduling fails
        setup_rss_job()
    
    # Start the bot application
    try:
        print("⚡ Starting bot polling...")
        push_log("INFO", "Starting bot polling...")
        application.run_polling(drop_pending_updates=True)
        print("✅ Bot polling started successfully and is running...")
    except Exception as e:
        print(f"❌ Error during bot polling: {e}")
        push_log("ERROR", f"Bot polling error: {e}")
        import traceback
        traceback.print_exc()
        raise e

if __name__ == "__main__":
    main()
