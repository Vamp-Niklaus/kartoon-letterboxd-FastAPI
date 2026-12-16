package app.soul.lbsearch;

import android.app.Activity;
import android.app.Dialog;
import android.graphics.Color;
import android.os.Handler;
import android.os.Looper;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.webkit.CookieManager;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.TextView;

import com.getcapacitor.JSObject;
import com.getcapacitor.Plugin;
import com.getcapacitor.PluginCall;
import com.getcapacitor.PluginMethod;
import com.getcapacitor.annotation.CapacitorPlugin;

import org.json.JSONObject;

/**
 * Fetches Letterboxd pages using a hidden Chromium WebView first so TLS, cookies,
 * and client-side AJAX (like /search/lists/<q>/) behave identically to a browser.
 * Only reveals a fullscreen verification dialog if Cloudflare/bot protection triggers.
 */
@CapacitorPlugin(name = "LbChallenge")
public class LbChallengePlugin extends Plugin {
    private static final String LB_ORIGIN = "https://letterboxd.com";
    private static final long POLL_INTERVAL_MS = 450L;
    private static final long MAX_HIDDEN_WAIT_MS = 18000L;
    private static final long CHALLENGE_REVEAL_DELAY_MS = 900L;

    private final Handler handler = new Handler(Looper.getMainLooper());
    private FrameLayout hiddenHost;
    private Dialog dialog;
    private WebView webView;
    private Runnable poller;
    private boolean finished = false;
    private boolean overlayShown = false;
    private boolean hydratingStarted = false;
    private long startedAtMs = 0L;
    private long firstChallengeSeenAtMs = 0L;
    private long settledCandidateAtMs = 0L;

    @PluginMethod
    public void fetchPage(PluginCall call) {
        runPageLoader(call, false);
    }

    @PluginMethod
    public void solve(PluginCall call) {
        runPageLoader(call, true);
    }

    private void runPageLoader(PluginCall call, boolean forceVisible) {
        String url = call.getString("url");
        if (url == null || url.isEmpty()) {
            call.reject("url is required");
            return;
        }
        String waitMode = call.getString("mode", "search");
        Activity activity = getActivity();
        if (activity == null) {
            call.reject("Activity unavailable");
            return;
        }

        activity.runOnUiThread(() -> {
            cleanupViews();
            finished = false;
            overlayShown = false;
            hydratingStarted = false;
            startedAtMs = System.currentTimeMillis();
            firstChallengeSeenAtMs = 0L;
            settledCandidateAtMs = 0L;

            webView = new WebView(activity);
            WebSettings settings = webView.getSettings();
            settings.setJavaScriptEnabled(true);
            settings.setDomStorageEnabled(true);
            settings.setDatabaseEnabled(true);
            settings.setUseWideViewPort(true);
            settings.setLoadWithOverviewMode(true);

            CookieManager cm = CookieManager.getInstance();
            cm.setAcceptCookie(true);
            cm.setAcceptThirdPartyCookies(webView, true);

            webView.setWebViewClient(new WebViewClient() {
                @Override
                public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                    return false;
                }
            });

            if (forceVisible) {
                showChallengeOverlay(call);
            } else {
                attachHiddenWebView(activity);
            }

            webView.loadUrl(url);
            startPolling(call, waitMode);
        });
    }

    private void attachHiddenWebView(Activity activity) {
        ViewGroup content = activity.findViewById(android.R.id.content);
        if (content == null) return;
        hiddenHost = new FrameLayout(activity);
        // Keep inside viewport bounds behind Capacitor's opaque main WebView so Chromium
        // IntersectionObserver & LazyPoster hydrate normally while staying completely hidden.
        hiddenHost.setAlpha(0.005f);
        hiddenHost.setClickable(false);
        hiddenHost.setFocusable(false);
        hiddenHost.setEnabled(false);
        hiddenHost.setImportantForAccessibility(View.IMPORTANT_FOR_ACCESSIBILITY_NO_HIDE_DESCENDANTS);
        hiddenHost.addView(webView, new FrameLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT,
            ViewGroup.LayoutParams.MATCH_PARENT
        ));
        content.addView(hiddenHost, 0, new FrameLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT,
            ViewGroup.LayoutParams.MATCH_PARENT
        ));
    }

    private void detachHiddenWebView() {
        if (hiddenHost != null) {
            if (webView != null && webView.getParent() == hiddenHost) {
                hiddenHost.removeView(webView);
            }
            if (hiddenHost.getParent() instanceof ViewGroup) {
                ((ViewGroup) hiddenHost.getParent()).removeView(hiddenHost);
            }
            hiddenHost = null;
        }
    }

    private void showChallengeOverlay(PluginCall call) {
        Activity activity = getActivity();
        if (activity == null || overlayShown || finished || webView == null) return;
        overlayShown = true;
        detachHiddenWebView();

        LinearLayout container = new LinearLayout(activity);
        container.setOrientation(LinearLayout.VERTICAL);
        container.setBackgroundColor(Color.parseColor("#0A0D12"));

        LinearLayout bar = new LinearLayout(activity);
        bar.setOrientation(LinearLayout.HORIZONTAL);
        bar.setGravity(Gravity.CENTER_VERTICAL);
        bar.setBackgroundColor(Color.parseColor("#111620"));
        int padH = dp(14);
        int padV = dp(10);
        bar.setPadding(padH, padV, padH, padV);

        TextView label = new TextView(activity);
        label.setText("Complete Letterboxd check to continue");
        label.setTextColor(Color.parseColor("#F1F5F9"));
        label.setTextSize(14f);
        LinearLayout.LayoutParams labelLp = new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1f);
        bar.addView(label, labelLp);

        Button close = new Button(activity);
        close.setText("Close");
        close.setTextColor(Color.parseColor("#F1F5F9"));
        close.setBackgroundColor(Color.parseColor("#1E293B"));
        close.setOnClickListener(v -> finish(call, false, null, null, null, "Cancelled by user"));
        bar.addView(close);

        container.addView(bar, new LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT,
            ViewGroup.LayoutParams.WRAP_CONTENT
        ));
        container.addView(webView, new LinearLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT,
            0,
            1f
        ));

        dialog = new Dialog(activity, android.R.style.Theme_Black_NoTitleBar_Fullscreen);
        dialog.setContentView(container);
        dialog.setOnDismissListener(d -> {
            if (!finished) {
                finish(call, false, null, null, null, "Challenge window closed");
            }
        });
        dialog.show();
    }

    private int dp(int value) {
        return Math.round(value * getContext().getResources().getDisplayMetrics().density);
    }

    private void startPolling(PluginCall call, String waitMode) {
        final String inspectScript =
            "(function(){" +
            "  var t = document.title || '';" +
            "  var b = document.body ? document.body.innerText : '';" +
            "  var cf = (t.indexOf('Just a moment') !== -1) ||" +
            "           (b.indexOf('Verify you are human') !== -1) ||" +
            "           (b.indexOf('Checking your browser') !== -1) ||" +
            "           !!document.querySelector('#challenge-form, #challenge-stage, .cf-turnstile, iframe[src*=\"challenges.cloudflare.com\"]');" +
            "  var anchors = document.querySelectorAll('a[href*=\"/list/\"]');" +
            "  var links = 0;" +
            "  for (var i = 0; i < anchors.length; i++) {" +
            "    var a = anchors[i];" +
            "    if (a.closest('header, nav, footer, .site-header, .site-footer')) continue;" +
            "    var href = a.getAttribute('href') || '';" +
            "    if (/^\\/?[^\\/]+\\/list\\/[^\\/]+/i.test(href) || /^https?:\\/\\/[^\\/]*letterboxd\\.com\\/[^\\/]+\\/list\\/[^\\/]+/i.test(href)) {" +
            "      links++;" +
            "    }" +
            "  }" +
            "  var filmNodes = document.querySelectorAll('ul.poster-list > li, ul.film-list > li, div.poster-grid li, [data-film-slug], #content a[href*=\"/film/\"]').length;" +
            "  var filmPageReady = !!document.querySelector('h1.headline-1, a[href*=\"themoviedb.org/movie/\"], #film-page-wrapper');" +
            "  var noRes = /there were no|no results|no matches|no lists found|couldn.t find any|nothing found|0 results/i.test(b);" +
            "  var spin = !!document.querySelector('.ajax-loading, .loading-indicator, .spinner, .-loading, .load-more-loading');" +
            "  return JSON.stringify({ title: t, cf: cf, links: links, films: filmNodes, filmPage: filmPageReady, noRes: noRes, spin: spin, ready: document.readyState });" +
            "})()";

        poller = new Runnable() {
            @Override
            public void run() {
                if (finished || webView == null) return;

                webView.evaluateJavascript(inspectScript, rawState -> {
                    if (finished || webView == null) return;
                    long now = System.currentTimeMillis();
                    boolean isCf = false;
                    int listLinks = 0;
                    int filmCount = 0;
                    boolean filmPage = false;
                    boolean noRes = false;
                    boolean spin = false;
                    String title = "";
                    String ready = "";

                    try {
                        String jsonStr = decodeJsString(rawState);
                        if (jsonStr != null && jsonStr.startsWith("{")) {
                            JSONObject st = new JSONObject(jsonStr);
                            title = st.optString("title", "");
                            isCf = st.optBoolean("cf", false);
                            listLinks = st.optInt("links", 0);
                            filmCount = st.optInt("films", 0);
                            filmPage = st.optBoolean("filmPage", false);
                            noRes = st.optBoolean("noRes", false);
                            spin = st.optBoolean("spin", false);
                            ready = st.optString("ready", "");
                        }
                    } catch (Exception ignored) {
                    }

                    if (isCf) {
                        settledCandidateAtMs = 0L;
                        if (firstChallengeSeenAtMs == 0L) {
                            firstChallengeSeenAtMs = now;
                        }
                        if (!overlayShown && (now - firstChallengeSeenAtMs) >= CHALLENGE_REVEAL_DELAY_MS) {
                            showChallengeOverlay(call);
                        }
                        handler.postDelayed(poller, POLL_INTERVAL_MS);
                        return;
                    }

                    firstChallengeSeenAtMs = 0L;
                    boolean searchDone;
                    if ("search".equals(waitMode)) {
                        searchDone = (listLinks > 0 || (noRes && "complete".equals(ready) && !spin));
                    } else if ("list".equals(waitMode)) {
                        searchDone = ("complete".equals(ready) && (filmCount > 0 || noRes || title.toLowerCase().contains("letterboxd")));
                    } else if ("film".equals(waitMode)) {
                        searchDone = ("complete".equals(ready) && filmPage);
                    } else {
                        searchDone = ("complete".equals(ready) && title.toLowerCase().contains("letterboxd"));
                    }

                    if (searchDone && !spin) {
                        if ("search".equals(waitMode) || "list".equals(waitMode)) {
                            if (!hydratingStarted) {
                                hydratingStarted = true;
                                startPosterHydration();
                                handler.postDelayed(poller, 350L);
                                return;
                            }
                            webView.evaluateJavascript("Boolean(window.__lbHydratedReady)", doneVal -> {
                                if (finished || webView == null) return;
                                if ("true".equals(doneVal) || (now - startedAtMs) >= MAX_HIDDEN_WAIT_MS) {
                                    captureHtmlAndFinish(call);
                                } else {
                                    handler.postDelayed(poller, 250L);
                                }
                            });
                            return;
                        }

                        if (settledCandidateAtMs == 0L) {
                            settledCandidateAtMs = now;
                            handler.postDelayed(poller, 300L);
                            return;
                        }
                        captureHtmlAndFinish(call);
                        return;
                    }

                    if (!overlayShown && (now - startedAtMs) >= MAX_HIDDEN_WAIT_MS) {
                        captureHtmlAndFinish(call);
                        return;
                    }

                    handler.postDelayed(poller, POLL_INTERVAL_MS);
                });
            }
        };
        handler.postDelayed(poller, POLL_INTERVAL_MS);
    }

    /**
     * Resolves Letterboxd LazyPoster placeholders (/film/<slug>/poster/std/70/?k=...)
     * directly inside the authenticated WebView before reading outerHTML.
     */
    private void startPosterHydration() {
        if (webView == null) return;
        final String hydrateScript =
            "(async function(){" +
            "  try {" +
            "    var nodes = Array.from(document.querySelectorAll('div.react-component[data-component-class=\"LazyPoster\"]'));" +
            "    var tasks = [];" +
            "    for (var i = 0; i < nodes.length; i++) {" +
            "      var node = nodes[i];" +
            "      var img = node.querySelector('img');" +
            "      var curSrc = img ? (img.getAttribute('src') || '') : '';" +
            "      if (curSrc.indexOf('ltrbxd.com/resized') !== -1) continue;" +
            "      var slug = node.getAttribute('data-item-slug') || '';" +
            "      var rawMeta = node.getAttribute('data-resolvable-poster-path') || '';" +
            "      if (!slug || !rawMeta) continue;" +
            "      var k = '';" +
            "      try { k = JSON.parse(rawMeta).cacheBustingKey || ''; } catch(e){}" +
            "      if (!k) continue;" +
            "      tasks.push({ img: img, url: 'https://letterboxd.com/film/' + encodeURIComponent(slug) + '/poster/std/70/?k=' + encodeURIComponent(k) });" +
            "    }" +
            "    var idx = 0;" +
            "    async function worker() {" +
            "      while (idx < tasks.length) {" +
            "        var t = tasks[idx++];" +
            "        try {" +
            "          var r = await fetch(t.url, { credentials: 'include' });" +
            "          if (r.ok) {" +
            "            var d = await r.json();" +
            "            var best = d.url2x || d.url || '';" +
            "            if (best && t.img) {" +
            "              t.img.setAttribute('src', best);" +
            "              if (d.url2x) t.img.setAttribute('srcset', d.url2x + ' 2x');" +
            "            }" +
            "          }" +
            "        } catch(e){}" +
            "      }" +
            "    }" +
            "    var workers = [];" +
            "    var concurrency = Math.min(16, tasks.length);" +
            "    for (var w = 0; w < concurrency; w++) workers.push(worker());" +
            "    await Promise.race([Promise.all(workers), new Promise(function(ok){ setTimeout(ok, 4500); })]);" +
            "  } catch(e){}" +
            "  window.__lbHydratedReady = true;" +
            "})();";
        webView.evaluateJavascript(hydrateScript, null);
    }

    private void captureHtmlAndFinish(PluginCall call) {
        if (finished || webView == null) return;
        webView.evaluateJavascript("document.documentElement.outerHTML", rawHtml -> {
            if (finished || webView == null) return;
            String html = "";
            try {
                html = decodeJsString(rawHtml);
            } catch (Exception ignored) {
            }
            CookieManager cm = CookieManager.getInstance();
            String cookie = cm.getCookie(LB_ORIGIN);
            cm.flush();
            String ua = webView.getSettings().getUserAgentString();
            finish(call, true, html, cookie, ua, null);
        });
    }

    private static String decodeJsString(String raw) throws Exception {
        if (raw == null || "null".equals(raw)) return "";
        return new JSONObject("{\"v\":" + raw + "}").optString("v", "");
    }

    private void finish(PluginCall call, boolean ok, String html, String cookie, String ua, String errMsg) {
        if (finished) return;
        finished = true;
        handler.removeCallbacksAndMessages(null);
        Activity activity = getActivity();
        if (activity != null) {
            activity.runOnUiThread(this::cleanupViews);
        }

        if (ok) {
            JSObject out = new JSObject();
            out.put("html", html == null ? "" : html);
            out.put("cookie", cookie == null ? "" : cookie);
            out.put("userAgent", ua == null ? "" : ua);
            call.resolve(out);
        } else {
            call.reject(errMsg == null ? "Challenge was not completed" : errMsg);
        }
    }

    private void cleanupViews() {
        detachHiddenWebView();
        if (dialog != null) {
            try {
                if (dialog.isShowing()) dialog.dismiss();
            } catch (Exception ignored) {}
            dialog = null;
        }
        if (webView != null) {
            try {
                webView.stopLoading();
                webView.destroy();
            } catch (Exception ignored) {}
            webView = null;
        }
    }
}
