const loginSection = document.getElementById('loginSection');
const dashSection = document.getElementById('dashSection');
const loginForm = document.getElementById('loginForm');
const passwordInput = document.getElementById('passwordInput');
const loginError = document.getElementById('loginError');
const logoutBtn = document.getElementById('logoutBtn');
const statusMsg = document.getElementById('statusMsg');
const statusBadge = document.getElementById('statusBadge');
const tokenStats = document.getElementById('tokenStats');
const tokensForm = document.getElementById('tokensForm');
const accessInput = document.getElementById('accessInput');
const refreshInput = document.getElementById('refreshInput');
const stremioInput = document.getElementById('stremioInput');
const saveTokensBtn = document.getElementById('saveTokensBtn');
const refreshStatusBtn = document.getElementById('refreshStatusBtn');
const toast = document.getElementById('toast');

function esc(v) {
  return String(v ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;');
}

function fmtDate(v) {
  if (!v) return '—';
  const d = new Date(v);
  return Number.isNaN(d.getTime()) ? String(v) : d.toLocaleString();
}

function showToast(msg) {
  toast.textContent = msg;
  toast.classList.remove('hidden');
  clearTimeout(showToast._t);
  showToast._t = setTimeout(() => toast.classList.add('hidden'), 3000);
}

function renderStatus(data) {
  statusMsg.textContent = data.message || '';
  statusBadge.textContent = data.needs_action ? 'Needs Action' : 'Valid';
  statusBadge.className = `badge ${data.needs_action ? 'pending' : 'synced'}`;

  const cards = [
    ['Access Token', data.access_token_masked || 'Not set'],
    ['Access First Added', fmtDate(data.access_added_at)],
    ['Access Expires', fmtDate(data.access_expires_at)],
    ['Days Left', data.days_left != null ? `${data.days_left} days` : '—'],
    ['Refresh Token', data.refresh_token_masked || 'Not set'],
    ['Refresh First Added', fmtDate(data.refresh_added_at)],
    ['Stremio Token', data.stremio_token_masked || 'Not set'],
    ['Stremio First Added', fmtDate(data.stremio_added_at)],
    ['Last New Token Added', fmtDate(data.last_token_added_at)],
  ];

  tokenStats.innerHTML = cards
    .map(([k, v]) => `<div class="token-stat"><div class="label">${esc(k)}</div><div class="val">${esc(v)}</div></div>`)
    .join('');
}

async function loadTokens() {
  const res = await fetch('/api/admin/kartoons-tokens');
  if (res.status === 401) {
    loginSection.classList.remove('hidden');
    dashSection.classList.add('hidden');
    logoutBtn.classList.add('hidden');
    return;
  }
  const data = await res.json();
  loginSection.classList.add('hidden');
  dashSection.classList.remove('hidden');
  logoutBtn.classList.remove('hidden');
  renderStatus(data);
}

loginForm.addEventListener('submit', async (e) => {
  e.preventDefault();
  loginError.textContent = '';
  const res = await fetch('/api/admin/login', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ password: passwordInput.value }),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    loginError.textContent = err.detail || 'Invalid password';
    return;
  }
  passwordInput.value = '';
  await loadTokens();
  showToast('Logged in');
});

logoutBtn.addEventListener('click', async () => {
  await fetch('/api/admin/logout', { method: 'POST' });
  await loadTokens();
});

tokensForm.addEventListener('submit', async (e) => {
  e.preventDefault();
  saveTokensBtn.disabled = true;
  try {
    const res = await fetch('/api/admin/kartoons-tokens', {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        access_token: accessInput.value.trim(),
        refresh_token: refreshInput.value.trim(),
        stremio_token: stremioInput.value.trim(),
      }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || 'Failed to save tokens');
    renderStatus(data);
    accessInput.value = '';
    refreshInput.value = '';
    stremioInput.value = '';
    showToast('Kartoons tokens saved');
  } catch (err) {
    showToast(err.message);
  } finally {
    saveTokensBtn.disabled = false;
  }
});

refreshStatusBtn.addEventListener('click', loadTokens);
loadTokens();
