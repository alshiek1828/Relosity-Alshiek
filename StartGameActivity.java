package com.my.Carfury;

import android.app.Activity;
import android.content.Intent;
import android.content.SharedPreferences;
import android.graphics.Canvas;
import android.graphics.Color;
import android.graphics.Paint;
import android.graphics.drawable.Drawable;
import android.media.AudioManager;
import android.media.MediaPlayer;
import android.media.SoundPool;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.view.MotionEvent;
import android.view.View;
import android.widget.LinearLayout;

import com.google.firebase.database.DatabaseReference;
import com.google.firebase.database.FirebaseDatabase;
import com.google.firebase.database.DataSnapshot;
import com.google.firebase.database.DatabaseError;
import com.google.firebase.database.ValueEventListener;

import com.google.firebase.auth.FirebaseAuth;
import com.google.firebase.auth.FirebaseUser;

import java.util.ArrayList;
import java.util.HashMap;

public class StartGameActivity extends Activity {

    private double highscore = 0;
    private LinearLayout linear1;
    private SharedPreferences sp;
    private MediaPlayer game;
    private int currentSongResId = -1; // لتخزين الأغنية الحالية

    // متغيرات صوت التصادم
    private SoundPool crashSoundPool;
    private int crashSoundId;

    // Handler و Runnable للتحقق المستمر من حالة الحظر كل 5 ثوانٍ
    private Handler banHandler = new Handler();
    private Runnable banRunnable = new Runnable() {
        @Override
        public void run() {
            checkBanStatus();
            banHandler.postDelayed(this, 5000); // التحقق كل 5 ثوانٍ
        }
    };

    @Override
    protected void onCreate(Bundle _savedInstanceState) {
        super.onCreate(_savedInstanceState);
        setContentView(R.layout.start_game);
        initialize(_savedInstanceState);
        initializeLogic();
    }

    private void initialize(Bundle _savedInstanceState) {
        linear1 = (LinearLayout) findViewById(R.id.linear1);
        // استخدام نفس ملف SharedPreferences "userPrefs" في جميع الأنشطة
        sp = getSharedPreferences("userPrefs", Activity.MODE_PRIVATE);
    }

    private void initializeLogic() {
        // استرجاع أعلى نتيجة
        if (sp.getString("hs", "").equals("")) {
            highscore = 0;
        } else {
            highscore = Double.parseDouble(sp.getString("hs", ""));
        }

        // إضافة GameView إلى الشاشة
        GameView gameView = new GameView(this);
        linear1.addView(gameView);

        // إعدادات الموسيقى
        boolean isMusicEnabled = sp.getBoolean("isMusicEnabled", false);
        String selectedSong = sp.getString("selectedSong", "غنية رقم 1");

        currentSongResId = getSongResId(selectedSong);
        if (currentSongResId != -1) {
            game = MediaPlayer.create(getApplicationContext(), currentSongResId);
            game.setLooping(true);
            if (isMusicEnabled) {
                game.start();
            }
        }

        // تهيئة صوت التصادم باستخدام SoundPool
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.LOLLIPOP) {
            crashSoundPool = new SoundPool.Builder().setMaxStreams(1).build();
        } else {
            crashSoundPool = new SoundPool(1, AudioManager.STREAM_MUSIC, 0);
        }
        crashSoundId = crashSoundPool.load(getApplicationContext(), R.raw.crash, 1);
    }

    @Override
    protected void onPause() {
        super.onPause();
        banHandler.removeCallbacks(banRunnable);
        if (game != null && game.isPlaying()) {
            game.pause();
        }
    }

    @Override
    protected void onResume() {
        super.onResume();
        boolean isMusicEnabled = sp.getBoolean("isMusicEnabled", false);
        String selectedSong = sp.getString("selectedSong", "غنية رقم 1");
        int newSongResId = getSongResId(selectedSong);

        if (newSongResId != currentSongResId) {
            if (game != null) {
                if (game.isPlaying()) {
                    game.stop();
                }
                game.release();
                game = null;
            }
            currentSongResId = newSongResId;
            if (currentSongResId != -1) {
                game = MediaPlayer.create(getApplicationContext(), currentSongResId);
                game.setLooping(true);
                if (isMusicEnabled) {
                    game.start();
                }
            }
        } else {
            if (game != null) {
                if (isMusicEnabled && !game.isPlaying()) {
                    game.start();
                } else if (!isMusicEnabled && game.isPlaying()) {
                    game.pause();
                }
            }
        }
        // بدء التحقق المستمر من حالة الحظر عند استئناف النشاط
        banHandler.post(banRunnable);
    }

    @Override
    protected void onDestroy() {
        super.onDestroy();
        if (game != null) {
            game.release();
            game = null;
        }
        if (crashSoundPool != null) {
            crashSoundPool.release();
            crashSoundPool = null;
        }
    }

    private int getSongResId(String songName) {
        if (songName.equals("غنية رقم 1")) {
            return R.raw.song1;
        } else if (songName.equals("غنية رقم 2")) {
            return R.raw.song2;
        } else if (songName.equals("غنية رقم 3")) {
            return R.raw.song3;
        } else if (songName.equals("غنية رقم 4")) {
            return R.raw.song4;
        } else if (songName.equals("غنية رقم 5")) {
            return R.raw.song5;
        } else {
            return -1; // إذا لم يتم العثور على الأغنية
        }
    }

    // دالة التحقق من حالة الحظر
    private void checkBanStatus() {
        FirebaseUser currentUser = FirebaseAuth.getInstance().getCurrentUser();
        if (currentUser == null) {
            return;
        }
        final String uid = currentUser.getUid();
        DatabaseReference bannedRef = FirebaseDatabase.getInstance().getReference("banned_users").child(uid);
        bannedRef.addListenerForSingleValueEvent(new ValueEventListener() {
            @Override
            public void onDataChange(DataSnapshot snapshot) {
                if (snapshot.exists()) {
                    // إذا كان المستخدم محظورًا، الانتقال إلى BannedActivity
                    Intent bannedIntent = new Intent(StartGameActivity.this, BannedActivity.class);
                    startActivity(bannedIntent);
                    finish();
                }
            }
            @Override
            public void onCancelled(DatabaseError error) {
                // يمكن التعامل مع الخطأ هنا إذا دعت الحاجة
            }
        });
    }

    // فئة GameView التي ترسم اللعبة
    public class GameView extends View {
        private Paint myPaint;
        private int speed = 1;
        private int time = 0;
        private int score = 0;
        private int myCarPosition = 1; // نبدأ من المسار الأوسط (0,1,2)

        private ArrayList<HashMap<String, Object>> otherCars = new ArrayList<>();

        int viewWidth = 0;
        int viewHeight = 0;

        // إضافة متغير العملة (coin)
        private int coins = 0;
        // عدد السيارات المطلوب لتجاوزها للحصول على عملة
        private final int COIN_THRESHOLD = 5;

        public GameView(Activity context) {
            super(context);
            myPaint = new Paint();

            // استرجاع العملة من SharedPreferences
            String coinStr = sp.getString("coins", "");
            if (coinStr.equals("")) {
                coins = 0;
            } else {
                coins = Integer.parseInt(coinStr);
            }
        }

        @Override
        protected void onDraw(Canvas canvas) {
            viewWidth = this.getMeasuredWidth();
            viewHeight = this.getMeasuredHeight();

            // إنشاء سيارة عدو جديدة بشكل دوري
            if (time % 700 < 10 + speed) {
                HashMap<String, Object> map = new HashMap<>();
                map.put("lane", getRandom(0, 2));
                map.put("startTime", time);
                otherCars.add(map);
            }

            time = time + 8 + speed;

            int carWidth = viewWidth / 5;
            int carHeight = carWidth + 10;

            // جعل لون الكتابة أحمر
            myPaint.setStyle(Paint.Style.FILL);
            myPaint.setColor(Color.RED);

            // رسم سيارتنا
            Drawable myCarDrawable = getResources().getDrawable(R.drawable.car_blue, null);
            int left = (myCarPosition * viewWidth / 3) + viewWidth / 15 + 25;
            int top = viewHeight - 2 - carHeight;
            int right = (myCarPosition * viewWidth / 3) + (viewWidth / 15) + carWidth - 25;
            int bottom = viewHeight - 2;
            myCarDrawable.setBounds(left, top, right, bottom);
            myCarDrawable.draw(canvas);

            // رسم السيارات العدو والتحقق من التصادم وحذف السيارات التي تجاوزت الشاشة
            for (int i = otherCars.size() - 1; i >= 0; i--) {
                HashMap<String, Object> carData = otherCars.get(i);
                int lane = (Integer) carData.get("lane");
                int startTime = (Integer) carData.get("startTime");
                int carY = time - startTime;

                Drawable enemyCarDrawable = getResources().getDrawable(R.drawable.car_yellow, null);
                int enemyLeft = lane * viewWidth / 3 + viewWidth / 15 + 25;
                int enemyTop = carY - carHeight;
                int enemyRight = lane * viewWidth / 3 + viewWidth / 15 + carWidth - 25;
                int enemyBottom = carY;
                enemyCarDrawable.setBounds(enemyLeft, enemyTop, enemyRight, enemyBottom);
                enemyCarDrawable.draw(canvas);

                // التحقق من التصادم مع سيارتنا
                if (lane == myCarPosition) {
                    if (enemyBottom > top && enemyTop < bottom) {
                        // تشغيل صوت التصادم بجهد منخفض
                        if (crashSoundPool != null) {
                            crashSoundPool.play(crashSoundId, 0.3f, 0.3f, 1, 0, 1f);
                        }

                        // تحديث الـ highscore وتخزين النتيجة
                        if (score > highscore) {
                            highscore = score;
                        }
                        sp.edit().putString("hs", String.valueOf(highscore)).apply();
                        sp.edit().putString("score", String.valueOf(score)).apply();

                        // حفظ العملة أيضًا عند انتهاء اللعبة
                        sp.edit().putString("coins", String.valueOf(coins)).apply();

                        // تحديث الـ highscore والعملة في Firebase Realtime Database
                        String userId = sp.getString("userId", null);
                        if (userId != null) {
                            DatabaseReference userRef = FirebaseDatabase.getInstance()
                                    .getReference("users").child(userId);
                            userRef.child("hs").setValue(highscore);
                            userRef.child("coins").setValue(coins);
                        }

                        // إنهاء اللعبة
                        finish();
                        if (game != null && game.isPlaying()) {
                            game.pause(); // إيقاف الموسيقى عند انتهاء اللعبة
                        }
                        return; // إنهاء onDraw بعد التصادم
                    }
                }

                // حذف السيارة إذا تجاوزت الشاشة وتحديث النتيجة والسرعة
                if (carY > viewHeight + carHeight) {
                    otherCars.remove(i);
                    score++;
                    speed = 1 + Math.abs(score / 8);

                    // منح عملة واحدة لكل 5 سيارات (COIN_THRESHOLD)
                    if (score % COIN_THRESHOLD == 0) {
                        coins++;
                        // حفظ العملة في SharedPreferences
                        sp.edit().putString("coins", String.valueOf(coins)).apply();
                    }

                    if (score > highscore) {
                        highscore = score;
                    }
                }
            }

            // عرض النتيجة والسرعة والعملة على الشاشة باللون الأحمر
            myPaint.setTextSize(40);
            canvas.drawText("Score: " + score, 80f, 80f, myPaint);
            canvas.drawText("Speed: " + speed, 380f, 80f, myPaint);
            canvas.drawText("Coin: " + coins, 680f, 80f, myPaint);

            invalidate();
        }

        @Override
        public boolean onTouchEvent(MotionEvent event) {
            switch (event.getAction()) {
                case MotionEvent.ACTION_DOWN:
                    float x = event.getX();
                    // الانتقال للمسار الأيسر
                    if (x < viewWidth / 2) {
                        if (myCarPosition > 0) {
                            myCarPosition--;
                        }
                    } 
                    // الانتقال للمسار الأيمن
                    else if (x > viewWidth / 2) {
                        if (myCarPosition < 2) {
                            myCarPosition++;
                        }
                    }
                    invalidate();
                    break;
                case MotionEvent.ACTION_UP:
                    break;
            }
            return true;
        }

        // دالة getRandom لتوليد رقم عشوائي بين min و max
        private int getRandom(int min, int max) {
            return (int) (Math.random() * (max - min + 1) + min);
        }
    }
              }
