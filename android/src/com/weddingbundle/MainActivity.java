package com.weddingbundle;

import android.app.Activity;
import android.content.ActivityNotFoundException;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.ApplicationInfo;
import android.graphics.Color;
import android.net.Uri;
import android.net.http.SslError;
import android.os.Build;
import android.os.Bundle;
import android.os.Message;
import android.text.InputType;
import android.view.View;
import android.view.inputmethod.EditorInfo;
import android.view.inputmethod.InputMethodManager;
import android.webkit.SslErrorHandler;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.TextView;

/**
 * Shows the Vihara pages from the server. The family and admin apps are
 * this same code with a different start page, name and icon.
 *
 * No JavaScript bridge is added: the pages can do nothing here that they could
 * not do in a browser.
 */
public class MainActivity extends Activity {

    private static final String CHANGE_SERVER = "com.weddingbundle.CHANGE_SERVER";

    private WebView web;
    private LinearLayout setup;
    private EditText address;
    private TextView problem;
    private String server;
    private boolean failed;

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        if ((getApplicationInfo().flags & ApplicationInfo.FLAG_DEBUGGABLE) != 0) {
            WebView.setWebContentsDebuggingEnabled(true); // test builds only
        }
        FrameLayout root = new FrameLayout(this);
        web = buildWebView();
        setup = buildSetup();
        root.addView(web);
        root.addView(setup);
        setContentView(root);

        // A saved address was typed here by the owner; never take one from another app.
        server = ServerAddress.clean(preferences().getString("address",
                getString(R.string.default_server)));
        if (server == null || CHANGE_SERVER.equals(getIntent().getAction())) {
            showSetup(null);
        } else {
            open();
        }
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        if (CHANGE_SERVER.equals(intent.getAction())) {
            showSetup(null);
        }
    }

    @Override
    public void onBackPressed() {
        if (setup.getVisibility() != View.VISIBLE && web.canGoBack()) {
            web.goBack();
        } else {
            super.onBackPressed();
        }
    }

    @Override
    protected void onDestroy() {
        web.destroy();
        super.onDestroy();
    }

    private SharedPreferences preferences() {
        return getSharedPreferences("server", MODE_PRIVATE);
    }

    private void open() {
        failed = false;
        ((InputMethodManager) getSystemService(INPUT_METHOD_SERVICE))
                .hideSoftInputFromWindow(address.getWindowToken(), 0);
        setup.setVisibility(View.GONE);
        web.setVisibility(View.VISIBLE);
        web.loadUrl(server + getString(R.string.start_path));
    }

    private void showSetup(String message) {
        web.setVisibility(View.GONE);
        setup.setVisibility(View.VISIBLE);
        if (server != null) {
            address.setText(server);
        }
        problem.setText(message == null ? "" : message);
        problem.setVisibility(message == null ? View.GONE : View.VISIBLE);
    }

    private void connect() {
        String typed = ServerAddress.clean(address.getText().toString());
        if (typed == null) {
            problem.setText(R.string.bad_address);
            problem.setVisibility(View.VISIBLE);
            return;
        }
        server = typed;
        preferences().edit().putString("address", server).apply();
        web.clearHistory();
        open();
    }

    private void fail(int message) {
        failed = true;
        showSetup(getString(message));
    }

    private void openOutside(Uri link) {
        String scheme = link.getScheme() == null ? "" : link.getScheme();
        String action;
        if (scheme.equals("tel")) {
            action = Intent.ACTION_DIAL; // shows the number; the person presses call
        } else if (scheme.equals("https") || scheme.equals("http") || scheme.equals("mailto")) {
            action = Intent.ACTION_VIEW;
        } else {
            return;
        }
        try {
            startActivity(new Intent(action, link));
        } catch (ActivityNotFoundException ignored) {
            // nothing on this phone can open it
        }
    }

    private WebView buildWebView() {
        WebView view = new WebView(this);
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            // otherwise a keyboard's Enter key leaves the whole page shaded grey
            view.setDefaultFocusHighlightEnabled(false);
        }
        WebSettings settings = view.getSettings();
        settings.setJavaScriptEnabled(true);
        settings.setDomStorageEnabled(true);
        settings.setAllowFileAccess(false);
        settings.setAllowContentAccess(false);
        settings.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);
        settings.setSupportMultipleWindows(true); // so "open in a new tab" links go outside

        view.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView v, WebResourceRequest request) {
                if (ServerAddress.sameServer(server, request.getUrl().toString())) {
                    return false;
                }
                openOutside(request.getUrl());
                return true;
            }

            @Override
            public void onReceivedError(WebView v, WebResourceRequest request,
                                        WebResourceError error) {
                if (request.isForMainFrame()) {
                    fail(R.string.unreachable);
                }
            }

            @Override
            public void onReceivedHttpError(WebView v, WebResourceRequest request,
                                            WebResourceResponse response) {
                if (request.isForMainFrame()) {
                    fail(R.string.refused);
                }
            }

            @Override
            public void onReceivedSslError(WebView v, SslErrorHandler handler, SslError error) {
                handler.cancel(); // never continue past a bad certificate
                fail(R.string.bad_certificate);
            }

            @Override
            public void onPageFinished(WebView v, String url) {
                if (failed) {
                    web.setVisibility(View.GONE);
                }
            }
        });

        view.setWebChromeClient(new WebChromeClient() { // also shows "are you sure?" boxes
            @Override
            public boolean onCreateWindow(WebView v, boolean dialog, boolean userGesture,
                                          Message result) {
                if (!userGesture) {
                    return false;
                }
                final WebView passer = new WebView(MainActivity.this);
                passer.setWebViewClient(new WebViewClient() {
                    @Override
                    public boolean shouldOverrideUrlLoading(WebView w, WebResourceRequest request) {
                        openOutside(request.getUrl());
                        passer.destroy();
                        return true;
                    }
                });
                ((WebView.WebViewTransport) result.obj).setWebView(passer);
                result.sendToTarget();
                return true;
            }
        });
        return view;
    }

    private LinearLayout buildSetup() {
        int space = Math.round(16 * getResources().getDisplayMetrics().density);
        LinearLayout box = new LinearLayout(this);
        box.setOrientation(LinearLayout.VERTICAL);
        box.setPadding(space, space * 2, space, space);
        box.setBackgroundColor(Color.rgb(250, 247, 249));

        TextView title = new TextView(this);
        title.setText(R.string.app_name);
        title.setTextSize(26);
        title.setTextColor(Color.rgb(36, 26, 34));
        box.addView(title);

        TextView help = new TextView(this);
        help.setText(R.string.help);
        help.setTextSize(16);
        help.setPadding(0, space, 0, space);
        box.addView(help);

        address = new EditText(this);
        address.setHint(R.string.hint);
        address.setSingleLine(true);
        address.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_URI);
        address.setImeOptions(EditorInfo.IME_ACTION_GO);
        address.setOnEditorActionListener((v, action, event) -> {
            connect();
            return true;
        });
        box.addView(address);

        problem = new TextView(this);
        problem.setTextColor(Color.rgb(179, 38, 30));
        problem.setTextSize(15);
        problem.setPadding(0, space / 2, 0, space / 2);
        box.addView(problem);

        Button go = new Button(this);
        go.setText(R.string.connect);
        go.setOnClickListener(v -> connect());
        box.addView(go);
        return box;
    }
}
