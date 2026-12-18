// content.js: выбор плеера, адрес видео, субтитры, удаление, закрытие вкладки.
const test = require('node:test');
const assert = require('node:assert/strict');
const { loadPage, until, tick } = require('./helpers');

// плеер YouTube: на странице канала играет трейлер, его адрес — в ссылке заголовка плеера
const CHANNEL_PAGE = `<!DOCTYPE html><html><body>
  <div class="html5-video-player">
    <a class="ytp-title-link" href="https://www.youtube.com/watch?v=TRAILER0001">Трейлер</a>
    <video></video>
  </div></body></html>`;
const PLAIN_PAGE = '<!DOCTYPE html><html><body><video></video></body></html>';

const segs = [
  { start: 0, end: 2, text: 'Zdravo svima' },
  { start: 2, end: 4, text: 'Kako ste' },
];

function page(html, { poll, lang } = {}) {
  let polls = 0;
  const p = loadPage(html, {
    lang,
    url: 'https://www.youtube.com/@Pojacalo',
    handlers: {
      picked: () => ({ ok: true, data: {} }),
      start: (m) => ({ ok: true, data: { id: 'job1', status: 'transcribing', url: m.url } }),
      detach: () => ({ ok: true, data: {} }),
      focus: () => ({ ok: true, data: {} }),
      poll: (m) => {
        polls++;
        return poll ? poll(m, polls) : {
          ok: true,
          data: { status: 'transcribing', progress: 0.5, total: segs.length, reason: null,
                  segments: m.from === 0 ? segs : [] },
        };
      },
    },
  });
  p.video = p.document.querySelector('video');
  p.pick = async () => {
    await p.chrome.deliver({ type: 'pick' });
    p.video.dispatchEvent(new p.window.MouseEvent('click', { bubbles: true, cancelable: true, clientX: 100, clientY: 100 }));
    await until(() => p.sent.some((m) => m.type === 'start'), 'запрос субтитров');
  };
  p.overlay = () => p.document.querySelector('.sst-overlay');
  return p;
}

test('выбор плеера: клик не доходит до плеера (YouTube не ставит паузу)', async (t) => {
  const p = page(PLAIN_PAGE);
  t.after(p.dispose);
  let playerGotClick = false;
  p.video.addEventListener('click', () => { playerGotClick = true; });
  await p.pick();
  assert.equal(playerGotClick, false);
  assert.ok(p.sent.some((m) => m.type === 'picked'));
});

test('трейлер на странице канала: берём адрес видео из плеера, а не адрес канала', async (t) => {
  const p = page(CHANNEL_PAGE);
  t.after(p.dispose);
  await p.pick();
  assert.equal(p.sent.find((m) => m.type === 'start').url, 'https://www.youtube.com/watch?v=TRAILER0001');
});

test('обычная страница: адрес страницы', async (t) => {
  const p = page(PLAIN_PAGE);
  t.after(p.dispose);
  await p.pick();
  assert.equal(p.sent.find((m) => m.type === 'start').url, 'https://www.youtube.com/@Pojacalo');
});

test('субтитры показываются по времени видео', async (t) => {
  const p = page(PLAIN_PAGE);
  t.after(p.dispose);
  await p.pick();
  Object.defineProperty(p.video, 'currentTime', { value: 2.5, writable: true });
  await until(() => p.document.querySelector('.sst-cue')?.textContent === 'Kako ste', 'вторая строка');
});

test('popup спрашивает статус — вкладка отвечает id задачи', async (t) => {
  const p = page(PLAIN_PAGE);
  t.after(p.dispose);
  await p.pick();
  await until(() => p.sent.some((m) => m.type === 'poll'), 'задача создана');
  const st = await p.chrome.deliver({ type: 'status' });
  assert.equal(st.active, true);
  assert.equal(st.jobId, 'job1');
});

test('видео удалили из popup — субтитры со страницы убираются', async (t) => {
  const p = page(PLAIN_PAGE);
  t.after(p.dispose);
  await p.pick();
  await until(() => p.overlay(), 'оверлей');
  await p.chrome.deliver({ type: 'deleted', id: 'job1' });
  await until(() => !p.overlay(), 'оверлей убран');
  assert.equal(await p.chrome.deliver({ type: 'status' }), undefined, 'вкладка больше не считает себя активной');
});

test('сервер ответил «удалено» (удалили в другом окне) — сессия заканчивается, заново не ставится', async (t) => {
  const p = page(PLAIN_PAGE, { poll: () => ({ ok: false, error: 'удалено' }) });
  t.after(p.dispose);
  await p.pick();
  await until(() => !p.overlay(), 'оверлей убран');
  await tick(50);
  assert.equal(p.sent.filter((m) => m.type === 'start').length, 1);
});

test('закрыли вкладку — серверу сообщают, чтобы поставить распознавание на паузу', async (t) => {
  const p = page(PLAIN_PAGE);
  t.after(p.dispose);
  await p.pick();
  await until(() => p.sent.some((m) => m.type === 'poll'), 'опрос');
  p.window.dispatchEvent(new p.window.Event('pagehide'));
  await until(() => p.sent.some((m) => m.type === 'detach' && m.id === 'job1'), 'detach');
});

test('Esc отменяет выбор плеера', async (t) => {
  const p = page(PLAIN_PAGE);
  t.after(p.dispose);
  await p.chrome.deliver({ type: 'pick' });
  assert.ok(p.document.querySelector('.sst-pick-hint'));
  p.window.dispatchEvent(new p.window.KeyboardEvent('keydown', { key: 'Escape' }));
  assert.equal(p.document.querySelector('.sst-pick-hint'), null);
});

test('английский Chrome: подсказка и статус на английском; удалённое видео — по коду ошибки', async (t) => {
  const p = page(PLAIN_PAGE, { lang: 'en', poll: () => ({ ok: false, error: 'deleted', code: 'deleted' }) });
  t.after(p.dispose);
  await p.chrome.deliver({ type: 'pick' });
  assert.match(p.document.querySelector('.sst-pick-hint').textContent, /^Click a video for subtitles/);
  p.video.dispatchEvent(new p.window.MouseEvent('click', { bubbles: true, cancelable: true, clientX: 100, clientY: 100 }));
  await until(() => p.sent.some((m) => m.type === 'detach'), 'сессия закрыта после «deleted»');
  assert.equal(p.overlay(), null);
});
