from flask_sqlalchemy import SQLAlchemy
from flask_login import UserMixin
from datetime import datetime
from werkzeug.security import generate_password_hash, check_password_hash
import json

db = SQLAlchemy()

class User(UserMixin, db.Model):
    """نموذج المستخدم"""
    __tablename__ = 'users'
    
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False, index=True)
    email = db.Column(db.String(120), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(120), nullable=False)
    first_name = db.Column(db.String(50), nullable=True)
    last_name = db.Column(db.String(50), nullable=True)
    is_active = db.Column(db.Boolean, default=True)
    is_admin = db.Column(db.Boolean, default=False)
    is_verified = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    last_login = db.Column(db.DateTime, nullable=True)
    
    # العلاقات
    conversations = db.relationship('Conversation', backref='user', lazy='dynamic', cascade='all, delete-orphan')
    api_keys = db.relationship('APIKey', backref='user', lazy='dynamic', cascade='all, delete-orphan')
    
    def set_password(self, password):
        """تعيين كلمة المرور"""
        self.password_hash = generate_password_hash(password)
    
    def check_password(self, password):
        """التحقق من كلمة المرور"""
        return check_password_hash(self.password_hash, password)
    
    def to_dict(self):
        """تحويل المستخدم إلى قاموس"""
        return {
            'id': self.id,
            'username': self.username,
            'email': self.email,
            'first_name': self.first_name,
            'last_name': self.last_name,
            'is_admin': self.is_admin,
            'is_verified': self.is_verified,
            'created_at': self.created_at.isoformat(),
            'last_login': self.last_login.isoformat() if self.last_login else None
        }
    
    def __repr__(self):
        return f'<User {self.username}>'

class Conversation(db.Model):
    """نموذج المحادثة"""
    __tablename__ = 'conversations'
    
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, index=True)
    title = db.Column(db.String(200), nullable=False)
    description = db.Column(db.Text, nullable=True)
    is_archived = db.Column(db.Boolean, default=False)
    is_public = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    last_message_at = db.Column(db.DateTime, nullable=True)
    
    # العلاقات
    messages = db.relationship('Message', backref='conversation', lazy='dynamic', cascade='all, delete-orphan')
    
    def to_dict(self):
        """تحويل المحادثة إلى قاموس"""
        return {
            'id': self.id,
            'user_id': self.user_id,
            'title': self.title,
            'description': self.description,
            'is_archived': self.is_archived,
            'is_public': self.is_public,
            'created_at': self.created_at.isoformat(),
            'updated_at': self.updated_at.isoformat(),
            'last_message_at': self.last_message_at.isoformat() if self.last_message_at else None,
            'message_count': self.messages.count()
        }
    
    def __repr__(self):
        return f'<Conversation {self.title}>'

class Message(db.Model):
    """نموذج الرسالة"""
    __tablename__ = 'messages'
    
    id = db.Column(db.Integer, primary_key=True)
    conversation_id = db.Column(db.Integer, db.ForeignKey('conversations.id'), nullable=False, index=True)
    content = db.Column(db.Text, nullable=False)
    is_user = db.Column(db.Boolean, nullable=False, index=True)
    message_type = db.Column(db.String(20), default='text')  # text, image, file, etc.
    metadata = db.Column(db.Text, nullable=True)  # JSON metadata
    confidence_score = db.Column(db.Float, default=0.0)
    processing_time = db.Column(db.Float, nullable=True)  # في الميلي ثانية
    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)
    
    def set_metadata(self, data):
        """تعيين البيانات الوصفية"""
        self.metadata = json.dumps(data)
    
    def get_metadata(self):
        """الحصول على البيانات الوصفية"""
        if self.metadata:
            return json.loads(self.metadata)
        return {}
    
    def to_dict(self):
        """تحويل الرسالة إلى قاموس"""
        return {
            'id': self.id,
            'conversation_id': self.conversation_id,
            'content': self.content,
            'is_user': self.is_user,
            'message_type': self.message_type,
            'metadata': self.get_metadata(),
            'confidence_score': self.confidence_score,
            'processing_time': self.processing_time,
            'created_at': self.created_at.isoformat()
        }
    
    def __repr__(self):
        return f'<Message {self.id}: {self.content[:50]}...>'

class KnowledgeBase(db.Model):
    """نموذج قاعدة المعرفة"""
    __tablename__ = 'knowledge_base'
    
    id = db.Column(db.Integer, primary_key=True)
    question = db.Column(db.Text, nullable=False, index=True)
    answer = db.Column(db.Text, nullable=False)
    category = db.Column(db.String(100), nullable=True, index=True)
    tags = db.Column(db.Text, nullable=True)  # JSON array of tags
    source = db.Column(db.String(200), nullable=True)
    is_verified = db.Column(db.Boolean, default=False)
    quality_score = db.Column(db.Float, default=0.0)
    usage_count = db.Column(db.Integer, default=0, index=True)
    confidence_score = db.Column(db.Float, default=0.0)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    created_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    
    # العلاقات
    creator = db.relationship('User', backref='created_knowledge')
    
    def set_tags(self, tags):
        """تعيين العلامات"""
        self.tags = json.dumps(tags)
    
    def get_tags(self):
        """الحصول على العلامات"""
        if self.tags:
            return json.loads(self.tags)
        return []
    
    def to_dict(self):
        """تحويل عنصر المعرفة إلى قاموس"""
        return {
            'id': self.id,
            'question': self.question,
            'answer': self.answer,
            'category': self.category,
            'tags': self.get_tags(),
            'source': self.source,
            'is_verified': self.is_verified,
            'quality_score': self.quality_score,
            'usage_count': self.usage_count,
            'confidence_score': self.confidence_score,
            'created_at': self.created_at.isoformat(),
            'updated_at': self.updated_at.isoformat(),
            'created_by': self.created_by
        }
    
    def __repr__(self):
        return f'<KnowledgeBase {self.question[:50]}...>'

class LearningData(db.Model):
    """نموذج بيانات التعلم"""
    __tablename__ = 'learning_data'
    
    id = db.Column(db.Integer, primary_key=True)
    input_text = db.Column(db.Text, nullable=False)
    output_text = db.Column(db.Text, nullable=False)
    context = db.Column(db.Text, nullable=True)
    quality_score = db.Column(db.Float, default=0.0)
    feedback_score = db.Column(db.Float, nullable=True)
    is_processed = db.Column(db.Boolean, default=False)
    processing_notes = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)
    processed_at = db.Column(db.DateTime, nullable=True)
    
    def to_dict(self):
        """تحويل بيانات التعلم إلى قاموس"""
        return {
            'id': self.id,
            'input_text': self.input_text,
            'output_text': self.output_text,
            'context': self.context,
            'quality_score': self.quality_score,
            'feedback_score': self.feedback_score,
            'is_processed': self.is_processed,
            'processing_notes': self.processing_notes,
            'created_at': self.created_at.isoformat(),
            'processed_at': self.processed_at.isoformat() if self.processed_at else None
        }
    
    def __repr__(self):
        return f'<LearningData {self.id}: {self.input_text[:30]}...>'

class APIKey(db.Model):
    """نموذج مفاتيح API"""
    __tablename__ = 'api_keys'
    
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, index=True)
    key_name = db.Column(db.String(100), nullable=False)
    api_key = db.Column(db.String(64), unique=True, nullable=False, index=True)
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
    
    def to_dict(self):
        """تحويل مفتاح API إلى قاموس"""
        return {
            'id': self.id,
            'user_id': self.user_id,
            'key_name': self.key_name,
            'api_key': self.api_key[:8] + '...' if self.api_key else None,
            'is_active': self.is_active,
            'permissions': self.get_permissions(),
            'rate_limit': self.rate_limit,
            'usage_count': self.usage_count,
            'last_used': self.last_used.isoformat() if self.last_used else None,
            'expires_at': self.expires_at.isoformat() if self.expires_at else None,
            'created_at': self.created_at.isoformat()
        }
    
    def __repr__(self):
        return f'<APIKey {self.key_name}>'

class SystemLog(db.Model):
    """نموذج سجلات النظام"""
    __tablename__ = 'system_logs'
    
    id = db.Column(db.Integer, primary_key=True)
    level = db.Column(db.String(20), nullable=False, index=True)  # INFO, WARNING, ERROR, DEBUG
    message = db.Column(db.Text, nullable=False)
    module = db.Column(db.String(100), nullable=True)
    function = db.Column(db.String(100), nullable=True)
    line_number = db.Column(db.Integer, nullable=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True, index=True)
    ip_address = db.Column(db.String(45), nullable=True)
    user_agent = db.Column(db.Text, nullable=True)
    extra_data = db.Column(db.Text, nullable=True)  # JSON data
    created_at = db.Column(db.DateTime, default=datetime.utcnow, index=True)
    
    # العلاقات
    user = db.relationship('User', backref='logs')
    
    def set_extra_data(self, data):
        """تعيين البيانات الإضافية"""
        self.extra_data = json.dumps(data)
    
    def get_extra_data(self):
        """الحصول على البيانات الإضافية"""
        if self.extra_data:
            return json.loads(self.extra_data)
        return {}
    
    def to_dict(self):
        """تحويل السجل إلى قاموس"""
        return {
            'id': self.id,
            'level': self.level,
            'message': self.message,
            'module': self.module,
            'function': self.function,
            'line_number': self.line_number,
            'user_id': self.user_id,
            'ip_address': self.ip_address,
            'user_agent': self.user_agent,
            'extra_data': self.get_extra_data(),
            'created_at': self.created_at.isoformat()
        }
    
    def __repr__(self):
        return f'<SystemLog {self.level}: {self.message[:50]}...>'

class SystemMetrics(db.Model):
    """نموذج مقاييس النظام"""
    __tablename__ = 'system_metrics'
    
    id = db.Column(db.Integer, primary_key=True)
    metric_name = db.Column(db.String(100), nullable=False, index=True)
    metric_value = db.Column(db.Float, nullable=False)
    metric_unit = db.Column(db.String(20), nullable=True)
    tags = db.Column(db.Text, nullable=True)  # JSON tags
    timestamp = db.Column(db.DateTime, default=datetime.utcnow, index=True)
    
    def set_tags(self, tags):
        """تعيين العلامات"""
        self.tags = json.dumps(tags)
    
    def get_tags(self):
        """الحصول على العلامات"""
        if self.tags:
            return json.loads(self.tags)
        return {}
    
    def to_dict(self):
        """تحويل المقياس إلى قاموس"""
        return {
            'id': self.id,
            'metric_name': self.metric_name,
            'metric_value': self.metric_value,
            'metric_unit': self.metric_unit,
            'tags': self.get_tags(),
            'timestamp': self.timestamp.isoformat()
        }
    
    def __repr__(self):
        return f'<SystemMetrics {self.metric_name}: {self.metric_value}>'