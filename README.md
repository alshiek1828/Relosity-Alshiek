# الذكاء الاصطناعي المتعلم - AI Learning System

نظام ذكاء اصطناعي متطور يتعلم ذاتياً ويحسن أداءه باستمرار من خلال التفاعل مع المستخدمين. يوفر واجهة ويب حديثة وواجهة برمجية (API) متقدمة للاستخدام الخارجي.

## المميزات الرئيسية

### 🧠 ذكاء اصطناعي متطور
- **تعلم ذاتي**: يتعلم النظام من كل تفاعل ويحسن أداءه باستمرار
- **ذاكرة دائمة**: يحفظ جميع المحادثات والمعرفة المكتسبة
- **فهم السياق**: يفهم سياق المحادثة ويقدم ردوداً مناسبة
- **تحليل المشاعر**: يحلل نبرة المستخدم ويقدم ردوداً مناسبة

### 💬 واجهة محادثة حديثة
- **واجهة ويب تفاعلية**: تصميم حديث ومتجاوب مع جميع الأجهزة
- **محادثات متعددة**: إدارة عدة محادثات في نفس الوقت
- **بحث ذكي**: البحث في المحادثات السابقة
- **تصدير المحادثات**: إمكانية تصدير المحادثات بصيغ مختلفة

### 🔧 واجهة برمجية متقدمة
- **RESTful API**: واجهة برمجية متوافقة مع المعايير
- **مصادقة متقدمة**: نظام مصادقة آمن باستخدام مفاتيح API
- **إدارة مفاتيح API**: واجهة شاملة لإنشاء وإدارة مفاتيح API
- **محدودية الطلبات**: حماية من الإفراط في الاستخدام
- **توثيق تفاعلي**: توثيق شامل مع أمثلة عملية

### 📊 إدارة متقدمة
- **لوحة تحكم شاملة**: إدارة النظام والمعرفة
- **إحصائيات مفصلة**: تحليلات شاملة لأداء النظام
- **إدارة قاعدة المعرفة**: إضافة وتعديل وحذف المعرفة
- **مراقبة الأداء**: تتبع أداء النظام في الوقت الفعلي

## التقنيات المستخدمة

### Backend
- **Flask**: إطار عمل Python للويب
- **SQLAlchemy**: ORM لقاعدة البيانات
- **Redis**: ذاكرة مؤقتة وإدارة الجلسات
- **Celery**: معالجة المهام في الخلفية
- **NLTK**: معالجة اللغة الطبيعية
- **scikit-learn**: خوارزميات التعلم الآلي
- **sentence-transformers**: نماذج الجمل المدمجة

### Frontend
- **Bootstrap 5**: إطار عمل CSS
- **jQuery**: مكتبة JavaScript
- **Font Awesome**: أيقونات
- **Chart.js**: الرسوم البيانية

### قاعدة البيانات
- **SQLite**: قاعدة البيانات الافتراضية
- **PostgreSQL**: دعم قواعد البيانات المتقدمة
- **Redis**: ذاكرة مؤقتة

## 🚀 التشغيل السريع

### الطريقة الأسرع
```bash
# تشغيل مباشر
./start.sh
```

### الطريقة اليدوية
```bash
# تثبيت المتطلبات
pip3 install -r requirements.txt

# تشغيل التطبيق
python3 app.py
```

**الوصول للنظام:**
- الرئيسية: http://localhost:5001
- مفاتيح API: http://localhost:5001/api-keys
- توثيق API: http://localhost:5001/api-docs

**بيانات تسجيل الدخول:**
- اسم المستخدم: `admin`
- كلمة المرور: `admin123`

## التثبيت والإعداد

### المتطلبات
- Python 3.8+
- Redis Server
- Git

### خطوات التثبيت

1. **استنساخ المشروع**
```bash
git clone https://github.com/yourusername/ai-learning-system.git
cd ai-learning-system
```

2. **إنشاء بيئة افتراضية**
```bash
python -m venv venv
source venv/bin/activate  # Linux/Mac
# أو
venv\Scripts\activate  # Windows
```

3. **تثبيت المتطلبات**
```bash
pip install -r requirements.txt
```

4. **إعداد متغيرات البيئة**
```bash
cp .env.example .env
# قم بتعديل ملف .env حسب احتياجاتك
```

5. **تهيئة قاعدة البيانات**
```bash
python -c "from app import app, db; app.app_context().push(); db.create_all()"
```

6. **تشغيل Redis**
```bash
redis-server
```

7. **تشغيل التطبيق**
```bash
python app.py
```

### إعداد الإنتاج

1. **استخدام Gunicorn**
```bash
gunicorn -w 4 -b 0.0.0.0:5000 app:app
```

2. **إعداد Nginx**
```nginx
server {
    listen 80;
    server_name your-domain.com;
    
    location / {
        proxy_pass http://127.0.0.1:5000;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
    }
}
```

3. **إعداد SSL**
```bash
certbot --nginx -d your-domain.com
```

## الاستخدام

### الواجهة الأمامية
1. افتح المتصفح وانتقل إلى `http://localhost:5001`
2. أنشئ حساب جديد أو سجل الدخول (admin/admin123)
3. ابدأ المحادثة مع الذكاء الاصطناعي
4. استخدم لوحة الإدارة لإدارة النظام
5. **جديد**: اذهب إلى "مفاتيح API" لإنشاء مفاتيح API
6. **جديد**: راجع "توثيق API" للدليل الشامل

### API
```python
import requests

# إرسال رسالة
response = requests.post('http://localhost:5001/api/chat', 
    json={
        'message': 'مرحباً، كيف حالك؟',
        'conversation_id': 1
    },
    headers={'X-API-Key': 'your-api-key'}
)

print(response.json())
```

### 🔑 إدارة مفاتيح API
1. **إنشاء مفتاح**: اذهب إلى `/api-keys` وأنشئ مفتاح جديد
2. **تخصيص الصلاحيات**: اختر الصلاحيات المطلوبة (محادثة، بحث، معرفة، إحصائيات)
3. **تحديد الحدود**: ضع حد للطلبات في الساعة
4. **نسخ المفتاح**: انسخ المفتاح واحتفظ به في مكان آمن
5. **إدارة المفاتيح**: عدّل أو احذف المفاتيح حسب الحاجة

### أمثلة على الاستخدام

#### Python
```python
import requests

class AIClient:
    def __init__(self, api_key, base_url='http://localhost:5001/api'):
        self.api_key = api_key
        self.base_url = base_url
        self.headers = {'X-API-Key': api_key}
    
    def chat(self, message, conversation_id=None):
        response = requests.post(f'{self.base_url}/chat', 
            json={'message': message, 'conversation_id': conversation_id},
            headers=self.headers
        )
        return response.json()
    
    def search(self, query):
        response = requests.get(f'{self.base_url}/search', 
            params={'q': query},
            headers=self.headers
        )
        return response.json()

# الاستخدام
client = AIClient('your-api-key')
result = client.chat('مرحباً!')
print(result['response'])
```

#### JavaScript
```javascript
class AIClient {
    constructor(apiKey, baseUrl = 'http://localhost:5001/api') {
        this.apiKey = apiKey;
        this.baseUrl = baseUrl;
    }
    
    async chat(message, conversationId = null) {
        const response = await fetch(`${this.baseUrl}/chat`, {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json',
                'X-API-Key': this.apiKey
            },
            body: JSON.stringify({
                message: message,
                conversation_id: conversationId
            })
        });
        return await response.json();
    }
}

// الاستخدام
const client = new AIClient('your-api-key');
client.chat('مرحباً!').then(result => {
    console.log(result.response);
});
```

#### cURL
```bash
# إرسال رسالة
curl -X POST http://localhost:5001/api/chat \
  -H "Content-Type: application/json" \
  -H "X-API-Key: your-api-key" \
  -d '{"message": "مرحباً!"}'

# البحث في قاعدة المعرفة
curl -X GET "http://localhost:5001/api/search?q=الذكاء الاصطناعي" \
  -H "X-API-Key: your-api-key"
```

## التوثيق الكامل للـ API

### نقاط النهاية الرئيسية

#### المحادثة
- `POST /api/chat` - إرسال رسالة والحصول على رد
- `POST /api/conversations` - إنشاء محادثة جديدة
- `GET /api/conversations` - الحصول على قائمة المحادثات
- `GET /api/conversations/{id}/messages` - الحصول على رسائل المحادثة

#### قاعدة المعرفة
- `GET /api/knowledge` - البحث في قاعدة المعرفة
- `POST /api/knowledge` - إضافة معرفة جديدة
- `PUT /api/knowledge` - تحديث معرفة موجودة
- `DELETE /api/knowledge` - حذف معرفة

#### الإحصائيات
- `GET /api/stats` - الحصول على إحصائيات النظام
- `POST /api/learn` - التعلم من التفاعل
- `POST /api/train` - تدريب النموذج

#### مفاتيح API
- `GET /api/api-keys` - الحصول على مفاتيح API الخاصة بك
- `POST /api/api-keys` - إنشاء مفتاح API جديد
- `PUT /api/api-keys` - تحديث مفتاح API موجود
- `DELETE /api/api-keys` - حذف مفتاح API

#### صفحات الواجهة
- `/api-keys` - صفحة إدارة مفاتيح API
- `/api-docs` - صفحة توثيق API التفاعلي

### رموز الحالة
- `200` - نجح الطلب
- `201` - تم الإنشاء بنجاح
- `400` - خطأ في البيانات المرسلة
- `401` - غير مصرح
- `403` - ممنوع
- `404` - غير موجود
- `429` - تجاوز الحد الأقصى للطلبات
- `500` - خطأ داخلي في الخادم

## التخصيص والتطوير

### إضافة نماذج جديدة
```python
# في ai_learning_system.py
def load_custom_model(self, model_path):
    """تحميل نموذج مخصص"""
    # كود تحميل النموذج
    pass
```

### إضافة نقاط نهاية جديدة
```python
# في api_routes.py
@api_bp.route('/custom-endpoint', methods=['POST'])
@rate_limit(max_requests=50, window=3600)
def custom_endpoint():
    # كود النقطة الجديدة
    pass
```

### تخصيص واجهة المستخدم
```html
<!-- في templates/custom.html -->
{% extends "base.html" %}
{% block content %}
<!-- المحتوى المخصص -->
{% endblock %}
```

## الأمان

### حماية البيانات
- تشفير كلمات المرور باستخدام Werkzeug
- حماية من هجمات SQL Injection
- حماية من هجمات XSS
- حماية من هجمات CSRF

### مصادقة متقدمة
- مفاتيح API آمنة
- انتهاء صلاحية المفاتيح
- محدودية الطلبات
- تسجيل جميع العمليات

### أفضل الممارسات
- تحديث المتطلبات بانتظام
- استخدام HTTPS في الإنتاج
- نسخ احتياطية منتظمة
- مراقبة السجلات

## الأداء والتحسين

### تحسين قاعدة البيانات
- فهرسة الحقول المهمة
- استعلامات محسنة
- اتصالات مجمعة
- ذاكرة مؤقتة للاستعلامات

### تحسين الذكاء الاصطناعي
- تحسين خوارزميات البحث
- ضغط النماذج
- معالجة متوازية
- تحديث النماذج

### مراقبة الأداء
- سجلات مفصلة
- مقاييس الأداء
- تنبيهات الأخطاء
- تحليلات الاستخدام

## استكشاف الأخطاء

### مشاكل شائعة

#### خطأ في الاتصال بقاعدة البيانات
```bash
# تحقق من إعدادات قاعدة البيانات
python -c "from app import app, db; app.app_context().push(); db.create_all()"
```

#### خطأ في تحميل النماذج
```bash
# تحقق من تثبيت المتطلبات
pip install -r requirements.txt
```

#### خطأ في Redis
```bash
# تحقق من تشغيل Redis
redis-cli ping
```

### سجلات النظام
```bash
# عرض السجلات
tail -f app.log

# سجلات الأخطاء
grep ERROR app.log
```

## المساهمة

نرحب بمساهماتكم! يرجى اتباع الخطوات التالية:

1. Fork المشروع
2. إنشاء فرع للميزة الجديدة (`git checkout -b feature/amazing-feature`)
3. Commit التغييرات (`git commit -m 'Add amazing feature'`)
4. Push إلى الفرع (`git push origin feature/amazing-feature`)
5. فتح Pull Request

## الترخيص

هذا المشروع مرخص تحت رخصة MIT - راجع ملف [LICENSE](LICENSE) للتفاصيل.

## الدعم

للحصول على الدعم:
- افتح issue في GitHub
- راسلنا على: support@example.com
- انضم إلى مجتمعنا: [Discord](https://discord.gg/example)

## التحديثات القادمة

- [ ] دعم الملفات والصور
- [ ] محادثات صوتية
- [ ] ترجمة فورية
- [ ] تكامل مع منصات التواصل الاجتماعي
- [ ] تطبيق جوال
- [ ] دعم اللغات المتعددة

---

**تم تطويره بـ ❤️ في الشرق الأوسط**