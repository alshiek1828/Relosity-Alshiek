from flask import Flask, render_template, request, jsonify
from flask_sqlalchemy import SQLAlchemy
from flask_cors import CORS
from werkzeug.security import generate_password_hash, check_password_hash
import os
from datetime import datetime
import json
import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity
import nltk
import re
import random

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

# نماذج قاعدة البيانات
class User(db.Model):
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

# نظام الذكاء الاصطناعي المبسط
class SimpleAISystem:
    def __init__(self):
        self.vectorizer = TfidfVectorizer(max_features=1000, stop_words='english')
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
        text = re.sub(r'[^\w\s]', '', text.lower())
        text = re.sub(r'\d+', '', text)
        text = ' '.join(text.split())
        return text
    
    def find_similar_knowledge(self, query, threshold=0.3):
        """البحث عن المعرفة المشابهة"""
        if not self.knowledge_vectors is None and len(self.knowledge_texts) > 0:
            query_vector = self.vectorizer.transform([self.preprocess_text(query)])
            similarities = cosine_similarity(query_vector, self.knowledge_vectors)[0]
            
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
        similar_knowledge = self.find_similar_knowledge(user_input)
        
        if similar_knowledge:
            best_match = similar_knowledge[0]
            response = best_match['knowledge'].answer
            confidence = best_match['similarity']
            
            best_match['knowledge'].usage_count += 1
            db.session.commit()
            
            return response, confidence
        else:
            response = self.generate_contextual_response(user_input, conversation_history)
            return response, 0.5
    
    def generate_contextual_response(self, user_input, conversation_history=None):
        """توليد رد بناءً على السياق"""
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
        
        user_input_lower = user_input.lower()
        
        if any(word in user_input_lower for word in ['مرحبا', 'أهلا', 'سلام', 'هلا']):
            return random.choice(responses['greeting'])
        elif '؟' in user_input or '?' in user_input:
            return random.choice(responses['question'])
        elif any(word in user_input_lower for word in ['شكرا', 'مشكور', 'شكر']):
            return random.choice(responses['thanks'])
        else:
            return random.choice(responses['default'])
    
    def learn_from_interaction(self, user_input, ai_response, user_feedback=None):
        """التعلم من التفاعل"""
        learning_data = LearningData(
            input_text=user_input,
            output_text=ai_response,
            quality_score=user_feedback if user_feedback else 0.5
        )
        db.session.add(learning_data)
        
        if user_feedback and user_feedback > 0.7:
            knowledge_item = KnowledgeBase(
                question=user_input,
                answer=ai_response,
                confidence_score=user_feedback
            )
            db.session.add(knowledge_item)
        
        db.session.commit()
        self.load_knowledge_base()

# تهيئة نظام الذكاء الاصطناعي (سيتم تهيئته بعد إنشاء قاعدة البيانات)

# الصفحات الرئيسية
@app.route('/')
def index():
    return render_template('index.html')

@app.route('/chat')
def chat():
    return render_template('chat.html')

@app.route('/admin')
def admin():
    return render_template('admin.html')

# API للمحادثة
@app.route('/api/chat', methods=['POST'])
def chat_api():
    data = request.get_json()
    user_input = data.get('message', '')
    conversation_id = data.get('conversation_id')
    
    if not user_input:
        return jsonify({'error': 'الرسالة فارغة'}), 400
    
    conversation_history = []
    if conversation_id:
        messages = Message.query.filter_by(conversation_id=conversation_id).order_by(Message.created_at.desc()).limit(10).all()
        conversation_history = [{'content': msg.content, 'is_user': msg.is_user} for msg in reversed(messages)]
    
    ai_response, confidence = ai_system.generate_response(user_input, conversation_history)
    
    if conversation_id:
        user_message = Message(
            conversation_id=conversation_id,
            content=user_input,
            is_user=True
        )
        db.session.add(user_message)
        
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
def create_conversation():
    data = request.get_json()
    title = data.get('title', 'محادثة جديدة')
    user_id = data.get('user_id', 1)  # مستخدم افتراضي
    
    conversation = Conversation(
        user_id=user_id,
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
def get_conversations():
    conversations = Conversation.query.order_by(Conversation.updated_at.desc()).all()
    
    return jsonify([{
        'id': conv.id,
        'title': conv.title,
        'created_at': conv.created_at.isoformat(),
        'updated_at': conv.updated_at.isoformat()
    } for conv in conversations])

# API للحصول على رسائل المحادثة
@app.route('/api/conversations/<int:conversation_id>/messages')
def get_messages(conversation_id):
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
def learn_from_feedback():
    data = request.get_json()
    user_input = data.get('user_input')
    ai_response = data.get('ai_response')
    feedback_score = data.get('feedback_score', 0.5)
    
    ai_system.learn_from_interaction(user_input, ai_response, feedback_score)
    
    return jsonify({'status': 'success'})

# API لإدارة قاعدة المعرفة
@app.route('/api/knowledge', methods=['GET', 'POST'])
def manage_knowledge():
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
        
        ai_system.load_knowledge_base()
        
        return jsonify({'status': 'success', 'id': knowledge_item.id})

# API للبحث في قاعدة المعرفة
@app.route('/api/search')
def search_knowledge():
    query = request.args.get('q', '')
    if not query:
        return jsonify({'error': 'استعلام البحث فارغ'}), 400
    
    results = ai_system.find_similar_knowledge(query)
    
    return jsonify([{
        'id': result['knowledge'].id,
        'question': result['knowledge'].question,
        'answer': result['knowledge'].answer,
        'similarity': result['similarity']
    } for result in results])

# API للمستخدمين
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
        return jsonify({'status': 'success', 'user_id': user.id})
    else:
        return jsonify({'error': 'اسم المستخدم أو كلمة المرور غير صحيحة'}), 401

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
        
        # تهيئة نظام الذكاء الاصطناعي بعد إنشاء قاعدة البيانات
        ai_system = SimpleAISystem()
    
    app.run(debug=True, host='0.0.0.0', port=5000)