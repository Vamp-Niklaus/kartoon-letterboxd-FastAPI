import {
  buildLetterboxdSearchUrl,
  fetchLetterboxdHtmlNative,
  isNativeCapacitor,
} from '/lb-native.js';

const LOCAL_COOKIE_KEY = 'lb_local_cookie';
const API_BASE_KEY = 'lb_api_base';
export const DEFAULT_REMOTE_API_BASE = 'https://kl-fastapi.onrender.com';

export function resolveDefaultApiBase() {
  if (isNativeCapacitor()) {
    try {
      return (localStorage.getItem(API_BASE_KEY) || DEFAULT_REMOTE_API_BASE).replace(/\/+$/, '');
    } catch {
      return DEFAULT_REMOTE_API_BASE;
    }
  }
  return '';
}

export function getLocalLetterboxdCookie() {
  try {
    return localStorage.getItem(LOCAL_COOKIE_KEY) || '';
  } catch {
    return '';
  }
}

export function setLocalLetterboxdCookie(val) {
  try {
    const clean = String(val || '').trim();
    if (clean) localStorage.setItem(LOCAL_COOKIE_KEY, clean);
    else localStorage.removeItem(LOCAL_COOKIE_KEY);
  } catch {}
}

function extractPostersFromContainer(el) {
  const movies = [];
  if (!el) return movies;
  const imgs = el.querySelectorAll('.poster-list img, .film-poster img, img');
  for (const img of imgs) {
    const src = img.getAttribute('src') || img.getAttribute('data-src') || '';
    if (!src || src.includes('empty-poster') || src.includes('avatar') || src.includes('/static/')) continue;
    if (!src.includes('ltrbxd') && !src.includes('tmdb')) continue;
    movies.push({
      title: img.getAttribute('alt') || '',
      poster_path: src,
    });
    if (movies.length >= 5) break;
  }
  return movies;
}

/**
 * Parses Letterboxd /search/lists/<q>/ HTML directly in the browser/WebView (desktop & mobile markup).
 */
export function parseLetterboxdSearchHtmlClient(html) {
  const doc = new DOMParser().parseFromString(html, 'text/html');
  const results = [];
  const byUrl = new Map();

  function addEntry(el, a) {
    if (!a) return;
    const rawHref = a.getAttribute('href') || '';
    if (!rawHref) return;
    let parsedUrl;
    try {
      parsedUrl = new URL(rawHref, 'https://letterboxd.com');
    } catch {
      return;
    }
    const cleanUrl = parsedUrl.href.replace(/\/page\/\d+\/?$/, '/');
    const parts = parsedUrl.pathname.split('/').filter(Boolean);
    if (parts.length < 3 || parts[1] !== 'list' || !parts[2]) return;

    const ownerFromUrl = parts[0] || 'letterboxd';
    const listSlug = parts[2] || '';
    const titleEl = el?.querySelector('h2 a[href*="/list/"], h3 a[href*="/list/"], .list-title a, .title a');
    const candidateName = (titleEl?.textContent || a.textContent || '').trim();
    const fallbackName = listSlug.replace(/-/g, ' ');
    const ownerEl = el?.querySelector('.attribution a.owner, a.owner, .owner a, .attribution .name, .context a');
    const cntTxt = (
      el?.querySelector('.value, .film-count, small.value')?.textContent ||
      el?.textContent ||
      ''
    ).replace(/,/g, '');
    const m = cntTxt.match(/(\d+)\s*films?/i) || (el?.querySelector('.value, .film-count')?.textContent || '').replace(/,/g, '').match(/(\d+)/);
    const descEl = el?.querySelector('.body-text, .list-description');
    const posters = extractPostersFromContainer(el);

    if (byUrl.has(cleanUrl)) {
      const existing = byUrl.get(cleanUrl);
      if (candidateName && existing.name === fallbackName) existing.name = candidateName;
      if (!existing.movies.length && posters.length) existing.movies = posters;
      if (!existing.expectedCount && m) existing.expectedCount = Number(m[1]);
      return;
    }

    const item = {
      slug: `${ownerFromUrl}--${listSlug}`,
      listSlug,
      name: candidateName || fallbackName,
      url: cleanUrl,
      owner: ownerEl ? ownerEl.textContent.trim() : ownerFromUrl,
      expectedCount: m ? Number(m[1]) : 0,
      movieCount: 0,
      description: descEl ? descEl.textContent.trim() : '',
      category: 'Live Letterboxd Search',
      syncStatus: 'pending',
      movies: posters,
    };
    byUrl.set(cleanUrl, item);
    results.push(item);
  }

  doc
    .querySelectorAll('section.list-set, article.list-summary, li.list-summary, ul.results > li, .results > li, .results > article, .search-result')
    .forEach((el) => {
      const a = el.querySelector('h2 a[href*="/list/"], h3 a[href*="/list/"], a.list-link[href*="/list/"], a[href*="/list/"]');
      addEntry(el, a);
    });

  if (!results.length) {
    const scope = doc.querySelector('#content, main, .site-body') || doc.body;
    scope?.querySelectorAll('a[href*="/list/"]').forEach((a) => {
      if (a.closest('header, nav, footer, .site-header, .site-footer')) return;
      const card = a.closest('li, article, section, .list-set, .list-summary, div') || a.parentElement;
      addEntry(card, a);
    });
  }

  return {
    lists: results,
    hasMore: Boolean(doc.querySelector('a.next, .paginate-nextprev a.next, a[rel="next"]')),
  };
}

/**
 * Lightweight client-side helper for browser/SPA/Capacitor integration.
 */
export function createLetterboxdClient(apiBase) {
  const base = String(apiBase ?? resolveDefaultApiBase()).replace(/\/+$/, '');

  return {
    apiBase: base,

    tmdbRedirectUrl(tmdbId) {
      return `https://letterboxd.com/tmdb/${encodeURIComponent(tmdbId)}`;
    },

    async lookupTmdbMapping(tmdbId) {
      const res = await fetch(`${base}/api/letterboxd/tmdb/${encodeURIComponent(tmdbId)}`);
      if (!res.ok) throw new Error(`Lookup failed (${res.status})`);
      return res.json();
    },

    async saveTmdbMapping({ tmdbId, letterboxdSlug, letterboxdUrl }) {
      const res = await fetch(`${base}/api/letterboxd/tmdb/map`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ tmdbId, letterboxdSlug, letterboxdUrl }),
      });
      if (!res.ok) throw new Error(`Save mapping failed (${res.status})`);
      return res.json();
    },

    /**
     * Client-first live Letterboxd search pipeline:
     * - On Capacitor Android APK: fetches directly via native CapacitorHttp + LbChallenge overlay (zero backend!).
     * - On standard browser: tries direct fetch (works in extensions/Tauri), falls back to backend live relay.
     */
    async searchLiveLetterboxd(q, { page = 1, limit = 20 } = {}) {
      const cleanQ = String(q || '').trim();
      const targetUrl = buildLetterboxdSearchUrl(cleanQ, page);

      // Native Capacitor Android path: zero backend call, WebView overlay on CF challenge
      if (isNativeCapacitor()) {
        const html = await fetchLetterboxdHtmlNative(targetUrl);
        const parsed = parseLetterboxdSearchHtmlClient(html);
        return {
          query: cleanQ,
          page,
          total: parsed.lists.length,
          lists: parsed.lists,
          hasMore: parsed.hasMore,
          challengeRequired: false,
          challengeUrl: targetUrl,
          mode: 'native-capacitor',
        };
      }

      // Direct browser fetch (works in CORS-free contexts like Tauri / extensions)
      try {
        const direct = await fetch(targetUrl, { credentials: 'include' });
        if (direct.status === 403) {
          return {
            query: cleanQ,
            page,
            lists: [],
            hasMore: false,
            challengeRequired: true,
            challengeUrl: targetUrl,
            mode: 'direct-blocked',
          };
        }
        if (direct.ok) {
          const html = await direct.text();
          if (html.includes('Just a moment...') || html.includes('cf-turnstile')) {
            return {
              query: cleanQ,
              page,
              lists: [],
              hasMore: false,
              challengeRequired: true,
              challengeUrl: targetUrl,
              mode: 'direct-captcha',
            };
          }
          const parsed = parseLetterboxdSearchHtmlClient(html);
          return {
            query: cleanQ,
            page,
            total: parsed.lists.length,
            lists: parsed.lists,
            hasMore: parsed.hasMore,
            challengeRequired: false,
            challengeUrl: targetUrl,
            mode: 'client-direct',
          };
        }
      } catch {
        // Standard web tab CORS block -> fall through to stateless local-cookie backend relay
      }

      const localCookie = getLocalLetterboxdCookie();
      const headers = {};
      if (localCookie) {
        headers['X-Letterboxd-Cookie'] = localCookie;
        headers['X-Letterboxd-UA'] = navigator.userAgent;
      }
      const params = new URLSearchParams({
        q: cleanQ,
        page: String(page),
        limit: String(limit),
        live: 'true',
      });
      const res = await fetch(`${base}/api/letterboxd/search?${params}`, { headers });
      if (!res.ok) throw new Error(`Search failed (${res.status})`);
      const data = await res.json();
      return {
        ...data,
        challengeRequired: Boolean(data.liveSearchBlocked),
        challengeUrl: targetUrl,
        mode: localCookie ? 'local-cookie-relay' : 'db-plus-relay',
      };
    },

    async searchLists(q, { page = 1, limit = 20, live = false } = {}) {
      const params = new URLSearchParams({
        q: String(q || ''),
        page: String(page),
        limit: String(limit),
        live: String(live),
      });
      const headers = {};
      const localCookie = getLocalLetterboxdCookie();
      if (live && localCookie) {
        headers['X-Letterboxd-Cookie'] = localCookie;
        headers['X-Letterboxd-UA'] = navigator.userAgent;
      }
      const res = await fetch(`${base}/api/letterboxd/search?${params}`, { headers });
      if (!res.ok) throw new Error(`Search failed (${res.status})`);
      return res.json();
    },

    async scrapeOrRefreshList(url, { category = '', name = '', resolveLimit = 5 } = {}) {
      const res = await fetch(`${base}/api/letterboxd/lists/scrape`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ url, category, name, resolveLimit }),
      });
      if (!res.ok) throw new Error(`Scrape failed (${res.status})`);
      return res.json();
    },

    async ingestHtml(html, { url = '', kind = 'directory', category = 'Discovered Lists', autoScrape = false } = {}) {
      const res = await fetch(`${base}/api/letterboxd/ingest/html`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ html, url, kind, category, autoScrape }),
      });
      if (!res.ok) throw new Error(`Ingest failed (${res.status})`);
      return res.json();
    },

    subscribeEvents(handlers = {}) {
      const es = new EventSource(`${base}/api/letterboxd/events`);
      for (const evt of ['connected', 'list:progress', 'list:updated', 'directory:progress', 'job:started', 'job:progress', 'job:completed']) {
        if (typeof handlers[evt] === 'function') {
          es.addEventListener(evt, (e) => {
            try {
              handlers[evt](JSON.parse(e.data));
            } catch {
              handlers[evt](e.data);
            }
          });
        }
      }
      return () => es.close();
    },
  };
}
