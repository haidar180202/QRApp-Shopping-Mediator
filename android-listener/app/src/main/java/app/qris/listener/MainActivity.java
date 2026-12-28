package app.qris.listener;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.ComponentName;
import android.content.Intent;
import android.graphics.Color;
import android.os.Bundle;
import android.provider.Settings;
import android.service.notification.NotificationListenerService;
import android.text.InputType;
import android.view.View;
import android.view.WindowInsets;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.security.cert.CertificateFactory;
import java.security.cert.X509Certificate;

public final class MainActivity extends Activity {
    private static final int PICK_CA = 10;
    private EditText origin, device, pkg, secret;
    private TextView status, caStatus;
    private String ca = "", caOrigin = "";
    private Store store;

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        getWindow().setFlags(android.view.WindowManager.LayoutParams.FLAG_SECURE, android.view.WindowManager.LayoutParams.FLAG_SECURE);
        store = new Store(this);
        ScrollView scroll = new ScrollView(this);
        LinearLayout content = new LinearLayout(this); content.setOrientation(LinearLayout.VERTICAL);
        int pad = (int)(20 * getResources().getDisplayMetrics().density);
        content.setPadding(pad, pad, pad, pad);
        scroll.addView(content); setContentView(scroll);
        scroll.setOnApplyWindowInsetsListener((view, insets) -> {
            if (android.os.Build.VERSION.SDK_INT >= 30) {
                android.graphics.Insets bars = insets.getInsets(WindowInsets.Type.systemBars() | WindowInsets.Type.displayCutout());
                view.setPadding(bars.left, bars.top, bars.right, bars.bottom);
            } else {
                view.setPadding(insets.getSystemWindowInsetLeft(), insets.getSystemWindowInsetTop(),
                    insets.getSystemWindowInsetRight(), insets.getSystemWindowInsetBottom());
            }
            return insets;
        });
        text(content, "QRIS Listener · TES", 26);
        text(content, "Notifikasi baru saja, bukan history lama atau bukti pembayaran. Backend lokal/VPS hanya menerima event perlu review. WhatsApp belum otomatis.", 15);
        text(content, "Izin akses notifikasi Android bisa melihat notifikasi sensitif. Aplikasi ini memproses hanya package merchant terpilih. Jangan masukkan PIN, password, atau OTP DANA.", 14);
        origin = field(content, "Alamat backend HTTPS (tanpa path)", store.prefs.getString("origin", ""), false);
        origin.setHint("https://alamat-server:8443");
        device = field(content, "Device ID dari admin (bukan IMEI)", store.prefs.getString("device", ""), false);
        pkg = field(content, "Package aplikasi merchant yang sudah diperiksa", store.prefs.getString("package", ""), false);
        secret = field(content, "Secret perangkat; kosongkan untuk mempertahankan secret tersimpan", "", true);
        ca = store.prefs.getString("ca", ""); caOrigin = ca.isEmpty() ? "" : store.prefs.getString("origin", "");
        caStatus = text(content, "", 13); updateCaStatus();
        button(content, "Impor CA publik untuk tes lokal", () -> {
            if (store.enabled()) { show("Berhenti dulu sebelum mengubah kepercayaan sertifikat."); return; }
            try { Contract.origin(origin.getText().toString()); }
            catch (IllegalArgumentException error) { show(error.getMessage()); return; }
            Intent intent = new Intent(Intent.ACTION_OPEN_DOCUMENT).setType("*/*").addCategory(Intent.CATEGORY_OPENABLE);
            startActivityForResult(intent, PICK_CA);
        });
        button(content, "Gunakan CA sistem (VPS/HTTPS normal)", () -> {
            if (store.enabled()) { show("Berhenti dulu sebelum mengganti sertifikat."); return; }
            ca = ""; caOrigin = ""; updateCaStatus();
        });
        button(content, "Simpan konfigurasi", this::save);
        button(content, "Buka izin akses notifikasi Android", () -> {
            try { startActivity(new Intent(Settings.ACTION_NOTIFICATION_LISTENER_SETTINGS)); }
            catch (Exception error) { show("Buka Pengaturan Android → Akses notifikasi secara manual."); }
        });
        button(content, "Mulai listener", () -> new AlertDialog.Builder(this)
            .setTitle("Aktifkan pengiriman notifikasi merchant?")
            .setMessage("Hanya notifikasi baru dari package tersimpan yang diproses. Data dikirim ke backend pilihanmu. Pastikan merchant dan sertifikat benar. Izin OS lebih luas dari filter aplikasi.")
            .setNegativeButton("Batal", null).setPositiveButton("Mulai", (dialog, which) -> {
                if (store.prefs.getString("secret", "").isEmpty()) { show("Simpan konfigurasi yang valid dulu."); return; }
                if (!hasAccess()) { show("Beri izin akses notifikasi melalui Pengaturan Android dulu."); return; }
                store.prefs.edit().putBoolean("enabled", true).commit();
                store.notice("Aktif. Menunggu notifikasi baru dari merchant; background dapat tertunda.");
                NotificationListenerService.requestRebind(new ComponentName(this, MerchantListener.class));
                UploadJob.schedule(this); refresh();
            }).show());
        button(content, "Berhenti (simpan antrean)", () -> {
            store.prefs.edit().putBoolean("enabled", false).commit(); UploadJob.cancel(this);
            store.notice("Berhenti. Antrean tetap ada; request yang terlanjur dikirim mungkin diterima server."); refresh();
        });
        button(content, "Coba kirim ulang antrean", () -> {
            if (!store.enabled()) { show("Aktifkan listener dulu setelah konfigurasi dan izin benar."); return; }
            store.resetRetries(); UploadJob.cancel(this); UploadJob.schedule(this);
            store.notice("Retry dijadwalkan; event ID tetap sama."); refresh();
        });
        button(content, "Hapus antrean lokal", () -> new AlertDialog.Builder(this)
            .setTitle("Hapus event yang belum terkirim?")
            .setMessage("Data antrean di HP hilang permanen, termasuk event gagal. Tidak menghapus event yang sudah diterima web. Request yang sedang berjalan mungkin tetap sampai.")
            .setNegativeButton("Batal", null).setPositiveButton("Hapus antrean", (dialog, which) -> {
                store.prefs.edit().putBoolean("enabled", false).commit(); UploadJob.cancel(this); store.clearQueue();
                store.notice("Antrean dihapus dengan persetujuan. Listener berhenti."); refresh();
            }).show());
        button(content, "Perbarui status", this::refresh);
        status = text(content, "", 14);
        text(content, "Android 8+. Tidak membutuhkan root, SMS, kontak, atau accessibility. Tidak mengambil notifikasi lama saat baru diaktifkan. Doze/kebijakan vendor dapat menunda pengiriman. Event gagal tidak dibuang diam-diam. Batas antrean: 500 event.", 13);
        refresh();
    }

    private void save() {
        try {
            String endpoint = Contract.origin(origin.getText().toString());
            if (!ca.isEmpty() && !endpoint.equals(caOrigin))
                throw new IllegalArgumentException("CA lokal terikat ke alamat sebelumnya. Impor ulang atau pilih CA sistem untuk alamat baru.");
            String key = secret.getText().toString();
            if (key.isEmpty()) {
                if (!device.getText().toString().equals(store.prefs.getString("device", "")))
                    throw new IllegalArgumentException("ID baru perlu secret baru dari admin.");
                key = store.open(store.prefs.getString("secret", ""));
            }
            store.save(endpoint, device.getText().toString().trim(), pkg.getText().toString().trim(), key, ca);
            secret.setText(""); refresh();
        } catch (IllegalArgumentException error) { show(error.getMessage()); }
        catch (Exception error) { show("Tidak dapat menyimpan. Periksa secret perangkat dan kunci Android."); }
    }
    @Override protected void onActivityResult(int request, int result, Intent data) {
        super.onActivityResult(request, result, data);
        if (request != PICK_CA || result != RESULT_OK || data == null || data.getData() == null) return;
        try (InputStream input = getContentResolver().openInputStream(data.getData())) {
            if (input == null) throw new IllegalArgumentException();
            ByteArrayOutputStream bytes = new ByteArrayOutputStream(); byte[] buffer = new byte[1024]; int read;
            while ((read = input.read(buffer)) != -1) {
                if (bytes.size() + read > 16384) throw new IllegalArgumentException(); bytes.write(buffer, 0, read);
            }
            X509Certificate certificate = (X509Certificate) CertificateFactory.getInstance("X.509")
                .generateCertificate(new ByteArrayInputStream(bytes.toByteArray()));
            certificate.checkValidity();
            if (certificate.getBasicConstraints() < 0) throw new IllegalArgumentException();
            String pem = "-----BEGIN CERTIFICATE-----\n" + android.util.Base64.encodeToString(certificate.getEncoded(), android.util.Base64.NO_WRAP) + "\n-----END CERTIFICATE-----\n";
            String endpoint = Contract.origin(origin.getText().toString());
            String fingerprint = Contract.hex(java.security.MessageDigest.getInstance("SHA-256").digest(certificate.getEncoded()));
            new AlertDialog.Builder(this).setTitle("Percayai CA uji untuk alamat ini?")
                .setMessage(endpoint + "\nSHA-256 CA:\n" + fingerprint + "\nBandingkan dengan fingerprint di laptop. Sertifikat hanya dipakai aplikasi ini untuk alamat ini, bukan trust OS global.")
                .setNegativeButton("Batal", null).setPositiveButton("Percayai CA", (dialog, which) -> {
                    ca = pem; caOrigin = endpoint; updateCaStatus(); show("Simpan konfigurasi untuk menerapkan CA.");
                }).show();
        } catch (Exception error) { show("CA tidak valid/kedaluwarsa/terlalu besar. Pilih sertifikat CA publik, bukan private key."); }
    }
    private boolean hasAccess() {
        String value = Settings.Secure.getString(getContentResolver(), "enabled_notification_listeners");
        if (value == null) return false;
        ComponentName own = new ComponentName(this, MerchantListener.class);
        for (String component : value.split(":")) if (own.equals(ComponentName.unflattenFromString(component))) return true;
        return false;
    }
    private void updateCaStatus() { caStatus.setText(ca.isEmpty() ? "TLS: CA sistem, verifikasi hostname aktif." : "TLS: CA lokal terikat " + caOrigin + ". Verifikasi hostname tetap aktif."); }
    private void refresh() {
        if (status == null) return;
        status.setText("Listener: " + (store.enabled() ? "aktif" : "berhenti") + "\nIzin OS: " + (hasAccess() ? "diberikan" : "belum diberikan")
            + "\nAntrean: " + store.count(false) + " · tertahan: " + store.count(true) + "\n" + store.prefs.getString("status", "Belum dikonfigurasi."));
    }
    private TextView text(LinearLayout layout, String value, int size) {
        TextView view = new TextView(this); view.setText(value); view.setTextSize(size); view.setTextColor(Color.rgb(23,44,50));
        view.setPadding(0, 10, 0, 10); layout.addView(view); return view;
    }
    private EditText field(LinearLayout layout, String label, String value, boolean password) {
        TextView caption = text(layout, label, 14);
        EditText input = new EditText(this); input.setSingleLine(true); input.setText(value); input.setTextSize(16);
        input.setInputType(password ? InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_PASSWORD
            : InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS);
        input.setImportantForAutofill(View.IMPORTANT_FOR_AUTOFILL_NO_EXCLUDE_DESCENDANTS);
        input.setId(View.generateViewId()); caption.setLabelFor(input.getId()); layout.addView(input); return input;
    }
    private void button(LinearLayout layout, String label, Runnable action) {
        Button button = new Button(this); button.setText(label); button.setAllCaps(false);
        button.setOnClickListener(view -> action.run()); layout.addView(button);
    }
    private void show(String message) { new AlertDialog.Builder(this).setMessage(message).setPositiveButton("OK", null).show(); }
    @Override protected void onResume() { super.onResume(); if (store != null) refresh(); }
    @Override protected void onDestroy() { if (store != null) store.close(); super.onDestroy(); }
}
