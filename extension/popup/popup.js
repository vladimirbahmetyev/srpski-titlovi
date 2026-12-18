const $ = (id) => document.getElementById(id);
const defaults = { script: 'latin', fontSize: 28 };

// --- настройки
chrome.storage.sync.get(defaults, (s) => {
  $('script').value = s.script;
  $('fontSize').value = s.fontSize;
});
$('script').addEventListener('change', (e) => chrome.storage.sync.set({ script: e.target.value }));
$('fontSize').addEventListener('input', (e) => chrome.storage.sync.set({ fontSize: +e.target.value }));

// подсказки с клавишами под систему: на Mac Option (⌥) вместо Alt (обработчик в content.js ловит оба), ⌘R вместо F5
const IS_MAC = /Mac/i.test(navigator.userAgentData?.platform || navigator.platform);
const PICK_HINT = `Или ${IS_MAC ? '⌥ Option' : 'Alt'}+Shift+S на странице`;
const RELOAD_KEY = IS_MAC ? '⌘R' : 'F5';  // обновить страницу
$('tab').textContent = PICK_HINT;

// Файлы на диске новее загруженного расширения (обновили папку или установщиком): окно
// читается с диска заново, а фоновая часть — нет, пока расширение не перезагрузить. Тогда
// кнопки окна шлют запросы старой фоновой части. Сверяем версии и перезагружаемся.
fetch(chrome.runtime.getURL('manifest.json'), { cache: 'no-store' })
  .then((r) => r.json())
  .then((disk) => { if (disk.version !== chrome.runtime.getManifest().version) chrome.runtime.reload(); })
  .catch(() => {});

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
  $('tab').textContent = PICK_HINT;
}

$('pick').addEventListener('click', async () => {
  const tab = await activeTab();
  try {
    // режим выбора включается во всех фреймах (плеер может быть во встроенном iframe)
    await chrome.tabs.sendMessage(tab.id, { type: 'pick' });
    window.close();
  } catch {
    $('tab').textContent = `Обновите страницу (${RELOAD_KEY}) — расширение было загружено или перезагружено после её открытия.`;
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

// Действия над видео идут через сервер и занимают время (удаление во время скачивания —
// несколько секунд). Пока ждём ответа: у видео крутилка и текст, кнопки заблокированы.
// Список перерисовывается каждые 1.5 с, поэтому состояние храним здесь, а не в DOM.
const pending = new Map();      // id -> «Удаляю…» / «Останавливаю…» / «Продолжаю…»
const failed = new Map();       // id -> текст ошибки (показываем 5 с)
const hiddenIds = new Set();    // удалённые: не показываем, пока сервер не перестанет их отдавать
let lastJobs = [];
let confirmDeleteId = null;
let confirmRedoId = null;
let confirmTimer = null;

async function runAction(id, label, fn) {
  pending.set(id, label);
  failed.delete(id);
  renderJobs(lastJobs);
  let res;
  try {
    res = await fn();
  } catch (e) {
    res = { ok: false, error: e.message };
  }
  pending.delete(id);
  if (res && res.ok === false) {
    failed.set(id, res.error || 'не получилось');
    setTimeout(() => { failed.delete(id); renderJobs(lastJobs); }, 5000);
  }
  renderJobs(lastJobs);
  refreshServer();
  return res;
}

let renderedKey = '';

function renderJobs(jobs) {
  lastJobs = jobs;
  // удалённое сервер больше не отдаёт — можно забыть
  for (const id of hiddenIds) if (!jobs.some((j) => j.id === id)) hiddenIds.delete(id);
  // Перерисовываем, только если что-то изменилось: иначе кнопки пересоздаются каждые 1,5 с,
  // и клик, попавший между нажатием и отпусканием мыши, теряется («удалить» не срабатывало).
  const key = JSON.stringify([jobs, [...pending], [...failed], [...hiddenIds], confirmDeleteId, confirmRedoId]);
  if (key === renderedKey) return;
  renderedKey = key;
  const visible = jobs.filter((j) => !hiddenIds.has(j.id));
  const done = visible.filter((j) => j.status === 'done');
  $('jobsEmpty').hidden = visible.length > 0;
  $('jobs').replaceChildren(...visible.filter((j) => j.status !== 'done').map(jobItem));
  // готовые — в сворачиваемой группе
  $('doneGroup').hidden = done.length === 0;
  $('doneCount').textContent = done.length ? `· ${done.length}` : '';
  $('doneJobs').replaceChildren(...done.map(jobItem));
}

function jobItem(j) {
  let [label, cls] = STATE[j.status] || [j.status, ''];
  const orphan = ['queued', 'paused'].includes(j.status) && j.watched === false;
  if (orphan) [label, cls] = ['На паузе · вкладка закрыта', 'stopped'];
  if (j.reason === 'all') [label, cls] = ['На паузе · общая пауза', 'stopped'];
  const pct = Math.round((j.progress || 0) * 100);
  const busy = pending.get(j.id);
  const err = failed.get(j.id);
  const li = document.createElement('li');
  li.className = `job ${j.status}` + (j.id === currentJobId ? ' current' : '') + (busy ? ' busy' : '');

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
  if (busy) {
    state.className = 'job-state active';
    const spin = document.createElement('i');
    spin.className = 'spinner';
    state.append(spin, busy);
  } else if (err) {
    state.className = 'job-state error';
    state.textContent = `Ошибка: ${err}`;
    state.title = err;
  } else {
    state.className = `job-state ${cls}`;
    state.textContent = ['transcribing', 'stopped', 'paused'].includes(j.status) || orphan
      ? `${label} · ${pct}%` : label;
  }
  const right = document.createElement('span');
  right.className = 'job-right';
  right.textContent = (j.id === currentJobId ? 'эта вкладка · ' : '') + fmtDur(j.duration);
  const action = jobAction(j);
  if (action) right.append(action);
  if (j.status !== 'downloading') right.append(redoButton(j));
  right.append(deleteButton(j));
  if (busy) for (const btn of right.querySelectorAll('button')) btn.disabled = true;
  meta.append(state, right);

  const bar = document.createElement('div');
  bar.className = 'bar';
  const fill = document.createElement('i');
  fill.style.width = (j.status === 'error' ? 100 : pct) + '%';
  bar.append(fill);

  li.append(a, meta, bar);
  return li;
}

// «Удалить» с подтверждением: первый клик — «Точно удалить?», второй — удаляет
function deleteButton(j) {
  const b = document.createElement('button');
  const confirming = confirmDeleteId === j.id;
  b.className = 'job-btn del' + (confirming ? ' confirm' : '');
  b.textContent = confirming ? 'Точно удалить?' : '✕';
  b.title = 'Удалить субтитры этого видео';
  b.addEventListener('click', async () => {
    if (confirmDeleteId !== j.id) {
      confirmDeleteId = j.id;
      confirmRedoId = null;
      clearTimeout(confirmTimer);
      confirmTimer = setTimeout(() => { confirmDeleteId = null; renderJobs(lastJobs); }, 4000);
      return renderJobs(lastJobs);
    }
    confirmDeleteId = null;
    clearTimeout(confirmTimer);
    const res = await runAction(j.id, 'Удаляю…', () => ask({ type: 'delete', id: j.id }));
    if (res?.ok !== false) {
      hiddenIds.add(j.id); // сразу убрать из списка
      renderJobs(lastJobs);
      const tab = await activeTab();
      chrome.tabs.sendMessage(tab.id, { type: 'deleted', id: j.id }).catch(() => {});
    }
  });
  return b;
}

// «↻» — распознать заново с начала (если в субтитрах пропуски). С подтверждением:
// готовые субтитры стираются
function redoButton(j) {
  const b = document.createElement('button');
  const confirming = confirmRedoId === j.id;
  b.className = 'job-btn redo' + (confirming ? ' confirm' : '');
  b.textContent = confirming ? 'Заново?' : '↻';
  b.title = 'Распознать заново: если в субтитрах пропуски';
  b.addEventListener('click', async () => {
    if (confirmRedoId !== j.id) {
      confirmRedoId = j.id;
      confirmDeleteId = null;
      clearTimeout(confirmTimer);
      confirmTimer = setTimeout(() => { confirmRedoId = null; renderJobs(lastJobs); }, 4000);
      return renderJobs(lastJobs);
    }
    confirmRedoId = null;
    clearTimeout(confirmTimer);
    // видео открыто на этой вкладке — распознаём в первую очередь с того места, где смотрят
    const tab = await activeTab();
    const pos = await chrome.tabs.sendMessage(tab.id, { type: 'position', id: j.id }).catch(() => null);
    const start = Math.max(0, +pos?.t || 0);
    const res = await runAction(j.id, 'Начинаю заново…', () => ask({ type: 'redo', id: j.id, start }));
    // пусть страница сбросит старые субтитры и ждёт новые
    if (res?.ok !== false) chrome.tabs.sendMessage(tab.id, { type: 'resumed', id: j.id }).catch(() => {});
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
    if (active) {
      await runAction(j.id, 'Останавливаю…', () => ask({ type: 'stop', id: j.id }));
    } else {
      // без открытой вкладки — распознавать в фоне
      const res = await runAction(j.id, 'Продолжаю…',
        () => ask({ type: 'start', url: j.url, start: 0, background: true }));
      // если это видео открыто на текущей вкладке — пусть страница снова ждёт субтитры
      if (res?.ok !== false) {
        const tab = await activeTab();
        chrome.tabs.sendMessage(tab.id, { type: 'resumed', id: j.id }).catch(() => {});
      }
    }
  });
  return b;
}

// свёрнута ли группа «Готовые» — помним между открытиями окна. Сохраняем по клику на заголовок
// (клавиши Enter/пробел тоже дают click), а не по событию toggle: Chrome сливает toggle-события,
// и клик сразу после восстановления состояния мог не дать ни одного.
chrome.storage.local.get({ doneOpen: true }, (s) => { $('doneGroup').open = s.doneOpen; });
$('doneGroup').querySelector('summary').addEventListener('click', () => {
  chrome.storage.local.set({ doneOpen: !$('doneGroup').open });  // откроется/закроется после клика
});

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
