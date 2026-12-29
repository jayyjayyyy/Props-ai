package com.jayy.propsai;

import android.app.Activity;
import android.app.AlertDialog;
import android.app.DownloadManager;
import android.content.ClipData;
import android.content.ClipboardManager;
import android.content.Intent;
import android.content.SharedPreferences;
import android.graphics.Bitmap;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Environment;
import android.text.InputType;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.view.WindowInsets;
import android.webkit.CookieManager;
import android.webkit.JavascriptInterface;
import android.webkit.URLUtil;
import android.webkit.ValueCallback;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.ProgressBar;
import android.widget.Toast;

/** Better Bets AI: opens the Streamlit app full-screen. */
public class MainActivity extends Activity {
    private static final String PREFS = "props_ai";
    private static final String KEY_URL = "url";
    private static final String KEY_SNAPSHOT = "board_snapshot";
    private static final String KEY_SNAPSHOT_AT = "board_snapshot_at";
    private static final String DEFAULT_URL = "https://props-ai-justin.streamlit.app";
    // The passcode is entered on the page. It is not compiled into the app and it is not put in the URL.

    private static final int PICK_FILE = 41;
    private ValueCallback<Uri[]> fileCallback;  // the page's upload button waiting for a file
    private WebView web;
    private ProgressBar bar;
    private String appUrl;

    @Override
    protected void onCreate(Bundle saved) {
        super.onCreate(saved);

        FrameLayout root = new FrameLayout(this);
        // Android 15 (targetSdk 35) draws every app edge to edge, under the
        // status and navigation bars, and a WebView page cannot see their
        // size: the app's bottom tab bar sat under the phone's navigation bar.
        // Pad the content by the system bars (and the keyboard when it is
        // open), and paint the padding the app's background color.
        root.setBackgroundColor(0xFF0B0D11);
        root.setOnApplyWindowInsetsListener((v, insets) -> {
            int left, top, right, bottom;
            if (Build.VERSION.SDK_INT >= 30) {
                android.graphics.Insets bars = insets.getInsets(
                        WindowInsets.Type.systemBars() | WindowInsets.Type.displayCutout());
                android.graphics.Insets ime = insets.getInsets(WindowInsets.Type.ime());
                left = bars.left;
                top = bars.top;
                right = bars.right;
                bottom = Math.max(bars.bottom, ime.bottom);
            } else {
                left = insets.getSystemWindowInsetLeft();
                top = insets.getSystemWindowInsetTop();
                right = insets.getSystemWindowInsetRight();
                bottom = insets.getSystemWindowInsetBottom();
            }
            v.setPadding(left, top, right, bottom);
            return insets;
        });
        web = new WebView(this);
        root.addView(web, new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));
        bar = new ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal);
        bar.setMax(100);
        root.addView(bar, new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, 8, Gravity.TOP));
        setContentView(root);

        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);          // Streamlit is a JS app
        s.setDomStorageEnabled(true);
        s.setDatabaseEnabled(true);
        s.setLoadWithOverviewMode(true);
        s.setUseWideViewPort(true);
        s.setCacheMode(WebSettings.LOAD_DEFAULT);
        CookieManager.getInstance().setAcceptCookie(true);
        CookieManager.getInstance().setAcceptThirdPartyCookies(web, true);

        web.setWebChromeClient(new WebChromeClient() {
            @Override public void onProgressChanged(WebView v, int p) {
                bar.setProgress(p);
                bar.setVisibility(p >= 100 ? View.GONE : View.VISIBLE);
            }

            // Upload buttons (slip screenshots): open the phone's photo / file picker.
            @Override public boolean onShowFileChooser(WebView v, ValueCallback<Uri[]> cb,
                                                       FileChooserParams params) {
                if (fileCallback != null) fileCallback.onReceiveValue(null);
                fileCallback = cb;
                Intent pick = new Intent(Intent.ACTION_GET_CONTENT);
                pick.addCategory(Intent.CATEGORY_OPENABLE);
                pick.setType("image/*");
                pick.putExtra(Intent.EXTRA_ALLOW_MULTIPLE,
                        params.getMode() == FileChooserParams.MODE_OPEN_MULTIPLE);
                try {
                    startActivityForResult(Intent.createChooser(pick, "Choose a slip screenshot"), PICK_FILE);
                } catch (Exception e) {
                    fileCallback = null;
                    Toast.makeText(MainActivity.this, "No photo picker found", Toast.LENGTH_LONG).show();
                    return false;
                }
                return true;
            }
        });
        web.setWebViewClient(new WebViewClient() {
            @Override public boolean shouldOverrideUrlLoading(WebView v, WebResourceRequest req) {
                Uri u = req.getUrl();
                String host = u.getHost() == null ? "" : u.getHost();
                // Keep the app and Streamlit's own sign-in pages inside; open news links etc. in the browser
                // Match a domain boundary, not just a suffix: "notstreamlit.app"
                // and "fakegithub.com" are external sites, not trusted app/auth hosts.
                boolean trustedHost = host.equals(Uri.parse(appUrl).getHost())
                        || host.equals("streamlit.app") || host.endsWith(".streamlit.app")
                        || host.equals("streamlit.io") || host.endsWith(".streamlit.io")
                        || host.equals("github.com") || host.endsWith(".github.com");
                if ("https".equalsIgnoreCase(u.getScheme()) && trustedHost) {
                    return false;
                }
                if ("betterbets".equalsIgnoreCase(u.getScheme()) && "retry".equalsIgnoreCase(u.getHost())) {
                    web.loadUrl(appUrl);
                    return true;
                }
                startActivity(new Intent(Intent.ACTION_VIEW, u));
                return true;
            }
            @Override public void onPageStarted(WebView v, String url, Bitmap icon) {
                bar.setVisibility(View.VISIBLE);
            }
            @Override public void onPageFinished(WebView v, String url) {
                v.evaluateJavascript(
                    "(function(){try{var t=(document.body&&document.body.innerText)||'';"
                        + "if(window.BBA&&t)BBA.saveSnapshot(JSON.stringify({saved_at:new Date().toISOString(),text:t.slice(0,24000)}));"
                        + "}catch(e){}})();",
                    null);
            }
            @Override public void onReceivedError(WebView v, WebResourceRequest req, WebResourceError err) {
                if (req.isForMainFrame()) showOfflineBoard("Couldn't load the app. Check your connection.");
            }
        });

        // Share cards and other downloads: save to the phone's Downloads folder.
        web.setDownloadListener((url, userAgent, disposition, mime, length) -> {
            try {
                String name = URLUtil.guessFileName(url, disposition, mime);
                DownloadManager.Request req = new DownloadManager.Request(Uri.parse(url));
                req.setMimeType(mime);
                String cookie = CookieManager.getInstance().getCookie(url);
                if (cookie != null) req.addRequestHeader("Cookie", cookie);
                req.addRequestHeader("User-Agent", userAgent);
                req.setTitle(name);
                req.setNotificationVisibility(DownloadManager.Request.VISIBILITY_VISIBLE_NOTIFY_COMPLETED);
                req.setDestinationInExternalPublicDir(Environment.DIRECTORY_DOWNLOADS, name);
                ((DownloadManager) getSystemService(DOWNLOAD_SERVICE)).enqueue(req);
                Toast.makeText(this, "Saved to Downloads: " + name, Toast.LENGTH_LONG).show();
            } catch (Exception e) {
                startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse(url)));
            }
        });

        web.addJavascriptInterface(new Bridge(), "BBA");

        appUrl = prefs().getString(KEY_URL, DEFAULT_URL);
        if (appUrl.isEmpty()) appUrl = DEFAULT_URL;
        if (saved != null) web.restoreState(saved); else web.loadUrl(appUrl);
    }

    /** Called from the page: window.BBA.underdog(text) copies the picks and opens the Underdog app. */
    private class Bridge {
        @JavascriptInterface
        public void underdog(String text) {
            runOnUiThread(() -> {
                ClipboardManager cm = (ClipboardManager) getSystemService(CLIPBOARD_SERVICE);
                if (cm != null) cm.setPrimaryClip(ClipData.newPlainText("Underdog picks", text));
                Intent open = getPackageManager().getLaunchIntentForPackage("com.underdogsports.fantasy");
                if (open == null) open = new Intent(Intent.ACTION_VIEW, Uri.parse("https://underdogfantasy.com"));
                Toast.makeText(MainActivity.this, "Picks copied. Opening Underdog…", Toast.LENGTH_LONG).show();
                try {
                    startActivity(open);
                } catch (Exception e) {
                    Toast.makeText(MainActivity.this, "Couldn't open Underdog", Toast.LENGTH_LONG).show();
                }
            });
        }

        /** Persist a read-only board snapshot for offline viewing. */
        @JavascriptInterface
        public void saveSnapshot(String json) {
            if (json == null || json.isEmpty()) return;
            String clipped = json.length() > 48000 ? json.substring(0, 48000) : json;
            prefs().edit()
                    .putString(KEY_SNAPSHOT, clipped)
                    .putLong(KEY_SNAPSHOT_AT, System.currentTimeMillis())
                    .apply();
        }

        /** Copy the Kalshi contract and open the Kalshi app or market URL. Underdog is unchanged. */
        @JavascriptInterface
        public void kalshi(String text, String url) {
            runOnUiThread(() -> {
                ClipboardManager cm = (ClipboardManager) getSystemService(CLIPBOARD_SERVICE);
                if (cm != null) cm.setPrimaryClip(ClipData.newPlainText("Kalshi contract", text == null ? "" : text));
                String target = (url == null || url.isEmpty()) ? "https://kalshi.com/markets" : url;
                Intent open = getPackageManager().getLaunchIntentForPackage("com.kalshi.mobile");
                if (open == null) open = getPackageManager().getLaunchIntentForPackage("com.kalshi.app");
                if (open == null) open = new Intent(Intent.ACTION_VIEW, Uri.parse(target));
                Toast.makeText(MainActivity.this, "Contract copied. Opening Kalshi…", Toast.LENGTH_LONG).show();
                try {
                    startActivity(open);
                } catch (Exception e) {
                    try {
                        startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse("https://kalshi.com/markets")));
                    } catch (Exception ignored) {
                        Toast.makeText(MainActivity.this, "Couldn't open Kalshi", Toast.LENGTH_LONG).show();
                    }
                }
            });
        }
    }

    private SharedPreferences prefs() { return getSharedPreferences(PREFS, MODE_PRIVATE); }

    private void askForUrl() {
        EditText input = new EditText(this);
        input.setInputType(InputType.TYPE_TEXT_VARIATION_URI);
        input.setHint("https://your-app.streamlit.app");
        input.setText(appUrl.isEmpty() ? "https://" : appUrl);
        input.setSelection(input.getText().length());
        new AlertDialog.Builder(this)
                .setTitle("Better Bets AI link")
                .setMessage("Paste a Streamlit app link.")
                .setView(input)
                .setCancelable(true)
                .setPositiveButton("Open", (d, w) -> {
                    String u = input.getText().toString().trim();
                    if (!u.startsWith("http")) u = "https://" + u;
                    appUrl = u;
                    prefs().edit().putString(KEY_URL, u).apply();
                    web.loadUrl(u);
                })
                .show();
    }

    private static String esc(String s) {
        if (s == null) return "";
        return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;");
    }

    private String snapshotText() {
        String raw = prefs().getString(KEY_SNAPSHOT, "");
        if (raw == null || raw.isEmpty()) return "";
        try {
            org.json.JSONObject obj = new org.json.JSONObject(raw);
            String text = obj.optString("text", "");
            if (!text.isEmpty()) return text;
        } catch (Exception ignored) {
        }
        return raw;
    }

    private void showOfflineBoard(String message) {
        String snap = snapshotText();
        if (snap == null || snap.trim().isEmpty()) {
            showMenu(message);
            return;
        }
        long at = prefs().getLong(KEY_SNAPSHOT_AT, 0L);
        String when = at > 0
                ? android.text.format.DateFormat.getTimeFormat(this).format(new java.util.Date(at))
                : "";
        String banner = when.isEmpty()
                ? "Offline — showing saved board"
                : "Offline — showing saved board from " + when;
        String html = "<!DOCTYPE html><html><head><meta charset='utf-8'>"
                + "<meta name='viewport' content='width=device-width, initial-scale=1'>"
                + "<style>body{margin:0;background:#070B14;color:#F4F8FF;font:15px/1.4 sans-serif;padding:16px;}"
                + ".banner{background:#3a2a10;color:#FFB830;border:1px solid #FFB830;border-radius:12px;padding:10px;margin-bottom:12px;}"
                + "pre{white-space:pre-wrap;word-break:break-word;background:#0C1425;border-radius:12px;padding:12px;}"
                + "a.retry{display:inline-block;margin-top:12px;background:#10E8A0;color:#031A12;text-decoration:none;"
                + "font-weight:700;border-radius:12px;padding:10px 14px;}</style></head><body>"
                + "<div class='banner'>" + esc(banner) + "</div>"
                + "<p>" + esc(message == null ? "" : message) + "</p>"
                + "<pre>" + esc(snap) + "</pre>"
                + "<a class='retry' href='betterbets://retry'>Retry</a>"
                + "</body></html>";
        web.loadDataWithBaseURL(appUrl, html, "text/html", "utf-8", null);
    }

    private void showMenu(String message) {
        new AlertDialog.Builder(this)
                .setTitle("Better Bets AI")
                .setMessage(message)
                .setItems(new CharSequence[]{"Reload", "Change app link", "Reset to default link", "Exit"}, (d, which) -> {
                    if (which == 0) web.loadUrl(appUrl);
                    else if (which == 1) askForUrl();
                    else if (which == 2) {
                        appUrl = DEFAULT_URL;
                        prefs().edit().putString(KEY_URL, DEFAULT_URL).apply();
                        web.loadUrl(appUrl);
                    }
                    else finish();
                })
                .show();
    }

    @Override
    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        super.onActivityResult(requestCode, resultCode, data);
        if (requestCode != PICK_FILE || fileCallback == null) return;
        Uri[] picked = null;
        if (resultCode == RESULT_OK && data != null) {
            if (data.getClipData() != null) {
                int n = data.getClipData().getItemCount();
                picked = new Uri[n];
                for (int i = 0; i < n; i++) picked[i] = data.getClipData().getItemAt(i).getUri();
            } else if (data.getData() != null) {
                picked = new Uri[]{data.getData()};
            }
        }
        fileCallback.onReceiveValue(picked);  // null = cancelled, so the button works again next tap
        fileCallback = null;
    }

    @Override
    public void onBackPressed() {
        if (web.canGoBack()) web.goBack();
        else showMenu(null);
    }

    @Override protected void onPause() {
        super.onPause();
        CookieManager.getInstance().flush();  // keep the "stay signed in" cookie if Android closes the app
    }

    @Override protected void onSaveInstanceState(Bundle out) {
        super.onSaveInstanceState(out);
        web.saveState(out);
    }
}
