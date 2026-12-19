import { Viewer } from './viewer.js';

const $ = (id) => document.getElementById(id);
const el = (tag, cls, text) => {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text != null) n.textContent = text;
  return n;
};
const SVG = 'http://www.w3.org/2000/svg';
const svg = (tag, attrs = {}) => {
  const n = document.createElementNS(SVG, tag);
  for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, v);
  return n;
};
const mm = (v, d = 2) => `${Number(v).toFixed(d)} mm`;
const FILE_FRAME = new Set(['open_edges', 'non_manifold_edges']);
const DOWN_NAMES = { '-z': 'As in the file', '+z': 'Upside down', '-y': 'Y is up', '+y': 'Y is down', '-x': 'X is up', '+x': 'X is down' };

// A wall worth pointing at: under what it is supposed to be.
const isThin = (p, r) => !!p.thin_at && p.wall < (p.kind === 'magnet'
  ? Math.min(r.spec.wall_target, r.spec.magnet_floor) : r.spec.wall_target) - 0.005;

const state = { model: null, result: null, settings: null, setup: null, busy: false, tab: 'checks' };
let viewer = null;

async function api(path, opts) {
  const r = await fetch(path, opts);
  let body = null;
  try { body = await r.json(); } catch { /* not JSON */ }
  if (!r.ok) {
    const e = new Error((body && body.error) || `Request failed (${r.status})`);
    e.body = body;
    throw e;
  }
  return body;
}

// ---- busy / progress ------------------------------------------------------
function setBusy(on, stage = 'Working', fraction = 0) {
  state.busy = on;
  $('busy').hidden = !on;
  if (on) {
    $('busyStage').textContent = stage;
    $('busyBar').style.width = `${Math.round(Math.max(0.03, fraction) * 100)}%`;
  }
}

async function follow(job) {
  for (;;) {
    const j = await api(`api/jobs/${job.id}`);
    if (j.state === 'done') return;
    if (j.state === 'error') throw new Error(j.error || 'The job failed.');
    setBusy(true, j.stage, j.fraction);
    await new Promise((r) => setTimeout(r, 250));
  }
}

function showStage() {
  $('app').classList.remove('is-empty');
  $('welcome').hidden = true;
  $('stage').hidden = false;
  if (!viewer) viewer = new Viewer($('canvas'));
  viewer.resize();
}

function welcomeError(text, fix) {
  const w = $('welcomeError');
  w.textContent = fix ? `${text} ${fix}` : text;
  w.hidden = false;
  $('app').classList.add('is-empty');
  $('stage').hidden = true;
  $('welcome').hidden = false;
}

// ---- loading a model ------------------------------------------------------
async function start(request, name) {
  $('welcomeError').hidden = true;
  showStage();
  $('barFile').textContent = name || '';
  $('verdict').className = 'verdict';
  $('verdict').replaceChildren(el('h2', null, 'Reading the model'));
  for (const t of ['checks', 'pockets', 'setup']) $(`tab-${t}`).replaceChildren();
  setBusy(true, 'Uploading', 0.02);
  try {
    const { model, job } = await request();
    state.model = model;
    $('barFile').textContent = model.name;
    history.replaceState(null, '', `#${model.id}`);
    await follow(job);
    await load(model.id, true);
  } catch (e) {
    setBusy(false);
    welcomeError(e.message, e.body && e.body.fix);
  }
}

function upload(file) {
  const fd = new FormData();
  fd.append('file', file, file.name);
  return start(() => api('api/models', { method: 'POST', body: fd }), file.name);
}

async function load(id, freshMesh) {
  let data = await api(`api/models/${id}`);
  showStage();
  $('barFile').textContent = data.model.name;
  // Opened while it is still being checked (another tab, a reload): wait for it.
  for (let n = 0; !data.result && n < 1200; n++) {
    setBusy(true, 'Still checking this model', 0.5);
    await new Promise((r) => setTimeout(r, 500));
    data = await api(`api/models/${id}`);
  }
  state.model = data.model;
  state.result = data.result;
  if (!data.result) { setBusy(false); return; }
  if (freshMesh) {
    const buf = await (await fetch(`api/models/${id}/preview`)).arrayBuffer();
    viewer.setMesh(buf);
  }
  viewer.setResult(data.result, (p) => isThin(p, data.result));
  if (freshMesh || state.reframe) { viewer.view('iso'); state.reframe = false; }
  state.setup = data.result.setup ? { ...data.result.setup } : null;
  render();
  setBusy(false);
}

async function reanalyze(setup) {
  if (!state.model || state.busy) return;
  setBusy(true, 'Starting', 0.02);
  state.reframe = true;
  try {
    const { job } = await api(`api/models/${state.model.id}/analyze`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(setup),
    });
    await follow(job);
    await load(state.model.id, false);
  } catch (e) {
    setBusy(false);
    alert(e.message);
  }
}

// ---- rendering ------------------------------------------------------------
function render() {
  const r = state.result;
  renderVerdict(r);
  renderChecks(r);
  renderPockets(r);
  renderSetup(r);
  $('legend').hidden = !(r.pockets && r.pockets.length);
  $('legendThin').hidden = !(r.pockets || []).some((p) => isThin(p, r));
  $('legendNoFit').hidden = !(r.pockets || []).some((p) => !p.ok);
  const errors = r.issues.filter((i) => i.severity === 'error').length;
  const warns = r.issues.filter((i) => i.severity === 'warning').length;
  const tab = document.querySelector('[data-tab="checks"]');
  tab.replaceChildren('Checks');
  if (errors || warns) tab.append(el('span', `count ${errors ? 'bad' : 'warn'}`, String(errors || warns)));
}

function renderVerdict(r) {
  const v = $('verdict');
  v.className = `verdict ${r.status}`;
  v.replaceChildren(el('h2', null, r.headline));
  const m = r.model;
  const size = m.size.map((x) => Number(x).toFixed(1)).join(' × ');
  let sub = `${size} mm`;
  if (r.setup && Math.abs(r.setup.scale - 1) > 1e-6) sub += `, ${Math.round(r.setup.scale * 100)}% of the file`;
  if (r.status === 'fail' && !r.mesh_failed) sub += '. Nothing was exported.';
  v.append(el('p', 'sub', sub));
  if (r.files && r.files.includes('stl')) {
    const d = el('div', 'downloads');
    const link = (kind, text, cls) => {
      const a = el('a', `btn ${cls || ''}`, text);
      a.href = `api/models/${state.model.id}/download/${kind}`;
      a.setAttribute('download', '');
      return a;
    };
    d.append(link('stl', 'Download STL', 'primary'), link('3mf', '3MF'), link('report', 'Report'), link('pockets', 'Pockets only'));
    v.append(d);
  } else if (r.files && r.files.includes('report')) {
    const d = el('div', 'downloads');
    const a = el('a', 'btn', 'Download the report');
    a.href = `api/models/${state.model.id}/download/report`;
    a.setAttribute('download', '');
    d.append(a);
    v.append(d);
  }
}

function toPrint(point, r) {
  const m = r.matrix;
  const [x, y, z] = point;
  return [m[0] * x + m[1] * y + m[2] * z + m[3], m[4] * x + m[5] * y + m[6] * z + m[7], m[8] * x + m[9] * y + m[10] * z + m[11]];
}

function renderChecks(r) {
  const pane = $('tab-checks');
  pane.replaceChildren();
  const order = { error: 0, warning: 1, good: 2, info: 3 };
  const list = [...r.issues].sort((a, b) => order[a.severity] - order[b.severity]);
  if (!list.length) pane.append(el('p', 'empty-note', 'Nothing to report.'));
  for (const i of list) {
    const box = el('div', `issue ${i.severity}`);
    box.dataset.code = i.code;
    box.append(el('h3', null, i.title));
    if (i.detail) box.append(el('p', null, i.detail));
    if (i.fix) {
      const f = el('p', 'fix');
      f.append(el('b', null, 'What to do: '), i.fix);
      box.append(f);
    }
    if (i.actions && i.actions.length) {
      const acts = el('div', 'acts');
      for (const a of i.actions) {
        const b = el('button', 'btn small', a.label);
        b.type = 'button';
        b.addEventListener('click', () => reanalyze({ ...(state.setup || {}), scale: a.value }));
        acts.append(b);
      }
      box.append(acts);
    }
    if (i.where) {
      const b = el('button', 'btn small quiet show', 'Show it on the model');
      b.type = 'button';
      b.addEventListener('click', () => {
        viewer.focus(FILE_FRAME.has(i.code) ? toPrint(i.where, r) : i.where);
        if (!r.mesh_failed) setLook('xray');
        if (matchMedia('(max-width: 820px)').matches) $('viewer').scrollIntoView({ block: 'start' });
      });
      box.append(b);
    }
    pane.append(box);
  }
}

function wallText(p, r) {
  return p.wall_capped ? `${r.wall_cap}+` : Number(p.wall).toFixed(2);
}

function renderPockets(r) {
  const pane = $('tab-pockets');
  pane.replaceChildren();
  if (!r.pockets || !r.pockets.length) {
    pane.append(el('p', 'empty-note', r.mesh_failed
      ? 'No pockets yet: the mesh has to be fixed first. See Checks.'
      : 'No pockets yet. See Checks for what has to change.'));
    return;
  }
  const table = el('table', 'ptable');
  const head = el('tr');
  for (const h of ['', 'X', 'Y', 'Z', 'Min wall']) head.append(el('th', null, h));
  table.append(head);
  for (const p of r.pockets) {
    const tr = el('tr', `${p.kind}${p.placed ? '' : ' ghost'}`);
    tr.append(el('td', 'name', p.label + (p.placed ? '' : ' (best try)')));
    for (const c of p.center) tr.append(el('td', null, Number(c).toFixed(2)));
    const floor = p.kind === 'magnet' ? Math.min(r.spec.wall_target, r.spec.magnet_floor) : r.spec.wall_target;
    const cls = !p.ok ? 'bad' : (p.wall < floor - 0.005 ? 'thin' : '');
    tr.append(el('td', cls, wallText(p, r)));
    table.append(tr);
    const sides = Object.entries(p.walls || {}).filter(([, v]) => v < r.wall_cap - 1e-6).sort((a, b) => a[1] - b[1]);
    if (sides.length) {
      const row = el('tr');
      const td = el('td');
      td.colSpan = 5;
      const s = el('p', 'sides');
      s.append('Walls: ');
      sides.forEach(([k, v], n) => {
        if (n) s.append(', ');
        const part = n === 0 ? el('b', null, `${k} ${v.toFixed(2)}`) : document.createTextNode(`${k} ${v.toFixed(2)}`);
        s.append(part);
      });
      s.append(sides.length < 6 ? `; the rest ${r.wall_cap}+` : '');
      td.append(s);
      td.style.textAlign = 'left';
      td.style.borderTop = '0';
      td.style.paddingTop = '0';
      row.append(td);
      table.append(row);
    }
  }
  pane.append(table);
  pane.append(el('p', 'block-note', r.keep_position
    ? 'Centres in millimetres, in the file\u2019s own coordinates.'
    : 'Centres in millimetres from the middle of the base: X across the width, Y front to back, Z up from the bed.'));

  const fact = (k, v) => { const f = el('div', 'fact'); f.append(el('span', null, k), el('span', null, v)); return f; };
  const mag = r.pockets.find((p) => p.kind === 'magnet');
  const chip = r.pockets.find((p) => p.kind === 'chip');
  const facts = el('div');
  facts.style.marginTop = '14px';
  if (r.gap != null) facts.append(fact('Chip-to-magnet gap', `${mm(r.gap)} (allowed ${r.spec.gap_min}\u2013${r.spec.gap_max})`));
  if (mag) facts.append(fact('Magnet pockets', `Ø${mag.diameter} × ${mag.height}, Z ${mag.z0.toFixed(2)} to ${mag.z1.toFixed(2)}`));
  if (chip) facts.append(fact(chip.placed ? 'Chip pocket' : 'Chip pocket (best try)', `Ø${chip.diameter} × ${chip.height}, Z ${chip.z0.toFixed(2)} to ${chip.z1.toFixed(2)}`));
  if (r.proof) facts.append(fact('Removed', `${r.proof.volume_removed.toFixed(0)} mm³ in ${r.proof.cavities_added} sealed pockets`));
  pane.append(facts);

  if (r.pauses && r.pauses.length) {
    pane.append(el('h3', 'block-title', 'When to pause the print'));
    pane.append(el('p', 'block-note', `For ${r.layer_height} mm layers. Change the layer height in Settings.`));
    for (const p of r.pauses) {
      const d = el('div', 'pause');
      d.append(el('b', null, `${p.label}: after layer ${p.after_layer}`), ` (Z ${p.z.toFixed(2)} mm)`);
      d.append(el('span', null, `Layer ${p.roof_layer} roofs the pocket over. It is ${p.open_depth.toFixed(2)} mm deep when you pause.`));
      pane.append(d);
    }
  }

  if (r.sections && r.sections.length) {
    pane.append(el('h3', 'block-title', 'Sections'));
    const grid = el('div', 'sections');
    for (const s of r.sections) grid.append(drawSection(s, r));
    pane.append(grid);
  }
}

function drawSection(s, r) {
  const fig = el('figure', `sec${s.id === 'plan' ? ' wide' : ''}`);
  const [u0, v0, u1, v1] = s.view;
  const w = u1 - u0, h = v1 - v0;
  // SVG's Y runs down; ours runs up.
  const root = svg('svg', { viewBox: `${u0} ${-v1} ${w} ${h}`, role: 'img', 'aria-label': `${s.title}, ${s.note}` });
  const d = s.polygons.map((p) => 'M' + p.map(([a, b]) => `${a} ${-b}`).join('L') + 'Z').join('');
  root.append(svg('path', { class: 'solid', d }));
  if (s.bed) root.append(svg('line', { class: 'bed', x1: u0, x2: u1, y1: 0, y2: 0 }));
  for (const p of s.pockets) {
    const cls = `pk ${p.kind}${p.cut ? '' : ' off'}${p.ok ? '' : ' no'}`;
    if (p.shape === 'rect') root.append(svg('rect', { class: cls, x: p.u0, y: -p.v1, width: p.u1 - p.u0, height: p.v1 - p.v0 }));
    else root.append(svg('circle', { class: cls, cx: p.cu, cy: -p.cv, r: p.r }));
  }
  // Mark the thinnest wall where this drawing can show it.
  const ax = { X: 0, Y: 1, Z: 2 };
  for (const p of r.pockets) {
    if (!isThin(p, r)) continue;
    const a = p.thin_at, b = p.thin_surface;
    const hidden = { front: 1, side: 0, plan: 2 }[s.id];
    if (Math.abs(a[hidden] - b[hidden]) > Math.max(0.6 * p.wall, 0.15)) continue;
    const iu = ax[s.h_axis], iv = ax[s.v_axis];
    root.append(svg('line', { class: 'thinline', x1: a[iu], y1: -a[iv], x2: b[iu], y2: -b[iv] }));
    root.append(svg('circle', { class: 'thindot', cx: b[iu], cy: -b[iv], r: 0.7 }));
  }
  if (s.left) {
    const tl = svg('text', { x: u0 + 1, y: -v0 - 1.2 }); tl.textContent = s.id === 'plan' ? 'left, front at the bottom' : s.left;
    const tr = svg('text', { x: u1 - 1, y: -v0 - 1.2, 'text-anchor': 'end' }); tr.textContent = s.right;
    root.append(tl, tr);
  }
  fig.append(root);
  const cap = el('figcaption');
  cap.append(el('span', null, s.title), el('span', null, s.note));
  fig.append(cap);
  return fig;
}

function renderSetup(r) {
  const pane = $('tab-setup');
  pane.replaceChildren();
  if (!r.setup) {
    pane.append(el('p', 'empty-note', 'Turning and scaling come after the mesh is fixed. See Checks.'));
    return;
  }
  const draft = { ...r.setup };
  const fileH = r.model.height / r.setup.scale;

  const f1 = el('div', 'field');
  f1.append(el('span', 'label', 'Which way is up'));
  const ch = el('div', 'choices');
  const areas = r.model.flat_areas || {};
  const best = Object.entries(areas).sort((a, b) => b[1] - a[1])[0];
  for (const key of Object.keys(DOWN_NAMES)) {
    const b = el('button', `choice${draft.down === key ? ' on' : ''}${best && best[0] === key && best[1] > 1 ? ' best' : ''}`);
    b.type = 'button';
    b.append(DOWN_NAMES[key], el('small', null, areas[key] > 0.5 ? `${Math.round(areas[key])} mm² flat base` : 'no flat base'));
    b.addEventListener('click', () => { draft.down = key; ch.querySelectorAll('.choice').forEach((x) => x.classList.toggle('on', x === b)); });
    ch.append(b);
  }
  f1.append(ch, el('p', 'hint', 'Pick the side the figure stands on. The largest flat side is usually it.'));
  pane.append(f1);

  const f2 = el('div', 'field');
  f2.append(el('span', 'label', 'Which way it faces'));
  const row = el('div', 'row');
  const yawLabel = el('span', 'unit num', `${draft.yaw}°`);
  const turn = (delta, text) => {
    const b = el('button', 'btn', text);
    b.type = 'button';
    b.addEventListener('click', () => { draft.yaw = (draft.yaw + delta + 360) % 360; yawLabel.textContent = `${draft.yaw}°`; });
    return b;
  };
  row.append(turn(90, 'Turn left'), turn(-90, 'Turn right'), yawLabel);
  f2.append(row, el('p', 'hint', 'The magnets sit side by side across the width, so the front matters. The bed is marked "front".'));
  pane.append(f2);

  const f3 = el('div', 'field');
  f3.append(el('span', 'label', 'Size'));
  const row3 = el('div', 'row');
  const hIn = el('input', 'inp'); hIn.type = 'text'; hIn.inputMode = 'decimal'; hIn.id = 'setHeight';
  hIn.setAttribute('aria-label', 'Height in millimetres');
  const sIn = el('input', 'inp'); sIn.type = 'text'; sIn.inputMode = 'decimal'; sIn.id = 'setScale';
  sIn.setAttribute('aria-label', 'Scale in percent');
  const sync = (from) => {
    if (from === 'h') { const v = parseFloat(hIn.value); if (v > 0) { draft.scale = v / fileH; sIn.value = (draft.scale * 100).toFixed(1); } }
    else if (from === 's') { const v = parseFloat(sIn.value); if (v > 0) { draft.scale = v / 100; hIn.value = (fileH * draft.scale).toFixed(1); } }
    else { hIn.value = (fileH * draft.scale).toFixed(1); sIn.value = (draft.scale * 100).toFixed(1); }
  };
  hIn.addEventListener('input', () => sync('h'));
  sIn.addEventListener('input', () => sync('s'));
  sync();
  row3.append(hIn, el('span', 'unit', 'mm tall'), sIn, el('span', 'unit', '%'));
  f3.append(row3, el('p', 'hint', 'The pockets are a fixed size, so settle the figure\u2019s size here, not in the slicer.'));
  pane.append(f3);

  const apply = el('div', 'apply-row');
  const go = el('button', 'btn primary', 'Apply and re-check');
  go.type = 'button';
  go.id = 'applySetup';
  go.addEventListener('click', () => reanalyze(draft));
  apply.append(go);
  pane.append(apply);

  const facts = el('div', 'model-facts');
  const fact = (k, v) => { const f = el('div', 'fact'); f.append(el('span', null, k), el('span', null, v)); return f; };
  facts.append(
    fact('File', `${r.model.format.toUpperCase()}, ${r.model.units}`),
    fact('Triangles', r.model.triangles.toLocaleString()),
    fact('Volume', `${r.model.volume_cm3} cm³`),
    fact('Touches the bed', `${r.model.contact_area} mm²`),
    fact('Checked in', `${r.seconds} s`),
  );
  pane.append(facts);
}

// ---- viewer controls --------------------------------------------------------
function setLook(look) {
  document.querySelectorAll('[data-look]').forEach((b) => b.classList.toggle('on', b.dataset.look === look));
  $('cutTools').hidden = look !== 'cut';
  $('viewer').classList.toggle('cutting', look === 'cut');
  viewer && viewer.setLook(look);
}
document.querySelectorAll('[data-look]').forEach((b) => b.addEventListener('click', () => setLook(b.dataset.look)));
document.querySelectorAll('[data-cam]').forEach((b) => b.addEventListener('click', () => viewer && viewer.view(b.dataset.cam)));
document.querySelectorAll('[data-cutaxis]').forEach((b) => b.addEventListener('click', () => {
  document.querySelectorAll('[data-cutaxis]').forEach((x) => x.classList.toggle('on', x === b));
  viewer && viewer.setCut(b.dataset.cutaxis, null);
}));
$('cutPos').addEventListener('input', (e) => viewer && viewer.setCut(null, e.target.value / 1000));

document.querySelectorAll('[role="tab"]').forEach((b) => b.addEventListener('click', () => {
  state.tab = b.dataset.tab;
  document.querySelectorAll('[role="tab"]').forEach((x) => x.setAttribute('aria-selected', String(x === b)));
  for (const t of ['checks', 'pockets', 'setup']) $(`tab-${t}`).hidden = t !== state.tab;
}));

// ---- choosing a file --------------------------------------------------------
const pick = () => $('file').click();
$('chooseBtn').addEventListener('click', (e) => { e.stopPropagation(); pick(); });
$('openBtn').addEventListener('click', pick);
$('drop').addEventListener('click', pick);
$('drop').addEventListener('keydown', (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); pick(); } });
$('file').addEventListener('change', (e) => { const f = e.target.files[0]; e.target.value = ''; if (f) upload(f); });
$('demoBtn').addEventListener('click', (e) => {
  e.stopPropagation();
  start(() => api('api/demo/robot', { method: 'POST' }), 'demo-robot.stl');
});
for (const ev of ['dragenter', 'dragover']) {
  window.addEventListener(ev, (e) => { e.preventDefault(); $('drop').classList.add('over'); });
}
window.addEventListener('dragleave', (e) => { if (!e.relatedTarget) $('drop').classList.remove('over'); });
window.addEventListener('drop', (e) => {
  e.preventDefault();
  $('drop').classList.remove('over');
  const f = e.dataTransfer && e.dataTransfer.files[0];
  if (f && !state.busy) upload(f);
});

// ---- settings -----------------------------------------------------------------
const GROUPS = [
  ['Magnet pockets', ['magnet_diameter', 'magnet_height', 'magnet_floor', 'magnet_spacing']],
  ['Chip pocket', ['chip_diameter', 'chip_height', 'gap_min', 'gap_max', 'chip_max_offset']],
  ['Walls', ['wall_target', 'wall_min']],
  ['Printing', ['layer_height', 'first_layer_height']],
];

async function openSettings() {
  const s = state.settings = await api('api/settings');
  const body = $('settingsBody');
  body.replaceChildren();
  $('settingsError').textContent = '';
  const row = (key, label, value, def, group) => {
    const r = el('div', 'set-row');
    const l = el('label', null, label); l.htmlFor = `set-${key}`;
    const i = el('input', 'inp'); i.id = `set-${key}`; i.type = 'text'; i.inputMode = 'decimal';
    i.value = value; i.dataset.key = key; i.dataset.group = group;
    r.append(l);
    if (String(value) !== String(def)) r.append(el('span', 'was', `default ${def}`));
    r.append(i, el('span', 'unit', group === 'spec' ? 'mm' : ''));
    return r;
  };
  for (const [title, keys] of GROUPS) {
    body.append(el('h3', 'set-group', title));
    for (const k of keys) body.append(row(k, s.labels[k], s.spec[k], s.defaults[k], 'spec'));
  }
  body.append(el('h3', 'set-group', 'Output'));
  const kr = el('div', 'set-row check');
  const kl = el('label', null, 'Keep the file\u2019s own coordinates in the export'); kl.htmlFor = 'set-keep';
  const ki = el('input'); ki.type = 'checkbox'; ki.id = 'set-keep'; ki.checked = !!s.spec.keep_position;
  kr.append(kl, ki);
  body.append(kr);
  body.append(el('h3', 'set-group', 'Housekeeping'));
  for (const k of Object.keys(s.app)) body.append(row(k, s.app_labels[k], s.app[k], s.app_defaults[k], 'app'));
  $('settingsDlg').showModal();
}

async function saveSettings() {
  const spec = {}, app = {};
  document.querySelectorAll('#settingsBody input[data-key]').forEach((i) => {
    (i.dataset.group === 'spec' ? spec : app)[i.dataset.key] = i.value.trim().replace(',', '.');
    i.classList.remove('bad');
  });
  spec.keep_position = $('set-keep').checked;
  try {
    await api('api/settings', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ spec, app }) });
    $('settingsDlg').close();
    if (state.model && state.result && state.result.setup) reanalyze(state.setup);
  } catch (e) {
    const problems = (e.body && e.body.problems) || {};
    for (const k of Object.keys(problems)) $(`set-${k}`)?.classList.add('bad');
    $('settingsError').textContent = Object.values(problems)[0] || e.message;
  }
}
$('settingsBtn').addEventListener('click', openSettings);
$('settingsSave').addEventListener('click', saveSettings);
$('settingsReset').addEventListener('click', () => {
  const s = state.settings;
  document.querySelectorAll('#settingsBody input[data-key]').forEach((i) => {
    i.value = (i.dataset.group === 'spec' ? s.defaults : s.app_defaults)[i.dataset.key];
  });
  $('set-keep').checked = false;
});

// ---- recent -------------------------------------------------------------------
async function openRecent() {
  const { models } = await api('api/models');
  const body = $('recentBody');
  body.replaceChildren();
  if (!models.length) body.append(el('p', 'empty-note', 'Nothing here yet. Models you upload are kept for a while so you can come back to them.'));
  for (const m of models) {
    const row = el('div', 'recent');
    row.append(el('span', `dot ${m.status || ''}`));
    const open = el('button', 'open'); open.type = 'button';
    open.append(el('span', 'nm', m.name), el('span', 'st', m.headline || 'Not checked yet'));
    open.addEventListener('click', () => { $('recentDlg').close(); history.replaceState(null, '', `#${m.id}`); setBusy(true, 'Opening', 0.3); showStage(); load(m.id, true).catch((e) => { setBusy(false); welcomeError(e.message); }); });
    const del = el('button', 'btn small quiet', 'Delete'); del.type = 'button';
    del.addEventListener('click', async () => { await api(`api/models/${m.id}`, { method: 'DELETE' }); row.remove(); });
    row.append(open, del);
    body.append(row);
  }
  $('recentDlg').showModal();
}
$('recentBtn').addEventListener('click', openRecent);

// ---- start ----------------------------------------------------------------------
if (location.hash.length > 6) {
  showStage();
  setBusy(true, 'Opening', 0.3);
  load(location.hash.slice(1), true).catch(() => { history.replaceState(null, '', './'); setBusy(false); welcomeError('That model is no longer here. Upload it again.'); });
}
if ('serviceWorker' in navigator) navigator.serviceWorker.register('sw.js').catch(() => {});
window.soundpost = { state, get viewer() { return viewer; } };
