// Окно расширения: список видео, удаление с подтверждением, стоп/продолжить, аккордеон «Готовые».
const test = require('node:test');
const assert = require('node:assert/strict');
const { loadPopup, until, tick } = require('./helpers');

const job = (id, status, extra = {}) => ({
  id, status, title: `Видео ${id}`, url: `https://www.youtube.com/watch?v=${id}`,
  progress: status === 'done' ? 1 : 0.17, duration: 600, watched: true, reason: null, error: null,
  updated: 1, ...extra,
});

const JOBS = [
  job('paused1', 'paused', { watched: false, reason: 'no_viewer' }),
  job('done1', 'done'),
  job('done2', 'done'),
];

// popup, у которого сервер отдаёт jobs (массив меняется на месте — как новый ответ сервера)
function popup({ jobs = JOBS, handlers = {}, local, diskVersion, lang } = {}) {
  const state = { jobs: [...jobs] };
  const p = loadPopup({
    local,
    lang,
    diskVersion,
    handlers: {
      health: () => ({ ok: true, data: { paused_all: false, model: 'large-v3', version: '0.0.0' } }),
      list: () => ({ ok: true, data: { jobs: state.jobs, paused_all: false } }),
      ...handlers,
    },
  });
  p.state = state;
  p.items = (ul = 'jobs') => [...p.$(ul).querySelectorAll('li')];
  p.item = (id) => [...p.document.querySelectorAll('li.job')].find((li) => li.querySelector('.job-title').href.endsWith(id));
  p.delBtn = (id) => p.item(id)?.querySelector('.job-btn.del');
  p.refresh = () => p.window.refresh();
  return p;
}

test('готовые видео — в сворачиваемой группе со счётчиком, остальные — в основном списке', async (t) => {
  const p = popup();
  t.after(p.dispose);
  await until(() => p.items().length === 1, 'основной список');
  assert.equal(p.items('jobs')[0].querySelector('.job-title').textContent, 'Видео paused1');
  assert.equal(p.items('doneJobs').length, 2);
  assert.equal(p.$('doneGroup').hidden, false);
  assert.equal(p.$('doneCount').textContent, '· 2');
  assert.match(p.item('paused1').textContent, /вкладка закрыта · 17%/);
});

test('группа «Готовые» скрыта, если готовых нет', async (t) => {
  const p = popup({ jobs: [job('a', 'transcribing')] });
  t.after(p.dispose);
  await until(() => p.items().length === 1, 'список');
  assert.equal(p.$('doneGroup').hidden, true);
});

test('свёрнутость «Готовых» запоминается', async (t) => {
  const p = popup({ local: { doneOpen: false } });
  t.after(p.dispose);
  await until(() => p.items('doneJobs').length === 2, 'готовые');
  assert.equal(p.$('doneGroup').open, false, 'закрыта, как в прошлый раз');
  const summary = p.$('doneGroup').querySelector('summary');
  summary.click();
  await until(() => p.storage.local.doneOpen === true, 'сохранено «открыта»');
  summary.click();
  await until(() => p.storage.local.doneOpen === false, 'сохранено «закрыта»');
});

test('регресс: опрос без изменений не пересоздаёт кнопки (иначе клик теряется)', async (t) => {
  const p = popup();
  t.after(p.dispose);
  await until(() => p.delBtn('paused1'), 'кнопка удаления');
  const before = p.delBtn('paused1');
  await p.refresh();
  await p.refresh();
  assert.equal(p.delBtn('paused1'), before, 'тот же DOM-элемент');
  // а при изменении данных — перерисовывается
  p.state.jobs[0] = { ...p.state.jobs[0], progress: 0.5 };
  await p.refresh();
  assert.notEqual(p.delBtn('paused1'), before);
  assert.match(p.item('paused1').textContent, /50%/);
});

test('удаление: подтверждение, крутилка с заблокированными кнопками, потом видео исчезает', async (t) => {
  let finish;
  const p = popup({
    handlers: { delete: () => new Promise((r) => { finish = r; }) },
  });
  t.after(p.dispose);
  await until(() => p.delBtn('paused1'), 'кнопка удаления');

  p.delBtn('paused1').click();
  assert.equal(p.delBtn('paused1').textContent, 'Точно удалить?');
  assert.equal(p.sent.filter((m) => m.type === 'delete').length, 0, 'первый клик ничего не удаляет');

  await p.refresh();                               // опрос между кликами не сбивает подтверждение
  p.delBtn('paused1').click();
  await until(() => p.sent.some((m) => m.type === 'delete'), 'запрос удаления');
  assert.deepEqual(p.sent.find((m) => m.type === 'delete'), { type: 'delete', id: 'paused1' });

  const li = p.item('paused1');
  assert.ok(li.classList.contains('busy'));
  assert.match(li.textContent, /Удаляю…/);
  for (const b of li.querySelectorAll('button')) assert.equal(b.disabled, true);

  finish({ ok: true, data: { ok: true } });
  await until(() => !p.item('paused1'), 'видео пропало из списка');
  // сервер ещё отдаёт его в списке (не успел) — всё равно не показываем
  await p.refresh();
  assert.equal(p.item('paused1'), undefined);
  // страница узнаёт об удалении, чтобы убрать субтитры
  assert.ok(p.toTab.some((m) => m.type === 'deleted' && m.id === 'paused1'));
});

test('подтверждение удаления сбрасывается через 4 с', async (t) => {
  const p = popup();
  t.after(p.dispose);
  await until(() => p.delBtn('done1'), 'кнопка удаления');
  t.mock.timers.enable({ apis: ['setTimeout'] });
  p.delBtn('done1').click();
  assert.equal(p.delBtn('done1').textContent, 'Точно удалить?');
  t.mock.timers.tick(4000);
  assert.equal(p.delBtn('done1').textContent, '✕');
});

test('удаление не удалось — видео остаётся, показана ошибка', async (t) => {
  const p = popup({ handlers: { delete: () => ({ ok: false, error: 'Failed to fetch' }) } });
  t.after(p.dispose);
  await until(() => p.delBtn('done1'), 'кнопка удаления');
  p.delBtn('done1').click();
  p.delBtn('done1').click();
  await until(() => /Ошибка: Failed to fetch/.test(p.item('done1')?.textContent || ''), 'текст ошибки');
  assert.equal(p.item('done1').classList.contains('busy'), false);
});

test('«↻ заново»: подтверждение, запрос, вкладка сбрасывает субтитры', async (t) => {
  const p = popup({ handlers: { redo: () => ({ ok: true, data: { id: 'done1', status: 'queued' } }) } });
  t.after(p.dispose);
  const redoBtn = () => p.item('done1')?.querySelector('button.redo');
  await until(redoBtn, 'кнопка «заново»');
  assert.equal(redoBtn().textContent, '↻');

  redoBtn().click();
  assert.equal(redoBtn().textContent, 'Заново?');
  assert.equal(p.sent.filter((m) => m.type === 'redo').length, 0, 'первый клик ничего не делает');

  redoBtn().click();
  await until(() => p.sent.some((m) => m.type === 'redo'), 'запрос «заново»');
  assert.deepEqual(p.sent.find((m) => m.type === 'redo'), { type: 'redo', id: 'done1', start: 0 });
  await until(() => p.toTab.some((m) => m.type === 'resumed' && m.id === 'done1'), 'вкладка узнала');
});

test('«↻ заново» у видео, открытого на вкладке, — с того места, где смотрят', async (t) => {
  const p = popup({ handlers: { redo: () => ({ ok: true, data: { id: 'done1' } }) } });
  t.after(p.dispose);
  p.chrome.tabs.sendMessage = async (tabId, msg) => {
    p.toTab.push(msg);
    return msg.type === 'position' && msg.id === 'done1' ? { t: 1325.4 } : undefined;
  };
  const redoBtn = () => p.item('done1')?.querySelector('button.redo');
  await until(redoBtn, 'кнопка «заново»');
  redoBtn().click();
  redoBtn().click();
  await until(() => p.sent.some((m) => m.type === 'redo'), 'запрос «заново»');
  assert.deepEqual(p.sent.find((m) => m.type === 'redo'), { type: 'redo', id: 'done1', start: 1325.4 });
});

test('подтверждения «заново» и «удалить» не висят одновременно', async (t) => {
  const p = popup();
  t.after(p.dispose);
  await until(() => p.delBtn('done1'), 'кнопки');
  p.item('done1').querySelector('button.redo').click();
  p.delBtn('done1').click();
  assert.equal(p.delBtn('done1').textContent, 'Точно удалить?');
  assert.equal(p.item('done1').querySelector('button.redo').textContent, '↻');
});

test('«Продолжить» у видео без вкладки — распознавать в фоне', async (t) => {
  const p = popup({ handlers: { start: () => ({ ok: true, data: { id: 'paused1' } }) } });
  t.after(p.dispose);
  await until(() => p.item('paused1'), 'видео');
  const btn = [...p.item('paused1').querySelectorAll('button')].find((b) => b.textContent === 'Продолжить');
  btn.click();
  await until(() => p.sent.some((m) => m.type === 'start'), 'запрос');
  assert.deepEqual(p.sent.find((m) => m.type === 'start'),
    { type: 'start', url: 'https://www.youtube.com/watch?v=paused1', start: 0, background: true });
});

test('«Остановить» у идущего распознавания', async (t) => {
  const p = popup({ jobs: [job('run1', 'transcribing')], handlers: { stop: () => ({ ok: true, data: {} }) } });
  t.after(p.dispose);
  await until(() => p.item('run1'), 'видео');
  [...p.item('run1').querySelectorAll('button')].find((b) => b.textContent === 'Остановить').click();
  await until(() => p.sent.some((m) => m.type === 'stop'), 'запрос');
  assert.deepEqual(p.sent.find((m) => m.type === 'stop'), { type: 'stop', id: 'run1' });
});

test('пауза всего', async (t) => {
  const p = popup({ handlers: { pauseAll: () => ({ ok: true, data: { paused_all: true } }) } });
  t.after(p.dispose);
  await until(() => !p.$('pauseAll').hidden, 'кнопка паузы');
  p.$('pauseAll').click();
  await until(() => p.sent.some((m) => m.type === 'pauseAll'), 'запрос');
  assert.deepEqual(p.sent.find((m) => m.type === 'pauseAll'), { type: 'pauseAll', paused: true });
});

test('сервер не запущен', async (t) => {
  const p = popup({ handlers: { health: () => ({ ok: false, error: 'Failed to fetch' }),
                                list: () => ({ ok: false, error: 'Failed to fetch' }) } });
  t.after(p.dispose);
  await until(() => /Сервер не запущен/.test(p.$('server').textContent), 'статус');
  assert.ok(p.$('server').classList.contains('bad'));
  assert.equal(p.$('pauseAll').hidden, true);
});

test('нет ни одного видео', async (t) => {
  const p = popup({ jobs: [] });
  t.after(p.dispose);
  await until(() => p.sent.some((m) => m.type === 'list'), 'запрос списка');
  await tick(20);
  assert.equal(p.$('jobsEmpty').hidden, false);
  assert.equal(p.$('doneGroup').hidden, true);
});

test('файлы на диске новее загруженного расширения — перезагрузиться (иначе работает старый background)', async (t) => {
  const p = popup({ diskVersion: '99.0.0' });
  t.after(p.dispose);
  await until(() => p.chrome.reloaded === 1, 'chrome.runtime.reload()');
});

test('версии совпадают — не перезагружаться', async (t) => {
  const p = popup();
  t.after(p.dispose);
  await until(() => p.items().length, 'список');
  await tick(20);
  assert.equal(p.chrome.reloaded, undefined);
});

test('английский Chrome — интерфейс на английском', async (t) => {
  const p = popup({ lang: 'en-US' });
  t.after(p.dispose);
  await until(() => p.item('paused1'), 'список видео');
  assert.equal(p.document.documentElement.lang, 'en');
  assert.equal(p.$('pick').textContent, 'Pick player');
  assert.match(p.$('server').textContent, /^Server is running/);
  assert.match(p.$('tab').textContent, /^Or .*\+Shift\+S on the page$/);
  assert.match(p.item('done1').textContent, /Done/);
  assert.equal(p.$('jobsEmpty').textContent, 'No videos yet');
  assert.match(p.item('paused1').textContent, /Paused · tab closed/);
});

test('кнопка «Открыть страницу программы» открывает страницу сервера в новой вкладке', async (t) => {
  const p = popup();
  t.after(p.dispose);
  const opened = [];
  p.chrome.tabs.create = async (o) => { opened.push(o.url); };
  let closed = false;
  p.window.close = () => { closed = true; };
  assert.equal(p.$('openPage').dataset.i18n, 'openPage');
  assert.match(p.window.T('openPage'), /страницу программы|app page/);
  p.$('openPage').click();
  assert.deepEqual(opened, ['http://127.0.0.1:8765/']);
  assert.ok(closed);
});
