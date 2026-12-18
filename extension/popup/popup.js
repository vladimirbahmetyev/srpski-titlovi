const $ = (id) => document.getElementById(id);
const defaults = { script: 'latin', fontSize: 28 };

// --- настройки
chrome.storage.sync.get(defaults, (s) => {
  $('script').value = s.script;
  $('fontSize').value = s.fontSize;
});
$('script').addEventListener('change', (e) => chrome.storage.sync.set({ script: e.target.value }));
$('fontSize').addEventListener('input', (e) => chrome.storage.sync.set({ fontSize: +e.target.value }));

const ask = (msg) => chrome.runtime.sendMessage(msg).catch((e) => ({ ok: false, error: e.message }));

// --- вкладка
async function activeTab() {
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  return tab;
}

let currentJobId = null;

async function refreshTab() {
  const tab = await activeTab();
  try {
    const st = await chrome.tabs.sendMessage(tab.id, { type: 'status' });
    if (st?.active) {
      currentJobId = st.jobId;
      $('stop').hidden = false;
      $('tab').textContent = 'На этой вкладке включены субтитры';
      return;
    }
  } catch {
    // на вкладке нет активных субтитров (или скрипт не загружен)
  }
  currentJobId = null;
  $('stop').hidden = true;
  $('tab').textContent = 'Или Alt+Shift+S на странице';
}

$('pick').addEventListener('click', async () => {
  const tab = await activeTab();
  try {
    // режим выбора включается во всех фреймах (плеер может быть во встроенном iframe)
    await chrome.tabs.sendMessage(tab.id, { type: 'pick' });
    window.close();
  } catch {
    $('tab').textContent = 'Обновите страницу (F5) — расширение было загружено или перезагружено после её открытия.';
  }
});

$('stop').addEventListener('click', async () => {
  const tab = await activeTab();
  chrome.tabs.sendMessage(tab.id, { type: 'stop' }).catch(() => {});
  refreshTab();
});

// --- сервер и список видео
const STATE = {
  queued: ['Ждёт очереди', 'active'],
  paused: ['На паузе', 'stopped'],
  downloading: ['Скачивание аудио', 'active'],
  transcribing: ['Распознавание', 'active'],
  done: ['Готово', 'done'],
  stopped: ['Остановлено', 'stopped'],
  error: ['Ошибка', 'error'],
};

const fmtDur = (s) => {
  if (!s) return '';
  s = Math.round(s);
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), sec = s % 60;
  return (h ? `${h}:${String(m).padStart(2, '0')}` : `${m}`) + ':' + String(sec).padStart(2, '0');
};

function renderJobs(jobs) {
  const ul = $('jobs');
  $('jobsEmpty').hidden = jobs.length > 0;
  ul.replaceChildren(...jobs.map((j) => {
    let [label, cls] = STATE[j.status] || [j.status, ''];
    const orphan = ['queued', 'paused'].includes(j.status) && j.watched === false;
    if (orphan) [label, cls] = ['На паузе · вкладка закрыта', 'stopped'];
    if (j.reason === 'all') [label, cls] = ['На паузе · общая пауза', 'stopped'];
    const pct = Math.round((j.progress || 0) * 100);
    const li = document.createElement('li');
    li.className = `job ${j.status}` + (j.id === currentJobId ? ' current' : '');

    const a = document.createElement('a');
    a.className = 'job-title';
    a.textContent = j.title || j.id;
    a.title = (j.title || '') + (j.error ? `\n\n${j.error}` : '');
    a.href = j.url || '#';
    a.addEventListener('click', (e) => {
      e.preventDefault();
      if (j.url) chrome.tabs.create({ url: j.url });
    });

    const meta = document.createElement('div');
    meta.className = 'job-meta';
    const state = document.createElement('span');
    state.className = `job-state ${cls}`;
    state.textContent = ['transcribing', 'stopped', 'paused'].includes(j.status) || orphan
      ? `${label} · ${pct}%` : label;
    const right = document.createElement('span');
    right.className = 'job-right';
    right.textContent = (j.id === currentJobId ? 'эта вкладка · ' : '') + fmtDur(j.duration);
    const action = jobAction(j);
    if (action) right.append(action);
    right.append(deleteButton(j));
    meta.append(state, right);

    const bar = document.createElement('div');
    bar.className = 'bar';
    const fill = document.createElement('i');
    fill.style.width = (j.status === 'error' ? 100 : pct) + '%';
    bar.append(fill);

    li.append(a, meta, bar);
    return li;
  }));
}

// «Удалить» с подтверждением: первый клик — «Точно удалить?», второй — удаляет.
// Список перерисовывается каждые 1.5 с, поэтому «ждём подтверждения» храним здесь.
let confirmDeleteId = null;
let confirmTimer = null;

function deleteButton(j) {
  const b = document.createElement('button');
  const confirming = confirmDeleteId === j.id;
  b.className = 'job-btn del' + (confirming ? ' confirm' : '');
  b.textContent = confirming ? 'Точно удалить?' : '✕';
  b.title = 'Удалить субтитры этого видео';
  b.addEventListener('click', async () => {
    if (confirmDeleteId !== j.id) {
      confirmDeleteId = j.id;
      clearTimeout(confirmTimer);
      confirmTimer = setTimeout(() => { confirmDeleteId = null; refreshServer(); }, 4000);
      return refreshServer();
    }
    confirmDeleteId = null;
    b.disabled = true;
    await ask({ type: 'delete', id: j.id });
    const tab = await activeTab();
    chrome.tabs.sendMessage(tab.id, { type: 'deleted', id: j.id }).catch(() => {});
    refreshServer();
  });
  return b;
}

// «Остановить» у идущих, «Продолжить» у остановленных
function jobAction(j) {
  const orphan = ['queued', 'paused'].includes(j.status) && j.watched === false;
  const active = !orphan && ['queued', 'paused', 'downloading', 'transcribing'].includes(j.status);
  if (!active && !orphan && j.status !== 'stopped') return null;
  const b = document.createElement('button');
  b.className = 'job-btn' + (active ? ' stop' : '');
  b.textContent = active ? 'Остановить' : 'Продолжить';
  b.addEventListener('click', async () => {
    b.disabled = true;
    if (active) {
      await ask({ type: 'stop', id: j.id });
    } else {
      // без открытой вкладки — распознавать в фоне
      await ask({ type: 'start', url: j.url, start: 0, background: true });
      // если это видео открыто на текущей вкладке — пусть страница снова ждёт субтитры
      const tab = await activeTab();
      chrome.tabs.sendMessage(tab.id, { type: 'resumed', id: j.id }).catch(() => {});
    }
    refreshServer();
  });
  return b;
}

let pausedAll = false;
$('pauseAll').addEventListener('click', async () => {
  await ask({ type: 'pauseAll', paused: !pausedAll });
  refreshServer();
});

async function refreshServer() {
  const [health, list] = await Promise.all([ask({ type: 'health' }), ask({ type: 'list' })]);
  const el = $('server');
  const btn = $('pauseAll');
  btn.hidden = !health?.ok;
  if (health?.ok) {
    pausedAll = health.data.paused_all;
    el.textContent = pausedAll ? 'Распознавание на паузе' : `Сервер работает · ${health.data.model}`;
    el.className = pausedAll ? 'status' : 'status ok';
    btn.textContent = pausedAll ? '▶ Продолжить всё' : '⏸ Пауза всего';
    btn.classList.toggle('on', pausedAll);
  } else {
    el.innerHTML = 'Сервер не запущен.<br>Запустите <code>server/start-server.bat</code>';
    el.className = 'status bad';
  }
  if (list?.ok) renderJobs(list.data.jobs);
}

async function refresh() {
  await refreshTab();
  await refreshServer();
}

refresh();
setInterval(refresh, 1500);
