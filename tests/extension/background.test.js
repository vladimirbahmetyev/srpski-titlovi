// background.js: запросы к серверу и перезагрузка при обновлении программы.
const test = require('node:test');
const assert = require('node:assert/strict');
const { loadBackground, until, read } = require('./helpers');

const VERSION = JSON.parse(read('manifest.json')).version;

// fetch, который записывает запросы и отвечает по таблице путь -> [код, тело]
function fakeFetch(routes = {}) {
  const calls = [];
  const fetch = async (url, init = {}) => {
    calls.push({ url, ...init, body: init.body && JSON.parse(init.body) });
    const p = new URL(url).pathname;
    const [status, body] = routes[p] || [200, { ok: true }];
    return { ok: status < 400, status, json: async () => body };
  };
  return { fetch, calls };
}

test('POST идут с Content-Type: application/json (иначе сервер отвечает 415)', async () => {
  const f = fakeFetch();
  const bg = loadBackground({ fetch: f.fetch });
  await bg.call({ type: 'delete', id: 'youtube-9hujgc-ne2u' });
  const [c] = f.calls;
  assert.equal(c.url, 'http://127.0.0.1:8765/jobs/youtube-9hujgc-ne2u/delete');
  assert.equal(c.method, 'POST');
  assert.equal(c.headers['Content-Type'], 'application/json');
});

test('все действия popup и страницы попадают на нужные адреса', async () => {
  const f = fakeFetch();
  const bg = loadBackground({ fetch: f.fetch });
  const cases = [
    [{ type: 'list' }, '/jobs', undefined],
    [{ type: 'start', url: 'https://youtu.be/x', start: 12 }, '/jobs', { url: 'https://youtu.be/x', start: 12, background: false }],
    [{ type: 'stop', id: 'a b' }, '/jobs/a%20b/stop', {}],
    [{ type: 'detach', id: 'a' }, '/jobs/a/detach', {}],
    [{ type: 'focus', id: 'a', start: 5 }, '/jobs/a/focus', { start: 5 }],
    [{ type: 'pauseAll', paused: true }, '/pause_all', { paused: true }],
    [{ type: 'poll', id: 'a', from: 3, script: 'cyrillic' }, '/jobs/a?from=3&script=cyrillic', undefined],
  ];
  for (const [msg, path, body] of cases) {
    f.calls.length = 0;
    const r = await bg.call(msg);
    assert.equal(r.ok, true, msg.type);
    const c = f.calls[0];
    assert.equal(c.url, 'http://127.0.0.1:8765' + path, msg.type);
    assert.deepEqual(c.body, body, msg.type);
  }
});

test('ошибка сервера передаётся отправителю текстом', async () => {
  const bg = loadBackground({ fetch: fakeFetch({ '/jobs/x': [410, { error: 'удалено' }] }).fetch });
  assert.deepEqual(await bg.call({ type: 'poll', id: 'x', from: 0, script: 'latin' }),
    { ok: false, error: 'удалено' });
});

test('код ошибки сервера передаётся вместе с текстом (текст зависит от языка)', async () => {
  const bg = loadBackground({ fetch: fakeFetch({ '/jobs/x': [410, { error: 'deleted', code: 'deleted' }] }).fetch });
  assert.deepEqual(await bg.call({ type: 'poll', id: 'x', from: 0, script: 'latin' }),
    { ok: false, error: 'deleted', code: 'deleted' });
});

test('сервер не запущен — ошибка, а не зависание', async () => {
  const bg = loadBackground({ fetch: async () => { throw new TypeError('Failed to fetch'); } });
  assert.deepEqual(await bg.call({ type: 'list' }), { ok: false, error: 'Failed to fetch' });
});

test('неизвестное сообщение не перехватывается', async () => {
  const bg = loadBackground({ fetch: fakeFetch().fetch });
  assert.equal(await bg.call({ type: 'что-то' }), undefined);
});

test('сервер новее расширения — перезагрузка, но только один раз на версию', async () => {
  const f = fakeFetch({ '/health': [200, { ok: true, version: '99.0.0' }] });
  const bg = loadBackground({ fetch: f.fetch });
  await bg.call({ type: 'health' });
  await until(() => bg.chrome.reloaded === 1, 'reload');
  assert.equal(bg.storage.local.reloadedFor, '99.0.0');
  await bg.call({ type: 'health' });
  await new Promise((r) => setTimeout(r, 600));
  assert.equal(bg.chrome.reloaded, 1, 'без бесконечного цикла перезагрузок');
});

test('версии совпадают — без перезагрузки', async () => {
  const bg = loadBackground({ fetch: fakeFetch({ '/health': [200, { ok: true, version: VERSION }] }).fetch });
  await bg.call({ type: 'health' });
  await new Promise((r) => setTimeout(r, 600));
  assert.equal(bg.chrome.reloaded, undefined);
});
