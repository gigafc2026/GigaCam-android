package id.gigacam.slave;

import android.Manifest;
import android.annotation.SuppressLint;
import android.app.Activity;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.content.res.ColorStateList;
import android.graphics.Typeface;
import android.net.Uri;
import android.net.http.SslError;
import android.os.Bundle;
import android.text.InputType;
import android.view.View;
import android.view.ViewGroup;
import android.view.WindowManager;
import android.view.inputmethod.EditorInfo;
import android.webkit.PermissionRequest;
import android.webkit.SslErrorHandler;
import android.webkit.WebChromeClient;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import android.widget.Toast;

import org.json.JSONArray;
import org.json.JSONObject;

import java.net.DatagramPacket;
import java.net.DatagramSocket;
import java.net.InetAddress;
import java.net.SocketTimeoutException;
import java.util.LinkedHashMap;
import java.util.Map;

/**
 * Halaman kamera HP untuk GigaCam, dibungkus sebagai aplikasi Android.
 *
 * Isi layar setelah tersambung adalah halaman yang sama yang disajikan master
 * (slave/ di PC), jadi perilakunya identik dengan versi browser: PIN, pilih
 * kamera depan/belakang, resolusi, kualitas, fps, dan statistik. Yang berbeda
 * hanya pembungkusnya: aplikasi ini menyimpan alamat PC, meminta izin kamera
 * secara native, dan menerima sertifikat HTTPS buatan master.
 */
public class MainActivity extends Activity {

    private static final String PREFS = "gigacam";
    private static final String KEY_ADDRESS = "master_address";
    private static final int REQ_PERMISSIONS = 11;
    /** Port UDP penemuan otomatis di master (master/DISCOVERY_PORT). */
    private static final int DISCOVERY_PORT = 47777;

    private static final int BG = 0xFF0B0F14;
    private static final int PANEL = 0xFF121821;
    private static final int ACCENT = 0xFF4EA1FF;
    private static final int TEXT = 0xFFE6EDF5;
    private static final int MUTED = 0xFF93A1B1;
    private static final int HINT = 0xFF5C6B7C;

    private FrameLayout rootView;
    private ScrollView setupView;
    private WebView webView;
    private EditText addressField;
    private Button scanButton;
    private TextView scanStatus;
    private LinearLayout foundList;

    /** Host yang alamatnya diketik pengguna; hanya host ini yang boleh memakai sertifikat self-signed. */
    private String trustedHost = "";
    private PermissionRequest pendingPermission;

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        getWindow().setStatusBarColor(BG);
        getWindow().setNavigationBarColor(BG);

        rootView = new FrameLayout(this);
        rootView.setBackgroundColor(BG);
        setContentView(rootView);

        setupView = buildSetupView();
        rootView.addView(setupView, fullScreen());

        String saved = prefs().getString(KEY_ADDRESS, "");
        if (saved.isEmpty()) {
            addressField.requestFocus();
            // Sekalian cari PC di Wi-Fi ini supaya alamat tidak perlu diketik.
            startDiscovery();
        } else {
            addressField.setText(saved);
            connectToMaster(saved);
        }
    }

    // ------------------------------------------------------------------- UI

    private ScrollView buildSetupView() {
        ScrollView scroll = new ScrollView(this);
        scroll.setBackgroundColor(BG);
        scroll.setFillViewport(true);

        LinearLayout column = new LinearLayout(this);
        column.setOrientation(LinearLayout.VERTICAL);
        column.setPadding(dp(24), dp(44), dp(24), dp(24));
        scroll.addView(
                column,
                new FrameLayout.LayoutParams(
                        ViewGroup.LayoutParams.MATCH_PARENT,
                        ViewGroup.LayoutParams.WRAP_CONTENT));

        column.addView(text("GigaCam", 28, TEXT, Typeface.BOLD));

        TextView subtitle = text(
                "Aplikasi kamera HP untuk master di PC. Keduanya harus tersambung ke Wi-Fi yang sama.",
                14, MUTED, Typeface.NORMAL);
        subtitle.setPadding(0, dp(8), 0, dp(28));
        column.addView(subtitle);

        column.addView(text("ALAMAT PC", 12, MUTED, Typeface.BOLD));

        addressField = new EditText(this);
        addressField.setHint("192.168.100.111:8443");
        addressField.setHintTextColor(HINT);
        addressField.setTextColor(TEXT);
        addressField.setTextSize(17);
        addressField.setSingleLine(true);
        addressField.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_URI);
        addressField.setImeOptions(EditorInfo.IME_ACTION_GO);
        addressField.setBackgroundColor(PANEL);
        addressField.setPadding(dp(14), dp(12), dp(14), dp(12));
        LinearLayout.LayoutParams fieldParams = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
        fieldParams.topMargin = dp(8);
        column.addView(addressField, fieldParams);

        Button connect = new Button(this);
        connect.setText("Sambungkan");
        connect.setAllCaps(false);
        connect.setTextSize(16);
        connect.setTextColor(0xFF06121F);
        connect.setBackgroundTintList(ColorStateList.valueOf(ACCENT));
        LinearLayout.LayoutParams buttonParams = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, dp(52));
        buttonParams.topMargin = dp(16);
        column.addView(connect, buttonParams);
        connect.setOnClickListener(v -> connectToMaster(addressField.getText().toString()));

        addressField.setOnEditorActionListener((v, actionId, event) -> {
            if (actionId == EditorInfo.IME_ACTION_GO || actionId == EditorInfo.IME_ACTION_DONE) {
                connectToMaster(addressField.getText().toString());
                return true;
            }
            return false;
        });

        TextView findLabel = text("ATAU CARI DI WI-FI", 12, MUTED, Typeface.BOLD);
        findLabel.setPadding(0, dp(26), 0, 0);
        column.addView(findLabel);

        scanButton = new Button(this);
        scanButton.setText("Cari PC otomatis");
        scanButton.setAllCaps(false);
        scanButton.setTextSize(15);
        LinearLayout.LayoutParams scanParams = new LinearLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, dp(46));
        scanParams.topMargin = dp(8);
        column.addView(scanButton, scanParams);
        scanButton.setOnClickListener(v -> startDiscovery());

        scanStatus = text("", 12, MUTED, Typeface.NORMAL);
        scanStatus.setLineSpacing(dp(3), 1f);
        scanStatus.setPadding(0, dp(10), 0, 0);
        column.addView(scanStatus);

        foundList = new LinearLayout(this);
        foundList.setOrientation(LinearLayout.VERTICAL);
        column.addView(foundList);

        TextView steps = text(
                "1. Jalankan GigaCam di PC (boleh lewat exe).\n"
                        + "2. Lihat alamat di jendela master, contoh 192.168.100.111:8443, lalu isi di atas.\n"
                        + "3. Di halaman HP, masukkan PIN 6 digit dan tekan Sambungkan.\n"
                        + "4. Tekan Mulai kirim, atur kamera depan/belakang sesuai kebutuhan.",
                13, MUTED, Typeface.NORMAL);
        steps.setLineSpacing(dp(4), 1f);
        steps.setPadding(0, dp(26), 0, 0);
        column.addView(steps);

        TextView note = text(
                "Sertifikat HTTPS master dibuat sendiri oleh aplikasi di PC. GigaCam hanya "
                        + "menerima sertifikat itu untuk alamat yang Anda masukkan, bukan untuk situs lain.",
                13, MUTED, Typeface.NORMAL);
        note.setPadding(0, dp(18), 0, 0);
        column.addView(note);

        return scroll;
    }

    private TextView text(String value, int sp, int color, int style) {
        TextView view = new TextView(this);
        view.setText(value);
        view.setTextSize(sp);
        view.setTextColor(color);
        view.setTypeface(Typeface.create("sans-serif", style));
        return view;
    }

    private static FrameLayout.LayoutParams fullScreen() {
        return new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT);
    }

    private int dp(int value) {
        return Math.round(getResources().getDisplayMetrics().density * value);
    }

    // --------------------------------------------------------------- sambung

    private void connectToMaster(String raw) {
        String address = raw == null ? "" : raw.trim();
        if (address.isEmpty()) {
            toast("Masukkan alamat PC lebih dulu");
            return;
        }
        if (!address.contains("://")) {
            address = "https://" + address;
        }
        while (address.endsWith("/")) {
            address = address.substring(0, address.length() - 1);
        }
        Uri uri = Uri.parse(address + "/");
        String host = uri.getHost();
        if (host == null || host.isEmpty()) {
            toast("Alamat tidak valid: " + raw);
            return;
        }
        if (uri.getPort() == -1) {
            // Master menyajikan HTTPS di port 8443. Tanpa port, WebView akan
            // menembak port 443 yang tidak didengarkan siapa pun, sehingga
            // halaman gagal dimuat walau server di PC sedang jalan.
            address = address + ":8443";
        }

        trustedHost = host;
        prefs().edit().putString(KEY_ADDRESS, raw.trim()).apply();
        addressField.setText(raw.trim());

        ensureWebView();
        setupView.setVisibility(View.GONE);
        webView.setVisibility(View.VISIBLE);
        webView.loadUrl(address + "/");
        requestPermissionsIfNeeded();
    }

    @SuppressLint("SetJavaScriptEnabled")
    private void ensureWebView() {
        if (webView != null) {
            return;
        }

        WebView view = new WebView(this);
        WebSettings settings = view.getSettings();
        settings.setJavaScriptEnabled(true);
        // localStorage menyimpan token pairing dan nama HP.
        settings.setDomStorageEnabled(true);
        // Streaming harus mulai sendiri setelah pairing, tanpa ketukan tambahan.
        settings.setMediaPlaybackRequiresUserGesture(false);
        settings.setAllowFileAccess(false);
        settings.setAllowContentAccess(false);
        settings.setSupportZoom(false);
        settings.setBuiltInZoomControls(false);
        settings.setMixedContentMode(WebSettings.MIXED_CONTENT_COMPATIBILITY_MODE);
        settings.setUserAgentString(settings.getUserAgentString() + " GigaCam/1.0");

        view.setBackgroundColor(BG);
        view.setOverScrollMode(View.OVER_SCROLL_NEVER);

        view.setWebViewClient(new WebViewClient() {
            @Override
            public void onReceivedSslError(WebView browser, SslErrorHandler handler, SslError error) {
                String host = error.getUrl() == null ? "" : Uri.parse(error.getUrl()).getHost();
                if (host != null && host.equalsIgnoreCase(trustedHost)) {
                    // Sertifikat self-signed milik master di PC ini.
                    handler.proceed();
                } else {
                    handler.cancel();
                    toast("Sertifikat " + host + " tidak dipercaya");
                }
            }

            @Override
            public void onReceivedError(WebView browser, int code, String description, String url) {
                if (trustedHost.isEmpty()) {
                    return;
                }
                toast("Gagal memuat " + url + ". Cek GigaCam di PC masih jalan, "
                        + "alamat/port 8443 benar, dan firewall PC mengizinkan.");
            }
        });

        view.setWebChromeClient(new WebChromeClient() {
            @Override
            public void onPermissionRequest(final PermissionRequest request) {
                runOnUiThread(() -> {
                    if (hasCapturePermissions()) {
                        request.grant(request.getResources());
                    } else {
                        pendingPermission = request;
                        requestPermissionsIfNeeded();
                    }
                });
            }
        });

        webView = view;
        webView.setVisibility(View.GONE);
        rootView.addView(webView, fullScreen());
    }

    // ------------------------------------------------------------- penemuan

    /**
     * Siarkan pertanyaan UDP ke jaringan lokal; master menjawab dengan alamatnya.
     * Berjalan di thread sendiri (jaringan tidak boleh di thread UI) dan hasilnya
     * ditampilkan sebagai tombol yang langsung menyambung saat diketuk.
     */
    private void startDiscovery() {
        if (scanButton == null) {
            return;
        }
        scanButton.setEnabled(false);
        scanStatus.setText("Mencari GigaCam di Wi-Fi ini…");
        foundList.removeAllViews();

        new Thread(() -> {
            final LinkedHashMap<String, String> found = new LinkedHashMap<>();
            DatagramSocket socket = null;
            try {
                socket = new DatagramSocket();
                socket.setBroadcast(true);
                socket.setSoTimeout(300);
                byte[] request = "{\"type\":\"discover\",\"app\":\"gigacam\"}"
                        .getBytes("UTF-8");
                DatagramPacket packet = new DatagramPacket(
                        request, request.length,
                        InetAddress.getByName("255.255.255.255"), DISCOVERY_PORT);
                // Beberapa titik akses membuang paket pertama; kirim beberapa kali.
                for (int attempt = 0; attempt < 3; attempt++) {
                    socket.send(packet);
                }

                long deadline = System.currentTimeMillis() + 3000;
                byte[] buffer = new byte[2048];
                while (System.currentTimeMillis() < deadline) {
                    DatagramPacket reply = new DatagramPacket(buffer, buffer.length);
                    try {
                        socket.receive(reply);
                    } catch (SocketTimeoutException timeout) {
                        continue;
                    }
                    String text = new String(reply.getData(), 0, reply.getLength(), "UTF-8");
                    JSONObject info = new JSONObject(text);
                    if (!"gigacam-server".equals(info.optString("type"))) {
                        continue;
                    }
                    String url = info.optString("url");
                    if (url.isEmpty()) {
                        continue;
                    }
                    String label = info.optString("app", "GigaCam") + " "
                            + info.optString("version") + " · "
                            + info.optString("hostname", info.optString("ip"));
                    found.put(url, label);
                    JSONArray alternates = info.optJSONArray("alternates");
                    for (int i = 0; alternates != null && i < alternates.length(); i++) {
                        String alternate = alternates.optString(i);
                        if (!alternate.isEmpty()) {
                            found.put(alternate, label + " (alamat lain)");
                        }
                    }
                }
            } catch (Exception ignored) {
                // Jaringan/firewall menolak: pesan di bawah yang menjelaskan.
            } finally {
                if (socket != null) {
                    socket.close();
                }
            }

            final LinkedHashMap<String, String> results = found;
            runOnUiThread(() -> showDiscovered(results));
        }, "gigacam-discovery").start();
    }

    private void showDiscovered(LinkedHashMap<String, String> results) {
        scanButton.setEnabled(true);
        foundList.removeAllViews();
        if (results.isEmpty()) {
            scanStatus.setText(
                    "Tidak ada PC yang menjawab. Pastikan HP dan PC di Wi-Fi yang sama, "
                            + "GigaCam di PC sedang berjalan, dan firewall PC mengizinkan UDP "
                            + DISCOVERY_PORT + ". Sebagai gantinya, isi alamat PC secara manual di atas.");
            return;
        }
        scanStatus.setText(results.size() + " PC ditemukan — ketuk untuk menyambung:");
        for (Map.Entry<String, String> entry : results.entrySet()) {
            final String url = entry.getKey();
            Button item = new Button(this);
            item.setText(entry.getValue() + "\n" + url);
            item.setAllCaps(false);
            item.setTextSize(13);
            LinearLayout.LayoutParams params = new LinearLayout.LayoutParams(
                    ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT);
            params.topMargin = dp(8);
            item.setOnClickListener(v -> connectToMaster(url));
            foundList.addView(item, params);
        }
    }

    // ---------------------------------------------------------------- izin

    private boolean hasCapturePermissions() {
        return checkSelfPermission(Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED
                && checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED;
    }

    private void requestPermissionsIfNeeded() {
        if (hasCapturePermissions()) {
            if (pendingPermission != null) {
                pendingPermission.grant(pendingPermission.getResources());
                pendingPermission = null;
            }
            return;
        }
        requestPermissions(
                new String[]{Manifest.permission.CAMERA, Manifest.permission.RECORD_AUDIO},
                REQ_PERMISSIONS);
    }

    @Override
    public void onRequestPermissionsResult(int requestCode, String[] permissions, int[] results) {
        super.onRequestPermissionsResult(requestCode, permissions, results);
        if (requestCode != REQ_PERMISSIONS) {
            return;
        }
        if (pendingPermission != null) {
            if (hasCapturePermissions()) {
                pendingPermission.grant(pendingPermission.getResources());
            } else {
                pendingPermission.deny();
                toast("Izin kamera ditolak, streaming tidak bisa dimulai");
            }
            pendingPermission = null;
        } else if (!hasCapturePermissions()) {
            toast("Izin kamera/mikrofon ditolak. Aktifkan lewat Pengaturan aplikasi.");
        }
    }

    // ---------------------------------------------------------------- siklus

    @Override
    public void onBackPressed() {
        if (webView != null && webView.getVisibility() == View.VISIBLE) {
            webView.loadUrl("about:blank");
            webView.setVisibility(View.GONE);
            setupView.setVisibility(View.VISIBLE);
            return;
        }
        super.onBackPressed();
    }

    @Override
    protected void onDestroy() {
        if (webView != null) {
            webView.loadUrl("about:blank");
            webView.destroy();
            webView = null;
        }
        super.onDestroy();
    }

    private SharedPreferences prefs() {
        return getSharedPreferences(PREFS, MODE_PRIVATE);
    }

    private void toast(String message) {
        Toast.makeText(this, message, Toast.LENGTH_SHORT).show();
    }
}
