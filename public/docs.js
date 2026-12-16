const ENDPOINTS = [
  {
    group: 'Health & Realtime',
    method: 'GET',
    path: '/health',
    title: 'Server Health Check',
    desc: 'Returns service status and current server UTC timestamp.',
  },
  {
    group: 'Health & Realtime',
    method: 'SSE',
    path: '/api/letterboxd/events',
    title: 'Real-Time SSE Event Stream',
    desc: 'Streams live events: connected, list:progress, list:updated, job:started, job:progress, job:completed.',
  },
  {
    group: 'Letterboxd Lists & Sync',
    method: 'GET',
    path: '/api/letterboxd/categories',
    title: 'Categories & Sync Summary',
    desc: 'Aggregates total lists, synced lists, and total films per category from MongoDB.',
  },
  {
    group: 'Letterboxd Lists & Sync',
    method: 'GET',
    path: '/api/letterboxd/lists',
    title: 'Browse Stored Lists (Paginated)',
    desc: 'Returns paginated Letterboxd lists with optional category, search query, and live search.',
    queryParams: [
      { name: 'page', default: '1', hint: 'Page number' },
      { name: 'limit', default: '10', hint: 'Items per page (max 50)' },
      { name: 'category', default: '', hint: 'e.g. Award Winners' },
      { name: 'q', default: '', hint: 'Search title/owner/film' },
      { name: 'live', default: 'false', hint: 'true | false' },
    ],
  },
  {
    group: 'Letterboxd Lists & Sync',
    method: 'GET',
    path: '/api/letterboxd/lists/:slug',
    title: 'Get Full List Metadata & Films',
    desc: 'Returns full list metadata and all films. Auto-scrapes if pending, or forces refresh when ?refresh=true.',
    pathParams: [{ name: 'slug', default: 'mlkarasek--wes-andersons-favorite-films', hint: 'List slug or shortSlug' }],
    queryParams: [{ name: 'refresh', default: 'false', hint: 'true to force real-time re-scrape' }],
  },
  {
    group: 'Letterboxd Lists & Sync',
    method: 'POST',
    path: '/api/letterboxd/lists/scrape',
    title: 'Scrape Any List URL (Real-Time)',
    desc: 'Scrapes all pages of any public Letterboxd list URL, resolves TMDB/IMDb IDs, and stores in MongoDB.',
    body: {
      url: 'https://letterboxd.com/mlkarasek/list/wes-andersons-favorite-films/',
      category: 'Filmmaker Recommendations',
      resolveFilms: true,
      maxPages: 10,
    },
  },
  {
    group: 'Letterboxd Lists & Sync',
    method: 'POST',
    path: '/api/letterboxd/lists/:slug/refresh',
    title: 'Refresh Stored List & Compute Diff',
    desc: 'Re-scrapes an existing list and returns addedCount, removedCount, and updated movieCount.',
    pathParams: [{ name: 'slug', default: 'mlkarasek--wes-andersons-favorite-films', hint: 'Stored list slug' }],
  },
  {
    group: 'Letterboxd Lists & Sync',
    method: 'POST',
    path: '/api/letterboxd/sync/curated',
    title: 'Sync Curated Lists (Background Job)',
    desc: 'Seeds curated lists and starts a background sync job for pending lists.',
    body: { scrapeMissing: true, limit: 3 },
  },
  {
    group: 'Letterboxd Lists & Sync',
    method: 'GET',
    path: '/api/letterboxd/jobs/:jobId',
    title: 'Get Background Job Status',
    desc: 'Inspects progress, succeeded/failed counts, and errors for a bulk scrape job.',
    pathParams: [{ name: 'jobId', default: '', hint: 'UUID from sync/curated or sync/bulk' }],
  },
  {
    group: 'Films & TMDB Mapping',
    method: 'GET',
    path: '/api/letterboxd/films',
    title: 'Browse Stored Films Cache',
    desc: 'Lists all resolved films in MongoDB with TMDB ID, IMDb ID, director, genres, runtime, and ratings.',
    queryParams: [
      { name: 'page', default: '1', hint: 'Page number' },
      { name: 'limit', default: '12', hint: 'Max 100' },
      { name: 'q', default: '', hint: 'Title, slug, or director' },
    ],
  },
  {
    group: 'Films & TMDB Mapping',
    method: 'GET',
    path: '/api/letterboxd/films/:slug',
    title: 'Get Full Film Metadata',
    desc: 'Returns full metadata for a Letterboxd film slug (auto-scrapes if not yet cached).',
    pathParams: [{ name: 'slug', default: 'parasite-2019', hint: 'Letterboxd film slug' }],
    queryParams: [{ name: 'refresh', default: 'false', hint: 'true to re-fetch from Letterboxd' }],
  },
  {
    group: 'Films & TMDB Mapping',
    method: 'GET',
    path: '/api/letterboxd/tmdb/:tmdbId',
    title: 'Lookup TMDB ID -> Letterboxd',
    desc: 'Checks MongoDB for a TMDB ID mapping and provides the client-side redirect URL.',
    pathParams: [{ name: 'tmdbId', default: '27030', hint: 'Numeric TMDB movie ID' }],
  },
  {
    group: 'Films & TMDB Mapping',
    method: 'POST',
    path: '/api/letterboxd/tmdb/map',
    title: 'Save TMDB <-> Letterboxd Mapping',
    desc: 'Resolves and stores a film mapping from a Letterboxd slug or URL.',
    body: { tmdbId: 27205, letterboxdUrl: 'https://letterboxd.com/film/inception/' },
  },
  {
    group: 'Search & Client Ingest',
    method: 'GET',
    path: '/api/letterboxd/search',
    title: 'Search Lists (Infinite Pagination)',
    desc: 'Searches stored lists by title/description/film and optionally queries Letterboxd live search.',
    queryParams: [
      { name: 'q', default: 'anderson', hint: 'Search keyword' },
      { name: 'page', default: '1', hint: 'Page number' },
      { name: 'limit', default: '20', hint: 'Items per page' },
      { name: 'live', default: 'false', hint: 'true | false' },
    ],
  },
  {
    group: 'Search & Client Ingest',
    method: 'GET',
    path: '/api/letterboxd/directories',
    title: 'List Preset Directory Targets',
    desc: 'Returns preset multi-page directory targets (Official 1..45, Crew 1..83, Oscars 1..6, Cannes 1..2).',
  },
  {
    group: 'Search & Client Ingest',
    method: 'POST',
    path: '/api/letterboxd/crawl/directory',
    title: 'Crawl Directory Pages (1..N)',
    desc: 'Walks directory pages 1..N, stores all discovered collections, and queues full film scraping.',
    body: {
      baseUrl: 'https://letterboxd.com/official/lists/',
      startPage: 1,
      endPage: 45,
      category: 'Official Lists',
      autoScrape: true,
      cookie: '',
    },
  },
  {
    group: 'Search & Client Ingest',
    method: 'POST',
    path: '/api/letterboxd/ingest/html',
    title: 'Ingest Client-Fetched HTML',
    desc: 'Parses HTML fetched in the browser (directory, search, or list) and stores discovered lists in MongoDB.',
    body: {
      kind: 'directory',
      category: 'Discovered Lists',
      html: '<section class="list-set"><h2><a href="/official/list/2024-highest-rated-films/">2024 Highest Rated Films</a></h2><span class="value">50 films</span></section>',
    },
  },
  {
    group: 'Soulstash Compatible',
    method: 'GET',
    path: '/api/collections/letterboxd',
    title: 'Soulstash: List Collections',
    desc: 'Drop-in replacement for Soulstash GET /api/collections/letterboxd.',
    queryParams: [
      { name: 'page', default: '1', hint: 'Page number' },
      { name: 'limit', default: '10', hint: 'Page size' },
      { name: 'q', default: '', hint: 'Optional search' },
    ],
  },
  {
    group: 'Soulstash Compatible',
    method: 'GET',
    path: '/api/letterboxd-collection/:slug',
    title: 'Soulstash: Single Collection',
    desc: 'Drop-in replacement for Soulstash GET /api/letterboxd-collection/:slug.',
    pathParams: [{ name: 'slug', default: 'mlkarasek--wes-andersons-favorite-films', hint: 'Collection slug' }],
  },
  {
    group: 'Soulstash Compatible',
    method: 'GET',
    path: '/api/search/collections',
    title: 'Soulstash: Search Collections',
    desc: 'Drop-in replacement for Soulstash GET /api/search/collections?q=...',
    queryParams: [{ name: 'q', default: 'anderson', hint: 'Min 2 chars' }],
  },
];

let activeIdx = 0;
let activeSse = null;
let lastRawResponse = '';

const epFilter = document.getElementById('epFilter');
const epList = document.getElementById('epList');
const builderPane = document.getElementById('builderPane');
const respStatus = document.getElementById('respStatus');
const respTime = document.getElementById('respTime');
const respBody = document.getElementById('respBody');
const copyRespBtn = document.getElementById('copyRespBtn');
const toast = document.getElementById('toast');

function esc(v) {
  return String(v ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

function showToast(msg) {
  toast.textContent = msg;
  toast.classList.remove('hidden');
  clearTimeout(showToast._t);
  showToast._t = setTimeout(() => toast.classList.add('hidden'), 2500);
}

function highlightJson(obj) {
  const raw = typeof obj === 'string' ? obj : JSON.stringify(obj, null, 2);
  return esc(raw).replace(
    /("(\\u[a-zA-Z0-9]{4}|\\[^u]|[^\\"])*"(\s*:)?|\b(true|false|null)\b|-?\d+(?:\.\d*)?(?:[eE][+-]?\d+)?)/g,
    (m) => {
      if (/^"/.test(m)) return /:$/.test(m) ? `<span class="k">${m}</span>` : `<span class="s">${m}</span>`;
      if (/true|false|null/.test(m)) return `<span class="b">${m}</span>`;
      return `<span class="n">${m}</span>`;
    }
  );
}

function renderSidebar() {
  const q = epFilter.value.trim().toLowerCase();
  const groups = new Map();
  ENDPOINTS.forEach((ep, idx) => {
    if (q && !`${ep.title} ${ep.path} ${ep.method} ${ep.group}`.toLowerCase().includes(q)) return;
    if (!groups.has(ep.group)) groups.set(ep.group, []);
    groups.get(ep.group).push({ ep, idx });
  });

  epList.innerHTML = [...groups.entries()]
    .map(
      ([grp, items]) => `
        <div>
          <div class="docs-group-title">${esc(grp)}</div>
          ${items
            .map(
              ({ ep, idx }) => `
              <button type="button" class="ep-btn ${idx === activeIdx ? 'active' : ''}" data-idx="${idx}">
                <span class="m-badge m-${ep.method}">${ep.method}</span>
                <span style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${esc(ep.title)}</span>
              </button>`
            )
            .join('')}
        </div>`
    )
    .join('');
}

function buildResolvedUrl(ep) {
  let url = ep.path;
  for (const p of ep.pathParams || []) {
    const val = document.getElementById(`pp-${p.name}`)?.value ?? p.default ?? '';
    url = url.replace(`:${p.name}`, encodeURIComponent(val));
  }
  const qs = new URLSearchParams();
  for (const q of ep.queryParams || []) {
    const val = document.getElementById(`qp-${q.name}`)?.value ?? q.default ?? '';
    if (val !== '') qs.set(q.name, val);
  }
  const qStr = qs.toString();
  return qStr ? `${url}?${qStr}` : url;
}

function renderBuilder() {
  const ep = ENDPOINTS[activeIdx];
  const pathRows = (ep.pathParams || [])
    .map(
      (p) => `
      <label for="pp-${esc(p.name)}" style="font-family:var(--mono);font-size:12px;">:${esc(p.name)}</label>
      <input id="pp-${esc(p.name)}" class="input" value="${esc(p.default)}" placeholder="${esc(p.hint)}" />`
    )
    .join('');

  const queryRows = (ep.queryParams || [])
    .map(
      (q) => `
      <label for="qp-${esc(q.name)}" style="font-family:var(--mono);font-size:12px;">?${esc(q.name)}</label>
      <input id="qp-${esc(q.name)}" class="input" value="${esc(q.default)}" placeholder="${esc(q.hint)}" />`
    )
    .join('');

  builderPane.innerHTML = `
    <div>
      <div class="row-gap" style="align-items:center;margin-bottom:8px;">
        <span class="m-badge m-${ep.method}">${ep.method}</span>
        <h2 style="margin:0;font-size:19px;">${esc(ep.title)}</h2>
      </div>
      <p style="margin:0;color:var(--text-muted);">${esc(ep.desc)}</p>
    </div>

    <div class="url-bar">
      <span style="color:var(--text-dim);">${location.origin}</span><span id="previewUrl">${esc(ep.path)}</span>
    </div>

    ${(ep.pathParams || []).length ? `<div><h3 style="margin:0 0 8px 0;font-size:12px;color:var(--text-dim);">PATH PARAMETERS</h3><div class="param-grid">${pathRows}</div></div>` : ''}
    ${(ep.queryParams || []).length ? `<div><h3 style="margin:0 0 8px 0;font-size:12px;color:var(--text-dim);">QUERY PARAMETERS</h3><div class="param-grid">${queryRows}</div></div>` : ''}
    ${ep.body ? `<div><h3 style="margin:0 0 8px 0;font-size:12px;color:var(--text-dim);">JSON BODY</h3><textarea id="bodyEditor" class="json-editor">${esc(JSON.stringify(ep.body, null, 2))}</textarea></div>` : ''}

    <div class="row-gap" style="flex-wrap:wrap;">
      ${
        ep.method === 'SSE'
          ? `<button type="button" class="btn btn-primary" id="sseConnectBtn">${activeSse ? 'Disconnect Stream' : 'Connect Live Stream'}</button>`
          : `<button type="button" class="btn btn-primary" id="sendBtn">Send Request</button>`
      }
      <button type="button" class="btn" id="copyCurlBtn">Copy cURL</button>
      <button type="button" class="btn" id="copyFetchBtn">Copy fetch()</button>
    </div>
  `;

  const updatePreview = () => {
    const el = document.getElementById('previewUrl');
    if (el) el.textContent = buildResolvedUrl(ep);
  };
  builderPane.querySelectorAll('input').forEach((inp) => inp.addEventListener('input', updatePreview));
  updatePreview();
}

async function executeRequest() {
  const ep = ENDPOINTS[activeIdx];
  const url = buildResolvedUrl(ep);
  const opts = { method: ep.method };
  if (ep.body) {
    const raw = document.getElementById('bodyEditor')?.value || '{}';
    JSON.parse(raw); // validate before sending
    opts.headers = { 'Content-Type': 'application/json' };
    opts.body = raw;
  }

  respStatus.textContent = 'Loading...';
  respStatus.className = 'badge';
  respTime.textContent = '';

  const t0 = performance.now();
  try {
    const res = await fetch(url, opts);
    const ms = Math.round(performance.now() - t0);
    const text = await res.text();
    let parsed = text;
    try {
      parsed = JSON.parse(text);
      lastRawResponse = JSON.stringify(parsed, null, 2);
      respBody.innerHTML = highlightJson(parsed);
    } catch {
      lastRawResponse = text;
      respBody.textContent = text;
    }
    respStatus.textContent = `${res.status} ${res.statusText}`;
    respStatus.className = `badge ${res.ok ? 'synced' : 'pending'}`;
    respTime.textContent = `${ms} ms`;
  } catch (err) {
    respStatus.textContent = 'Error';
    respStatus.className = 'badge pending';
    respBody.textContent = err.message;
  }
}

function toggleSse() {
  if (activeSse) {
    activeSse.close();
    activeSse = null;
    respStatus.textContent = 'Disconnected';
    renderBuilder();
    return;
  }
  const url = buildResolvedUrl(ENDPOINTS[activeIdx]);
  activeSse = new EventSource(url);
  respStatus.textContent = 'Streaming';
  respStatus.className = 'badge synced';
  const lines = [];
  const push = (evt, data) => {
    lines.unshift(`[${new Date().toLocaleTimeString()}] ${evt}: ${data}`);
    lastRawResponse = lines.join('\n');
    respBody.textContent = lastRawResponse;
  };
  for (const evt of ['connected', 'list:progress', 'list:updated', 'job:started', 'job:progress', 'job:completed']) {
    activeSse.addEventListener(evt, (e) => push(evt, e.data));
  }
  renderBuilder();
}

epFilter.addEventListener('input', renderSidebar);
epList.addEventListener('click', (e) => {
  const btn = e.target.closest('[data-idx]');
  if (!btn) return;
  activeIdx = Number(btn.dataset.idx);
  renderSidebar();
  renderBuilder();
});

builderPane.addEventListener('click', (e) => {
  const ep = ENDPOINTS[activeIdx];
  if (e.target.id === 'sendBtn') {
    executeRequest().catch((err) => showToast(`Invalid JSON: ${err.message}`));
  } else if (e.target.id === 'sseConnectBtn') {
    toggleSse();
  } else if (e.target.id === 'copyCurlBtn') {
    const full = `${location.origin}${buildResolvedUrl(ep)}`;
    const bodyPart = ep.body ? ` -H "Content-Type: application/json" -d '${document.getElementById('bodyEditor')?.value || '{}'}'` : '';
    navigator.clipboard.writeText(`curl -X ${ep.method === 'SSE' ? 'GET' : ep.method} "${full}"${bodyPart}`);
    showToast('cURL copied');
  } else if (e.target.id === 'copyFetchBtn') {
    const full = `${location.origin}${buildResolvedUrl(ep)}`;
    const code = ep.body
      ? `fetch("${full}", { method: "${ep.method}", headers: { "Content-Type": "application/json" }, body: JSON.stringify(${document.getElementById('bodyEditor')?.value || '{}'}) }).then(r => r.json())`
      : `fetch("${full}").then(r => r.json())`;
    navigator.clipboard.writeText(code);
    showToast('fetch() copied');
  }
});

copyRespBtn.addEventListener('click', () => {
  if (!lastRawResponse) return;
  navigator.clipboard.writeText(lastRawResponse);
  showToast('Response copied');
});

renderSidebar();
renderBuilder();
