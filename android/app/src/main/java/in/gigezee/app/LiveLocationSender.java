package in.gigezee.app;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.net.URLEncoder;
import java.nio.charset.StandardCharsets;

/**
 * Writes one place in the Firebase Realtime Database over its web address,
 * so sharing doesn't depend on the app's screen (a WebView), which Android
 * slows down once it is out of sight. The database rules apply as usual.
 */
final class LiveLocationSender {

    enum Result {
        OK,
        /** The sign-in token is over an hour old: ask the app for a new one. */
        TOKEN_EXPIRED,
        /** The rules refuse it: this is no longer the partner's job. */
        DENIED,
        /** No internet, or Firebase had a problem: the next position may get through. */
        FAILED
    }

    private static final int TIMEOUT_MS = 10_000;

    private LiveLocationSender() {}

    static Result put(String url, String token, String json) {
        return send("PUT", url, token, json);
    }

    static Result delete(String url, String token) {
        return send("DELETE", url, token, null);
    }

    private static Result send(String method, String url, String token, String json) {
        HttpURLConnection connection = null;

        try {
            connection = (HttpURLConnection) new URL(
                url + "?print=silent&auth=" + URLEncoder.encode(token, "UTF-8")
            ).openConnection();
            connection.setRequestMethod(method);
            connection.setConnectTimeout(TIMEOUT_MS);
            connection.setReadTimeout(TIMEOUT_MS);

            if (json != null) {
                byte[] body = json.getBytes(StandardCharsets.UTF_8);
                connection.setDoOutput(true);
                connection.setRequestProperty("Content-Type", "application/json");
                // Not in streaming mode: that turns a 401 into an exception, and the
                // reason for the refusal is needed below
                connection.getOutputStream().write(body);
            }

            int status = connection.getResponseCode();
            if (status >= 200 && status < 300) return Result.OK;
            if (status != 401 && status != 403) return Result.FAILED;

            // Firebase answers 401 for both; only the text tells them apart
            return read(connection.getErrorStream()).contains("Permission denied")
                ? Result.DENIED
                : Result.TOKEN_EXPIRED;
        } catch (IOException e) {
            return Result.FAILED;
        } finally {
            if (connection != null) connection.disconnect();
        }
    }

    private static String read(InputStream stream) throws IOException {
        if (stream == null) return "";

        ByteArrayOutputStream text = new ByteArrayOutputStream();
        byte[] buffer = new byte[1024];
        for (int n; (n = stream.read(buffer)) > 0; ) text.write(buffer, 0, n);
        return text.toString("UTF-8");
    }
}
