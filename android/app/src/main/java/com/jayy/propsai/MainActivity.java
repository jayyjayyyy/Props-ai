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
import android.os.Bundle;
import android.os.Environment;
import android.text.InputType;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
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
    private static final String DEFAULT_URL = "https://props-ai-justin.streamlit.app";
    /** Unlocks the app's passcode screen automatically. The repo is private; keep it that way. */
    private static final String PIN = "glass-dime-puck-6056";

    private static final int PICK_FILE = 41;
    private ValueCallback<Uri[]> fileCallback;  // the page's upload button waiting for a file
    private WebView web;
    private ProgressBar bar;
    private String appUrl;

    @Override
    protected void onCreate(Bundle saved) {
        super.onCreate(saved);

        FrameLayout root = new FrameLayout(this);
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
                if (host.equals(Uri.parse(appUrl).getHost()) || host.endsWith("streamlit.app")
                        || host.endsWith("streamlit.io") || host.endsWith("github.com")) {
                    return false;
                }
                startActivity(new Intent(Intent.ACTION_VIEW, u));
                return true;
            }
            @Override public void onPageStarted(WebView v, String url, Bitmap icon) {
                bar.setVisibility(View.VISIBLE);
            }
            @Override public void onReceivedError(WebView v, WebResourceRequest req, WebResourceError err) {
                if (req.isForMainFrame()) showMenu("Couldn't load the app. Check your connection.");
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
        if (saved != null) web.restoreState(saved); else web.loadUrl(withPin(appUrl));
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
    }

    /** Add the passcode to Streamlit links so the app opens straight in. */
    private static String withPin(String url) {
        Uri u = Uri.parse(url);
        String host = u.getHost() == null ? "" : u.getHost();
        if (!host.endsWith("streamlit.app") || u.getQueryParameter("pin") != null) return url;
        return u.buildUpon().appendQueryParameter("pin", PIN).build().toString();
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
                    web.loadUrl(withPin(u));
                })
                .show();
    }

    private void showMenu(String message) {
        new AlertDialog.Builder(this)
                .setTitle("Better Bets AI")
                .setMessage(message)
                .setItems(new CharSequence[]{"Reload", "Change app link", "Reset to default link", "Exit"}, (d, which) -> {
                    if (which == 0) web.loadUrl(withPin(appUrl));
                    else if (which == 1) askForUrl();
                    else if (which == 2) {
                        appUrl = DEFAULT_URL;
                        prefs().edit().putString(KEY_URL, DEFAULT_URL).apply();
                        web.loadUrl(withPin(appUrl));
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

    @Override protected void onSaveInstanceState(Bundle out) {
        super.onSaveInstanceState(out);
        web.saveState(out);
    }
}
