package app.qris.listener;

import android.app.job.JobInfo;
import android.app.job.JobParameters;
import android.app.job.JobScheduler;
import android.app.job.JobService;
import android.content.ComponentName;
import android.content.ContentValues;
import android.content.Context;
import android.database.Cursor;
import org.json.JSONObject;
import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.security.KeyStore;
import java.security.cert.CertificateFactory;
import java.util.UUID;
import javax.net.ssl.HttpsURLConnection;
import javax.net.ssl.SSLContext;
import javax.net.ssl.TrustManagerFactory;

public final class UploadJob extends JobService {
    private static final int ID = 1201;
    private static final Object SCHEDULER_LOCK = new Object();
    private volatile boolean stopped;
    private volatile HttpsURLConnection connection;

    static void schedule(Context context) {
        synchronized (SCHEDULER_LOCK) {
            try (Store store = new Store(context)) {
                if (!store.enabled()) return;
                long delay = store.nextDelay();
                if (delay < 0) return;
                JobScheduler scheduler = context.getSystemService(JobScheduler.class);
                if (scheduler.getPendingJob(ID) != null) return;
                JobInfo info = new JobInfo.Builder(ID, new ComponentName(context, UploadJob.class))
                    .setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY).setMinimumLatency(Math.max(1000, delay))
                    .setBackoffCriteria(30000, JobInfo.BACKOFF_POLICY_EXPONENTIAL).setPersisted(true).build();
                if (scheduler.schedule(info) != JobScheduler.RESULT_SUCCESS)
                    store.notice("Penjadwalan tertunda oleh Android. Buka aplikasi untuk mencoba lagi.");
            }
        }
    }
    static void cancel(Context context) { context.getSystemService(JobScheduler.class).cancel(ID); }

    @Override public boolean onStartJob(JobParameters params) {
        synchronized (Store.LOCK) {
            if (Store.uploading) return false;
            Store.uploading = true;
        }
        stopped = false;
        new Thread(() -> {
            try (Store store = new Store(this)) {
                for (int i = 0; i < 10 && !stopped && store.enabled(); i++) {
                    long id; String encrypted; int attempts;
                    try (Cursor row = store.getReadableDatabase().rawQuery(
                        "SELECT _id,payload,attempts FROM queue WHERE failed=0 AND due<=? ORDER BY _id LIMIT 1",
                        new String[]{Long.toString(System.currentTimeMillis())})) {
                        if (!row.moveToFirst()) break;
                        id = row.getLong(0); encrypted = row.getString(1); attempts = row.getInt(2);
                    }
                    int status = -1; boolean accepted = false;
                    try {
                        String origin = Contract.origin(store.prefs.getString("origin", ""));
                        String body = store.open(encrypted);
                        String secret = store.open(store.prefs.getString("secret", ""));
                        String nonce = UUID.randomUUID().toString();
                        String timestamp = Long.toString(System.currentTimeMillis() / 1000);
                        connection = (HttpsURLConnection) new URL(origin + Contract.PATH).openConnection();
                        connection.setInstanceFollowRedirects(false);
                        connection.setConnectTimeout(10000); connection.setReadTimeout(10000);
                        String ca = store.prefs.getString("ca", "");
                        if (!ca.isEmpty()) connection.setSSLSocketFactory(localTrust(ca).getSocketFactory());
                        connection.setRequestMethod("POST"); connection.setDoOutput(true);
                        connection.setRequestProperty("Content-Type", "application/json");
                        connection.setRequestProperty("X-Device-Id", store.prefs.getString("device", ""));
                        connection.setRequestProperty("X-Timestamp", timestamp);
                        connection.setRequestProperty("X-Nonce", nonce);
                        connection.setRequestProperty("X-Signature", Contract.signature(secret, timestamp, nonce, body));
                        byte[] bytes = body.getBytes(StandardCharsets.UTF_8);
                        connection.setFixedLengthStreamingMode(bytes.length);
                        if (stopped || !store.enabled()) break;
                        try (java.io.OutputStream output = connection.getOutputStream()) { output.write(bytes); }
                        status = connection.getResponseCode();
                        if (status == 200 || status == 202) {
                            try (InputStream input = connection.getInputStream()) {
                                ByteArrayOutputStream output = new ByteArrayOutputStream();
                                byte[] buffer = new byte[512]; int read;
                                while ((read = input.read(buffer)) != -1) {
                                    if (output.size() + read > 4096) throw new IllegalArgumentException();
                                    output.write(buffer, 0, read);
                                }
                                JSONObject result = new JSONObject(output.toString(StandardCharsets.UTF_8.name()));
                                accepted = new JSONObject(body).getString("event_id").equals(result.optString("event_id"))
                                    && "NEEDS_REVIEW".equals(result.optString("status")) && !result.optBoolean("queued", true);
                            }
                        }
                    } catch (Exception error) {
                        status = -1; // Keep event and retry, same event ID/body; never log credential or response body.
                    } finally {
                        if (connection != null) connection.disconnect();
                        connection = null;
                    }
                    if (stopped) break;
                    synchronized (Store.LOCK) {
                        if (accepted) {
                            store.getWritableDatabase().delete("queue", "_id=?", new String[]{Long.toString(id)});
                            store.notice("Event diterima server: perlu review, bukan pembayaran terverifikasi.");
                        } else {
                            int next = attempts + 1;
                            boolean failed = next >= Contract.MAX_ATTEMPTS || (status != -1 && !Contract.retryable(status));
                            ContentValues values = new ContentValues();
                            values.put("attempts", next); values.put("failed", failed ? 1 : 0);
                            values.put("due", System.currentTimeMillis() + Contract.delay(next));
                            store.getWritableDatabase().update("queue", values, "_id=?", new String[]{Long.toString(id)});
                            store.notice(failed ? "Event tertahan. Periksa sertifikat, jam HP, ID/secret, atau izin perangkat."
                                : "Koneksi tertunda. Antrean disimpan untuk dicoba lagi.");
                        }
                    }
                }
            } catch (Exception error) {
                try (Store store = new Store(this)) { store.notice("Worker gagal; antrean tetap disimpan."); }
            } finally {
                synchronized (Store.LOCK) { Store.uploading = false; }
                if (!stopped) jobFinished(params, false);
                new android.os.Handler(getMainLooper()).postDelayed(() -> schedule(this), 1000);
            }
        }, "qris-uploader").start();
        return true;
    }

    static SSLContext localTrust(String pem) throws Exception {
        KeyStore trust = KeyStore.getInstance(KeyStore.getDefaultType()); trust.load(null);
        try (InputStream input = new ByteArrayInputStream(pem.getBytes(StandardCharsets.US_ASCII))) {
            trust.setCertificateEntry("local-ca", CertificateFactory.getInstance("X.509").generateCertificate(input));
        }
        TrustManagerFactory factory = TrustManagerFactory.getInstance(TrustManagerFactory.getDefaultAlgorithm());
        factory.init(trust);
        SSLContext ssl = SSLContext.getInstance("TLS"); ssl.init(null, factory.getTrustManagers(), null);
        return ssl; // Default HttpsURLConnection hostname verification remains enabled.
    }
    @Override public boolean onStopJob(JobParameters params) {
        stopped = true;
        if (connection != null) connection.disconnect();
        return true;
    }
}
