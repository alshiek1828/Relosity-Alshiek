import numpy as np
import pickle
import json
from datetime import datetime
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity
from sklearn.cluster import KMeans
from sklearn.decomposition import PCA
import nltk
import re
from sentence_transformers import SentenceTransformer
from collections import defaultdict, Counter
import logging

# إعداد السجلات
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

class AILearningSystem:
    """نظام الذكاء الاصطناعي المتعلم"""
    
    def __init__(self, model_name='all-MiniLM-L6-v2'):
        self.model_name = model_name
        self.vectorizer = TfidfVectorizer(
            max_features=5000,
            stop_words='english',
            ngram_range=(1, 3),
            min_df=2,
            max_df=0.8
        )
        
        # تحميل نموذج الجمل
        try:
            self.sentence_model = SentenceTransformer(model_name)
            logger.info(f"تم تحميل نموذج الجمل: {model_name}")
        except Exception as e:
            logger.error(f"خطأ في تحميل نموذج الجمل: {e}")
            self.sentence_model = None
        
        # متغيرات التعلم
        self.knowledge_vectors = None
        self.knowledge_texts = []
        self.knowledge_embeddings = None
        self.cluster_centers = None
        self.learning_stats = {
            'total_interactions': 0,
            'successful_responses': 0,
            'learning_accuracy': 0.0,
            'last_training': None
        }
        
        # تحميل البيانات المطلوبة لـ NLTK
        self._setup_nltk()
        
    def _setup_nltk(self):
        """إعداد NLTK"""
        try:
            nltk.data.find('tokenizers/punkt')
        except LookupError:
            nltk.download('punkt')
        
        try:
            nltk.data.find('corpora/stopwords')
        except LookupError:
            nltk.download('stopwords')
    
    def preprocess_text(self, text):
        """معالجة النص قبل التحليل"""
        if not text:
            return ""
        
        # تحويل إلى أحرف صغيرة
        text = text.lower()
        
        # إزالة الأحرف الخاصة والرموز
        text = re.sub(r'[^\w\s\u0600-\u06FF]', ' ', text)
        
        # إزالة الأرقام
        text = re.sub(r'\d+', '', text)
        
        # إزالة المسافات الزائدة
        text = ' '.join(text.split())
        
        return text
    
    def extract_features(self, text):
        """استخراج الميزات من النص"""
        processed_text = self.preprocess_text(text)
        
        # ميزات TF-IDF
        if self.knowledge_vectors is not None:
            tfidf_features = self.vectorizer.transform([processed_text])
        else:
            tfidf_features = None
        
        # ميزات الجمل المدمجة
        if self.sentence_model:
            try:
                sentence_features = self.sentence_model.encode([processed_text])
            except Exception as e:
                logger.error(f"خطأ في تشفير الجملة: {e}")
                sentence_features = None
        else:
            sentence_features = None
        
        return {
            'tfidf': tfidf_features,
            'sentence': sentence_features,
            'processed_text': processed_text
        }
    
    def load_knowledge_base(self, knowledge_items):
        """تحميل قاعدة المعرفة"""
        if not knowledge_items:
            logger.warning("لا توجد عناصر معرفة للتحميل")
            return
        
        self.knowledge_texts = []
        for item in knowledge_items:
            # دمج السؤال والإجابة
            combined_text = f"{item.question} {item.answer}"
            self.knowledge_texts.append(combined_text)
        
        if self.knowledge_texts:
            # تحضير ميزات TF-IDF
            self.knowledge_vectors = self.vectorizer.fit_transform(self.knowledge_texts)
            
            # تحضير ميزات الجمل المدمجة
            if self.sentence_model:
                try:
                    self.knowledge_embeddings = self.sentence_model.encode(self.knowledge_texts)
                except Exception as e:
                    logger.error(f"خطأ في تشفير قاعدة المعرفة: {e}")
                    self.knowledge_embeddings = None
            
            logger.info(f"تم تحميل {len(self.knowledge_texts)} عنصر معرفة")
        else:
            logger.warning("قاعدة المعرفة فارغة")
    
    def find_similar_knowledge(self, query, threshold=0.3, max_results=5):
        """البحث عن المعرفة المشابهة"""
        if not self.knowledge_vectors is None and len(self.knowledge_texts) > 0:
            # استخراج ميزات الاستعلام
            query_features = self.extract_features(query)
            
            results = []
            
            # البحث باستخدام TF-IDF
            if query_features['tfidf'] is not None:
                tfidf_similarities = cosine_similarity(query_features['tfidf'], self.knowledge_vectors)[0]
                
                for idx, similarity in enumerate(tfidf_similarities):
                    if similarity > threshold:
                        results.append({
                            'index': idx,
                            'similarity': similarity,
                            'method': 'tfidf'
                        })
            
            # البحث باستخدام الجمل المدمجة
            if query_features['sentence'] is not None and self.knowledge_embeddings is not None:
                sentence_similarities = cosine_similarity(query_features['sentence'], self.knowledge_embeddings)[0]
                
                for idx, similarity in enumerate(sentence_similarities):
                    if similarity > threshold:
                        # البحث عن نتيجة موجودة أو إضافة جديدة
                        existing_result = next((r for r in results if r['index'] == idx), None)
                        if existing_result:
                            # دمج النتائج
                            existing_result['similarity'] = (existing_result['similarity'] + similarity) / 2
                            existing_result['method'] = 'combined'
                        else:
                            results.append({
                                'index': idx,
                                'similarity': similarity,
                                'method': 'sentence'
                            })
            
            # ترتيب النتائج حسب التشابه
            results.sort(key=lambda x: x['similarity'], reverse=True)
            
            return results[:max_results]
        
        return []
    
    def generate_response(self, user_input, conversation_history=None, context=None):
        """توليد رد الذكاء الاصطناعي"""
        try:
            # البحث في قاعدة المعرفة
            similar_knowledge = self.find_similar_knowledge(user_input)
            
            if similar_knowledge:
                # استخدام المعرفة الموجودة
                best_match = similar_knowledge[0]
                response = self._generate_response_from_knowledge(best_match, user_input)
                confidence = best_match['similarity']
                
                # تحديث إحصائيات التعلم
                self.learning_stats['successful_responses'] += 1
                
            else:
                # توليد رد جديد بناءً على السياق
                response, confidence = self._generate_contextual_response(
                    user_input, conversation_history, context
                )
            
            # تحديث إحصائيات التعلم
            self.learning_stats['total_interactions'] += 1
            self.learning_stats['learning_accuracy'] = (
                self.learning_stats['successful_responses'] / 
                self.learning_stats['total_interactions']
            )
            
            return response, confidence
            
        except Exception as e:
            logger.error(f"خطأ في توليد الرد: {e}")
            return "عذراً، حدث خطأ في معالجة طلبك. يرجى المحاولة مرة أخرى.", 0.0
    
    def _generate_response_from_knowledge(self, knowledge_match, user_input):
        """توليد رد من المعرفة الموجودة"""
        # هنا يمكن تحسين الرد بناءً على المعرفة الموجودة
        # يمكن إضافة منطق أكثر تعقيداً لتخصيص الرد
        
        # البحث عن النص الأصلي في قاعدة المعرفة
        knowledge_text = self.knowledge_texts[knowledge_match['index']]
        
        # استخراج الإجابة من النص المدمج
        # هذا تبسيط - في التطبيق الحقيقي ستحتاج منطق أكثر تعقيداً
        parts = knowledge_text.split(' ', 1)
        if len(parts) > 1:
            answer = parts[1]  # الجزء الثاني هو الإجابة
        else:
            answer = knowledge_text
        
        return answer
    
    def _generate_contextual_response(self, user_input, conversation_history=None, context=None):
        """توليد رد بناءً على السياق"""
        # تحليل نوع المدخل
        user_input_lower = user_input.lower()
        
        # ردود افتراضية ذكية
        responses = {
            'greeting': [
                "مرحباً! كيف يمكنني مساعدتك اليوم؟",
                "أهلاً وسهلاً! أنا هنا لمساعدتك.",
                "مرحباً بك! ما الذي تود التحدث عنه؟",
                "أهلاً! أنا سعيد لرؤيتك. كيف حالك؟"
            ],
            'question': [
                "هذا سؤال مثير للاهتمام. دعني أفكر في ذلك...",
                "أفهم سؤالك. إليك ما أعرفه عن هذا الموضوع:",
                "سؤال ممتاز! بناءً على معرفتي:",
                "دعني أساعدك في الإجابة على هذا السؤال:"
            ],
            'thanks': [
                "العفو! سعيد أنني استطعت المساعدة.",
                "لا شكر على واجب! أنا هنا دائماً لمساعدتك.",
                "من دواعي سروري! هل هناك شيء آخر يمكنني مساعدتك فيه؟",
                "أي وقت! أنا متاح دائماً لمساعدتك."
            ],
            'help': [
                "أنا هنا لمساعدتك! يمكنك أن تسألني عن أي شيء.",
                "كيف يمكنني مساعدتك اليوم؟",
                "أنا متاح للإجابة على أسئلتك ومساعدتك.",
                "ما الذي تود معرفته؟"
            ],
            'default': [
                "أفهم ما تقصده. دعني أساعدك في ذلك.",
                "هذا موضوع مثير للاهتمام. هل يمكنك توضيح المزيد؟",
                "أقدر مشاركتك هذا معي. ما رأيك في...",
                "أفهم وجهة نظرك. إليك ما أفكر فيه...",
                "هذا مثير للاهتمام. دعني أشاركك رأيي..."
            ]
        }
        
        # تحديد نوع المدخل
        if any(word in user_input_lower for word in ['مرحبا', 'أهلا', 'سلام', 'هلا', 'صباح', 'مساء']):
            response_type = 'greeting'
        elif '؟' in user_input or '?' in user_input or any(word in user_input_lower for word in ['كيف', 'ماذا', 'لماذا', 'متى', 'أين']):
            response_type = 'question'
        elif any(word in user_input_lower for word in ['شكرا', 'مشكور', 'شكر', 'تسلم']):
            response_type = 'thanks'
        elif any(word in user_input_lower for word in ['مساعدة', 'مساعدة', 'ساعد', 'ماذا تفعل']):
            response_type = 'help'
        else:
            response_type = 'default'
        
        # اختيار رد عشوائي من النوع المناسب
        response = np.random.choice(responses[response_type])
        
        # تحسين الرد بناءً على السياق
        if conversation_history:
            response = self._enhance_response_with_context(response, conversation_history)
        
        return response, 0.6  # ثقة متوسطة للردود السياقية
    
    def _enhance_response_with_context(self, response, conversation_history):
        """تحسين الرد بناءً على سياق المحادثة"""
        # تحليل المحادثة السابقة
        recent_topics = []
        for msg in conversation_history[-5:]:  # آخر 5 رسائل
            if msg.get('is_user', False):
                # استخراج الكلمات المفتاحية
                words = self.preprocess_text(msg.get('content', '')).split()
                recent_topics.extend(words)
        
        # إضافة إشارة للمواضيع السابقة
        if recent_topics:
            topic_counts = Counter(recent_topics)
            most_common_topic = topic_counts.most_common(1)[0][0]
            if len(most_common_topic) > 3:  # تجنب الكلمات القصيرة
                response += f" أرى أنك مهتم بـ {most_common_topic}."
        
        return response
    
    def learn_from_interaction(self, user_input, ai_response, user_feedback=None, context=None):
        """التعلم من التفاعل"""
        try:
            # تحليل جودة التفاعل
            quality_score = self._analyze_interaction_quality(user_input, ai_response, user_feedback)
            
            # حفظ التفاعل
            learning_data = {
                'input': user_input,
                'output': ai_response,
                'context': context,
                'quality_score': quality_score,
                'feedback': user_feedback,
                'timestamp': datetime.utcnow().isoformat()
            }
            
            # إذا كانت الجودة عالية، إضافة لقاعدة المعرفة
            if quality_score > 0.7:
                self._add_to_knowledge_base(user_input, ai_response, quality_score)
            
            # تحديث إحصائيات التعلم
            self._update_learning_stats(quality_score)
            
            logger.info(f"تم حفظ تفاعل تعلمي بجودة {quality_score:.2f}")
            
        except Exception as e:
            logger.error(f"خطأ في التعلم من التفاعل: {e}")
    
    def _analyze_interaction_quality(self, user_input, ai_response, user_feedback=None):
        """تحليل جودة التفاعل"""
        if user_feedback is not None:
            return user_feedback
        
        # تحليل طول النص
        input_length = len(user_input.split())
        output_length = len(ai_response.split())
        
        # تحليل التنوع في الكلمات
        input_words = set(user_input.lower().split())
        output_words = set(ai_response.lower().split())
        
        # حساب النقاط
        length_score = min(1.0, (input_length + output_length) / 30)
        diversity_score = len(input_words.union(output_words)) / max(len(input_words), len(output_words), 1)
        
        # تحليل المحتوى
        content_score = 0.5
        if any(word in user_input.lower() for word in ['كيف', 'ماذا', 'لماذا', 'متى', 'أين']):
            content_score += 0.2
        if len(ai_response) > 50:
            content_score += 0.2
        if '؟' in user_input or '?' in user_input:
            content_score += 0.1
        
        return min(1.0, (length_score + diversity_score + content_score) / 3)
    
    def _add_to_knowledge_base(self, question, answer, quality_score):
        """إضافة معرفة جديدة لقاعدة المعرفة"""
        # هنا يمكن إضافة منطق لحفظ المعرفة الجديدة
        # في التطبيق الحقيقي، ستحتاج لحفظها في قاعدة البيانات
        logger.info(f"تم إضافة معرفة جديدة: {question[:50]}...")
    
    def _update_learning_stats(self, quality_score):
        """تحديث إحصائيات التعلم"""
        self.learning_stats['last_training'] = datetime.utcnow().isoformat()
        
        # تحديث دقة التعلم
        if self.learning_stats['total_interactions'] > 0:
            current_accuracy = self.learning_stats['learning_accuracy']
            new_accuracy = (current_accuracy + quality_score) / 2
            self.learning_stats['learning_accuracy'] = new_accuracy
    
    def train_model(self, learning_data):
        """تدريب النموذج على بيانات جديدة"""
        try:
            if not learning_data:
                logger.warning("لا توجد بيانات تدريب")
                return False
            
            # تحضير البيانات
            texts = []
            for data in learning_data:
                combined_text = f"{data['input']} {data['output']}"
                texts.append(combined_text)
            
            # إعادة تدريب النموذج
            if texts:
                self.knowledge_vectors = self.vectorizer.fit_transform(texts)
                
                if self.sentence_model:
                    self.knowledge_embeddings = self.sentence_model.encode(texts)
                
                self.knowledge_texts = texts
                
                # تحديث إحصائيات التعلم
                self.learning_stats['last_training'] = datetime.utcnow().isoformat()
                
                logger.info(f"تم تدريب النموذج على {len(texts)} عينة")
                return True
            
        except Exception as e:
            logger.error(f"خطأ في تدريب النموذج: {e}")
            return False
    
    def get_learning_stats(self):
        """الحصول على إحصائيات التعلم"""
        return self.learning_stats.copy()
    
    def save_model(self, filepath):
        """حفظ النموذج"""
        try:
            model_data = {
                'knowledge_texts': self.knowledge_texts,
                'vectorizer': self.vectorizer,
                'learning_stats': self.learning_stats,
                'model_name': self.model_name
            }
            
            with open(filepath, 'wb') as f:
                pickle.dump(model_data, f)
            
            logger.info(f"تم حفظ النموذج في {filepath}")
            return True
            
        except Exception as e:
            logger.error(f"خطأ في حفظ النموذج: {e}")
            return False
    
    def load_model(self, filepath):
        """تحميل النموذج"""
        try:
            with open(filepath, 'rb') as f:
                model_data = pickle.load(f)
            
            self.knowledge_texts = model_data.get('knowledge_texts', [])
            self.vectorizer = model_data.get('vectorizer', self.vectorizer)
            self.learning_stats = model_data.get('learning_stats', self.learning_stats)
            
            # إعادة بناء المتجهات
            if self.knowledge_texts:
                self.knowledge_vectors = self.vectorizer.transform(self.knowledge_texts)
                
                if self.sentence_model:
                    self.knowledge_embeddings = self.sentence_model.encode(self.knowledge_texts)
            
            logger.info(f"تم تحميل النموذج من {filepath}")
            return True
            
        except Exception as e:
            logger.error(f"خطأ في تحميل النموذج: {e}")
            return False
    
    def cluster_knowledge(self, n_clusters=5):
        """تجميع المعرفة في مجموعات"""
        try:
            if self.knowledge_embeddings is None or len(self.knowledge_embeddings) < n_clusters:
                logger.warning("لا توجد بيانات كافية للتجميع")
                return None
            
            # تطبيق K-means
            kmeans = KMeans(n_clusters=n_clusters, random_state=42)
            cluster_labels = kmeans.fit_predict(self.knowledge_embeddings)
            
            # تجميع النتائج
            clusters = defaultdict(list)
            for idx, label in enumerate(cluster_labels):
                clusters[label].append({
                    'index': idx,
                    'text': self.knowledge_texts[idx]
                })
            
            self.cluster_centers = kmeans.cluster_centers_
            
            logger.info(f"تم تجميع المعرفة في {len(clusters)} مجموعات")
            return dict(clusters)
            
        except Exception as e:
            logger.error(f"خطأ في تجميع المعرفة: {e}")
            return None
    
    def get_similar_clusters(self, query, n_clusters=3):
        """البحث عن المجموعات المشابهة للاستعلام"""
        if self.cluster_centers is None:
            return []
        
        try:
            query_features = self.extract_features(query)
            if query_features['sentence'] is None:
                return []
            
            # حساب التشابه مع مراكز المجموعات
            similarities = cosine_similarity(query_features['sentence'], self.cluster_centers)[0]
            
            # ترتيب المجموعات حسب التشابه
            cluster_similarities = [(i, sim) for i, sim in enumerate(similarities)]
            cluster_similarities.sort(key=lambda x: x[1], reverse=True)
            
            return cluster_similarities[:n_clusters]
            
        except Exception as e:
            logger.error(f"خطأ في البحث عن المجموعات المشابهة: {e}")
            return []