package app.soul.lbsearch;

import android.app.Dialog;
import android.graphics.Color;
import android.os.Handler;
import android.os.Looper;
import android.view.Gravity;
import android.view.ViewGroup;
import android.webkit.CookieManager;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.FrameLayout;

import com.getcapacitor.JSObject;
import com.getcapacitor.Plugin;
import com.getcapacitor.PluginCall;
import com.getcapacitor.PluginMethod;
import com.getcapacitor.annotation.CapacitorPlugin;

@CapacitorPlugin(name = "LbChallenge")
public class LbChallengePlugin extends Plugin {
    private static final String LB_ORIGIN = "https://letterboxd.com";
    private final Handler handler = new Handler(Looper.getMainLooper());
    private Dialog dialog;
    private WebView webView;
    private Runnable poller;
    private boolean finished = false;

    @PluginMethod
    public void solve(PluginCall call) {
        String url = call.getString("url");
        if (url == null || url.isEmpty()) {
            call.reject("url is required");
            return;
        }
        finished = false;

        getActivity().runOnUiThread(() -> {
            webView = new WebView(getContext());
            WebSettings settings = webView.getSettings();
            settings.setJavaScriptEnabled(true);
            settings.setDomStorageEnabled(true);
            CookieManager.getInstance().setAcceptCookie(true);
            CookieManager.getInstance().setAcceptThirdPartyCookies(webView, true);
            webView.setWebViewClient(new WebViewClient());

            Button close = new Button(getContext());
            close.setText("Close");
            close.setOnClickListener(v -> finish(call, false, null, null));

            FrameLayout root = new FrameLayout(getContext());
            root.setBackgroundColor(Color.WHITE);
            root.addView(webView, new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));
            root.addView(close, new FrameLayout.LayoutParams(
                ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT,
                Gravity.TOP | Gravity.END));

            dialog = new Dialog(getActivity(), android.R.style.Theme_Black_NoTitleBar_Fullscreen);
            dialog.setContentView(root);
            dialog.setOnDismissListener(d -> finish(call, false, null, null));
            dialog.show();

            webView.loadUrl(url);
            startPolling(call);
        });
    }

    private void startPolling(PluginCall call) {
        poller = new Runnable() {
            @Override
            public void run() {
                if (finished || webView == null) return;
                webView.evaluateJavascript(
                    "(function(){return document.title + ' ' + (document.body ? document.body.innerText.slice(0, 400) : '');})()",
                    value -> {
                        if (finished) return;
                        String text = value == null ? "" : value;
                        boolean stillChallenge = text.contains("Just a moment") || text.contains("Verify you are human");
                        if (!stillChallenge && text.contains("Letterboxd")) {
                            String cookie = CookieManager.getInstance().getCookie(LB_ORIGIN);
                            CookieManager.getInstance().flush();
                            String ua = webView.getSettings().getUserAgentString();
                            finish(call, true, cookie, ua);
                        } else {
                            handler.postDelayed(poller, 1500);
                        }
                    });
            }
        };
        handler.postDelayed(poller, 1500);
    }

    private void finish(PluginCall call, boolean ok, String cookie, String ua) {
        if (finished) return;
        finished = true;
        handler.removeCallbacksAndMessages(null);
        getActivity().runOnUiThread(() -> {
            if (dialog != null && dialog.isShowing()) dialog.dismiss();
            dialog = null;
            if (webView != null) {
                webView.stopLoading();
                webView.destroy();
                webView = null;
            }
        });
        if (ok) {
            JSObject out = new JSObject();
            out.put("cookie", cookie == null ? "" : cookie);
            out.put("userAgent", ua == null ? "" : ua);
            call.resolve(out);
        } else {
            call.reject("Challenge was not completed");
        }
    }
}
