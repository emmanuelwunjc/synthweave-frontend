/* synthweave demo front end.
 *
 * The server does every calculation. This file holds one payload object,
 * keeps the form controls and the JSON editor pointing at it, posts it, and
 * renders what comes back. No statistics are computed here, so nothing on
 * screen can disagree with the package.
 */

'use strict';

const $ = (id) => document.getElementById(id);

const state = {
  presets: [],
  limits: {},
  payload: null,
  result: null,
  verify: null,
  pane: 'tables',
};

/* ------------------------------------------------------------- utils --- */

const esc = (value) =>
  String(value).replace(/[&<>"']/g, (c) =>
    ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

const num = (value) =>
  typeof value === 'number' ? value.toLocaleString('en-US') : String(value ?? '');

const pct = (value) => `${(value * 100).toFixed(1)}%`;

/** Identifier tags declared anywhere in the current payload. */
function identifierTags() {
  const tags = new Set();
  for (const entity of state.payload?.entities ?? []) {
    for (const ident of entity.identifiers ?? []) tags.add(ident.tag);
  }
  return tags;
}

function cell(value) {
  if (value === null || value === undefined || value === '') {
    return '<td class="is-null">null</td>';
  }
  return `<td>${esc(value)}</td>`;
}

async function post(path, body) {
  const response = await fetch(path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  const data = await response.json().catch(() => ({ error: 'server returned no JSON' }));
  if (!response.ok) throw new Error(data.error || `request failed (${response.status})`);
  return data;
}

function banner(kind, title, detail) {
  $('status').innerHTML = `
    <div class="banner banner-${kind}">
      <div><strong>${esc(title)}</strong>${detail ? ` ${esc(detail)}` : ''}</div>
    </div>`;
}

function clearBanner() { $('status').innerHTML = ''; }

/* -------------------------------------------------------- payload i/o --- */

function writeEditor() {
  $('payload').value = JSON.stringify(state.payload, null, 2);
  setPayloadStatus('Valid JSON.', false);
}

function setPayloadStatus(message, isError) {
  const el = $('payload-status');
  el.textContent = message;
  el.classList.toggle('is-error', Boolean(isError));
}

/** Read the editor into state. Returns false and flags the field on bad JSON. */
function readEditor() {
  try {
    const parsed = JSON.parse($('payload').value);
    if (typeof parsed !== 'object' || parsed === null || Array.isArray(parsed)) {
      throw new Error('the payload must be a JSON object');
    }
    state.payload = parsed;
    setPayloadStatus('Valid JSON.', false);
    syncControls();
    return true;
  } catch (error) {
    setPayloadStatus(`Not valid JSON: ${error.message}`, true);
    return false;
  }
}

/** Push payload values into the form controls. */
function syncControls() {
  const p = state.payload;
  $('seed').value = p.seed ?? 0;
  $('chunk-size').value = p.chunk_size ?? 100000;

  const entity = (p.entities ?? [])[0];
  $('entity-count').value = entity ? (entity.count?.value ?? entity.count) : '';
  $('entity-name').textContent = entity ? `(${entity.name})` : '';
  $('entity-count').max = state.limits.max_entity_count ?? 250000;
  $('entity-help').textContent =
    `Entities are never materialised. This demo caps the population at ` +
    `${num(state.limits.max_entity_count ?? 0)}; the library has no such cap.`;

  const synth = $('toggle-synth');
  const hasSynth = Boolean(p.synthesizer && (p.synthesizer.columns ?? []).length);
  synth.disabled = !hasSynth;
  synth.checked = hasSynth && Boolean(p.synthesizer.enabled);
  synth.closest('.stage-item').title = hasSynth
    ? '' : 'This scenario declares no columns to synthesize.';

  const noise = $('toggle-noise');
  const hasNoise = Boolean(p.noise && Object.keys(p.noise).length);
  noise.disabled = !hasNoise;
  noise.checked = hasNoise && p.noise_enabled !== false;
  noise.closest('.stage-item').title = hasNoise
    ? '' : 'This scenario declares no noise operations.';
}

/** The payload as the server should receive it, honouring the stage toggles. */
function outgoingPayload() {
  const p = structuredClone(state.payload);
  if (p.synthesizer) p.synthesizer.enabled = $('toggle-synth').checked;
  if (!$('toggle-noise').checked) p.noise = {};
  delete p.noise_enabled;
  return p;
}

/* ----------------------------------------------------------- requests --- */

async function withBusy(button, work) {
  button.classList.add('is-busy');
  button.disabled = true;
  $('verify').disabled = true;
  $('run').disabled = true;
  try {
    await work();
  } catch (error) {
    banner('error', 'Run failed.', error.message);
  } finally {
    button.classList.remove('is-busy');
    $('verify').disabled = false;
    $('run').disabled = false;
  }
}

async function runPipeline() {
  if (!readEditor()) {
    banner('error', 'Fix the schema JSON first.', $('payload-status').textContent);
    return;
  }
  await withBusy($('run'), async () => {
    clearBanner();
    state.result = await post('/api/run', outgoingPayload());
    state.verify = null;
    $('empty').hidden = true;
    $('output').hidden = false;
    renderAll();
    $('results').focus({ preventScroll: true });
  });
}

async function runVerify() {
  if (!readEditor()) {
    banner('error', 'Fix the schema JSON first.', $('payload-status').textContent);
    return;
  }
  await withBusy($('verify'), async () => {
    clearBanner();
    state.verify = await post('/api/verify', outgoingPayload());
    if (!state.result) state.result = await post('/api/run', outgoingPayload());
    $('empty').hidden = true;
    $('output').hidden = false;
    renderAll();
    selectPane('determinism');
  });
}

/* ------------------------------------------------------------ render --- */

function renderAll() {
  renderStats();
  renderTables();
  renderLinkage();
  renderStructure();
  renderProvenance();
  renderDeterminism();
  renderPipeline();
}

function renderStats() {
  const r = state.result;
  const active = Object.entries(r.stages).filter(([, on]) => on).map(([name]) => name);
  const tiles = [
    { label: 'Rows produced', value: num(r.run.rows), note: `${Object.keys(r.tables).length} tables` },
    { label: 'Wall clock', value: `${num(Math.round(r.run.elapsed_ms))} ms`,
      note: r.run.rows_per_second ? `${num(r.run.rows_per_second)} rows/s` : '' },
    { label: 'Seed', value: esc(r.run.seed), note: `chunk size ${num(r.run.chunk_size)}` },
    { label: 'Stages run', value: String(active.length), note: active.join(', ') },
    { label: 'Output digest', value: r.digest.slice(0, 16), mono: true,
      note: 'sha256 over every table' },
  ];
  $('stats').innerHTML = tiles.map((t) => `
    <li class="stat">
      <div class="stat-label">${esc(t.label)}</div>
      <div class="stat-value${t.mono ? ' is-mono' : ''}">${t.value}</div>
      ${t.note ? `<div class="stat-note">${esc(t.note)}</div>` : ''}
    </li>`).join('');
}

function renderTables() {
  const r = state.result;
  const ids = identifierTags();

  $('pane-tables').innerHTML = r.order.map((name) => {
    const t = r.tables[name];
    if (!t) return '';
    const header = t.columns.map((c) => `
      <th scope="col">${esc(c)}<span>${esc(t.dtypes[c] ?? '')}</span></th>`).join('');
    const body = t.rows.map((row) => `<tr>${row.map((value, i) => {
      const html = cell(value);
      return ids.has(t.columns[i]) && value !== null
        ? html.replace('<td>', '<td class="is-id">') : html;
    }).join('')}</tr>`).join('');

    return `
      <article class="card">
        <header class="card-head">
          <h3 class="card-title">${esc(name)}</h3>
          <span class="card-meta">${num(t.row_count)} rows</span>
          <span class="card-meta">${t.column_count} columns</span>
          <span class="card-meta mono">${esc(r.table_digests[name])}</span>
        </header>
        <div class="table-scroll">
          <table class="data-table">
            <thead><tr>${header}</tr></thead>
            <tbody>${body}</tbody>
          </table>
        </div>
        <p class="table-foot">First ${t.rows.length} of ${num(t.row_count)} rows.
           Identifier columns are highlighted.</p>
      </article>`;
  }).join('');
}

function renderLinkage() {
  const links = state.result.links;
  if (!links.length) {
    $('pane-linkage').innerHTML = emptyPane('No identifiers declared, so nothing links.');
    return;
  }

  $('pane-linkage').innerHTML = `
    <div class="callout">
      An identifier is <code>f(seed, entity, tag)</code>. No lookup table exists, and no
      table was consulted while another was written. The overlaps below are therefore a
      property of the derivation, not of bookkeeping.
    </div>` + links.map((link) => {
    const pairs = link.pairs.map((p) => `
      <div class="bar-row">
        <span class="bar-label mono">${esc(p.left)} &cap; ${esc(p.right)}</span>
        <div class="bar-track">
          <div class="bar-fill" style="width:${(p.share_of_smaller * 100).toFixed(1)}%"></div>
        </div>
        <span class="bar-value">${pct(p.share_of_smaller)}</span>
      </div>
      <p class="bar-count">${num(p.shared)} shared values, of the smaller table's distinct set.</p>`)
      .join('');

    const samples = link.sample.map((s) => `
      <div class="card-lede"><strong class="mono">${esc(link.tag)} = ${esc(s.value)}</strong></div>
      <div class="match-grid">
        ${Object.entries(s.rows).map(([table, row]) => `
          <div class="match-box">
            <h4>${esc(table)}</h4>
            <dl class="kv">
              ${Object.entries(row).map(([k, v]) => `
                <dt>${esc(k)}</dt>
                <dd class="${k === link.tag ? 'is-match' : ''}">${v === null ? 'null' : esc(v)}</dd>`)
                .join('')}
            </dl>
          </div>`).join('')}
      </div>`).join('');

    return `
      <article class="card">
        <header class="card-head">
          <h3 class="card-title">${esc(link.tag)}</h3>
          <span class="card-meta">carried by ${link.tables.map(esc).join(', ') || 'no table'}</span>
        </header>
        <div class="card-body">
          ${pairs || '<p class="card-lede">Only one table carries this identifier, so there is nothing to join.</p>'}
          ${samples ? `<hr style="border:0;border-top:1px solid var(--border);margin:2px 0">${samples}` : ''}
        </div>
      </article>`;
  }).join('');
}

function renderStructure() {
  const reports = state.result.structure;
  if (!reports.length) {
    $('pane-structure').innerHTML = emptyPane(
      'This scenario declares no <code>Conditional</code> rules, so every column was drawn ' +
      'independently and there is no inter-column relationship to show. That is exactly the ' +
      'case the docs warn about: fit a model on output like this and it learns nothing, ' +
      'because there is nothing there. Switch to a preset that declares one.');
    return;
  }

  $('pane-structure').innerHTML = `
    <div class="callout">
      Structure has to come from somewhere. A generator drawing every column independently
      produces a table with no inter-column relationships, and a model fitted on that learns
      nothing. These differences exist because a <code>Conditional</code> rule declared them.
    </div>` + reports.map((rep) => {
    const max = Math.max(...rep.rows.map((r) => r.mean)) || 1;
    const bars = rep.rows.map((r) => `
      <div class="bar-row">
        <span class="bar-label">${esc(r.group)}</span>
        <div class="bar-track">
          <div class="bar-fill" style="width:${((r.mean / max) * 100).toFixed(1)}%"></div>
        </div>
        <span class="bar-value">${num(Math.round(r.mean))}</span>
      </div>`).join('');

    const rows = rep.rows.map((r) => `
      <tr><td>${esc(r.group)}</td><td>${num(Math.round(r.mean))}</td><td>${num(r.count)}</td></tr>`)
      .join('');

    return `
      <article class="card">
        <header class="card-head">
          <h3 class="card-title">${esc(rep.table)}</h3>
          <span class="card-meta">mean ${esc(rep.measure)} by ${esc(rep.by)}</span>
        </header>
        <div class="card-body">
          <div class="bars" role="img"
               aria-label="Mean ${esc(rep.measure)} by ${esc(rep.by)}: ${
                 rep.rows.map((r) => `${r.group} ${Math.round(r.mean)}`).join(', ')}">
            ${bars}
          </div>
        </div>
        <div class="table-scroll">
          <table class="data-table">
            <caption class="sr-only">Mean ${esc(rep.measure)} by ${esc(rep.by)}</caption>
            <thead><tr>
              <th scope="col">${esc(rep.by)}</th>
              <th scope="col">mean ${esc(rep.measure)}</th>
              <th scope="col">rows</th>
            </tr></thead>
            <tbody>${rows}</tbody>
          </table>
        </div>
      </article>`;
  }).join('');
}

function renderProvenance() {
  const rows = state.result.provenance;
  const unjustified = new Set(state.result.unjustified);
  const counts = rows.reduce((acc, r) => (acc[r.origin] = (acc[r.origin] ?? 0) + 1, acc), {});

  const badge = (origin) => {
    const cls = { 'user-provided': 'badge-user', modeled: 'badge-modeled', cited: 'badge-cited' };
    return `<span class="badge ${cls[origin] ?? 'badge-neutral'}">${esc(origin)}</span>`;
  };

  const table = (list) => `
    <div class="table-scroll">
      <table class="data-table">
        <thead><tr>
          <th scope="col">config path</th><th scope="col">value</th>
          <th scope="col">origin</th><th scope="col">note</th>
        </tr></thead>
        <tbody>${list.map((r) => `
          <tr>
            <td>${esc(r.path)}</td>
            <td>${r.value === null ? '<span class="is-null">null</span>' : esc(r.value)}</td>
            <td>${badge(r.origin)}</td>
            <td style="white-space:normal;max-width:44ch">${r.note ? esc(r.note) : '<span class="is-null">&mdash;</span>'}</td>
          </tr>`).join('')}
        </tbody>
      </table>
    </div>`;

  const audit = rows.filter((r) => unjustified.has(r.path));

  $('pane-provenance').innerHTML = `
    <div class="callout ${audit.length ? 'is-warn' : 'is-good'}">
      ${audit.length
        ? `${audit.length} of ${rows.length} values are tagged <code>modeled</code>: library
           defaults or bare assumptions. <code>result.unjustified()</code> returns exactly these,
           which is the list to defend before publishing.`
        : `Every one of the ${rows.length} recorded values is user-provided or cited.
           <code>result.unjustified()</code> is empty.`}
    </div>
    ${audit.length ? `
      <article class="card">
        <header class="card-head"><h3 class="card-title">unjustified()</h3>
          <span class="card-meta">${audit.length} values</span></header>
        ${table(audit)}
      </article>` : ''}
    <article class="card">
      <header class="card-head">
        <h3 class="card-title">Full provenance record</h3>
        ${Object.entries(counts).map(([k, v]) =>
          `<span class="card-meta">${esc(k)}: ${v}</span>`).join('')}
      </header>
      ${table(rows)}
      <p class="table-foot">Also available as <code>result.provenance.to_frame()</code>, which is
         what a methods section would print.</p>
    </article>`;
}

function renderDeterminism() {
  const pane = $('pane-determinism');
  const v = state.verify;

  if (!v) {
    pane.innerHTML = `
      <div class="callout">
        There is no RNG anywhere in synthweave. Every value is
        <code>f(seed, stable key, salt)</code>, so output cannot depend on row order or on
        where a chunk boundary fell. Press <strong>Prove determinism</strong> to run this exact
        config three times at wildly different chunk sizes and compare the output byte for byte.
      </div>`;
    return;
  }

  const rows = v.runs.map((run) => `
    <tr>
      <td>${num(run.chunk_size)}</td>
      <td>${num(run.rows)}</td>
      <td>${num(Math.round(run.elapsed_ms))} ms</td>
      <td>${esc(run.digest.slice(0, 24))}&hellip;</td>
    </tr>`).join('');

  pane.innerHTML = `
    <div class="callout ${v.identical ? 'is-good' : 'is-warn'}">
      ${v.identical
        ? `Three runs at chunk sizes ${v.chunk_sizes.map(num).join(', ')} produced
           <strong>one distinct digest</strong>. The bytes are identical. Chunk size is a
           memory knob and nothing else.`
        : `The runs produced ${v.distinct_digests} distinct digests. That is a bug: report it
           against <code>docs/ISSUES.md</code>.`}
    </div>
    <article class="card">
      <header class="card-head">
        <h3 class="card-title">Same config, three chunk sizes</h3>
        <span class="card-meta">sha256 over every table, CSV encoded</span>
      </header>
      <div class="table-scroll">
        <table class="data-table">
          <thead><tr>
            <th scope="col">chunk size</th><th scope="col">rows</th>
            <th scope="col">wall clock</th><th scope="col">digest</th>
          </tr></thead>
          <tbody>${rows}</tbody>
        </table>
      </div>
      <p class="table-foot">The package's own suite asserts the same property in
         <code>tests/test_pipeline.py</code>. This runs it live against your config.</p>
    </article>`;
}

function renderPipeline() {
  const r = state.result;
  const stages = [
    ['generate', '1. Generate', 'Rows drawn from entities, grains, and column rules.'],
    ['synthesize', '2. Synthesize', 'Sequential CART against a selectable structure source.'],
    ['link', '3a. Link', 'Deterministic cross-table identifiers.'],
    ['noise', '3b. Noise', 'Typos, OCR confusions, missingness.'],
  ];

  const chips = stages.map(([key, label, blurb]) => `
    <div class="stat">
      <div class="stat-label">${esc(label)}</div>
      <div class="stat-value" style="font-size:1rem;color:${r.stages[key] ? 'var(--accent)' : 'var(--text-faint)'}">
        ${r.stages[key] ? 'ran' : 'skipped'}
      </div>
      <div class="stat-note">${esc(blurb)}</div>
    </div>`).join('');

  const perTable = Object.entries(r.metadata).map(([table, byStage]) => `
    <article class="card">
      <header class="card-head"><h3 class="card-title">${esc(table)}</h3>
        <span class="card-meta">${Object.keys(byStage).join(', ')}</span></header>
      <div class="card-body">
        <pre class="code-block">${esc(JSON.stringify(byStage, null, 2))}</pre>
      </div>
    </article>`).join('');

  $('pane-pipeline').innerHTML = `
    <ul class="stat-row" style="list-style:none;margin:0;padding:0">${chips}</ul>
    <div class="callout">
      Every stage reports what it did through <code>ctx.report(...)</code>, and it surfaces on
      <code>result.metadata</code>. Realized noise rates and the synthesizer's fit size are
      visible at the public API, with no reaching into stage internals.
    </div>
    ${perTable}`;
}

function emptyPane(message) {
  return `<div class="callout">${message}</div>`;
}

/* -------------------------------------------------------------- tabs --- */

function selectPane(name) {
  state.pane = name;
  document.querySelectorAll('.tab').forEach((tab) => {
    const on = tab.dataset.pane === name;
    tab.setAttribute('aria-selected', String(on));
    tab.tabIndex = on ? 0 : -1;
    $(`pane-${tab.dataset.pane}`).hidden = !on;
  });
}

function wireTabs() {
  const tabs = [...document.querySelectorAll('.tab')];
  tabs.forEach((tab, index) => {
    tab.addEventListener('click', () => selectPane(tab.dataset.pane));
    tab.addEventListener('keydown', (event) => {
      const step = { ArrowRight: 1, ArrowLeft: -1, Home: -index, End: tabs.length - 1 - index };
      if (!(event.key in step)) return;
      event.preventDefault();
      const next = tabs[(index + step[event.key] + tabs.length) % tabs.length];
      next.focus();
      selectPane(next.dataset.pane);
    });
  });
  selectPane('tables');
}

/* -------------------------------------------------------------- boot --- */

function applyPreset(id) {
  const preset = state.presets.find((p) => p.id === id);
  if (!preset) return;
  state.payload = structuredClone(preset.payload);
  $('preset-blurb').textContent = preset.blurb;
  syncControls();
  writeEditor();
}

function wireControls() {
  $('preset').addEventListener('change', (e) => applyPreset(e.target.value));

  const editField = (id, apply) => $(id).addEventListener('change', (e) => {
    apply(e.target.value);
    writeEditor();
  });

  editField('seed', (value) => {
    const asNumber = Number(value);
    state.payload.seed = value.trim() !== '' && Number.isFinite(asNumber) ? asNumber : value;
  });
  editField('chunk-size', (value) => { state.payload.chunk_size = Number(value); });
  editField('entity-count', (value) => {
    const entity = (state.payload.entities ?? [])[0];
    if (!entity) return;
    if (entity.count && typeof entity.count === 'object') entity.count.value = Number(value);
    else entity.count = Number(value);
  });

  $('payload').addEventListener('change', readEditor);
  $('format-json').addEventListener('click', () => { if (readEditor()) writeEditor(); });

  $('toggle-noise').addEventListener('change', (e) => { state.payload.noise_enabled = e.target.checked; });

  $('run').addEventListener('click', runPipeline);
  $('verify').addEventListener('click', runVerify);

  $('theme-toggle').addEventListener('click', () => {
    const root = document.documentElement;
    const dark = matchMedia('(prefers-color-scheme: dark)').matches;
    const current = root.dataset.theme === 'auto' ? (dark ? 'dark' : 'light') : root.dataset.theme;
    root.dataset.theme = current === 'dark' ? 'light' : 'dark';
    localStorage.setItem('sw-theme', root.dataset.theme);
  });
}

async function boot() {
  const saved = localStorage.getItem('sw-theme');
  if (saved) document.documentElement.dataset.theme = saved;

  wireTabs();
  wireControls();

  try {
    const meta = await (await fetch('/api/presets')).json();
    state.presets = meta.presets;
    state.limits = meta.limits;
    $('version-pill').textContent = `v${meta.version}`;
    $('preset').innerHTML = meta.presets
      .map((p) => `<option value="${esc(p.id)}">${esc(p.label)}</option>`).join('');
    applyPreset(meta.presets[0].id);
  } catch (error) {
    banner('error', 'Could not reach the demo server.', error.message);
  }
}

boot();
