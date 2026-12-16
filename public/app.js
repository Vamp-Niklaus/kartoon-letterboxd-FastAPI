import {
  createLetterboxdSDK,
  getLocalLetterboxdCookie,
  setLocalLetterboxdCookie,
} from '/sdk/letterboxd-sdk.js';

const sdk = createLetterboxdSDK();

const state = {
  directoryUser: '',
  q: '',
  curated: { page: 1, total: 0, hasMore: false, lists: [] },
  live: { page: 1, total: 0, hasMore: false, mode: '', lists: [] },
  activeListMeta: null,
  activeListData: null,
  listPage: 1,
};

const els = {
  statLists: document.getElementById('statLists'),
  heroSearchForm: document.getElementById('heroSearchForm'),
  heroSearchInput: document.getElementById('heroSearchInput'),
  clearSearchBtn: document.getElementById('clearSearchBtn'),
  heroSearchBtn: document.getElementById('heroSearchBtn'),
  userPills: document.getElementById('userPills'),
  challengeBanner: document.getElementById('challengeBanner'),
  listDetailView: document.getElementById('listDetailView'),
  browseFeedView: document.getElementById('browseFeedView'),
  liveSection: document.getElementById('liveSection'),
  liveSummary: document.getElementById('liveSummary'),
  liveGrid: document.getElementById('liveGrid'),
  loadMoreLiveBtn: document.getElementById('loadMoreLiveBtn'),
  curatedSection: document.getElementById('curatedSection'),
  curatedSectionTitle: document.getElementById('curatedSectionTitle'),
  curatedSummary: document.getElementById('curatedSummary'),
  curatedGrid: document.getElementById('curatedGrid'),
  loadMoreCuratedBtn: document.getElementById('loadMoreCuratedBtn'),
  filmModal: document.getElementById('filmModal'),
  filmModalTitle: document.getElementById('filmModalTitle'),
  filmModalBody: document.getElementById('filmModalBody'),
  filmCloseBtn: document.getElementById('filmCloseBtn'),
  localCookieBtn: document.getElementById('localCookieBtn'),
  localCookieModal: document.getElementById('localCookieModal'),
  localCookieCloseBtn: document.getElementById('localCookieCloseBtn'),
  localCookieInput: document.getElementById('localCookieInput'),
  saveLocalCookieBtn: document.getElementById('saveLocalCookieBtn'),
  clearLocalCookieBtn: document.getElementById('clearLocalCookieBtn'),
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

function renderChallengeBanner(url, reason = 'Letterboxd verification needed') {
  els.challengeBanner.innerHTML = `
    <div>
      <strong>${esc(reason)}</strong>
      <span style="font-size:12.5px;opacity:0.9;"> Complete verification directly on Letterboxd, then set Cookie if on a web browser.</span>
    </div>
    <div class="row-gap">
      <a class="btn btn-sm btn-primary" href="${esc(url)}" target="_blank" rel="noreferrer">Verify on Letterboxd ↗</a>
      <button type="button" class="btn btn-sm" id="bannerCookieBtn">Set Cookie</button>
    </div>
  `;
  els.challengeBanner.classList.remove('hidden');
  document.getElementById('bannerCookieBtn')?.addEventListener('click', () => {
    els.localCookieInput.value = getLocalLetterboxdCookie();
    els.localCookieModal.classList.remove('hidden');
  });
}

async function loadUserPills() {
  try {
    const res = await sdk.getCurators();
    const cats = res.categories || [];
    const totalRendered = cats.reduce((sum, c) => sum + (c.renderedLists || 0), 0);
    const totalAll = cats.reduce((sum, c) => sum + (c.totalLists || 0), 0);
    els.statLists.textContent = `${totalRendered.toLocaleString()} / ${totalAll.toLocaleString()}`;

    const visibleCats = cats.filter((c) => (c.renderedLists || 0) > 0 || c.category === state.directoryUser);
    els.userPills.innerHTML = [
      `<button type="button" class="user-pill ${state.directoryUser === '' ? 'active' : ''}" data-user="">
        <span>All Rendered</span><span class="count">${totalRendered}</span>
      </button>`,
      ...visibleCats.map(
        (c) => `<button type="button" class="user-pill ${state.directoryUser === c.category ? 'active' : ''}" data-user="${esc(c.category)}">
          <span>@${esc(c.category)}</span><span class="count">${c.renderedLists || 0}</span>
        </button>`
      ),
    ].join('');
  } catch (err) {
    console.warn('Curator pills failed:', err);
  }
}

function renderCardHtml(l, sectionKey, idx) {
  const imgs = Array.isArray(l.previewImages) ? l.previewImages.slice(0, 5) : [];
  const collageHtml = imgs.length
    ? `<div class="collage-strip">${Array.from({ length: 5 }, (_, i) =>
        imgs[i]
          ? `<div class="collage-slot"><img src="${esc(imgs[i])}" alt="" loading="lazy" /></div>`
          : `<div class="collage-slot"></div>`
      ).join('')}</div>`
    : '';

  const countText = l.expectedCount ? `${l.expectedCount.toLocaleString()} films` : 'Collection';
  const isLive = l.source === 'letterboxd-live';

  return `
    <article class="card" data-section="${esc(sectionKey)}" data-list-idx="${idx}">
      ${collageHtml}
      <h4 class="card-title">${esc(l.name)}</h4>
      <div class="card-meta">
        <span class="dots" style="transform:scale(0.82);"><span class="dot orange"></span><span class="dot green"></span><span class="dot blue"></span></span>
        <span class="card-owner">@${esc(l.owner)}</span>
        <span>· ${esc(countText)}</span>
        ${isLive ? '<span class="badge live">Live</span>' : `<span class="badge">${esc(l.directoryUser || l.category || 'Catalog')}</span>`}
      </div>
      ${l.description ? `<p class="card-desc">${esc(l.description)}</p>` : ''}
      <div class="card-foot">
        <span class="card-slug">${esc(l.slug || l.url)}</span>
        <span class="card-open">Open →</span>
      </div>
    </article>
  `;
}

function renderSections() {
  const isSearching = Boolean(state.q);
  els.listDetailView.classList.add('hidden');
  els.browseFeedView.classList.remove('hidden');

  if (isSearching) {
    // When searching, show ONLY live rendered Letterboxd search results (no lists-only cards).
    els.liveSection.classList.remove('hidden');
    els.curatedSection.classList.add('hidden');
    els.userPills.classList.add('hidden');

    els.liveSummary.textContent = state.live.lists.length
      ? `${state.live.lists.length} rendered results · ${state.live.mode || 'live'}`
      : state.live.error
        ? `Live unavailable (${state.live.error})`
        : '0 rendered live matches';

    els.liveGrid.innerHTML = state.live.lists.length
      ? state.live.lists.map((l, i) => renderCardHtml(l, 'live', i)).join('')
      : `<div style="color:var(--text-muted);padding:14px;">No rendered Letterboxd search results found for this query.</div>`;
    els.loadMoreLiveBtn.classList.toggle('hidden', !state.live.hasMore);
    return;
  }

  // Default home view: show ONLY properly poster-rendered `lists-only` cards.
  els.liveSection.classList.add('hidden');
  els.curatedSection.classList.remove('hidden');
  els.userPills.classList.remove('hidden');

  els.curatedSectionTitle.textContent = 'Curated Collections (lists-only)';
  const curatedTotal = state.curated.total ? state.curated.total.toLocaleString() : state.curated.lists.length;
  els.curatedSummary.textContent = `Showing ${state.curated.lists.length} of ${curatedTotal} rendered lists${state.directoryUser ? ` · @${state.directoryUser}` : ''}`;

  els.curatedGrid.innerHTML = state.curated.lists.length
    ? state.curated.lists.map((l, i) => renderCardHtml(l, 'curated', i)).join('')
    : `<div style="color:var(--text-muted);padding:16px;">No poster-rendered lists yet for this filter.</div>`;
  els.loadMoreCuratedBtn.classList.toggle('hidden', !state.curated.hasMore);
}

async function runSearchOrBrowse(reset = true) {
  if (reset) {
    state.curated = { page: 1, total: 0, hasMore: false, lists: [] };
    state.live = { page: 1, total: 0, hasMore: false, mode: '', lists: [] };
    state.activeListMeta = null;
    state.activeListData = null;
    els.listDetailView.classList.add('hidden');
    els.browseFeedView.classList.remove('hidden');
    els.challengeBanner.classList.add('hidden');

    if (state.q) {
      els.curatedSection.classList.add('hidden');
      els.userPills.classList.add('hidden');
      els.liveSection.classList.remove('hidden');
      els.liveGrid.innerHTML = `<div style="color:var(--text-muted);padding:18px;">Searching Letterboxd &amp; rendering posters...</div>`;
    } else {
      els.liveSection.classList.add('hidden');
      els.curatedSection.classList.remove('hidden');
      els.userPills.classList.remove('hidden');
      els.curatedGrid.innerHTML = `<div style="color:var(--text-muted);padding:18px;">Loading lists-only catalog...</div>`;
    }
  }

  els.clearSearchBtn.classList.toggle('hidden', !state.q);
  els.heroSearchBtn.disabled = true;
  els.heroSearchBtn.textContent = state.q ? 'Searching...' : 'Loading...';

  try {
    if (state.q) {
      const liveRes = await sdk.searchLiveOnly(state.q, { page: 1, limit: 24 });
      const renderedOnly = (liveRes.lists || []).filter((l) => Array.isArray(l.previewImages) && l.previewImages.length > 0);
      state.live = {
        ...liveRes,
        page: 1,
        lists: renderedOnly,
      };
      if (liveRes.challengeRequired && liveRes.challengeUrl) {
        renderChallengeBanner(liveRes.challengeUrl, `Live verification needed for "${state.q}"`);
      }
    } else {
      const curatedRes = await sdk.browseCatalog({
        page: 1,
        limit: 24,
        directoryUser: state.directoryUser,
        onlyRendered: true,
      });
      state.curated = {
        ...curatedRes,
        page: 1,
        lists: (curatedRes.lists || []).filter((l) => Array.isArray(l.previewImages) && l.previewImages.length > 0),
      };
    }
    renderSections();
  } catch (err) {
    showToast(err?.message || 'Request failed');
    if (state.q) {
      els.liveGrid.innerHTML = `<div class="detail-box"><p style="color:var(--danger);margin:0 0 10px 0;">${esc(err?.message || 'Search failed')}</p><button type="button" class="btn btn-sm btn-primary" id="retryLiveBtn">Retry</button></div>`;
      document.getElementById('retryLiveBtn')?.addEventListener('click', () => runSearchOrBrowse(true));
    }
  } finally {
    els.heroSearchBtn.disabled = false;
    els.heroSearchBtn.textContent = 'Search Lists';
  }
}

async function loadMoreCurated() {
  els.loadMoreCuratedBtn.disabled = true;
  try {
    const nextPage = state.curated.page + 1;
    const res = await sdk.browseCatalog({
      page: nextPage,
      limit: 24,
      directoryUser: state.directoryUser,
      onlyRendered: true,
    });
    const rendered = (res.lists || []).filter((l) => Array.isArray(l.previewImages) && l.previewImages.length > 0);
    state.curated = {
      page: nextPage,
      total: res.total,
      hasMore: res.hasMore,
      lists: [...state.curated.lists, ...rendered],
    };
    renderSections();
  } catch (err) {
    showToast(err?.message || 'Failed to load more curated lists');
  } finally {
    els.loadMoreCuratedBtn.disabled = false;
  }
}

async function loadMoreLive() {
  if (!state.q) return;
  els.loadMoreLiveBtn.disabled = true;
  try {
    const nextPage = state.live.page + 1;
    const res = await sdk.searchLiveOnly(state.q, { page: nextPage, limit: 24 });
    const rendered = (res.lists || []).filter((l) => Array.isArray(l.previewImages) && l.previewImages.length > 0);
    state.live = {
      ...res,
      page: nextPage,
      lists: [...state.live.lists, ...rendered],
    };
    if (res.challengeRequired && res.challengeUrl) {
      renderChallengeBanner(res.challengeUrl, `Live verification needed for "${state.q}"`);
    }
    renderSections();
  } catch (err) {
    showToast(err?.message || 'Failed to load more live results');
  } finally {
    els.loadMoreLiveBtn.disabled = false;
  }
}

async function openListDetail(listMeta, page = 1) {
  state.activeListMeta = listMeta;
  state.listPage = page;
  els.browseFeedView.classList.add('hidden');
  els.listDetailView.classList.remove('hidden');

  if (page === 1) {
    state.activeListData = null;
    els.listDetailView.innerHTML = `<div class="detail-box">Loading <strong>${esc(listMeta.name)}</strong> dynamically from Letterboxd...</div>`;
  }

  try {
    const res = await sdk.openList(listMeta.url, { page });
    if (res.challengeRequired && res.challengeUrl) {
      renderChallengeBanner(res.challengeUrl, `Verification needed to open "${listMeta.name}"`);
      if (page === 1) {
        els.listDetailView.innerHTML = `<div class="detail-box"><p style="color:var(--warning);margin:0 0 12px 0;">Cloudflare verification required for this URL.</p><button type="button" class="btn btn-sm" id="backToListsBtn">← Back to Lists</button></div>`;
      }
      return;
    }

    if (page === 1) {
      state.activeListData = {
        ...res.list,
        title: res.list.title || listMeta.name,
        owner: res.list.owner || listMeta.owner,
        description: res.list.description || listMeta.description || '',
        items: res.films || [],
        nextUrl: res.nextUrl,
      };
    } else if (state.activeListData) {
      const seen = new Set(state.activeListData.items.map((f) => f.filmSlug));
      const added = (res.films || []).filter((f) => !seen.has(f.filmSlug));
      state.activeListData.items = [...state.activeListData.items, ...added];
      state.activeListData.nextUrl = res.nextUrl;
    }

    renderListDetail();
  } catch (err) {
    els.listDetailView.innerHTML = `<div class="detail-box"><p style="color:var(--danger);margin:0 0 12px 0;">${esc(err.message)}</p><button type="button" class="btn btn-sm" id="backToListsBtn">← Back to Lists</button></div>`;
  }
}

function renderListDetail() {
  const d = state.activeListData;
  if (!d) return;
  const films = Array.isArray(d.items) ? d.items : [];

  els.listDetailView.innerHTML = `
    <div class="detail-box">
      <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:12px;flex-wrap:wrap;">
        <div style="min-width:0;">
          <button type="button" class="btn btn-sm" id="backToListsBtn">← Back to Lists</button>
          <h2 style="margin:12px 0 4px 0;overflow-wrap:anywhere;">${esc(d.title)}</h2>
          <div style="font-size:13px;color:var(--text-muted);overflow-wrap:anywhere;">
            By <strong>@${esc(d.owner)}</strong> ·
            <a href="${esc(d.url)}" target="_blank" rel="noreferrer">${esc(d.url)}</a>
          </div>
        </div>
        <button type="button" class="btn btn-sm" id="refreshDynamicListBtn">↻ Reload</button>
      </div>

      ${d.banner ? `<div class="detail-hero"><img class="detail-banner" src="${esc(d.banner)}" alt="" /><div class="detail-hero-fade"></div></div>` : ''}
      ${d.description ? `<p style="color:var(--text-muted);margin:12px 0 0 0;">${esc(d.description)}</p>` : ''}

      <h3 style="margin:18px 0 8px 0;font-size:14px;color:var(--text-muted);">
        Films Loaded (${films.length}${d.totalPages > 1 ? ` · Page ${state.listPage}/${d.totalPages}` : ''}) — tap any film for live metadata
      </h3>

      <div class="films-grid">
        ${films
          .map(
            (m) => `
              <div class="film-card" data-film-slug="${esc(m.filmSlug)}">
                ${
                  m.posterUrl
                    ? `<img class="film-poster" src="${esc(m.posterUrl)}" alt="${esc(m.title)}" loading="lazy" />`
                    : `<div class="film-poster-empty">${esc(m.title)}</div>`
                }
                <div style="font-weight:600;font-size:13px;">#${m.position} ${esc(m.title)}${m.releaseYear ? ` (${m.releaseYear})` : ''}</div>
                ${m.ownerRating ? `<div class="card-meta"><span class="badge">★ ${m.ownerRating}</span></div>` : ''}
              </div>
            `
          )
          .join('')}
      </div>

      ${
        d.nextUrl
          ? `<div class="load-more-wrap"><button type="button" class="btn btn-primary" id="nextListPageBtn">Load Page ${state.listPage + 1} of ${d.totalPages}</button></div>`
          : ''
      }
    </div>
  `;
}

async function openFilmModal(filmSlug) {
  if (!filmSlug) return;
  els.filmModal.classList.remove('hidden');
  els.filmModalTitle.textContent = filmSlug;
  els.filmModalBody.innerHTML = `<div style="color:var(--text-muted);">Parsing live film metadata from Letterboxd...</div>`;

  try {
    const res = await sdk.openFilm(filmSlug);
    if (res.challengeRequired && res.challengeUrl) {
      renderChallengeBanner(res.challengeUrl, `Verification needed for /film/${filmSlug}/`);
      els.filmModalBody.innerHTML = `<div style="color:var(--warning);">Cloudflare verification required. Complete check on Letterboxd first.</div>`;
      return;
    }

    const f = res.film;
    els.filmModalTitle.textContent = `${f.title || filmSlug}${f.releaseYear ? ` (${f.releaseYear})` : ''}`;
    const fields = [
      ['slug', f.slug],
      ['tmdbId', f.tmdbId ?? '—'],
      ['imdbId', f.imdbId || '—'],
      ['director', f.director || '—'],
      ['runtime', f.runtime ? `${f.runtime} mins` : '—'],
      ['letterboxdRating', f.letterboxdRating ?? '—'],
      ['genres', Array.isArray(f.genres) && f.genres.length ? f.genres.join(', ') : '—'],
    ];

    els.filmModalBody.innerHTML = `
      ${f.overview ? `<p style="color:var(--text-muted);margin-top:0;">${esc(f.overview)}</p>` : ''}
      <div class="meta-table">
        ${fields.map(([k, v]) => `<div class="meta-cell"><div class="meta-label">${esc(k)}</div><div class="meta-val">${esc(v)}</div></div>`).join('')}
      </div>
      <div class="row-gap" style="margin-top:10px;">
        <a class="btn btn-sm btn-primary" href="${esc(f.filmUrl)}" target="_blank" rel="noreferrer">Open on Letterboxd ↗</a>
        ${f.tmdbId ? `<a class="btn btn-sm" href="https://www.themoviedb.org/movie/${esc(f.tmdbId)}" target="_blank" rel="noreferrer">TMDB (${esc(f.tmdbId)}) ↗</a>` : ''}
        ${f.imdbId ? `<a class="btn btn-sm" href="https://www.imdb.com/title/${esc(f.imdbId)}/" target="_blank" rel="noreferrer">IMDb (${esc(f.imdbId)}) ↗</a>` : ''}
      </div>
    `;
  } catch (err) {
    els.filmModalBody.innerHTML = `<div style="color:var(--danger);">${esc(err.message)}</div>`;
  }
}

// Event Listeners
els.heroSearchForm.addEventListener('submit', (e) => {
  e.preventDefault();
  state.q = els.heroSearchInput.value.trim();
  runSearchOrBrowse(true);
});

els.clearSearchBtn.addEventListener('click', () => {
  els.heroSearchInput.value = '';
  state.q = '';
  runSearchOrBrowse(true);
});

els.userPills.addEventListener('click', (e) => {
  const btn = e.target.closest('[data-user]');
  if (!btn) return;
  state.directoryUser = btn.dataset.user;
  loadUserPills();
  runSearchOrBrowse(true);
});

els.loadMoreCuratedBtn.addEventListener('click', loadMoreCurated);
els.loadMoreLiveBtn.addEventListener('click', loadMoreLive);

els.browseFeedView.addEventListener('click', (e) => {
  const card = e.target.closest('[data-list-idx]');
  if (!card) return;
  const sectionKey = card.dataset.section;
  const idx = Number(card.dataset.listIdx);
  const item = sectionKey === 'live' ? state.live.lists[idx] : state.curated.lists[idx];
  if (item) openListDetail(item, 1);
});

els.listDetailView.addEventListener('click', (e) => {
  if (e.target.id === 'backToListsBtn') {
    state.activeListMeta = null;
    state.activeListData = null;
    renderSections();
    return;
  }
  if (e.target.id === 'refreshDynamicListBtn' && state.activeListMeta) {
    openListDetail(state.activeListMeta, 1);
    return;
  }
  if (e.target.id === 'nextListPageBtn' && state.activeListMeta) {
    e.target.disabled = true;
    e.target.textContent = 'Loading next page...';
    openListDetail(state.activeListMeta, state.listPage + 1);
    return;
  }
  const filmCard = e.target.closest('[data-film-slug]');
  if (filmCard) openFilmModal(filmCard.dataset.filmSlug);
});

els.filmCloseBtn.addEventListener('click', () => els.filmModal.classList.add('hidden'));
els.filmModal.addEventListener('click', (e) => {
  if (e.target === els.filmModal) els.filmModal.classList.add('hidden');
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
  showToast('Saved local cookie');
});
els.clearLocalCookieBtn.addEventListener('click', () => {
  setLocalLetterboxdCookie('');
  els.localCookieInput.value = '';
  showToast('Cleared local cookie');
});

// Initial load
loadUserPills();
runSearchOrBrowse(true);
