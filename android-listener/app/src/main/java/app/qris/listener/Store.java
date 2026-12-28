package app.qris.listener;

import android.content.ContentValues;
import android.content.Context;
import android.content.SharedPreferences;
import android.database.Cursor;
import android.database.sqlite.SQLiteDatabase;
import android.database.sqlite.SQLiteOpenHelper;
import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyProperties;
import android.util.Base64;
import java.nio.charset.StandardCharsets;
import java.security.KeyStore;
import javax.crypto.Cipher;
import javax.crypto.KeyGenerator;
import javax.crypto.SecretKey;
import javax.crypto.spec.GCMParameterSpec;

final class Store extends SQLiteOpenHelper {
    static final Object LOCK = new Object();
    static volatile boolean uploading;
    final SharedPreferences prefs;

    Store(Context context) {
        super(context.getApplicationContext(), "events.db", null, 1);
        prefs = context.getSharedPreferences("config", Context.MODE_PRIVATE);
    }
    @Override public void onCreate(SQLiteDatabase db) {
        db.execSQL("CREATE TABLE seen (fingerprint TEXT PRIMARY KEY, created INTEGER NOT NULL)");
        db.execSQL("CREATE TABLE queue (_id INTEGER PRIMARY KEY, payload TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0, due INTEGER NOT NULL DEFAULT 0, failed INTEGER NOT NULL DEFAULT 0)");
    }
    @Override public void onUpgrade(SQLiteDatabase db, int oldVersion, int newVersion) {
        throw new IllegalStateException("Migrasi antrean diperlukan; jangan hapus data otomatis.");
    }

    private SecretKey key() throws Exception {
        KeyStore store = KeyStore.getInstance("AndroidKeyStore");
        store.load(null);
        if (!store.containsAlias("qris-listener")) {
            KeyGenerator generator = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore");
            generator.init(new KeyGenParameterSpec.Builder("qris-listener", KeyProperties.PURPOSE_ENCRYPT | KeyProperties.PURPOSE_DECRYPT)
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM).setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE).build());
            generator.generateKey();
        }
        return (SecretKey) store.getKey("qris-listener", null);
    }
    String seal(String value) throws Exception {
        synchronized (LOCK) {
            Cipher cipher = Cipher.getInstance("AES/GCM/NoPadding");
            cipher.init(Cipher.ENCRYPT_MODE, key());
            byte[] ciphertext = cipher.doFinal(value.getBytes(StandardCharsets.UTF_8));
            return Base64.encodeToString(cipher.getIV(), Base64.NO_WRAP) + ":" + Base64.encodeToString(ciphertext, Base64.NO_WRAP);
        }
    }
    String open(String value) throws Exception {
        synchronized (LOCK) {
            String[] parts = value.split(":", -1);
            if (parts.length != 2) throw new IllegalStateException("Data kunci tidak valid.");
            Cipher cipher = Cipher.getInstance("AES/GCM/NoPadding");
            cipher.init(Cipher.DECRYPT_MODE, key(), new GCMParameterSpec(128, Base64.decode(parts[0], Base64.NO_WRAP)));
            return new String(cipher.doFinal(Base64.decode(parts[1], Base64.NO_WRAP)), StandardCharsets.UTF_8);
        }
    }
    boolean enabled() { return prefs.getBoolean("enabled", false); }
    void notice(String code) { prefs.edit().putString("status", code).apply(); }
    long count(boolean failedOnly) {
        try (Cursor cursor = getReadableDatabase().rawQuery("SELECT COUNT(*) FROM queue" + (failedOnly ? " WHERE failed=1" : ""), null)) {
            cursor.moveToFirst(); return cursor.getLong(0);
        }
    }
    void save(String endpoint, String device, String pkg, String secret, String ca) throws Exception {
        synchronized (LOCK) {
            if (enabled() || uploading) throw new IllegalArgumentException("Berhenti dan tunggu worker selesai sebelum mengubah konfigurasi.");
            if (count(false) > 0 && (!Contract.origin(endpoint).equals(prefs.getString("origin", ""))
                || !device.equals(prefs.getString("device", "")) || !pkg.equals(prefs.getString("package", ""))))
                throw new IllegalArgumentException("Antrean masih ada. Tujuan/identitas lama tidak boleh berubah; secret/CA untuk profil yang sama boleh diperbaiki.");
            Contract.validate(endpoint, device, pkg, secret);
            if (!prefs.edit().putString("origin", Contract.origin(endpoint)).putString("device", device)
                .putString("package", pkg).putString("secret", seal(secret)).putString("ca", ca)
                .putString("status", "Konfigurasi disimpan. Listener belum aktif.").commit())
                throw new IllegalStateException("Konfigurasi gagal disimpan.");
        }
    }
    boolean enqueue(String fingerprint, String body) throws Exception {
        synchronized (LOCK) {
            SQLiteDatabase db = getWritableDatabase();
            db.beginTransaction();
            try {
                try (Cursor cursor = db.rawQuery("SELECT 1 FROM seen WHERE fingerprint=?", new String[]{fingerprint})) {
                    if (cursor.moveToFirst()) return false;
                }
                // ponytail: 500 waiting/failed events; stop capture on overflow rather than silently evict events.
                if (count(false) >= 500) { notice("Antrean penuh. Jeda tangkapan; periksa pengiriman."); return false; }
                ContentValues seen = new ContentValues();
                seen.put("fingerprint", fingerprint); seen.put("created", System.currentTimeMillis());
                db.insertOrThrow("seen", null, seen);
                ContentValues event = new ContentValues(); event.put("payload", seal(body));
                db.insertOrThrow("queue", null, event);
                // ponytail: retain last 5000 notification identities, no full notification history on HP.
                db.execSQL("DELETE FROM seen WHERE fingerprint NOT IN (SELECT fingerprint FROM seen ORDER BY created DESC LIMIT 5000)");
                db.setTransactionSuccessful();
                notice("Event menunggu pengiriman. Bukan konfirmasi pembayaran.");
                return true;
            } finally { db.endTransaction(); }
        }
    }
    void resetRetries() {
        synchronized (LOCK) {
            getWritableDatabase().execSQL("UPDATE queue SET failed=0,attempts=0,due=0");
        }
    }
    void clearQueue() {
        synchronized (LOCK) { getWritableDatabase().delete("queue", null, null); }
    }
    long nextDelay() {
        try (Cursor cursor = getReadableDatabase().rawQuery("SELECT MIN(due) FROM queue WHERE failed=0", null)) {
            if (!cursor.moveToFirst() || cursor.isNull(0)) return -1;
            return Math.max(0, cursor.getLong(0) - System.currentTimeMillis());
        }
    }
}
