(() => {
  const button = document.querySelector('.menu');
  const nav = document.getElementById('nav-links');
  if (button && nav) {
    const setMenu = open => {
      button.setAttribute('aria-expanded', String(open));
      nav.classList.toggle('open', open);
    };
    button.addEventListener('click', () => setMenu(button.getAttribute('aria-expanded') !== 'true'));
    button.closest('.nav').addEventListener('keydown', event => {
      if (event.key !== 'Escape' || button.getAttribute('aria-expanded') !== 'true') return;
      setMenu(false);
      button.focus();
    });
  }

  const search = document.querySelector('.collection-toolbar input[type="search"]');
  if (search) {
    const items = Array.from(document.querySelectorAll('[data-collection-item]'));
    const count = document.querySelector('[data-collection-count]');
    const empty = document.querySelector('[data-collection-empty]');
    search.addEventListener('input', () => {
      const query = search.value.trim().toLowerCase();
      let visible = 0;
      for (const item of items) {
        item.hidden = !item.querySelector('.card-copy').textContent.toLowerCase().includes(query);
        if (!item.hidden) visible += 1;
      }
      count.textContent = `${visible} ${visible === 1 ? 'item' : 'items'}`;
      empty.hidden = visible !== 0;
    });
  }

  const periodButtons = document.querySelectorAll('[data-insights-button]');
  const periodCharts = document.querySelectorAll('[data-insights-period]');
  for (const selected of periodButtons) {
    selected.addEventListener('click', () => {
      const period = selected.dataset.insightsButton;
      for (const button of periodButtons) {
        const active = button === selected;
        button.classList.toggle('active', active);
        button.setAttribute('aria-pressed', String(active));
      }
      for (const chart of periodCharts) chart.hidden = chart.dataset.insightsPeriod !== period;
    });
  }

  const exportButton = document.querySelector('[data-report-export]');
  if (exportButton) {
    exportButton.addEventListener('click', () => {
      const rows = Array.from(document.querySelectorAll('[data-report-row]'), row =>
        Array.from(row.querySelectorAll('[data-report-cell]'), cell => cell.textContent.trim())
      );
      const csvCell = value => {
        const safe = /^[=+@-]/.test(value) ? `'${value}` : value;
        return `"${safe.replaceAll('"', '""')}"`;
      };
      const csv = [['Item', 'Stage', 'Completion', 'Status'], ...rows]
        .map(row => row.map(csvCell).join(','))
        .join('\r\n') + '\r\n';
      const url = URL.createObjectURL(new Blob([csv], { type: 'text/csv;charset=utf-8' }));
      const download = document.createElement('a');
      download.href = url;
      download.download = 'insights.csv';
      download.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    });
  }
})();
