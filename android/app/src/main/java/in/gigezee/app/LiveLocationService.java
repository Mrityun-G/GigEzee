package in.gigezee.app;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Context;
import android.content.Intent;
import android.content.pm.ServiceInfo;
import android.location.Location;
import android.location.LocationManager;
import android.os.Build;
import android.os.Handler;
import android.os.IBinder;
import android.os.Looper;
import android.os.PowerManager;
import android.os.SystemClock;
import androidx.annotation.NonNull;
import androidx.core.app.NotificationCompat;
import androidx.core.app.ServiceCompat;
import androidx.core.location.LocationListenerCompat;
import androidx.core.location.LocationManagerCompat;
import androidx.core.location.LocationRequestCompat;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicReference;
import org.json.JSONException;
import org.json.JSONObject;

/**
 * Sends the partner's position to the customer while the partner is on the
 * way, also with another app open or the phone locked. Android allows that
 * only for a "foreground service", which must show a notification.
 */
public class LiveLocationService extends Service {

    static final String ACTION_STOP = "in.gigezee.app.STOP_LIVE_LOCATION";
    static final String URL = "url";
    static final String TOKEN = "token";
    static final String TITLE = "title";
    static final String TEXT = "text";
    static final String STOP_LABEL = "stopLabel";

    private static final String CHANNEL = "live-location";
    private static final int NOTIFICATION_ID = 4101;
    private static final long INTERVAL_MS = 5_000;
    // A network position is far rougher, so it only fills in for missing GPS
    private static final long GPS_FRESH_MS = 20_000;
    // In case the app never gets to say that the partner has arrived
    static final long MAX_SHARING_MS = TimeUnit.HOURS.toMillis(3);
    private static final int MAX_REFUSALS = 3;

    // Only one runs at a time; used on the main thread
    private static LiveLocationService running;
    private static Runnable whenStarted;

    private final Handler main = new Handler(Looper.getMainLooper());
    // One thread, so the final delete can't overtake a position being sent
    private final ExecutorService network = Executors.newSingleThreadExecutor();
    private final AtomicReference<Location> latest = new AtomicReference<>();
    private final LocationListenerCompat listener = this::onLocation;

    private LocationManager locations;
    private PowerManager.WakeLock wakeLock;
    private volatile String url;
    private volatile String token;
    private long startedAt;
    private long lastGpsAt;
    private int refusals;

    /** {@code done} runs once sharing is under way, so a stop right after it isn't lost. */
    static void start(Context context, Intent intent, Runnable done) {
        whenStarted = done;
        // Not startForegroundService: that crashes the app if Android then
        // refuses the location type. This is only called with the app open.
        context.startService(intent);
    }

    static void setToken(String token) {
        if (running != null) running.token = token;
    }

    /** Stops sharing and removes the position; {@code done} runs after that. */
    static void stop(String reason, Runnable done) {
        if (running != null) {
            running.finish(reason, done);
        } else {
            done.run();
        }
    }

    @Override
    public void onCreate() {
        super.onCreate();
        locations = (LocationManager) getSystemService(Context.LOCATION_SERVICE);
        wakeLock = ((PowerManager) getSystemService(Context.POWER_SERVICE)).newWakeLock(
            PowerManager.PARTIAL_WAKE_LOCK,
            "gigezee:live-location"
        );
        wakeLock.setReferenceCounted(false);
    }

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        if (intent == null || ACTION_STOP.equals(intent.getAction())) {
            if (url != null) {
                finish("notification", null);
            } else {
                stopSelf();
            }
            return START_NOT_STICKY;
        }

        String previousUrl = url;
        String previousToken = token;
        url = intent.getStringExtra(URL);
        token = intent.getStringExtra(TOKEN);
        startedAt = SystemClock.elapsedRealtime();
        lastGpsAt = 0;
        refusals = 0;
        latest.set(null);
        running = this;

        if (previousUrl != null && !previousUrl.equals(url)) {
            network.execute(() -> LiveLocationSender.delete(previousUrl, previousToken));
        }

        try {
            ServiceCompat.startForeground(
                this,
                NOTIFICATION_ID,
                notification(intent),
                Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q
                    ? ServiceInfo.FOREGROUND_SERVICE_TYPE_LOCATION
                    : 0
            );
            listen();
        } catch (RuntimeException e) {
            // Android refuses when the permission is gone, or when the app
            // is no longer on screen by the time this runs
            finish("blocked", null);
        }

        if (whenStarted != null) whenStarted.run();
        whenStarted = null;

        // Not restarted by Android on its own: nobody would be there to stop it
        return START_NOT_STICKY;
    }

    private void listen() {
        locations.removeUpdates(listener);

        LocationRequestCompat request = new LocationRequestCompat.Builder(INTERVAL_MS)
            .setQuality(LocationRequestCompat.QUALITY_HIGH_ACCURACY)
            .build();

        boolean fused =
            Build.VERSION.SDK_INT >= Build.VERSION_CODES.S &&
            locations.hasProvider(LocationManager.FUSED_PROVIDER);
        String[] providers = fused
            ? new String[] { LocationManager.FUSED_PROVIDER }
            : new String[] { LocationManager.GPS_PROVIDER, LocationManager.NETWORK_PROVIDER };

        boolean listening = false;
        SecurityException refused = null;

        for (String provider : providers) {
            if (!LocationManagerCompat.hasProvider(locations, provider)) continue;

            try {
                LocationManagerCompat.requestLocationUpdates(
                    locations,
                    provider,
                    request,
                    listener,
                    Looper.getMainLooper()
                );
                listening = true;
            } catch (SecurityException e) {
                // GPS needs the precise permission on older phones
                refused = e;
            }
        }

        if (!listening) {
            throw refused != null ? refused : new IllegalStateException("No location provider");
        }
    }

    private void onLocation(@NonNull Location location) {
        if (url == null) return;

        long now = SystemClock.elapsedRealtime();

        if (now - startedAt > MAX_SHARING_MS) {
            finish("timeLimit", null);
            return;
        }

        if (LocationManager.GPS_PROVIDER.equals(location.getProvider())) {
            lastGpsAt = now;
        } else if (
            LocationManager.NETWORK_PROVIDER.equals(location.getProvider()) &&
            lastGpsAt > 0 &&
            now - lastGpsAt < GPS_FRESH_MS
        ) {
            return;
        }

        // Keeps a locked phone awake just long enough to send it
        wakeLock.acquire(30_000);

        // On a slow connection only the newest position is worth sending
        if (latest.getAndSet(location) == null) network.execute(this::sendLatest);
    }

    private void sendLatest() {
        Location location = latest.getAndSet(null);
        String target = url;
        if (location == null || target == null) return;

        LiveLocationSender.Result result = LiveLocationSender.put(target, token, toJson(location));

        main.post(() -> {
            if (latest.get() == null && wakeLock.isHeld()) wakeLock.release();
            // Stopped, or on to another job, while this was being sent
            if (!target.equals(url)) return;

            refusals = result == LiveLocationSender.Result.DENIED ? refusals + 1 : 0;

            if (refusals >= MAX_REFUSALS) {
                finish("denied", null);
            } else if (result == LiveLocationSender.Result.TOKEN_EXPIRED) {
                LiveLocationPlugin.tell("tokenExpired", null);
            }
        });
    }

    /** The same fields the website writes; the database rules allow no others. */
    static String toJson(Location location) {
        try {
            JSONObject json = new JSONObject()
                .put("lat", location.getLatitude())
                .put("lng", location.getLongitude())
                .put("updatedAt", System.currentTimeMillis());
            if (location.hasBearing()) json.put("heading", location.getBearing());
            if (location.hasSpeed()) json.put("speed", location.getSpeed());
            return json.toString();
        } catch (JSONException e) {
            throw new IllegalStateException(e);
        }
    }

    private void finish(String reason, Runnable done) {
        String target = url;
        String lastToken = token;

        url = null;
        latest.set(null);
        locations.removeUpdates(listener);

        network.execute(() -> {
            if (target != null) LiveLocationSender.delete(target, lastToken);

            main.post(() -> {
                // Unless sharing was started again in the meantime
                if (url == null) {
                    ServiceCompat.stopForeground(this, ServiceCompat.STOP_FOREGROUND_REMOVE);
                    stopSelf();
                }
                if (done != null) done.run();
            });
        });

        if (target != null) LiveLocationPlugin.tell("stopped", reason);
    }

    // The app was swiped away, so nothing is left to notice the arrival
    @Override
    public void onTaskRemoved(Intent rootIntent) {
        finish("closed", null);
    }

    @Override
    public void onDestroy() {
        if (running == this) running = null;
        url = null;
        locations.removeUpdates(listener);
        network.shutdown();
        if (wakeLock.isHeld()) wakeLock.release();
        super.onDestroy();
    }

    @Override
    public IBinder onBind(Intent intent) {
        return null;
    }

    private Notification notification(Intent intent) {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            NotificationChannel channel = new NotificationChannel(
                CHANNEL,
                intent.getStringExtra(TITLE),
                NotificationManager.IMPORTANCE_LOW
            );
            getSystemService(NotificationManager.class).createNotificationChannel(channel);
        }

        PendingIntent open = PendingIntent.getActivity(
            this,
            0,
            new Intent(this, MainActivity.class).addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP),
            PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT
        );
        PendingIntent stop = PendingIntent.getService(
            this,
            0,
            new Intent(this, LiveLocationService.class).setAction(ACTION_STOP),
            PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT
        );

        return new NotificationCompat.Builder(this, CHANNEL)
            .setSmallIcon(R.drawable.ic_live_location)
            .setContentTitle(intent.getStringExtra(TITLE))
            .setContentText(intent.getStringExtra(TEXT))
            .setContentIntent(open)
            .addAction(0, intent.getStringExtra(STOP_LABEL), stop)
            .setOngoing(true)
            .setCategory(NotificationCompat.CATEGORY_NAVIGATION)
            .setForegroundServiceBehavior(NotificationCompat.FOREGROUND_SERVICE_IMMEDIATE)
            .build();
    }
}
