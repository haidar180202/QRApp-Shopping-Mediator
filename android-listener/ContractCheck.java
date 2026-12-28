package app.qris.listener;

import java.time.Instant;

public final class ContractCheck {
    public static void main(String[] args) throws Exception {
        String id = "8d31dfd8-fb48-489c-9056-2d4b3ba0b10f";
        String body = Contract.payload(id, "id.dana", Instant.parse("2026-12-28T10:00:00Z").toEpochMilli(), "TES", "Bukan pembayaran");
        assert body.equals("{\"event_id\":\"" + id + "\",\"package_name\":\"id.dana\",\"posted_at\":\"2026-12-28T10:00:00Z\",\"title\":\"TES\",\"text\":\"Bukan pembayaran\"}");
        String signature = Contract.signature("test-only-secret-not-a-real-credential", "1798452000", "3e81e7cc-9070-4b94-9af3-0878a317292d", body);
        assert signature.equals("sha256=54231a8158e9c959810384c2a91d363327840c2575532b0442262289bdc44992");
        assert !signature.equals(Contract.signature("test-only-secret-not-a-real-credential", "1798452000", "3e81e7cc-9070-4b94-9af3-0878a317292e", body));
        assert Contract.allowed("id.dana", "id.dana", false, "TES", "Notifikasi uji");
        assert !Contract.allowed("id.dana", "other.app", false, "TES", "Notifikasi uji");
        assert !Contract.allowed("id.dana", "id.dana", true, "TES", "Notifikasi uji");
        for (String text : new String[]{"OTP 000000", "PIN pribadi", "Kode verifikasi", "bad\u0000text", "\ud800", "x".repeat(2049)})
            assert !Contract.allowed("id.dana", "id.dana", false, "TES", text);
        assert Contract.allowed("id.dana", "id.dana", false, "TES", "emoji \ud83d\ude00");
        assert Contract.origin("https://example.invalid:8443/").equals("https://example.invalid:8443");
        for (String url : new String[]{"http://example.invalid", "https://user:pass@example.invalid", "https://example.invalid/path", "https://example.invalid?a=b", "https://example.invalid:0"}) {
            boolean rejected = false;
            try { Contract.origin(url); } catch (IllegalArgumentException error) { rejected = true; }
            assert rejected;
        }
        assert Contract.retryable(503) && Contract.retryable(429) && !Contract.retryable(401) && !Contract.retryable(422);
        assert Contract.delay(2) > Contract.delay(1) && Contract.delay(10) <= 3600000;
        assert Contract.quote("\"\\\n").equals("\"\\\"\\\\\\u000a\"");
        System.out.println("Contract checks passed: payload, independent Python HMAC vector, filter, URL and retry rules.");
    }
}
