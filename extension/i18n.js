// Язык интерфейса расширения — по языку Chrome (обычно он же язык системы): ru или en.
// Общий для popup и страницы: T('key', { n: 5 }) -> строка.
(() => {
  if (globalThis.T) return;
  const ui = (globalThis.chrome?.i18n?.getUILanguage?.() || navigator.language || 'en').toLowerCase();
  const LANG = ui.startsWith('ru') ? 'ru' : 'en';
  const IS_MAC = /Mac/i.test(navigator.userAgentData?.platform || navigator.platform);

  const S = {
    // popup: шапка и настройки
    checkingServer: ['Проверяю сервер…', 'Checking the server…'],
    pauseAll: ['⏸ Пауза всего', '⏸ Pause all'],
    resumeAll: ['▶ Продолжить всё', '▶ Resume all'],
    pickPlayer: ['Выбрать плеер', 'Pick player'],
    stopOnTab: ['Выключить субтитры на вкладке', 'Turn off subtitles on this tab'],
    pickHint: ['Или {key}+Shift+S на странице', 'Or {key}+Shift+S on the page'],
    videos: ['Видео', 'Videos'],
    doneGroup: ['Готовые', 'Done'],
    noVideos: ['Пока ни одного видео', 'No videos yet'],
    settings: ['Настройки', 'Settings'],
    alphabet: ['Алфавит', 'Alphabet'],
    asWhisper: ['Как распознал Whisper', 'As recognized by Whisper'],
    textSize: ['Размер текста', 'Text size'],
    openPage: ['Открыть страницу программы ↗', 'Open the app page ↗'],
    subsOnTab: ['На этой вкладке включены субтитры', 'Subtitles are on for this tab'],
    reloadPage: ['Обновите страницу ({key}) — расширение было загружено или перезагружено после её открытия.',
      'Reload the page ({key}): the extension was loaded or reloaded after it was opened.'],
    serverOk: ['Сервер работает · {model}', 'Server is running · {model}'],
    pausedAll: ['Распознавание на паузе', 'Recognition paused'],
    serverDown: ['Сервер не запущен.<br>Запустите программу Srpski titlovi.',
      'The server is not running.<br>Start the Srpski titlovi app.'],

    // popup: состояния видео
    st_queued: ['Ждёт очереди', 'Queued'],
    st_paused: ['На паузе', 'Paused'],
    st_downloading: ['Скачивание аудио', 'Downloading audio'],
    st_transcribing: ['Распознавание', 'Recognizing'],
    st_done: ['Готово', 'Done'],
    st_stopped: ['Остановлено', 'Stopped'],
    st_error: ['Ошибка', 'Error'],
    pausedTabClosed: ['На паузе · вкладка закрыта', 'Paused · tab closed'],
    pausedAllShort: ['На паузе · общая пауза', 'Paused · all paused'],
    thisTab: ['эта вкладка · ', 'this tab · '],
    errorPrefix: ['Ошибка: {e}', 'Error: {e}'],
    failedGeneric: ['не получилось', 'failed'],

    // popup: кнопки видео
    confirmDelete: ['Точно удалить?', 'Delete?'],
    deleteTitle: ['Удалить субтитры этого видео', 'Delete subtitles of this video'],
    deleting: ['Удаляю…', 'Deleting…'],
    confirmRedo: ['Заново?', 'Redo?'],
    redoTitle: ['Распознать заново: если в субтитрах пропуски', 'Recognize again: if subtitles have gaps'],
    redoing: ['Начинаю заново…', 'Starting over…'],
    stop: ['Остановить', 'Stop'],
    resume: ['Продолжить', 'Continue'],
    stopping: ['Останавливаю…', 'Stopping…'],
    resuming: ['Продолжаю…', 'Continuing…'],

    // страница с видео
    extReloaded: ['Расширение перезагружено — обновите страницу ({key})',
      'The extension was reloaded: reload the page ({key})'],
    noAnswer: ['нет ответа от расширения', 'no answer from the extension'],
    pickOnPage: ['Кликните по видео для субтитров · Esc — отмена', 'Click a video for subtitles · Esc to cancel'],
    connecting: ['Связываюсь с сервером…', 'Contacting the server…'],
    stoppedPct: ['Распознавание остановлено ({pct}%)', 'Recognition stopped ({pct}%)'],
    downloadingAudio: ['Скачиваю аудио…', 'Downloading audio…'],
    pausedAllPct: ['Распознавание на паузе ({pct}%) — продолжить в окне расширения',
      'Recognition paused ({pct}%): resume it in the extension window'],
    waitingOther: ['Жду, пока распознается другое видео…', 'Waiting for another video to finish…'],
    pausedLaterPct: ['На паузе ({pct}%): распознаётся видео, выбранное позже',
      'Paused ({pct}%): a video picked later is being recognized'],
    recognizingPct: ['Распознаю… {pct}%', 'Recognizing… {pct}%'],
    serverOffline: ['Сервер субтитров не запущен — запустите программу Srpski titlovi',
      'The subtitle server is not running: start the Srpski titlovi app'],
    retrying: [' · пробую снова…', ' · retrying…'],
  };

  const i = LANG === 'ru' ? 0 : 1;
  globalThis.UI_LANG = LANG;
  globalThis.I18N_STRINGS = S;  // страница программы переключает язык сама
  globalThis.KEYS = { mod: IS_MAC ? '⌥ Option' : 'Alt', reload: IS_MAC ? '⌘R' : 'F5' };
  globalThis.T = (key, vars = {}) => {
    const s = S[key]?.[i] ?? key;
    return s.replace(/\{(\w+)\}/g, (m, k) => (k in vars ? vars[k] : m));
  };
  // popup: <el data-i18n="key"> -> текст. Только на страницах расширения: на чужих сайтах
  // свои data-i18n и lang трогать нельзя
  if (globalThis.document && location.protocol === 'chrome-extension:') {
    const apply = () => {
      document.documentElement.lang = LANG;
      for (const el of document.querySelectorAll('[data-i18n]')) el.textContent = T(el.dataset.i18n);
    };
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', apply);
    else apply();
  }
})();
