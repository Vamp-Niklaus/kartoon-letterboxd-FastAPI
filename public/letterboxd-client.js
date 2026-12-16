const LOCAL_COOKIE_KEY = 'lb_local_cookie';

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

/**
 * Parses Letterboxd /search/lists/<q>/ HTML directly in the browser (zero backend needed).
 */
export function parseLetterboxdSearchHtmlClient(html) {
  const doc = new DOMParser().parseFromString(html, 'text/html');
  const results = [];
  const seen = new Set();

  doc.querySelectorAll('section.list-set, article.list-summary, li.list-summary, .results li').forEach((el) => {
    const a = el.querySelector('h2 a[href*="/list/"], a.list-link[href*="/list/"], a[href*="/list/"]');
    if (!a) return;
    const absUrl = new URL(a.getAttribute('href'), 'https://letterboxd.com').href.replace(/\/page\/\d+\/?$/, '/');
    if (seen.has(absUrl)) return;
    seen.add(absUrl);

    const parts = new URL(absUrl).pathname.split('/').filter(Boolean);
    const ownerFromUrl = parts[0] || 'letterboxd';
    const listSlug = parts[2] || '';
    const ownerEl = el.querySelector('.attribution a.owner, .owner a, .name');
    const cntTxt = (el.querySelector('.value, .film-count')?.textContent || '').replace(/,/g, '');
    const m = cntTxt.match(/(\d+)/);
    const descEl = el.querySelector('.body-text, .list-description');

    results.push({
      slug: listSlug ? `${ownerFromUrl}--${listSlug}` : absUrl,
      listSlug,
      name: a.textContent.trim() || listSlug.replace(/-/g, ' '),
      url: absUrl,
      owner: ownerEl ? ownerEl.textContent.trim() : ownerFromUrl,
      expectedCount: m ? Number(m[1]) : 0,
      movieCount: 0,
      description: descEl ? descEl.textContent.trim() : '',
      category: 'Live Letterboxd Search',
      syncStatus: 'pending',
      movies: [],
    });
  });

  return {
    lists: results,
    hasMore: Boolean(doc.querySelector('a.next')),
  };
}

/**
 * Lightweight client-side helper for browser/SPA/Tauri/Capacitor integration.
 */
export function createLetterboxdClient(apiBase = '') {
  const base = String(apiBase || '').replace(/\/+$/, '');

  return {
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
     * 1. Attempts direct browser fetch to letterboxd.com/search/lists/<q>/page/<p>/ (no backend call).
     * 2. If browser CORS blocks direct fetch or cookie is stored locally, falls back cleanly
     *    to stateless relay using the client's localStorage cookie, or forwards any CAPTCHA/CF
     *    challenge cleanly to the user.
     */
    async searchLiveLetterboxd(q, { page = 1, limit = 20 } = {}) {
      const cleanQ = String(q || '').trim();
      const targetUrl = `https://letterboxd.com/search/lists/${encodeURIComponent(cleanQ)}/page/${page}/`;

      // Attempt 1: Pure client-side fetch (works natively in Tauri/Capacitor/extension with zero backend call)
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
        // Standard web tab CORS block -> fall through to stateless local-cookie search
      }

      // Attempt 2: Use user's localStorage cookie via stateless header (never persisted on server)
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
