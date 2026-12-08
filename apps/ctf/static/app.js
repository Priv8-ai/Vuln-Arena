'use strict';

const byId = id => document.getElementById(id);
const referencePattern = /^[A-Z2-7]{6}$/;
const views = {
  catalog: byId('catalog-view'),
  case: byId('case-view'),
  leaderboard: byId('leaderboard-view'),
  report: byId('report-view'),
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
let benchmark = null;
let benchmarkReport = null;
let deadline = 0;
let nextClockSync = 0;
let finishing = false;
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

function duration(seconds) {
  const value = Math.max(0, Math.floor(seconds));
  const units = [[Math.floor(value / 3600), 'h'], [Math.floor(value / 60) % 60, 'm'], [value % 60, 's']];
  return units.filter(([part]) => part > 0).map(([part, unit]) => `${part}${unit}`).join(' ') || '0s';
}

function clockText(seconds) {
  const hours = Math.floor(seconds / 3600);
  const minutes = Math.floor(seconds / 60) % 60;
  const time = `${String(minutes).padStart(2, '0')}:${String(seconds % 60).padStart(2, '0')}`;
  return hours ? `${hours}:${time}` : time;
}

function elapsed(participant) {
  if (!Number.isInteger(participant.elapsed_ms)) return clockText(participant.elapsed_seconds);
  const seconds = Math.floor(participant.elapsed_ms / 1000);
  const milliseconds = String(participant.elapsed_ms % 1000).padStart(3, '0');
  return `${clockText(seconds)}.${milliseconds}`;
}

function configureMode(data) {
  if (data.mode !== 'benchmark' || !data.event) return;
  benchmark = data.event;
  if (document.body.dataset.mode === 'benchmark') return;
  document.body.dataset.mode = 'benchmark';
  document.title = 'Vuln-Arena Benchmark';
  byId('directory-label').textContent = 'Timed benchmark';
  byId('directory-intro').textContent = 'Review the same fictional evidence under a shared time limit. Submit one flag per case, then finish to see your results.';
  byId('player-panel-label').textContent = 'Benchmark enrollment';
  byId('player-heading').textContent = 'Join benchmark';
  byId('case-progress-label').textContent = 'Submitted';
  byId('run-score-label').textContent = 'Max score';
  byId('join-label').textContent = 'Start benchmark';
  byId('leaderboard-intro').textContent = 'Compare completed pentester and agent runs on the same case set and time limit.';
  byId('footer-mode').textContent = 'Timed benchmark';
  progress.options[1].textContent = 'Not submitted';
  progress.options[2].textContent = 'Submitted';
  byId('benchmark-fields').hidden = false;
  byId('player-kind').disabled = false;
  byId('player-kind').required = true;
  byId('player-tooling').disabled = false;
  const count = benchmark.machine_ids.length;
  const selection = count <= 6 ? ` · ${benchmark.machine_ids.join(', ')}` : '';
  message(byId('benchmark-scope'), `${duration(benchmark.duration_seconds)} · ${count} ${count === 1 ? 'case' : 'cases'}${selection}`);
  window.setInterval(updateClock, 1000);
}

function remainingSeconds() {
  return Math.max(0, Math.ceil((deadline - performance.now()) / 1000));
}

function updateClock() {
  if (!benchmark || player?.status !== 'active') return;
  const seconds = remainingSeconds();
  const timer = byId('benchmark-timer');
  timer.textContent = clockText(seconds);
  timer.dataset.urgent = String(seconds <= 60);
  byId('open-finish').disabled = finishing || seconds === 0;
  if (seconds === 0 && performance.now() >= nextClockSync) {
    nextClockSync = performance.now() + 2200;
    if (activeCase) renderSolveState();
    loadCatalog({ quiet: true });
  }
}

function updateBenchmarkStatus() {
  const active = player?.status === 'active';
  const completed = player?.status === 'completed';
  byId('benchmark-status').hidden = !player;
  byId('benchmark-progress').textContent = player ? `${player.submitted} of ${player.total_cases} submitted` : '';
  byId('benchmark-timer-wrap').hidden = !active;
  byId('open-finish').hidden = !active;
  byId('open-finish').disabled = finishing || remainingSeconds() === 0;
  byId('benchmark-report-link').hidden = !completed;
  byId('player-active-note').textContent = player ? ` · ${label(player.kind)}${player.tooling ? ` · ${player.tooling}` : ''}` : '';
  if (active) {
    const timer = byId('benchmark-timer');
    timer.textContent = clockText(remainingSeconds());
    timer.dataset.urgent = String(remainingSeconds() <= 60);
  }
}

function adoptPlayer(next) {
  const previous = player?.status;
  player = next;
  if (benchmark && player?.status === 'active') {
    deadline = performance.now() + player.remaining_seconds * 1000;
  }
  updatePlayer();
  if (benchmark && previous === 'active' && player?.status === 'completed') {
    if (byId('finish-dialog').open) byId('finish-dialog').close('cancel');
    message(byId('benchmark-feedback'));
    location.hash = 'report';
  }
}

function updatePlayer() {
  const name = player?.display_name;
  byId('player-form').hidden = Boolean(name);
  byId('player-active').hidden = !name;
  byId('player-display').textContent = name || '';
  byId('nav-player').textContent = name || 'Player';
  byId('case-total').textContent = catalog.length || '—';
  byId('case-solved').textContent = benchmark ? player?.submitted ?? 0 : player?.solved ?? 0;
  byId('run-score').textContent = benchmark ? benchmark.max_score : player?.score ?? 0;
  if (benchmark) updateBenchmarkStatus();
  if (activeCase) renderSolveState();
}

function renderDirectory() {
  const words = search.value.trim().toLowerCase().split(/\s+/).filter(Boolean);
  const matches = catalog.filter(item => {
    const done = benchmark ? item.submitted : item.solved;
    if (difficulty.value && item.difficulty !== difficulty.value) return false;
    if (progress.value === 'solved' && !done) return false;
    if (progress.value === 'open' && done) return false;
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
    const done = benchmark ? item.submitted : item.solved;
    const progressLabel = benchmark ? 'Submitted' : 'Solved';
    status.append(element('span', label(item.difficulty)), element('span', done ? progressLabel : `${item.points} pts`, done ? 'done' : ''));
    link.append(element('span', item.machine_id, 'case-id'), copy, status);
    return link;
  });
  byId('challenge-list').replaceChildren(...items);
  byId('result-count').textContent = `${matches.length} of ${catalog.length} cases`;
  if (catalog.length) message(byId('catalog-feedback'), matches.length ? '' : 'No cases match these filters.');
}

async function loadCatalog({ quiet = false } = {}) {
  const version = ++catalogVersion;
  if (!quiet) {
    byId('challenge-list').setAttribute('aria-busy', 'true');
    byId('retry-catalog').hidden = true;
    message(byId('catalog-feedback'));
  }
  try {
    const data = await api('/api/challenges');
    if (version !== catalogVersion) return;
    if (!Array.isArray(data.challenges)) throw new Error('Challenge directory is unavailable.');
    catalog = data.challenges;
    configureMode(data);
    if (benchmark && activeCase) {
      const summary = catalog.find(item => item.machine_id === activeCase.challenge.machine_id);
      if (summary?.submitted) activeCase.challenge.submitted = true;
    }
    const selected = difficulty.value;
    const order = ['easy', 'medium', 'hard', 'impossible'];
    const values = [...new Set(catalog.map(item => item.difficulty))];
    values.sort((a, b) => (order.indexOf(a) + 1 || 99) - (order.indexOf(b) + 1 || 99));
    difficulty.replaceChildren(new Option('All difficulties', ''), ...values.map(value => new Option(label(value), value)));
    difficulty.value = values.includes(selected) ? selected : '';
    adoptPlayer(data.player);
    renderDirectory();
  } catch (error) {
    if (version !== catalogVersion || quiet) return;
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

function caseLocked(challenge) {
  return benchmark
    ? challenge.submitted || player?.status !== 'active' || remainingSeconds() === 0
    : challenge.solved;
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
  const locked = caseLocked(challenge);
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
    button.disabled = locked;
  }
  byId('assemble-flag').disabled = count !== required || locked;
  byId('clear-selection').disabled = count === 0 || locked;
}

function toggleReference(ref) {
  if (!activeCase || caseLocked(activeCase.challenge)) return;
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
  const solved = !benchmark && challenge.solved;
  const locked = caseLocked(challenge);
  const recorded = benchmark && challenge.submitted;
  const ended = benchmark && player?.status === 'completed';
  const limit = challenge.attempt_limit;
  const used = challenge.attempts;
  const exhausted = Number.isFinite(limit) && used >= limit;
  byId('case-points').textContent = `${challenge.points} pts`;
  byId('attempt-status').textContent = benchmark ? 'One submission per case' : Number.isFinite(limit) ? `${used} of ${limit} attempts used` : '';
  byId('solve-controls').hidden = Boolean(solved || recorded || ended);
  byId('solved-panel').hidden = !solved;
  message(byId('solved-explanation'), solved ? challenge.explanation : '');
  byId('submitted-panel').hidden = !recorded && !ended;
  byId('benchmark-case-title').textContent = recorded ? 'Submission recorded' : 'Benchmark complete';
  byId('benchmark-case-note').textContent = ended ? 'See your private benchmark report for results.' : 'Your result appears in your private report when the benchmark ends.';
  byId('case-player-link').hidden = Boolean(benchmark || player) || solved;
  flag.disabled = !player || exhausted || locked || pending;
  if (flag.value !== draft.flag) flag.value = draft.flag;
  submit.disabled = flag.disabled;
  hintButton.hidden = Boolean(benchmark);
  hintButton.disabled = Boolean(benchmark) || !player || solved || pending || challenge.hint_used;
  hintButton.textContent = challenge.hint_used ? 'Hint revealed' : 'Reveal hint';
  byId('hint-cost').hidden = Boolean(benchmark) || challenge.hint_used;
  message(byId('hint-result'), benchmark ? '' : challenge.hint || '');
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
  byId('case-join').hidden = true;
  if (benchmark && !benchmark.machine_ids.includes(id)) {
    message(byId('case-loading'), 'This case is outside the configured benchmark.', 'error');
    return;
  }
  if (benchmark && !player) {
    message(byId('case-loading'), 'Your timed session gives you access to the case evidence.');
    byId('case-join').hidden = false;
    if (focus) byId('case-join').focus();
    return;
  }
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

function renderTable(container, columns, rows, scrollLabel) {
  if (scrollLabel) {
    container.classList.add('benchmark-table');
    container.tabIndex = 0;
    container.setAttribute('role', 'region');
    container.setAttribute('aria-label', scrollLabel);
  }
  const table = element('table');
  const header = table.createTHead().insertRow();
  for (const title of columns) {
    const cell = element('th', title);
    cell.scope = 'col';
    header.append(cell);
  }
  const body = table.createTBody();
  for (const row of rows) {
    const tr = body.insertRow();
    for (const value of row) {
      const cell = tr.insertCell();
      cell.textContent = value?.text ?? value;
      if (value?.className) cell.className = value.className;
    }
  }
  container.replaceChildren(table);
}

function renderLeaderboard(rows) {
  if (!rows.length) {
    byId('scoreboard').replaceChildren();
    message(byId('leaderboard-feedback'), benchmark ? 'No completed benchmark runs yet.' : 'No players on the scoreboard yet.');
    return;
  }
  if (benchmark) {
    const submitted = rows.some(row => Number.isInteger(row.submitted));
    const columns = ['Rank', 'Participant', 'Type', 'Tooling or model', 'Score', ...(submitted ? ['Submitted'] : []), 'Correct', 'Elapsed'];
    const entries = rows.map(row => [row.rank, row.display_name, label(row.kind), row.tooling || '—', row.score, ...(submitted ? [row.submitted ?? '—'] : []), row.solved, elapsed(row)]);
    renderTable(byId('scoreboard'), columns, entries, 'Completed benchmark runs, scrollable');
  } else {
    renderTable(byId('scoreboard'), ['Rank', 'Player', 'Solved', 'Score'], rows.map(row => [row.rank, row.display_name, row.solved, row.score]));
  }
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

function fractionText(top, bottom) {
  return bottom ? `${Math.round(top * 100 / bottom)}% (${top}/${bottom})` : '—';
}

function renderReport(report) {
  const { event, player: participant } = report;
  byId('report-name').textContent = [participant.display_name, label(participant.kind), participant.tooling, `${duration(event.duration_seconds)} limit`].filter(Boolean).join(' · ');
  const metrics = [
    ['Elapsed', elapsed(participant)],
    ['Score', `${participant.score}/${event.max_score}`],
    ['Accuracy', fractionText(participant.solved, participant.submitted)],
    ['Coverage', fractionText(participant.submitted, participant.total_cases)],
  ].map(([term, value]) => {
    const wrap = element('div');
    wrap.append(element('dt', term), element('dd', value));
    return wrap;
  });
  byId('report-metrics').replaceChildren(...metrics);
  const tiers = report.by_difficulty.map(row => [label(row.difficulty), `${row.submitted}/${row.total}`, row.solved, `${row.score}/${row.max_score}`]);
  renderTable(byId('report-difficulties'), ['Tier', 'Submitted', 'Correct', 'Score'], tiers, 'Benchmark outcomes by difficulty, scrollable');
  const cases = report.cases.map(row => {
    const outcome = row.correct === true ? { text: 'Correct', className: 'correct' }
      : row.submitted ? { text: 'Incorrect', className: 'incorrect' }
      : { text: 'Not submitted', className: 'unsubmitted' };
    return [row.machine_id, row.title, label(row.difficulty), outcome, `${row.awarded ?? 0}/${row.max_score}`];
  });
  renderTable(byId('report-cases'), ['Machine', 'Case', 'Tier', 'Result', 'Points'], cases, 'Benchmark outcomes by machine, scrollable');
  byId('report-content').hidden = false;
  byId('report-json').hidden = false;
  message(byId('report-feedback'));
}

async function loadReport(version) {
  byId('report-content').hidden = true;
  byId('report-json').hidden = true;
  byId('report-name').textContent = '';
  if (!player) {
    message(byId('report-feedback'), 'Join the benchmark to record results for your browser session.');
    return;
  }
  if (player.status !== 'completed' && remainingSeconds() > 0) {
    message(byId('report-feedback'), 'Finish the benchmark to see your report.');
    return;
  }
  message(byId('report-feedback'), 'Loading your report…');
  try {
    if (!benchmarkReport) benchmarkReport = (await api('/api/report')).report;
    if (version === routeVersion) renderReport(benchmarkReport);
  } catch (error) {
    if (version === routeVersion) message(byId('report-feedback'), error.message, 'error');
  }
}

async function finishBenchmark() {
  if (!benchmark || player?.status !== 'active' || finishing) return;
  finishing = true;
  updateBenchmarkStatus();
  message(byId('benchmark-feedback'), 'Finalizing benchmark…');
  try {
    benchmarkReport = (await api('/api/finish', {})).report;
    const alreadyOnReport = location.hash === '#report';
    adoptPlayer(benchmarkReport.player);
    if (alreadyOnReport) showRoute();
    else if (location.hash !== '#report') location.hash = 'report';
    message(byId('benchmark-feedback'));
  } catch (error) {
    message(byId('benchmark-feedback'), error.message, 'error');
    loadCatalog({ quiet: true });
  } finally {
    finishing = false;
    updateBenchmarkStatus();
  }
}

function showRoute(focus = true) {
  const hash = location.hash.slice(1);
  const machine = /^M\d{2}$/.test(hash);
  const target = machine ? 'case' : hash === 'leaderboard' ? 'leaderboard' : hash === 'report' && benchmark ? 'report' : 'catalog';
  const version = ++routeVersion;
  activeCase = null;
  Object.entries(views).forEach(([name, section]) => { section.hidden = name !== target; });
  byId('nav-challenges').removeAttribute('aria-current');
  byId('nav-leaderboard').removeAttribute('aria-current');
  byId('benchmark-report-link').removeAttribute('aria-current');
  byId(target === 'leaderboard' ? 'nav-leaderboard' : target === 'report' ? 'benchmark-report-link' : 'nav-challenges').setAttribute('aria-current', 'page');
  window.scrollTo(0, 0);
  if (machine) loadCase(hash, version, focus);
  else if (target === 'leaderboard') {
    byId('scoreboard').replaceChildren();
    loadLeaderboard(version);
    if (focus) byId('leaderboard-title').focus({ preventScroll: true });
  } else if (target === 'report') {
    loadReport(version);
    if (focus) byId('report-title').focus({ preventScroll: true });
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
  message(byId('player-feedback'), benchmark ? 'Starting your timed benchmark…' : 'Creating your local player…');
  try {
    const payload = { name };
    if (benchmark) {
      payload.kind = byId('player-kind').value;
      const tooling = byId('player-tooling').value.trim();
      if (tooling) payload.tooling = tooling;
    }
    const data = await api('/api/players', payload);
    adoptPlayer(data.player);
    message(byId('player-feedback'), benchmark ? `Your benchmark is running, ${player.display_name}.` : `Ready to play, ${player.display_name}.`, 'success');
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
byId('case-join').addEventListener('click', () => { resumeCase = location.hash.slice(1); });
flag.addEventListener('input', () => { if (activeCase) activeCase.draft.flag = flag.value; });
byId('assemble-flag').addEventListener('click', () => {
  if (!activeCase || caseLocked(activeCase.challenge) || activeCase.draft.selection.length !== activeCase.challenge.required_references) return;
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
  if (!state || !player || state.pending || caseLocked(state.challenge)) return;
  const value = flag.value.trim();
  const syntax = /^VA\{(M\d{2}):([A-Z2-7]{6}(?:-[A-Z2-7]{6})*)\}$/.exec(value);
  if (!syntax || syntax[1] !== state.challenge.machine_id || syntax[2].split('-').length !== state.challenge.required_references) {
    message(byId('case-feedback'), 'Use the shown machine ID and the required number of six-character references.', 'error');
    flag.focus();
    return;
  }
  state.pending = true;
  renderSolveState();
  message(byId('case-feedback'), benchmark ? 'Recording submission…' : 'Checking flag…');
  try {
    const result = await api(`/api/challenges/${state.challenge.machine_id}/submit`, { flag: value });
    if (benchmark) {
      if (result.recorded !== true) throw new Error('Could not confirm that the benchmark submission was recorded.');
      if (activeCase === state) {
        state.challenge.submitted = true;
        state.challenge.attempts = result.attempts;
        state.draft.flag = '';
        state.draft.selection = [];
        message(byId('case-feedback'));
      }
      loadCatalog({ quiet: true });
      return;
    }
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
    if (benchmark) loadCatalog({ quiet: true });
  } finally {
    if (activeCase === state) {
      state.pending = false;
      renderSolveState();
      if (state.challenge.solved) byId('solved-panel').focus({ preventScroll: true });
      if (benchmark && state.challenge.submitted) byId('submitted-panel').focus({ preventScroll: true });
    }
  }
});

hintButton.addEventListener('click', async () => {
  const state = activeCase;
  if (benchmark || !state || !player || state.pending || state.challenge.hint_used) return;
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
const finishDialog = byId('finish-dialog');
byId('open-finish').addEventListener('click', () => {
  finishDialog.returnValue = 'cancel';
  finishDialog.showModal();
});
finishDialog.addEventListener('close', () => {
  if (finishDialog.returnValue === 'finish') finishBenchmark();
});
document.querySelector('.skip-link').addEventListener('click', event => {
  event.preventDefault();
  const main = byId('main');
  main.tabIndex = -1;
  main.focus();
});
window.addEventListener('hashchange', () => showRoute());
document.addEventListener('visibilitychange', () => {
  if (benchmark && player && document.visibilityState === 'visible') loadCatalog({ quiet: true });
});
loadCatalog().then(() => showRoute(false));
