/**
 * Solaceo Autonomous neural brain.
 *
 * Adapted from the Solaceo Neural Beta connectome renderer (solaceo_web/static/brain3d.js).
 * Each region of the brain stands for one aspect of Solaceo Autonomous. Its percentage sets
 * how many pathways grow from it, how many signals travel along them, how many links it
 * makes to its neighbours and how brightly it glows. A region with no evidence yet stays dim.
 */

function hexToRgb(hex) {
  const clean = (hex || '#00e5ff').replace('#', '');
  const num = parseInt(clean.length === 3 ? clean.split('').map((c) => c + c).join('') : clean, 16);
  return { r: (num >> 16) & 255, g: (num >> 8) & 255, b: num & 255 };
}

function rgba(rgb, a) {
  return `rgba(${rgb.r}, ${rgb.g}, ${rgb.b}, ${Math.max(0, Math.min(1, a)).toFixed(3)})`;
}

function seededRand(seed) {
  let s = seed % 2147483647;
  if (s <= 0) s += 2147483646;
  return () => {
    s = (s * 16807) % 2147483647;
    return (s - 1) / 2147483646;
  };
}

function cubicPoint(p0, p1, p2, p3, t) {
  const u = 1 - t;
  const a = u * u * u, b = 3 * u * u * t, c = 3 * u * t * t, d = t * t * t;
  return [0, 1, 2].map((i) => a * p0[i] + b * p1[i] + c * p2[i] + d * p3[i]);
}

function hashString(str) {
  let h = 2166136261;
  for (let i = 0; i < str.length; i++) {
    h ^= str.charCodeAt(i);
    h = Math.imul(h, 16777619);
  }
  return Math.abs(h) || 1;
}

// Anatomical anchor for each region: x = right, y = up, z = front.
export const REGION_LAYOUT = {
  router: { pos: [0.34, 0.42, 0.78], color: '#00e5ff' },
  backstop: { pos: [-0.36, 0.34, 0.8], color: '#d946ef' },
  crisis_recall: { pos: [0.4, -0.3, 0.32], color: '#f43f5e' },
  calm: { pos: [-0.42, 0.72, -0.24], color: '#10b981' },
  dev_benchmark: { pos: [0.0, -0.92, -0.22], color: '#e2e8f0' },
  intent: { pos: [-0.9, -0.14, 0.12], color: '#f59e0b' },
  heldout: { pos: [0.22, 0.26, -0.96], color: '#3b82f6' },
  gates: { pos: [-0.26, -0.36, -0.18], color: '#a78bfa' },
  loop: { pos: [0.46, -0.66, -0.72], color: '#facc15' },
  reply_quality: { pos: [-0.8, 0.12, -0.3], color: '#f97316' },
  empathy: { pos: [0.66, 0.06, 0.12], color: '#ec4899' },
  memory: { pos: [0.58, -0.46, -0.08], color: '#84cc16' },
  personality: { pos: [0.08, 0.62, -0.36], color: '#14b8a6' },
};

const MIN_FILAMENTS = 3;
const MAX_FILAMENTS = 40;

export class NeuralBrainScene {
  constructor(canvas, onSelectRegion) {
    this.canvas = canvas;
    this.ctx = canvas.getContext('2d');
    this.onSelectRegion = typeof onSelectRegion === 'function' ? onSelectRegion : () => {};
    this.reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;

    this.regions = [];
    this.hubs = [];
    this.filaments = [];
    this.links = [];
    this.sparks = [];
    this.shell = [];
    this.projectedHubs = [];
    this.energy = new Map();
    this.hoveredId = null;
    this.selectedId = null;

    this.yaw = 0.5;
    this.pitch = -0.12;
    this.targetYaw = 0.5;
    this.targetPitch = -0.12;
    this.zoom = 1;
    this.targetZoom = 1;
    this.dragging = false;
    this.dragMoved = false;
    this.lastPointer = { x: 0, y: 0 };
    this.pinchDist = 0;

    this.width = 1280;
    this.height = 720;
    this.dpr = 1;
    this.start = performance.now();
    this.last = this.start;

    this._buildShell();
    this._bindEvents();
    this._resize();
    this.rafId = requestAnimationFrame((t) => this._loop(t));
  }

  /** Replace the regions. Pathways are regrown only when a percentage changes. */
  setRegions(regions) {
    const signature = JSON.stringify(regions.map((r) => [r.id, r.percent]));
    if (signature === this.signature) return;
    this.signature = signature;
    this.regions = regions.filter((r) => REGION_LAYOUT[r.id]);
    for (const r of this.regions) {
      const level = r.percent == null ? 0.05 : r.percent / 100;
      const prev = this.energy.get(r.id);
      this.energy.set(r.id, prev == null ? level : prev);
      r.level = level;
    }
    this._buildConnectome();
  }

  select(id) {
    this.selectedId = id;
  }

  resetView() {
    this.targetYaw = 0.5;
    this.targetPitch = -0.12;
    this.targetZoom = 1;
  }

  _buildShell() {
    // Faint brain-shaped point cloud: two hemispheres, a cerebellum and a stem.
    const rand = seededRand(1208);
    this.shell = [];
    const add = (cx, cy, cz, rx, ry, rz, n, tint) => {
      for (let i = 0; i < n; i++) {
        const u = rand() * 2 - 1;
        const th = rand() * Math.PI * 2;
        const s = Math.sqrt(1 - u * u);
        const wrinkle = 1 + 0.05 * Math.sin(th * 9 + u * 7);
        this.shell.push({
          pos: [cx + rx * s * Math.cos(th) * wrinkle, cy + ry * u * wrinkle, cz + rz * s * Math.sin(th) * wrinkle],
          size: 0.7 + rand() * 1.1,
          phase: rand() * Math.PI * 2,
          tint,
        });
      }
    };
    const cyan = { r: 120, g: 220, b: 255 };
    const violet = { r: 180, g: 150, b: 255 };
    add(-0.5, 0.18, 0.02, 0.52, 0.66, 1.02, 260, cyan);
    add(0.5, 0.18, 0.02, 0.52, 0.66, 1.02, 260, cyan);
    add(0.0, -0.62, -0.74, 0.62, 0.26, 0.32, 90, violet);
    add(0.0, -0.95, -0.24, 0.12, 0.3, 0.12, 30, violet);
  }

  _buildConnectome() {
    const rand = seededRand(20261209);
    this.hubs = this.regions.map((r) => ({
      ...r,
      pos: REGION_LAYOUT[r.id].pos,
      rgb: hexToRgb(REGION_LAYOUT[r.id].color),
    }));

    this.filaments = [];
    for (const hub of this.hubs) {
      const local = seededRand(hashString(hub.id));
      const count = Math.round(MIN_FILAMENTS + hub.level * (MAX_FILAMENTS - MIN_FILAMENTS));
      const [hx, hy, hz] = hub.pos;
      for (let i = 0; i < count; i++) {
        const reach = 0.18 + local() * (0.25 + hub.level * 0.45);
        const th = local() * Math.PI * 2;
        const ph = (local() - 0.5) * Math.PI;
        const dir = [Math.cos(th) * Math.cos(ph), Math.sin(ph), Math.sin(th) * Math.cos(ph)];
        // Keep tips roughly inside the skull.
        const tip = [hx + dir[0] * reach, hy + dir[1] * reach * 0.8, hz + dir[2] * reach];
        const c1 = [hx + dir[0] * reach * 0.3 + (local() - 0.5) * 0.16, hy + (local() - 0.5) * 0.16, hz + dir[2] * reach * 0.3 + (local() - 0.5) * 0.16];
        const c2 = [hx + dir[0] * reach * 0.7 + (local() - 0.5) * 0.2, hy + dir[1] * reach * 0.6 + (local() - 0.5) * 0.2, hz + dir[2] * reach * 0.7 + (local() - 0.5) * 0.2];
        const samples = [];
        for (let s = 0; s <= 10; s++) samples.push(cubicPoint(hub.pos, c1, c2, tip, s / 10));
        let fork = null;
        if (i % 2 === 0) {
          const base = samples[6];
          const fTip = [base[0] + (local() - 0.5) * 0.3, base[1] + (local() - 0.5) * 0.3, base[2] + (local() - 0.5) * 0.3];
          fork = [base, [(base[0] + fTip[0]) / 2 + (local() - 0.5) * 0.1, (base[1] + fTip[1]) / 2, (base[2] + fTip[2]) / 2], fTip];
        }
        this.filaments.push({ id: hub.id, rgb: hub.rgb, samples, fork, thickness: 0.7 + local() * 1.1, phase: local() * Math.PI * 2 });
      }
    }

    // Pathways between regions: each region links to its nearest neighbours and to the core.
    // Stronger regions grow more parallel links.
    this.links = [];
    const core = [0, 0.02, 0];
    for (const a of this.hubs) {
      const others = this.hubs
        .filter((b) => b.id !== a.id)
        .map((b) => ({ b, d: Math.hypot(a.pos[0] - b.pos[0], a.pos[1] - b.pos[1], a.pos[2] - b.pos[2]) }))
        .sort((x, y) => x.d - y.d)
        .slice(0, 3);
      const targets = [{ pos: core, level: a.level, rgb: { r: 210, g: 250, b: 255 }, id: 'core' }, ...others.map((o) => o.b)];
      for (const t of targets) {
        if (t.id !== 'core' && a.id > t.id) continue; // one set per pair
        const strength = t.id === 'core' ? a.level : Math.min(a.level, t.level);
        const n = Math.round(strength * 4);
        for (let k = 0; k < n; k++) {
          const mid = [(a.pos[0] + t.pos[0]) / 2, (a.pos[1] + t.pos[1]) / 2, (a.pos[2] + t.pos[2]) / 2];
          const bend = 0.12 + rand() * 0.22;
          const c1 = [mid[0] * (1 - bend) + (rand() - 0.5) * 0.3, mid[1] + (rand() - 0.5) * 0.3, mid[2] * (1 - bend) + (rand() - 0.5) * 0.3];
          const c2 = [mid[0] * (1 - bend) + (rand() - 0.5) * 0.3, mid[1] + (rand() - 0.5) * 0.3, mid[2] * (1 - bend) + (rand() - 0.5) * 0.3];
          const samples = [];
          for (let s = 0; s <= 14; s++) samples.push(cubicPoint(a.pos, c1, c2, t.pos, s / 14));
          this.links.push({ ids: [a.id, t.id], rgb: a.rgb, rgb2: t.rgb || a.rgb, samples, strength, phase: rand() * Math.PI * 2 });
        }
      }
    }

    // Signals: the stronger the region, the more pulses travel its pathways.
    this.sparks = [];
    this.filaments.forEach((f, idx) => {
      const level = this.hubs.find((h) => h.id === f.id)?.level ?? 0;
      if (rand() < 0.15 + level * 0.85) {
        this.sparks.push({ kind: 'f', idx, t: rand(), speed: 0.18 + rand() * 0.35 + level * 0.25, size: 1.3 + rand() * 1.6 });
      }
    });
    this.links.forEach((l, idx) => {
      for (let k = 0; k < 1 + Math.round(l.strength * 2); k++) {
        this.sparks.push({ kind: 'l', idx, t: rand(), speed: 0.08 + rand() * 0.18 + l.strength * 0.12, size: 1.4 + rand() * 1.5, dir: rand() < 0.5 ? 1 : -1 });
      }
    });
  }

  _bindEvents() {
    this._onResize = () => this._resize();
    window.addEventListener('resize', this._onResize);
    const hitTest = (px, py, radius) => {
      let best = null;
      let bestD = radius;
      for (const h of this.projectedHubs) {
        const d = Math.hypot(h.sx - px, h.sy - py);
        if (d < bestD) {
          bestD = d;
          best = h;
        }
      }
      return best;
    };
    this.canvas.addEventListener('pointerdown', (e) => {
      this.dragging = true;
      this.dragMoved = false;
      this.lastPointer = { x: e.clientX, y: e.clientY };
    });
    window.addEventListener('pointermove', (e) => {
      const rect = this.canvas.getBoundingClientRect();
      if (this.dragging) {
        const dx = e.clientX - this.lastPointer.x;
        const dy = e.clientY - this.lastPointer.y;
        if (Math.abs(dx) + Math.abs(dy) > 3) this.dragMoved = true;
        this.targetYaw += dx * 0.0065;
        this.targetPitch = Math.max(-1.1, Math.min(1.1, this.targetPitch + dy * 0.0055));
        this.lastPointer = { x: e.clientX, y: e.clientY };
        return;
      }
      const hit = hitTest(e.clientX - rect.left, e.clientY - rect.top, 34);
      this.hoveredId = hit ? hit.id : null;
      this.canvas.style.cursor = hit ? 'pointer' : 'grab';
    });
    window.addEventListener('pointerup', (e) => {
      if (this.dragging && !this.dragMoved) {
        const rect = this.canvas.getBoundingClientRect();
        const hit = hitTest(e.clientX - rect.left, e.clientY - rect.top, 40);
        if (hit) {
          this.selectedId = hit.id;
          this.energy.set(hit.id, Math.min(1.4, (this.energy.get(hit.id) || 0) + 0.5));
          this.onSelectRegion(hit.id);
        }
      }
      this.dragging = false;
    });
    this.canvas.addEventListener('wheel', (e) => {
      e.preventDefault();
      this.targetZoom = Math.max(0.6, Math.min(1.9, this.targetZoom - e.deltaY * 0.001));
    }, { passive: false });
    this.canvas.addEventListener('touchmove', (e) => {
      if (e.touches.length !== 2) return;
      const d = Math.hypot(e.touches[0].clientX - e.touches[1].clientX, e.touches[0].clientY - e.touches[1].clientY);
      if (this.pinchDist) this.targetZoom = Math.max(0.6, Math.min(1.9, this.targetZoom * (d / this.pinchDist)));
      this.pinchDist = d;
    }, { passive: true });
    this.canvas.addEventListener('touchend', () => { this.pinchDist = 0; });
  }

  _resize() {
    const rect = this.canvas.getBoundingClientRect();
    this.width = Math.max(320, rect.width || window.innerWidth);
    this.height = Math.max(320, rect.height || window.innerHeight);
    this.dpr = Math.min(2, window.devicePixelRatio || 1);
    this.canvas.width = Math.floor(this.width * this.dpr);
    this.canvas.height = Math.floor(this.height * this.dpr);
  }

  _project(pt, k) {
    const x1 = pt[0] * k.cy - pt[2] * k.sy;
    const z1 = pt[0] * k.sy + pt[2] * k.cy;
    const y2 = pt[1] * k.cp - z1 * k.sp;
    const z2 = pt[1] * k.sp + z1 * k.cp;
    const persp = 3.2 / Math.max(1.1, 3.6 + z2);
    return { x: k.cx + x1 * k.scale * persp, y: k.cyy - y2 * k.scale * persp, z: z2, p: persp };
  }

  _loop(now) {
    const dt = Math.min(0.05, (now - this.last) / 1000);
    this.last = now;
    const elapsed = (now - this.start) / 1000;
    if (!this.dragging && !this.reducedMotion) this.targetYaw += dt * 0.09;
    this.yaw += (this.targetYaw - this.yaw) * 0.08;
    this.pitch += (this.targetPitch - this.pitch) * 0.08;
    this.zoom += (this.targetZoom - this.zoom) * 0.1;
    for (const r of this.regions) {
      const cur = this.energy.get(r.id) ?? r.level;
      this.energy.set(r.id, cur + (r.level - cur) * Math.min(1, dt * 1.2));
    }
    this._render(elapsed, dt);
    this.rafId = requestAnimationFrame((t) => this._loop(t));
  }

  _render(elapsed, dt) {
    const ctx = this.ctx;
    const w = this.width;
    const h = this.height;
    ctx.setTransform(this.dpr, 0, 0, this.dpr, 0, 0);
    ctx.clearRect(0, 0, w, h);
    const k = {
      cx: w * 0.5,
      cyy: h * (w < 900 ? 0.4 : 0.48),
      scale: Math.min(w, h) * (w < 900 ? 0.36 : 0.3) * this.zoom,
      cy: Math.cos(this.yaw), sy: Math.sin(this.yaw), cp: Math.cos(this.pitch), sp: Math.sin(this.pitch),
    };
    const focus = (id) => id === this.hoveredId || id === this.selectedId;
    const anyFocus = this.hoveredId || this.selectedId;
    const breathe = this.reducedMotion ? 1 : 1 + Math.sin(elapsed * 1.7) * 0.05;

    ctx.save();
    ctx.globalCompositeOperation = 'lighter';

    // Core glow.
    const glow = ctx.createRadialGradient(k.cx, k.cyy, 4, k.cx, k.cyy, k.scale * 1.3 * breathe);
    glow.addColorStop(0, 'rgba(210, 250, 255, 0.30)');
    glow.addColorStop(0.3, 'rgba(0, 200, 255, 0.16)');
    glow.addColorStop(0.65, 'rgba(59, 130, 246, 0.07)');
    glow.addColorStop(1, 'rgba(0, 0, 0, 0)');
    ctx.fillStyle = glow;
    ctx.beginPath();
    ctx.arc(k.cx, k.cyy, k.scale * 1.3 * breathe, 0, Math.PI * 2);
    ctx.fill();

    // Brain shell.
    for (const s of this.shell) {
      const p = this._project(s.pos, k);
      const twinkle = this.reducedMotion ? 0.8 : 0.6 + 0.4 * Math.sin(elapsed * 1.3 + s.phase);
      ctx.fillStyle = rgba(s.tint, (0.1 + 0.16 * (p.z + 1.2) / 2.4) * twinkle);
      ctx.beginPath();
      ctx.arc(p.x, p.y, s.size * p.p, 0, Math.PI * 2);
      ctx.fill();
    }

    // Links between regions.
    for (const l of this.links) {
      const lit = focus(l.ids[0]) || focus(l.ids[1]);
      const dim = anyFocus && !lit ? 0.35 : 1;
      const shimmer = this.reducedMotion ? 0.85 : 0.75 + 0.25 * Math.sin(elapsed * 2 + l.phase);
      const pts = l.samples.map((p) => this._project(p, k));
      ctx.strokeStyle = rgba(l.rgb, (0.08 + l.strength * 0.32) * shimmer * dim * (lit ? 1.6 : 1));
      ctx.lineWidth = (0.6 + l.strength * 0.9) * (lit ? 1.4 : 1);
      ctx.beginPath();
      ctx.moveTo(pts[0].x, pts[0].y);
      for (let i = 1; i < pts.length; i++) ctx.lineTo(pts[i].x, pts[i].y);
      ctx.stroke();
    }

    // Region filaments.
    for (const f of this.filaments) {
      const e = this.energy.get(f.id) ?? 0;
      const lit = focus(f.id);
      const dim = anyFocus && !lit ? 0.4 : 1;
      const shimmer = this.reducedMotion ? 0.85 : 0.75 + 0.25 * Math.sin(elapsed * 2.4 + f.phase);
      const alpha = Math.min(0.95, (0.12 + e * 0.6) * shimmer * dim);
      const pts = f.samples.map((p) => this._project(p, k));
      ctx.strokeStyle = rgba(f.rgb, alpha);
      ctx.lineWidth = f.thickness * (lit ? 1.4 : 1) * (0.7 + pts[5].p * 0.35);
      ctx.beginPath();
      ctx.moveTo(pts[0].x, pts[0].y);
      for (let i = 1; i < pts.length; i++) ctx.lineTo(pts[i].x, pts[i].y);
      ctx.stroke();
      if (f.fork) {
        const fp = f.fork.map((p) => this._project(p, k));
        ctx.strokeStyle = rgba(f.rgb, alpha * 0.7);
        ctx.lineWidth = f.thickness * 0.65;
        ctx.beginPath();
        ctx.moveTo(fp[0].x, fp[0].y);
        ctx.quadraticCurveTo(fp[1].x, fp[1].y, fp[2].x, fp[2].y);
        ctx.stroke();
      }
      const tip = pts[pts.length - 1];
      ctx.fillStyle = rgba(f.rgb, Math.min(1, alpha * 1.3));
      ctx.beginPath();
      ctx.arc(tip.x, tip.y, (lit ? 2.1 : 1.4) * tip.p, 0, Math.PI * 2);
      ctx.fill();
    }

    // Travelling signals.
    for (const sp of this.sparks) {
      const path = sp.kind === 'f' ? this.filaments[sp.idx] : this.links[sp.idx];
      if (!path) continue;
      const id = sp.kind === 'f' ? path.id : path.ids[0];
      const e = sp.kind === 'f' ? (this.energy.get(id) ?? 0) : path.strength;
      if (!this.reducedMotion) sp.t = (sp.t + (sp.dir || 1) * dt * sp.speed + 1) % 1;
      const n = path.samples.length - 1;
      const fi = sp.t * n;
      const i0 = Math.floor(fi);
      const i1 = Math.min(n, i0 + 1);
      const fr = fi - i0;
      const a = path.samples[i0];
      const b = path.samples[i1];
      const p = this._project([a[0] + (b[0] - a[0]) * fr, a[1] + (b[1] - a[1]) * fr, a[2] + (b[2] - a[2]) * fr], k);
      ctx.fillStyle = rgba({ r: 240, g: 252, b: 255 }, Math.min(1, 0.35 + e * 0.6));
      ctx.beginPath();
      ctx.arc(p.x, p.y, sp.size * (0.6 + e * 0.6) * p.p, 0, Math.PI * 2);
      ctx.fill();
    }

    // Region hubs.
    this.projectedHubs = [];
    for (const hub of this.hubs) {
      const p = this._project(hub.pos, k);
      this.projectedHubs.push({ id: hub.id, sx: p.x, sy: p.y });
      const e = this.energy.get(hub.id) ?? 0;
      const lit = focus(hub.id);
      const pulse = this.reducedMotion ? 1 : 1 + Math.sin(elapsed * (1.5 + e * 3)) * 0.12 * e;
      const radius = (3.5 + e * 5 + (lit ? 3 : 0)) * p.p * pulse;
      const g = ctx.createRadialGradient(p.x, p.y, 1, p.x, p.y, radius * 3.6);
      g.addColorStop(0, rgba({ r: 255, g: 255, b: 255 }, 0.5 + e * 0.45));
      g.addColorStop(0.35, rgba(hub.rgb, 0.3 + e * 0.6));
      g.addColorStop(1, 'rgba(0,0,0,0)');
      ctx.fillStyle = g;
      ctx.beginPath();
      ctx.arc(p.x, p.y, radius * 3.6, 0, Math.PI * 2);
      ctx.fill();
      if (lit) {
        ctx.strokeStyle = rgba(hub.rgb, 0.9);
        ctx.lineWidth = 1.4;
        ctx.beginPath();
        ctx.arc(p.x, p.y, radius * 2.3, 0, Math.PI * 2);
        ctx.stroke();
      }
    }
    ctx.restore();

    // Labels (normal compositing so text stays crisp).
    ctx.font = '600 11px "SF Mono", "JetBrains Mono", ui-monospace, Menlo, monospace';
    ctx.textAlign = 'center';
    for (const hub of this.hubs) {
      const ph = this.projectedHubs.find((x) => x.id === hub.id);
      const lit = focus(hub.id);
      if (anyFocus && !lit && w < 700) continue;
      const pct = hub.percent == null ? '—' : `${Math.round(hub.percent)}%`;
      ctx.fillStyle = lit ? 'rgba(255,255,255,0.95)' : 'rgba(220,235,255,0.72)';
      ctx.fillText(pct, ph.sx, ph.sy - 16);
      if (lit || w >= 900) {
        ctx.fillStyle = lit ? rgba(hub.rgb, 1) : 'rgba(160,185,220,0.55)';
        ctx.fillText(hub.label.toUpperCase(), ph.sx, ph.sy + 24);
      }
    }
  }
}
