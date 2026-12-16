import {
  createLetterboxdClient,
  getLocalLetterboxdCookie,
  setLocalLetterboxdCookie,
} from '/letterboxd-client.js';

const client = createLetterboxdClient();
const API_BASE = client.apiBase;

const state = {
  tab: 'lists', // 'lists' | 'films'
  category: '',
  q: '',
  page: 1,
  hasMore: false,
  items: [],
  activeList: null,
  activeFilmSlug: null,
  rawListJson: false,
};

const els = {
  mobileMenuBtn: document.getElementById('mobileMenuBtn'),
  sidebarDrawer: document.getElementById('sidebarDrawer'),
  sidebarCloseBtn: document.getElementById('sidebarCloseBtn'),
  sidebarBackdrop: document.getElementById('sidebarBackdrop'),
  statLists: document.getElementById('statLists'),
  statSynced: document.getElementById('statSynced'),
  statFilms: document.getElementById('statFilms'),
  searchInput: document.getElementById('searchInput'),
  liveSearchToggle: document.getElementById('liveSearchToggle'),
  heroSearchForm: document.getElementById('heroSearchForm'),
  heroSearchInput: document.getElementById('heroSearchInput'),
  liveClientSearchToggle: document.getElementById('liveClientSearchToggle'),
  heroSearchBtn: document.getElementById('heroSearchBtn'),
  localCookieBtn: document.getElementById('localCookieBtn'),
  localCookieModal: document.getElementById('localCookieModal'),
  localCookieCloseBtn: document.getElementById('localCookieCloseBtn'),
  localCookieInput: document.getElementById('localCookieInput'),
  saveLocalCookieBtn: document.getElementById('saveLocalCookieBtn'),
  clearLocalCookieBtn: document.getElementById('clearLocalCookieBtn'),
  challengeBanner: document.getElementById('challengeBanner'),
  categoryList: document.getElementById('categoryList'),
  scrapeForm: document.getElementById('scrapeForm'),
  scrapeUrlInput: document.getElementById('scrapeUrlInput'),
  scrapeCatInput: document.getElementById('scrapeCatInput'),
  scrapeBtn: document.getElementById('scrapeBtn'),
  sync5Btn: document.getElementById('sync5Btn'),
  syncAllBtn: document.getElementById('syncAllBtn'),
  syncFullBtn: document.getElementById('syncFullBtn'),
  dirCrawlForm: document.getElementById('dirCrawlForm'),
  dirPresetSelect: document.getElementById('dirPresetSelect'),
  dirCookieInput: document.getElementById('dirCookieInput'),
  dirCrawlBtn: document.getElementById('dirCrawlBtn'),
  openCollectorBtn: document.getElementById('openCollectorBtn'),
  collectorModal: document.getElementById('collectorModal'),
  collectorCloseBtn: document.getElementById('collectorCloseBtn'),
  collectorCode: document.getElementById('collectorCode'),
  copyCollectorBtn: document.getElementById('copyCollectorBtn'),
  uploadDiscoveredInput: document.getElementById('uploadDiscoveredInput'),
  tmdbForm: document.getElementById('tmdbForm'),
  tmdbInput: document.getElementById('tmdbInput'),
  tmdbResult: document.getElementById('tmdbResult'),
  tabListsBtn: document.getElementById('tabListsBtn'),
  tabFilmsBtn: document.getElementById('tabFilmsBtn'),
  resultSummary: document.getElementById('resultSummary'),
  listDetailView: document.getElementById('listDetailView'),
  cardsGrid: document.getElementById('cardsGrid'),
  loadMoreBtn: document.getElementById('loadMoreBtn'),
  filmModal: document.getElementById('filmModal'),
  filmModalTitle: document.getElementById('filmModalTitle'),
  filmModalBody: document.getElementById('filmModalBody'),
  filmRefreshBtn: document.getElementById('filmRefreshBtn'),
  filmCloseBtn: document.getElementById('filmCloseBtn'),
  toggleSseBtn: document.getElementById('toggleSseBtn'),
  sseDrawer: document.getElementById('sseDrawer'),
  sseLog: document.getElementById('sseLog'),
  clearSseBtn: document.getElementById('clearSseBtn'),
  toast: document.getElementById('toast'),
};

function esc(v) {
  return String(v ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

function showToast(msg) {
  els.toast.textContent = msg;
  els.toast.classList.remove('hidden');
  clearTimeout(showToast._t);
  showToast._t = setTimeout(() => els.toast.classList.add('hidden'), 3500);
}

function fmtDate(d) {
  if (!d) return 'Never';
  const dt = new Date(d);
  return Number.isNaN(dt.getTime()) ? String(d) : dt.toLocaleString();
}

function posterImgUrl(path) {
  if (!path) return '';
  if (path.startsWith('http')) return path;
  return `https://image.tmdb.org/t/p/w342${path}`;
}

async function loadStatsAndCategories() {
  const [catsRes, filmsRes] = await Promise.all([
    fetch(`${API_BASE}/api/letterboxd/categories`).then((r) => r.json()),
    fetch(`${API_BASE}/api/letterboxd/films?limit=1`).then((r) => r.json()),
  ]);

  const cats = catsRes.categories || [];
  const totalLists = cats.reduce((s, c) => s + (c.totalLists || 0), 0);
  const syncedLists = cats.reduce((s, c) => s + (c.syncedLists || 0), 0);

  els.statLists.textContent = totalLists;
  els.statSynced.textContent = syncedLists;
  els.statFilms.textContent = filmsRes.total ?? 0;

  els.categoryList.innerHTML = [
    `<button type="button" class="cat-item ${state.category === '' ? 'active' : ''}" data-cat="">
      <span>All Categories</span><span class="cat-count">${totalLists}</span>
    </button>`,
    ...cats.map(
      (c) => `<button type="button" class="cat-item ${state.category === c.category ? 'active' : ''}" data-cat="${esc(c.category)}">
        <span>${esc(c.category)}</span><span class="cat-count">${c.syncedLists}/${c.totalLists}</span>
      </button>`
    ),
  ].join('');
}

function openSidebar() {
  els.sidebarDrawer?.classList.add('open');
  els.sidebarBackdrop?.classList.remove('hidden');
}

function closeSidebar() {
  els.sidebarDrawer?.classList.remove('open');
  els.sidebarBackdrop?.classList.add('hidden');
}

async function loadItems(reset = true) {
  if (reset) {
    state.page = 1;
    state.items = [];
    els.challengeBanner.classList.add('hidden');
    if (els.cardsGrid) {
      els.cardsGrid.innerHTML = `<div style="color:var(--text-muted);padding:24px;">Loading...</div>`;
    }
  }

  if (els.heroSearchBtn) {
    els.heroSearchBtn.disabled = true;
    els.heroSearchBtn.textContent = 'Searching...';
  }
  if (els.loadMoreBtn) {
    els.loadMoreBtn.disabled = true;
  }

  try {
    if (state.tab === 'lists') {
      const useLive = Boolean(state.q && (els.liveClientSearchToggle?.checked || els.liveSearchToggle?.checked));
      let data;
      if (useLive) {
        data = await client.searchLiveLetterboxd(state.q, { page: state.page, limit: 24 });
        if (data.challengeRequired) {
          els.challengeBanner.innerHTML = `
            <div>
              <strong>Letterboxd verification needed for live search "${esc(state.q)}".</strong>
              <span style="font-size:12.5px;opacity:0.9;"> Complete the check directly on Letterboxd, then update your Local Cookie or inspect stored matches below.</span>
            </div>
            <div class="row-gap">
              <a class="btn btn-sm btn-primary" href="${esc(data.challengeUrl)}" target="_blank" rel="noreferrer">Verify on Letterboxd ↗</a>
              <button type="button" class="btn btn-sm" id="bannerOpenCookieBtn">Set Local Cookie</button>
            </div>
          `;
          els.challengeBanner.classList.remove('hidden');
          document.getElementById('bannerOpenCookieBtn')?.addEventListener('click', () => {
            els.localCookieInput.value = getLocalLetterboxdCookie();
            els.localCookieModal.classList.remove('hidden');
          });
        }
      } else {
        const params = new URLSearchParams({
          page: String(state.page),
          limit: '24',
          q: state.q,
          category: state.category,
          live: 'false',
        });
        data = await fetch(`${API_BASE}/api/letterboxd/lists?${params}`).then((r) => r.json());
      }

      state.items = reset ? data.lists || [] : [...state.items, ...(data.lists || [])];
      state.hasMore = Boolean(data.hasMore);
      const modeNote = data.mode ? ` · mode: ${data.mode}` : '';
      els.resultSummary.textContent = `Showing ${state.items.length} of ${data.total ?? state.items.length} lists${modeNote}`;
      renderListsGrid();
    } else {
      const params = new URLSearchParams({
        page: String(state.page),
        limit: '24',
        q: state.q,
      });
      const data = await fetch(`${API_BASE}/api/letterboxd/films?${params}`).then((r) => r.json());
      state.items = reset ? data.films || [] : [...state.items, ...(data.films || [])];
      state.hasMore = Boolean(data.hasMore);
      els.resultSummary.textContent = `Showing ${state.items.length} of ${data.total ?? 0} stored films`;
      renderFilmsCacheGrid();
    }
  } catch (err) {
    const msg = err?.message || 'Failed to load items';
    showToast(`Search error: ${msg}`);
    if (reset) {
      els.cardsGrid.innerHTML = `<div class="detail-box"><p style="color:var(--danger);margin:0 0 10px 0;">${esc(msg)}</p><button type="button" class="btn btn-sm btn-primary" id="retryLoadBtn">Retry</button></div>`;
      document.getElementById('retryLoadBtn')?.addEventListener('click', () => loadItems(true));
      els.resultSummary.textContent = 'Error loading results';
    }
  } finally {
    if (els.heroSearchBtn) {
      els.heroSearchBtn.disabled = false;
      els.heroSearchBtn.textContent = 'Search Lists';
    }
    if (els.loadMoreBtn) {
      els.loadMoreBtn.disabled = false;
      els.loadMoreBtn.classList.toggle('hidden', !state.hasMore || Boolean(state.activeList));
    }
  }
}

function renderListsGrid() {
  els.listDetailView.classList.add('hidden');
  els.cardsGrid.classList.remove('hidden');

  if (!state.items.length) {
    els.cardsGrid.innerHTML = `<div style="color:var(--text-muted);padding:24px;">No lists found.</div>`;
    return;
  }

  els.cardsGrid.innerHTML = state.items
    .map((l) => {
      const synced = l.syncStatus === 'synced' && l.movieCount > 0;
      const movies = Array.isArray(l.movies) ? l.movies : [];
      const countText = synced ? `${l.movieCount} films` : `${l.expectedCount || '?'} films (pending)`;
      const collageSlots = Array.from({ length: 5 }, (_, idx) => {
        const m = movies[idx];
        const img = m ? posterImgUrl(m.poster_path) : '';
        if (img) {
          return `<div class="collage-slot"><img src="${esc(img)}" alt="${esc(m.title || '')}" loading="lazy" /></div>`;
        }
        return `<div class="collage-slot empty">${idx === 2 && !synced ? '…' : ''}</div>`;
      }).join('');

      return `
        <article class="card" data-list-slug="${esc(l.slug)}" data-list-url="${esc(l.url || '')}">
          <div class="collage-strip">${collageSlots}</div>
          <div class="card-top">
            <h4 class="card-title">${esc(l.name)}</h4>
            <span class="badge ${synced ? 'synced' : 'pending'}">${synced ? 'Synced' : 'Pending'}</span>
          </div>
          <div class="card-meta" style="align-items:center;">
            <span class="dots" style="transform:scale(0.85);"><span class="dot orange"></span><span class="dot green"></span><span class="dot blue"></span></span>
            <span><strong>@${esc(l.owner || 'letterboxd')}</strong> · ${esc(countText)}</span>
          </div>
          <div class="card-meta">
            <span class="badge">${esc(l.category || 'List')}</span>
          </div>
          <div class="card-foot">
            <span>${esc(l.slug)}</span>
            <span>${l.lastSyncedAt ? new Date(l.lastSyncedAt).toLocaleDateString() : 'Click to scrape'}</span>
          </div>
        </article>
      `;
    })
    .join('');
}

function renderFilmsCacheGrid() {
  els.listDetailView.classList.add('hidden');
  els.cardsGrid.classList.remove('hidden');

  if (!state.items.length) {
    els.cardsGrid.innerHTML = `<div style="color:var(--text-muted);padding:24px;">No films stored yet.</div>`;
    return;
  }

  els.cardsGrid.innerHTML = state.items
    .map((f) => {
      const img = posterImgUrl(f.poster_path);
      return `
        <article class="film-card" data-film-slug="${esc(f.slug)}">
          ${img ? `<img class="film-poster" src="${esc(img)}" alt="${esc(f.title)}" loading="lazy" />` : ''}
          <div style="font-weight:600;">${esc(f.title)} ${f.releaseYear ? `(${f.releaseYear})` : ''}</div>
          <div class="card-meta">
            ${f.tmdbId ? `<span class="badge tmdb">TMDB:${f.tmdbId}</span>` : ''}
            ${f.imdbId ? `<span class="badge imdb">${esc(f.imdbId)}</span>` : ''}
            ${f.letterboxdRating ? `<span class="badge">★ ${f.letterboxdRating}</span>` : ''}
          </div>
          <div style="font-size:12px;color:var(--text-muted);">${esc(f.director || 'Unknown director')}${f.runtime ? ` · ${f.runtime}m` : ''}</div>
          <div style="font-size:11px;color:var(--text-dim);font-family:var(--mono);">${esc(f.slug)}</div>
        </article>
      `;
    })
    .join('');
}

async function openListDetail(slug, fallbackUrl = '') {
  els.cardsGrid.classList.add('hidden');
  els.loadMoreBtn.classList.add('hidden');
  els.listDetailView.classList.remove('hidden');
  els.listDetailView.innerHTML = `<div class="detail-box">Loading / syncing <code>${esc(slug)}</code> in real time...</div>`;

  try {
    const res = await fetch(`${API_BASE}/api/letterboxd/lists/${encodeURIComponent(slug)}`);
    let doc = await res.json();
    if (res.status === 404 && fallbackUrl) {
      const scraped = await client.scrapeOrRefreshList(fallbackUrl, { category: 'Live Letterboxd Search', resolveLimit: 5 });
      doc = scraped.list;
    } else if (doc.error || doc.detail) {
      throw new Error(doc.error || doc.detail);
    }
    state.activeList = doc;
    state.rawListJson = false;
    renderListDetail();
    loadStatsAndCategories();
  } catch (err) {
    els.listDetailView.innerHTML = `<div class="detail-box"><p style="color:var(--danger)">${esc(err.message)}</p><button class="btn btn-sm" id="backToListsBtn">Back</button></div>`;
  }
}

function renderListDetail() {
  const l = state.activeList;
  if (!l) return;
  const movies = Array.isArray(l.movies) ? l.movies : [];

  const metaFields = [
    ['slug', l.slug],
    ['listSlug', l.listSlug],
    ['shortSlug', l.shortSlug],
    ['owner', l.owner],
    ['category', l.category],
    ['syncStatus', l.syncStatus],
    ['movieCount', l.movieCount],
    ['expectedCount', l.expectedCount ?? '—'],
    ['pagesScraped', l.pagesScraped ?? '—'],
    ['lastSyncedAt', fmtDate(l.lastSyncedAt)],
    ['updatedAt', fmtDate(l.updatedAt)],
    ['createdAt', fmtDate(l.createdAt)],
  ];

  els.listDetailView.innerHTML = `
    <div class="detail-box">
      <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:12px;flex-wrap:wrap;">
        <div>
          <button type="button" class="btn btn-sm" id="backToListsBtn">← All Lists</button>
          <h2 style="margin:12px 0 4px 0;">${esc(l.name)}</h2>
          <div style="font-size:13px;color:var(--text-muted);">
            By <strong>@${esc(l.owner)}</strong> · <a href="${esc(l.url)}" target="_blank" rel="noreferrer">${esc(l.url)}</a>
          </div>
        </div>
        <div class="row-gap">
          <button type="button" class="btn btn-primary btn-sm" id="refreshListBtn">↻ Refresh Real-Time</button>
          <button type="button" class="btn btn-sm" id="toggleRawJsonBtn">${state.rawListJson ? 'Hide' : 'Show'} Raw JSON</button>
        </div>
      </div>

      ${l.banner ? `<div class="detail-hero" style="margin-top:14px;"><img class="detail-banner" src="${esc(l.banner)}" alt="banner" /><div class="detail-hero-fade"></div></div>` : ''}
      ${l.description ? `<p style="color:var(--text-muted);margin:12px 0 0 0;">${esc(l.description)}</p>` : ''}

      <div class="meta-table">
        ${metaFields.map(([k, v]) => `<div class="meta-cell"><div class="meta-label">${esc(k)}</div><div class="meta-val">${esc(v)}</div></div>`).join('')}
      </div>

      ${state.rawListJson ? `<pre class="json-box">${esc(JSON.stringify(l, null, 2))}</pre>` : ''}

      <h3 style="margin:18px 0 8px 0;">Films (${movies.length}) — click any film for complete metadata</h3>
      <div class="films-grid">
        ${movies
          .map((m, i) => {
            const img = posterImgUrl(m.poster_path);
            return `
              <div class="film-card" data-film-slug="${esc(m.letterboxdSlug)}">
                ${img ? `<img class="film-poster" src="${esc(img)}" alt="${esc(m.title)}" loading="lazy" />` : ''}
                <div style="font-weight:600;font-size:13.5px;">#${m.position || i + 1} ${esc(m.title)}</div>
                <div class="card-meta">
                  ${m.tmdbId ? `<span class="badge tmdb">TMDB:${m.tmdbId}</span>` : '<span class="badge">No TMDB</span>'}
                  ${m.imdb_id ? `<span class="badge imdb">${esc(m.imdb_id)}</span>` : ''}
                  ${m.letterboxd_rating ? `<span class="badge">LB ★${m.letterboxd_rating}</span>` : ''}
                  ${m.owner_rating ? `<span class="badge">List ★${m.owner_rating}</span>` : ''}
                </div>
                <div style="font-size:11px;color:var(--text-dim);font-family:var(--mono);">${esc(m.letterboxdSlug)}</div>
              </div>
            `;
          })
          .join('')}
      </div>
    </div>
  `;
}

async function openFilmModal(filmSlug) {
  if (!filmSlug) return;
  state.activeFilmSlug = filmSlug;
  els.filmModal.classList.remove('hidden');
  els.filmModalTitle.textContent = filmSlug;
  els.filmModalBody.innerHTML = `<div style="color:var(--text-muted);">Loading full film metadata...</div>`;

  try {
    const f = await fetch(`${API_BASE}/api/letterboxd/films/${encodeURIComponent(filmSlug)}`).then((r) => r.json());
    renderFilmModal(f);
  } catch (err) {
    els.filmModalBody.innerHTML = `<div style="color:var(--danger);">${esc(err.message)}</div>`;
  }
}

function renderFilmModal(f) {
  els.filmModalTitle.textContent = `${f.title || f.slug}${f.releaseYear ? ` (${f.releaseYear})` : ''}`;
  const fields = [
    ['slug', f.slug],
    ['tmdbId', f.tmdbId ?? '—'],
    ['imdbId', f.imdbId || '—'],
    ['releaseYear', f.releaseYear ?? '—'],
    ['release_date', f.release_date || '—'],
    ['director', f.director || '—'],
    ['runtime', f.runtime ? `${f.runtime} mins` : '—'],
    ['letterboxdRating', f.letterboxdRating ?? '—'],
    ['vote_average', f.vote_average ?? '—'],
    ['genres', Array.isArray(f.genres) && f.genres.length ? f.genres.join(', ') : '—'],
    ['filmUrl', f.filmUrl || '—'],
    ['updatedAt', fmtDate(f.updatedAt)],
  ];

  els.filmModalBody.innerHTML = `
    ${f.overview ? `<p style="color:var(--text-muted);margin-top:0;">${esc(f.overview)}</p>` : ''}
    <div class="meta-table">
      ${fields.map(([k, v]) => `<div class="meta-cell"><div class="meta-label">${esc(k)}</div><div class="meta-val">${esc(v)}</div></div>`).join('')}
    </div>
    <h4 style="margin:12px 0 6px 0;font-size:12px;color:var(--text-dim);">RAW FILM DOCUMENT</h4>
    <pre class="json-box">${esc(JSON.stringify(f, null, 2))}</pre>
  `;
}

// Event Listeners
els.mobileMenuBtn?.addEventListener('click', openSidebar);
els.sidebarCloseBtn?.addEventListener('click', closeSidebar);
els.sidebarBackdrop?.addEventListener('click', closeSidebar);

els.heroSearchForm.addEventListener('submit', (e) => {
  e.preventDefault();
  closeSidebar();
  state.q = els.heroSearchInput.value.trim();
  els.searchInput.value = state.q;
  state.tab = 'lists';
  els.tabListsBtn.classList.add('active');
  els.tabFilmsBtn.classList.remove('active');
  loadItems(true);
});

els.localCookieBtn.addEventListener('click', () => {
  els.localCookieInput.value = getLocalLetterboxdCookie();
  els.localCookieModal.classList.remove('hidden');
});
els.localCookieCloseBtn.addEventListener('click', () => els.localCookieModal.classList.add('hidden'));
els.localCookieModal.addEventListener('click', (e) => {
  if (e.target === els.localCookieModal) els.localCookieModal.classList.add('hidden');
});
els.saveLocalCookieBtn.addEventListener('click', () => {
  setLocalLetterboxdCookie(els.localCookieInput.value);
  els.localCookieModal.classList.add('hidden');
  showToast('Saved local cookie in browser');
});
els.clearLocalCookieBtn.addEventListener('click', () => {
  setLocalLetterboxdCookie('');
  els.localCookieInput.value = '';
  showToast('Cleared local cookie');
});

els.searchInput.addEventListener('input', () => {
  clearTimeout(els.searchInput._t);
  els.searchInput._t = setTimeout(() => {
    state.q = els.searchInput.value.trim();
    els.heroSearchInput.value = state.q;
    loadItems(true);
  }, 260);
});

els.categoryList.addEventListener('click', (e) => {
  const btn = e.target.closest('[data-cat]');
  if (!btn) return;
  closeSidebar();
  state.category = btn.dataset.cat;
  state.tab = 'lists';
  els.tabListsBtn.classList.add('active');
  els.tabFilmsBtn.classList.remove('active');
  loadStatsAndCategories();
  loadItems(true);
});

els.tabListsBtn.addEventListener('click', () => {
  state.tab = 'lists';
  els.tabListsBtn.classList.add('active');
  els.tabFilmsBtn.classList.remove('active');
  loadItems(true);
});

els.tabFilmsBtn.addEventListener('click', () => {
  state.tab = 'films';
  els.tabFilmsBtn.classList.add('active');
  els.tabListsBtn.classList.remove('active');
  loadItems(true);
});

els.loadMoreBtn.addEventListener('click', () => {
  state.page++;
  loadItems(false);
});

els.cardsGrid.addEventListener('click', (e) => {
  const listCard = e.target.closest('[data-list-slug]');
  if (listCard) return openListDetail(listCard.dataset.listSlug, listCard.dataset.listUrl || '');
  const filmCard = e.target.closest('[data-film-slug]');
  if (filmCard) return openFilmModal(filmCard.dataset.filmSlug);
});

els.listDetailView.addEventListener('click', async (e) => {
  if (e.target.id === 'backToListsBtn') {
    state.activeList = null;
    els.listDetailView.classList.add('hidden');
    els.cardsGrid.classList.remove('hidden');
    els.loadMoreBtn.classList.toggle('hidden', !state.hasMore);
    return;
  }
  if (e.target.id === 'toggleRawJsonBtn') {
    state.rawListJson = !state.rawListJson;
    renderListDetail();
    return;
  }
  if (e.target.id === 'refreshListBtn' && state.activeList) {
    e.target.disabled = true;
    e.target.textContent = 'Refreshing...';
    try {
      const res = await fetch(`${API_BASE}/api/letterboxd/lists/${encodeURIComponent(state.activeList.slug)}/refresh`, { method: 'POST' }).then((r) => r.json());
      if (res.error) throw new Error(res.error);
      state.activeList = res.list;
      renderListDetail();
      loadStatsAndCategories();
      showToast(`Refreshed: ${res.diff.movieCount} films (+${res.diff.addedCount} / -${res.diff.removedCount})`);
    } catch (err) {
      showToast(`Refresh failed: ${err.message}`);
    }
    return;
  }
  const filmCard = e.target.closest('[data-film-slug]');
  if (filmCard) openFilmModal(filmCard.dataset.filmSlug);
});

els.scrapeForm.addEventListener('submit', async (e) => {
  e.preventDefault();
  closeSidebar();
  const url = els.scrapeUrlInput.value.trim();
  const category = els.scrapeCatInput.value.trim();
  if (!url) return;
  els.scrapeBtn.disabled = true;
  els.scrapeBtn.textContent = 'Scraping...';
  try {
    const res = await client.scrapeOrRefreshList(url, { category });
    showToast(`Scraped "${res.list.name}" (${res.diff.movieCount} films)`);
    els.scrapeUrlInput.value = '';
    await loadStatsAndCategories();
    await loadItems(true);
    openListDetail(res.list.slug);
  } catch (err) {
    showToast(`Error: ${err.message}`);
  } finally {
    els.scrapeBtn.disabled = false;
    els.scrapeBtn.textContent = 'Scrape & Store Now';
  }
});

async function triggerCuratedSync(limit, resolveLimit = 5) {
  const res = await fetch(`${API_BASE}/api/letterboxd/sync/pending`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ limit, resolveLimit }),
  }).then((r) => r.json());
  if (res.job) {
    els.sseDrawer.classList.remove('hidden');
    showToast(`Started ${resolveLimit ? 'fast ' : ''}sync job (${res.job.total} lists)`);
  } else {
    showToast('All pending lists are already synced!');
  }
}

els.sync5Btn.addEventListener('click', () => triggerCuratedSync(5, 5));
els.syncAllBtn.addEventListener('click', () => triggerCuratedSync(0, 5));
els.syncFullBtn.addEventListener('click', () => triggerCuratedSync(0, 0));

function buildCollectorSnippet() {
  return `(async () => {
  if (!location.hostname.includes('letterboxd.com')) {
    alert('Please open https://letterboxd.com and run this in THAT tab Console!');
    return;
  }
  const API = ${JSON.stringify(location.origin)};
  const dirs = [
    { user: 'official', base: '/official/lists/', start: 1, end: 45, cat: 'Official Lists' },
    { user: 'crew', base: '/crew/lists/', start: 1, end: 83, cat: 'Crew Lists' },
    { user: 'vampren', base: '/vampren/lists/', start: 1, end: 3, cat: 'User Lists' },
    { user: 'oscars', base: '/oscars/lists/', start: 1, end: 6, cat: 'Award Winners' },
    { user: 'festival_cannes', base: '/festival_cannes/lists/', start: 1, end: 2, cat: 'Award Winners' },
    { user: 'bafta', base: '/bafta/lists/', start: 1, end: 20, cat: 'Award Winners' },
    { user: 'edd_gosbender', base: '/edd_gosbender/lists/', start: 1, end: 30, cat: 'Award Winners' },
    { user: 'steffensneil11', base: '/steffensneil11/lists/', start: 1, end: 20, cat: 'Award Winners' },
    { user: '000_leo', base: '/000_leo/lists/', start: 1, end: 50, cat: 'Award Winners' }
  ];
  const allLists = [];
  let directPushOk = true;
  const parser = new DOMParser();
  const sleep = (ms) => new Promise((ok) => setTimeout(ok, ms));

  async function postWithRetry(path, payload) {
    for (let attempt = 1; attempt <= 3; attempt++) {
      try {
        const r = await fetch(API + path, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(payload)
        });
        if (!r.ok) throw new Error('HTTP ' + r.status);
        return await r.json();
      } catch (e) {
        if (attempt === 3) throw e;
        await sleep(1200 * attempt);
      }
    }
  }

  // STAGE 1: Collect list links + 5 card poster images for every user into collection "lists-only"
  for (const d of dirs) {
    let userCount = 0;
    for (let p = d.start; p <= d.end; p++) {
      const url = p === 1 ? d.base : d.base + 'page/' + p + '/';
      const resp = await fetch(url);
      if (!resp.ok) { console.warn('Stopped', url, resp.status); break; }
      const doc = parser.parseFromString(await resp.text(), 'text/html');
      const pageItems = [];
      const seen = new Set();
      doc.querySelectorAll('section.list-set, article.list-summary, li.list-summary').forEach((el) => {
        const a = el.querySelector('h2 a[href*="/list/"], h3 a[href*="/list/"], a.list-link[href*="/list/"], a[href*="/list/"]');
        if (!a) return;
        const absUrl = new URL(a.getAttribute('href'), 'https://letterboxd.com').href;
        if (seen.has(absUrl)) return;
        seen.add(absUrl);
        const ownerEl = el.querySelector('.attribution a.owner, a.owner, .owner a, .name');
        const cntTxt = (el.querySelector('.value, .film-count')?.textContent || '').replace(/,/g, '');
        const m = cntTxt.match(/(\\d+)/);
        const descEl = el.querySelector('.body-text, .list-description');
        const previewImages = [];
        const previewPosters = [];
        el.querySelectorAll('.poster-list img, .film-poster img, img').forEach((img) => {
          if (previewImages.length >= 5) return;
          const srcsetUrl = (img.getAttribute('srcset') || '').split(',')[0]?.trim().split(' ')[0] || '';
          const src = (img.getAttribute('src') || img.getAttribute('data-src') || srcsetUrl || '').trim();
          if (!src || src.includes('empty-poster') || src.includes('avatar') || src.includes('/static/')) return;
          if (previewImages.includes(src)) return;
          previewImages.push(src);
          const wrap = img.closest('[data-film-slug], [data-target-link]');
          previewPosters.push({
            title: (img.getAttribute('alt') || '').trim(),
            filmSlug: wrap?.getAttribute('data-film-slug') || '',
            posterUrl: src
          });
        });
        pageItems.push({
          name: a.textContent.trim(),
          url: absUrl,
          owner: ownerEl ? ownerEl.textContent.trim() : d.user,
          directoryUser: d.user,
          movieCount: m ? Number(m[1]) : 0,
          description: descEl ? descEl.textContent.trim() : '',
          previewImages,
          previewPosters,
          sourcePageUrl: 'https://letterboxd.com' + url,
          category: d.cat
        });
      });
      if (!pageItems.length) break;
      allLists.push(...pageItems);
      userCount += pageItems.length;
      if (directPushOk) {
        try {
          const j = await postWithRetry('/api/letterboxd/lists-only/ingest', {
            items: pageItems, directoryUser: d.user, category: d.cat, sourceUrl: 'https://letterboxd.com' + url
          });
          console.log('[lists-only]', d.user, 'p' + p, '-> items:', j.discovered, 'new:', j.upserted, 'dbTotal:', j.totalStored);
          await sleep(120);
        } catch (err) {
          directPushOk = false;
          console.warn('Direct push paused (will download JSON at end):', err.message);
        }
      } else {
        console.log('[collected]', d.user, 'p' + p, '-> items:', pageItems.length, 'runningTotal:', allLists.length);
      }
      if (!doc.querySelector('a.next')) break;
    }
    console.log('=== Finished user:', d.user, 'lists found:', userCount, '===');
  }

  // STAGE 2: Once ALL lists-only are stored, populate every list into letterboxd_lists + letterboxd_films
  if (!directPushOk && allLists.length) {
    const blob = new Blob([JSON.stringify(allLists, null, 2)], { type: 'application/json' });
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = 'letterboxd_lists_only.json';
    a.click();
    console.log('Downloaded letterboxd_lists_only.json (' + allLists.length + ' lists). Upload it in your UI to save into lists-only!');
  } else {
    console.log('STAGE 1 COMPLETE (' + allLists.length + ' lists in lists-only). Starting Stage 2 populate...');
    const popRes = await postWithRetry('/api/letterboxd/lists-only/populate', { limit: 0, resolveLimit: 5 });
    console.log('STAGE 2 POPULATE STARTED:', popRes);
  }
})();`;
}

els.openCollectorBtn.addEventListener('click', () => {
  closeSidebar();
  els.collectorCode.textContent = buildCollectorSnippet();
  els.collectorModal.classList.remove('hidden');
});
els.collectorCloseBtn.addEventListener('click', () => els.collectorModal.classList.add('hidden'));
els.collectorModal.addEventListener('click', (e) => {
  if (e.target === els.collectorModal) els.collectorModal.classList.add('hidden');
});
els.copyCollectorBtn.addEventListener('click', () => {
  navigator.clipboard.writeText(els.collectorCode.textContent || '');
  showToast('Browser collector script copied');
});
els.uploadDiscoveredInput.addEventListener('change', async (e) => {
  const file = e.target.files?.[0];
  if (!file) return;
  try {
    const lists = JSON.parse(await file.text());
    const isListsOnly = file.name.includes('lists_only') || (Array.isArray(lists) && lists[0]?.previewImages);
    const endpoint = isListsOnly ? '/api/letterboxd/lists-only/ingest' : '/api/letterboxd/ingest/json';
    const payload = isListsOnly ? { items: lists } : { lists, autoScrape: true, resolveLimit: 5 };
    const res = await fetch(`${API_BASE}${endpoint}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }).then((r) => r.json());
    els.collectorModal.classList.add('hidden');
    if (isListsOnly) {
      showToast(`Stored ${res.discovered} lists into lists-only (${res.upserted} new, total ${res.totalStored})`);
    } else {
      els.sseDrawer.classList.remove('hidden');
      showToast(`Imported ${res.discovered} lists (${res.upserted} new) — scraping started!`);
    }
    loadStatsAndCategories();
    loadItems(true);
  } catch (err) {
    showToast(`Upload failed: ${err.message}`);
  } finally {
    e.target.value = '';
  }
});

els.dirCrawlForm.addEventListener('submit', async (e) => {
  e.preventDefault();
  const [baseUrl, startStr, endStr, category] = els.dirPresetSelect.value.split('|');
  els.dirCrawlBtn.disabled = true;
  els.dirCrawlBtn.textContent = 'Crawling...';
  try {
    const res = await fetch(`${API_BASE}/api/letterboxd/crawl/directory`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        baseUrl,
        startPage: Number(startStr),
        endPage: Number(endStr),
        category,
        autoScrape: true,
        cookie: els.dirCookieInput.value.trim(),
      }),
    }).then((r) => r.json());
    if (res.cloudflareBlocked && res.pagesCrawled === 0) {
      showToast('Cloudflare blocked directory page — paste cf_clearance cookie or use /api/letterboxd/ingest/html');
    } else {
      showToast(`Discovered ${res.totalDiscovered} lists (${res.pagesCrawled} pages)`);
      loadStatsAndCategories();
      loadItems(true);
    }
  } finally {
    els.dirCrawlBtn.disabled = false;
    els.dirCrawlBtn.textContent = 'Crawl & Scrape All';
  }
});

els.tmdbForm.addEventListener('submit', async (e) => {
  e.preventDefault();
  const id = els.tmdbInput.value.trim();
  if (!id) return;
  const res = await client.lookupTmdbMapping(id);
  if (res.mapped) {
    els.tmdbResult.innerHTML = `Mapped: <a href="#" id="openMappedFilm">${esc(res.letterboxdSlug)}</a> (${esc(res.film?.title || '')})`;
    document.getElementById('openMappedFilm')?.addEventListener('click', (ev) => {
      ev.preventDefault();
      openFilmModal(res.letterboxdSlug);
    });
  } else {
    els.tmdbResult.innerHTML = `Not cached yet. Client redirect: <a href="${esc(res.clientLookupUrl)}" target="_blank" rel="noreferrer">${esc(res.clientLookupUrl)}</a>`;
  }
});

els.filmCloseBtn.addEventListener('click', () => els.filmModal.classList.add('hidden'));
els.filmModal.addEventListener('click', (e) => {
  if (e.target === els.filmModal) els.filmModal.classList.add('hidden');
});
els.filmRefreshBtn.addEventListener('click', async () => {
  if (!state.activeFilmSlug) return;
  els.filmRefreshBtn.disabled = true;
  try {
    const f = await fetch(`${API_BASE}/api/letterboxd/films/${encodeURIComponent(state.activeFilmSlug)}?refresh=true`).then((r) => r.json());
    renderFilmModal(f);
    showToast('Film metadata refreshed');
  } finally {
    els.filmRefreshBtn.disabled = false;
  }
});

// SSE Realtime Feed
els.toggleSseBtn.addEventListener('click', () => els.sseDrawer.classList.toggle('hidden'));
els.clearSseBtn.addEventListener('click', () => (els.sseLog.innerHTML = ''));

function appendSse(name, payload) {
  const div = document.createElement('div');
  div.className = 'sse-item';
  div.innerHTML = `<strong style="color:var(--lb-green)">${esc(name)}</strong> <span style="color:var(--text-dim)">${new Date().toLocaleTimeString()}</span><div style="color:var(--text-muted);margin-top:2px;">${esc(JSON.stringify(payload.data || payload))}</div>`;
  els.sseLog.prepend(div);
  while (els.sseLog.children.length > 40) els.sseLog.lastChild.remove();
}

client.subscribeEvents({
  connected: (p) => appendSse('connected', p),
  'list:progress': (p) => appendSse('list:progress', p),
  'list:updated': (p) => {
    appendSse('list:updated', p);
    loadStatsAndCategories();
    if (!state.activeList) loadItems(true);
  },
  'job:started': (p) => appendSse('job:started', p),
  'job:progress': (p) => appendSse('job:progress', p),
  'job:completed': (p) => {
    appendSse('job:completed', p);
    loadStatsAndCategories();
    loadItems(true);
    showToast(`Bulk job completed (${p.data?.succeeded || 0}/${p.data?.total || 0})`);
  },
});

// Initial load
loadStatsAndCategories();
loadItems(true);
