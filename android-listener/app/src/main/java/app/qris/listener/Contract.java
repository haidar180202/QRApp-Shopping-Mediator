package app.qris.listener;

import java.net.URI;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.time.Instant;
import java.util.UUID;
import java.util.regex.Pattern;
import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;

final class Contract {
    static final String PATH = "/api/v1/ingest/notifications";
    static final int MAX_ATTEMPTS = 6;
    private static final Pattern SENSITIVE = Pattern.compile(
        "\\b(?:otp|pin|password|passcode|kata\\s+sandi|kode\\s+(?:verifikasi|keamanan)|verification\\s+code)\\b",
        Pattern.CASE_INSENSITIVE);

    static String origin(String value) {
        try {
            URI uri = new URI(value.trim());
            if (!"https".equals(uri.getScheme()) || uri.getHost() == null || uri.getUserInfo() != null
                || uri.getQuery() != null || uri.getFragment() != null
                || !(uri.getPath().isEmpty() || "/".equals(uri.getPath()))
                || uri.getPort() == 0 || uri.getPort() > 65535 || uri.getPort() < -1)
                throw new IllegalArgumentException();
            return "https://" + uri.getRawAuthority();
        } catch (Exception error) {
            throw new IllegalArgumentException("Gunakan URL HTTPS tanpa path, akun, atau query.");
        }
    }

    static void validate(String endpoint, String device, String pkg, String secret) {
        origin(endpoint);
        if (!device.matches("[a-zA-Z0-9_-]{1,64}"))
            throw new IllegalArgumentException("Device ID: 1–64 huruf, angka, - atau _.");
        if (!pkg.matches("[a-zA-Z][a-zA-Z0-9_]*(?:\\.[a-zA-Z0-9_]+)+") || pkg.length() > 128)
            throw new IllegalArgumentException("Isi package merchant yang sudah diperiksa.");
        if (secret.length() < 32 || secret.length() > 512 || !secret.matches("[\\x21-\\x7e]+"))
            throw new IllegalArgumentException("Secret perangkat: 32–512 karakter ASCII tanpa spasi.");
    }

    static boolean allowed(String selected, String source, boolean summary, String title, String text) {
        if (!selected.equals(source) || summary || title.length() > 256 || text.length() > 2048
            || (title.trim().isEmpty() && text.trim().isEmpty()) || SENSITIVE.matcher(title + " " + text).find())
            return false;
        String content = title + text;
        for (int i = 0; i < content.length(); i++) {
            char c = content.charAt(i);
            if (c < 32 && c != '\n' && c != '\r' && c != '\t') return false;
            if (Character.isHighSurrogate(c)) {
                if (++i >= content.length() || !Character.isLowSurrogate(content.charAt(i))) return false;
            } else if (Character.isLowSurrogate(c)) return false;
        }
        return true;
    }

    static String payload(String id, String pkg, long posted, String title, String text) {
        return "{\"event_id\":" + quote(id) + ",\"package_name\":" + quote(pkg)
            + ",\"posted_at\":" + quote(Instant.ofEpochMilli(posted).toString())
            + ",\"title\":" + quote(title) + ",\"text\":" + quote(text) + "}";
    }

    static String quote(String text) {
        StringBuilder result = new StringBuilder("\"");
        for (char c : text.toCharArray()) {
            if (c == '"' || c == '\\') result.append('\\').append(c);
            else if (c < 32) result.append(String.format(java.util.Locale.ROOT, "\\u%04x", (int)c));
            else result.append(c);
        }
        return result.append('"').toString();
    }

    static String signature(String secret, String timestamp, String nonce, String body) throws Exception {
        Mac mac = Mac.getInstance("HmacSHA256");
        mac.init(new SecretKeySpec(secret.getBytes(StandardCharsets.UTF_8), "HmacSHA256"));
        return "sha256=" + hex(mac.doFinal((timestamp + "." + nonce + "." + body).getBytes(StandardCharsets.UTF_8)));
    }

    static String digest(String text) {
        try { return hex(MessageDigest.getInstance("SHA-256").digest(text.getBytes(StandardCharsets.UTF_8))); }
        catch (Exception error) { throw new IllegalStateException("SHA-256 tidak tersedia."); }
    }

    static String hex(byte[] bytes) {
        StringBuilder value = new StringBuilder();
        for (byte b : bytes) value.append(String.format(java.util.Locale.ROOT, "%02x", b & 255));
        return value.toString();
    }

    static boolean retryable(int status) { return status == 408 || status == 429 || status >= 500; }
    static long delay(int attempts) { return Math.min(3600000L, 30000L << Math.min(attempts, 7)); }
    private Contract() {}
}
