// Обвязка тестов расширения: страницы в jsdom и поддельный API chrome.*.
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { JSDOM } = require('jsdom');

const EXT = path.join(__dirname, '..', '..', 'extension');
const read = (p) => fs.readFileSync(path.join(EXT, p), 'utf8');

const realSetTimeout = setTimeout;  // тесты с t.mock.timers подменяют глобальный
const tick = (ms = 0) => new Promise((r) => realSetTimeout(r, ms));

// Дождаться, пока условие станет истинным (асинхронные обработчики, промисы).
async function until(cond, what = 'условие', timeout = 2000) {
  const end = Date.now() + timeout;
  for (;;) {
    const v = cond();
    if (v) return v;
    if (Date.now() > end) throw new Error(`не дождались: ${what}`);
    await tick(5);
  }
}

// chrome.* с записью сообщений. handlers[type](msg) -> ответ background ({ok, data} / {ok:false, error}).
// lang — язык Chrome (chrome.i18n.getUILanguage): тексты в тестах по умолчанию русские
function fakeChrome({ handlers = {}, local = {}, sync = {}, lang = 'ru' } = {}) {
  const sent = [];       // сообщения в background (runtime.sendMessage)
  const toTab = [];      // сообщения во вкладку (tabs.sendMessage)
  const listeners = [];  // runtime.onMessage
  const storage = { local: { ...local }, sync: { ...sync } };
  const area = (name) => ({
    get(defaults, cb) {
      const res = { ...(defaults || {}), ...storage[name] };
      if (cb) return cb(res);
      return Promise.resolve(res);
    },
    set(obj, cb) { Object.assign(storage[name], obj); cb?.(); return Promise.resolve(); },
  });
  const chrome = {
    i18n: { getUILanguage: () => lang },
    runtime: {
      id: 'test-extension',
      sendMessage(msg) {
        if (chrome.closed) return new Promise(() => {});  // окно закрыто — ответа не будет
        msg = JSON.parse(JSON.stringify(msg));  // Chrome тоже сериализует сообщения
        sent.push(msg);
        const h = handlers[msg.type];
        return Promise.resolve(h ? h(msg) : { ok: false, error: `нет обработчика ${msg.type}` });
      },
      onMessage: { addListener: (fn) => listeners.push(fn) },
      getManifest: () => JSON.parse(read('manifest.json')),
      getURL: (p) => `chrome-extension://test-extension/${p}`,
      reload() { chrome.reloaded = (chrome.reloaded || 0) + 1; },
    },
    tabs: {
      query: async () => [{ id: 7 }],
      sendMessage(tabId, msg) {
        toTab.push(JSON.parse(JSON.stringify(msg)));
        return Promise.reject(new Error('Could not establish connection'));
      },
      create: async () => {},
    },
    storage: { local: area('local'), sync: area('sync'), onChanged: { addListener() {} } },
  };
  // доставить сообщение так, как его доставил бы Chrome; вернуть ответ слушателя
  chrome.deliver = (msg) => new Promise((resolve) => {
    let replied = false;
    for (const fn of listeners) {
      fn(msg, { tab: { id: 7 } }, (r) => { replied = true; resolve(r === undefined ? r : JSON.parse(JSON.stringify(r))); });
    }
    if (!replied) realSetTimeout(() => resolve(undefined), 20);
  });
  return { chrome, sent, toTab, storage, listeners };
}

// Окно расширения (popup) в jsdom.
function loadPopup(opts = {}) {
  const fake = fakeChrome(opts);
  const dom = new JSDOM(read('popup/popup.html'), { runScripts: 'outside-only', pretendToBeVisual: true,
                                                    url: 'chrome-extension://test-extension/popup/popup.html' });
  const { window } = dom;
  window.chrome = fake.chrome;
  // файлы расширения «с диска» (popup сверяет версию manifest.json)
  window.fetch = async (url) => {
    const file = String(url).replace('chrome-extension://test-extension/', '');
    const data = JSON.parse(read(file));
    if (file === 'manifest.json' && opts.diskVersion) data.version = opts.diskVersion;
    return { ok: true, json: async () => data };
  };
  const closeWindow = window.close.bind(window);
  window.close = () => {};          // popup закрывает себя после «Выбрать плеер»
  window.eval(read('i18n.js'));
  window.eval(read('popup/popup.js'));
  return { ...fake, window, document: window.document, $: (id) => window.document.getElementById(id),
           dispose: async () => { fake.chrome.closed = true; await tick(30); closeWindow(); } };
}

// Страница с плеером и content.js.
function loadPage(html, opts = {}) {
  const fake = fakeChrome(opts);
  const dom = new JSDOM(html, { runScripts: 'outside-only', pretendToBeVisual: true,
                                url: opts.url || 'https://www.youtube.com/watch?v=PAGEVIDEO01' });
  const { window } = dom;
  window.chrome = fake.chrome;
  // в jsdom нет раскладки: видео — прямоугольник 0..640 x 0..360, под курсором всегда оно
  window.document.elementsFromPoint = () => [...window.document.querySelectorAll('video')];
  window.HTMLMediaElement.prototype.pause = () => {};
  for (const v of window.document.querySelectorAll('video')) {
    v.getBoundingClientRect = () => ({ left: 0, top: 0, right: 640, bottom: 360, width: 640, height: 360 });
  }
  window.eval(read('i18n.js'));
  window.eval(read('content.js'));
  return { ...fake, window, document: window.document, dispose: () => dom.window.close() };
}

// Фоновый service worker: background.js в отдельном контексте с поддельным fetch.
function loadBackground({ fetch, local = {} } = {}) {
  const fake = fakeChrome({ local });
  const ctx = vm.createContext({ chrome: fake.chrome, fetch, setTimeout, console, JSON, Promise, Error });
  vm.runInContext(read('background.js'), ctx);
  const call = (msg) => fake.chrome.deliver(msg);
  return { ...fake, ctx, call };
}

module.exports = { loadPopup, loadPage, loadBackground, fakeChrome, until, tick, read };
