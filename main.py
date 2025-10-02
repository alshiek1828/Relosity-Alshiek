import os
import json
import logging
from datetime import datetime
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, ReplyKeyboardMarkup, KeyboardButton
from telegram.ext import Application, CommandHandler, MessageHandler, CallbackQueryHandler, ContextTypes, filters, ConversationHandler
from telegram.constants import ParseMode

logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    level=logging.INFO
)
logger = logging.getLogger(__name__)

OWNER_ID = int(os.getenv('OWNER_ID', '0'))
BOT_TOKEN = os.getenv('TELEGRAM_BOT_TOKEN', '')
OWNER_NAME = "منصور"
CHANNEL_LINK = "https://t.me/Haraaaaaabwsalam"

if not OWNER_ID or not BOT_TOKEN:
    raise ValueError("❌ يرجى تعيين OWNER_ID و TELEGRAM_BOT_TOKEN في المتغيرات البيئية!")

DATA_FILE = 'bot_data.json'
STATS_FILE = 'stats.json'

REPLY_STATE, BROADCAST_STATE, WELCOME_STATE = range(3)

def load_data():
    if os.path.exists(DATA_FILE):
        with open(DATA_FILE, 'r', encoding='utf-8') as f:
            return json.load(f)
    return {
        'users': {},
        'admins': [],
        'banned': [],
        'vip': [],
        'messages': {},
        'warnings': {},
        'auto_reply': {},
        'welcome_msg': 'مرحباً بك! 👋\nيمكنك الآن إرسال رسالتك للمالك',
        'maintenance': False,
        'replies_enabled': True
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

async def owner_panel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id if update.effective_user else 0
    
    if user_id != OWNER_ID:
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
            InlineKeyboardButton("📤 تصدير البيانات", callback_data="export_data"),
            InlineKeyboardButton("📈 تقرير مفصل", callback_data="detailed_report")
        ]
    ]
    
    reply_markup = InlineKeyboardMarkup(keyboard)
    
    text = f"""
🎛️ <b>لوحة تحكم البوت</b>

👤 المالك: {OWNER_NAME}
🆔 ID: <code>{OWNER_ID}</code>
📢 القناة: {CHANNEL_LINK}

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
    
    if str(user_id) not in bot_data['users']:
        bot_data['users'][str(user_id)] = {
            'name': user.full_name,
            'username': user.username or 'لا يوجد',
            'join_date': str(datetime.now()),
            'message_count': 0
        }
        save_data(bot_data)
        stats['total_users'] += 1
        save_stats(stats)
    
    if user_id == OWNER_ID:
        await owner_panel(update, context)
        return
    
    welcome_text = f"""
{bot_data['welcome_msg']}

━━━━━━━━━━━━━━━
👤 اسمك: {user.full_name}
🆔 ID: <code>{user_id}</code>

📢 قناة المالك: {CHANNEL_LINK}
    """
    
    keyboard = [
        [KeyboardButton("📨 إرسال رسالة")],
        [KeyboardButton("ℹ️ معلومات")]
    ]
    reply_markup = ReplyKeyboardMarkup(keyboard, resize_keyboard=True)
    
    await update.message.reply_text(welcome_text, reply_markup=reply_markup, parse_mode=ParseMode.HTML)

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
        [InlineKeyboardButton("🚫 حظر", callback_data=f"ban_{msg_info['user_id']}"),
         InlineKeyboardButton("⭐ VIP", callback_data=f"vip_{msg_info['user_id']}")],
        [InlineKeyboardButton("🔙 رجوع", callback_data="pending_msgs")]
    ]
    
    await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode=ParseMode.HTML)

async def broadcast_menu(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.callback_query:
        return
        
    query = update.callback_query
    await query.answer()
    
    keyboard = [
        [InlineKeyboardButton("📢 إرسال للجميع", callback_data="broadcast_all")],
        [InlineKeyboardButton("⭐ إرسال لـ VIP", callback_data="broadcast_vip")],
        [InlineKeyboardButton("🔙 رجوع", callback_data="main_panel")]
    ]
    
    text = "📢 <b>إذاعة الرسائل</b>\n\nاختر نوع الإذاعة:"
    await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode=ParseMode.HTML)

async def broadcast_all(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.callback_query:
        return
        
    query = update.callback_query
    await query.answer()
    
    context.user_data['broadcast_type'] = 'all'
    
    text = "✍️ <b>إذاعة للجميع</b>\n\nأرسل الرسالة الآن:\n\n(أرسل /cancel للإلغاء)"
    await query.edit_message_text(text, parse_mode=ParseMode.HTML)
    
    return BROADCAST_STATE

async def broadcast_vip(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.callback_query:
        return
        
    query = update.callback_query
    await query.answer()
    
    context.user_data['broadcast_type'] = 'vip'
    
    text = "✍️ <b>إذاعة لـ VIP</b>\n\nأرسل الرسالة الآن:\n\n(أرسل /cancel للإلغاء)"
    await query.edit_message_text(text, parse_mode=ParseMode.HTML)
    
    return BROADCAST_STATE

async def handle_broadcast(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message or not update.effective_user:
        return ConversationHandler.END
        
    if update.effective_user.id != OWNER_ID:
        return ConversationHandler.END
    
    message = update.message.text or ""
    broadcast_type = context.user_data.get('broadcast_type', 'all')
    
    success = 0
    failed = 0
    
    if broadcast_type == 'all':
        targets = list(bot_data['users'].keys())
    else:
        targets = bot_data['vip']
    
    for user_id in targets:
        try:
            await context.bot.send_message(chat_id=int(user_id), text=message, parse_mode=ParseMode.HTML)
            success += 1
        except:
            failed += 1
    
    await update.message.reply_text(f"✅ تم الإرسال لـ {success} مستخدم\n❌ فشل: {failed}")
    
    context.user_data.clear()
    return ConversationHandler.END

async def admins_panel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.callback_query:
        return
        
    query = update.callback_query
    await query.answer()
    
    admins_text = "\n".join([f"• <code>{admin}</code>" for admin in bot_data['admins']]) if bot_data['admins'] else "لا يوجد"
    
    keyboard = [
        [InlineKeyboardButton("➕ إضافة إداري", callback_data="add_admin_info")],
        [InlineKeyboardButton("➖ حذف إداري", callback_data="remove_admin_info")],
        [InlineKeyboardButton("🔙 رجوع", callback_data="main_panel")]
    ]
    
    text = f"🔨 <b>الإداريين</b>\n\n{admins_text}\n\nاستخدم: /addadmin <user_id>"
    await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode=ParseMode.HTML)

async def banned_list(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.callback_query:
        return
        
    query = update.callback_query
    await query.answer()
    
    banned_text = "\n".join([f"• <code>{user}</code>" for user in bot_data['banned']]) if bot_data['banned'] else "لا يوجد"
    
    keyboard = [
        [InlineKeyboardButton("🚫 حظر مستخدم", callback_data="ban_user_info")],
        [InlineKeyboardButton("✅ إلغاء حظر", callback_data="unban_user_info")],
        [InlineKeyboardButton("🔙 رجوع", callback_data="main_panel")]
    ]
    
    text = f"🚫 <b>المحظورين</b>\n\n{banned_text}\n\nاستخدم: /ban <user_id> أو /unban <user_id>"
    await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode=ParseMode.HTML)

async def vip_panel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.callback_query:
        return
        
    query = update.callback_query
    await query.answer()
    
    vip_text = "\n".join([f"• <code>{user}</code>" for user in bot_data['vip']]) if bot_data['vip'] else "لا يوجد"
    
    keyboard = [
        [InlineKeyboardButton("⭐ إضافة VIP", callback_data="add_vip_info")],
        [InlineKeyboardButton("➖ إزالة VIP", callback_data="remove_vip_info")],
        [InlineKeyboardButton("🔙 رجوع", callback_data="main_panel")]
    ]
    
    text = f"⭐ <b>مستخدمين VIP</b>\n\n{vip_text}\n\nاستخدم: /addvip <user_id> أو /removevip <user_id>"
    await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode=ParseMode.HTML)

async def settings_panel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.callback_query:
        return
        
    query = update.callback_query
    await query.answer()
    
    replies_status = "✅ مفعل" if bot_data['replies_enabled'] else "❌ معطل"
    
    keyboard = [
        [InlineKeyboardButton(f"💬 الردود: {replies_status}", callback_data="toggle_replies")],
        [InlineKeyboardButton("🔄 إعادة تعيين", callback_data="reset_confirm")],
        [InlineKeyboardButton("🔙 رجوع", callback_data="main_panel")]
    ]
    
    text = "⚙️ <b>الإعدادات</b>\n\nتخصيص إعدادات البوت"
    await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode=ParseMode.HTML)

async def maintenance_panel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.callback_query:
        return
        
    query = update.callback_query
    await query.answer()
    
    status = "✅ مفعل" if bot_data['maintenance'] else "❌ معطل"
    
    keyboard = [
        [InlineKeyboardButton(f"وضع الصيانة: {status}", callback_data="toggle_maintenance")],
        [InlineKeyboardButton("🔙 رجوع", callback_data="main_panel")]
    ]
    
    text = "🔧 <b>وضع الصيانة</b>\n\nعند التفعيل، لن يتمكن المستخدمون من استخدام البوت"
    await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode=ParseMode.HTML)

async def welcome_msg_panel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.callback_query:
        return
        
    query = update.callback_query
    await query.answer()
    
    current_msg = bot_data['welcome_msg']
    
    keyboard = [
        [InlineKeyboardButton("✏️ تعديل", callback_data="edit_welcome")],
        [InlineKeyboardButton("🔙 رجوع", callback_data="main_panel")]
    ]
    
    text = f"📝 <b>رسالة الترحيب الحالية:</b>\n\n{current_msg}\n\nاستخدم /setwelcome <الرسالة> للتعديل"
    await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode=ParseMode.HTML)

async def warnings_panel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.callback_query:
        return
        
    query = update.callback_query
    await query.answer()
    
    warnings_text = ""
    for user_id, count in bot_data['warnings'].items():
        user_name = bot_data['users'].get(user_id, {}).get('name', 'مجهول')
        warnings_text += f"• {user_name}: {count} تحذير\n"
    
    if not warnings_text:
        warnings_text = "لا توجد تحذيرات"
    
    keyboard = [
        [InlineKeyboardButton("⚠️ إضافة تحذير", callback_data="add_warning_info")],
        [InlineKeyboardButton("🔙 رجوع", callback_data="main_panel")]
    ]
    
    text = f"⚠️ <b>التحذيرات</b>\n\n{warnings_text}\n\nاستخدم: /warn <user_id>"
    await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode=ParseMode.HTML)

async def export_data(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.callback_query:
        return
        
    query = update.callback_query
    await query.answer("جاري تصدير البيانات...")
    
    await query.message.reply_document(
        document=open(DATA_FILE, 'rb'),
        filename=f"backup_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json",
        caption="📤 نسخة احتياطية من بيانات البوت"
    )
    
    await owner_panel(update, context)

async def detailed_report(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.callback_query:
        return
        
    query = update.callback_query
    await query.answer()
    
    total_warnings = sum(bot_data['warnings'].values())
    pending_count = sum(1 for msg in bot_data['messages'].values() if not msg.get('replied', False))
    
    text = f"""
📈 <b>تقرير مفصل</b>

👥 المستخدمين: {len(bot_data['users'])}
📨 الرسائل الكلية: {stats['total_messages']}
📩 رسائل معلقة: {pending_count}

🔨 الإداريين: {len(bot_data['admins'])}
🚫 المحظورين: {len(bot_data['banned'])}
⭐ VIP: {len(bot_data['vip'])}

⚠️ إجمالي التحذيرات: {total_warnings}

🔧 وضع الصيانة: {'✅ مفعل' if bot_data['maintenance'] else '❌ معطل'}
💬 الردود التلقائية: {'✅ مفعل' if bot_data['replies_enabled'] else '❌ معطل'}

📅 تاريخ التقرير: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}
    """
    
    keyboard = [[InlineKeyboardButton("🔙 رجوع", callback_data="main_panel")]]
    await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode=ParseMode.HTML)

async def handle_reply_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.callback_query:
        return ConversationHandler.END
        
    query = update.callback_query
    await query.answer()
    
    user_id = query.data.split("_")[1]
    context.user_data['replying_to'] = user_id
    
    user_name = bot_data['users'].get(user_id, {}).get('name', 'مجهول')
    
    await query.edit_message_text(f"✍️ <b>الرد على: {user_name}</b>\n\nأرسل رسالتك الآن:\n\n(أرسل /cancel للإلغاء)", parse_mode=ParseMode.HTML)
    
    return REPLY_STATE

async def handle_reply_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message or not update.effective_user:
        return ConversationHandler.END
        
    if update.effective_user.id != OWNER_ID:
        return ConversationHandler.END
    
    user_id = context.user_data.get('replying_to')
    if not user_id:
        return ConversationHandler.END
    
    message = update.message.text or ""
    
    try:
        await context.bot.send_message(
            chat_id=int(user_id),
            text=f"📬 <b>رد من {OWNER_NAME}:</b>\n\n{message}",
            parse_mode=ParseMode.HTML
        )
        await update.message.reply_text("✅ تم إرسال الرد بنجاح!")
        
        for msg_id, msg_info in bot_data['messages'].items():
            if str(msg_info['user_id']) == str(user_id):
                bot_data['messages'][msg_id]['replied'] = True
        save_data(bot_data)
        
    except Exception as e:
        await update.message.reply_text(f"❌ فشل الإرسال: {str(e)}")
    
    context.user_data.clear()
    return ConversationHandler.END

async def cancel_conversation(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message:
        return ConversationHandler.END
        
    await update.message.reply_text("❌ تم الإلغاء")
    context.user_data.clear()
    return ConversationHandler.END

async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_user or not update.message:
        return
        
    user = update.effective_user
    user_id = user.id
    text = update.message.text or ""
    
    if bot_data['maintenance'] and user_id != OWNER_ID:
        await update.message.reply_text("🔧 البوت في وضع الصيانة حالياً")
        return
    
    if str(user_id) in bot_data['banned']:
        await update.message.reply_text("🚫 أنت محظور من استخدام البوت")
        return
    
    if user_id != OWNER_ID:
        if text == "ℹ️ معلومات" or text == "معلومات" or text == "معلومات ℹ️":
            user_info = bot_data['users'].get(str(user_id), {})
            msg_count = user_info.get('message_count', 0)
            join_date = user_info.get('join_date', 'غير معروف')[:10]
            is_vip = "⭐ نعم" if str(user_id) in bot_data['vip'] else "❌ لا"
            
            info_text = f"""
ℹ️ <b>معلوماتك:</b>

👤 الاسم: {user.full_name}
🆔 ID: <code>{user_id}</code>
📅 انضممت: {join_date}

💬 رسائلك: {msg_count}
⭐ VIP: {is_vip}

📢 القناة: {CHANNEL_LINK}
            """
            await update.message.reply_text(info_text, parse_mode=ParseMode.HTML)
            return
        
        elif text == "📨 إرسال رسالة" or text == "إرسال رسالة":
            await update.message.reply_text("✍️ أرسل رسالتك الآن وسيتم إيصالها للمالك:")
            return
        msg_id = str(datetime.now().timestamp())
        bot_data['messages'][msg_id] = {
            'user_id': user_id,
            'user_name': user.full_name,
            'username': user.username or 'لا يوجد',
            'message': text,
            'date': str(datetime.now()),
            'replied': False
        }
        
        if str(user_id) in bot_data['users']:
            bot_data['users'][str(user_id)]['message_count'] += 1
        save_data(bot_data)
        
        stats['total_messages'] += 1
        stats['messages_today'] += 1
        save_stats(stats)
        
        owner_msg = f"""
📨 <b>رسالة جديدة!</b>

من: {user.full_name}
ID: <code>{user_id}</code>
Username: @{user.username or 'لا يوجد'}

━━━━━━━━━━━━━━━
💬 الرسالة:
{text}
        """
        
        keyboard = [
            [InlineKeyboardButton("💬 رد", callback_data=f"reply_{user_id}")],
            [InlineKeyboardButton("🚫 حظر", callback_data=f"ban_{user_id}"),
             InlineKeyboardButton("⭐ VIP", callback_data=f"vip_{user_id}")]
        ]
        
        try:
            await context.bot.send_message(
                chat_id=OWNER_ID,
                text=owner_msg,
                reply_markup=InlineKeyboardMarkup(keyboard),
                parse_mode=ParseMode.HTML
            )
            await update.message.reply_text("✅ تم إرسال رسالتك للمالك بنجاح!")
        except Exception as e:
            logger.error(f"خطأ في إرسال الرسالة للمالك: {e}")
            await update.message.reply_text("✅ تم حفظ رسالتك وسيتم إرسالها للمالك!")

async def button_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.callback_query or not update.effective_user:
        return
        
    query = update.callback_query
    await query.answer()
    
    data = query.data
    user_id = update.effective_user.id
    
    if user_id != OWNER_ID and str(user_id) not in bot_data['admins']:
        await query.answer("⛔ ليس لديك صلاحية!", show_alert=True)
        return
    
    if data == "main_panel":
        await owner_panel(update, context)
    elif data == "stats":
        await show_stats(update, context)
    elif data == "users_list":
        await users_list(update, context)
    elif data == "full_users_list":
        await full_users_list(update, context)
    elif data == "new_users":
        await new_users(update, context)
    elif data == "active_users":
        await active_users(update, context)
    elif data == "inactive_users":
        await inactive_users(update, context)
    elif data == "broadcast":
        await broadcast_menu(update, context)
    elif data == "pending_msgs":
        await pending_msgs(update, context)
    elif data.startswith("view_msg_"):
        await view_message(update, context)
    elif data == "admins_panel":
        await admins_panel(update, context)
    elif data == "banned_list":
        await banned_list(update, context)
    elif data == "vip_panel":
        await vip_panel(update, context)
    elif data == "settings":
        await settings_panel(update, context)
    elif data == "maintenance":
        await maintenance_panel(update, context)
    elif data == "welcome_msg":
        await welcome_msg_panel(update, context)
    elif data == "warnings_panel":
        await warnings_panel(update, context)
    elif data == "export_data":
        await export_data(update, context)
    elif data == "detailed_report":
        await detailed_report(update, context)
    elif data == "toggle_maintenance":
        bot_data['maintenance'] = not bot_data['maintenance']
        save_data(bot_data)
        await maintenance_panel(update, context)
    elif data == "toggle_replies":
        bot_data['replies_enabled'] = not bot_data['replies_enabled']
        save_data(bot_data)
        await settings_panel(update, context)
    elif data == "reset_confirm":
        keyboard = [
            [InlineKeyboardButton("✅ نعم، امسح كل شيء", callback_data="reset_yes")],
            [InlineKeyboardButton("❌ إلغاء", callback_data="settings")]
        ]
        text = "⚠️ <b>تحذير!</b>\n\nهل أنت متأكد من إعادة تعيين جميع البيانات؟\nسيتم حذف كل شيء!"
        await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode=ParseMode.HTML)
    elif data == "reset_yes":
        bot_data['users'] = {}
        bot_data['admins'] = []
        bot_data['banned'] = []
        bot_data['vip'] = []
        bot_data['messages'] = {}
        bot_data['warnings'] = {}
        save_data(bot_data)
        stats['total_messages'] = 0
        stats['total_users'] = 0
        stats['messages_today'] = 0
        save_stats(stats)
        await query.answer("✅ تم إعادة تعيين البيانات!", show_alert=True)
        await owner_panel(update, context)
    elif data == "edit_welcome":
        await query.answer("استخدم: /setwelcome <الرسالة>", show_alert=True)
    elif data.startswith("ban_"):
        user_id = data.split("_")[1]
        if user_id not in bot_data['banned']:
            bot_data['banned'].append(user_id)
            save_data(bot_data)
        await query.answer("✅ تم حظر المستخدم!", show_alert=True)
    elif data.startswith("vip_"):
        user_id = data.split("_")[1]
        if user_id not in bot_data['vip']:
            bot_data['vip'].append(user_id)
            save_data(bot_data)
        await query.answer("✅ تم إضافة المستخدم لـ VIP!", show_alert=True)
    else:
        info_messages = {
            "add_admin_info": "استخدم: /addadmin <user_id>",
            "remove_admin_info": "استخدم: /removeadmin <user_id>",
            "ban_user_info": "استخدم: /ban <user_id>",
            "unban_user_info": "استخدم: /unban <user_id>",
            "add_vip_info": "استخدم: /addvip <user_id>",
            "remove_vip_info": "استخدم: /removevip <user_id>",
            "add_warning_info": "استخدم: /warn <user_id>"
        }
        if data in info_messages:
            await query.answer(info_messages[data], show_alert=True)

async def broadcast_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_user or not update.message:
        return
        
    if update.effective_user.id != OWNER_ID:
        return
    
    if not context.args:
        await update.message.reply_text("📢 الاستخدام: /broadcast <الرسالة>")
        return
    
    message = ' '.join(context.args)
    success = 0
    failed = 0
    
    for user_id in bot_data['users'].keys():
        try:
            await context.bot.send_message(chat_id=int(user_id), text=message)
            success += 1
        except:
            failed += 1
    
    await update.message.reply_text(f"✅ تم الإرسال لـ {success} مستخدم\n❌ فشل: {failed}")

async def ban_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_user or not update.message:
        return
        
    if update.effective_user.id != OWNER_ID:
        return
    
    if not context.args:
        await update.message.reply_text("🚫 الاستخدام: /ban <user_id>")
        return
    
    user_id = context.args[0]
    if user_id not in bot_data['banned']:
        bot_data['banned'].append(user_id)
        save_data(bot_data)
    
    await update.message.reply_text(f"✅ تم حظر المستخدم {user_id}")

async def unban_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_user or not update.message:
        return
        
    if update.effective_user.id != OWNER_ID:
        return
    
    if not context.args:
        await update.message.reply_text("✅ الاستخدام: /unban <user_id>")
        return
    
    user_id = context.args[0]
    if user_id in bot_data['banned']:
        bot_data['banned'].remove(user_id)
        save_data(bot_data)
    
    await update.message.reply_text(f"✅ تم إلغاء حظر المستخدم {user_id}")

async def addadmin_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_user or not update.message:
        return
        
    if update.effective_user.id != OWNER_ID:
        return
    
    if not context.args:
        await update.message.reply_text("🔨 الاستخدام: /addadmin <user_id>")
        return
    
    user_id = context.args[0]
    if user_id not in bot_data['admins']:
        bot_data['admins'].append(user_id)
        save_data(bot_data)
    
    await update.message.reply_text(f"✅ تم إضافة {user_id} كإداري")

async def removeadmin_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_user or not update.message:
        return
        
    if update.effective_user.id != OWNER_ID:
        return
    
    if not context.args:
        await update.message.reply_text("➖ الاستخدام: /removeadmin <user_id>")
        return
    
    user_id = context.args[0]
    if user_id in bot_data['admins']:
        bot_data['admins'].remove(user_id)
        save_data(bot_data)
    
    await update.message.reply_text(f"✅ تم حذف {user_id} من الإداريين")

async def addvip_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_user or not update.message:
        return
        
    if update.effective_user.id != OWNER_ID:
        return
    
    if not context.args:
        await update.message.reply_text("⭐ الاستخدام: /addvip <user_id>")
        return
    
    user_id = context.args[0]
    if user_id not in bot_data['vip']:
        bot_data['vip'].append(user_id)
        save_data(bot_data)
    
    await update.message.reply_text(f"✅ تم إضافة {user_id} لـ VIP")

async def removevip_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_user or not update.message:
        return
        
    if update.effective_user.id != OWNER_ID:
        return
    
    if not context.args:
        await update.message.reply_text("➖ الاستخدام: /removevip <user_id>")
        return
    
    user_id = context.args[0]
    if user_id in bot_data['vip']:
        bot_data['vip'].remove(user_id)
        save_data(bot_data)
    
    await update.message.reply_text(f"✅ تم إزالة {user_id} من VIP")

async def warn_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_user or not update.message:
        return
        
    if update.effective_user.id != OWNER_ID:
        return
    
    if not context.args:
        await update.message.reply_text("⚠️ الاستخدام: /warn <user_id>")
        return
    
    user_id = context.args[0]
    
    if user_id not in bot_data['warnings']:
        bot_data['warnings'][user_id] = 0
    
    bot_data['warnings'][user_id] += 1
    save_data(bot_data)
    
    await update.message.reply_text(f"⚠️ تم إضافة تحذير للمستخدم {user_id}\nإجمالي التحذيرات: {bot_data['warnings'][user_id]}")

async def setwelcome_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_user or not update.message:
        return
        
    if update.effective_user.id != OWNER_ID:
        return
    
    if not context.args:
        await update.message.reply_text("📝 الاستخدام: /setwelcome <الرسالة>")
        return
    
    message = ' '.join(context.args)
    bot_data['welcome_msg'] = message
    save_data(bot_data)
    
    await update.message.reply_text("✅ تم تحديث رسالة الترحيب!")

async def backup_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_user or not update.message:
        return
        
    if update.effective_user.id != OWNER_ID:
        return
    
    await update.message.reply_document(
        document=open(DATA_FILE, 'rb'),
        filename=f"backup_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json",
        caption="📤 نسخة احتياطية من بيانات البوت"
    )

async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_user or not update.message:
        return
        
    if update.effective_user.id != OWNER_ID:
        return
    
    help_text = """
📚 <b>قائمة الأوامر المتاحة للمالك:</b>

1️⃣ <b>إدارة عامة:</b>
/start - لوحة التحكم
/help - قائمة الأوامر

2️⃣ <b>إدارة المستخدمين:</b>
/ban <user_id> - حظر مستخدم
/unban <user_id> - إلغاء حظر
/broadcast <رسالة> - إذاعة

3️⃣ <b>إدارة الإداريين:</b>
/addadmin <user_id> - إضافة إداري
/removeadmin <user_id> - حذف إداري

4️⃣ <b>إدارة VIP:</b>
/addvip <user_id> - إضافة VIP
/removevip <user_id> - إزالة VIP

5️⃣ <b>إدارة التحذيرات:</b>
/warn <user_id> - إضافة تحذير

6️⃣ <b>إدارة البيانات:</b>
/backup - نسخ احتياطي
/setwelcome <رسالة> - تغيير الترحيب
    """
    
    await update.message.reply_text(help_text, parse_mode=ParseMode.HTML)

def main():
    application = Application.builder().token(BOT_TOKEN).build()
    
    reply_handler = ConversationHandler(
        entry_points=[CallbackQueryHandler(handle_reply_start, pattern=r'^reply_\d+$')],
        states={
            REPLY_STATE: [MessageHandler(filters.TEXT & ~filters.COMMAND, handle_reply_message)]
        },
        fallbacks=[CommandHandler('cancel', cancel_conversation)]
    )
    
    broadcast_handler = ConversationHandler(
        entry_points=[
            CallbackQueryHandler(broadcast_all, pattern='^broadcast_all$'),
            CallbackQueryHandler(broadcast_vip, pattern='^broadcast_vip$')
        ],
        states={
            BROADCAST_STATE: [MessageHandler(filters.TEXT & ~filters.COMMAND, handle_broadcast)]
        },
        fallbacks=[CommandHandler('cancel', cancel_conversation)]
    )
    
    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("help", help_cmd))
    application.add_handler(CommandHandler("broadcast", broadcast_cmd))
    application.add_handler(CommandHandler("ban", ban_cmd))
    application.add_handler(CommandHandler("unban", unban_cmd))
    application.add_handler(CommandHandler("addadmin", addadmin_cmd))
    application.add_handler(CommandHandler("removeadmin", removeadmin_cmd))
    application.add_handler(CommandHandler("addvip", addvip_cmd))
    application.add_handler(CommandHandler("removevip", removevip_cmd))
    application.add_handler(CommandHandler("warn", warn_cmd))
    application.add_handler(CommandHandler("setwelcome", setwelcome_cmd))
    application.add_handler(CommandHandler("backup", backup_cmd))
    
    application.add_handler(reply_handler)
    application.add_handler(broadcast_handler)
    application.add_handler(CallbackQueryHandler(button_handler))
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))
    
    logger.info("🚀 البوت يعمل الآن...")
    application.run_polling(allowed_updates=Update.ALL_TYPES)

if __name__ == '__main__':
    main()
