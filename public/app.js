import {
  createLetterboxdClient,
  getLocalLetterboxdCookie,
  setLocalLetterboxdCookie,
} from '/letterboxd-client.js';

const client = createLetterboxdClient();

const state = {
  directoryUser: '',
  q: '',
  page: 1,
  hasMore: false,
  items: [],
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
  resultSummary: document.getElementById('resultSummary'),
  listDetailView: document.getElementById('listDetailView'),
  cardsGrid: document.getElementById('cardsGrid'),
  loadMoreBtn: document.getElementById('loadMoreBtn'),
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
      <span style="font-size:12.5px;opacity:0.9;"> Complete verification directly on Letterboxd, then update Cookie if using a web browser.</span>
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
    const res = await client.fetchCategories();
    const cats = res.categories || [];
    const total = cats.reduce((sum, c) => sum + (c.totalLists || 0), 0);
    els.statLists.textContent = total.toLocaleString();

    els.userPills.innerHTML = [
      `<button type="button" class="user-pill ${state.directoryUser === '' ? 'active' : ''}" data-user="">
        <span>All Lists</span><span class="count">${total}</span>
      </button>`,
      ...cats.map(
        (c) => `<button type="button" class="user-pill ${state.directoryUser === c.category ? 'active' : ''}" data-user="${esc(c.category)}">
          <span>@${esc(c.category)}</span><span class="count">${c.totalLists}</span>
        </button>`
      ),
    ].join('');
  } catch (err) {
    console.warn('User pills load failed:', err);
  }
}

async function loadLists(reset = true) {
  if (reset) {
    state.page = 1;
    state.items = [];
    state.activeListMeta = null;
    state.activeListData = null;
    els.listDetailView.classList.add('hidden');
    els.cardsGrid.classList.remove('hidden');
    els.challengeBanner.classList.add('hidden');
    els.cardsGrid.innerHTML = `<div style="color:var(--text-muted);padding:24px;">Loading...</div>`;
  }

  els.clearSearchBtn.classList.toggle('hidden', !state.q);
  els.heroSearchBtn.disabled = true;
  els.heroSearchBtn.textContent = state.q ? 'Searching...' : 'Loading...';
  els.loadMoreBtn.disabled = true;

  try {
    const data = await client.searchHybrid(state.q, {
      page: state.page,
      limit: 24,
      directoryUser: state.directoryUser,
    });

    if (data.challengeRequired && data.challengeUrl) {
      renderChallengeBanner(data.challengeUrl, `Live verification needed for "${state.q}"`);
    }

    state.items = reset ? data.lists || [] : [...state.items, ...(data.lists || [])];
    state.hasMore = Boolean(data.hasMore);
    const totalLabel = data.total ? data.total.toLocaleString() : state.items.length;
    els.resultSummary.textContent = state.q
      ? `Showing ${state.items.length} matches for "${state.q}" (${data.mode || 'hybrid'})`
      : `Showing ${state.items.length} of ${totalLabel} lists${state.directoryUser ? ` · @${state.directoryUser}` : ''}`;

    renderListsGrid();
  } catch (err) {
    const msg = err?.message || 'Failed to load lists';
    showToast(msg);
    if (reset) {
      els.cardsGrid.innerHTML = `<div class="detail-box"><p style="color:var(--danger);margin:0 0 10px 0;">${esc(msg)}</p><button type="button" class="btn btn-sm btn-primary" id="retryBtn">Retry</button></div>`;
      document.getElementById('retryBtn')?.addEventListener('click', () => loadLists(true));
      els.resultSummary.textContent = 'Error loading lists';
    }
  } finally {
    els.heroSearchBtn.disabled = false;
    els.heroSearchBtn.textContent = 'Search Lists';
    els.loadMoreBtn.disabled = false;
    els.loadMoreBtn.classList.toggle('hidden', !state.hasMore || Boolean(state.activeListMeta));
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
    .map((l, idx) => {
      const imgs = Array.isArray(l.previewImages) && l.previewImages.length
        ? l.previewImages.slice(0, 5)
        : (Array.isArray(l.movies) ? l.movies.map((m) => m.poster_path || m.posterUrl).filter(Boolean).slice(0, 5) : []);

      const collageHtml = imgs.length
        ? `<div class="collage-strip">${Array.from({ length: 5 }, (_, i) =>
            imgs[i]
              ? `<div class="collage-slot"><img src="${esc(imgs[i])}" alt="" loading="lazy" /></div>`
              : `<div class="collage-slot"></div>`
          ).join('')}</div>`
        : '';

      const countNum = l.expectedCount || l.movieCount || 0;
      const countText = countNum ? `${countNum.toLocaleString()} films` : 'Collection';
      const isLive = l.source === 'letterboxd-live';

      return `
        <article class="card" data-list-idx="${idx}">
          ${collageHtml}
          <h4 class="card-title">${esc(l.name)}</h4>
          <div class="card-meta">
            <span class="dots" style="transform:scale(0.82);"><span class="dot orange"></span><span class="dot green"></span><span class="dot blue"></span></span>
            <span><strong>@${esc(l.owner || l.directoryUser || 'letterboxd')}</strong> · ${esc(countText)}</span>
            ${isLive ? '<span class="badge live">Live</span>' : `<span class="badge">${esc(l.directoryUser || l.category || 'List')}</span>`}
          </div>
          ${l.description ? `<p class="card-desc">${esc(l.description)}</p>` : ''}
          <div class="card-foot">
            <span class="card-slug">${esc(l.slug || l.url)}</span>
            <span style="color:var(--lb-blue);">Open →</span>
          </div>
        </article>
      `;
    })
    .join('');
}

async function openListDetail(listMeta, page = 1) {
  state.activeListMeta = listMeta;
  state.listPage = page;
  els.cardsGrid.classList.add('hidden');
  els.loadMoreBtn.classList.add('hidden');
  els.listDetailView.classList.remove('hidden');

  if (page === 1) {
    state.activeListData = null;
    els.listDetailView.innerHTML = `<div class="detail-box">Loading <strong>${esc(listMeta.name)}</strong> dynamically from Letterboxd...</div>`;
  }

  try {
    const res = await client.fetchListDynamic(listMeta.url, { page });
    if (res.challengeRequired && res.challengeUrl) {
      renderChallengeBanner(res.challengeUrl, `Verification needed to open "${listMeta.name}"`);
      if (page === 1) {
        els.listDetailView.innerHTML = `<div class="detail-box"><p style="color:var(--warning);margin:0 0 12px 0;">Cloudflare verification required for this URL.</p><button type="button" class="btn btn-sm" id="backToListsBtn">← Back to Lists</button></div>`;
      }
      return;
    }

    if (page === 1) {
      state.activeListData = {
        ...res,
        title: res.title || listMeta.name,
        owner: res.owner || listMeta.owner,
        description: res.description || listMeta.description || '',
        url: listMeta.url,
        items: res.items || [],
      };
    } else if (state.activeListData) {
      const seen = new Set(state.activeListData.items.map((f) => f.filmSlug));
      const added = (res.items || []).filter((f) => !seen.has(f.filmSlug));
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
        <div>
          <button type="button" class="btn btn-sm" id="backToListsBtn">← Back to Lists</button>
          <h2 style="margin:12px 0 4px 0;">${esc(d.title)}</h2>
          <div style="font-size:13px;color:var(--text-muted);">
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
    const f = await client.fetchFilmDynamic(filmSlug);
    if (f.challengeRequired && f.challengeUrl) {
      renderChallengeBanner(f.challengeUrl, `Verification needed for /film/${filmSlug}/`);
      els.filmModalBody.innerHTML = `<div style="color:var(--warning);">Cloudflare verification required. Complete check on Letterboxd first.</div>`;
      return;
    }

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
  loadLists(true);
});

els.clearSearchBtn.addEventListener('click', () => {
  els.heroSearchInput.value = '';
  state.q = '';
  loadLists(true);
});

els.userPills.addEventListener('click', (e) => {
  const btn = e.target.closest('[data-user]');
  if (!btn) return;
  state.directoryUser = btn.dataset.user;
  loadUserPills();
  loadLists(true);
});

els.loadMoreBtn.addEventListener('click', () => {
  state.page += 1;
  loadLists(false);
});

els.cardsGrid.addEventListener('click', (e) => {
  const card = e.target.closest('[data-list-idx]');
  if (!card) return;
  const item = state.items[Number(card.dataset.listIdx)];
  if (item) openListDetail(item, 1);
});

els.listDetailView.addEventListener('click', (e) => {
  if (e.target.id === 'backToListsBtn') {
    state.activeListMeta = null;
    state.activeListData = null;
    els.listDetailView.classList.add('hidden');
    els.cardsGrid.classList.remove('hidden');
    els.loadMoreBtn.classList.toggle('hidden', !state.hasMore);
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
loadLists(true);
