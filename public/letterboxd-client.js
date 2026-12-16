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

function pickPosterSrc(img, wrap) {
  if (!img && !wrap) return '';
  const srcset = (img?.getAttribute('srcset') || '').split(',')[0]?.trim().split(' ')[0] || '';
  const candidates = [
    img?.getAttribute('data-src'),
    img?.getAttribute('data-lazy-src'),
    srcset,
    img?.getAttribute('src'),
    wrap?.getAttribute('data-poster-url'),
  ];
  return (
    candidates
      .map((u) => String(u || '').trim())
      .find((u) => u && !u.includes('empty-poster') && !u.includes('avatar') && !u.includes('/static/')) || ''
  );
}

function extractPostersFromContainer(el) {
  const movies = [];
  if (!el) return movies;
  const imgs = el.querySelectorAll('.poster-list img, .film-poster img, img');
  for (const img of imgs) {
    const wrap = img.closest('[data-film-slug], [data-target-link], [data-poster-url]');
    const src = pickPosterSrc(img, wrap);
    if (!src) continue;
    if (!src.includes('ltrbxd') && !src.includes('tmdb') && !src.startsWith('http')) continue;
    movies.push({
      title: img.getAttribute('alt') || '',
      poster_path: src,
    });
    if (movies.length >= 5) break;
  }
  return movies;
}

/**
 * Parses Letterboxd /search/lists/<q>/ HTML directly in client/WebView (desktop & mobile markup).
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
    const m =
      cntTxt.match(/(\d+)\s*films?/i) ||
      (el?.querySelector('.value, .film-count')?.textContent || '').replace(/,/g, '').match(/(\d+)/);
    const descEl = el?.querySelector('.body-text, .list-description');
    const posters = extractPostersFromContainer(el);

    if (byUrl.has(cleanUrl)) {
      const existing = byUrl.get(cleanUrl);
      if (candidateName && existing.name === fallbackName) existing.name = candidateName;
      if (!existing.previewImages.length && posters.length) {
        existing.movies = posters;
        existing.previewImages = posters.map((p) => p.poster_path);
      }
      if (!existing.expectedCount && m) existing.expectedCount = Number(m[1]);
      return;
    }

    const item = {
      slug: `${ownerFromUrl}--${listSlug}`,
      listSlug,
      name: candidateName || fallbackName,
      url: cleanUrl,
      owner: ownerEl ? ownerEl.textContent.trim() : ownerFromUrl,
      directoryUser: ownerFromUrl,
      expectedCount: m ? Number(m[1]) : 0,
      description: descEl ? descEl.textContent.trim() : '',
      category: 'Live Search',
      source: 'letterboxd-live',
      previewImages: posters.map((p) => p.poster_path),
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
 * Parses a Letterboxd list page HTML directly on the client.
 */
export function parseLetterboxdListPageClient(html, pageUrl = '') {
  const doc = new DOMParser().parseFromString(html, 'text/html');
  const h1 = doc.querySelector('h1.title-1, h1');
  const ogTitle = doc.querySelector('meta[property="og:title"]')?.getAttribute('content') || '';
  const title =
    (h1?.textContent || '').trim() ||
    ogTitle.replace(/\s*•\s*Letterboxd.*$/i, '').trim() ||
    (doc.title || '').replace(/\s*•\s*Letterboxd.*$/i, '').trim();

  const descEl = doc.querySelector('.list-description .body-text, .body-text.-prose');
  const metaDesc = doc.querySelector('meta[name="description"]')?.getAttribute('content') || '';
  const description = (descEl?.textContent || '').trim() || metaDesc.trim();

  const ownerEl = doc.querySelector('a.owner .displayname, [itemprop="name"]');
  let ownerFromUrl = 'letterboxd';
  try {
    const parts = new URL(pageUrl, 'https://letterboxd.com').pathname.split('/').filter(Boolean);
    if (parts[0]) ownerFromUrl = parts[0];
  } catch {}
  const owner = (ownerEl?.textContent || '').trim() || ownerFromUrl;

  const backdropEl = doc.querySelector('#backdrop');
  const banner = backdropEl?.getAttribute('data-backdrop2x') || backdropEl?.getAttribute('data-backdrop') || '';

  const items = [];
  const seen = new Set();
  const nodes = doc.querySelectorAll('ul.poster-list > li, ul.film-list > li, div.poster-grid > ul > li');
  nodes.forEach((li, idx) => {
    const poster = li.querySelector('[data-target-link], [data-film-slug], .film-poster');
    const linkEl = li.querySelector('a[href*="/film/"]');
    const target = poster?.getAttribute('data-target-link') || linkEl?.getAttribute('href') || '';
    const m = target.match(/\/film\/([^/]+)\/?/);
    const filmSlug = poster?.getAttribute('data-film-slug') || m?.[1] || '';
    if (!filmSlug || seen.has(filmSlug)) return;
    seen.add(filmSlug);

    const img = li.querySelector('img');
    const rawName =
      poster?.getAttribute('data-item-name') ||
      poster?.getAttribute('data-film-name') ||
      img?.getAttribute('alt') ||
      filmSlug.replace(/-/g, ' ');
    const yrMatch = rawName.match(/\((\d{4})\)\s*$/);
    const yrAttr = poster?.getAttribute('data-film-release-year');
    const releaseYear = yrAttr && /^\d{4}$/.test(yrAttr) ? Number(yrAttr) : yrMatch ? Number(yrMatch[1]) : null;
    const cleanTitle = yrMatch ? rawName.replace(/\s*\(\d{4}\)\s*$/, '').trim() : rawName.trim();

    let ownerRating = null;
    const rawRating = li.getAttribute('data-owner-rating');
    if (rawRating && /^\d+$/.test(rawRating) && Number(rawRating) > 0) {
      ownerRating = Number(rawRating) / 2;
    } else {
      const starText = (li.querySelector('span.rating')?.textContent || '').trim();
      if (starText) {
        const stars = (starText.match(/★/g) || []).length + (starText.includes('½') ? 0.5 : 0);
        if (stars > 0) ownerRating = stars;
      }
    }

    const posAttr = poster?.getAttribute('data-list-index');
    const position = posAttr && /^\d+$/.test(posAttr) ? Number(posAttr) + 1 : idx + 1;
    const posterUrl = pickPosterSrc(img, poster);

    items.push({
      filmSlug,
      filmUrl: `https://letterboxd.com/film/${filmSlug}/`,
      title: cleanTitle,
      releaseYear,
      ownerRating,
      position,
      posterUrl,
    });
  });

  const nextEl = doc.querySelector('a.next, .paginate-nextprev a.next');
  const nextHref = nextEl?.getAttribute('href') || '';
  const nextUrl = nextHref ? new URL(nextHref, 'https://letterboxd.com').href : null;

  let totalPages = 1;
  doc.querySelectorAll('.paginate-pages a, .paginate-pages span').forEach((p) => {
    const n = Number((p.textContent || '').trim());
    if (Number.isFinite(n) && n > totalPages) totalPages = n;
  });

  return { title, description, owner, banner, items, nextUrl, totalPages };
}

/**
 * Parses a single Letterboxd film page HTML directly on the client.
 */
export function parseLetterboxdFilmPageClient(html, filmSlug = '') {
  const doc = new DOMParser().parseFromString(html, 'text/html');
  const tmdbHref = doc.querySelector('a[href*="themoviedb.org/movie/"], a[data-track-action="TMDB"]')?.getAttribute('href') || '';
  const tmdbMatch = tmdbHref.match(/themoviedb\.org\/movie\/(\d+)/) || html.match(/themoviedb\.org\/movie\/(\d+)/);
  const tmdbId = tmdbMatch ? Number(tmdbMatch[1]) : null;

  const imdbHref = doc.querySelector('a[href*="imdb.com/title/"]')?.getAttribute('href') || '';
  const imdbMatch = imdbHref.match(/imdb\.com\/title\/(tt\d+)/) || html.match(/imdb\.com\/title\/(tt\d+)/);
  const imdbId = imdbMatch ? imdbMatch[1] : '';

  const h1 = (doc.querySelector('h1.headline-1 .name, h1.headline-1')?.textContent || '').trim();
  const ogTitle = (doc.querySelector('meta[property="og:title"]')?.getAttribute('content') || '').trim();
  const title = h1 || ogTitle.replace(/\s*\(\d{4}\)\s*$/, '').trim() || filmSlug;

  const yrTxt = (doc.querySelector('.releaseyear a')?.textContent || '').trim();
  const yrMatch = ogTitle.match(/\((\d{4})\)/);
  const releaseYear = /^\d{4}$/.test(yrTxt) ? Number(yrTxt) : yrMatch ? Number(yrMatch[1]) : null;

  const director = (doc.querySelector('meta[name="twitter:data1"]')?.getAttribute('content') || '').trim();
  const ratRaw = (doc.querySelector('meta[name="twitter:data2"]')?.getAttribute('content') || '').trim();
  const ratMatch = ratRaw.match(/([\d.]+)\s+out of\s+5/i);
  const letterboxdRating = ratMatch ? Number(ratMatch[1]) : null;

  const genres = [];
  doc.querySelectorAll('a[href*="/films/genre/"]').forEach((g) => {
    const t = (g.textContent || '').trim();
    if (t && !genres.includes(t)) genres.push(t);
  });

  const footerTxt = (doc.querySelector('.text-link.text-footer')?.textContent || '').trim();
  const rtMatch = footerTxt.match(/(\d+)\s*mins?/i);
  const runtime = rtMatch ? Number(rtMatch[1]) : null;

  const overview =
    (doc.querySelector('.truncate p')?.textContent || '').trim() ||
    (doc.querySelector('meta[name="description"]')?.getAttribute('content') || '').trim();

  const bd = doc.querySelector('#backdrop');
  const backdropUrl = bd?.getAttribute('data-backdrop') || bd?.getAttribute('data-backdrop2x') || '';
  const posterUrl = (doc.querySelector('meta[property="og:image"]')?.getAttribute('content') || '').trim();

  return {
    slug: filmSlug,
    filmUrl: filmSlug ? `https://letterboxd.com/film/${filmSlug}/` : '',
    tmdbId,
    imdbId,
    title,
    releaseYear,
    director,
    letterboxdRating,
    genres,
    runtime,
    overview,
    posterUrl,
    backdropUrl,
  };
}

function relayHeaders() {
  const localCookie = getLocalLetterboxdCookie();
  if (!localCookie) return {};
  return {
    'X-Letterboxd-Cookie': localCookie,
    'X-Letterboxd-UA': navigator.userAgent,
  };
}

/**
 * Lightweight client-side SDK for lists-only browsing + hidden dynamic Letterboxd parsing.
 */
export function createLetterboxdClient(apiBase) {
  const base = String(apiBase ?? resolveDefaultApiBase()).replace(/\/+$/, '');

  return {
    apiBase: base,

    async fetchListsOnly({ page = 1, limit = 24, q = '', directoryUser = '' } = {}) {
      const params = new URLSearchParams({
        page: String(page),
        limit: String(limit),
        q: String(q || ''),
        directoryUser: String(directoryUser || ''),
        live: 'false',
      });
      const res = await fetch(`${base}/api/letterboxd/lists?${params}`);
      if (!res.ok) throw new Error(`Failed to load lists (${res.status})`);
      return res.json();
    },

    async fetchCategories() {
      const res = await fetch(`${base}/api/letterboxd/categories`);
      if (!res.ok) throw new Error(`Failed to load users (${res.status})`);
      return res.json();
    },

    async searchLiveLetterboxd(q, { page = 1, limit = 24 } = {}) {
      const cleanQ = String(q || '').trim();
      const targetUrl = buildLetterboxdSearchUrl(cleanQ, page);

      if (isNativeCapacitor()) {
        const html = await fetchLetterboxdHtmlNative(targetUrl, { mode: 'search' });
        const parsed = parseLetterboxdSearchHtmlClient(html);
        return {
          query: cleanQ,
          page,
          total: parsed.lists.length,
          lists: parsed.lists,
          hasMore: parsed.hasMore,
          challengeRequired: false,
          challengeUrl: targetUrl,
          mode: 'native-hidden',
        };
      }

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
        // Browser CORS block -> fall back to stateless relay
      }

      const params = new URLSearchParams({
        q: cleanQ,
        page: String(page),
        limit: String(limit),
        live: 'true',
      });
      const res = await fetch(`${base}/api/letterboxd/search?${params}`, { headers: relayHeaders() });
      if (!res.ok) throw new Error(`Search failed (${res.status})`);
      const data = await res.json();
      return {
        ...data,
        challengeRequired: Boolean(data.liveSearchBlocked),
        challengeUrl: targetUrl,
        mode: getLocalLetterboxdCookie() ? 'cookie-relay' : 'lists-only+relay',
      };
    },

    /**
     * Combines fast local `lists-only` matches with live Letterboxd dynamic results.
     */
    async searchHybrid(q, { page = 1, limit = 24, directoryUser = '' } = {}) {
      const cleanQ = String(q || '').trim();
      if (!cleanQ) {
        const res = await this.fetchListsOnly({ page, limit, directoryUser });
        return { ...res, mode: 'lists-only' };
      }

      const [dbRes, liveRes] = await Promise.all([
        this.fetchListsOnly({ page, limit, q: cleanQ, directoryUser }).catch(() => ({ lists: [], total: 0, hasMore: false })),
        this.searchLiveLetterboxd(cleanQ, { page, limit }),
      ]);

      const merged = [];
      const seenUrls = new Set();
      for (const item of [...(dbRes.lists || []), ...(liveRes.lists || [])]) {
        const key = (item.url || item.slug || '').replace(/\/+$/, '/');
        if (!key || seenUrls.has(key)) continue;
        seenUrls.add(key);
        merged.push(item);
      }

      return {
        query: cleanQ,
        page,
        total: Math.max(dbRes.total || 0, merged.length),
        lists: merged,
        hasMore: Boolean(dbRes.hasMore || liveRes.hasMore),
        challengeRequired: Boolean(liveRes.challengeRequired),
        challengeUrl: liveRes.challengeUrl,
        mode: `${liveRes.mode || 'dynamic'} + lists-only`,
      };
    },

    async fetchListDynamic(url, { page = 1 } = {}) {
      const baseListUrl = String(url || '').trim().replace(/\/page\/\d+\/?$/, '/').replace(/\/+$/, '') + '/';
      const targetUrl = page > 1 ? `${baseListUrl}page/${page}/` : baseListUrl;

      if (isNativeCapacitor()) {
        const html = await fetchLetterboxdHtmlNative(targetUrl, { mode: 'list' });
        const parsed = parseLetterboxdListPageClient(html, targetUrl);
        return { ok: true, url: baseListUrl, page, mode: 'native-hidden', ...parsed };
      }

      const params = new URLSearchParams({ url: baseListUrl, page: String(page) });
      const res = await fetch(`${base}/api/letterboxd/live/list?${params}`, { headers: relayHeaders() });
      if (!res.ok) throw new Error(`Failed to open list (${res.status})`);
      return res.json();
    },

    async fetchFilmDynamic(filmSlug) {
      const clean = String(filmSlug || '').trim();
      const targetUrl = `https://letterboxd.com/film/${encodeURIComponent(clean)}/`;

      if (isNativeCapacitor()) {
        const html = await fetchLetterboxdHtmlNative(targetUrl, { mode: 'film' });
        return { ok: true, mode: 'native-hidden', ...parseLetterboxdFilmPageClient(html, clean) };
      }

      const params = new URLSearchParams({ slug: clean });
      const res = await fetch(`${base}/api/letterboxd/live/film?${params}`, { headers: relayHeaders() });
      if (!res.ok) throw new Error(`Failed to load film (${res.status})`);
      return res.json();
    },
  };
}
