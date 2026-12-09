import { NeuralBrainScene, REGION_LAYOUT } from './brain.js';

const REFRESH_MS = 60_000;
const $ = (id) => document.getElementById(id);
let status = null;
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
    status = await res.json();
    scene.setRegions(status.regions);
    $('overall').textContent = pctText(status.overall_percent);
    $('runs').textContent = status.registry.verified_runs;
    $('registry').textContent = status.registry.intact ? 'INTACT' : 'BROKEN';
    $('registry').className = `stat-value ${status.registry.intact ? 'ok' : 'bad'}`;
    $('updated').textContent = ago(status.registry.last_run_utc);
    $('updated').title = `Last verified run ${status.registry.last_run_utc}; page data built ${status.generated_utc}`;
    $('note').textContent = status.note;
    $('pulse').classList.remove('stale');
    renderList();
    select(selected || status.regions[0].id);
  } catch (err) {
    $('pulse').classList.add('stale');
    if (!status) $('selTitle').textContent = 'Live data unavailable';
  }
}

refresh();
setInterval(refresh, REFRESH_MS);
document.addEventListener('visibilitychange', () => { if (!document.hidden) refresh(); });
