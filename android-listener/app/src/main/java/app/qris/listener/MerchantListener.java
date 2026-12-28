package app.qris.listener;

import android.app.Notification;
import android.service.notification.NotificationListenerService;
import android.service.notification.StatusBarNotification;
import java.util.UUID;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

public final class MerchantListener extends NotificationListenerService {
    private final ExecutorService writer = Executors.newSingleThreadExecutor();

    @Override public void onListenerConnected() { UploadJob.schedule(this); }

    @Override public void onNotificationPosted(StatusBarNotification item) {
        try (Store store = new Store(this)) {
            if (!store.enabled() || !store.prefs.getString("package", "").equals(item.getPackageName())) return;
        }
        Notification notification = item.getNotification();
        if ((notification.flags & Notification.FLAG_GROUP_SUMMARY) != 0) return;
        CharSequence rawTitle = notification.extras.getCharSequence(Notification.EXTRA_TITLE);
        CharSequence rawText = notification.extras.getCharSequence(Notification.EXTRA_BIG_TEXT);
        if (rawText == null || rawText.length() == 0) rawText = notification.extras.getCharSequence(Notification.EXTRA_TEXT);
        String title = rawTitle == null ? "" : rawTitle.toString();
        String text = rawText == null ? "" : rawText.toString();
        String source = item.getPackageName();
        long posted = notification.when > 0 ? notification.when : item.getPostTime();
        if (!Contract.allowed(source, source, false, title, text)) return;
        // Same OS key and original time are one notification; updates are not new payments.
        String fingerprint = Contract.digest(item.getKey() + ":" + posted);
        writer.execute(() -> {
            try (Store store = new Store(this)) {
                synchronized (Store.LOCK) {
                    if (!store.enabled() || !source.equals(store.prefs.getString("package", ""))) return;
                    String body = Contract.payload(UUID.randomUUID().toString(), source, posted, title, text);
                    if (store.enqueue(fingerprint, body)) UploadJob.schedule(this);
                }
            } catch (Exception error) {
                try (Store store = new Store(this)) { store.notice("Penyimpanan gagal. Buka aplikasi dan periksa perangkat."); }
            }
        });
    }
    @Override public void onDestroy() {
        writer.shutdown();
        super.onDestroy();
    }
}
