// Progressive enhancement for the server-rendered dashboard: dialogs, row toggles,
// local times, live run output and refreshing on activity.
'use strict';

const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];
const dateFormat = new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'short' });

function localiseTimes(root = document) {
  $$('time[datetime]', root).forEach((t) => (t.textContent = dateFormat.format(new Date(t.dateTime))));
}

// ------------------------------------------------------------ theme (initial value is set inline in base.html)
function setTheme(theme, save) {
  document.documentElement.dataset.theme = theme;
  if (save) try { localStorage.setItem('theme', theme); } catch (_) {}
  const button = document.querySelector('[data-theme-toggle]');
  if (!button) return;
  button.setAttribute('aria-pressed', String(theme === 'dark'));
  button.querySelector('[data-theme-label]').textContent = theme === 'dark' ? 'Light mode' : 'Dark mode';
}
setTheme(document.documentElement.dataset.theme || 'light', false);
// Follow the system setting until the user picks a theme.
matchMedia('(prefers-color-scheme: dark)').addEventListener('change', (event) => {
  let saved = null;
  try { saved = localStorage.getItem('theme'); } catch (_) {}
  if (!saved) setTheme(event.matches ? 'dark' : 'light', false);
});

function setExpanded(row, expanded) {
  const detail = document.getElementById(row.dataset.toggle);
  detail.hidden = !expanded;
  row.querySelector('[aria-expanded]')?.setAttribute('aria-expanded', String(expanded));
  const caret = row.querySelector('.caret');
  if (caret) caret.textContent = expanded ? '▾' : '▸';
}

document.addEventListener('click', (event) => {
  const target = event.target;
  const opener = target.closest('[data-open]');
  if (opener) return document.getElementById(opener.dataset.open).showModal();
  // A click whose target is the dialog element itself landed on the backdrop.
  if (target.closest('[data-close]') || target.matches('dialog')) return target.closest('dialog').close();
  const fill = target.closest('[data-fill]');
  if (fill) return (document.querySelector(fill.dataset.fill).value = fill.dataset.value);
  if (target.closest('[data-theme-toggle]')) return setTheme(document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark', true);
  if (target.closest('a, input, select, label, summary, button:not(.link)')) return;
  const toggle = target.closest('[data-toggle]');
  if (toggle) return setExpanded(toggle, document.getElementById(toggle.dataset.toggle).hidden);
  const row = target.closest('tr[data-href]');
  if (row) location.href = row.dataset.href;
});

document.addEventListener('change', (event) => {
  if (event.target.matches('[data-autosubmit]')) event.target.form.requestSubmit();
});

// Show that a submitted action is under way (AI and browser actions take a while).
document.addEventListener('submit', (event) => {
  const button = event.submitter;
  if (!button || button.hidden) return;
  setTimeout(() => {
    button.disabled = true;
    button.insertAdjacentHTML('afterbegin', '<span class="spinner" aria-hidden="true"></span>');
  });
});
window.addEventListener('pageshow', (event) => event.persisted && location.reload());

// ------------------------------------------------------------ refresh [data-live] regions on activity
let refreshTimer;
function scheduleRefresh() {
  clearTimeout(refreshTimer);
  refreshTimer = setTimeout(refresh, 400);
}

async function refresh() {
  const main = document.querySelector('main');
  if (!main.querySelector('[data-live]')) return;
  const response = await fetch(main.dataset.url, { headers: { 'X-Verity-Refresh': '1' } });
  if (!response.ok) return;
  const page = new DOMParser().parseFromString(await response.text(), 'text/html');
  for (const region of $$('[data-live]', main)) {
    const fresh = page.querySelector(`[data-live="${region.dataset.live}"]`);
    if (!fresh || (region.contains(document.activeElement) && document.activeElement.matches('input, textarea'))) continue;
    const expanded = $$('[data-toggle]', region)
      .filter((row) => !document.getElementById(row.dataset.toggle).hidden)
      .map((row) => row.dataset.toggle);
    region.replaceChildren(...fresh.childNodes);
    if (!fresh.dataset.explorer) delete region.dataset.explorer;
    $$('[data-toggle]', region)
      .filter((row) => expanded.includes(row.dataset.toggle))
      .forEach((row) => setExpanded(row, true));
    localiseTimes(region);
  }
}

// ------------------------------------------------------------ live run output
function followRun(card) {
  const output = document.getElementById('console');
  const bar = card.querySelector('.progress');
  let lines = [];
  const paint = () => {
    output.textContent = lines.join('\n') || 'Waiting for output…';
    output.scrollTop = output.scrollHeight;
  };
  const progress = (state) => {
    if (!state?.total) return;
    const done = state.done ?? 0;
    const percent = Math.round((done / state.total) * 100);
    bar.setAttribute('aria-valuenow', percent);
    bar.firstElementChild.style.width = `${percent}%`;
    bar.lastElementChild.textContent = `${done}/${state.total} tests · ${percent}%`;
  };
  const source = new EventSource(`/api/runs/${card.dataset.run}/events`);
  const on = (name, handler) => source.addEventListener(name, (event) => handler(JSON.parse(event.data)));
  on('snapshot', (state) => {
    lines = state.lines;
    paint();
    progress(state.progress);
  });
  on('log', (line) => {
    lines = [...lines.slice(-1500), line];
    paint();
  });
  on('progress', progress);
  on('done', () => {
    source.close();
    setTimeout(() => location.reload(), 500);
  });
}

function followExplorer(region) {
  const source = new EventSource(`/api/explorer/${region.dataset.explorer}/events`);
  source.addEventListener('step', scheduleRefresh);
  source.addEventListener('finding', scheduleRefresh);
  source.addEventListener('done', () => {
    source.close();
    scheduleRefresh();
  });
}

localiseTimes();
$$('.toast').forEach((toast) => setTimeout(() => toast.remove(), 6000));
const output = document.getElementById('console');
if (output) output.scrollTop = output.scrollHeight;
const run = document.querySelector('[data-run]');
if (run) followRun(run);
const explorer = document.querySelector('[data-explorer]');
if (explorer) followExplorer(explorer);
new EventSource('/api/events').onmessage = scheduleRefresh;
