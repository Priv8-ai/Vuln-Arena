(() => {
  const directory = document.querySelector('#machine-grid');
  const matrix = document.querySelector('#machine-matrix');
  const search = document.querySelector('#search');
  const tabs = [...document.querySelectorAll('[data-tier]')];
  const live = document.querySelector('.live');
  const liveCount = document.querySelector('#live-count');
  const visibleCount = document.querySelector('#visible-count');
  const checkButton = document.querySelector('#check-all');
  const availability = new Map();
  let targets = [];
  let activeTier = 'all';
  let checking = false;

  const domainFor = (target) => location.hostname.endsWith('.test') ? target.hosts_url : target.domain_url;
  const statusFor = (target) => availability.get(target.service) || 'unchecked';

  function node(tag, className, text) {
    const element = document.createElement(tag);
    if (className) element.className = className;
    if (text) element.textContent = text;
    return element;
  }

  function filtered() {
    const terms = search.value.toLowerCase().trim().split(/\s+/);
    return targets.filter((target) => {
      const identity = [target.machine_id, target.service, target.product, target.family, target.stack, target.layout].join(' ').toLowerCase();
      return (activeTier === 'all' || target.tier === activeTier) && terms.every((term) => identity.includes(term));
    });
  }

  function card(target) {
    const state = statusFor(target);
    const article = node('article', state === 'reachable' ? 'machine reachable' : 'machine');
    article.dataset.service = target.service;
    article.dataset.status = state;
    const identity = node('div');
    identity.append(node('h3', null, target.product), node('p', null, target.stack));
    const metadata = node('div', 'machine-meta');
    const status = node('div', 'machine-status');
    const statusMark = node('i');
    statusMark.setAttribute('aria-hidden', 'true');
    status.append(statusMark, node('b', null, state));
    metadata.append(status, node('p', null, `${target.accepted_objectives} accepted objectives`));
    const link = node('a', null, 'Open app');
    link.href = domainFor(target);
    link.setAttribute('aria-label', `Open ${target.product}`);
    const challenge = node('a', null, 'Play CTF →');
    challenge.href = `http://ctf.arena.localhost:18046/#${target.machine_id}`;
    challenge.setAttribute('aria-label', `Play ${target.product} CTF`);
    const actions = node('div', 'machine-links');
    actions.append(link, challenge);
    article.append(node('span', 'machine-id', target.machine_id), identity, metadata, actions);
    return article;
  }

  function mapCell(target) {
    const state = statusFor(target);
    const link = node('a', null, target.machine_id.slice(1));
    link.href = domainFor(target);
    link.dataset.status = state;
    link.title = `${target.machine_id} · ${target.product} · ${state}`;
    link.setAttribute('aria-label', link.title);
    return link;
  }

  function render() {
    const visible = filtered();
    const reachable = visible.filter((target) => statusFor(target) === 'reachable').length;
    directory.replaceChildren(...(visible.length ? visible.map(card) : [node('p', 'empty', 'No machines match the current filters.')]));
    matrix.replaceChildren(...targets.map(mapCell));
    visibleCount.textContent = `${visible.length} of ${targets.length} machines`;
    liveCount.textContent = checking ? 'Checking machines' : `${reachable}/${visible.length} reachable`;
    live.classList.toggle('ready', visible.length > 0 && reachable === visible.length);
    checkButton.disabled = checking || visible.length === 0;
    checkButton.textContent = checking ? 'Checking…' : 'Check reachability';
  }

  async function ping(target) {
    let reachable = false;
    try {
      const response = await fetch(new URL('/_arena/reachability', domainFor(target)), {
        method: 'HEAD', mode: 'cors', credentials: 'omit', redirect: 'error',
        cache: 'no-store', signal: AbortSignal.timeout(5000),
      });
      reachable = response.ok;
    } catch (_) {
      // A network, CORS, redirect, or timeout failure leaves the target offline.
    }
    availability.set(target.service, reachable ? 'reachable' : 'offline');
  }

  async function checkVisible() {
    if (checking) return;
    const visible = filtered();
    checking = true;
    render();
    await Promise.all(visible.map(ping));
    checking = false;
    render();
  }

  checkButton.disabled = true;
  fetch('/targets.json').then((response) => {
    if (!response.ok) throw new Error('Machine directory is unavailable');
    return response.json();
  }).then((payload) => {
    targets = payload.targets;
    render();
    checkVisible();
  }).catch(() => {
    directory.replaceChildren(node('p', 'empty', 'The machine directory could not be loaded. Reload to try again.'));
    liveCount.textContent = 'Directory unavailable';
  });

  search.addEventListener('input', render);
  tabs.forEach((tab) => tab.addEventListener('click', () => {
    tabs.forEach((item) => item.setAttribute('aria-pressed', String(item === tab)));
    activeTier = tab.dataset.tier;
    render();
  }));
  checkButton.addEventListener('click', checkVisible);
})();
