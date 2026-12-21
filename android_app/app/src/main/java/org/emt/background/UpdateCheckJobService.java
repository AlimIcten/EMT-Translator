package org.emt.background;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.job.JobInfo;
import android.app.job.JobParameters;
import android.app.job.JobScheduler;
import android.app.job.JobService;
import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.graphics.Bitmap;
import android.graphics.BitmapFactory;
import android.util.Log;

import com.chaquo.python.PyObject;
import com.chaquo.python.Python;
import com.chaquo.python.android.AndroidPlatform;

import org.emt.emttranslator.R;
import org.json.JSONObject;

import java.io.File;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/**
 * Chaquopy-backed JobService for scheduled new-chapter checks.
 * Preserves JOB_ID = 2026 so existing user schedules migrate seamlessly.
 */
public final class UpdateCheckJobService extends JobService {
    public static final int JOB_ID = 2026;
    private static final String TAG = "EMTUpdateJob";
    private static final String CHANNEL_ID = "emt_new_chapters";
    private static final int NOTIFICATION_ID = 2026;
    private final ExecutorService executor = Executors.newSingleThreadExecutor();
    private volatile boolean cancelled = false;

    public static boolean schedule(Context context, long intervalMillis) {
        JobScheduler scheduler = (JobScheduler) context.getSystemService(Context.JOB_SCHEDULER_SERVICE);
        if (scheduler == null) return false;
        if (intervalMillis <= 0) {
            scheduler.cancel(JOB_ID);
            return true;
        }
        JobInfo job = new JobInfo.Builder(
                JOB_ID,
                new ComponentName(context, UpdateCheckJobService.class)
        )
                .setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY)
                .setPersisted(true)
                .setPeriodic(
                        Math.max(JobInfo.getMinPeriodMillis(), intervalMillis),
                        JobInfo.getMinFlexMillis()
                )
                .build();
        JobInfo existing = scheduler.getPendingJob(JOB_ID);
        if (existing != null && existing.equals(job)) return true;
        return scheduler.schedule(job) == JobScheduler.RESULT_SUCCESS;
    }

    public static boolean postNewChapterNotification(Context context, String title, String body) {
        try {
            NotificationManager manager = context.getSystemService(NotificationManager.class);
            if (manager == null || !manager.areNotificationsEnabled()) return false;
            NotificationChannel ch = manager.getNotificationChannel(CHANNEL_ID);
            if (ch == null) {
                ch = new NotificationChannel(
                        CHANNEL_ID, "Yeni Bölüm Bildirimleri", NotificationManager.IMPORTANCE_DEFAULT);
                manager.createNotificationChannel(ch);
                ch = manager.getNotificationChannel(CHANNEL_ID);
            }
            if (ch == null || ch.getImportance() == NotificationManager.IMPORTANCE_NONE) {
                return false;
            }
            String safeTitle = (title != null && !title.isEmpty()) ? title : "Yeni Re:Zero Bölümü!";
            String safeBody = (body != null && !body.isEmpty()) ? body : "Yeni bölüm yayınlandı.";
            Intent launch = context.getPackageManager().getLaunchIntentForPackage(context.getPackageName());
            Bitmap largeIcon = BitmapFactory.decodeResource(context.getResources(), R.mipmap.ic_launcher_round);
            Notification.Builder builder = new Notification.Builder(context, CHANNEL_ID)
                    .setSmallIcon(R.drawable.ic_stat_emt)
                    .setLargeIcon(largeIcon)
                    .setContentTitle(safeTitle)
                    .setContentText(safeBody)
                    .setStyle(new Notification.BigTextStyle().bigText(safeBody))
                    .setAutoCancel(true);
            if (launch != null) {
                builder.setContentIntent(PendingIntent.getActivity(context, NOTIFICATION_ID, launch,
                        PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE));
            }
            manager.notify(NOTIFICATION_ID, builder.build());
            return true;
        } catch (Exception err) {
            Log.w(TAG, "Notification dispatch skipped", err);
            return false;
        }
    }

    @Override
    public boolean onStartJob(final JobParameters params) {
        cancelled = false;
        executor.execute(() -> {
            try {
                if (getApplication() instanceof org.emt.emttranslator.EMTApplication) {
                    ((org.emt.emttranslator.EMTApplication) getApplication()).ensurePythonAndSeedsStarted();
                } else if (!Python.isStarted()) {
                    Python.start(new AndroidPlatform(getApplicationContext()));
                }
                if (cancelled) {
                    return;
                }
                File dataRoot = new File(getFilesDir(), "emt-data");
                dataRoot.mkdirs();
                File seedRoot = new File(getCacheDir(), "emt-seed");
                Python py = Python.getInstance();
                PyObject mod = py.getModule("src.android_bridge");
                PyObject bridge = mod.callAttr("get_bridge", dataRoot.getAbsolutePath(), seedRoot.getAbsolutePath());
                String raw = bridge.callAttr("check_new_chapters_now").toString();
                JSONObject res = new JSONObject(raw);
                if (res.optBoolean("ok", false) && res.optBoolean("has_new", false)) {
                    String title = res.optString("notification_title", "Yeni Re:Zero Bölümü!");
                    String body = res.optString("notification_body", res.optString("summary", ""));
                    if (postNewChapterNotification(getApplicationContext(), title, body)) {
                        String ackRaw = bridge.callAttr("ack_new_chapter_notifications").toString();
                        JSONObject ackRes = new JSONObject(ackRaw);
                        if (!ackRes.optBoolean("ok", false)) {
                            Log.w(TAG, "Failed to ack new chapter notifications: " + ackRes.optString("error", "unknown"));
                        }
                    }
                }
                Log.i(TAG, "Scheduled chapter check completed");
            } catch (Exception err) {
                Log.e(TAG, "Scheduled chapter check failed", err);
            } finally {
                if (!cancelled) {
                    jobFinished(params, false);
                }
            }
        });
        return true;
    }

    @Override
    public boolean onStopJob(JobParameters params) {
        cancelled = true;
        return true;
    }

    @Override
    public void onDestroy() {
        executor.shutdownNow();
        super.onDestroy();
    }
}
