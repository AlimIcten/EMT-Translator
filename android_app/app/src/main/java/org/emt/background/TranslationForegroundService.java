package org.emt.background;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Context;
import android.content.Intent;
import android.content.pm.ServiceInfo;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.os.Build;
import android.os.Handler;
import android.os.IBinder;
import android.os.Looper;
import android.os.PowerManager;

import org.emt.emttranslator.R;

/** Foreground lifetime for the Python translation thread in this same process. */
public final class TranslationForegroundService extends Service {
    private static final String CHANNEL = "emt_translation_progress";
    private static final String DONE_CHANNEL = "emt_translation_done";
    private static final int NOTIFICATION = 1001;
    private static final int DONE_NOTIFICATION = 1002;
    private static String owner;
    private static String state = "stopped";
    private static TranslationForegroundService instance;
    private static Bitmap cachedLargeIcon;
    private static String lastTitle = "";
    private static String lastDetail = "";
    private static int lastPercent = 0;
    private String serviceOwner;
    private PowerManager.WakeLock wakeLock;

    private static synchronized Bitmap getLargeIcon(Context context) {
        if (cachedLargeIcon == null || cachedLargeIcon.isRecycled()) {
            cachedLargeIcon = BitmapFactory.decodeResource(context.getResources(), R.mipmap.ic_launcher_round);
        }
        return cachedLargeIcon;
    }

    public static synchronized void begin(Context context, String token) {
        if (owner != null) {
            return;
        }
        owner = token;
        state = "starting";
        lastTitle = "EMT Translator";
        lastDetail = "Çeviri başlatılıyor…";
        lastPercent = 0;
        try {
            Intent intent = new Intent(context, TranslationForegroundService.class);
            intent.putExtra("owner", token);
            context.startForegroundService(intent);
        } catch (RuntimeException error) {
            owner = null;
            state = "stopped";
        }
    }

    public static void updateProgress(Context context, String title, String detail, int percent) {
        synchronized (TranslationForegroundService.class) {
            if (owner == null || (!"running".equals(state) && !"starting".equals(state))) {
                return;
            }
            if (title != null && !title.isEmpty()) {
                lastTitle = title;
            }
            lastDetail = detail != null ? detail : "";
            lastPercent = Math.max(0, Math.min(100, percent));
        }
        try {
            NotificationManager manager = context.getSystemService(NotificationManager.class);
            if (manager == null) return;
            manager.createNotificationChannel(new NotificationChannel(
                    CHANNEL, "Çeviri İlerlemesi", NotificationManager.IMPORTANCE_LOW));
            Intent launch = context.getPackageManager().getLaunchIntentForPackage(context.getPackageName());
            Notification.Builder builder = new Notification.Builder(context, CHANNEL)
                    .setSmallIcon(R.drawable.ic_stat_emt)
                    .setLargeIcon(getLargeIcon(context))
                    .setContentTitle(title != null && !title.isEmpty() ? title : "EMT Translator")
                    .setContentText(detail != null ? detail : "")
                    .setProgress(100, Math.max(0, Math.min(100, percent)), percent <= 0)
                    .setOnlyAlertOnce(true)
                    .setOngoing(true);
            if (launch != null) {
                builder.setContentIntent(PendingIntent.getActivity(context, 0, launch,
                        PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE));
            }
            manager.notify(NOTIFICATION, builder.build());
        } catch (Exception ignored) {
        }
    }

    public static void showFinishedNotification(Context context, String title, String body) {
        try {
            NotificationManager manager = context.getSystemService(NotificationManager.class);
            if (manager == null) return;
            manager.createNotificationChannel(new NotificationChannel(
                    DONE_CHANNEL, "Çeviri Sonucu", NotificationManager.IMPORTANCE_DEFAULT));
            String safeBody = body != null ? body : "";
            Intent launch = context.getPackageManager().getLaunchIntentForPackage(context.getPackageName());
            Notification.Builder builder = new Notification.Builder(context, DONE_CHANNEL)
                    .setSmallIcon(R.drawable.ic_stat_emt)
                    .setLargeIcon(getLargeIcon(context))
                    .setContentTitle(title != null && !title.isEmpty() ? title : "EMT Translator")
                    .setContentText(safeBody)
                    .setStyle(new Notification.BigTextStyle().bigText(safeBody))
                    .setAutoCancel(true);
            if (launch != null) {
                builder.setContentIntent(PendingIntent.getActivity(context, 1, launch,
                        PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE));
            }
            manager.notify(DONE_NOTIFICATION, builder.build());
        } catch (Exception ignored) {
        }
    }

    public static synchronized String getState(String token) {
        return token != null && token.equals(owner) ? state : "stopped";
    }

    public static void finish(Context context, String token) {
        synchronized (TranslationForegroundService.class) {
            if (owner == null || (token != null && !token.equals(owner))) {
                return;
            }
            owner = null;
            state = "stopped";
            lastTitle = "";
            lastDetail = "";
            lastPercent = 0;
        }
        new Handler(Looper.getMainLooper()).post(() -> {
            synchronized (TranslationForegroundService.class) {
                if (owner != null) {
                    return;
                }
                if (instance != null) {
                    instance.releaseWakeLock();
                    instance.stopForeground(STOP_FOREGROUND_REMOVE);
                    instance.stopSelf();
                }
            }
        });
    }

    private void acquireWakeLock() {
        try {
            if (wakeLock == null) {
                PowerManager pm = (PowerManager) getSystemService(POWER_SERVICE);
                if (pm != null) {
                    wakeLock = pm.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "EMTTranslator:TranslationWakeLock");
                    wakeLock.setReferenceCounted(false);
                }
            }
            if (wakeLock != null && !wakeLock.isHeld()) {
                wakeLock.acquire(2 * 60 * 60 * 1000L);
            }
        } catch (Exception ignored) {
        }
    }

    private void releaseWakeLock() {
        try {
            if (wakeLock != null && wakeLock.isHeld()) {
                wakeLock.release();
            }
        } catch (Exception ignored) {
        }
    }

    private void promoteToForeground() {
        NotificationManager manager = getSystemService(NotificationManager.class);
        if (manager != null) {
            manager.createNotificationChannel(new NotificationChannel(
                    CHANNEL, "Çeviri İlerlemesi", NotificationManager.IMPORTANCE_LOW));
        }
        String title;
        String detail;
        int pct;
        synchronized (TranslationForegroundService.class) {
            title = (lastTitle != null && !lastTitle.isEmpty()) ? lastTitle : "EMT Translator";
            detail = (lastDetail != null && !lastDetail.isEmpty()) ? lastDetail : "Çeviri sürüyor…";
            pct = lastPercent;
        }
        Intent launch = getPackageManager().getLaunchIntentForPackage(getPackageName());
        Notification.Builder builder = new Notification.Builder(this, CHANNEL)
                .setSmallIcon(R.drawable.ic_stat_emt)
                .setLargeIcon(getLargeIcon(this))
                .setContentTitle(title)
                .setContentText(detail)
                .setProgress(100, pct, pct <= 0)
                .setOnlyAlertOnce(true)
                .setOngoing(true);
        if (launch != null) {
            builder.setContentIntent(PendingIntent.getActivity(this, 0, launch,
                    PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE));
        }
        if (Build.VERSION.SDK_INT >= 29) {
            startForeground(NOTIFICATION, builder.build(),
                    ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC);
        } else {
            startForeground(NOTIFICATION, builder.build());
        }
    }

    @Override
    public void onCreate() {
        super.onCreate();
        synchronized (TranslationForegroundService.class) {
            instance = this;
        }
        try {
            acquireWakeLock();
            promoteToForeground();
        } catch (RuntimeException error) {
            synchronized (TranslationForegroundService.class) {
                owner = null;
                state = "failed";
            }
            releaseWakeLock();
            stopSelf();
        }
    }

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        boolean valid = false;
        synchronized (TranslationForegroundService.class) {
            String token = intent == null ? null : intent.getStringExtra("owner");
            if (owner == null || !owner.equals(token) || "failed".equals(state)) {
                stopSelf(startId);
            } else {
                serviceOwner = token;
                state = "running";
                valid = true;
            }
        }
        if (valid) {
            try {
                acquireWakeLock();
                promoteToForeground();
            } catch (RuntimeException error) {
                synchronized (TranslationForegroundService.class) {
                    owner = null;
                    state = "failed";
                }
                releaseWakeLock();
                stopSelf(startId);
            }
        }
        return START_NOT_STICKY;
    }

    // Signature added in API 35; deliberately no @Override so SDK 34 can build.
    public void onTimeout(int startId, int foregroundServiceType) {
        synchronized (TranslationForegroundService.class) {
            owner = null;
            state = "timeout";
        }
        releaseWakeLock();
        stopForeground(STOP_FOREGROUND_REMOVE);
        // Notify Python worker to cancel gracefully so background work does not outlive the FGS quota.
        final Context appCtx = getApplicationContext();
        new Thread(() -> {
            try {
                if (com.chaquo.python.Python.isStarted()) {
                    java.io.File dataRoot = new java.io.File(appCtx.getFilesDir(), "emt-data");
                    java.io.File seedRoot = new java.io.File(appCtx.getCacheDir(), "emt-seed");
                    com.chaquo.python.Python py = com.chaquo.python.Python.getInstance();
                    com.chaquo.python.PyObject mod = py.getModule("src.android_bridge");
                    com.chaquo.python.PyObject bridge = mod.callAttr(
                            "get_bridge", dataRoot.getAbsolutePath(), seedRoot.getAbsolutePath());
                    bridge.callAttr("cancel_translation");
                }
            } catch (Exception ignored) {
            }
        }, "emt-fgs-timeout-cancel").start();
        showFinishedNotification(
                appCtx,
                "Çeviri Duraklatıldı",
                "Android arka plan süre sınırı doldu; ilerlemeniz kaydedildi, uygulamayı açıp devam edebilirsiniz."
        );
        stopSelf();
    }

    @Override
    public void onDestroy() {
        releaseWakeLock();
        synchronized (TranslationForegroundService.class) {
            if (instance == this) {
                instance = null;
                if (serviceOwner != null && serviceOwner.equals(owner)) {
                    owner = null;
                    if (!"failed".equals(state) && !"timeout".equals(state)) {
                        state = "stopped";
                    }
                }
            }
        }
        super.onDestroy();
    }

    @Override
    public IBinder onBind(Intent intent) {
        return null;
    }
}
