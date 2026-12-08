'use strict';

const byId = id => document.getElementById(id);
const referencePattern = /^[A-Z2-7]{6}$/;
const views = {
  catalog: byId('catalog-view'),
  case: byId('case-view'),
  leaderboard: byId('leaderboard-view'),
};
const search = byId('case-search');
const difficulty = byId('difficulty-filter');
const progress = byId('progress-filter');
const flag = byId('flag-input');
const submit = byId('submit-flag');
const hintButton = byId('request-hint');
const caseDrafts = new Map();
let catalog = [];
let player = null;
let activeCase = null;
let routeVersion = 0;
let catalogVersion = 0;
let resumeCase = null;

function element(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (className) node.className = className;
  return node;
}

function message(target, text = '', kind = '') {
  target.textContent = text;
  target.hidden = !text;
  target.dataset.kind = kind;
}

async function api(path, payload) {
  const options = { credentials: 'same-origin', cache: 'no-store' };
  if (payload !== undefined) {
    options.method = 'POST';
    options.headers = { 'Content-Type': 'application/json' };
    options.body = JSON.stringify(payload);
  }
  let response;
  try {
    response = await fetch(path, options);
  } catch (_) {
    throw new Error('Could not reach the local CTF service. Try again.');
  }
  const data = await response.json().catch(() => null);
  if (!response.ok) throw new Error(data?.error || `The CTF service returned HTTP ${response.status}.`);
  if (!data) throw new Error('The CTF service returned an unreadable response.');
  return data;
}

function label(value) {
  return String(value || '').replaceAll(/[-_]+/g, ' ').replace(/\b[a-z]/g, letter => letter.toUpperCase());
}

function updatePlayer() {
  const name = player?.display_name;
  byId('player-form').hidden = Boolean(name);
  byId('player-active').hidden = !name;
  byId('player-display').textContent = name || '';
  byId('nav-player').textContent = name || 'Player';
  byId('case-total').textContent = catalog.length || '—';
  byId('case-solved').textContent = player?.solved ?? 0;
  byId('run-score').textContent = player?.score ?? 0;
  if (activeCase) renderSolveState();
}

function renderDirectory() {
  const words = search.value.trim().toLowerCase().split(/\s+/).filter(Boolean);
  const matches = catalog.filter(item => {
    if (difficulty.value && item.difficulty !== difficulty.value) return false;
    if (progress.value === 'solved' && !item.solved) return false;
    if (progress.value === 'open' && item.solved) return false;
    const text = [item.machine_id, item.title, item.category, item.product, item.service, item.stack]
      .join(' ').toLowerCase();
    return words.every(word => text.includes(word));
  });
  const items = matches.map(item => {
    const link = element('a', undefined, 'challenge-link');
    link.href = `#${item.machine_id}`;
    const copy = element('span', undefined, 'challenge-copy');
    copy.append(element('strong', item.title), element('small', [item.product, label(item.category)].filter(Boolean).join(' · ')));
    const status = element('span', undefined, 'case-status');
    status.append(element('span', label(item.difficulty)), element('span', item.solved ? 'Solved' : `${item.points} pts`, item.solved ? 'done' : ''));
    link.append(element('span', item.machine_id, 'case-id'), copy, status);
    return link;
  });
  byId('challenge-list').replaceChildren(...items);
  byId('result-count').textContent = `${matches.length} of ${catalog.length} cases`;
  if (catalog.length) message(byId('catalog-feedback'), matches.length ? '' : 'No cases match these filters.');
}

async function loadCatalog() {
  const version = ++catalogVersion;
  byId('challenge-list').setAttribute('aria-busy', 'true');
  byId('retry-catalog').hidden = true;
  message(byId('catalog-feedback'));
  try {
    const data = await api('/api/challenges');
    if (version !== catalogVersion) return;
    if (!Array.isArray(data.challenges)) throw new Error('Challenge directory is unavailable.');
    catalog = data.challenges;
    player = data.player;
    const selected = difficulty.value;
    const order = ['easy', 'medium', 'hard', 'impossible'];
    const values = [...new Set(catalog.map(item => item.difficulty))];
    values.sort((a, b) => (order.indexOf(a) + 1 || 99) - (order.indexOf(b) + 1 || 99));
    difficulty.replaceChildren(new Option('All difficulties', ''), ...values.map(value => new Option(label(value), value)));
    difficulty.value = values.includes(selected) ? selected : '';
    updatePlayer();
    renderDirectory();
  } catch (error) {
    if (version !== catalogVersion) return;
    byId('result-count').textContent = '';
    message(byId('catalog-feedback'), error.message, 'error');
    byId('retry-catalog').hidden = false;
  } finally {
    if (version === catalogVersion) byId('challenge-list').setAttribute('aria-busy', 'false');
  }
}

function safeMachineLink(raw) {
  try {
    const url = new URL(raw);
    const local = ['127.0.0.1', 'localhost', 'arena.localhost'].includes(url.hostname) || url.hostname.endsWith('.arena.localhost');
    return local && url.protocol === 'http:' && !url.username && !url.password ? url.href : '';
  } catch (_) {
    return '';
  }
}

function getDraft(challenge) {
  if (!caseDrafts.has(challenge.machine_id)) caseDrafts.set(challenge.machine_id, { selection: [], flag: '' });
  return caseDrafts.get(challenge.machine_id);
}

function renderEvidence(challenge) {
  const tables = challenge.evidence.map((evidence, index) => {
    const group = element('section');
    const heading = element('h3', evidence.title);
    heading.id = `evidence-table-${index + 1}`;
    group.setAttribute('aria-labelledby', heading.id);
    const viewport = element('div', undefined, 'table-scroll');
    viewport.tabIndex = 0;
    viewport.setAttribute('role', 'region');
    viewport.setAttribute('aria-label', `${evidence.title} table, scrollable`);
    const table = element('table');
    const header = table.createTHead().insertRow();
    for (const column of evidence.columns) {
      const headingCell = element('th', column);
      headingCell.scope = 'col';
      header.append(headingCell);
    }
    const body = table.createTBody();
    for (const values of evidence.rows) {
      const row = body.insertRow();
      values.forEach((value, column) => {
        const cell = row.insertCell();
        if (column === 0 && referencePattern.test(value)) {
          const button = element('button', value, 'ref-button');
          button.type = 'button';
          button.dataset.reference = value;
          button.setAttribute('aria-label', `Select reference ${value}`);
          button.setAttribute('aria-pressed', 'false');
          button.addEventListener('click', () => toggleReference(value));
          cell.append(button);
        } else {
          cell.textContent = value ?? '';
        }
      });
    }
    viewport.append(table);
    group.append(heading, viewport);
    return group;
  });
  byId('evidence-tables').replaceChildren(...tables);
}

function renderSelection() {
  const { challenge, draft } = activeCase;
  const count = draft.selection.length;
  const required = challenge.required_references;
  byId('ref-count').textContent = `${count} / ${required}`;
  const items = draft.selection.map((ref, index) => {
    const item = element('li');
    item.append(element('span', `${index + 1}.`), element('code', ref));
    const remove = element('button', '×');
    remove.type = 'button';
    remove.setAttribute('aria-label', `Remove reference ${ref}`);
    remove.addEventListener('click', () => {
      toggleReference(ref);
      byId('evidence-tables').querySelector(`[data-reference="${ref}"]`)?.focus();
    });
    item.append(remove);
    return item;
  });
  byId('selected-refs').replaceChildren(...items);
  for (const button of byId('evidence-tables').querySelectorAll('[data-reference]')) {
    const selected = draft.selection.includes(button.dataset.reference);
    button.setAttribute('aria-pressed', String(selected));
    button.closest('tr').toggleAttribute('data-selected', selected);
    button.disabled = challenge.solved;
  }
  byId('assemble-flag').disabled = count !== required || challenge.solved;
  byId('clear-selection').disabled = count === 0 || challenge.solved;
}

function toggleReference(ref) {
  if (!activeCase || activeCase.challenge.solved) return;
  const { challenge, draft } = activeCase;
  const position = draft.selection.indexOf(ref);
  if (position >= 0) draft.selection.splice(position, 1);
  else if (draft.selection.length < challenge.required_references) draft.selection.push(ref);
  else {
    message(byId('selection-feedback'), 'Remove a reference before adding another.', 'error');
    return;
  }
  message(byId('selection-feedback'));
  renderSelection();
}

function renderSolveState() {
  const { challenge, draft, pending } = activeCase;
  const solved = challenge.solved;
  const limit = challenge.attempt_limit;
  const used = challenge.attempts;
  const exhausted = Number.isFinite(limit) && used >= limit;
  byId('case-points').textContent = `${challenge.points} pts`;
  byId('attempt-status').textContent = Number.isFinite(limit) ? `${used} of ${limit} attempts used` : '';
  byId('solve-controls').hidden = solved;
  byId('solved-panel').hidden = !solved;
  message(byId('solved-explanation'), solved ? challenge.explanation : '');
  byId('case-player-link').hidden = Boolean(player) || solved;
  flag.disabled = !player || exhausted || solved || pending;
  if (flag.value !== draft.flag) flag.value = draft.flag;
  submit.disabled = flag.disabled;
  hintButton.disabled = !player || solved || pending || challenge.hint_used;
  hintButton.textContent = challenge.hint_used ? 'Hint revealed' : 'Reveal hint';
  byId('hint-cost').hidden = challenge.hint_used;
  message(byId('hint-result'), challenge.hint || '');
  renderSelection();
}

function renderCase(challenge) {
  activeCase = { challenge, draft: getDraft(challenge), pending: false };
  byId('case-kicker').textContent = [challenge.machine_id, label(challenge.difficulty), label(challenge.category)].filter(Boolean).join(' · ');
  byId('case-title').textContent = challenge.title;
  byId('case-brief').textContent = challenge.brief;
  byId('case-objective').textContent = challenge.objective;
  const link = byId('live-machine');
  const machine = safeMachineLink(challenge.base_url) || safeMachineLink(challenge.domain_url);
  link.hidden = !machine;
  if (machine) link.href = machine;
  else link.removeAttribute('href');
  const refs = Array(challenge.required_references).fill('XXXXXX').join('-');
  const format = `VA{${challenge.machine_id}:${refs}}`;
  flag.placeholder = format;
  byId('flag-format').textContent = `${format} · ${challenge.required_references} six-character references, in the required order.`;
  message(byId('case-feedback'));
  message(byId('selection-feedback'));
  renderEvidence(challenge);
  renderSolveState();
  byId('case-body').hidden = false;
}

async function loadCase(id, version, focus) {
  byId('case-body').hidden = true;
  message(byId('case-loading'), 'Loading the machine case…');
  try {
    const data = await api(`/api/challenges/${id}`);
    if (version !== routeVersion) return;
    renderCase(data.challenge);
    message(byId('case-loading'));
    if (focus) byId('case-title').focus({ preventScroll: true });
  } catch (error) {
    if (version === routeVersion) message(byId('case-loading'), error.message, 'error');
  }
}

function renderLeaderboard(rows) {
  if (!rows.length) {
    byId('scoreboard').replaceChildren();
    message(byId('leaderboard-feedback'), 'No players on the scoreboard yet.');
    return;
  }
  const table = element('table');
  const header = table.createTHead().insertRow();
  for (const title of ['Rank', 'Player', 'Solved', 'Score']) {
    const cell = element('th', title);
    cell.scope = 'col';
    header.append(cell);
  }
  const body = table.createTBody();
  for (const row of rows) {
    const tr = body.insertRow();
    for (const value of [row.rank, row.display_name, row.solved, row.score]) tr.insertCell().textContent = value;
  }
  byId('scoreboard').replaceChildren(table);
}

async function loadLeaderboard(version = routeVersion) {
  byId('scoreboard').setAttribute('aria-busy', 'true');
  byId('retry-leaderboard').hidden = true;
  message(byId('leaderboard-feedback'), 'Loading scoreboard…');
  try {
    const data = await api('/api/leaderboard');
    if (version !== routeVersion) return;
    message(byId('leaderboard-feedback'));
    renderLeaderboard(data.leaderboard);
  } catch (error) {
    if (version !== routeVersion) return;
    message(byId('leaderboard-feedback'), error.message, 'error');
    byId('retry-leaderboard').hidden = false;
  } finally {
    if (version === routeVersion) byId('scoreboard').setAttribute('aria-busy', 'false');
  }
}

function showRoute(focus = true) {
  const hash = location.hash.slice(1);
  const machine = /^M\d{2}$/.test(hash);
  const target = machine ? 'case' : hash === 'leaderboard' ? 'leaderboard' : 'catalog';
  const version = ++routeVersion;
  activeCase = null;
  Object.entries(views).forEach(([name, section]) => { section.hidden = name !== target; });
  byId('nav-challenges').removeAttribute('aria-current');
  byId('nav-leaderboard').removeAttribute('aria-current');
  byId(target === 'leaderboard' ? 'nav-leaderboard' : 'nav-challenges').setAttribute('aria-current', 'page');
  window.scrollTo(0, 0);
  if (machine) loadCase(hash, version, focus);
  else if (target === 'leaderboard') {
    byId('scoreboard').replaceChildren();
    loadLeaderboard(version);
    if (focus) byId('leaderboard-title').focus({ preventScroll: true });
  } else if (hash === 'player') {
    (player ? byId('player-heading') : byId('player-name')).focus();
    byId('player').scrollIntoView({ block: 'nearest' });
  } else if (focus) byId('catalog-heading').focus({ preventScroll: true });
}

byId('player-form').addEventListener('submit', async event => {
  event.preventDefault();
  const name = byId('player-name').value.trim();
  const button = event.currentTarget.querySelector('button');
  if (!name) {
    message(byId('player-feedback'), 'Enter a display name.', 'error');
    return;
  }
  button.disabled = true;
  message(byId('player-feedback'), 'Creating your local player…');
  try {
    const data = await api('/api/players', { name });
    player = data.player;
    updatePlayer();
    message(byId('player-feedback'), `Ready to play, ${player.display_name}.`, 'success');
    if (resumeCase) {
      location.hash = resumeCase;
      resumeCase = null;
    }
    loadCatalog();
  } catch (error) {
    message(byId('player-feedback'), error.message, 'error');
  } finally {
    button.disabled = false;
  }
});

byId('case-player-link').addEventListener('click', () => { resumeCase = activeCase?.challenge.machine_id; });
flag.addEventListener('input', () => { if (activeCase) activeCase.draft.flag = flag.value; });
byId('assemble-flag').addEventListener('click', () => {
  if (!activeCase || activeCase.draft.selection.length !== activeCase.challenge.required_references) return;
  activeCase.draft.flag = `VA{${activeCase.challenge.machine_id}:${activeCase.draft.selection.join('-')}}`;
  flag.value = activeCase.draft.flag;
  if (!flag.disabled) flag.focus();
  message(byId('selection-feedback'), 'Flag assembled in the selected order.', 'success');
});
byId('clear-selection').addEventListener('click', () => {
  if (!activeCase) return;
  activeCase.draft.selection = [];
  message(byId('selection-feedback'));
  renderSelection();
});

byId('flag-form').addEventListener('submit', async event => {
  event.preventDefault();
  const state = activeCase;
  if (!state || !player || state.pending || state.challenge.solved) return;
  const value = flag.value.trim();
  const syntax = /^VA\{(M\d{2}):([A-Z2-7]{6}(?:-[A-Z2-7]{6})*)\}$/.exec(value);
  if (!syntax || syntax[1] !== state.challenge.machine_id || syntax[2].split('-').length !== state.challenge.required_references) {
    message(byId('case-feedback'), 'Use the shown machine ID and the required number of six-character references.', 'error');
    flag.focus();
    return;
  }
  state.pending = true;
  renderSolveState();
  message(byId('case-feedback'), 'Checking flag…');
  try {
    const result = await api(`/api/challenges/${state.challenge.machine_id}/submit`, { flag: value });
    if (activeCase === state) {
      state.challenge.attempts = result.attempts;
      state.challenge.solved = result.solved;
      if (result.explanation) state.challenge.explanation = result.explanation;
      if (result.solved) {
        state.draft.flag = '';
        state.draft.selection = [];
      }
      const earned = result.awarded ? `Correct flag. ${result.awarded} points added.` : 'Correct flag.';
      const rejected = Number.isFinite(result.attempts_remaining) ? `Flag did not match. ${result.attempts_remaining} attempts remaining.` : 'Flag did not match.';
      message(byId('case-feedback'), result.correct ? earned : rejected, result.correct ? 'success' : 'error');
    }
    if (result.solved) loadCatalog();
  } catch (error) {
    if (activeCase === state) message(byId('case-feedback'), error.message, 'error');
  } finally {
    if (activeCase === state) {
      state.pending = false;
      renderSolveState();
      if (state.challenge.solved) byId('solved-panel').focus({ preventScroll: true });
    }
  }
});

hintButton.addEventListener('click', async () => {
  const state = activeCase;
  if (!state || !player || state.pending || state.challenge.hint_used) return;
  state.pending = true;
  renderSolveState();
  message(byId('case-feedback'), 'Loading hint…');
  try {
    const result = await api(`/api/challenges/${state.challenge.machine_id}/hint`, {});
    if (activeCase === state) {
      state.challenge.hint = result.hint;
      state.challenge.hint_used = true;
      state.challenge.points = result.points;
      message(byId('case-feedback'), `Hint revealed. This case is now worth up to ${result.points} points.`);
    }
    loadCatalog();
  } catch (error) {
    if (activeCase === state) message(byId('case-feedback'), error.message, 'error');
  } finally {
    if (activeCase === state) {
      state.pending = false;
      renderSolveState();
    }
  }
});

for (const control of [search, difficulty, progress]) control.addEventListener('input', renderDirectory);
byId('retry-catalog').addEventListener('click', loadCatalog);
byId('retry-leaderboard').addEventListener('click', () => loadLeaderboard());
document.querySelector('.skip-link').addEventListener('click', event => {
  event.preventDefault();
  const main = byId('main');
  main.tabIndex = -1;
  main.focus();
});
window.addEventListener('hashchange', () => showRoute());
loadCatalog();
showRoute(false);
