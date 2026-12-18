const $ = (id) => document.getElementById(id);
const defaults = { script: 'latin', fontSize: 28 };

// --- настройки
chrome.storage.sync.get(defaults, (s) => {
  $('script').value = s.script;
  $('fontSize').value = s.fontSize;
});
$('script').addEventListener('change', (e) => chrome.storage.sync.set({ script: e.target.value }));
$('fontSize').addEventListener('input', (e) => chrome.storage.sync.set({ fontSize: +e.target.value }));

// --- сервер
chrome.runtime.sendMessage({ type: 'health' }).then((r) => {
  const el = $('server');
  if (r?.ok) {
    el.textContent = `Сервер работает · ${r.data.model}`;
    el.className = 'row status ok';
  } else {
    el.innerHTML = 'Сервер не запущен.<br>Запустите <code>server/start-server.bat</code>';
    el.className = 'row status bad';
  }
});

// --- вкладка
async function activeTab() {
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  return tab;
}

async function refreshTab() {
  const tab = await activeTab();
  try {
    const st = await chrome.tabs.sendMessage(tab.id, { type: 'status' });
    if (st?.active) {
      $('stop').hidden = false;
      const text = { done: 'Субтитры готовы', downloading: 'Скачиваю аудио…', queued: 'В очереди…',
        error: 'Ошибка — см. плашку на видео' }[st.status]
        ?? `Распознаю… ${Math.round(st.progress * 100)}%`;
      $('tab').textContent = text;
      return;
    }
  } catch {
    // на вкладке нет активных субтитров (или скрипт не загружен)
  }
  $('stop').hidden = true;
}

$('pick').addEventListener('click', async () => {
  const tab = await activeTab();
  try {
    // режим выбора включается во всех фреймах (плеер может быть во встроенном iframe)
    await chrome.tabs.sendMessage(tab.id, { type: 'pick' });
    window.close();
  } catch {
    $('tab').textContent = 'Обновите страницу (F5) — расширение было загружено после её открытия.';
  }
});

$('stop').addEventListener('click', async () => {
  const tab = await activeTab();
  chrome.tabs.sendMessage(tab.id, { type: 'stop' }).catch(() => {});
  $('stop').hidden = true;
  $('tab').textContent = '';
});

refreshTab();
setInterval(refreshTab, 1500);
