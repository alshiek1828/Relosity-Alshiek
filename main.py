import os
import json
import logging
import asyncio
import subprocess
import sys
from datetime import datetime
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, ReplyKeyboardMarkup, KeyboardButton
from telegram.ext import Application, CommandHandler, MessageHandler, CallbackQueryHandler, ContextTypes, filters, ConversationHandler
from telegram.constants import ParseMode

logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    level=logging.INFO
)
logger = logging.getLogger(__name__)

# ==================== إعدادات المصنع ====================
FACTORY_TOKEN = '8014292247:AAGjA-9hydrUd1ng17a5rvDoGUwfFMRcQWU'
FACTORY_OWNER_ID = 7124431342
FACTORY_OWNER_USERNAME = '@HNR55'
FACTORY_SOURCE_CHANNEL = 'https://t.me/smarts_site'

FACTORY_DATA_FILE = 'factory_data.json'
FACTORY_ADMINS_KEY = 'factory_admins'
RUNNING_BOTS_KEY = 'running_bots'

# حالات المحادثة للمصنع
NEWBOT_OWNER_ID, NEWBOT_TOKEN, NEWBOT_NAME, NEWBOT_CHANNEL, ADD_OWNER_ID, REMOVE_OWNER_ID = range(6)

# ==================== دوال المصنع ====================
def load_factory_data():
    if os.path.exists(FACTORY_DATA_FILE):
        with open(FACTORY_DATA_FILE, 'r', encoding='utf-8') as f:
            return json.load(f)
    return {
        FACTORY_ADMINS_KEY: [],
        RUNNING_BOTS_KEY: []
    }

def save_factory_data(data):
    with open(FACTORY_DATA_FILE, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

factory_data = load_factory_data()

def is_factory_admin(user_id: int) -> bool:
    return user_id == FACTORY_OWNER_ID or user_id in factory_data[FACTORY_ADMINS_KEY]

async def factory_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_user or not update.message:
        return
    
    text = f"""
🏭 <b>مرحباً بك في مصنع بوتات التواصل!</b>

هذا المصنع يتيح لك إنشاء بوت تواصل خاص بك بسهولة.

<b>📋 الأوامر المتاحة:</b>
• /start - عرض هذه الرسالة
• /newbot - إنشاء بوت تواصل جديد (للمالك والأدمن)
• /addadmin - إضافة أدمن جديد (للمالك فقط)
• /mybots - عرض بوتاتي (للمالك والأدمن)

<b>👨‍💼 المالك:</b> {FACTORY_OWNER_USERNAME}
<b>📢 قناة السورس:</b> {FACTORY_SOURCE_CHANNEL}

━━━━━━━━━━━━━━━
💡 لإنشاء بوتك الخاص، تواصل مع المالك!
    """
    
    await update.message.reply_text(text, parse_mode=ParseMode.HTML)

async def factory_newbot_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_user or not update.message:
        return ConversationHandler.END
    
    user_id = update.effective_user.id
    
    if not is_factory_admin(user_id):
        await update.message.reply_text("⛔ عذراً، هذا الأمر للمالك والأدمن فقط!")
        return ConversationHandler.END
    
    context.user_data['new_bot_owner_ids'] = []
    
    await update.message.reply_text(
        "🤖 <b>إنشاء بوت تواصل جديد</b>\n\n"
        "أرسل <b>OWNER_IDs</b> (يمكنك إرسال أكثر من ID مفصولين بفاصلة):\n"
        "(مثال: 123456789 أو 123456789,987654321)\n\n"
        "أو /cancel للإلغاء",
        parse_mode=ParseMode.HTML
    )
    return NEWBOT_OWNER_ID

async def factory_newbot_owner_id(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message or not update.message.text:
        return NEWBOT_OWNER_ID
    
    owner_ids_text = update.message.text.strip()
    owner_ids = [id.strip() for id in owner_ids_text.replace(',', ' ').split()]
    
    valid_ids = []
    for owner_id in owner_ids:
        if not owner_id.isdigit():
            await update.message.reply_text(f"❌ {owner_id} ليس رقماً صحيحاً!\nأرسل IDs صحيحة:")
            return NEWBOT_OWNER_ID
        valid_ids.append(int(owner_id))
    
    if not valid_ids:
        await update.message.reply_text("❌ يجب إرسال ID واحد على الأقل!")
        return NEWBOT_OWNER_ID
    
    context.user_data['new_bot_owner_ids'] = valid_ids
    
    await update.message.reply_text(
        f"✅ تم حفظ {len(valid_ids)} OWNER_ID(s)!\n\n"
        "الآن أرسل <b>BOT_TOKEN</b> الخاص بالبوت:\n"
        "(مثال: 1234567890:ABCdefGHIjklMNOpqrsTUVwxyz)\n\n"
        "أو /cancel للإلغاء",
        parse_mode=ParseMode.HTML
    )
    return NEWBOT_TOKEN

async def factory_newbot_token(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message or not update.message.text:
        return NEWBOT_TOKEN
    
    bot_token = update.message.text.strip()
    
    if ':' not in bot_token:
        await update.message.reply_text("❌ BOT_TOKEN غير صحيح!\nأرسل التوكن الصحيح:")
        return NEWBOT_TOKEN
    
    context.user_data['new_bot_token'] = bot_token
    
    await update.message.reply_text(
        "✅ تم حفظ BOT_TOKEN!\n\n"
        "الآن أرسل <b>OWNER_NAME</b> (اسم مالك البوت):\n"
        "(مثال: أحمد)\n\n"
        "أو /cancel للإلغاء",
        parse_mode=ParseMode.HTML
    )
    return NEWBOT_NAME

async def factory_newbot_name(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message or not update.message.text:
        return NEWBOT_NAME
    
    owner_name = update.message.text.strip()
    context.user_data['new_bot_owner_name'] = owner_name
    
    await update.message.reply_text(
        "✅ تم حفظ OWNER_NAME!\n\n"
        "أخيراً، أرسل <b>CHANNEL_LINK</b> (رابط قناة المالك):\n"
        "(مثال: https://t.me/channel_name)\n\n"
        "أو أرسل /skip لتخطي رابط القناة\n"
        "أو /cancel للإلغاء",
        parse_mode=ParseMode.HTML
    )
    return NEWBOT_CHANNEL

async def factory_newbot_channel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message or not update.message.text:
        return NEWBOT_CHANNEL
    
    text = update.message.text.strip()
    channel_link = None if text == '/skip' else text
    
    owner_ids = context.user_data['new_bot_owner_ids']
    bot_token = context.user_data['new_bot_token']
    owner_name = context.user_data['new_bot_owner_name']
    
    bot_info = {
        'owner_ids': owner_ids,
        'bot_token': bot_token,
        'owner_name': owner_name,
        'channel_link': channel_link,
        'created_by': update.effective_user.id,
        'created_at': str(datetime.now())
    }
    
    factory_data[RUNNING_BOTS_KEY].append(bot_info)
    save_factory_data(factory_data)
    
    # تشغيل البوت في subprocess
    success = run_contact_bot_in_subprocess(owner_ids, bot_token, owner_name, channel_link)
    
    if success:
        response = (
            "✅ <b>تم إنشاء وتشغيل البوت بنجاح!</b>\n\n"
            f"👤 OWNER_IDs: <code>{', '.join(map(str, owner_ids))}</code>\n"
            f"👨‍💼 OWNER_NAME: {owner_name}\n"
        )
        if channel_link:
            response += f"📢 CHANNEL_LINK: {channel_link}\n"
        response += "\n🚀 البوت يعمل الآن في الخلفية!"
        
        await update.message.reply_text(response, parse_mode=ParseMode.HTML)
    else:
        await update.message.reply_text(
            "⚠️ <b>تم حفظ البوت لكن فشل تشغيله!</b>\n\n"
            "يرجى المحاولة مرة أخرى أو التواصل مع المطور.",
            parse_mode=ParseMode.HTML
        )
    
    context.user_data.clear()
    return ConversationHandler.END

async def factory_cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.message:
        await update.message.reply_text("❌ تم إلغاء العملية.")
    context.user_data.clear()
    return ConversationHandler.END

async def factory_addadmin(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_user or not update.message:
        return
    
    user_id = update.effective_user.id
    
    if user_id != FACTORY_OWNER_ID:
        await update.message.reply_text("⛔ هذا الأمر للمالك فقط!")
        return
    
    if not context.args or not context.args[0].isdigit():
        await update.message.reply_text(
            "❌ الاستخدام الصحيح:\n"
            "/addadmin <ID>\n\n"
            "مثال: /addadmin 123456789"
        )
        return
    
    admin_id = int(context.args[0])
    
    if admin_id in factory_data[FACTORY_ADMINS_KEY]:
        await update.message.reply_text("⚠️ هذا المستخدم أدمن بالفعل!")
        return
    
    factory_data[FACTORY_ADMINS_KEY].append(admin_id)
    save_factory_data(factory_data)
    
    await update.message.reply_text(
        f"✅ تم إضافة الأدمن بنجاح!\n"
        f"🆔 ID: <code>{admin_id}</code>\n\n"
        f"الآن يمكنه استخدام /newbot لإنشاء بوتات.",
        parse_mode=ParseMode.HTML
    )

async def factory_mybots(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_user or not update.message:
        return
    
    user_id = update.effective_user.id
    
    if not is_factory_admin(user_id):
        await update.message.reply_text("⛔ هذا الأمر للمالك والأدمن فقط!")
        return
    
    user_bots = [bot for bot in factory_data[RUNNING_BOTS_KEY] if bot['created_by'] == user_id or user_id == FACTORY_OWNER_ID]
    
    if not user_bots:
        await update.message.reply_text("📭 ليس لديك أي بوتات حالياً.")
        return
    
    text = "🤖 <b>بوتاتك المسجلة:</b>\n\n"
    for i, bot in enumerate(user_bots, 1):
        text += f"{i}. 👤 {bot['owner_name']}\n"
        owner_ids = bot.get('owner_ids', [bot.get('owner_id')] if bot.get('owner_id') else [])
        text += f"   🆔 IDs: <code>{', '.join(map(str, owner_ids))}</code>\n"
        if bot.get('channel_link'):
            text += f"   📢 القناة: {bot['channel_link']}\n"
        text += f"   📅 تاريخ الإنشاء: {bot['created_at'][:10]}\n\n"
    
    await update.message.reply_text(text, parse_mode=ParseMode.HTML)

# ==================== كود بوت التواصل الأصلي ====================
# الآن سنحول كل الكود إلى دالة تقبل المعلومات كـ parameters

def create_contact_bot_handlers(OWNER_IDS, BOT_TOKEN, OWNER_NAME, CHANNEL_LINK):
    """إنشاء handlers لبوت التواصل بمعلومات محددة"""
    
    # دعم النظام القديم (owner_id واحد) والجديد (owner_ids متعددة)
    if not isinstance(OWNER_IDS, list):
        OWNER_IDS = [OWNER_IDS]
    
    PRIMARY_OWNER_ID = OWNER_IDS[0]
    DATA_FILE = f'bot_data_{PRIMARY_OWNER_ID}.json'
    STATS_FILE = f'stats_{PRIMARY_OWNER_ID}.json'
    
    REPLY_STATE, BROADCAST_STATE, WELCOME_STATE, ADD_ADMIN_STATE, REMOVE_ADMIN_STATE, BAN_STATE, UNBAN_STATE, ADD_VIP_STATE, REMOVE_VIP_STATE, ADD_WARNING_STATE, REMOVE_WARNING_STATE, ADMIN_PERMISSIONS_STATE, ADD_CHANNEL_STATE, REMOVE_CHANNEL_STATE = range(14)
    
    PERMISSION_KEYS = {
        'manage_users': '🚫 إدارة المستخدمين (حظر/فك حظر)',
        'manage_vip': '⭐ إدارة VIP',
        'manage_warnings': '⚠️ إدارة التحذيرات',
        'manage_admins': '👥 إدارة الإداريين',
        'broadcast': '📢 البث الجماعي',
        'view_stats': '📊 عرض الإحصائيات',
        'auto_replies': '🤖 الردود التلقائية',
        'welcome_msg': '📝 رسالة الترحيب',
        'maintenance': '🔧 وضع الصيانة',
        'reply_messages': '💬 الرد على الرسائل'
    }
    
    def load_data():
        if os.path.exists(DATA_FILE):
            with open(DATA_FILE, 'r', encoding='utf-8') as f:
                data = json.load(f)
                
                if not data.get('data_version'):
                    data['data_version'] = 1
                    
                if data.get('data_version') == 1:
                    if isinstance(data.get('admins'), list) and len(data['admins']) > 0 and isinstance(data['admins'][0], str):
                        old_admins = data['admins']
                        data['admins'] = []
                        for admin_id in old_admins:
                            user_info = data['users'].get(admin_id, {})
                            data['admins'].append({
                                'user_id': admin_id,
                                'username': user_info.get('username', 'لا يوجد'),
                                'full_access': False,
                                'permissions': {
                                    'manage_users': True,
                                    'manage_vip': True,
                                    'manage_warnings': True,
                                    'manage_admins': False,
                                    'broadcast': False,
                                    'view_stats': True,
                                    'auto_replies': False,
                                    'welcome_msg': False,
                                    'maintenance': False,
                                    'reply_messages': True
                                }
                            })
                        data['data_version'] = 2
                        save_data(data)
                        logger.info(f"[Bot {PRIMARY_OWNER_ID}] Migrated {len(old_admins)} admins to new permission system")
                
                return data
                
        return {
            'data_version': 2,
            'users': {},
            'admins': [],
            'banned': [],
            'vip': [],
            'messages': {},
            'warnings': {},
            'auto_reply': {},
            'welcome_msg': 'مرحباً بك! 👋\nيمكنك الآن إرسال رسالتك للمالك',
            'welcome_enabled': True,
            'maintenance': False,
            'replies_enabled': True,
            'force_subscribe': {
                'enabled': False,
                'channels': []
            }
        }
    
    def save_data(data):
        with open(DATA_FILE, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    
    def load_stats():
        if os.path.exists(STATS_FILE):
            with open(STATS_FILE, 'r', encoding='utf-8') as f:
                return json.load(f)
        return {
            'total_messages': 0,
            'total_users': 0,
            'messages_today': 0,
            'last_reset': str(datetime.now().date())
        }
    
    def save_stats(stats):
        with open(STATS_FILE, 'w', encoding='utf-8') as f:
            json.dump(stats, f, ensure_ascii=False, indent=2)
    
    bot_data = load_data()
    stats = load_stats()
    
    async def resolve_user_identifier(identifier: str, context: ContextTypes.DEFAULT_TYPE):
        original_identifier = identifier.strip()
        
        if original_identifier.isdigit():
            return original_identifier
        
        clean_identifier = original_identifier
        if clean_identifier.startswith('@'):
            clean_identifier = clean_identifier[1:]
        
        if clean_identifier.startswith('https://t.me/'):
            clean_identifier = clean_identifier.replace('https://t.me/', '')
        elif clean_identifier.startswith('t.me/'):
            clean_identifier = clean_identifier.replace('t.me/', '')
        
        for user_id, user_info in bot_data['users'].items():
            if user_info.get('username', '').lower() == clean_identifier.lower():
                return user_id
        
        try:
            chat = await context.bot.get_chat('@' + clean_identifier)
            return str(chat.id)
        except Exception as e:
            logger.error(f"[Bot {PRIMARY_OWNER_ID}] Failed to resolve user identifier '{original_identifier}': {e}")
            pass
        
        return None
    
    async def fetch_user_info(user_id: str, context: ContextTypes.DEFAULT_TYPE, from_update: Update = None):
        if from_update and from_update.message and from_update.message.forward_from:
            forwarded_user = from_update.message.forward_from
            user_info = {
                'name': forwarded_user.full_name or forwarded_user.first_name or 'مجهول',
                'username': forwarded_user.username or 'لا يوجد',
                'join_date': str(datetime.now()),
                'message_count': 0
            }
            if str(user_id) not in bot_data['users']:
                bot_data['users'][str(user_id)] = user_info
            else:
                bot_data['users'][str(user_id)]['name'] = user_info['name']
                bot_data['users'][str(user_id)]['username'] = user_info['username']
            save_data(bot_data)
            return user_info
        
        try:
            chat = await context.bot.get_chat(int(user_id))
            user_info = {
                'name': chat.full_name or chat.first_name or f'User_{user_id[:8]}',
                'username': chat.username or 'لا يوجد',
                'join_date': str(datetime.now()),
                'message_count': 0
            }
            
            if str(user_id) not in bot_data['users']:
                bot_data['users'][str(user_id)] = user_info
            else:
                bot_data['users'][str(user_id)]['name'] = user_info['name']
                bot_data['users'][str(user_id)]['username'] = user_info['username']
            
            save_data(bot_data)
            return user_info
        except Exception as e:
            logger.info(f"[Bot {PRIMARY_OWNER_ID}] Could not fetch user info for {user_id}, user hasn't interacted with bot: {e}")
            if str(user_id) in bot_data['users']:
                return bot_data['users'][str(user_id)]
            
            placeholder_info = {
                'name': f'User_{user_id[:8]}',
                'username': 'لا يوجد',
                'join_date': str(datetime.now()),
                'message_count': 0
            }
            bot_data['users'][str(user_id)] = placeholder_info
            save_data(bot_data)
            return placeholder_info
    
    def is_banned(user_id: int) -> bool:
        return str(user_id) in bot_data['banned']
    
    async def check_user_subscribed(user_id: int, context: ContextTypes.DEFAULT_TYPE):
        if is_owner(user_id):
            return True, None
        
        if not bot_data.get('force_subscribe', {}).get('enabled', False):
            return True, None
        
        channels = bot_data.get('force_subscribe', {}).get('channels', [])
        if not channels:
            return True, None
        
        not_subscribed = []
        for channel in channels:
            try:
                member = await context.bot.get_chat_member(channel['id'], user_id)
                if member.status in ['left', 'kicked']:
                    not_subscribed.append(channel)
            except Exception as e:
                logger.error(f"[Bot {PRIMARY_OWNER_ID}] Error checking subscription for channel {channel.get('name', channel['id'])}: {e}")
                not_subscribed.append(channel)
        
        if not_subscribed:
            return False, not_subscribed
        return True, None
    
    async def send_force_subscribe_message(update: Update, not_subscribed_channels: list):
        keyboard = []
        for channel in not_subscribed_channels:
            channel_name = channel.get('username', channel['name'])
            if channel.get('username'):
                keyboard.append([InlineKeyboardButton(f"📺 {channel_name}", url=f"https://t.me/{channel['username'].replace('@', '')}")])
        
        text = "⚠️ <b>يجب الاشتراك في القنوات التالية أولاً:</b>\n\n"
        text += "\n".join([f"📺 {ch.get('username', ch['name'])}" for ch in not_subscribed_channels])
        text += "\n\n<i>بعد الاشتراك، أرسل /start للبدء</i>"
        
        if update.message:
            await update.message.reply_text(
                text,
                reply_markup=InlineKeyboardMarkup(keyboard),
                parse_mode=ParseMode.HTML
            )
        elif update.callback_query:
            await update.callback_query.message.reply_text(
                text,
                reply_markup=InlineKeyboardMarkup(keyboard),
                parse_mode=ParseMode.HTML
            )
    
    def get_admin_record(user_id: int):
        if is_owner(user_id):
            return {
                'user_id': str(user_id),
                'username': OWNER_NAME,
                'full_access': True,
                'is_owner': True,
                'permissions': {key: True for key in PERMISSION_KEYS.keys()}
            }
        
        for admin in bot_data['admins']:
            if str(admin['user_id']) == str(user_id):
                return admin
        return None
    
    def is_owner(user_id: int) -> bool:
        return user_id in OWNER_IDS
    
    def is_admin(user_id: int) -> bool:
        if is_owner(user_id):
            return True
        return any(str(admin['user_id']) == str(user_id) for admin in bot_data['admins'])
    
    def has_permission(user_id: int, permission: str) -> bool:
        admin_record = get_admin_record(user_id)
        if not admin_record:
            return False
        
        if admin_record.get('full_access') or admin_record.get('is_owner'):
            return True
        
        return admin_record.get('permissions', {}).get(permission, False)
    
    def is_vip(user_id: int) -> bool:
        return str(user_id) in bot_data['vip']
    
    def format_user_link(user_id: str, name: str = None, username: str = None) -> str:
        if not name:
            user_info = bot_data['users'].get(user_id, {})
            name = user_info.get('name', 'مجهول')
            username = user_info.get('username', 'لا يوجد')
        
        link = f'<a href="tg://openmessage?user_id={user_id}">{name}</a>'
        if username and username != 'لا يوجد':
            return f'{link} (@{username})'
        return link
    
    async def owner_panel(update: Update, context: ContextTypes.DEFAULT_TYPE):
        user_id = update.effective_user.id if update.effective_user else 0
        
        if not is_owner(user_id):
            if update.message:
                await update.message.reply_text("⛔ عذراً، هذا الأمر للمالك فقط!")
            return
        
        keyboard = [
            [
                InlineKeyboardButton("📊 الإحصائيات", callback_data="stats"),
                InlineKeyboardButton("👥 المستخدمين", callback_data="users_list")
            ],
            [
                InlineKeyboardButton("📢 إذاعة رسالة", callback_data="broadcast"),
                InlineKeyboardButton("📨 الرسائل المعلقة", callback_data="pending_msgs")
            ],
            [
                InlineKeyboardButton("🔨 الإداريين", callback_data="admins_panel"),
                InlineKeyboardButton("🚫 المحظورين", callback_data="banned_list")
            ],
            [
                InlineKeyboardButton("⭐ VIP", callback_data="vip_panel")
            ],
            [
                InlineKeyboardButton("⚙️ الإعدادات", callback_data="settings"),
                InlineKeyboardButton("🔧 الصيانة", callback_data="maintenance")
            ],
            [
                InlineKeyboardButton("📝 رسالة الترحيب", callback_data="welcome_msg"),
                InlineKeyboardButton("⚠️ التحذيرات", callback_data="warnings_panel")
            ],
            [
                InlineKeyboardButton("📺 القنوات الإجبارية", callback_data="force_subscribe_panel")
            ],
            [
                InlineKeyboardButton("📤 تصدير البيانات", callback_data="export_data"),
                InlineKeyboardButton("📈 تقرير مفصل", callback_data="detailed_report")
            ]
        ]
        
        reply_markup = InlineKeyboardMarkup(keyboard)
        
        owner_ids_text = ', '.join([f'<code>{oid}</code>' for oid in OWNER_IDS])
        text = f"""
🎛️ <b>لوحة تحكم البوت</b>

👤 المالك: {OWNER_NAME}
🆔 IDs: {owner_ids_text}
"""
        if CHANNEL_LINK:
            text += f"📢 القناة: {CHANNEL_LINK}\n"
        
        text += """
━━━━━━━━━━━━━━━
اختر من القائمة أدناه:
        """
        
        if update.callback_query:
            await update.callback_query.edit_message_text(text, reply_markup=reply_markup, parse_mode=ParseMode.HTML)
        elif update.message:
            await update.message.reply_text(text, reply_markup=reply_markup, parse_mode=ParseMode.HTML)
    
    async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not update.effective_user or not update.message:
            return
            
        user = update.effective_user
        user_id = user.id
        
        if is_banned(user_id):
            await update.message.reply_text("🚫 أنت محظور من استخدام البوت!")
            return
        
        if bot_data['maintenance'] and not is_owner(user_id):
            await update.message.reply_text("🔧 البوت في وضع الصيانة حالياً")
            return
        
        is_subscribed, not_subscribed_channels = await check_user_subscribed(user_id, context)
        if not is_subscribed and not_subscribed_channels:
            await send_force_subscribe_message(update, not_subscribed_channels)
            return
        
        is_new_user = str(user_id) not in bot_data['users']
        
        if is_new_user:
            bot_data['users'][str(user_id)] = {
                'name': user.full_name,
                'username': user.username or 'لا يوجد',
                'join_date': str(datetime.now()),
                'message_count': 0
            }
            save_data(bot_data)
            stats['total_users'] += 1
            save_stats(stats)
        
        if is_owner(user_id):
            await owner_panel(update, context)
            return
        
        keyboard = [
            [KeyboardButton("📨 إرسال رسالة")],
            [KeyboardButton("ℹ️ معلومات")]
        ]
        reply_markup = ReplyKeyboardMarkup(keyboard, resize_keyboard=True)
        
        if is_new_user and bot_data.get('welcome_enabled', True):
            welcome_text = f"""
{bot_data['welcome_msg']}

━━━━━━━━━━━━━━━
👤 اسمك: {user.full_name}
🆔 ID: <code>{user_id}</code>
"""
            if CHANNEL_LINK:
                welcome_text += f"\n📢 قناة المالك: {CHANNEL_LINK}"
            
            await update.message.reply_text(welcome_text, reply_markup=reply_markup, parse_mode=ParseMode.HTML)
        else:
            simple_text = f"""
👋 مرحباً {user.full_name}!

يمكنك إرسال رسالتك للمالك من خلال الأزرار أدناه.
"""
            if CHANNEL_LINK:
                simple_text += f"\n📢 قناة المالك: {CHANNEL_LINK}"
            
            await update.message.reply_text(simple_text, reply_markup=reply_markup, parse_mode=ParseMode.HTML)
    
    async def show_stats(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not update.callback_query:
            return
            
        query = update.callback_query
        await query.answer()
        
        today = str(datetime.now().date())
        if stats['last_reset'] != today:
            stats['messages_today'] = 0
            stats['last_reset'] = today
            save_stats(stats)
        
        text = f"""
📊 <b>إحصائيات البوت</b>

👥 إجمالي المستخدمين: {len(bot_data['users'])}
📨 إجمالي الرسائل: {stats['total_messages']}
📩 رسائل اليوم: {stats['messages_today']}

🔨 عدد الإداريين: {len(bot_data['admins'])}
🚫 المحظورين: {len(bot_data['banned'])}
⭐ VIP: {len(bot_data['vip'])}

📅 آخر تحديث: {datetime.now().strftime('%Y-%m-%d %H:%M')}
        """
        
        keyboard = [[InlineKeyboardButton("🔙 رجوع", callback_data="main_panel")]]
        await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode=ParseMode.HTML)
    
    async def users_list(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not update.callback_query:
            return
            
        query = update.callback_query
        await query.answer()
        
        keyboard = [
            [
                InlineKeyboardButton("📋 قائمة كاملة", callback_data="full_users_list"),
                InlineKeyboardButton("🆕 الجدد", callback_data="new_users")
            ],
            [
                InlineKeyboardButton("💬 الأكثر نشاطاً", callback_data="active_users"),
                InlineKeyboardButton("😴 غير نشط", callback_data="inactive_users")
            ],
            [InlineKeyboardButton("🔙 رجوع", callback_data="main_panel")]
        ]
        
        text = f"👥 <b>إدارة المستخدمين</b>\n\nإجمالي: {len(bot_data['users'])} مستخدم"
        await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode=ParseMode.HTML)
    
    async def full_users_list(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not update.callback_query:
            return
            
        query = update.callback_query
        await query.answer()
        
        users_text = ""
        for user_id, user_info in list(bot_data['users'].items())[:20]:
            users_text += f"• {user_info['name']} - <code>{user_id}</code>\n"
        
        if not users_text:
            users_text = "لا يوجد مستخدمين"
        
        keyboard = [[InlineKeyboardButton("🔙 رجوع", callback_data="users_list")]]
        text = f"📋 <b>قائمة المستخدمين</b>\n\n{users_text}"
        await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode=ParseMode.HTML)
    
    async def new_users(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not update.callback_query:
            return
            
        query = update.callback_query
        await query.answer()
        
        sorted_users = sorted(bot_data['users'].items(), key=lambda x: x[1]['join_date'], reverse=True)[:10]
        users_text = ""
        for user_id, user_info in sorted_users:
            users_text += f"• {user_info['name']} - <code>{user_id}</code>\n"
        
        if not users_text:
            users_text = "لا يوجد مستخدمين"
        
        keyboard = [[InlineKeyboardButton("🔙 رجوع", callback_data="users_list")]]
        text = f"🆕 <b>المستخدمين الجدد</b>\n\n{users_text}"
        await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode=ParseMode.HTML)
    
    async def active_users(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not update.callback_query:
            return
            
        query = update.callback_query
        await query.answer()
        
        sorted_users = sorted(bot_data['users'].items(), key=lambda x: x[1].get('message_count', 0), reverse=True)[:10]
        users_text = ""
        for user_id, user_info in sorted_users:
            msg_count = user_info.get('message_count', 0)
            users_text += f"• {user_info['name']} - {msg_count} رسالة\n"
        
        if not users_text:
            users_text = "لا يوجد مستخدمين"
        
        keyboard = [[InlineKeyboardButton("🔙 رجوع", callback_data="users_list")]]
        text = f"💬 <b>الأكثر نشاطاً</b>\n\n{users_text}"
        await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode=ParseMode.HTML)
    
    async def inactive_users(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not update.callback_query:
            return
            
        query = update.callback_query
        await query.answer()
        
        sorted_users = sorted(bot_data['users'].items(), key=lambda x: x[1].get('message_count', 0))[:10]
        users_text = ""
        for user_id, user_info in sorted_users:
            msg_count = user_info.get('message_count', 0)
            users_text += f"• {user_info['name']} - {msg_count} رسالة\n"
        
        if not users_text:
            users_text = "لا يوجد مستخدمين"
        
        keyboard = [[InlineKeyboardButton("🔙 رجوع", callback_data="users_list")]]
        text = f"😴 <b>غير نشط</b>\n\n{users_text}"
        await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode=ParseMode.HTML)
    
    async def pending_msgs(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not update.callback_query:
            return
            
        query = update.callback_query
        await query.answer()
        
        pending = []
        for msg_id, msg_info in bot_data['messages'].items():
            if not msg_info.get('replied', False):
                pending.append((msg_id, msg_info))
        
        if not pending:
            text = "📭 <b>لا توجد رسائل معلقة</b>"
            keyboard = [[InlineKeyboardButton("🔙 رجوع", callback_data="main_panel")]]
        else:
            text = f"📨 <b>الرسائل المعلقة</b>\n\nعدد الرسائل: {len(pending)}\n\n"
            keyboard = []
            for msg_id, msg_info in pending[:5]:
                user_name = msg_info.get('user_name', 'مجهول')
                keyboard.append([InlineKeyboardButton(f"📩 {user_name}", callback_data=f"view_msg_{msg_id}")])
            keyboard.append([InlineKeyboardButton("🔙 رجوع", callback_data="main_panel")])
        
        await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode=ParseMode.HTML)
    
    async def view_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not update.callback_query:
            return
            
        query = update.callback_query
        await query.answer()
        
        msg_id = query.data.split("_")[2]
        
        if msg_id not in bot_data['messages']:
            await query.answer("❌ الرسالة غير موجودة", show_alert=True)
            return
        
        msg_info = bot_data['messages'][msg_id]
        
        text = f"""
📨 <b>رسالة من مستخدم</b>

👤 الاسم: {msg_info['user_name']}
🆔 ID: <code>{msg_info['user_id']}</code>
👁 Username: @{msg_info.get('username', 'لا يوجد')}
📅 التاريخ: {msg_info['date'][:19]}

━━━━━━━━━━━━━━━
💬 الرسالة:
{msg_info['message']}
        """
        
        keyboard = [
            [InlineKeyboardButton("💬 رد", callback_data=f"reply_{msg_info['user_id']}")],
            [InlineKeyboardButton("🚫 حظر", callback_data=f"ban_confirm_{msg_info['user_id']}"),
             InlineKeyboardButton("⭐ VIP", callback_data=f"vip_{msg_info['user_id']}")],
            [InlineKeyboardButton("🔙 رجوع", callback_data="pending_msgs")]
        ]
        
        await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode=ParseMode.HTML)
    
    async def handle_reply_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not update.callback_query:
            return ConversationHandler.END
            
        query = update.callback_query
        await query.answer()
        
        user_id = query.data.split("_")[1]
        context.user_data['reply_to_user'] = user_id
        
        user_info = await fetch_user_info(user_id, context)
        user_name = user_info.get('name', 'مجهول')
        
        await query.message.reply_text(
            f"📝 <b>الرد على المستخدم:</b>\n\n"
            f"👤 {user_name}\n"
            f"🆔 <code>{user_id}</code>\n\n"
            f"أرسل رسالتك الآن:\n"
            f"(أو /cancel للإلغاء)",
            parse_mode=ParseMode.HTML
        )
        
        return REPLY_STATE
    
    async def handle_reply_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not update.message or not update.message.text:
            return REPLY_STATE
            
        user_id = context.user_data.get('reply_to_user')
        if not user_id:
            await update.message.reply_text("❌ حدث خطأ!")
            return ConversationHandler.END
        
        try:
            await context.bot.send_message(
                chat_id=int(user_id),
                text=f"📬 <b>رد من المالك:</b>\n\n{update.message.text}",
                parse_mode=ParseMode.HTML
            )
            
            for msg_id, msg_info in bot_data['messages'].items():
                if msg_info['user_id'] == user_id and not msg_info.get('replied', False):
                    bot_data['messages'][msg_id]['replied'] = True
            save_data(bot_data)
            
            await update.message.reply_text("✅ تم إرسال الرد بنجاح!")
        except Exception as e:
            logger.error(f"[Bot {PRIMARY_OWNER_ID}] Error sending reply: {e}")
            await update.message.reply_text("❌ فشل إرسال الرد!")
        
        context.user_data.clear()
        return ConversationHandler.END
    
    async def broadcast_panel(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not update.callback_query:
            return
            
        query = update.callback_query
        await query.answer()
        
        keyboard = [
            [InlineKeyboardButton("📢 جميع المستخدمين", callback_data="broadcast_all")],
            [InlineKeyboardButton("⭐ VIP فقط", callback_data="broadcast_vip")],
            [InlineKeyboardButton("🔙 رجوع", callback_data="main_panel")]
        ]
        
        text = "📢 <b>إذاعة رسالة</b>\n\nاختر نوع الإذاعة:"
        await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode=ParseMode.HTML)
    
    async def broadcast_all(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not update.callback_query:
            return ConversationHandler.END
            
        query = update.callback_query
        await query.answer()
        
        context.user_data['broadcast_type'] = 'all'
        
        await query.message.reply_text(
            "📢 <b>إذاعة رسالة لجميع المستخدمين</b>\n\n"
            "أرسل الرسالة الآن:\n"
            "(أو /cancel للإلغاء)",
            parse_mode=ParseMode.HTML
        )
        
        return BROADCAST_STATE
    
    async def broadcast_vip(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not update.callback_query:
            return ConversationHandler.END
            
        query = update.callback_query
        await query.answer()
        
        context.user_data['broadcast_type'] = 'vip'
        
        await query.message.reply_text(
            "📢 <b>إذاعة رسالة لـ VIP فقط</b>\n\n"
            "أرسل الرسالة الآن:\n"
            "(أو /cancel للإلغاء)",
            parse_mode=ParseMode.HTML
        )
        
        return BROADCAST_STATE
    
    async def handle_broadcast(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not update.message or not update.message.text:
            return BROADCAST_STATE
            
        broadcast_type = context.user_data.get('broadcast_type', 'all')
        message_text = update.message.text
        
        if broadcast_type == 'vip':
            target_users = bot_data['vip']
            type_name = "VIP"
        else:
            target_users = list(bot_data['users'].keys())
            type_name = "جميع المستخدمين"
        
        success_count = 0
        fail_count = 0
        
        status_msg = await update.message.reply_text(f"📤 جاري الإرسال إلى {type_name}...")
        
        for user_id in target_users:
            try:
                await context.bot.send_message(
                    chat_id=int(user_id),
                    text=f"📢 <b>رسالة من المالك:</b>\n\n{message_text}",
                    parse_mode=ParseMode.HTML
                )
                success_count += 1
            except:
                fail_count += 1
        
        await status_msg.edit_text(
            f"✅ <b>تمت الإذاعة!</b>\n\n"
            f"✅ نجح: {success_count}\n"
            f"❌ فشل: {fail_count}",
            parse_mode=ParseMode.HTML
        )
        
        context.user_data.clear()
        return ConversationHandler.END
    
    async def cancel_conversation(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if update.message:
            await update.message.reply_text("❌ تم إلغاء العملية.")
        context.user_data.clear()
        return ConversationHandler.END
    
    async def admins_panel(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not update.callback_query:
            return
            
        query = update.callback_query
        await query.answer()
        
        keyboard = [
            [
                InlineKeyboardButton("➕ إضافة إداري", callback_data="add_admin_info"),
                InlineKeyboardButton("➖ حذف إداري", callback_data="remove_admin_info")
            ],
            [InlineKeyboardButton("📋 قائمة الإداريين", callback_data="list_admins")],
            [InlineKeyboardButton("🔙 رجوع", callback_data="main_panel")]
        ]
        
        text = f"🔨 <b>لوحة الإداريين</b>\n\nعدد الإداريين: {len(bot_data['admins'])}"
        await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode=ParseMode.HTML)
    
    async def list_admins(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not update.callback_query:
            return
            
        query = update.callback_query
        await query.answer()
        
        if not bot_data['admins']:
            text = "📋 <b>قائمة الإداريين</b>\n\nلا يوجد إداريين حالياً."
        else:
            text = "📋 <b>قائمة الإداريين</b>\n\n"
            for i, admin in enumerate(bot_data['admins'], 1):
                text += f"{i}. {admin.get('username', 'لا يوجد')} - <code>{admin['user_id']}</code>\n"
        
        keyboard = [[InlineKeyboardButton("🔙 رجوع", callback_data="admins_panel")]]
        await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode=ParseMode.HTML)
    
    async def start_add_admin(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not update.callback_query:
            return ConversationHandler.END
            
        query = update.callback_query
        await query.answer()
        
        await query.message.reply_text(
            "➕ <b>إضافة إداري جديد</b>\n\n"
            "أرسل معرف المستخدم (ID أو @username أو رابط):\n"
            "(أو /cancel للإلغاء)",
            parse_mode=ParseMode.HTML
        )
        
        return ADD_ADMIN_STATE
    
    async def handle_add_admin(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not update.message or not update.message.text:
            return ADD_ADMIN_STATE
            
        identifier = update.message.text.strip()
        user_id = await resolve_user_identifier(identifier, context)
        
        if not user_id:
            await update.message.reply_text("❌ لم أتمكن من إيجاد المستخدم!")
            return ConversationHandler.END
        
        if any(str(admin['user_id']) == str(user_id) for admin in bot_data['admins']):
            await update.message.reply_text("⚠️ المستخدم إداري بالفعل!")
            return ConversationHandler.END
        
        context.user_data['new_admin_id'] = user_id
        
        keyboard = [
            [InlineKeyboardButton("👑 صلاحيات كاملة", callback_data="admin_perm_full")],
            [InlineKeyboardButton("⚙️ صلاحيات افتراضية", callback_data="admin_perm_default")],
            [InlineKeyboardButton("🎯 صلاحيات مخصصة", callback_data="admin_perm_custom")],
            [InlineKeyboardButton("❌ إلغاء", callback_data="admin_perm_cancel")]
        ]
        
        await update.message.reply_text(
            "🔐 <b>اختر نوع الصلاحيات:</b>",
            reply_markup=InlineKeyboardMarkup(keyboard),
            parse_mode=ParseMode.HTML
        )
        
        return ADMIN_PERMISSIONS_STATE
    
    async def handle_admin_permissions(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not update.callback_query:
            return ConversationHandler.END
            
        query = update.callback_query
        await query.answer()
        
        perm_type = query.data.split("_")[-1]
        
        if perm_type == "cancel":
            await query.message.reply_text("❌ تم إلغاء إضافة الإداري.")
            context.user_data.clear()
            return ConversationHandler.END
        
        user_id = context.user_data.get('new_admin_id')
        if not user_id:
            await query.message.reply_text("❌ حدث خطأ!")
            return ConversationHandler.END
        
        user_info = await fetch_user_info(user_id, context)
        
        if perm_type == "full":
            new_admin = {
                'user_id': user_id,
                'username': user_info.get('username', 'لا يوجد'),
                'full_access': True,
                'permissions': {key: True for key in PERMISSION_KEYS.keys()}
            }
            bot_data['admins'].append(new_admin)
            save_data(bot_data)
            
            await query.message.reply_text(
                f"✅ تم إضافة {user_info['name']} كإداري بصلاحيات كاملة!"
            )
            context.user_data.clear()
            return ConversationHandler.END
            
        elif perm_type == "default":
            new_admin = {
                'user_id': user_id,
                'username': user_info.get('username', 'لا يوجد'),
                'full_access': False,
                'permissions': {
                    'manage_users': True,
                    'manage_vip': True,
                    'manage_warnings': True,
                    'manage_admins': False,
                    'broadcast': False,
                    'view_stats': True,
                    'auto_replies': False,
                    'welcome_msg': False,
                    'maintenance': False,
                    'reply_messages': True
                }
            }
            bot_data['admins'].append(new_admin)
            save_data(bot_data)
            
            await query.message.reply_text(
                f"✅ تم إضافة {user_info['name']} كإداري بصلاحيات افتراضية!"
            )
            context.user_data.clear()
            return ConversationHandler.END
            
        elif perm_type == "custom":
            context.user_data['custom_perms'] = {key: False for key in PERMISSION_KEYS.keys()}
            
            keyboard = []
            for key, label in PERMISSION_KEYS.items():
                status = "❌"
                keyboard.append([InlineKeyboardButton(f"{status} {label}", callback_data=f"toggle_perm_{key}")])
            
            keyboard.append([InlineKeyboardButton("✅ حفظ", callback_data="save_custom_perms")])
            
            await query.message.reply_text(
                "🎯 <b>اختر الصلاحيات المخصصة:</b>\n\n"
                "اضغط على كل صلاحية لتفعيلها/إلغائها",
                reply_markup=InlineKeyboardMarkup(keyboard),
                parse_mode=ParseMode.HTML
            )
            
            return ADMIN_PERMISSIONS_STATE
    
    async def handle_permission_toggle(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not update.callback_query:
            return ADMIN_PERMISSIONS_STATE
            
        query = update.callback_query
        await query.answer()
        
        if query.data == "save_custom_perms":
            user_id = context.user_data.get('new_admin_id')
            custom_perms = context.user_data.get('custom_perms', {})
            
            if not user_id:
                await query.message.reply_text("❌ حدث خطأ!")
                return ConversationHandler.END
            
            user_info = await fetch_user_info(user_id, context)
            
            new_admin = {
                'user_id': user_id,
                'username': user_info.get('username', 'لا يوجد'),
                'full_access': False,
                'permissions': custom_perms
            }
            bot_data['admins'].append(new_admin)
            save_data(bot_data)
            
            await query.message.reply_text(
                f"✅ تم إضافة {user_info['name']} كإداري بصلاحيات مخصصة!"
            )
            context.user_data.clear()
            return ConversationHandler.END
        
        perm_key = query.data.replace("toggle_perm_", "")
        custom_perms = context.user_data.get('custom_perms', {})
        custom_perms[perm_key] = not custom_perms.get(perm_key, False)
        context.user_data['custom_perms'] = custom_perms
        
        keyboard = []
        for key, label in PERMISSION_KEYS.items():
            status = "✅" if custom_perms.get(key, False) else "❌"
            keyboard.append([InlineKeyboardButton(f"{status} {label}", callback_data=f"toggle_perm_{key}")])
        
        keyboard.append([InlineKeyboardButton("💾 حفظ", callback_data="save_custom_perms")])
        
        await query.edit_message_reply_markup(reply_markup=InlineKeyboardMarkup(keyboard))
        
        return ADMIN_PERMISSIONS_STATE
    
    async def start_remove_admin(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not update.callback_query:
            return ConversationHandler.END
            
        query = update.callback_query
        await query.answer()
        
        await query.message.reply_text(
            "➖ <b>حذف إداري</b>\n\n"
            "أرسل معرف المستخدم (ID أو @username أو رابط):\n"
            "(أو /cancel للإلغاء)",
            parse_mode=ParseMode.HTML
        )
        
        return REMOVE_ADMIN_STATE
    
    async def handle_remove_admin(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not update.message or not update.message.text:
            return REMOVE_ADMIN_STATE
            
        identifier = update.message.text.strip()
        user_id = await resolve_user_identifier(identifier, context)
        
        if not user_id:
            await update.message.reply_text("❌ لم أتمكن من إيجاد المستخدم!")
            return ConversationHandler.END
        
        admin_found = False
        for admin in bot_data['admins']:
            if str(admin['user_id']) == str(user_id):
                bot_data['admins'].remove(admin)
                admin_found = True
                save_data(bot_data)
                await update.message.reply_text(f"✅ تم حذف {admin.get('username', user_id)} من الإداريين!")
                break
        
        if not admin_found:
            await update.message.reply_text("⚠️ المستخدم ليس إدارياً!")
        
        context.user_data.clear()
        return ConversationHandler.END
    
    async def banned_list(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not update.callback_query:
            return
            
        query = update.callback_query
        await query.answer()
        
        keyboard = [
            [
                InlineKeyboardButton("🚫 حظر مستخدم", callback_data="ban_user_info"),
                InlineKeyboardButton("✅ فك حظر", callback_data="unban_user_info")
            ],
            [InlineKeyboardButton("📋 قائمة المحظورين", callback_data="list_banned")],
            [InlineKeyboardButton("🔙 رجوع", callback_data="main_panel")]
        ]
        
        text = f"🚫 <b>لوحة المحظورين</b>\n\nعدد المحظورين: {len(bot_data['banned'])}"
        await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode=ParseMode.HTML)
    
    async def list_banned(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not update.callback_query:
            return
            
        query = update.callback_query
        await query.answer()
        
        if not bot_data['banned']:
            text = "📋 <b>قائمة المحظورين</b>\n\nلا يوجد محظورين حالياً."
        else:
            text = "📋 <b>قائمة المحظورين</b>\n\n"
            for i, user_id in enumerate(bot_data['banned'][:20], 1):
                user_info = bot_data['users'].get(user_id, {})
                user_name = user_info.get('name', 'مجهول')
                text += f"{i}. {user_name} - <code>{user_id}</code>\n"
        
        keyboard = [[InlineKeyboardButton("🔙 رجوع", callback_data="banned_list")]]
        await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode=ParseMode.HTML)
    
    async def start_ban_user(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not update.callback_query:
            return ConversationHandler.END
            
        query = update.callback_query
        await query.answer()
        
        await query.message.reply_text(
            "🚫 <b>حظر مستخدم</b>\n\n"
            "أرسل معرف المستخدم (ID أو @username أو رابط):\n"
            "(أو /cancel للإلغاء)",
            parse_mode=ParseMode.HTML
        )
        
        return BAN_STATE
    
    async def handle_ban_user(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not update.message or not update.message.text:
            return BAN_STATE
            
        identifier = update.message.text.strip()
        user_id = await resolve_user_identifier(identifier, context)
        
        if not user_id:
            await update.message.reply_text("❌ لم أتمكن من إيجاد المستخدم!")
            return ConversationHandler.END
        
        if user_id in bot_data['banned']:
            await update.message.reply_text("⚠️ المستخدم محظور بالفعل!")
            return ConversationHandler.END
        
        bot_data['banned'].append(user_id)
        save_data(bot_data)
        
        user_info = bot_data['users'].get(user_id, {})
        user_name = user_info.get('name', user_id)
        
        await update.message.reply_text(f"✅ تم حظر {user_name} ({user_id}) بنجاح!")
        
        context.user_data.clear()
        return ConversationHandler.END
    
    async def start_unban_user(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not update.callback_query:
            return ConversationHandler.END
            
        query = update.callback_query
        await query.answer()
        
        await query.message.reply_text(
            "✅ <b>فك حظر مستخدم</b>\n\n"
            "أرسل معرف المستخدم (ID أو @username أو رابط):\n"
            "(أو /cancel للإلغاء)",
            parse_mode=ParseMode.HTML
        )
        
        return UNBAN_STATE
    
    async def handle_unban_user(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not update.message or not update.message.text:
            return UNBAN_STATE
            
        identifier = update.message.text.strip()
        user_id = await resolve_user_identifier(identifier, context)
        
        if not user_id:
            await update.message.reply_text("❌ لم أتمكن من إيجاد المستخدم!")
            return ConversationHandler.END
        
        if user_id not in bot_data['banned']:
            await update.message.reply_text("⚠️ المستخدم غير محظور!")
            return ConversationHandler.END
        
        bot_data['banned'].remove(user_id)
        save_data(bot_data)
        
        user_info = bot_data['users'].get(user_id, {})
        user_name = user_info.get('name', user_id)
        
        await update.message.reply_text(f"✅ تم فك حظر {user_name} ({user_id}) بنجاح!")
        
        context.user_data.clear()
        return ConversationHandler.END
    
    async def vip_panel(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not update.callback_query:
            return
            
        query = update.callback_query
        await query.answer()
        
        keyboard = [
            [
                InlineKeyboardButton("➕ إضافة VIP", callback_data="add_vip_info"),
                InlineKeyboardButton("➖ حذف VIP", callback_data="remove_vip_info")
            ],
            [InlineKeyboardButton("📋 قائمة VIP", callback_data="list_vip")],
            [InlineKeyboardButton("🔙 رجوع", callback_data="main_panel")]
        ]
        
        text = f"⭐ <b>لوحة VIP</b>\n\nعدد VIP: {len(bot_data['vip'])}"
        await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode=ParseMode.HTML)
    
    async def list_vip(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not update.callback_query:
            return
            
        query = update.callback_query
        await query.answer()
        
        if not bot_data['vip']:
            text = "📋 <b>قائمة VIP</b>\n\nلا يوجد VIP حالياً."
        else:
            text = "📋 <b>قائمة VIP</b>\n\n"
            for i, user_id in enumerate(bot_data['vip'][:20], 1):
                user_info = bot_data['users'].get(user_id, {})
                user_name = user_info.get('name', 'مجهول')
                text += f"{i}. {user_name} - <code>{user_id}</code>\n"
        
        keyboard = [[InlineKeyboardButton("🔙 رجوع", callback_data="vip_panel")]]
        await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode=ParseMode.HTML)
    
    async def start_add_vip(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not update.callback_query:
            return ConversationHandler.END
            
        query = update.callback_query
        await query.answer()
        
        await query.message.reply_text(
            "➕ <b>إضافة VIP</b>\n\n"
            "أرسل معرف المستخدم (ID أو @username أو رابط):\n"
            "(أو /cancel للإلغاء)",
            parse_mode=ParseMode.HTML
        )
        
        return ADD_VIP_STATE
    
    async def handle_add_vip(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not update.message or not update.message.text:
            return ADD_VIP_STATE
            
        identifier = update.message.text.strip()
        user_id = await resolve_user_identifier(identifier, context)
        
        if not user_id:
            await update.message.reply_text("❌ لم أتمكن من إيجاد المستخدم!")
            return ConversationHandler.END
        
        if user_id in bot_data['vip']:
            await update.message.reply_text("⚠️ المستخدم VIP بالفعل!")
            return ConversationHandler.END
        
        bot_data['vip'].append(user_id)
        save_data(bot_data)
        
        user_info = bot_data['users'].get(user_id, {})
        user_name = user_info.get('name', user_id)
        
        await update.message.reply_text(f"✅ تم إضافة {user_name} ({user_id}) لـ VIP ⭐")
        
        context.user_data.clear()
        return ConversationHandler.END
    
    async def start_remove_vip(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not update.callback_query:
            return ConversationHandler.END
            
        query = update.callback_query
        await query.answer()
        
        await query.message.reply_text(
            "➖ <b>حذف VIP</b>\n\n"
            "أرسل معرف المستخدم (ID أو @username أو رابط):\n"
            "(أو /cancel للإلغاء)",
            parse_mode=ParseMode.HTML
        )
        
        return REMOVE_VIP_STATE
    
    async def handle_remove_vip(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not update.message or not update.message.text:
            return REMOVE_VIP_STATE
            
        identifier = update.message.text.strip()
        user_id = await resolve_user_identifier(identifier, context)
        
        if not user_id:
            await update.message.reply_text("❌ لم أتمكن من إيجاد المستخدم!")
            return ConversationHandler.END
        
        if user_id not in bot_data['vip']:
            await update.message.reply_text("⚠️ المستخدم ليس VIP!")
            return ConversationHandler.END
        
        bot_data['vip'].remove(user_id)
        save_data(bot_data)
        
        user_info = bot_data['users'].get(user_id, {})
        user_name = user_info.get('name', user_id)
        
        await update.message.reply_text(f"✅ تم إزالة {user_name} ({user_id}) من VIP")
        
        context.user_data.clear()
        return ConversationHandler.END
    
    async def warnings_panel(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not update.callback_query:
            return
            
        query = update.callback_query
        await query.answer()
        
        keyboard = [
            [
                InlineKeyboardButton("➕ إضافة تحذير", callback_data="add_warning_info"),
                InlineKeyboardButton("➖ إزالة تحذير", callback_data="remove_warning_info")
            ],
            [InlineKeyboardButton("📋 قائمة المحذرين", callback_data="list_warnings")],
            [InlineKeyboardButton("🔙 رجوع", callback_data="main_panel")]
        ]
        
        text = f"⚠️ <b>لوحة التحذيرات</b>\n\nعدد المستخدمين المحذرين: {len(bot_data['warnings'])}"
        await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode=ParseMode.HTML)
    
    async def list_warnings(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not update.callback_query:
            return
            
        query = update.callback_query
        await query.answer()
        
        if not bot_data['warnings']:
            text = "📋 <b>قائمة المحذرين</b>\n\nلا يوجد محذرين حالياً."
        else:
            text = "📋 <b>قائمة المحذرين</b>\n\n"
            for i, (user_id, warn_count) in enumerate(bot_data['warnings'].items(), 1):
                user_info = bot_data['users'].get(user_id, {})
                user_name = user_info.get('name', 'مجهول')
                text += f"{i}. {user_name} - {warn_count} تحذير\n"
        
        keyboard = [[InlineKeyboardButton("🔙 رجوع", callback_data="warnings_panel")]]
        await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode=ParseMode.HTML)
    
    async def start_add_warning(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not update.callback_query:
            return ConversationHandler.END
            
        query = update.callback_query
        await query.answer()
        
        await query.message.reply_text(
            "➕ <b>إضافة تحذير</b>\n\n"
            "أرسل معرف المستخدم (ID أو @username أو رابط):\n"
            "(أو /cancel للإلغاء)",
            parse_mode=ParseMode.HTML
        )
        
        return ADD_WARNING_STATE
    
    async def handle_add_warning(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not update.message or not update.message.text:
            return ADD_WARNING_STATE
            
        identifier = update.message.text.strip()
        user_id = await resolve_user_identifier(identifier, context)
        
        if not user_id:
            await update.message.reply_text("❌ لم أتمكن من إيجاد المستخدم!")
            return ConversationHandler.END
        
        if user_id not in bot_data['warnings']:
            bot_data['warnings'][user_id] = 0
        
        bot_data['warnings'][user_id] += 1
        save_data(bot_data)
        
        user_info = bot_data['users'].get(user_id, {})
        user_name = user_info.get('name', user_id)
        warn_count = bot_data['warnings'][user_id]
        
        await update.message.reply_text(
            f"⚠️ تم إضافة تحذير للمستخدم {user_name} ({user_id})\n"
            f"إجمالي التحذيرات: {warn_count}"
        )
        
        try:
            await context.bot.send_message(
                chat_id=int(user_id),
                text=f"⚠️ <b>تحذير!</b>\n\nلقد تلقيت تحذيراً من الإدارة.\nإجمالي تحذيراتك: {warn_count}",
                parse_mode=ParseMode.HTML
            )
        except:
            pass
        
        context.user_data.clear()
        return ConversationHandler.END
    
    async def start_remove_warning(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not update.callback_query:
            return ConversationHandler.END
            
        query = update.callback_query
        await query.answer()
        
        await query.message.reply_text(
            "➖ <b>إزالة تحذير</b>\n\n"
            "أرسل معرف المستخدم (ID أو @username أو رابط):\n"
            "(أو /cancel للإلغاء)",
            parse_mode=ParseMode.HTML
        )
        
        return REMOVE_WARNING_STATE
    
    async def handle_remove_warning(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not update.message or not update.message.text:
            return REMOVE_WARNING_STATE
            
        identifier = update.message.text.strip()
        user_id = await resolve_user_identifier(identifier, context)
        
        if not user_id:
            await update.message.reply_text("❌ لم أتمكن من إيجاد المستخدم!")
            return ConversationHandler.END
        
        if user_id not in bot_data['warnings'] or bot_data['warnings'][user_id] == 0:
            await update.message.reply_text("⚠️ المستخدم ليس لديه تحذيرات!")
            return ConversationHandler.END
        
        bot_data['warnings'][user_id] -= 1
        if bot_data['warnings'][user_id] == 0:
            del bot_data['warnings'][user_id]
        save_data(bot_data)
        
        user_info = bot_data['users'].get(user_id, {})
        user_name = user_info.get('name', user_id)
        remaining = bot_data['warnings'].get(user_id, 0)
        
        await update.message.reply_text(
            f"✅ تم إزالة تحذير من {user_name} ({user_id})\n"
            f"التحذيرات المتبقية: {remaining}"
        )
        
        context.user_data.clear()
        return ConversationHandler.END
    
    async def settings(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not update.callback_query:
            return
            
        query = update.callback_query
        await query.answer()
        
        keyboard = [
            [InlineKeyboardButton(
                f"{'✅' if bot_data.get('welcome_enabled', True) else '❌'} رسالة الترحيب",
                callback_data="toggle_welcome"
            )],
            [InlineKeyboardButton(
                f"{'✅' if bot_data.get('replies_enabled', True) else '❌'} الردود التلقائية",
                callback_data="toggle_replies"
            )],
            [InlineKeyboardButton("🔙 رجوع", callback_data="main_panel")]
        ]
        
        text = "⚙️ <b>إعدادات البوت</b>\n\nاضغط لتفعيل/تعطيل الميزات"
        await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode=ParseMode.HTML)
    
    async def toggle_welcome(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not update.callback_query:
            return
            
        query = update.callback_query
        await query.answer()
        
        bot_data['welcome_enabled'] = not bot_data.get('welcome_enabled', True)
        save_data(bot_data)
        
        await settings(update, context)
    
    async def toggle_replies(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not update.callback_query:
            return
            
        query = update.callback_query
        await query.answer()
        
        bot_data['replies_enabled'] = not bot_data.get('replies_enabled', True)
        save_data(bot_data)
        
        await settings(update, context)
    
    async def maintenance(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not update.callback_query:
            return
            
        query = update.callback_query
        await query.answer()
        
        bot_data['maintenance'] = not bot_data.get('maintenance', False)
        save_data(bot_data)
        
        status = "مفعّل" if bot_data['maintenance'] else "معطّل"
        await query.answer(f"🔧 وضع الصيانة {status}", show_alert=True)
        await owner_panel(update, context)
    
    async def welcome_msg(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not update.callback_query:
            return
            
        query = update.callback_query
        await query.answer()
        
        text = f"""
📝 <b>رسالة الترحيب الحالية:</b>

{bot_data.get('welcome_msg', 'لا توجد رسالة')}

━━━━━━━━━━━━━━━
لتغيير الرسالة، استخدم:
/setwelcome <الرسالة الجديدة>
        """
        
        keyboard = [[InlineKeyboardButton("🔙 رجوع", callback_data="main_panel")]]
        await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode=ParseMode.HTML)
    
    async def force_subscribe_panel(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not update.callback_query:
            return
            
        query = update.callback_query
        await query.answer()
        
        fs_enabled = bot_data.get('force_subscribe', {}).get('enabled', False)
        
        keyboard = [
            [InlineKeyboardButton(
                f"{'✅ تعطيل' if fs_enabled else '❌ تفعيل'} الاشتراك الإجباري",
                callback_data="toggle_force_sub"
            )],
            [
                InlineKeyboardButton("➕ إضافة قناة", callback_data="add_channel_info"),
                InlineKeyboardButton("➖ حذف قناة", callback_data="remove_channel_info")
            ],
            [InlineKeyboardButton("📋 قائمة القنوات", callback_data="list_channels")],
            [InlineKeyboardButton("🔙 رجوع", callback_data="main_panel")]
        ]
        
        channels_count = len(bot_data.get('force_subscribe', {}).get('channels', []))
        text = f"📺 <b>الاشتراك الإجباري</b>\n\n"
        text += f"الحالة: {'✅ مفعّل' if fs_enabled else '❌ معطّل'}\n"
        text += f"عدد القنوات: {channels_count}"
        
        await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode=ParseMode.HTML)
    
    async def toggle_force_sub(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not update.callback_query:
            return
            
        query = update.callback_query
        await query.answer()
        
        if 'force_subscribe' not in bot_data:
            bot_data['force_subscribe'] = {'enabled': False, 'channels': []}
        
        bot_data['force_subscribe']['enabled'] = not bot_data['force_subscribe'].get('enabled', False)
        save_data(bot_data)
        
        await force_subscribe_panel(update, context)
    
    async def list_channels(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not update.callback_query:
            return
            
        query = update.callback_query
        await query.answer()
        
        channels = bot_data.get('force_subscribe', {}).get('channels', [])
        
        if not channels:
            text = "📋 <b>قائمة القنوات</b>\n\nلا توجد قنوات حالياً."
        else:
            text = "📋 <b>قائمة القنوات</b>\n\n"
            for i, channel in enumerate(channels, 1):
                text += f"{i}. {channel['name']} ({channel.get('username', channel['id'])})\n"
        
        keyboard = [[InlineKeyboardButton("🔙 رجوع", callback_data="force_subscribe_panel")]]
        await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode=ParseMode.HTML)
    
    async def start_add_channel(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not update.callback_query:
            return ConversationHandler.END
            
        query = update.callback_query
        await query.answer()
        
        await query.message.reply_text(
            "➕ <b>إضافة قناة إجبارية</b>\n\n"
            "أرسل معرف القناة (@channel أو -100...):\n"
            "(أو /cancel للإلغاء)",
            parse_mode=ParseMode.HTML
        )
        
        return ADD_CHANNEL_STATE
    
    async def handle_add_channel(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not update.message or not update.message.text:
            return ADD_CHANNEL_STATE
            
        channel_id = update.message.text.strip()
        
        try:
            chat = await context.bot.get_chat(channel_id)
            
            channel_info = {
                'id': str(chat.id),
                'name': chat.title or 'قناة',
                'username': chat.username or None
            }
            
            if 'force_subscribe' not in bot_data:
                bot_data['force_subscribe'] = {'enabled': False, 'channels': []}
            
            bot_data['force_subscribe']['channels'].append(channel_info)
            save_data(bot_data)
            
            await update.message.reply_text(
                f"✅ تم إضافة القناة بنجاح!\n\n"
                f"📺 {channel_info['name']}\n"
                f"🆔 {channel_info['id']}"
            )
        except Exception as e:
            logger.error(f"[Bot {PRIMARY_OWNER_ID}] Error adding channel: {e}")
            await update.message.reply_text(
                "❌ فشل إضافة القناة!\n"
                "تأكد من:\n"
                "• أن البوت مشرف في القناة\n"
                "• المعرف صحيح (@channel أو -100...)"
            )
        
        context.user_data.clear()
        return ConversationHandler.END
    
    async def start_remove_channel(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not update.callback_query:
            return ConversationHandler.END
            
        query = update.callback_query
        await query.answer()
        
        await query.message.reply_text(
            "➖ <b>حذف قناة</b>\n\n"
            "أرسل معرف القناة (@channel أو -100...):\n"
            "(أو /cancel للإلغاء)",
            parse_mode=ParseMode.HTML
        )
        
        return REMOVE_CHANNEL_STATE
    
    async def handle_remove_channel(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not update.message or not update.message.text:
            return REMOVE_CHANNEL_STATE
            
        channel_id = update.message.text.strip()
        
        channels = bot_data.get('force_subscribe', {}).get('channels', [])
        
        channel_found = False
        for channel in channels:
            if channel['id'] == channel_id or channel.get('username') == channel_id.replace('@', ''):
                channels.remove(channel)
                channel_found = True
                save_data(bot_data)
                await update.message.reply_text(f"✅ تم حذف القناة {channel['name']} بنجاح!")
                break
        
        if not channel_found:
            await update.message.reply_text("❌ القناة غير موجودة!")
        
        context.user_data.clear()
        return ConversationHandler.END
    
    async def export_data(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not update.callback_query:
            return
            
        query = update.callback_query
        await query.answer()
        
        try:
            await query.message.reply_document(
                document=open(DATA_FILE, 'rb'),
                filename=f"backup_{PRIMARY_OWNER_ID}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json",
                caption="📤 نسخة احتياطية من بيانات البوت"
            )
        except:
            await query.answer("❌ فشل تصدير البيانات", show_alert=True)
    
    async def detailed_report(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not update.callback_query:
            return
            
        query = update.callback_query
        await query.answer()
        
        text = f"""
📈 <b>تقرير مفصل للبوت</b>

📊 <b>الإحصائيات العامة:</b>
👥 إجمالي المستخدمين: {len(bot_data['users'])}
📨 إجمالي الرسائل: {stats['total_messages']}
📩 رسائل اليوم: {stats['messages_today']}

🔨 <b>الإدارة:</b>
👨‍💼 عدد الإداريين: {len(bot_data['admins'])}
🚫 المحظورين: {len(bot_data['banned'])}
⭐ VIP: {len(bot_data['vip'])}
⚠️ المحذرين: {len(bot_data['warnings'])}

📺 <b>القنوات الإجبارية:</b>
الحالة: {'✅ مفعّل' if bot_data.get('force_subscribe', {}).get('enabled', False) else '❌ معطّل'}
عدد القنوات: {len(bot_data.get('force_subscribe', {}).get('channels', []))}

⚙️ <b>الإعدادات:</b>
رسالة الترحيب: {'✅' if bot_data.get('welcome_enabled', True) else '❌'}
الردود التلقائية: {'✅' if bot_data.get('replies_enabled', True) else '❌'}
وضع الصيانة: {'✅' if bot_data.get('maintenance', False) else '❌'}

📅 تاريخ التقرير: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}
        """
        
        keyboard = [[InlineKeyboardButton("🔙 رجوع", callback_data="main_panel")]]
        await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode=ParseMode.HTML)
    
    async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not update.effective_user or not update.message or not update.message.text:
            return
        
        user = update.effective_user
        user_id = user.id
        message_text = update.message.text
        
        if is_owner(user_id):
            return
        
        if is_banned(user_id):
            return
        
        if bot_data['maintenance'] and not is_owner(user_id):
            return
        
        is_subscribed, not_subscribed_channels = await check_user_subscribed(user_id, context)
        if not is_subscribed and not_subscribed_channels:
            await send_force_subscribe_message(update, not_subscribed_channels)
            return
        
        if message_text == "📨 إرسال رسالة":
            await update.message.reply_text(
                "📝 <b>أرسل رسالتك الآن:</b>\n\nسيتم توصيلها للمالك مباشرةً",
                parse_mode=ParseMode.HTML
            )
            return
        
        if message_text == "ℹ️ معلومات":
            user_info = bot_data['users'].get(str(user_id), {})
            text = f"""
ℹ️ <b>معلوماتك:</b>

👤 الاسم: {user.full_name}
🆔 ID: <code>{user_id}</code>
👁 Username: @{user.username or 'لا يوجد'}
📅 تاريخ الانضمام: {user_info.get('join_date', 'غير معروف')[:10]}
💬 عدد الرسائل: {user_info.get('message_count', 0)}

"""
            if CHANNEL_LINK:
                text += f"📢 قناة المالك: {CHANNEL_LINK}\n"
            
            await update.message.reply_text(text, parse_mode=ParseMode.HTML)
            return
        
        if str(user_id) in bot_data['users']:
            bot_data['users'][str(user_id)]['message_count'] = bot_data['users'][str(user_id)].get('message_count', 0) + 1
        
        msg_id = f"{user_id}_{int(datetime.now().timestamp())}"
        bot_data['messages'][msg_id] = {
            'user_id': str(user_id),
            'user_name': user.full_name,
            'username': user.username or 'لا يوجد',
            'message': message_text,
            'date': str(datetime.now()),
            'replied': False
        }
        save_data(bot_data)
        
        stats['total_messages'] += 1
        stats['messages_today'] += 1
        save_stats(stats)
        
        await update.message.reply_text(
            "✅ تم إرسال رسالتك للمالك بنجاح!\n"
            "سيتم الرد عليك في أقرب وقت ممكن."
        )
        
        try:
            keyboard = [
                [
                    InlineKeyboardButton("💬 رد", callback_data=f"reply_{user_id}"),
                    InlineKeyboardButton("🚫 حظر", callback_data=f"ban_confirm_{user_id}")
                ]
            ]
            for owner_id in OWNER_IDS:
                await context.bot.send_message(
                    chat_id=owner_id,
                    text=f"""
📨 <b>رسالة جديدة!</b>

👤 من: {format_user_link(str(user_id), user.full_name, user.username)}
🆔 ID: <code>{user_id}</code>
👁 Username: @{user.username or 'لا يوجد'}

━━━━━━━━━━━━━━━
💬 الرسالة:
{message_text}
                    """,
                    reply_markup=InlineKeyboardMarkup(keyboard),
                    parse_mode=ParseMode.HTML
                )
        except:
            pass
    
    async def ban_user_confirm(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not update.callback_query:
            return
            
        query = update.callback_query
        await query.answer()
        
        user_id = query.data.split("_")[2]
        
        user_info = await fetch_user_info(user_id, context)
        user_name = user_info.get('name', 'مجهول')
        
        keyboard = [
            [
                InlineKeyboardButton("✅ نعم", callback_data=f"ban_yes_{user_id}"),
                InlineKeyboardButton("❌ لا", callback_data=f"ban_no_{user_id}")
            ]
        ]
        
        text = f"""
🚫 <b>تأكيد الحظر</b>

👤 المستخدم: {user_name}
🆔 ID: <code>{user_id}</code>

⚠️ هل أنت متأكد من حظر هذا المستخدم؟
        """
        
        await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode=ParseMode.HTML)
    
    async def ban_user_execute(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not update.callback_query:
            return
            
        query = update.callback_query
        await query.answer()
        
        user_id = query.data.split("_")[2]
        
        if str(user_id) not in bot_data['banned']:
            bot_data['banned'].append(str(user_id))
            save_data(bot_data)
            
            user_info = await fetch_user_info(user_id, context)
            user_name = user_info.get('name', 'مجهول')
            
            await query.edit_message_text(
                f"✅ <b>تم حظر المستخدم بنجاح!</b>\n\n"
                f"👤 {user_name}\n"
                f"🆔 ID: <code>{user_id}</code>",
                parse_mode=ParseMode.HTML
            )
            
            try:
                await context.bot.send_message(
                    chat_id=int(user_id),
                    text="🚫 تم حظرك من استخدام البوت!"
                )
            except:
                pass
        else:
            await query.edit_message_text("⚠️ المستخدم محظور بالفعل!")
    
    async def button_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not update.callback_query:
            return
        
        query = update.callback_query
        data = query.data
        
        handlers_map = {
            'main_panel': owner_panel,
            'stats': show_stats,
            'users_list': users_list,
            'full_users_list': full_users_list,
            'new_users': new_users,
            'active_users': active_users,
            'inactive_users': inactive_users,
            'pending_msgs': pending_msgs,
            'broadcast': broadcast_panel,
            'admins_panel': admins_panel,
            'list_admins': list_admins,
            'banned_list': banned_list,
            'list_banned': list_banned,
            'vip_panel': vip_panel,
            'list_vip': list_vip,
            'warnings_panel': warnings_panel,
            'list_warnings': list_warnings,
            'settings': settings,
            'toggle_welcome': toggle_welcome,
            'toggle_replies': toggle_replies,
            'maintenance': maintenance,
            'welcome_msg': welcome_msg,
            'force_subscribe_panel': force_subscribe_panel,
            'toggle_force_sub': toggle_force_sub,
            'list_channels': list_channels,
            'export_data': export_data,
            'detailed_report': detailed_report,
        }
        
        if data.startswith('view_msg_'):
            await view_message(update, context)
        elif data.startswith('ban_confirm_'):
            await ban_user_confirm(update, context)
        elif data.startswith('ban_yes_'):
            await ban_user_execute(update, context)
        elif data.startswith('ban_no_'):
            await query.answer("✅ تم إلغاء الحظر", show_alert=True)
        elif data in handlers_map:
            await handlers_map[data](update, context)
        else:
            await query.answer()
    
    return {
        'reply_handler': ConversationHandler(
            entry_points=[CallbackQueryHandler(handle_reply_start, pattern=r'^reply_\d+$')],
            states={
                REPLY_STATE: [MessageHandler(filters.TEXT & ~filters.COMMAND, handle_reply_message)]
            },
            fallbacks=[CommandHandler('cancel', cancel_conversation)]
        ),
        'broadcast_handler': ConversationHandler(
            entry_points=[
                CallbackQueryHandler(broadcast_all, pattern='^broadcast_all$'),
                CallbackQueryHandler(broadcast_vip, pattern='^broadcast_vip$')
            ],
            states={
                BROADCAST_STATE: [MessageHandler(filters.TEXT & ~filters.COMMAND, handle_broadcast)]
            },
            fallbacks=[CommandHandler('cancel', cancel_conversation)]
        ),
        'add_admin_handler': ConversationHandler(
            entry_points=[CallbackQueryHandler(start_add_admin, pattern='^add_admin_info$')],
            states={
                ADD_ADMIN_STATE: [MessageHandler(filters.TEXT & ~filters.COMMAND, handle_add_admin)],
                ADMIN_PERMISSIONS_STATE: [
                    CallbackQueryHandler(handle_admin_permissions, pattern='^admin_perm_(full|default|custom|cancel)$'),
                    CallbackQueryHandler(handle_permission_toggle, pattern='^(toggle_perm_|save_custom_perms)')
                ]
            },
            fallbacks=[CommandHandler('cancel', cancel_conversation)]
        ),
        'remove_admin_handler': ConversationHandler(
            entry_points=[CallbackQueryHandler(start_remove_admin, pattern='^remove_admin_info$')],
            states={
                REMOVE_ADMIN_STATE: [MessageHandler(filters.TEXT & ~filters.COMMAND, handle_remove_admin)]
            },
            fallbacks=[CommandHandler('cancel', cancel_conversation)]
        ),
        'ban_handler': ConversationHandler(
            entry_points=[CallbackQueryHandler(start_ban_user, pattern='^ban_user_info$')],
            states={
                BAN_STATE: [MessageHandler(filters.TEXT & ~filters.COMMAND, handle_ban_user)]
            },
            fallbacks=[CommandHandler('cancel', cancel_conversation)]
        ),
        'unban_handler': ConversationHandler(
            entry_points=[CallbackQueryHandler(start_unban_user, pattern='^unban_user_info$')],
            states={
                UNBAN_STATE: [MessageHandler(filters.TEXT & ~filters.COMMAND, handle_unban_user)]
            },
            fallbacks=[CommandHandler('cancel', cancel_conversation)]
        ),
        'add_vip_handler': ConversationHandler(
            entry_points=[CallbackQueryHandler(start_add_vip, pattern='^add_vip_info$')],
            states={
                ADD_VIP_STATE: [MessageHandler(filters.TEXT & ~filters.COMMAND, handle_add_vip)]
            },
            fallbacks=[CommandHandler('cancel', cancel_conversation)]
        ),
        'remove_vip_handler': ConversationHandler(
            entry_points=[CallbackQueryHandler(start_remove_vip, pattern='^remove_vip_info$')],
            states={
                REMOVE_VIP_STATE: [MessageHandler(filters.TEXT & ~filters.COMMAND, handle_remove_vip)]
            },
            fallbacks=[CommandHandler('cancel', cancel_conversation)]
        ),
        'add_warning_handler': ConversationHandler(
            entry_points=[CallbackQueryHandler(start_add_warning, pattern='^add_warning_info$')],
            states={
                ADD_WARNING_STATE: [MessageHandler(filters.TEXT & ~filters.COMMAND, handle_add_warning)]
            },
            fallbacks=[CommandHandler('cancel', cancel_conversation)]
        ),
        'remove_warning_handler': ConversationHandler(
            entry_points=[CallbackQueryHandler(start_remove_warning, pattern='^remove_warning_info$')],
            states={
                REMOVE_WARNING_STATE: [MessageHandler(filters.TEXT & ~filters.COMMAND, handle_remove_warning)]
            },
            fallbacks=[CommandHandler('cancel', cancel_conversation)]
        ),
        'add_channel_handler': ConversationHandler(
            entry_points=[CallbackQueryHandler(start_add_channel, pattern='^add_channel_info$')],
            states={
                ADD_CHANNEL_STATE: [MessageHandler(filters.TEXT & ~filters.COMMAND, handle_add_channel)]
            },
            fallbacks=[CommandHandler('cancel', cancel_conversation)]
        ),
        'remove_channel_handler': ConversationHandler(
            entry_points=[CallbackQueryHandler(start_remove_channel, pattern='^remove_channel_info$')],
            states={
                REMOVE_CHANNEL_STATE: [MessageHandler(filters.TEXT & ~filters.COMMAND, handle_remove_channel)]
            },
            fallbacks=[CommandHandler('cancel', cancel_conversation)]
        ),
        'command_handlers': {
            'start': CommandHandler("start", start),
            'button': CallbackQueryHandler(button_handler),
            'message': MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message)
        }
    }

def run_contact_bot_in_subprocess(owner_ids, bot_token, owner_name, channel_link):
    """تشغيل بوت تواصل في subprocess منفصل"""
    try:
        # دعم النظام القديم (owner_id واحد) والجديد (owner_ids متعددة)
        if not isinstance(owner_ids, list):
            owner_ids = [owner_ids]
        
        primary_owner_id = owner_ids[0]
        bot_script = f"bot_{primary_owner_id}.py"
        
        # تحويل channel_link إلى None string إذا كان None
        channel_link_str = f'"{channel_link}"' if channel_link else 'None'
        
        bot_code = f'''
import asyncio
from main import create_contact_bot_handlers
from telegram.ext import Application
from telegram import Update

async def main():
    handlers = create_contact_bot_handlers({owner_ids}, "{bot_token}", "{owner_name}", {channel_link_str})
    application = Application.builder().token("{bot_token}").build()
    
    application.add_handler(handlers['reply_handler'])
    application.add_handler(handlers['broadcast_handler'])
    application.add_handler(handlers['add_admin_handler'])
    application.add_handler(handlers['remove_admin_handler'])
    application.add_handler(handlers['ban_handler'])
    application.add_handler(handlers['unban_handler'])
    application.add_handler(handlers['add_vip_handler'])
    application.add_handler(handlers['remove_vip_handler'])
    application.add_handler(handlers['add_warning_handler'])
    application.add_handler(handlers['remove_warning_handler'])
    application.add_handler(handlers['add_channel_handler'])
    application.add_handler(handlers['remove_channel_handler'])
    
    for handler in handlers['command_handlers'].values():
        application.add_handler(handler)
    
    await application.initialize()
    await application.start()
    await application.updater.start_polling(allowed_updates=Update.ALL_TYPES)
    await asyncio.Event().wait()

if __name__ == '__main__':
    asyncio.run(main())
'''
        
        with open(bot_script, 'w', encoding='utf-8') as f:
            f.write(bot_code)
        
        # تشغيل البوت في subprocess
        subprocess.Popen([sys.executable, bot_script], 
                        stdout=subprocess.DEVNULL, 
                        stderr=subprocess.DEVNULL)
        
        logger.info(f"✅ Contact bot for owners {owner_ids} started in subprocess!")
        return True
        
    except Exception as e:
        logger.error(f"❌ Error starting contact bot for owners {owner_ids}: {e}")
        return False

def main():
    """تشغيل المصنع"""
    logger.info("🏭 Starting Bot Factory...")
    
    factory_app = Application.builder().token(FACTORY_TOKEN).build()
    
    # Handler لإنشاء بوت جديد
    newbot_handler = ConversationHandler(
        entry_points=[CommandHandler('newbot', factory_newbot_start)],
        states={
            NEWBOT_OWNER_ID: [MessageHandler(filters.TEXT & ~filters.COMMAND, factory_newbot_owner_id)],
            NEWBOT_TOKEN: [MessageHandler(filters.TEXT & ~filters.COMMAND, factory_newbot_token)],
            NEWBOT_NAME: [MessageHandler(filters.TEXT & ~filters.COMMAND, factory_newbot_name)],
            NEWBOT_CHANNEL: [MessageHandler(filters.TEXT & ~filters.COMMAND, factory_newbot_channel)]
        },
        fallbacks=[CommandHandler('cancel', factory_cancel)]
    )
    
    factory_app.add_handler(CommandHandler('start', factory_start))
    factory_app.add_handler(CommandHandler('addadmin', factory_addadmin))
    factory_app.add_handler(CommandHandler('mybots', factory_mybots))
    factory_app.add_handler(newbot_handler)
    
    # تشغيل البوتات المحفوظة من factory_data
    for bot_info in factory_data.get(RUNNING_BOTS_KEY, []):
        # دعم النظام القديم والجديد
        owner_ids = bot_info.get('owner_ids', [bot_info.get('owner_id')] if bot_info.get('owner_id') else [])
        channel_link = bot_info.get('channel_link')
        
        success = run_contact_bot_in_subprocess(
            owner_ids,
            bot_info['bot_token'],
            bot_info['owner_name'],
            channel_link
        )
        if success:
            logger.info(f"✅ Started existing bot for owners {owner_ids}")
        else:
            logger.error(f"❌ Failed to start bot for owners {owner_ids}")
    
    logger.info("✅ Bot Factory is running...")
    factory_app.run_polling(allowed_updates=Update.ALL_TYPES)

if __name__ == '__main__':
    main()
