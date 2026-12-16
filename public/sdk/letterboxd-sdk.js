import {
  buildLetterboxdFilmUrl,
  buildLetterboxdListUrl,
  buildLetterboxdSearchUrl,
  fetchLetterboxdHtmlNative,
  isNativeCapacitor,
} from '/sdk/lb-native.js';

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

function ownerFromListUrl(url = '') {
  try {
    const parts = new URL(url, 'https://letterboxd.com').pathname.split('/').filter(Boolean);
    if (parts.length >= 3 && parts[1] === 'list') return parts[0];
  } catch {}
  return '';
}

function pickPosterSrc(img, wrap) {
  if (!img && !wrap) return '';
  const srcset = (img?.getAttribute('srcset') || '').split(',')[0]?.trim().split(/\s+/)[0] || '';
  const candidates = [
    srcset,
    img?.getAttribute('data-src'),
    img?.getAttribute('data-lazy-src'),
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
  const images = [];
  if (!el) return images;
  let imgs = el.querySelectorAll('figure ul.posterlist img.image, .posterset img.image, .poster.film-poster img.image, .poster-list img');
  if (!imgs.length) imgs = el.querySelectorAll('img');
  for (const img of imgs) {
    const wrap = img.closest('[data-item-slug], [data-film-slug], [data-target-link], [data-poster-url]');
    const src = pickPosterSrc(img, wrap);
    if (!src || (!src.includes('ltrbxd') && !src.includes('tmdb') && !src.startsWith('http'))) continue;
    if (images.includes(src)) continue;
    images.push(src);
    if (images.length >= 5) break;
  }
  return images;
}

/**
 * Guarantees a uniform normalized list card shape across both `lists-only` and live Letterboxd results.
 */
export function normalizeListCard(raw = {}, defaultSource = 'lists-only') {
  const url = String(raw.url || '').replace(/\/page\/\d+\/?$/, '/');
  const urlOwner = ownerFromListUrl(url);
  const name = String(raw.name || raw.listSlug || 'Untitled List').trim();

  let owner = String(raw.owner || '').trim();
  if (!owner || owner === name || owner.includes(' ') || owner.length > 32) {
    owner = urlOwner || String(raw.directoryUser || 'letterboxd').trim();
  }

  const previewImages = Array.isArray(raw.previewImages) && raw.previewImages.length
    ? raw.previewImages.filter(Boolean).slice(0, 5)
    : Array.isArray(raw.movies)
      ? raw.movies.map((m) => m.poster_path || m.posterUrl).filter(Boolean).slice(0, 5)
      : [];

  return {
    slug: raw.slug || (urlOwner && raw.listSlug ? `${urlOwner}--${raw.listSlug}` : url),
    listSlug: raw.listSlug || '',
    name,
    url,
    owner,
    directoryUser: String(raw.directoryUser || urlOwner || owner).trim(),
    expectedCount: Number(raw.expectedCount || raw.movieCount || 0),
    description: String(raw.description || '').trim(),
    category: String(raw.category || '').trim(),
    source: raw.source || defaultSource,
    previewImages,
  };
}

/**
 * Parses Letterboxd /search/lists/<q>/ HTML directly on the client.
 */
export function parseSearchHtml(html) {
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
    const ownerEl = el?.querySelector('.attribution a.owner, a.owner, .owner a');
    const rawOwner = (ownerEl?.textContent || '').trim();
    const cntTxt = (
      el?.querySelector('.value, .film-count, small.value')?.textContent ||
      el?.textContent ||
      ''
    ).replace(/,/g, '');
    const m =
      cntTxt.match(/(\d+)\s*films?/i) ||
      (el?.querySelector('.value, .film-count')?.textContent || '').replace(/,/g, '').match(/(\d+)/);
    const descEl = el?.querySelector('.body-text, .list-description');
    const previewImages = extractPostersFromContainer(el);

    if (byUrl.has(cleanUrl)) {
      const existing = byUrl.get(cleanUrl);
      if (candidateName && existing.name === fallbackName) existing.name = candidateName;
      if (!existing.previewImages.length && previewImages.length) existing.previewImages = previewImages;
      if (!existing.expectedCount && m) existing.expectedCount = Number(m[1]);
      return;
    }

    const card = normalizeListCard(
      {
        slug: `${ownerFromUrl}--${listSlug}`,
        listSlug,
        name: candidateName || fallbackName,
        url: cleanUrl,
        owner: rawOwner && !rawOwner.includes(' ') ? rawOwner : ownerFromUrl,
        directoryUser: ownerFromUrl,
        expectedCount: m ? Number(m[1]) : 0,
        description: descEl ? descEl.textContent.trim() : '',
        category: 'Live Letterboxd',
        source: 'letterboxd-live',
        previewImages,
      },
      'letterboxd-live'
    );
    byUrl.set(cleanUrl, card);
    results.push(card);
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
export function parseListPageHtml(html, pageUrl = '') {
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
  const owner = (ownerEl?.textContent || '').trim() || ownerFromListUrl(pageUrl) || 'letterboxd';

  const backdropEl = doc.querySelector('#backdrop');
  const banner = backdropEl?.getAttribute('data-backdrop2x') || backdropEl?.getAttribute('data-backdrop') || '';

  const items = [];
  const seen = new Set();
  doc.querySelectorAll('ul.poster-list > li, ul.film-list > li, div.poster-grid > ul > li').forEach((li, idx) => {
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

    items.push({
      filmSlug,
      filmUrl: buildLetterboxdFilmUrl(filmSlug),
      title: cleanTitle,
      releaseYear,
      ownerRating,
      position,
      posterUrl: pickPosterSrc(img, poster),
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
export function parseFilmPageHtml(html, filmSlug = '') {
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
    filmUrl: filmSlug ? buildLetterboxdFilmUrl(filmSlug) : '',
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

/**
 * Self-contained integration SDK for Letterboxd:
 * - Separated curated (`lists-only`) vs live dynamic (`/search/lists/<q>/`) search results
 * - Hidden native WebView execution in Capacitor Android APK + stateless relay fallback on web
 */
export function createLetterboxdSDK({ apiBase, getCookie = getLocalLetterboxdCookie } = {}) {
  const base = String(apiBase ?? resolveDefaultApiBase()).replace(/\/+$/, '');

  function relayHeaders() {
    const cookie = String(getCookie?.() || '').trim();
    if (!cookie) return {};
    return {
      'X-Letterboxd-Cookie': cookie,
      'X-Letterboxd-UA': typeof navigator !== 'undefined' ? navigator.userAgent : '',
    };
  }

  return {
    apiBase: base,

    async getCurators() {
      const res = await fetch(`${base}/api/letterboxd/categories`);
      if (!res.ok) throw new Error(`Failed to load curators (${res.status})`);
      return res.json();
    },

    async browseCatalog({ page = 1, limit = 24, directoryUser = '', query = '', onlyRendered = false } = {}) {
      const params = new URLSearchParams({
        page: String(page),
        limit: String(limit),
        q: String(query || ''),
        directoryUser: String(directoryUser || ''),
        onlyRendered: String(Boolean(onlyRendered)),
        live: 'false',
      });
      const res = await fetch(`${base}/api/letterboxd/lists?${params}`);
      if (!res.ok) throw new Error(`Failed to load catalog (${res.status})`);
      const data = await res.json();
      return {
        source: 'lists-only',
        page: data.page || page,
        total: Number(data.total || 0),
        hasMore: Boolean(data.hasMore),
        lists: (data.lists || []).map((item) => normalizeListCard(item, 'lists-only')),
      };
    },

    async searchLiveOnly(query, { page = 1, limit = 24 } = {}) {
      const cleanQ = String(query || '').trim();
      const targetUrl = buildLetterboxdSearchUrl(cleanQ, page);

      if (isNativeCapacitor()) {
        const html = await fetchLetterboxdHtmlNative(targetUrl, { mode: 'search' });
        const parsed = parseSearchHtml(html);
        return {
          source: 'letterboxd-live',
          mode: 'native-hidden',
          page,
          total: parsed.lists.length,
          hasMore: parsed.hasMore,
          challengeRequired: false,
          challengeUrl: targetUrl,
          lists: parsed.lists,
        };
      }

      const params = new URLSearchParams({
        q: cleanQ,
        page: String(page),
        limit: String(limit),
        live: 'true',
      });
      const res = await fetch(`${base}/api/letterboxd/search?${params}`, { headers: relayHeaders() });
      if (!res.ok) throw new Error(`Live search failed (${res.status})`);
      const data = await res.json();
      return {
        source: 'letterboxd-live',
        mode: getCookie?.() ? 'cookie-relay' : 'relay',
        page,
        total: Number(data.liveDiscoveredCount || data.lists?.length || 0),
        hasMore: Boolean(data.hasMore),
        challengeRequired: Boolean(data.liveSearchBlocked),
        challengeUrl: targetUrl,
        lists: (data.lists || [])
          .filter((item) => item.source === 'letterboxd-live')
          .map((item) => normalizeListCard(item, 'letterboxd-live')),
      };
    },

    /**
     * Structured dual-source search returning clearly separated `curated` (`lists-only`)
     * and `live` (`/search/lists/<q>/`) blocks ready for drop-in app integration.
     */
    async search({ query = '', page = 1, limit = 24, directoryUser = '', onlyRendered = false } = {}) {
      const cleanQ = String(query || '').trim();
      if (!cleanQ) {
        const curated = await this.browseCatalog({ page, limit, directoryUser, onlyRendered });
        return {
          query: '',
          page,
          curated,
          live: { source: 'letterboxd-live', mode: 'idle', page, total: 0, hasMore: false, challengeRequired: false, challengeUrl: null, lists: [] },
        };
      }

      const [curatedRes, liveRes] = await Promise.allSettled([
        this.browseCatalog({ page, limit, directoryUser, query: cleanQ, onlyRendered }),
        this.searchLiveOnly(cleanQ, { page, limit }),
      ]);

      const curated =
        curatedRes.status === 'fulfilled'
          ? curatedRes.value
          : { source: 'lists-only', page, total: 0, hasMore: false, lists: [], error: curatedRes.reason?.message };

      const live =
        liveRes.status === 'fulfilled'
          ? liveRes.value
          : {
              source: 'letterboxd-live',
              mode: 'error',
              page,
              total: 0,
              hasMore: false,
              challengeRequired: false,
              challengeUrl: buildLetterboxdSearchUrl(cleanQ, page),
              lists: [],
              error: liveRes.reason?.message,
            };

      return { query: cleanQ, page, curated, live };
    },

    async openList(listUrl, { page = 1 } = {}) {
      const targetUrl = buildLetterboxdListUrl(listUrl, page);
      if (isNativeCapacitor()) {
        const html = await fetchLetterboxdHtmlNative(targetUrl, { mode: 'list' });
        const parsed = parseListPageHtml(html, targetUrl);
        return {
          ok: true,
          mode: 'native-hidden',
          list: {
            title: parsed.title,
            description: parsed.description,
            owner: parsed.owner,
            url: buildLetterboxdListUrl(listUrl, 1),
            banner: parsed.banner,
            totalPages: parsed.totalPages,
            page,
          },
          films: parsed.items,
          nextUrl: parsed.nextUrl,
          challengeRequired: false,
          challengeUrl: targetUrl,
        };
      }

      const params = new URLSearchParams({ url: buildLetterboxdListUrl(listUrl, 1), page: String(page) });
      const res = await fetch(`${base}/api/letterboxd/live/list?${params}`, { headers: relayHeaders() });
      if (!res.ok) throw new Error(`Failed to open list (${res.status})`);
      const data = await res.json();
      return {
        ok: Boolean(data.ok),
        mode: 'relay',
        list: {
          title: data.title || '',
          description: data.description || '',
          owner: data.owner || ownerFromListUrl(listUrl),
          url: buildLetterboxdListUrl(listUrl, 1),
          banner: data.banner || '',
          totalPages: data.totalPages || 1,
          page,
        },
        films: data.items || [],
        nextUrl: data.nextUrl || null,
        challengeRequired: Boolean(data.challengeRequired),
        challengeUrl: data.challengeUrl || targetUrl,
      };
    },

    async openFilm(filmSlug) {
      const clean = String(filmSlug || '').trim();
      const targetUrl = buildLetterboxdFilmUrl(clean);
      if (isNativeCapacitor()) {
        const html = await fetchLetterboxdHtmlNative(targetUrl, { mode: 'film' });
        return { ok: true, mode: 'native-hidden', film: parseFilmPageHtml(html, clean), challengeRequired: false, challengeUrl: targetUrl };
      }
      const params = new URLSearchParams({ slug: clean });
      const res = await fetch(`${base}/api/letterboxd/live/film?${params}`, { headers: relayHeaders() });
      if (!res.ok) throw new Error(`Failed to load film (${res.status})`);
      const data = await res.json();
      return {
        ok: Boolean(data.ok),
        mode: 'relay',
        film: data,
        challengeRequired: Boolean(data.challengeRequired),
        challengeUrl: data.challengeUrl || targetUrl,
      };
    },
  };
}
