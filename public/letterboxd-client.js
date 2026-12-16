/**
 * Lightweight client-side helper for browser/SPA integration.
 * - Maps TMDB movie IDs via https://letterboxd.com/tmdb/<id> on the client side and reports to backend
 * - Subscribes to real-time SSE list updates
 * - Optionally forwards browser-fetched Letterboxd search/directory HTML to backend ingest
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

    async searchLists(q, { page = 1, limit = 20, live = true } = {}) {
      const params = new URLSearchParams({
        q: String(q || ''),
        page: String(page),
        limit: String(limit),
        live: String(live),
      });
      const res = await fetch(`${base}/api/letterboxd/search?${params}`);
      if (!res.ok) throw new Error(`Search failed (${res.status})`);
      return res.json();
    },

    async scrapeOrRefreshList(url, { category = '', name = '' } = {}) {
      const res = await fetch(`${base}/api/letterboxd/lists/scrape`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ url, category, name }),
      });
      if (!res.ok) throw new Error(`Scrape failed (${res.status})`);
      return res.json();
    },

    async ingestHtml(html, { url = '', kind = 'directory', category = 'Discovered Lists' } = {}) {
      const res = await fetch(`${base}/api/letterboxd/ingest/html`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ html, url, kind, category }),
      });
      if (!res.ok) throw new Error(`Ingest failed (${res.status})`);
      return res.json();
    },

    subscribeEvents(handlers = {}) {
      const es = new EventSource(`${base}/api/letterboxd/events`);
      for (const evt of ['connected', 'list:progress', 'list:updated', 'job:started', 'job:progress', 'job:completed']) {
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
