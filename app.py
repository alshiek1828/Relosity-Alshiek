from flask import Flask, render_template, request, jsonify, session
from flask_sqlalchemy import SQLAlchemy
from flask_cors import CORS
from flask_login import LoginManager, UserMixin, login_user, logout_user, login_required, current_user
from werkzeug.security import generate_password_hash, check_password_hash
import os
from datetime import datetime
import json
import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity
import nltk
import re
# from sentence_transformers import SentenceTransformer
import pickle
# import redis
# from celery import Celery

# تحميل البيانات المطلوبة لـ NLTK
try:
    nltk.data.find('tokenizers/punkt')
except LookupError:
    nltk.download('punkt')

try:
    nltk.data.find('corpora/stopwords')
except LookupError:
    nltk.download('stopwords')

app = Flask(__name__)
app.config['SECRET_KEY'] = 'your-secret-key-here'
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///ai_chatbot.db'
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

# إعداد CORS
CORS(app)

# إعداد قاعدة البيانات
db = SQLAlchemy(app)

# إعداد Redis للذاكرة المؤقتة (معلق مؤقتاً)
# redis_client = redis.Redis(host='localhost', port=6379, db=0, decode_responses=True)

# إعداد Celery للمهام الخلفية (معلق مؤقتاً)
# app.config['CELERY_BROKER_URL'] = 'redis://localhost:6379/0'
# app.config['CELERY_RESULT_BACKEND'] = 'redis://localhost:6379/0'

# celery = Celery(app.name, broker=app.config['CELERY_BROKER_URL'])
# celery.conf.update(app.config)

# إعداد Flask-Login
login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = 'login'

# نماذج قاعدة البيانات
class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    email = db.Column(db.String(120), unique=True, nullable=False)
    password_hash = db.Column(db.String(120), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    is_admin = db.Column(db.Boolean, default=False)

class Conversation(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    title = db.Column(db.String(200), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

class Message(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    conversation_id = db.Column(db.Integer, db.ForeignKey('conversation.id'), nullable=False)
    content = db.Column(db.Text, nullable=False)
    is_user = db.Column(db.Boolean, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    confidence_score = db.Column(db.Float, default=0.0)

class KnowledgeBase(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    question = db.Column(db.Text, nullable=False)
    answer = db.Column(db.Text, nullable=False)
    category = db.Column(db.String(100), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    usage_count = db.Column(db.Integer, default=0)
    confidence_score = db.Column(db.Float, default=0.0)

class LearningData(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    input_text = db.Column(db.Text, nullable=False)
    output_text = db.Column(db.Text, nullable=False)
    context = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    quality_score = db.Column(db.Float, default=0.0)

class APIKey(db.Model):
    """نموذج مفاتيح API"""
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    key_name = db.Column(db.String(100), nullable=False)
    api_key = db.Column(db.String(64), unique=True, nullable=False)
    is_active = db.Column(db.Boolean, default=True)
    permissions = db.Column(db.Text, nullable=True)  # JSON array of permissions
    rate_limit = db.Column(db.Integer, default=1000)  # requests per hour
    usage_count = db.Column(db.Integer, default=0)
    last_used = db.Column(db.DateTime, nullable=True)
    expires_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    
    def set_permissions(self, permissions):
        """تعيين الصلاحيات"""
        self.permissions = json.dumps(permissions)
    
    def get_permissions(self):
        """الحصول على الصلاحيات"""
        if self.permissions:
            return json.loads(self.permissions)
        return []
    
    def is_valid(self):
        """التحقق من صحة المفتاح"""
        if not self.is_active:
            return False
        if self.expires_at and self.expires_at < datetime.utcnow():
            return False
        return True

# نظام الذكاء الاصطناعي
class AILearningSystem:
    def __init__(self):
        self.vectorizer = TfidfVectorizer(max_features=1000, stop_words='english')
        # self.sentence_model = SentenceTransformer('all-MiniLM-L6-v2')  # معلق مؤقتاً
        self.knowledge_vectors = None
        self.knowledge_texts = []
        self.load_knowledge_base()
        
    def load_knowledge_base(self):
        """تحميل قاعدة المعرفة من قاعدة البيانات"""
        knowledge_items = KnowledgeBase.query.all()
        if knowledge_items:
            self.knowledge_texts = [item.question + " " + item.answer for item in knowledge_items]
            if self.knowledge_texts:
                self.knowledge_vectors = self.vectorizer.fit_transform(self.knowledge_texts)
    
    def preprocess_text(self, text):
        """معالجة النص قبل التحليل"""
        # إزالة الأحرف الخاصة والرموز
        text = re.sub(r'[^\w\s]', '', text.lower())
        # إزالة الأرقام
        text = re.sub(r'\d+', '', text)
        # إزالة المسافات الزائدة
        text = ' '.join(text.split())
        return text
    
    def find_similar_knowledge(self, query, threshold=0.3):
        """البحث عن المعرفة المشابهة"""
        if not self.knowledge_vectors is None and len(self.knowledge_texts) > 0:
            query_vector = self.vectorizer.transform([self.preprocess_text(query)])
            similarities = cosine_similarity(query_vector, self.knowledge_vectors)[0]
            
            # العثور على أفضل النتائج
            best_indices = np.argsort(similarities)[::-1]
            results = []
            
            for idx in best_indices:
                if similarities[idx] > threshold:
                    knowledge_item = KnowledgeBase.query.filter_by(
                        question=self.knowledge_texts[idx].split(" ")[0]
                    ).first()
                    if knowledge_item:
                        results.append({
                            'knowledge': knowledge_item,
                            'similarity': similarities[idx]
                        })
            
            return results
        return []
    
    def generate_response(self, user_input, conversation_history=None):
        """توليد رد الذكاء الاصطناعي"""
        # البحث في قاعدة المعرفة
        similar_knowledge = self.find_similar_knowledge(user_input)
        
        if similar_knowledge:
            # استخدام المعرفة الموجودة
            best_match = similar_knowledge[0]
            response = best_match['knowledge'].answer
            confidence = best_match['similarity']
            
            # تحديث عداد الاستخدام
            best_match['knowledge'].usage_count += 1
            db.session.commit()
            
            return response, confidence
        else:
            # توليد رد جديد بناءً على السياق
            response = self.generate_contextual_response(user_input, conversation_history)
            return response, 0.5
    
    def generate_contextual_response(self, user_input, conversation_history=None):
        """توليد رد بناءً على السياق"""
        # ردود افتراضية ذكية
        responses = {
            'greeting': [
                "مرحباً! كيف يمكنني مساعدتك اليوم؟",
                "أهلاً وسهلاً! أنا هنا لمساعدتك.",
                "مرحباً بك! ما الذي تود التحدث عنه؟"
            ],
            'question': [
                "هذا سؤال مثير للاهتمام. دعني أفكر في ذلك...",
                "أفهم سؤالك. إليك ما أعرفه عن هذا الموضوع:",
                "سؤال ممتاز! بناءً على معرفتي:"
            ],
            'thanks': [
                "العفو! سعيد أنني استطعت المساعدة.",
                "لا شكر على واجب! أنا هنا دائماً لمساعدتك.",
                "من دواعي سروري! هل هناك شيء آخر يمكنني مساعدتك فيه؟"
            ],
            'default': [
                "أفهم ما تقصده. دعني أساعدك في ذلك.",
                "هذا موضوع مثير للاهتمام. هل يمكنك توضيح المزيد؟",
                "أقدر مشاركتك هذا معي. ما رأيك في...",
                "أفهم وجهة نظرك. إليك ما أفكر فيه..."
            ]
        }
        
        # تحليل نوع المدخل
        user_input_lower = user_input.lower()
        
        if any(word in user_input_lower for word in ['مرحبا', 'أهلا', 'سلام', 'هلا']):
            return np.random.choice(responses['greeting'])
        elif '؟' in user_input or '?' in user_input:
            return np.random.choice(responses['question'])
        elif any(word in user_input_lower for word in ['شكرا', 'مشكور', 'شكر']):
            return np.random.choice(responses['thanks'])
        else:
            return np.random.choice(responses['default'])
    
    def learn_from_interaction(self, user_input, ai_response, user_feedback=None):
        """التعلم من التفاعل"""
        # حفظ التفاعل في قاعدة البيانات
        learning_data = LearningData(
            input_text=user_input,
            output_text=ai_response,
            quality_score=user_feedback if user_feedback else 0.5
        )
        db.session.add(learning_data)
        
        # إذا كان الرد جيد، إضافته لقاعدة المعرفة
        if user_feedback and user_feedback > 0.7:
            knowledge_item = KnowledgeBase(
                question=user_input,
                answer=ai_response,
                confidence_score=user_feedback
            )
            db.session.add(knowledge_item)
        
        db.session.commit()
        
        # إعادة تحميل قاعدة المعرفة
        self.load_knowledge_base()

# تهيئة نظام الذكاء الاصطناعي (سيتم إنشاؤه داخل سياق التطبيق)
ai_system = None

def init_ai_system():
    """تهيئة نظام الذكاء الاصطناعي"""
    global ai_system
    if ai_system is None:
        ai_system = AILearningSystem()
    return ai_system

@login_manager.user_loader
def load_user(user_id):
    return User.query.get(int(user_id))

# الصفحات الرئيسية
@app.route('/')
def index():
    return render_template('index.html')

@app.route('/chat')
@login_required
def chat():
    return render_template('chat.html')

@app.route('/admin')
@login_required
def admin():
    if not current_user.is_admin:
        return "غير مسموح لك بالوصول لهذه الصفحة", 403
    return render_template('admin.html')

# API للمحادثة
@app.route('/api/chat', methods=['POST'])
@login_required
def chat_api():
    data = request.get_json()
    user_input = data.get('message', '')
    conversation_id = data.get('conversation_id')
    
    if not user_input:
        return jsonify({'error': 'الرسالة فارغة'}), 400
    
    # توليد الرد
    conversation_history = []
    if conversation_id:
        messages = Message.query.filter_by(conversation_id=conversation_id).order_by(Message.created_at.desc()).limit(10).all()
        conversation_history = [{'content': msg.content, 'is_user': msg.is_user} for msg in reversed(messages)]
    
    ai_system = init_ai_system()
    ai_response, confidence = ai_system.generate_response(user_input, conversation_history)
    
    # حفظ الرسالة في قاعدة البيانات
    if conversation_id:
        # إضافة رسالة المستخدم
        user_message = Message(
            conversation_id=conversation_id,
            content=user_input,
            is_user=True
        )
        db.session.add(user_message)
        
        # إضافة رد الذكاء الاصطناعي
        ai_message = Message(
            conversation_id=conversation_id,
            content=ai_response,
            is_user=False,
            confidence_score=confidence
        )
        db.session.add(ai_message)
        
        db.session.commit()
    
    return jsonify({
        'response': ai_response,
        'confidence': confidence,
        'conversation_id': conversation_id
    })

# API لإنشاء محادثة جديدة
@app.route('/api/conversations', methods=['POST'])
@login_required
def create_conversation():
    data = request.get_json()
    title = data.get('title', 'محادثة جديدة')
    
    conversation = Conversation(
        user_id=current_user.id,
        title=title
    )
    db.session.add(conversation)
    db.session.commit()
    
    return jsonify({
        'conversation_id': conversation.id,
        'title': conversation.title
    })

# API للحصول على المحادثات
@app.route('/api/conversations')
@login_required
def get_conversations():
    conversations = Conversation.query.filter_by(user_id=current_user.id).order_by(Conversation.updated_at.desc()).all()
    
    return jsonify([{
        'id': conv.id,
        'title': conv.title,
        'created_at': conv.created_at.isoformat(),
        'updated_at': conv.updated_at.isoformat()
    } for conv in conversations])

# API للحصول على رسائل المحادثة
@app.route('/api/conversations/<int:conversation_id>/messages')
@login_required
def get_messages(conversation_id):
    conversation = Conversation.query.get_or_404(conversation_id)
    if conversation.user_id != current_user.id:
        return jsonify({'error': 'غير مسموح لك بالوصول لهذه المحادثة'}), 403
    
    messages = Message.query.filter_by(conversation_id=conversation_id).order_by(Message.created_at.asc()).all()
    
    return jsonify([{
        'id': msg.id,
        'content': msg.content,
        'is_user': msg.is_user,
        'created_at': msg.created_at.isoformat(),
        'confidence_score': msg.confidence_score
    } for msg in messages])

# API للتعلم من التفاعل
@app.route('/api/learn', methods=['POST'])
@login_required
def learn_from_feedback():
    data = request.get_json()
    user_input = data.get('user_input')
    ai_response = data.get('ai_response')
    feedback_score = data.get('feedback_score', 0.5)
    
    ai_system = init_ai_system()
    ai_system.learn_from_interaction(user_input, ai_response, feedback_score)
    
    return jsonify({'status': 'success'})

# API لإدارة قاعدة المعرفة (للمديرين)
@app.route('/api/knowledge', methods=['GET', 'POST'])
@login_required
def manage_knowledge():
    if not current_user.is_admin:
        return jsonify({'error': 'غير مسموح لك بالوصول لهذه الصفحة'}), 403
    
    if request.method == 'GET':
        knowledge_items = KnowledgeBase.query.all()
        return jsonify([{
            'id': item.id,
            'question': item.question,
            'answer': item.answer,
            'category': item.category,
            'usage_count': item.usage_count,
            'confidence_score': item.confidence_score,
            'created_at': item.created_at.isoformat()
        } for item in knowledge_items])
    
    elif request.method == 'POST':
        data = request.get_json()
        knowledge_item = KnowledgeBase(
            question=data.get('question'),
            answer=data.get('answer'),
            category=data.get('category'),
            confidence_score=data.get('confidence_score', 0.5)
        )
        db.session.add(knowledge_item)
        db.session.commit()
        
        # إعادة تحميل قاعدة المعرفة
        ai_system = init_ai_system()
        ai_system.load_knowledge_base()
        
        return jsonify({'status': 'success', 'id': knowledge_item.id})

# API لإدارة مفاتيح API
@app.route('/api/api-keys', methods=['GET', 'POST', 'PUT', 'DELETE'])
@login_required
def manage_api_keys():
    """إدارة مفاتيح API للمستخدم"""
    if request.method == 'GET':
        # الحصول على مفاتيح API للمستخدم الحالي
        api_keys = APIKey.query.filter_by(user_id=current_user.id).all()
        return jsonify([{
            'id': key.id,
            'key_name': key.key_name,
            'api_key': key.api_key[:8] + '...' if key.api_key else None,
            'full_api_key': key.api_key,  # فقط للعرض الأولي
            'is_active': key.is_active,
            'permissions': json.loads(key.permissions) if key.permissions else [],
            'rate_limit': key.rate_limit,
            'usage_count': key.usage_count,
            'last_used': key.last_used.isoformat() if key.last_used else None,
            'expires_at': key.expires_at.isoformat() if key.expires_at else None,
            'created_at': key.created_at.isoformat()
        } for key in api_keys])
    
    elif request.method == 'POST':
        # إنشاء مفتاح API جديد
        data = request.get_json()
        key_name = data.get('key_name', 'API Key')
        permissions = data.get('permissions', ['chat', 'search'])
        rate_limit = data.get('rate_limit', 1000)
        expires_days = data.get('expires_days', 365)
        
        # توليد مفتاح API آمن
        import secrets
        api_key = secrets.token_urlsafe(32)
        
        # حساب تاريخ الانتهاء
        from datetime import timedelta
        expires_at = datetime.utcnow() + timedelta(days=expires_days)
        
        new_key = APIKey(
            user_id=current_user.id,
            key_name=key_name,
            api_key=api_key,
            permissions=json.dumps(permissions),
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
    
    elif request.method == 'PUT':
        # تحديث مفتاح API
        data = request.get_json()
        key_id = data.get('key_id')
        
        if not key_id:
            return jsonify({'error': 'معرف المفتاح مطلوب'}), 400
        
        api_key = APIKey.query.filter_by(id=key_id, user_id=current_user.id).first()
        if not api_key:
            return jsonify({'error': 'المفتاح غير موجود'}), 404
        
        # تحديث البيانات
        if 'key_name' in data:
            api_key.key_name = data['key_name']
        if 'permissions' in data:
            api_key.permissions = json.dumps(data['permissions'])
        if 'rate_limit' in data:
            api_key.rate_limit = data['rate_limit']
        if 'is_active' in data:
            api_key.is_active = data['is_active']
        
        db.session.commit()
        
        return jsonify({'status': 'success'})
    
    elif request.method == 'DELETE':
        # حذف مفتاح API
        key_id = request.args.get('key_id')
        
        if not key_id:
            return jsonify({'error': 'معرف المفتاح مطلوب'}), 400
        
        api_key = APIKey.query.filter_by(id=key_id, user_id=current_user.id).first()
        if not api_key:
            return jsonify({'error': 'المفتاح غير موجود'}), 404
        
        db.session.delete(api_key)
        db.session.commit()
        
        return jsonify({'status': 'success'})

# صفحة إدارة مفاتيح API
@app.route('/api-keys')
@login_required
def api_keys_page():
    """صفحة إدارة مفاتيح API"""
    return render_template('api_keys.html')

# صفحة توثيق API
@app.route('/api-docs')
def api_docs():
    """صفحة توثيق API"""
    return render_template('api_docs.html')

# API للبحث في قاعدة المعرفة
@app.route('/api/search')
@login_required
def search_knowledge():
    query = request.args.get('q', '')
    if not query:
        return jsonify({'error': 'استعلام البحث فارغ'}), 400
    
    ai_system = init_ai_system()
    results = ai_system.find_similar_knowledge(query)
    
    return jsonify([{
        'id': result['knowledge'].id,
        'question': result['knowledge'].question,
        'answer': result['knowledge'].answer,
        'similarity': result['similarity']
    } for result in results])

# نظام المصادقة
@app.route('/api/register', methods=['POST'])
def register():
    data = request.get_json()
    username = data.get('username')
    email = data.get('email')
    password = data.get('password')
    
    if not username or not email or not password:
        return jsonify({'error': 'جميع الحقول مطلوبة'}), 400
    
    if User.query.filter_by(username=username).first():
        return jsonify({'error': 'اسم المستخدم موجود بالفعل'}), 400
    
    if User.query.filter_by(email=email).first():
        return jsonify({'error': 'البريد الإلكتروني موجود بالفعل'}), 400
    
    user = User(
        username=username,
        email=email,
        password_hash=generate_password_hash(password)
    )
    db.session.add(user)
    db.session.commit()
    
    return jsonify({'status': 'success'})

@app.route('/api/login', methods=['POST'])
def login():
    data = request.get_json()
    username = data.get('username')
    password = data.get('password')
    
    user = User.query.filter_by(username=username).first()
    
    if user and check_password_hash(user.password_hash, password):
        login_user(user)
        return jsonify({'status': 'success', 'user_id': user.id})
    else:
        return jsonify({'error': 'اسم المستخدم أو كلمة المرور غير صحيحة'}), 401

@app.route('/api/logout')
@login_required
def logout():
    logout_user()
    return jsonify({'status': 'success'})

@app.route('/api/user')
@login_required
def get_user():
    return jsonify({
        'id': current_user.id,
        'username': current_user.username,
        'email': current_user.email,
        'is_admin': current_user.is_admin
    })

# مهام Celery للتعلم الخلفي (معلق مؤقتاً)
# @celery.task
# def process_learning_data():
#     """معالجة بيانات التعلم في الخلفية"""
#     learning_data = LearningData.query.filter_by(quality_score=0.0).all()
#     
#     for data in learning_data:
#         # تحليل جودة البيانات
#         quality_score = ai_system.analyze_quality(data.input_text, data.output_text)
#         data.quality_score = quality_score
#         
#         # إذا كانت الجودة عالية، إضافتها لقاعدة المعرفة
#         if quality_score > 0.7:
#             knowledge_item = KnowledgeBase(
#                 question=data.input_text,
#                 answer=data.output_text,
#                 confidence_score=quality_score
#             )
#             db.session.add(knowledge_item)
#     
#     db.session.commit()
#     ai_system.load_knowledge_base()

# إضافة دالة تحليل الجودة لنظام الذكاء الاصطناعي
def analyze_quality(self, input_text, output_text):
    """تحليل جودة التفاعل"""
    # تحليل طول النص
    input_length = len(input_text.split())
    output_length = len(output_text.split())
    
    # تحليل التنوع في الكلمات
    input_words = set(input_text.lower().split())
    output_words = set(output_text.lower().split())
    
    # حساب النقاط
    length_score = min(1.0, (input_length + output_length) / 20)
    diversity_score = len(input_words.union(output_words)) / max(len(input_words), len(output_words))
    
    return (length_score + diversity_score) / 2

# إضافة الدالة للفئة
AILearningSystem.analyze_quality = analyze_quality

if __name__ == '__main__':
    with app.app_context():
        db.create_all()
        
        # إنشاء مستخدم مدير افتراضي
        if not User.query.filter_by(username='admin').first():
            admin_user = User(
                username='admin',
                email='admin@example.com',
                password_hash=generate_password_hash('admin123'),
                is_admin=True
            )
            db.session.add(admin_user)
            db.session.commit()
            
            # إنشاء مفتاح API افتراضي للمدير
            default_api_key = APIKey(
                user_id=admin_user.id,
                key_name='Default Admin Key',
                api_key='admin_default_key_123456789',
                permissions=json.dumps(['chat', 'search', 'knowledge', 'stats']),
                rate_limit=10000
            )
            db.session.add(default_api_key)
            db.session.commit()
    
    app.run(debug=True, host='0.0.0.0', port=5001)