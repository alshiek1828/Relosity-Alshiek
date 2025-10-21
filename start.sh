#!/bin/bash

# تشغيل نظام الذكاء الاصطناعي المتعلم
echo "🚀 بدء تشغيل نظام الذكاء الاصطناعي المتعلم..."

# التحقق من وجود Python
if ! command -v python3 &> /dev/null; then
    echo "❌ Python3 غير مثبت"
    exit 1
fi

# التحقق من وجود pip
if ! command -v pip3 &> /dev/null; then
    echo "❌ pip3 غير مثبت"
    exit 1
fi

# تثبيت المتطلبات
echo "📦 تثبيت المتطلبات..."
pip3 install -r requirements.txt

# تشغيل التطبيق
echo "🌟 تشغيل التطبيق على المنفذ 5001..."
echo "🌐 يمكنك الوصول للتطبيق على: http://localhost:5001"
echo "🔑 صفحة مفاتيح API: http://localhost:5001/api-keys"
echo "📚 توثيق API: http://localhost:5001/api-docs"
echo ""
echo "👤 بيانات تسجيل الدخول الافتراضية:"
echo "   اسم المستخدم: admin"
echo "   كلمة المرور: admin123"
echo ""
echo "⏹️  اضغط Ctrl+C لإيقاف التطبيق"

python3 app.py