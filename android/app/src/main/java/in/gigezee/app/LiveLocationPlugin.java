package in.gigezee.app;

import android.Manifest;
import android.content.Context;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.location.LocationManager;
import android.os.Build;
import androidx.core.content.ContextCompat;
import androidx.core.location.LocationManagerCompat;
import com.getcapacitor.JSObject;
import com.getcapacitor.Plugin;
import com.getcapacitor.PluginCall;
import com.getcapacitor.PluginMethod;
import com.getcapacitor.annotation.CapacitorPlugin;
import com.getcapacitor.annotation.Permission;
import com.getcapacitor.annotation.PermissionCallback;
import java.lang.ref.WeakReference;
import java.util.ArrayList;
import java.util.List;

/** Lets the app's screens start and stop LiveLocationService; see src/lib/backgroundLocation.js. */
@CapacitorPlugin(
    name = "LiveLocation",
    permissions = {
        @Permission(
            alias = LiveLocationPlugin.LOCATION,
            strings = { Manifest.permission.ACCESS_COARSE_LOCATION, Manifest.permission.ACCESS_FINE_LOCATION }
        ),
        @Permission(alias = LiveLocationPlugin.NOTIFICATIONS, strings = { "android.permission.POST_NOTIFICATIONS" })
    }
)
public class LiveLocationPlugin extends Plugin {

    static final String LOCATION = "location";
    static final String NOTIFICATIONS = "notifications";

    private static WeakReference<LiveLocationPlugin> current = new WeakReference<>(null);

    /** Passes news from the service to the app's screens, if they are still there. */
    static void tell(String type, String reason) {
        LiveLocationPlugin plugin = current.get();
        if (plugin != null) plugin.notifyListeners(type, new JSObject().put("reason", reason));
    }

    @Override
    public void load() {
        current = new WeakReference<>(this);
    }

    @PluginMethod
    public void start(PluginCall call) {
        List<String> missing = new ArrayList<>();

        if (!allowed(Manifest.permission.ACCESS_COARSE_LOCATION)) missing.add(LOCATION);

        // Sharing works without it, but then the notification stays hidden
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU && !allowed(Manifest.permission.POST_NOTIFICATIONS)) {
            missing.add(NOTIFICATIONS);
        }

        if (missing.isEmpty()) {
            startSharing(call);
        } else {
            requestPermissionForAliases(missing.toArray(new String[0]), call, "afterPermissions");
        }
    }

    @PermissionCallback
    private void afterPermissions(PluginCall call) {
        startSharing(call);
    }

    private void startSharing(PluginCall call) {
        Context context = getContext();

        // An approximate position is enough to share
        if (!allowed(Manifest.permission.ACCESS_COARSE_LOCATION)) {
            call.reject("Location permission refused", "BLOCKED");
            return;
        }

        LocationManager locations = (LocationManager) context.getSystemService(Context.LOCATION_SERVICE);
        if (!LocationManagerCompat.isLocationEnabled(locations)) {
            call.reject("Location is switched off", "UNAVAILABLE");
            return;
        }

        Intent intent = new Intent(context, LiveLocationService.class);
        for (String key : new String[] {
            LiveLocationService.URL,
            LiveLocationService.TOKEN,
            LiveLocationService.TITLE,
            LiveLocationService.TEXT,
            LiveLocationService.STOP_LABEL
        }) {
            String value = call.getString(key);
            if (value == null) {
                call.reject("Missing " + key);
                return;
            }
            intent.putExtra(key, value);
        }

        getActivity().runOnUiThread(() -> {
            try {
                LiveLocationService.start(context, intent, call::resolve);
            } catch (IllegalStateException e) {
                call.reject("The app is not open", "UNAVAILABLE");
            }
        });
    }

    @PluginMethod
    public void setToken(PluginCall call) {
        String token = call.getString("token");
        getActivity().runOnUiThread(() -> {
            if (token != null) LiveLocationService.setToken(token);
            call.resolve();
        });
    }

    @PluginMethod
    public void stop(PluginCall call) {
        getActivity().runOnUiThread(() -> LiveLocationService.stop("app", call::resolve));
    }

    private boolean allowed(String permission) {
        return ContextCompat.checkSelfPermission(getContext(), permission) == PackageManager.PERMISSION_GRANTED;
    }
}
