// Все запросы к локальному серверу идут отсюда: страницам (https) браузер
// не даёт свободно ходить на localhost, а расширению с host_permissions — даёт.
const SERVER = 'http://127.0.0.1:8765';

async function call(path, body) {
  const res = await fetch(SERVER + path, body === undefined ? {} : {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  const data = await res.json();
  if (!res.ok) throw Object.assign(new Error(data.error || `HTTP ${res.status}`), { code: data.code });
  return data;
}

// Установщик обновил файлы расширения на диске, но Chrome держит в памяти старые.
// Видим, что у сервера новая версия, — перезагружаемся (один раз на версию: если Chrome
// загружает расширение из другой папки, версия не совпадёт никогда — без этого был бы цикл).
async function reloadIfServerUpdated(health) {
  const mine = chrome.runtime.getManifest().version;
  if (!health?.version || health.version === mine) return;
  const { reloadedFor } = await chrome.storage.local.get('reloadedFor');
  if (reloadedFor === health.version) return;
  await chrome.storage.local.set({ reloadedFor: health.version });
  setTimeout(() => chrome.runtime.reload(), 500); // сначала ответить popup
}

const handlers = {
  health: async () => {
    const h = await call('/health');
    reloadIfServerUpdated(h);
    return h;
  },
  list: () => call('/jobs'),
  pauseAll: ({ paused }) => call('/pause_all', { paused }),
  start: ({ url, start, background }) => call('/jobs', { url, start, background: !!background }),
  detach: ({ id }) => call(`/jobs/${encodeURIComponent(id)}/detach`, {}),
  delete: ({ id }) => call(`/jobs/${encodeURIComponent(id)}/delete`, {}),
  stop: ({ id }) => call(`/jobs/${encodeURIComponent(id)}/stop`, {}),
  redo: ({ id, start }) => call(`/jobs/${encodeURIComponent(id)}/redo`, { start: start || 0 }),
  focus: ({ id, start }) => call(`/jobs/${encodeURIComponent(id)}/focus`, { start }),
  poll: ({ id, from, script }) =>
    call(`/jobs/${encodeURIComponent(id)}?from=${from}&script=${script}`),
  // плеер выбран в одном фрейме — остальные фреймы вкладки выходят из режима выбора
  picked: async (_msg, sender) => {
    chrome.tabs.sendMessage(sender.tab.id, { type: 'cancelPick' }).catch(() => {});
    return { ok: true };
  },
};

chrome.runtime.onMessage.addListener((msg, sender, reply) => {
  const h = handlers[msg?.type];
  if (!h) return false;
  Promise.resolve(h(msg, sender))
    .then((data) => reply({ ok: true, data }))
    .catch((e) => reply({ ok: false, error: e.message || String(e), ...(e.code && { code: e.code }) }));
  return true; // ответ асинхронный
});
