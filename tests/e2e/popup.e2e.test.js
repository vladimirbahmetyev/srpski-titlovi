// Браузерные тесты: настоящий Chromium с расширением + подставной сервер (server/tests/e2e_server.py).
// Сервер занимает порт расширения 8765 — перед запуском остановите обычный сервер (трей).
//   npm run test:e2e
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { spawn, spawnSync } = require('node:child_process');
const { chromium } = require('playwright');

const ROOT = path.join(__dirname, '..', '..');
const EXT = path.join(ROOT, 'extension');
const SERVER = 'http://127.0.0.1:8765';
const PAUSED = 'youtube-9hujgc-ne2u';

let srv, dataDir, context, extId;

// uv запускает python дочерним процессом: на Windows kill() убил бы только uv
function stopServer() {
  if (!srv || srv.exitCode !== null) return;
  if (process.platform === 'win32') spawnSync('taskkill', ['/PID', String(srv.pid), '/T', '/F']);
  else srv.kill();
}
process.on('exit', stopServer);

async function startServer() {
  const busy = await fetch(SERVER + '/health').then(() => true, () => false);
  if (busy) throw new Error('Порт 8765 занят: остановите сервер субтитров (трей → Выход) и запустите снова');
  srv = spawn('uv', ['run', '--with', 'pytest', 'python', 'tests/e2e_server.py', '8765'],
    { cwd: path.join(ROOT, 'server'), stdio: ['ignore', 'pipe', 'inherit'],
      env: { ...process.env, PYTHONUTF8: '1' } });  // русский вывод: консоль Windows бывает в cp1252
  dataDir = await new Promise((resolve, reject) => {
    let out = '';
    srv.stdout.on('data', (b) => {
      out += b;
      const m = out.match(/READY \d+ (.+)/);
      if (m) resolve(m[1].trim());
    });
    srv.on('exit', (code) => reject(new Error(`подставной сервер вышел с кодом ${code}`)));
  });
}

test.before(async () => {
  await startServer();
  context = await chromium.launchPersistentContext('', {
    channel: 'chromium',          // в обычном Chrome загрузка расширения из папки флагом отключена
    headless: true,
    locale: 'ru-RU',  // тексты интерфейса в тестах — русские
    args: [`--disable-extensions-except=${EXT}`, `--load-extension=${EXT}`, '--lang=ru'],
  });
  let [sw] = context.serviceWorkers();
  sw ??= await context.waitForEvent('serviceworker');
  extId = new URL(sw.url()).host;
});

test.after(async () => {
  await context?.close();
  stopServer();
});

async function openPopup() {
  const page = await context.newPage();
  await page.setViewportSize({ width: 380, height: 700 });
  await page.goto(`chrome-extension://${extId}/popup/popup.html`);
  return page;
}

const item = (page, title) => page.locator('li.job', { hasText: title });
const jobs = () => fetch(SERVER + '/jobs').then((r) => r.json()).then((d) => d.jobs.map((j) => j.id));

test('аккордеон «Готовые»: счётчик, сворачивание, запоминание', async () => {
  const page = await openPopup();
  await item(page, 'Самая тяжелая').waitFor();
  const group = page.locator('#doneGroup');
  await assert.doesNotReject(group.locator('li.job', { hasText: 'Slagalica' }).waitFor());
  assert.equal(await page.locator('#doneCount').textContent(), '· 2');

  await page.click('#doneGroup > summary');                     // свернуть
  await page.locator('#doneJobs').waitFor({ state: 'hidden' });
  // записалось (waitForFunction не ждёт промисы — опрашиваем сами)
  for (let i = 0; i < 50; i++) {
    const saved = await page.evaluate(() => chrome.storage.local.get('doneOpen'));
    if (saved.doneOpen === false) break;
    await page.waitForTimeout(20);
  }
  await page.close();

  const again = await openPopup();                              // открыли окно снова — свёрнуто
  await item(again, 'Самая тяжелая').waitFor();
  assert.equal(await again.locator('#doneGroup').evaluate((d) => d.open), false);
  await again.click('#doneGroup > summary');                    // развернуть обратно
  await again.locator('#doneJobs').waitFor({ state: 'visible' });
  await again.close();
});

test('удаление видео на паузе: долгий клик переживает опрос, подтверждение, файлы стёрты', async () => {
  assert.ok(fs.existsSync(path.join(dataDir, 'cache', 'youtube-9HuJgc-NE2U.webm')));
  const page = await openPopup();
  const li = item(page, 'Самая тяжелая');
  await li.waitFor();

  // нажать и держать дольше цикла опроса (1,5 с): раньше список пересоздавался и клик терялся
  const del = li.locator('.job-btn.del');
  const box = await del.boundingBox();
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
  await page.mouse.down();
  await page.waitForTimeout(2000);
  await page.mouse.up();
  await assert.doesNotReject(li.locator('.job-btn.del', { hasText: 'Точно удалить?' }).waitFor({ timeout: 2000 }),
    'после первого клика — просьба подтвердить');

  await li.locator('.job-btn.del').click();
  await li.waitFor({ state: 'detached', timeout: 5000 });

  assert.ok(!(await jobs()).includes(PAUSED), 'сервер больше не отдаёт видео');
  assert.equal((await fetch(`${SERVER}/jobs/${PAUSED}`)).status, 410);
  const left = fs.readdirSync(path.join(dataDir, 'cache')).filter((f) => f.toLowerCase().startsWith(PAUSED));
  assert.deepEqual(left, [], 'субтитры и аудио удалены');

  // окно открыли заново — видео не вернулось
  await page.reload();
  await page.locator('#doneGroup li.job').first().waitFor();
  assert.equal(await item(page, 'Самая тяжелая').count(), 0);
  await page.close();
});
