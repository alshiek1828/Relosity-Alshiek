from flask import Blueprint, request, jsonify, current_app
from flask_login import login_required, current_user
from functools import wraps
import time
import logging
from datetime import datetime, timedelta
import hashlib
import secrets

# إنشاء Blueprint للـ API
api_bp = Blueprint('api', __name__, url_prefix='/api')

# إعداد السجلات
logger = logging.getLogger(__name__)

# معدل الطلبات (Rate Limiting)
rate_limits = {}

def rate_limit(max_requests=100, window=3600):
    """محدودية معدل الطلبات"""
    def decorator(f):
        @wraps(f)
        def decorated_function(*args, **kwargs):
            # الحصول على عنوان IP
            ip = request.environ.get('HTTP_X_FORWARDED_FOR', request.remote_addr)
            if ip:
                ip = ip.split(',')[0].strip()
            
            # فحص معدل الطلبات
            now = time.time()
            window_start = now - window
            
            if ip not in rate_limits:
                rate_limits[ip] = []
            
            # إزالة الطلبات القديمة
            rate_limits[ip] = [req_time for req_time in rate_limits[ip] if req_time > window_start]
            
            # فحص الحد الأقصى
            if len(rate_limits[ip]) >= max_requests:
                return jsonify({
                    'error': 'تم تجاوز الحد الأقصى للطلبات',
                    'retry_after': window
                }), 429
            
            # إضافة الطلب الحالي
            rate_limits[ip].append(now)
            
            return f(*args, **kwargs)
        return decorated_function
    return decorator

def api_key_required(f):
    """مطلوب مفتاح API"""
    @wraps(f)
    def decorated_function(*args, **kwargs):
        api_key = request.headers.get('X-API-Key')
        if not api_key:
            return jsonify({'error': 'مطلوب مفتاح API'}), 401
        
        # التحقق من صحة مفتاح API
        from models import APIKey
        key_obj = APIKey.query.filter_by(api_key=api_key, is_active=True).first()
        
        if not key_obj or not key_obj.is_valid():
            return jsonify({'error': 'مفتاح API غير صحيح أو منتهي الصلاحية'}), 401
        
        # تحديث إحصائيات الاستخدام
        key_obj.usage_count += 1
        key_obj.last_used = datetime.utcnow()
        
        from app import db
        db.session.commit()
        
        # إضافة معلومات المفتاح للطلب
        request.api_key = key_obj
        
        return f(*args, **kwargs)
    return decorated_function

# API للمحادثة
@api_bp.route('/chat', methods=['POST'])
@rate_limit(max_requests=60, window=3600)  # 60 طلب في الساعة
def chat():
    """API للمحادثة مع الذكاء الاصطناعي"""
    try:
        data = request.get_json()
        if not data:
            return jsonify({'error': 'البيانات مطلوبة'}), 400
        
        message = data.get('message', '').strip()
        conversation_id = data.get('conversation_id')
        user_id = data.get('user_id')
        
        if not message:
            return jsonify({'error': 'الرسالة مطلوبة'}), 400
        
        # تسجيل بداية المعالجة
        start_time = time.time()
        
        # الحصول على نظام الذكاء الاصطناعي
        from app import ai_system
        
        # تحضير تاريخ المحادثة
        conversation_history = []
        if conversation_id:
            from models import Message
            messages = Message.query.filter_by(conversation_id=conversation_id)\
                .order_by(Message.created_at.desc()).limit(10).all()
            conversation_history = [
                {'content': msg.content, 'is_user': msg.is_user} 
                for msg in reversed(messages)
            ]
        
        # توليد الرد
        response, confidence = ai_system.generate_response(
            message, 
            conversation_history
        )
        
        # حساب وقت المعالجة
        processing_time = (time.time() - start_time) * 1000  # بالميلي ثانية
        
        # حفظ الرسالة في قاعدة البيانات
        if conversation_id and user_id:
            from models import Message, Conversation
            from app import db
            
            # إضافة رسالة المستخدم
            user_message = Message(
                conversation_id=conversation_id,
                content=message,
                is_user=True,
                processing_time=processing_time
            )
            db.session.add(user_message)
            
            # إضافة رد الذكاء الاصطناعي
            ai_message = Message(
                conversation_id=conversation_id,
                content=response,
                is_user=False,
                confidence_score=confidence,
                processing_time=processing_time
            )
            db.session.add(ai_message)
            
            # تحديث وقت آخر رسالة
            conversation = Conversation.query.get(conversation_id)
            if conversation:
                conversation.last_message_at = datetime.utcnow()
                conversation.updated_at = datetime.utcnow()
            
            db.session.commit()
        
        # تسجيل التفاعل للتعلم
        ai_system.learn_from_interaction(message, response, context={
            'conversation_id': conversation_id,
            'user_id': user_id,
            'processing_time': processing_time
        })
        
        return jsonify({
            'response': response,
            'confidence': confidence,
            'conversation_id': conversation_id,
            'processing_time': processing_time,
            'timestamp': datetime.utcnow().isoformat()
        })
        
    except Exception as e:
        logger.error(f"خطأ في API المحادثة: {e}")
        return jsonify({'error': 'حدث خطأ في معالجة الطلب'}), 500

# API لإنشاء محادثة جديدة
@api_bp.route('/conversations', methods=['POST'])
@rate_limit(max_requests=20, window=3600)
def create_conversation():
    """إنشاء محادثة جديدة"""
    try:
        data = request.get_json()
        if not data:
            return jsonify({'error': 'البيانات مطلوبة'}), 400
        
        title = data.get('title', 'محادثة جديدة').strip()
        user_id = data.get('user_id')
        description = data.get('description', '')
        
        if not title:
            return jsonify({'error': 'عنوان المحادثة مطلوب'}), 400
        
        from models import Conversation
        from app import db
        
        conversation = Conversation(
            user_id=user_id,
            title=title,
            description=description
        )
        
        db.session.add(conversation)
        db.session.commit()
        
        return jsonify({
            'conversation_id': conversation.id,
            'title': conversation.title,
            'created_at': conversation.created_at.isoformat()
        })
        
    except Exception as e:
        logger.error(f"خطأ في إنشاء المحادثة: {e}")
        return jsonify({'error': 'حدث خطأ في إنشاء المحادثة'}), 500

# API للحصول على المحادثات
@api_bp.route('/conversations', methods=['GET'])
@rate_limit(max_requests=30, window=3600)
def get_conversations():
    """الحصول على قائمة المحادثات"""
    try:
        user_id = request.args.get('user_id')
        page = int(request.args.get('page', 1))
        per_page = int(request.args.get('per_page', 20))
        
        from models import Conversation
        
        query = Conversation.query
        if user_id:
            query = query.filter_by(user_id=user_id)
        
        conversations = query.order_by(Conversation.updated_at.desc())\
            .paginate(page=page, per_page=per_page, error_out=False)
        
        return jsonify({
            'conversations': [conv.to_dict() for conv in conversations.items],
            'total': conversations.total,
            'pages': conversations.pages,
            'current_page': page,
            'per_page': per_page
        })
        
    except Exception as e:
        logger.error(f"خطأ في الحصول على المحادثات: {e}")
        return jsonify({'error': 'حدث خطأ في الحصول على المحادثات'}), 500

# API للحصول على رسائل المحادثة
@api_bp.route('/conversations/<int:conversation_id>/messages', methods=['GET'])
@rate_limit(max_requests=50, window=3600)
def get_messages(conversation_id):
    """الحصول على رسائل المحادثة"""
    try:
        page = int(request.args.get('page', 1))
        per_page = int(request.args.get('per_page', 50))
        
        from models import Message
        
        messages = Message.query.filter_by(conversation_id=conversation_id)\
            .order_by(Message.created_at.asc())\
            .paginate(page=page, per_page=per_page, error_out=False)
        
        return jsonify({
            'messages': [msg.to_dict() for msg in messages.items],
            'total': messages.total,
            'pages': messages.pages,
            'current_page': page,
            'per_page': per_page
        })
        
    except Exception as e:
        logger.error(f"خطأ في الحصول على الرسائل: {e}")
        return jsonify({'error': 'حدث خطأ في الحصول على الرسائل'}), 500

# API لإدارة قاعدة المعرفة
@api_bp.route('/knowledge', methods=['GET', 'POST', 'PUT', 'DELETE'])
@rate_limit(max_requests=100, window=3600)
def manage_knowledge():
    """إدارة قاعدة المعرفة"""
    try:
        from models import KnowledgeBase
        from app import db, ai_system
        
        if request.method == 'GET':
            # البحث في قاعدة المعرفة
            query = request.args.get('q', '')
            category = request.args.get('category')
            page = int(request.args.get('page', 1))
            per_page = int(request.args.get('per_page', 20))
            
            knowledge_query = KnowledgeBase.query
            
            if query:
                knowledge_query = knowledge_query.filter(
                    KnowledgeBase.question.contains(query) |
                    KnowledgeBase.answer.contains(query)
                )
            
            if category:
                knowledge_query = knowledge_query.filter_by(category=category)
            
            knowledge_items = knowledge_query.order_by(KnowledgeBase.created_at.desc())\
                .paginate(page=page, per_page=per_page, error_out=False)
            
            return jsonify({
                'knowledge': [item.to_dict() for item in knowledge_items.items],
                'total': knowledge_items.total,
                'pages': knowledge_items.pages,
                'current_page': page,
                'per_page': per_page
            })
        
        elif request.method == 'POST':
            # إضافة معرفة جديدة
            data = request.get_json()
            if not data:
                return jsonify({'error': 'البيانات مطلوبة'}), 400
            
            knowledge_item = KnowledgeBase(
                question=data.get('question', ''),
                answer=data.get('answer', ''),
                category=data.get('category'),
                quality_score=data.get('quality_score', 0.0),
                confidence_score=data.get('confidence_score', 0.0)
            )
            
            if data.get('tags'):
                knowledge_item.set_tags(data['tags'])
            
            db.session.add(knowledge_item)
            db.session.commit()
            
            # إعادة تحميل قاعدة المعرفة
            ai_system.load_knowledge_base(KnowledgeBase.query.all())
            
            return jsonify({
                'status': 'success',
                'knowledge_id': knowledge_item.id
            })
        
        elif request.method == 'PUT':
            # تحديث معرفة موجودة
            data = request.get_json()
            knowledge_id = data.get('id')
            
            if not knowledge_id:
                return jsonify({'error': 'معرف المعرفة مطلوب'}), 400
            
            knowledge_item = KnowledgeBase.query.get(knowledge_id)
            if not knowledge_item:
                return jsonify({'error': 'المعرفة غير موجودة'}), 404
            
            # تحديث البيانات
            if 'question' in data:
                knowledge_item.question = data['question']
            if 'answer' in data:
                knowledge_item.answer = data['answer']
            if 'category' in data:
                knowledge_item.category = data['category']
            if 'tags' in data:
                knowledge_item.set_tags(data['tags'])
            
            knowledge_item.updated_at = datetime.utcnow()
            db.session.commit()
            
            return jsonify({'status': 'success'})
        
        elif request.method == 'DELETE':
            # حذف معرفة
            knowledge_id = request.args.get('id')
            
            if not knowledge_id:
                return jsonify({'error': 'معرف المعرفة مطلوب'}), 400
            
            knowledge_item = KnowledgeBase.query.get(knowledge_id)
            if not knowledge_item:
                return jsonify({'error': 'المعرفة غير موجودة'}), 404
            
            db.session.delete(knowledge_item)
            db.session.commit()
            
            return jsonify({'status': 'success'})
        
    except Exception as e:
        logger.error(f"خطأ في إدارة قاعدة المعرفة: {e}")
        return jsonify({'error': 'حدث خطأ في إدارة قاعدة المعرفة'}), 500

# API للبحث في قاعدة المعرفة
@api_bp.route('/search', methods=['GET'])
@rate_limit(max_requests=100, window=3600)
def search_knowledge():
    """البحث في قاعدة المعرفة"""
    try:
        query = request.args.get('q', '')
        if not query:
            return jsonify({'error': 'استعلام البحث مطلوب'}), 400
        
        from app import ai_system
        
        results = ai_system.find_similar_knowledge(query)
        
        # تحويل النتائج إلى تنسيق مناسب
        search_results = []
        for result in results:
            from models import KnowledgeBase
            knowledge_item = KnowledgeBase.query.filter_by(
                question=ai_system.knowledge_texts[result['index']].split(' ')[0]
            ).first()
            
            if knowledge_item:
                search_results.append({
                    'id': knowledge_item.id,
                    'question': knowledge_item.question,
                    'answer': knowledge_item.answer,
                    'similarity': result['similarity'],
                    'method': result['method']
                })
        
        return jsonify({
            'query': query,
            'results': search_results,
            'total': len(search_results)
        })
        
    except Exception as e:
        logger.error(f"خطأ في البحث: {e}")
        return jsonify({'error': 'حدث خطأ في البحث'}), 500

# API لإحصائيات النظام
@api_bp.route('/stats', methods=['GET'])
@rate_limit(max_requests=20, window=3600)
def get_stats():
    """الحصول على إحصائيات النظام"""
    try:
        from models import User, Conversation, Message, KnowledgeBase
        from app import ai_system
        
        # إحصائيات المستخدمين
        total_users = User.query.count()
        active_users = User.query.filter(User.last_login >= datetime.utcnow() - timedelta(days=30)).count()
        
        # إحصائيات المحادثات
        total_conversations = Conversation.query.count()
        recent_conversations = Conversation.query.filter(
            Conversation.created_at >= datetime.utcnow() - timedelta(days=7)
        ).count()
        
        # إحصائيات الرسائل
        total_messages = Message.query.count()
        ai_messages = Message.query.filter_by(is_user=False).count()
        
        # إحصائيات قاعدة المعرفة
        total_knowledge = KnowledgeBase.query.count()
        verified_knowledge = KnowledgeBase.query.filter_by(is_verified=True).count()
        
        # إحصائيات التعلم
        learning_stats = ai_system.get_learning_stats()
        
        return jsonify({
            'users': {
                'total': total_users,
                'active': active_users
            },
            'conversations': {
                'total': total_conversations,
                'recent': recent_conversations
            },
            'messages': {
                'total': total_messages,
                'ai_messages': ai_messages,
                'user_messages': total_messages - ai_messages
            },
            'knowledge': {
                'total': total_knowledge,
                'verified': verified_knowledge
            },
            'learning': learning_stats
        })
        
    except Exception as e:
        logger.error(f"خطأ في الحصول على الإحصائيات: {e}")
        return jsonify({'error': 'حدث خطأ في الحصول على الإحصائيات'}), 500

# API لإدارة مفاتيح API
@api_bp.route('/api-keys', methods=['GET', 'POST', 'DELETE'])
@api_key_required
def manage_api_keys():
    """إدارة مفاتيح API"""
    try:
        from models import APIKey
        from app import db
        
        if request.method == 'GET':
            # الحصول على مفاتيح API للمستخدم
            user_id = request.api_key.user_id
            api_keys = APIKey.query.filter_by(user_id=user_id).all()
            
            return jsonify({
                'api_keys': [key.to_dict() for key in api_keys]
            })
        
        elif request.method == 'POST':
            # إنشاء مفتاح API جديد
            data = request.get_json()
            key_name = data.get('key_name', 'API Key')
            permissions = data.get('permissions', ['chat', 'search'])
            rate_limit = data.get('rate_limit', 1000)
            expires_days = data.get('expires_days', 365)
            
            # توليد مفتاح API
            api_key = secrets.token_urlsafe(32)
            
            # حساب تاريخ الانتهاء
            expires_at = datetime.utcnow() + timedelta(days=expires_days)
            
            new_key = APIKey(
                user_id=request.api_key.user_id,
                key_name=key_name,
                api_key=api_key,
                permissions=permissions,
                rate_limit=rate_limit,
                expires_at=expires_at
            )
            
            db.session.add(new_key)
            db.session.commit()
            
            return jsonify({
                'status': 'success',
                'api_key': api_key,
                'key_id': new_key.id
            })
        
        elif request.method == 'DELETE':
            # حذف مفتاح API
            key_id = request.args.get('key_id')
            
            if not key_id:
                return jsonify({'error': 'معرف المفتاح مطلوب'}), 400
            
            api_key = APIKey.query.get(key_id)
            if not api_key or api_key.user_id != request.api_key.user_id:
                return jsonify({'error': 'المفتاح غير موجود'}), 404
            
            db.session.delete(api_key)
            db.session.commit()
            
            return jsonify({'status': 'success'})
        
    except Exception as e:
        logger.error(f"خطأ في إدارة مفاتيح API: {e}")
        return jsonify({'error': 'حدث خطأ في إدارة مفاتيح API'}), 500

# API للتعلم من التفاعل
@api_bp.route('/learn', methods=['POST'])
@rate_limit(max_requests=50, window=3600)
def learn_from_interaction():
    """التعلم من التفاعل"""
    try:
        data = request.get_json()
        if not data:
            return jsonify({'error': 'البيانات مطلوبة'}), 400
        
        user_input = data.get('user_input', '')
        ai_response = data.get('ai_response', '')
        feedback_score = data.get('feedback_score', 0.5)
        context = data.get('context', {})
        
        if not user_input or not ai_response:
            return jsonify({'error': 'المدخلات والرد مطلوبان'}), 400
        
        from app import ai_system
        
        # التعلم من التفاعل
        ai_system.learn_from_interaction(
            user_input, 
            ai_response, 
            feedback_score, 
            context
        )
        
        return jsonify({'status': 'success'})
        
    except Exception as e:
        logger.error(f"خطأ في التعلم: {e}")
        return jsonify({'error': 'حدث خطأ في التعلم'}), 500

# API لتدريب النموذج
@api_bp.route('/train', methods=['POST'])
@rate_limit(max_requests=5, window=3600)
def train_model():
    """تدريب النموذج"""
    try:
        from models import LearningData
        from app import ai_system, db
        
        # الحصول على بيانات التعلم غير المعالجة
        learning_data = LearningData.query.filter_by(is_processed=False).limit(1000).all()
        
        if not learning_data:
            return jsonify({'error': 'لا توجد بيانات تدريب'}), 400
        
        # تحضير البيانات
        training_data = []
        for data in learning_data:
            training_data.append({
                'input': data.input_text,
                'output': data.output_text,
                'quality_score': data.quality_score
            })
            
            # تحديث حالة المعالجة
            data.is_processed = True
            data.processed_at = datetime.utcnow()
        
        # تدريب النموذج
        success = ai_system.train_model(training_data)
        
        if success:
            db.session.commit()
            return jsonify({'status': 'success', 'trained_samples': len(training_data)})
        else:
            return jsonify({'error': 'فشل في تدريب النموذج'}), 500
        
    except Exception as e:
        logger.error(f"خطأ في تدريب النموذج: {e}")
        return jsonify({'error': 'حدث خطأ في تدريب النموذج'}), 500

# معالج الأخطاء
@api_bp.errorhandler(404)
def not_found(error):
    return jsonify({'error': 'المسار غير موجود'}), 404

@api_bp.errorhandler(500)
def internal_error(error):
    return jsonify({'error': 'خطأ داخلي في الخادم'}), 500

@api_bp.errorhandler(429)
def rate_limit_exceeded(error):
    return jsonify({'error': 'تم تجاوز الحد الأقصى للطلبات'}), 429