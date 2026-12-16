const NATIVE_SESSION_KEY = 'lb_native_session';
const DEFAULT_UA =
  'Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36';

function getCap() {
  return typeof window !== 'undefined' ? window.Capacitor : null;
}

export function isNativeCapacitor() {
  return Boolean(getCap()?.isNativePlatform?.());
}

function getNativePlugins() {
  const cap = getCap();
  if (!cap) return { CapacitorHttp: null, LbChallenge: null };
  const CapacitorHttp = cap.Plugins?.CapacitorHttp || cap.CapacitorHttp || null;
  const LbChallenge =
    cap.Plugins?.LbChallenge || (typeof cap.registerPlugin === 'function' ? cap.registerPlugin('LbChallenge') : null);
  return { CapacitorHttp, LbChallenge };
}

function loadSession() {
  try {
    const raw = localStorage.getItem(NATIVE_SESSION_KEY);
    return raw ? JSON.parse(raw) : { cookie: '', userAgent: '' };
  } catch {
    return { cookie: '', userAgent: '' };
  }
}

function saveSession(session) {
  try {
    localStorage.setItem(NATIVE_SESSION_KEY, JSON.stringify(session));
  } catch {}
}

function headerValue(headers, name) {
  if (!headers) return '';
  const key = Object.keys(headers).find((k) => k.toLowerCase() === name.toLowerCase());
  return key ? String(headers[key]) : '';
}

function isChallenge(res) {
  if (headerValue(res.headers, 'cf-mitigated') === 'challenge') return true;
  const body = String(res.data || '');
  return (
    res.status === 403 &&
    (body.includes('Just a moment') || body.includes('cf-turnstile') || body.includes('Verify you are human'))
  );
}

async function requestOnce(CapacitorHttp, url, session) {
  return CapacitorHttp.get({
    url,
    responseType: 'text',
    headers: {
      'User-Agent': session.userAgent || DEFAULT_UA,
      Accept: 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
      'Accept-Language': 'en-US,en;q=0.9',
      ...(session.cookie ? { Cookie: session.cookie } : {}),
    },
  });
}

/**
 * Fetches rendered Letterboxd HTML silently on Android Capacitor via hidden WebView
 * (with automatic Turnstile overlay only if Cloudflare triggers a verification gate).
 */
export async function fetchLetterboxdHtmlNative(url, { mode = 'search' } = {}) {
  const { CapacitorHttp, LbChallenge } = getNativePlugins();

  if (LbChallenge && typeof LbChallenge.fetchPage === 'function') {
    const res = await LbChallenge.fetchPage({ url, mode });
    saveSession({
      cookie: res?.cookie || '',
      userAgent: res?.userAgent || DEFAULT_UA,
    });
    if (res?.html) {
      return String(res.html);
    }
  }

  if (!CapacitorHttp) {
    throw new Error('Native HTTP/WebView plugin not available');
  }

  let session = loadSession();
  let res = await requestOnce(CapacitorHttp, url, session);
  if (!isChallenge(res)) {
    return String(res.data || '');
  }

  if (!LbChallenge) {
    throw new Error('Cloudflare challenge active and LbChallenge plugin is unavailable');
  }

  const solved = await LbChallenge.solve({ url, mode });
  session = {
    cookie: solved?.cookie || '',
    userAgent: solved?.userAgent || session.userAgent || DEFAULT_UA,
  };
  saveSession(session);
  if (solved?.html) return String(solved.html);

  res = await requestOnce(CapacitorHttp, url, session);
  if (isChallenge(res)) {
    throw new Error('Cloudflare challenge still active after verification');
  }
  return String(res.data || '');
}

export function buildLetterboxdSearchUrl(query, page = 1) {
  const q = encodeURIComponent(String(query || '').trim());
  return page > 1
    ? `https://letterboxd.com/search/lists/${q}/page/${page}/`
    : `https://letterboxd.com/search/lists/${q}/`;
}

export function buildLetterboxdListUrl(listUrl, page = 1) {
  const base = String(listUrl || '').trim().replace(/\/page\/\d+\/?$/, '/').replace(/\/+$/, '') + '/';
  return page > 1 ? `${base}page/${page}/` : base;
}

export function buildLetterboxdFilmUrl(slug) {
  return `https://letterboxd.com/film/${encodeURIComponent(String(slug || '').trim())}/`;
}
