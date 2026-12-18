// Выбор плеера на странице и показ субтитров поверх него.
(() => {
  if (window.__srpskiTitlovi) return;
  window.__srpskiTitlovi = true;

  const isTop = window === window.top;
  const POLL_MS = 1500;
  const IS_MAC = /Mac/i.test(navigator.userAgentData?.platform || navigator.platform);
  const RELOAD_KEY = IS_MAC ? '⌘R' : 'F5';  // обновить страницу
  const settings = { script: 'latin', fontSize: 28 };

  chrome.storage.sync.get(settings, (s) => Object.assign(settings, s));
  chrome.storage.onChanged.addListener((changes) => {
    for (const [k, { newValue }] of Object.entries(changes)) settings[k] = newValue;
    if (changes.script && session) session.refetch();
    if (changes.fontSize && session) session.layoutKey = '';
  });

  // Ошибки связи со страницей расширения (не с сервером).
  class LinkError extends Error {}
  const contextGone = () => !chrome.runtime?.id; // расширение перезагрузили — этот скрипт «осиротел»

  // Запрос через background. Сбой канала (Chrome усыпил/перезапустил service worker)
  // повторяем; ответ сервера с ошибкой — не повторяем.
  async function send(msg, tries = 3) {
    for (let i = 0; ; i++) {
      if (contextGone()) throw new LinkError(`Расширение перезагружено — обновите страницу (${RELOAD_KEY})`);
      let r;
      try {
        r = await chrome.runtime.sendMessage(msg);
      } catch (e) {
        if (contextGone()) throw new LinkError(`Расширение перезагружено — обновите страницу (${RELOAD_KEY})`);
        if (i + 1 >= tries) throw new LinkError(e.message || String(e));
        await new Promise((res) => setTimeout(res, 500 * (i + 1)));
        continue;
      }
      if (!r?.ok) throw new Error(r?.error || 'нет ответа от расширения');
      return r.data;
    }
  }

  // ------------------------------------------------------------ выбор плеера

  let picker = null;

  function videoAt(x, y) {
    const hit = document.elementsFromPoint(x, y).find((el) => el.tagName === 'VIDEO');
    if (hit) return hit;
    // видео бывает перекрыто слоями плеера, которые не дают elementsFromPoint до него добраться
    return [...document.querySelectorAll('video')].find((v) => {
      const r = v.getBoundingClientRect();
      return r.width > 0 && x >= r.left && x <= r.right && y >= r.top && y <= r.bottom;
    });
  }

  function startPick() {
    stopPick();
    const box = document.createElement('div');
    box.className = 'sst-pick-box';
    box.hidden = true;
    const hint = document.createElement('div');
    hint.className = 'sst-pick-hint';
    hint.textContent = 'Кликните по видео для субтитров · Esc — отмена';
    document.documentElement.append(box, hint);

    let hovered = null;
    const onMove = (e) => {
      hovered = videoAt(e.clientX, e.clientY);
      if (!hovered) return (box.hidden = true);
      const r = hovered.getBoundingClientRect();
      Object.assign(box.style, {
        left: r.left + 'px', top: r.top + 'px', width: r.width + 'px', height: r.height + 'px',
      });
      box.hidden = false;
    };
    // плеер не должен получить клик (иначе YouTube поставит паузу)
    const block = (e) => {
      if (!videoAt(e.clientX, e.clientY)) return;
      e.preventDefault();
      e.stopPropagation();
      e.stopImmediatePropagation();
    };
    const onClick = (e) => {
      const v = videoAt(e.clientX, e.clientY);
      if (!v) return stopPick();
      block(e);
      stopPick();
      send({ type: 'picked' }).catch(() => {});
      startSession(v);
    };
    const onKey = (e) => e.key === 'Escape' && stopPick();

    const opts = { capture: true };
    window.addEventListener('mousemove', onMove, opts);
    for (const t of ['pointerdown', 'mousedown', 'pointerup', 'mouseup']) window.addEventListener(t, block, opts);
    window.addEventListener('click', onClick, opts);
    window.addEventListener('keydown', onKey, opts);

    picker = () => {
      window.removeEventListener('mousemove', onMove, opts);
      for (const t of ['pointerdown', 'mousedown', 'pointerup', 'mouseup']) window.removeEventListener(t, block, opts);
      window.removeEventListener('click', onClick, opts);
      window.removeEventListener('keydown', onKey, opts);
      box.remove();
      hint.remove();
    };
  }

  function stopPick() {
    if (picker) picker();
    picker = null;
  }

  // ------------------------------------------------------------ сессия субтитров

  let session = null;

  function startSession(video) {
    stopSession();
    session = new Session(video);
  }

  function stopSession() {
    if (session) session.destroy();
    session = null;
  }

  class Session {
    constructor(video) {
      this.video = video;
      this.alive = true;
      this.layoutKey = '';
      this.frame = 0;
      this.root = document.createElement('div');
      this.root.className = 'sst-overlay';
      this.cueEl = document.createElement('div');
      this.cueEl.className = 'sst-cue';
      this.badge = document.createElement('div');
      this.badge.className = 'sst-badge';
      this.root.append(this.cueEl, this.badge);

      // Выделение текста субтитров: клики по строке не должны доходить до плеера
      // (в полноэкранном режиме оверлей внутри плеера: клик — пауза, двойной — выход из полного экрана)
      this.selecting = false;
      const own = (e) => e.stopPropagation();
      for (const t of ['click', 'dblclick', 'mouseup', 'pointerup', 'contextmenu']) this.cueEl.addEventListener(t, own);
      for (const t of ['mousedown', 'pointerdown']) {
        this.cueEl.addEventListener(t, (e) => { e.stopPropagation(); this.selecting = true; });
      }
      this.onPointerUp = () => { this.selecting = false; };
      window.addEventListener('pointerup', this.onPointerUp, true);

      this.onSeeked = () => this.sendFocus();
      video.addEventListener('seeked', this.onSeeked);
      this.loop = this.loop.bind(this);
      requestAnimationFrame(this.loop);
      this.begin();
    }

    // новое видео (или первое): спросить сервер
    async begin() {
      this.detach();
      this.url = videoUrlFor(this.video);
      this.jobId = null;
      this.cues = [];
      this.received = 0;
      this.epoch = null;
      this.status = 'starting'; // ждём ответа сервера (он узнаёт у сайта данные видео)
      this.progress = 0;
      this.pollErrors = 0;
      this.shownCue = null;
      this.cueEl.textContent = '';
      this.setBadge('Связываюсь с сервером…');
      clearTimeout(this.timer);
      const url = this.url;
      try {
        const job = await send({ type: 'start', url, start: this.video.currentTime || 0 });
        if (!this.alive || url !== this.url) return;
        this.jobId = job.id;
        this.poll();
      } catch (e) {
        if (!this.alive || url !== this.url) return;
        // сервер ещё не запущен / связь моргнула — ждём и пробуем снова
        const retry = !contextGone() && (e instanceof LinkError || /Failed to fetch|NetworkError/i.test(e.message));
        this.fail(e, retry);
        if (retry) this.timer = setTimeout(() => this.alive && url === this.url && this.begin(), 3000);
      }
    }

    async poll() {
      if (!this.alive || !this.jobId) return;
      const id = this.jobId;
      try {
        const d = await send({ type: 'poll', id, from: this.received, script: settings.script });
        if (!this.alive || id !== this.jobId) return;
        // сервер собрал список строк заново (перезапуск и т.п.): номера устарели — всё с начала
        if (d.epoch && this.epoch && d.epoch !== this.epoch) {
          this.epoch = d.epoch;
          this.cues = [];
          this.received = 0;
          this.shownCue = undefined;
          return this.poll();
        }
        if (d.epoch) this.epoch = d.epoch;
        this.received = d.total;
        this.status = d.status;
        this.progress = d.progress;
        this.reason = d.reason;
        this.pollErrors = 0;
        if (d.segments.length) this.addCues(d.segments);
        if (d.status === 'error') return this.fail(new Error(d.error));
        this.updateBadge();
        if (d.status !== 'done' && d.status !== 'stopped') this.timer = setTimeout(() => this.poll(), POLL_MS);
      } catch (e) {
        if (!this.alive || id !== this.jobId) return;
        // субтитры удалили из окна расширения — убрать с видео и больше не запрашивать
        if (/удалено/.test(e.message)) return stopSession();
        // сервер перезапустили и он забыл задачу — поставить заново
        if (/нет такой задачи/.test(e.message)) return this.begin();
        // временный сбой (сервер перезапускается, service worker уснул) — пробуем ещё
        const retry = !contextGone() && ++this.pollErrors <= 20;
        this.fail(e, retry);
        if (retry) this.timer = setTimeout(() => this.poll(), POLL_MS * 2);
      }
    }

    // смена алфавита: перекачать весь текст
    refetch() {
      if (!this.jobId) return;
      clearTimeout(this.timer);
      this.cues = [];
      this.received = 0;
      this.shownCue = null;
      this.poll();
    }

    addCues(segs) {
      this.cues.push(...segs);
      this.cues.sort((a, b) => a.start - b.start);
      this.shownCue = undefined; // перерисовать
    }

    sendFocus() {
      if (!this.jobId || this.status === 'done') return;
      send({ type: 'focus', id: this.jobId, start: this.video.currentTime }).catch(() => {});
    }

    cueAt(t) {
      const c = this.cues;
      let lo = 0, hi = c.length - 1, idx = -1;
      while (lo <= hi) {
        const mid = (lo + hi) >> 1;
        if (c[mid].start <= t) { idx = mid; lo = mid + 1; } else hi = mid - 1;
      }
      const cue = c[idx];
      return cue && t <= cue.end + 0.4 ? cue : null;
    }

    loop() {
      if (!this.alive) return;
      const v = this.video;
      if (!v.isConnected) return stopSession();

      // YouTube и другие SPA меняют видео без перезагрузки страницы
      // (проверяем раз в ~полсекунды: поиск ссылки в DOM не бесплатный)
      if (++this.frame % 30 === 0) {
        const now = videoUrlFor(v);
        if (now !== this.url && videoKey(now) !== videoKey(this.url)) this.begin();
      }

      // при полноэкранном режиме оверлей должен быть внутри полноэкранного элемента
      const fs = document.fullscreenElement;
      const parent = fs && fs.contains(v) ? fs : document.documentElement;
      if (this.root.parentNode !== parent) parent.append(this.root);

      const r = v.getBoundingClientRect();
      const key = `${r.left}|${r.top}|${r.width}|${r.height}|${settings.fontSize}`;
      if (key !== this.layoutKey) {
        this.layoutKey = key;
        Object.assign(this.root.style, {
          left: r.left + 'px', top: r.top + 'px', width: r.width + 'px', height: r.height + 'px',
          display: r.width ? '' : 'none',
          fontSize: Math.max(14, settings.fontSize * (r.width / 1280)) + 'px',
        });
      }

      const cue = this.cueAt(v.currentTime);
      // пока в строке выделяют или выделили текст — не меняем её, чтобы успеть скопировать
      if (cue !== this.shownCue && !this.isSelected()) {
        this.shownCue = cue;
        this.cueEl.textContent = cue ? cue.text : '';
        this.cueEl.hidden = !cue;
        this.updateBadge();
      }
      requestAnimationFrame(this.loop);
    }

    isSelected() {
      if (this.selecting) return true;
      const sel = getSelection();
      return !!sel && !sel.isCollapsed && this.cueEl.contains(sel.anchorNode);
    }

    updateBadge() {
      if (this.status === 'error') return; // текст ошибки уже показан
      if (this.status === 'done') return this.setBadge('');
      if (this.status === 'stopped') {
        return this.setBadge(`Распознавание остановлено (${Math.round((this.progress || 0) * 100)}%)`);
      }
      if (this.status === 'starting') return this.setBadge('Связываюсь с сервером…');
      if (this.status === 'downloading') return this.setBadge('Скачиваю аудио…');
      const pct = Math.round((this.progress || 0) * 100);
      if (this.reason === 'all') return this.setBadge(`Распознавание на паузе (${pct}%) — продолжить в окне расширения`);
      if (this.status === 'queued') return this.setBadge('Жду, пока распознается другое видео…');
      if (this.status === 'paused') return this.setBadge(`На паузе (${pct}%): распознаётся видео, выбранное позже`);
      // пока нет ни одного субтитра — показываем крупно, потом маленьким значком в углу
      this.setBadge(`Распознаю… ${pct}%`, this.cues.length === 0);
    }

    setBadge(text, loud = false) {
      this.badge.textContent = text;
      this.badge.hidden = !text;
      this.badge.classList.toggle('sst-badge-loud', loud);
    }

    fail(e, retrying = false) {
      const msg = String(e.message || e);
      const offline = /Failed to fetch|NetworkError/i.test(msg);
      let text = offline ? 'Сервер субтитров не запущен (server/start-server.bat)'
        : e instanceof LinkError ? msg : 'Ошибка: ' + msg;
      if (retrying) text += ' · пробую снова…';
      else this.status = 'error';
      this.setBadge(text, true);
    }

    // сказать серверу, что это видео тут больше не смотрят (пауза распознавания)
    detach() {
      if (this.jobId && this.status !== 'done' && !contextGone()) {
        chrome.runtime.sendMessage({ type: 'detach', id: this.jobId }).catch(() => {});
      }
    }

    destroy() {
      this.detach();
      this.alive = false;
      clearTimeout(this.timer);
      this.video.removeEventListener('seeked', this.onSeeked);
      window.removeEventListener('pointerup', this.onPointerUp, true);
      this.root.remove();
    }
  }

  // Адрес самого видео, а не страницы: на странице канала YouTube играет трейлер,
  // во встроенных плеерах страница вообще чужая. Плеер YouTube держит ссылку на видео в заголовке.
  function videoUrlFor(video) {
    const player = video.closest('.html5-video-player');
    const link = player?.querySelector('a.ytp-title-link[href*="v="], a.ytp-title-link[href*="youtu.be/"]');
    if (link?.href) return link.href;
    return location.href;
  }

  // одно и то же видео при разных параметрах (&t=, &list=)
  function videoKey(href) {
    try {
      const u = new URL(href);
      if (/youtube\.com$/.test(u.hostname) && u.searchParams.get('v')) return 'yt:' + u.searchParams.get('v');
      return u.origin + u.pathname;
    } catch {
      return href;
    }
  }

  // вкладку закрывают или уходят со страницы — распознавание этого видео на паузу
  window.addEventListener('pagehide', () => session?.detach());

  // ------------------------------------------------------------ Alt+Shift+S (на Mac ⌥ Option+Shift+S) — выбрать плеер

  window.addEventListener('keydown', (e) => {
    if (e.altKey && e.shiftKey && e.code === 'KeyS') {
      e.preventDefault();
      picker ? stopPick() : startPick();
    }
  }, true);

  // ------------------------------------------------------------ сообщения из popup

  chrome.runtime.onMessage.addListener((msg, _sender, reply) => {
    switch (msg?.type) {
      case 'pick':
        startPick();
        if (isTop) reply({ ok: true, videos: document.querySelectorAll('video').length });
        return false;
      case 'deleted':
        if (session && session.jobId === msg.id) stopSession();
        return false;
      case 'position':  // popup: где сейчас смотрят это видео («заново» — с этого места)
        if (session && session.jobId === msg.id) reply({ t: session.video.currentTime || 0 });
        return false;
      case 'resumed':
        if (session && session.jobId === msg.id) session.begin();
        return false;
      case 'cancelPick':
        stopPick();
        return false;
      case 'stop':
        stopPick();
        stopSession();
        return false;
      case 'status':
        if (!session) return false; // отвечает только фрейм с активными субтитрами
        reply({
          active: true,
          jobId: session.jobId,
          status: session.status,
          progress: session.progress || 0,
          cues: session.cues.length,
        });
        return false;
    }
    return false;
  });
})();
