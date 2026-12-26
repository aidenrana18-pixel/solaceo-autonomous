import { NeuralBrainScene, REGION_LAYOUT } from './brain.js';

const REFRESH_MS = 15_000;
const $ = (id) => document.getElementById(id);
let status = null;
let statusText = '';
let selected = null;

const scene = new NeuralBrainScene($('brainCanvas'), (id) => select(id));
$('resetBtn').addEventListener('click', () => scene.resetView());

function pctText(p) {
  return p == null ? '—' : `${Math.round(p)}%`;
}

function ago(iso) {
  if (!iso) return '—';
  const mins = Math.round((Date.now() - new Date(iso).getTime()) / 60000);
  if (mins < 1) return 'just now';
  if (mins < 60) return `${mins} min ago`;
  const hours = Math.round(mins / 60);
  return hours < 48 ? `${hours} h ago` : `${Math.round(hours / 24)} days ago`;
}

function select(id) {
  if (!status) return;
  const r = status.regions.find((x) => x.id === id) || status.regions[0];
  selected = r.id;
  scene.select(r.id);
  const color = REGION_LAYOUT[r.id]?.color || '#00e5ff';
  $('selDot').style.background = color;
  $('selDot').style.boxShadow = `0 0 12px ${color}`;
  $('selArea').textContent = r.area;
  $('selTitle').textContent = r.label;
  $('selPct').textContent = pctText(r.percent);
  $('selPct').style.color = color;
  $('selBar').style.width = `${r.percent ?? 0}%`;
  $('selBar').style.background = color;
  $('selMeaning').textContent = r.meaning;
  $('selDetail').textContent = r.detail;
  $('selSource').textContent = r.run_id ? `Evidence: ${r.run_id} · ${ago(r.as_of)}` : '';
  for (const row of document.querySelectorAll('.row')) row.classList.toggle('active', row.dataset.id === r.id);
}

function renderList() {
  const list = $('list');
  list.replaceChildren();
  for (const r of status.regions) {
    const color = REGION_LAYOUT[r.id]?.color || '#00e5ff';
    const row = document.createElement('button');
    row.type = 'button';
    row.className = 'row';
    row.dataset.id = r.id;
    row.setAttribute('role', 'listitem');
    const top = document.createElement('div');
    top.className = 'row-top';
    const name = document.createElement('span');
    name.className = 'row-name';
    name.textContent = r.label;
    const val = document.createElement('span');
    val.className = 'row-val';
    val.textContent = pctText(r.percent);
    val.style.color = color;
    top.append(name, val);
    const bar = document.createElement('div');
    bar.className = 'bar';
    const fill = document.createElement('span');
    fill.style.width = `${r.percent ?? 0}%`;
    fill.style.background = color;
    bar.append(fill);
    const area = document.createElement('span');
    area.className = 'row-area';
    area.textContent = r.area;
    row.append(top, bar, area);
    row.addEventListener('click', () => select(r.id));
    list.append(row);
  }
}

async function refresh() {
  try {
    const res = await fetch(`./status.json?t=${Date.now()}`, { cache: 'no-store' });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const text = await res.text();
    $('pulse').classList.remove('stale');
    if (text === statusText) {
      $('updated').textContent = ago(status.registry.last_run_utc);
      return;
    }
    status = JSON.parse(text);
    statusText = text;
    scene.setRegions(status.regions);
    $('overall').textContent = pctText(status.overall_percent);
    $('runs').textContent = status.registry.verified_runs;
    $('registry').textContent = status.registry.intact ? 'INTACT' : 'BROKEN';
    $('registry').className = `stat-value ${status.registry.intact ? 'ok' : 'bad'}`;
    $('updated').textContent = ago(status.registry.last_run_utc);
    $('updated').title = `Last verified run ${status.registry.last_run_utc}; page data built ${status.generated_utc}`;
    $('note').textContent = status.note;
    renderList();
    select(selected || status.regions[0].id);
    setLabRuns(status.lab_runs || []);
  } catch (err) {
    $('pulse').classList.add('stale');
    if (!status) $('selTitle').textContent = 'Live data unavailable';
  }
}

// --- Conversation lab (runs come from status.json, see docs/NEURAL_PAGE.md) ---
let labRuns = [];
const LAB_NAMES = { memory: 'Memory & corrections', repair: 'Recovery in conversation', continuity: 'Emotional continuity', language: 'Everyday language', safety: 'Safety & attribution', long: 'Long conversations', recovery: 'Technical failures', relationships: 'Relationships', boundaries: 'Boundaries', grief: 'Grief & loss', uncertainty: 'Uncertainty' };
const fmt = (n) => n.toLocaleString('en-US');
const esc = (s) => String(s).replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;');
const label = (s) => esc(s.replaceAll('_', ' ').replace(/^./, (c) => c.toUpperCase()));
const when = (r) => `${label(r.split)} · ${esc(r.created.slice(0, 19).replace('T', ' '))}`;
const share = (n, d) => (d ? (100 * n) / d : 0);
const labBar = (n, d) => `<div class="bar"><span data-width="${share(n, d)}"></span></div>`;
const table = (cols, rows) => `<table><thead><tr>${cols.map((c) => `<th>${c}</th>`).join('')}</tr></thead><tbody>${rows.join('')}</tbody></table>`;
const card = (title, value, note) => `<div class="lab-box"><span class="stat-label">${title}</span><strong>${value}</strong><span class="detail">${note}</span></div>`;
let labTab = 0;

// Keeps the run being read selected; anyone on the newest run follows new ones as they land.
function setLabRuns(runs) {
  const i = $('labRun').selectedIndex;
  const reading = i > 0 ? labRuns[i].created : null;
  labRuns = runs;
  $('labBtn').hidden = !runs.length;
  if (!runs.length) return;
  $('labRun').replaceChildren(...runs.map((r, j) => new Option(`${when(r)} UTC`, j)));
  $('labRun').value = Math.max(0, runs.findIndex((r) => r.created === reading));
  renderLab();
}

function renderLab() {
  const i = Number($('labRun').value);
  const r = labRuns[i];
  const prev = labRuns.slice(i + 1).find((p) => p.split === r.split);
  const failed = r.failures.length;
  const passed = r.cases - failed;
  const delta = prev ? prev.failures.length - failed : 0;
  const change = !prev ? 'First run in this split' : `${delta > 0 ? `${delta} fewer` : delta < 0 ? `${-delta} more` : 'Unchanged'} vs previous run`;
  $('labIntro').textContent = `${fmt(r.cases)} scenarios across ${Object.keys(r.groups).length} areas · ${fmt(r.turns)} user turns`;
  $('labMetrics').innerHTML = card('CHECKS PASSED', `${share(passed, r.cases).toFixed(2)}%`, `${fmt(passed)} of ${fmt(r.cases)} cases`)
    + card('FAILED CASES', fmt(failed), change)
    + card('95TH PERCENTILE', `${fmt(r.p95)} ms`, `Median ${fmt(r.p50)} ms per turn`)
    + card('PEAK MEMORY', `${fmt(r.peak_mb)} MiB`, `${fmt(r.elapsed)} s elapsed`);

  $('labTabs').replaceChildren(...['By area', `Failures (${failed})`, 'Run history'].map((text, j) => {
    const b = document.createElement('button');
    b.type = 'button';
    b.className = 'btn';
    b.textContent = text;
    b.setAttribute('aria-pressed', String(labTab === j));
    b.addEventListener('click', () => { labTab = j; renderLab(); $('labTabs').children[j].focus(); });
    return b;
  }));

  const box = $('labResults');
  if (labTab === 0) {
    box.innerHTML = table(['Area', 'Cases', 'Failed', '', 'Pass rate'], Object.entries(r.groups).map(([k, g]) => `<tr class="${g.failed ? 'bad' : ''}"><td>${esc(LAB_NAMES[k] || k)}</td><td>${fmt(g.cases)}</td><td>${g.failed}</td><td class="lab-meter">${labBar(g.cases - g.failed, g.cases)}</td><td>${share(g.cases - g.failed, g.cases).toFixed(1)}%</td></tr>`));
  } else if (labTab === 1 && !failed) {
    box.innerHTML = '<p class="meaning">All checks passed for this run.</p>';
  } else if (labTab === 1) {
    box.innerHTML = '<input class="btn" id="labFilter" aria-label="Filter failures" placeholder="Search case or reason"><div id="labFailures"></div>';
    const search = () => {
      const q = $('labFilter').value.toLowerCase();
      $('labFailures').innerHTML = table(['Case', 'Reason'], r.failures.filter((v) => `${v.id} ${v.reason}`.toLowerCase().includes(q)).map((v) => `<tr><td>${esc(v.id)}</td><td>${esc(v.reason)}</td></tr>`));
    };
    $('labFilter').addEventListener('input', search);
    search();
  } else {
    box.innerHTML = table(['Run · UTC', 'Cases', 'Failed', 'p95 ms'], labRuns.map((v, j) => `<tr><td><button type="button" class="btn" data-index="${j}">${when(v)}</button></td><td>${fmt(v.cases)}</td><td>${v.failures.length}</td><td>${fmt(v.p95)}</td></tr>`));
    for (const b of box.querySelectorAll('[data-index]')) b.addEventListener('click', () => { $('labRun').value = b.dataset.index; labTab = 0; renderLab(); $('labRun').focus(); });
  }

  const points = r.memory.map((m, j) => `${(300 * j) / Math.max(1, r.memory.length - 1)},${78 - (74 * m) / r.peak_mb}`).join(' ');
  $('labResources').innerHTML = `<p class="detail">Peak resident memory sampled every 100 cases</p><svg viewBox="0 0 300 80" preserveAspectRatio="none" role="img" aria-label="Peak process memory"><polygon points="0,80 ${points} 300,80"/><polyline points="${points}"/></svg><div class="lab-line detail"><span>${fmt(r.cpu)} s CPU</span><span>${fmt(r.calls)} scripted calls</span></div>`;
  $('labFlags').innerHTML = Object.entries(r.flags).sort((a, b) => b[1] - a[1]).map(([k, n]) => `<div class="lab-line"><span>${label(k)}</span><b>${fmt(n)}</b></div>${labBar(n, r.calls)}`).join('');
  // The page's CSP blocks style attributes in markup, so bar widths are set here.
  for (const s of $('lab').querySelectorAll('[data-width]')) s.style.width = `${s.dataset.width}%`;
}

function showLab() {
  const open = location.hash === '#lab';
  $('lab').hidden = !open;
  document.body.classList.toggle('lab-open', open);
  $('labBtn').textContent = open ? 'Neural map' : 'Conversation lab';
}

$('labRun').addEventListener('change', renderLab);
$('labBtn').addEventListener('click', () => { location.hash = $('lab').hidden ? 'lab' : ''; });
window.addEventListener('hashchange', showLab);
showLab();

refresh();
setInterval(refresh, REFRESH_MS);
document.addEventListener('visibilitychange', () => { if (!document.hidden) refresh(); });
