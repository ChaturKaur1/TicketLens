/* ── TicketLens — Frontend App ────────────────────────────────────────────── */

// Detect base path — handles both local (:5000) and proxy (/proxy/5000/) deployments
const API_BASE = (() => {
  const p = window.location.pathname;
  const m = p.match(/^(\/proxy\/\d+)/);
  return m ? m[1] : '';
})();

let selectedCadence = 'weekly';
let currentReport   = null;

const BAR_COLORS = ['#3b82f6','#60a5fa','#93c5fd','#2dd4bf','#a78bfa','#fbbf24','#f472b6'];

// ── Recent searches ───────────────────────────────────────────────────────────
const RECENT_KEY = 'ticketlens_recent_accounts';
const RECENT_MAX = 8;

function getRecentAccounts() {
  try { return JSON.parse(localStorage.getItem(RECENT_KEY) || '[]'); }
  catch { return []; }
}

function saveRecentAccount(name) {
  if (!name) return;
  try {
    let recent = getRecentAccounts().filter(a => a !== name);
    recent.unshift(name);
    localStorage.setItem(RECENT_KEY, JSON.stringify(recent.slice(0, RECENT_MAX)));
  } catch {}
}

function removeRecentAccount(name, e) {
  e.stopPropagation();
  e.preventDefault();
  try {
    const recent = getRecentAccounts().filter(a => a !== name);
    localStorage.setItem(RECENT_KEY, JSON.stringify(recent));
    const val = document.getElementById('accountSearch').value.trim();
    if (!val) showRecentDropdown();
    else onAccountSearch(val);
  } catch {}
}

function showRecentDropdown() {
  const recent = getRecentAccounts();
  const dd = document.getElementById('searchDropdown');
  if (!recent.length) { dd.style.display = 'none'; return; }
  dd.innerHTML =
    `<div style="padding:8px 14px 4px;font-family:var(--font-mono);font-size:10px;color:var(--slate-500);text-transform:uppercase;letter-spacing:.08em">Recent searches</div>` +
    recent.map(name => {
      const initials = name.split(/\s+/).map(w => w[0]).join('').toUpperCase().slice(0, 2);
      const safe = name.replace(/'/g, "\\'");
      return `<div class="search-option" onmousedown="selectAccount('${safe}','${safe}')">
        <div class="search-option-icon">${initials}</div>
        <span class="search-option-name">${name}</span>
        <span class="search-recent-clear" onmousedown="removeRecentAccount('${safe}',event)" title="Remove">✕</span>
      </div>`;
    }).join('') +
    `<div class="search-hint">Click to select · ✕ to remove from recent</div>`;
  dd.style.display = 'block';
}

document.addEventListener('DOMContentLoaded', () => {
  initCadenceToggle();

  // Show recent searches on focus
  const searchInput = document.getElementById('accountSearch');
  if (searchInput) {
    searchInput.addEventListener('focus', () => {
      const val = searchInput.value.trim();
      if (!val) showRecentDropdown();
    });
  }
});

// ── Account search ────────────────────────────────────────────────────────────
let _searchTimer = null;
let _activeIndex = -1;

function onAccountSearch(val) {
  const clear = document.getElementById('searchClear');
  const input = document.getElementById('accountSearch');
  clear.style.display = val ? 'block' : 'none';
  document.getElementById('selectedAccount').value = '';
  input.classList.remove('has-value');
  _activeIndex = -1;
  clearTimeout(_searchTimer);
  if (!val) { showRecentDropdown(); return; }
  if (val.length < 2) { hideDropdown(); return; }
  showSearchLoading();
  _searchTimer = setTimeout(() => fetchAccounts(val), 300);
}

async function fetchAccounts(q) {
  try {
    const res  = await fetch(`${API_BASE}/api/search-accounts?q=${encodeURIComponent(q)}`);
    const data = await res.json();
    if (data.token_expired) { hideDropdown(); showError('⚠️ Glean token expired. Run: python get_token.py'); return; }
    if (!data.success) { showDropdownEmpty(`Error: ${data.error}`); return; }
    renderDropdown(data.accounts, q);
  } catch(e) {
    showDropdownEmpty('Could not reach server.');
  }
}

function renderDropdown(accounts, q) {
  const dd = document.getElementById('searchDropdown');
  if (!accounts || accounts.length === 0) {
    dd.innerHTML = `
      <div class="search-empty">No accounts found for "${q}"</div>
      <div class="search-hint">Try a different spelling or type the full account name</div>`;
    dd.style.display = 'block'; return;
  }
  const items = accounts.map((a, i) => {
    const initials = a.name.split(/\s+/).map(w=>w[0]).join('').toUpperCase().slice(0,2);
    const highlighted = a.name.replace(new RegExp(`(${q})`, 'gi'), '<strong style="color:var(--blue-300)">$1</strong>');
    return `<div class="search-option" data-value="${a.id}" data-index="${i}"
      onmousedown="selectAccount('${a.id.replace(/'/g,"\'")}', '${a.name.replace(/'/g,"\'")}')">
      <div class="search-option-icon">${initials}</div>
      <span class="search-option-name">${highlighted}</span>
    </div>`;
  }).join('');
  dd.innerHTML = items + `<div class="search-hint">↑↓ navigate · Enter to select · Esc to close</div>`;
  dd.style.display = 'block';
  _activeIndex = -1;
}

function selectAccount(id, name) {
  document.getElementById('accountSearch').value = name;
  document.getElementById('selectedAccount').value = id;
  document.getElementById('accountSearch').classList.add('has-value');
  document.getElementById('searchClear').style.display = 'block';
  hideDropdown();
  saveRecentAccount(name);
}

function clearAccountSearch() {
  document.getElementById('accountSearch').value = '';
  document.getElementById('selectedAccount').value = '';
  document.getElementById('accountSearch').classList.remove('has-value');
  document.getElementById('searchClear').style.display = 'none';
  hideDropdown();
  document.getElementById('accountSearch').focus();
}

function onAccountKeydown(e) {
  const dd = document.getElementById('searchDropdown');
  const opts = dd.querySelectorAll('.search-option');
  if (!opts.length) return;
  if (e.key === 'ArrowDown') {
    e.preventDefault();
    _activeIndex = Math.min(_activeIndex + 1, opts.length - 1);
    opts.forEach((o,i) => o.classList.toggle('active', i === _activeIndex));
    opts[_activeIndex]?.scrollIntoView({block:'nearest'});
  } else if (e.key === 'ArrowUp') {
    e.preventDefault();
    _activeIndex = Math.max(_activeIndex - 1, 0);
    opts.forEach((o,i) => o.classList.toggle('active', i === _activeIndex));
    opts[_activeIndex]?.scrollIntoView({block:'nearest'});
  } else if (e.key === 'Enter' && _activeIndex >= 0) {
    e.preventDefault();
    const opt = opts[_activeIndex];
    if (opt) selectAccount(opt.dataset.value, opt.querySelector('.search-option-name').textContent);
  } else if (e.key === 'Escape') {
    hideDropdown();
  }
}

function showSearchLoading() {
  const dd = document.getElementById('searchDropdown');
  dd.innerHTML = '<div class="search-loading"><div class="mini-ring"></div> Searching accounts…</div>';
  dd.style.display = 'block';
}

function showDropdownEmpty(msg) {
  const dd = document.getElementById('searchDropdown');
  dd.innerHTML = `<div class="search-empty">${msg}</div>`;
  dd.style.display = 'block';
}

function hideDropdown() {
  document.getElementById('searchDropdown').style.display = 'none';
}

// Close dropdown when clicking outside
document.addEventListener('click', e => {
  if (!e.target.closest('#accountSearch') && !e.target.closest('#searchDropdown')) {
    hideDropdown();
  }
});

// ── Cadence toggle ────────────────────────────────────────────────────────────
function initCadenceToggle() {
  document.querySelectorAll('.cadence-btn').forEach(btn => {
    btn.addEventListener('click', () => {
      document.querySelectorAll('.cadence-btn').forEach(b => b.classList.remove('active'));
      btn.classList.add('active');
      selectedCadence = btn.dataset.value;
      const dw = document.getElementById('dateRangeWrap');
      dw.style.opacity = selectedCadence === 'custom' ? '1' : '0.35';
      dw.style.pointerEvents = selectedCadence === 'custom' ? 'all' : 'none';
    });
  });
}

// ── Generate report ───────────────────────────────────────────────────────────
async function generateReport() {
  const accountName  = (document.getElementById('selectedAccount')?.value ||
                        document.getElementById('accountSearch')?.value || '').trim();
  const reporterName = document.getElementById('reporterName').value.trim() || 'TAM';

  if (!accountName) { showError('Please search and select an account first.'); return; }
  saveRecentAccount(accountName);

  let dateFrom = '', dateTo = '';
  if (selectedCadence === 'custom') {
    dateFrom = document.getElementById('dateFrom').value;
    dateTo   = document.getElementById('dateTo').value;
    if (!dateFrom || !dateTo) { showError('Please select a date range.'); return; }
  }

  showLoading();
  animateLoaderSteps();

  try {
    const res = await fetch(`${API_BASE}/api/generate-report`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        account_name:  accountName,
        account_tag:   '',
        cadence:       selectedCadence,
        date_from:     dateFrom,
        date_to:       dateTo,
        reporter_name: reporterName
      })
    });
    const data = await res.json();
    console.log('API response:', JSON.stringify(data).slice(0, 500));
    if (!data.success) { if (!handleApiError(data)) showError(data.error || 'Failed to generate report.'); return; }
    if (data.empty)    { showEmpty(); return; }
    if (!data.report)  { showError('No report data returned from server.'); return; }
    currentReport = data.report;
  currentReport._rawTickets = [];
    try {
      renderReport(data.report);
    } catch(renderErr) {
      console.error('Render error:', renderErr);
      showError('Report loaded but failed to display: ' + renderErr.message);
    }
  } catch(netErr) {
    console.error('Network error:', netErr);
    showError('Network error — could not reach the server: ' + netErr.message);
  }
}

// ── Chart helpers ─────────────────────────────────────────────────────────────
function destroyChart(key) {
  if (window[key]) { try { window[key].destroy(); } catch(e) {} window[key] = null; }
}

function makePie(canvasId, labels, data, colors) {
  destroyChart('__chart_' + canvasId);
  const ctx = document.getElementById(canvasId).getContext('2d');
  window['__chart_' + canvasId] = new Chart(ctx, {
    type: 'doughnut',
    data: { labels, datasets: [{ data, backgroundColor: colors, borderColor: '#071428', borderWidth: 3, hoverOffset: 4 }] },
    options: { responsive: true, maintainAspectRatio: true, cutout: '68%',
      plugins: { legend: { display: false }, tooltip: { callbacks: { label: c => `${c.label}: ${c.parsed}` } } } }
  });
}

function makeBar(canvasId, labels, data, colors) {
  destroyChart('__chart_' + canvasId);
  const ctx = document.getElementById(canvasId).getContext('2d');
  window['__chart_' + canvasId] = new Chart(ctx, {
    type: 'bar',
    data: { labels, datasets: [{ data, backgroundColor: colors, borderRadius: 6, borderSkipped: false }] },
    options: {
      indexAxis: 'y', responsive: true, maintainAspectRatio: false,
      plugins: { legend: { display: false }, tooltip: { callbacks: { label: c => `${c.parsed.x} tickets` } } },
      scales: {
        x: { ticks: { color: '#64748b', font: { size: 11 } }, grid: { color: 'rgba(96,165,250,0.06)' }, border: { color: 'transparent' } },
        y: { ticks: { color: '#94a3b8', font: { size: 12 } }, grid: { display: false }, border: { color: 'transparent' } }
      }
    }
  });
}

function makeLegend(containerId, items) {
  document.getElementById(containerId).innerHTML = items.map(([label, val, color]) => `
    <div class="legend-item">
      <span class="legend-dot" style="background:${color}"></span>
      <span class="legend-label">${label}</span>
      <span class="legend-val">${val}</span>
    </div>`).join('');
}

// ── Render report ─────────────────────────────────────────────────────────────
function safeSet(id, value, prop='textContent') {
  const el = document.getElementById(id);
  if (el) el[prop] = value;
}

function renderReport(report) {
  const { meta, volume_aging: vol, resolution_progress: prog, top_themes: themes, resolution_summary: summary } = report;

  // Meta bar
  safeSet('rAccount', meta.account);
  safeSet('rPeriod', meta.period);
  safeSet('rGenerated', formatDate(meta.generated_at));
  safeSet('rReporter', meta.reporter);

  // Status pie
  const sLabels = Object.keys(vol.by_status);
  const sData   = Object.values(vol.by_status);
  const sColors = ['#60a5fa','#4ade80','#fbbf24','#f87171'];
  makePie('statusChart', sLabels, sData, sColors);
  makeLegend('statusLegend', sLabels.map((l,i) => [l, sData[i], sColors[i]]));

  // Priority pie
  const pLabels = Object.keys(vol.by_priority).filter(k => vol.by_priority[k] > 0);
  const pData   = pLabels.map(k => vol.by_priority[k]);
  const pColors = ['#f87171','#fbbf24','#60a5fa','#94a3b8'];
  makePie('priorityChart', pLabels, pData, pColors);
  makeLegend('priorityLegend', pLabels.map((l,i) => [l, pData[i], pColors[i]]));

  // Aging row
  safeSet('agingRow', `
    <div class="aging-chip"><span class="val">${vol.total}</span><span class="lbl">Total tickets</span></div>
    <div class="aging-chip info"><span class="val">${vol.avg_age_days}d</span><span class="lbl">Avg age</span></div>
    <div class="aging-chip warn"><span class="val">${vol.oldest_days}d</span><span class="lbl">Oldest ticket</span></div>`, 'innerHTML');

  // Resolution Progress section removed

  // Themes bar
  if (themes && themes.length > 0) {
    const tLabels = themes.map(t => t.theme);
    const tData   = themes.map(t => t.count);
    const tColors = tData.map((_, i) => BAR_COLORS[i % BAR_COLORS.length]);
    document.getElementById('themesChart').style.height = (themes.length * 52 + 40) + 'px';
    makeBar('themesChart', tLabels, tData, tColors);
  }

  // Summary stored in currentReport for PDF export
  if (currentReport) currentReport._summary = summary;

  hideAll();
  const reportOut = document.getElementById('reportOutput');
  if (reportOut) reportOut.style.display = 'block';
  document.getElementById('generateBtn').disabled = false;
}

// ── Cache banner ─────────────────────────────────────────────────────────────
function showCacheBanner(ageSeconds, account) {
  let banner = document.getElementById('cacheBanner');
  if (!banner) {
    banner = document.createElement('div');
    banner.id = 'cacheBanner';
    banner.style.cssText = `
      display:flex; align-items:center; justify-content:space-between;
      background:rgba(251,191,36,.06); border:1px solid rgba(251,191,36,.2);
      border-radius:10px; padding:10px 16px; margin-bottom:1rem;
      font-family:var(--font-mono); font-size:11px; color:var(--amber-400);
      animation: fadeUp .3s ease;
    `;
    const reportOut = document.getElementById('reportOutput');
    if (reportOut) reportOut.insertBefore(banner, reportOut.firstChild);
  }
  const age    = ageSeconds < 60 ? `${ageSeconds}s` : `${Math.round(ageSeconds/60)}m`;
  banner.innerHTML = `
    <span>
      <span style="opacity:.6">⚡</span>
      Showing cached report · fetched ${age} ago
    </span>
    <button onclick="clearAccountCache('${account}')"
      style="background:rgba(251,191,36,.1);border:1px solid rgba(251,191,36,.25);
             border-radius:6px;color:var(--amber-400);padding:3px 10px;
             font-family:var(--font-mono);font-size:10px;cursor:pointer;">
      Clear cache &amp; refresh
    </button>`;
  banner.style.display = 'flex';
}

function hideCacheBanner() {
  const banner = document.getElementById('cacheBanner');
  if (banner) banner.style.display = 'none';
}

async function clearAccountCache(account) {
  const btn = event.target;
  btn.textContent = 'Clearing…';
  btn.disabled = true;
  try {
    const res  = await fetch(`${API_BASE}/api/clear-cache`, {
      method: 'POST', headers: {'Content-Type':'application/json'},
      body: JSON.stringify({account})
    });
    const data = await res.json();
    if (data.success) {
      hideCacheBanner();
      // Regenerate fresh report
      generateReport();
    }
  } catch(e) {
    btn.textContent = 'Clear cache & refresh';
    btn.disabled = false;
  }
}

// ── Export PDF ────────────────────────────────────────────────────────────────
function exportPDF() {
  if (!currentReport) return;
  const account = currentReport.meta.account.replace(/\s+/g, '_');
  document.title = `TicketLens_${account}_${selectedCadence}_${new Date().toISOString().split('T')[0]}`;
  window.print();
  setTimeout(() => { document.title = 'TicketLens — by Redis'; }, 1000);
}

// ── UI helpers ────────────────────────────────────────────────────────────────
function hideAll() {
  ['loadingState','errorState','emptyState','reportOutput'].forEach(id => {
    const el = document.getElementById(id);
    if (el) el.style.display = 'none';
  });
}
function showLoading() {
  hideAll();
  document.getElementById('loadingState').style.display = 'flex';
  document.getElementById('generateBtn').disabled = true;
}
function showError(msg) {
  hideAll();
  document.getElementById('errorMsg').textContent = msg;
  document.getElementById('errorState').style.display = 'flex';
  document.getElementById('generateBtn').disabled = false;
}
function showEmpty() {
  hideAll();
  document.getElementById('emptyState').style.display = 'flex';
  document.getElementById('generateBtn').disabled = false;
}
function resetUI() {
  hideAll();
  hideCacheBanner();
  document.getElementById('generateBtn').disabled = false;
  currentReport = null;
  clearAccountSearch();
}
function animateLoaderSteps() {
  const steps = document.querySelectorAll('.loader-step');
  steps.forEach(s => s.classList.remove('active'));
  let i = 0; steps[0].classList.add('active');
  const iv = setInterval(() => {
    i++; if (i >= steps.length) { clearInterval(iv); return; }
    steps.forEach(s => s.classList.remove('active'));
    steps[i].classList.add('active');
  }, 2200);
}
function formatDate(iso) {
  if (!iso) return '—';
  return new Date(iso).toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric', hour: '2-digit', minute: '2-digit' });
}

// ── Excel download ────────────────────────────────────────────────────────────
function downloadExcel(tickets, accountName) {
  const cols = [
    'Ticket ID','Subject','Created At','Status','Priority',
    'Environment','Issue Category','Resolution Category','Call Engagement',
    'Requester','Resolution Date','Time to Resolve','Ticket Summary'
  ];

  const rows = tickets.map(t => [
    t.id, t.subject, t.created_at, t.status, t.priority,
    t.environment||'Production', t.issue_category||'', t.resolution_category||'Pending',
    t.call_engagement||'No', t.requester||'—',
    t.resolution_date||'—', t.time_taken||'—', t.summary||''
  ]);

  let xml = `<?xml version="1.0" encoding="UTF-8"?>
<?mso-application progid="Excel.Sheet"?>
<Workbook xmlns="urn:schemas-microsoft-com:office:spreadsheet"
  xmlns:ss="urn:schemas-microsoft-com:office:spreadsheet">
  <Styles>
    <Style ss:ID="header">
      <Font ss:Bold="1" ss:Color="#FFFFFF"/>
      <Interior ss:Color="#185FA5" ss:Pattern="Solid"/>
    </Style>
    <Style ss:ID="cell"><Alignment ss:WrapText="1" ss:Vertical="Top"/></Style>
    <Style ss:ID="alt"><Alignment ss:WrapText="1" ss:Vertical="Top"/><Interior ss:Color="#F8FAFC" ss:Pattern="Solid"/></Style>
  </Styles>
  <Worksheet ss:Name="Tickets">
    <Table>
      <Row><Cell ss:MergeAcross="16"><Data ss:Type="String">TicketLens — ${accountName} | Generated ${new Date().toLocaleDateString()}</Data></Cell></Row>
      <Row/>
      <Row>${cols.map(c=>`<Cell ss:StyleID="header"><Data ss:Type="String">${c}</Data></Cell>`).join('')}</Row>`;

  rows.forEach((row, i) => {
    const style = i % 2 === 0 ? 'cell' : 'alt';
    xml += `<Row>` + row.map(val => {
      const safe = String(val||'').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;');
      return `<Cell ss:StyleID="${style}"><Data ss:Type="String">${safe}</Data></Cell>`;
    }).join('') + `</Row>`;
  });

  xml += `</Table></Worksheet></Workbook>`;

  const blob = new Blob([xml], {type:'application/vnd.ms-excel;charset=utf-8'});
  const url  = URL.createObjectURL(blob);
  const a    = document.createElement('a');
  a.href     = url;
  a.download = `TicketLens_${accountName.replace(/\s+/g,'_')}_${new Date().toISOString().split('T')[0]}.xls`;
  document.body.appendChild(a); a.click();
  document.body.removeChild(a); URL.revokeObjectURL(url);
}

// ── Ticket modal ──────────────────────────────────────────────────────────────
let currentTickets = [];

function statusBadge(s)  { const m={open:'badge-open',solved:'badge-solved',pending:'badge-pending',closed:'badge-solved'}; return `<span class="badge ${m[s]||'badge-open'}">${s}</span>`; }
function priorityBadge(p){ const m={urgent:'badge-urgent',high:'badge-high',normal:'badge-normal',low:'badge-low'}; return `<span class="badge ${m[p]||'badge-normal'}">${p}</span>`; }
function sevBadge(s)     { const m={'SEV-1':'badge-urgent','SEV-2':'badge-high','SEV-3':'badge-normal','SEV-4':'badge-low'}; return `<span class="badge ${m[s]||'badge-normal'}">${s||'—'}</span>`; }
function yesNoBadge(v)   { return v==='Yes'?'<span class="badge badge-yes">Yes</span>':'<span class="badge badge-no">No</span>'; }

function buildTicketRow(t) {
  // For basic (pre-AI) rows, show a loading indicator in AI fields
  const isEnriched = t._enriched === true;
  const aiPending  = '<span style="font-family:var(--font-mono);font-size:10px;color:var(--slate-500)">—</span>';

  return `<tr>
    <td class="td-id"><a href="${t.url||'#'}" target="_blank">${t.id||'—'}</a></td>
    <td class="td-subject">${t.subject||'—'}</td>
    <td class="td-date">${t.created_at||'—'}</td>
    <td>${statusBadge(t.status||'open')}</td>
    <td>${priorityBadge(t.priority||'normal')}</td>
    <td style="font-size:11px">${t.environment||'Production'}</td>
    <td style="font-size:11px">${isEnriched && t.issue_category ? t.issue_category : aiPending}</td>
    <td style="font-size:11px;color:var(--slate-400)">${isEnriched ? (t.resolution_category||'<span style=color:var(--slate-500)>Pending</span>') : aiPending}</td>
    <td>${isEnriched ? yesNoBadge(t.call_engagement||'No') : aiPending}</td>
    <td style="font-size:11px">${t.requester||'—'}</td>
    <td class="td-date">${t.resolution_date||'—'}</td>
    <td style="font-family:var(--font-mono);font-size:11px">${t.time_taken||'—'}</td>
    <td class="td-summary">${isEnriched && t.summary ? t.summary : aiPending}</td>
  </tr>`;
}

async function openTicketModal() {
  const account   = document.getElementById('rAccount').textContent;
  const overlay   = document.getElementById('ticketModalOverlay');
  const tableWrap = document.getElementById('tableWrap');
  const cols = ['Ticket ID','Subject','Created At','Status','Priority','Environment',
    'Issue Category','Resolution Category','Call Engagement',
    'Requester','Resolution Date','Time to Resolve','Ticket Summary'];
  const thead = `<thead><tr>${cols.map(c=>`<th>${c}</th>`).join('')}</tr></thead>`;

  document.getElementById('modalTitle').textContent = `${account} — All Tickets`;
  document.getElementById('modalMeta').textContent  = document.getElementById('rPeriod').textContent;
  tableWrap.innerHTML = '<div class="table-loading"><div class="mini-ring"></div> Fetching tickets…</div>';
  overlay.style.display = 'flex';
  document.body.style.overflow = 'hidden';

  // Step 1: Show basic ticket data immediately from currentReport context
  // Use report themes/data we already have to show something fast
  const quickTickets = currentReport?._rawTickets || [];
  if (quickTickets.length > 0) {
    const tbody = '<tbody>' + quickTickets.map(buildTicketRow).join('') + '</tbody>';
    tableWrap.innerHTML = `<table class="ticket-table">${thead}${tbody}</table>`;
    document.getElementById('modalMeta').textContent = `${quickTickets.length} tickets (basic view) · fetching AI details…`;
  }

  // Step 2: Fetch full AI-enriched ticket details
  try {
    const res  = await fetch(`${API_BASE}/api/ticket-details`, {
      method: 'POST', headers: {'Content-Type':'application/json'},
      body: JSON.stringify({
        account_name: account,
        cadence:      selectedCadence,
        date_from:    document.getElementById('dateFrom')?.value || '',
        date_to:      document.getElementById('dateTo')?.value   || '',
      })
    });
    const data = await res.json();
    if (!data.success) {
      if (quickTickets.length === 0)
        tableWrap.innerHTML = `<div class="table-loading" style="color:var(--red-400)">${data.error||'Failed to load tickets.'}</div>`;
      return;
    }
    currentTickets = data.tickets || [];
    document.getElementById('modalMeta').textContent = `${currentTickets.length} tickets · ${document.getElementById('rPeriod').textContent}`;
    const tbody = '<tbody>' + currentTickets.map(buildTicketRow).join('') + '</tbody>';
    tableWrap.innerHTML = `<table class="ticket-table">${thead}${tbody}</table>`;
  } catch(e) {
    if (quickTickets.length === 0)
      tableWrap.innerHTML = `<div class="table-loading" style="color:var(--red-400)">Error: ${e.message}</div>`;
  }
}

function closeTicketModal() {
  document.getElementById('ticketModalOverlay').style.display = 'none';
  document.body.style.overflow = '';
}

function closeTicketModalOutside(e) {
  if (e.target === document.getElementById('ticketModalOverlay')) closeTicketModal();
}