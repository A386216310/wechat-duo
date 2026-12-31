/* 微双开 · 界面逻辑（无框架、无外部依赖） */
(() => {
  'use strict';

  const $ = (id) => document.getElementById(id);
  const app = $('app');

  const els = {
    statusPill: $('statusPill'),
    statusText: $('statusText'),
    minBtn: $('minBtn'),
    closeBtn: $('closeBtn'),
    cardMain: $('cardMain'),
    cardSecond: $('cardSecond'),
    mainStateText: $('mainStateText'),
    secondStateText: $('secondStateText'),
    track1: $('track1'),
    track2: $('track2'),
    console: $('console'),
    countNow: $('countNow'),
    consoleKicker: $('consoleKicker'),
    consoleTitle: $('consoleTitle'),
    consoleDesc: $('consoleDesc'),
    errorBanner: $('errorBanner'),
    errorText: $('errorText'),
    ctaBtn: $('ctaBtn'),
    ctaLabel: $('ctaLabel'),
    helperText: $('helperText'),
    wechatName: $('wechatName'),
    wechatVersion: $('wechatVersion'),
    wechatPath: $('wechatPath'),
    pathBtn: $('pathBtn'),
    settingsBtn: $('settingsBtn'),
    settingsScrim: $('settingsScrim'),
    settingsDrawer: $('settingsDrawer'),
    settingsClose: $('settingsClose'),
    settingsNote: $('settingsNote'),
    settingsNoteText: $('settingsNoteText'),
    settingsVersion: $('settingsVersion'),
    openDataBtn: $('openDataBtn'),
    resetSettingsBtn: $('resetSettingsBtn'),
    switches: Array.from(document.querySelectorAll('.switch[data-setting]')),
    contactBtns: Array.from(document.querySelectorAll('[data-contact]')),
    contactLayer: $('contactLayer'),
    contactScrim: $('contactScrim'),
    contactDialog: $('contactDialog'),
    contactClose: $('contactClose'),
    contactNum: $('contactNum'),
    contactCopyBtn: $('contactCopyBtn'),
    contactCopyText: $('contactCopyText'),
    contactHint: $('contactHint'),
  };

  const CONTACT_HINT = {
    idle: '点「复制」，到 QQ 里粘贴就能找到我。',
    copied: '已复制，打开 QQ 粘贴就能加我。',
    failed: '没能自动复制，请直接选中号码手动复制。',
  };

  const COPY = {
    no_install: {
      kicker: '需要一点帮助',
      title: '还没有找到微信',
      desc: '请选择微信主程序的位置，\n或先安装 Windows 版微信。',
      button: '选择微信位置',
      helper: '支持微信 4.x 的 Weixin.exe 与 3.x 的 WeChat.exe。',
    },
    zero: {
      kicker: '从主号开始',
      title: '先打开第一个微信',
      desc: '微信还没启动。点一下，先把主号打开，再继续双开。',
      button: '打开微信',
      helper: '主号打开后，再点一下就能双开。',
    },
    one: {
      kicker: '只差一个',
      title: '主号已就位，再开一个',
      desc: '第二个微信会独立运行，不影响主号，\n也不用退出当前登录。',
      button: '打开第二个微信',
      helper: '登录窗口会自动弹出，用另一个账号扫码登录即可。',
    },
    complete: {
      kicker: '刚刚好',
      title: '两个微信，都已就位',
      desc: '两个微信各自独立运行，可以分别登录不同账号。',
      button: '双开已就绪',
      helper: '关闭任意一个微信后，这里会自动恢复可开启状态。',
    },
  };

  const BUSY_COPY = {
    1: {
      kicker: '正在打开',
      title: '正在打开微信…',
      desc: '第一次启动可能需要几秒钟，请稍候。',
      helper: '启动完成后，这里会自动进入下一步。',
      label: '正在打开微信…',
      pill: '正在打开微信…',
    },
    2: {
      kicker: '正在唤起',
      title: '正在唤起第二个微信…',
      desc: '微信登录窗口马上就会出现，稍等几秒。',
      helper: '新实例正在以独立身份启动，不会影响主号。',
      label: '正在唤起微信…',
      pill: '正在唤起微信…',
    },
  };

  const OPTION_DEFAULTS = {
    autostart: false,
    remember_position: true,
    auto_launch: false,
    sound_on: true,
    close_to_tray: true,
  };

  let api = null;
  let state = null;
  let options = { ...OPTION_DEFAULTS };
  let booted = false;
  let busy = false;
  let busySlot = 0;
  let choosing = false;
  let error = null;
  let lastKey = '';
  let pollTimer = null;
  let eventsBound = false;
  let settingsOpen = false;
  let pendingSettings = new Set();
  let resetting = false;
  let noteTimer = null;
  let lastFocusBeforeDrawer = null;
  let autoLaunchArmed = false;
  let previewMode = false;
  let wantPanel = false;
  let panelTimer = null;
  let contactOpen = false;
  let contactReturnFocus = null;
  let copyTimer = null;
  let wantContact = false;

  const keyOf = (st) => {
    if (!st) return '';
    const inst = st.install || {};
    return [st.phase, st.count, inst.found ? 1 : 0, inst.path || '', inst.version || ''].join('|');
  };

  function setPill(text, tone) {
    els.statusText.textContent = text;
    els.statusPill.dataset.tone = tone;
  }

  function showError(err) {
    error = err || null;
    app.classList.toggle('has-error', !!error);
    if (error) els.errorText.textContent = error.message || '出现了一点问题，请重试。';
  }

  /* ------------------------------------------------------------------------
     设置面板
     ------------------------------------------------------------------------ */
  function applyOptions(next) {
    if (!next || typeof next !== 'object') return;
    const merged = {};
    Object.keys(OPTION_DEFAULTS).forEach((k) => {
      merged[k] = typeof next[k] === 'boolean' ? next[k] : options[k];
    });
    options = merged;
    renderOptions();
  }

  function renderOptions() {
    els.switches.forEach((sw) => {
      const key = sw.dataset.setting;
      sw.setAttribute('aria-checked', options[key] ? 'true' : 'false');
      sw.disabled = pendingSettings.has(key) || resetting;
    });
    els.openDataBtn.disabled = resetting;
  }

  function showNote(text, tone, autoClearMs) {
    clearTimeout(noteTimer);
    noteTimer = null;
    els.settingsNoteText.textContent = text || '';
    els.settingsNote.dataset.tone = tone || 'ok';
    els.settingsNote.classList.toggle('is-visible', !!text);
    if (text && autoClearMs) {
      noteTimer = setTimeout(() => {
        els.settingsNote.classList.remove('is-visible');
        noteTimer = null;
      }, autoClearMs);
    }
  }

  function clearNote() {
    clearTimeout(noteTimer);
    noteTimer = null;
    els.settingsNote.classList.remove('is-visible');
    els.settingsNoteText.textContent = '';
  }

  function openSettings() {
    if (!booted || settingsOpen) return;
    settingsOpen = true;
    const active = document.activeElement;
    const usable = active && active !== document.body && active !== document.documentElement
      && !els.settingsDrawer.contains(active) && typeof active.focus === 'function';
    lastFocusBeforeDrawer = usable ? active : els.settingsBtn;
    clearNote();
    app.classList.add('settings-open');
    els.settingsDrawer.setAttribute('aria-hidden', 'false');
    els.settingsBtn.setAttribute('aria-expanded', 'true');
    // 立即聚焦一次（不依赖定时器，窗口未激活时也不会丢），稍后再补一次兜底
    els.settingsDrawer.focus({ preventScroll: true });
    setTimeout(() => {
      if (!settingsOpen) return;
      const active = document.activeElement;
      if (active === els.settingsDrawer || els.settingsDrawer.contains(active)) return;
      els.settingsDrawer.focus({ preventScroll: true });
    }, 60);
  }

  function closeSettings(restoreFocus = true) {
    if (!settingsOpen) return;
    settingsOpen = false;
    clearNote();
    app.classList.remove('settings-open');
    els.settingsDrawer.setAttribute('aria-hidden', 'true');
    els.settingsBtn.setAttribute('aria-expanded', 'false');
    if (restoreFocus) {
      let target = lastFocusBeforeDrawer && document.contains(lastFocusBeforeDrawer) ? lastFocusBeforeDrawer : null;
      if (!target || target === document.body || target === document.documentElement) target = els.settingsBtn;
      if (typeof target.focus === 'function') target.focus({ preventScroll: true });
    }
    lastFocusBeforeDrawer = null;
  }

  async function toggleSetting(key) {
    if (pendingSettings.has(key) || resetting || !api) return;
    const next = !options[key];
    pendingSettings.add(key);
    renderOptions();
    let res;
    try {
      res = await api.setSetting(key, next);
    } catch (err) {
      res = { ok: false, message: '与后台通信失败，设置没有保存。' };
    }
    pendingSettings.delete(key);
    if (res && res.options) applyOptions(res.options);
    renderOptions();
    if (res && res.ok) {
      if (els.settingsNote.dataset.tone === 'error') clearNote();
      return;
    }
    showNote((res && res.message) || '设置没有保存成功，请重试。', 'error', 0);
  }

  async function resetSettings() {
    if (resetting || pendingSettings.size || !api) return;
    resetting = true;
    renderOptions();
    let res;
    try {
      res = await api.resetSettings();
    } catch (err) {
      res = { ok: false, message: '与后台通信失败，设置没有保存。' };
    }
    resetting = false;
    if (res && res.options) applyOptions(res.options);
    renderOptions();
    if (res && res.ok) {
      showNote('已恢复默认设置', 'ok', 2400);
      return;
    }
    showNote((res && res.message) || '恢复默认失败，请重试。', 'error', 0);
  }

  async function openDataDir() {
    if (!api || resetting) return;
    let res;
    try {
      res = await api.openDataDir();
    } catch (err) {
      res = { ok: false };
    }
    if (res && res.ok) {
      showNote('已打开数据目录', 'ok', 2400);
      return;
    }
    showNote((res && res.message) || '无法打开数据目录，请稍后重试。', 'error', 0);
  }

  function trapFocus(e) {
    const focusables = Array.from(els.settingsDrawer.querySelectorAll('button:not([disabled])'));
    if (!focusables.length) return;
    const first = focusables[0];
    const last = focusables[focusables.length - 1];
    const active = document.activeElement;
    if (e.shiftKey && (active === first || active === els.settingsDrawer || !els.settingsDrawer.contains(active))) {
      e.preventDefault();
      last.focus();
    } else if (!e.shiftKey && (active === last || !els.settingsDrawer.contains(active))) {
      e.preventDefault();
      first.focus();
    }
  }

  /* ------------------------------------------------------------------------
     联系作者：QQ 号一键复制 + 微信二维码
     ------------------------------------------------------------------------ */
  function resetCopyState() {
    clearTimeout(copyTimer);
    copyTimer = null;
    els.contactCopyBtn.classList.remove('is-copied');
    els.contactCopyText.textContent = '复制';
    els.contactHint.dataset.tone = '';
    els.contactHint.textContent = CONTACT_HINT.idle;
  }

  function openContact() {
    if (contactOpen) return;
    contactOpen = true;
    const active = document.activeElement;
    const usable = active && active !== document.body && active !== document.documentElement && typeof active.focus === 'function';
    contactReturnFocus = usable ? active : null;
    resetCopyState();
    app.classList.add('contact-open');
    els.contactLayer.setAttribute('aria-hidden', 'false');
    els.contactBtns.forEach((btn) => btn.setAttribute('aria-expanded', 'true'));
    els.contactDialog.focus({ preventScroll: true });
  }

  function closeContact(restoreFocus = true) {
    if (!contactOpen) return;
    contactOpen = false;
    resetCopyState();
    app.classList.remove('contact-open');
    els.contactLayer.setAttribute('aria-hidden', 'true');
    els.contactBtns.forEach((btn) => btn.setAttribute('aria-expanded', 'false'));
    if (restoreFocus) {
      let target = contactReturnFocus && document.contains(contactReturnFocus) ? contactReturnFocus : null;
      if (target && (target === document.body || target === document.documentElement)) target = null;
      if (target && typeof target.focus === 'function') target.focus({ preventScroll: true });
    }
    contactReturnFocus = null;
  }

  function legacyCopy(text) {
    const ta = document.createElement('textarea');
    ta.value = text;
    ta.setAttribute('readonly', '');
    ta.style.cssText = 'position:fixed;left:-9999px;top:0;opacity:0;';
    document.body.appendChild(ta);
    ta.select();
    let ok = false;
    try {
      ok = document.execCommand('copy');
    } catch (err) {
      ok = false;
    }
    document.body.removeChild(ta);
    return ok;
  }

  async function copyContactQQ() {
    if (!contactOpen) return;
    const text = (els.contactNum.textContent || '').trim();
    if (!text) return;
    let ok = false;
    try {
      if (navigator.clipboard && navigator.clipboard.writeText) {
        await navigator.clipboard.writeText(text);
        ok = true;
      }
    } catch (err) {
      ok = false;
    }
    if (!ok) ok = legacyCopy(text);
    clearTimeout(copyTimer);
    copyTimer = null;
    if (ok) {
      els.contactCopyBtn.classList.add('is-copied');
      els.contactCopyText.textContent = '已复制';
      els.contactHint.dataset.tone = 'ok';
      els.contactHint.textContent = CONTACT_HINT.copied;
      copyTimer = setTimeout(() => {
        els.contactCopyBtn.classList.remove('is-copied');
        els.contactCopyText.textContent = '复制';
        els.contactHint.dataset.tone = '';
        els.contactHint.textContent = CONTACT_HINT.idle;
        copyTimer = null;
      }, 2400);
      return;
    }
    els.contactHint.dataset.tone = 'error';
    els.contactHint.textContent = CONTACT_HINT.failed;
    copyTimer = setTimeout(() => {
      els.contactHint.dataset.tone = '';
      els.contactHint.textContent = CONTACT_HINT.idle;
      copyTimer = null;
    }, 3200);
  }

  function trapContactFocus(e) {
    const focusables = Array.from(els.contactDialog.querySelectorAll('button:not([disabled])'));
    if (!focusables.length) return;
    const first = focusables[0];
    const last = focusables[focusables.length - 1];
    const active = document.activeElement;
    if (active === els.contactDialog || !els.contactDialog.contains(active)) {
      e.preventDefault();
      (e.shiftKey ? last : first).focus();
      return;
    }
    if (e.shiftKey && active === first) {
      e.preventDefault();
      last.focus();
    } else if (!e.shiftKey && active === last) {
      e.preventDefault();
      first.focus();
    }
  }

  /* 打开即双开：每次启动本工具后只自动触发一次；只在检测到恰好 1 个微信时补到 2 个 */
  function maybeAutoLaunch() {
    if (autoLaunchArmed || previewMode || !booted || settingsOpen) return;
    if (!options.auto_launch || !state) return;
    if (!state.install || !state.install.found) return;
    if (Number(state.count) !== 1 || !state.can_launch) return;
    autoLaunchArmed = true;
    setTimeout(() => {
      if (busy || choosing || settingsOpen || !state) return;
      if (Number(state.count) === 1 && state.can_launch) runLaunch();
    }, 600);
  }

  function copyFor(st) {
    const count = Math.max(0, Number(st.count) || 0);
    if (st.phase === 'complete' && count > 2) {
      return {
        kicker: '已经足够',
        title: '已经超过两个了',
        desc: `当前检测到 ${count} 个微信正在运行，不需要再开启新实例。`,
        button: '无需再开启',
        helper: '关闭多余的微信后，这里会自动恢复可开启状态。',
      };
    }
    return COPY[st.phase] || COPY.zero;
  }

  /* 完整状态渲染（空闲态；启动中的瞬时态由 enterBusy 接管） */
  function render(st) {
    if (!st) return;
    state = st;
    const install = st.install || {};
    const found = !!install.found;
    const count = found ? Math.max(0, Number(st.count) || 0) : 0;
    const phase = found ? (st.phase || 'zero') : 'no_install';
    const copy = copyFor({ ...st, phase, count });

    app.dataset.phase = phase;
    app.dataset.busy = '0';

    /* 顶栏状态 */
    if (phase === 'no_install') setPill('未检测到微信', 'bad');
    else if (phase === 'zero') setPill('未检测到运行中的微信', 'idle');
    else if (phase === 'one') setPill('正在运行 1 个微信', 'ok');
    else setPill(count === 2 ? '已运行 2 个微信 · 双开就绪' : `已运行 ${count} 个微信`, 'ok');

    /* 实例卡片 */
    const mainOn = count >= 1;
    const secondOn = count >= 2;
    els.cardMain.className = `instance-card card-main ${mainOn ? 'is-on' : 'is-off'}`;
    els.cardSecond.className = `instance-card card-second ${secondOn ? 'is-on' : 'is-off'}`;
    els.mainStateText.textContent = mainOn ? '运行中' : '未启动';
    els.secondStateText.textContent = secondOn ? '运行中' : '等待中';

    /* 控制台轨道 */
    els.track1.className = `track-item ${mainOn ? 'is-on' : 'is-off'}`;
    els.track2.className = `track-item ${secondOn ? 'is-on' : 'is-off'}`;
    els.countNow.textContent = String(count);

    /* 控制台文案 */
    els.console.dataset.found = found ? 'true' : 'false';
    els.consoleKicker.textContent = error && error.kind === 'launch' && st.can_launch ? '启动没有完成' : copy.kicker;
    els.consoleTitle.textContent = copy.title;
    els.consoleDesc.textContent = copy.desc;
    els.helperText.textContent = copy.helper;

    /* 主按钮 */
    let mode;
    let label;
    if (phase === 'no_install') {
      mode = 'pick';
      label = error && error.kind === 'path' ? '重新选择' : copy.button;
    } else if (st.can_launch) {
      mode = 'launch';
      label = error && error.kind === 'launch' ? '再试一次' : copy.button;
    } else {
      mode = 'complete';
      label = copy.button;
    }
    els.ctaBtn.dataset.mode = mode;
    els.ctaBtn.disabled = mode === 'complete';
    els.ctaBtn.removeAttribute('aria-busy');
    els.ctaLabel.textContent = label;

    /* 微信信息 */
    els.wechatName.textContent = found ? '微信桌面版' : '微信主程序';
    const version = install.version ? `v${install.version}` : '';
    els.wechatVersion.textContent = version;
    els.wechatVersion.hidden = !version;
    const pathText = found ? install.path : '尚未定位，点「选择」手动指定';
    els.wechatPath.textContent = pathText;
    els.wechatPath.title = pathText;
    els.pathBtn.textContent = found ? '更换' : '选择';

    showError(error);
  }

  /* 启动中瞬时态 */
  function enterBusy(slot) {
    busy = true;
    busySlot = slot;
    error = null;
    showError(null);
    app.dataset.busy = '1';
    app.classList.remove('has-error');

    const b = BUSY_COPY[slot];
    setPill(b.pill, 'idle');

    if (slot === 1) {
      els.cardMain.className = 'instance-card card-main is-busy';
      els.secondStateText.textContent = '等待中';
      els.mainStateText.textContent = '启动中';
      els.track1.className = 'track-item is-busy';
    } else {
      els.cardSecond.className = 'instance-card card-second is-busy';
      els.secondStateText.textContent = '启动中';
      els.track2.className = 'track-item is-busy';
    }

    els.consoleKicker.textContent = b.kicker;
    els.consoleTitle.textContent = b.title;
    els.consoleDesc.textContent = b.desc;
    els.helperText.textContent = b.helper;

    els.ctaBtn.dataset.mode = 'busy';
    els.ctaBtn.disabled = false;
    els.ctaBtn.setAttribute('aria-busy', 'true');
    els.ctaLabel.textContent = b.label;
  }

  async function runLaunch() {
    if (busy || choosing || !state) return;
    const found = !!(state.install && state.install.found);
    if (!found) {
      choosePath();
      return;
    }
    if (!state.can_launch) return;

    const slot = (Number(state.count) || 0) === 0 ? 1 : 2;
    enterBusy(slot);

    let res;
    try {
      res = await api.launch();
    } catch (err) {
      res = { ok: false, code: 'ipc', message: '与后台通信失败，请关闭工具后重新打开。' };
    }
    if (res && res.state) state = res.state;
    busy = false;
    app.dataset.busy = '0';
    lastKey = keyOf(state);

    if (res && res.ok) {
      showError(null);
      render(state);
      return;
    }

    const failedState = state || {};
    const kind = res && (res.code === 'not_found') ? 'path' : 'launch';
    showError({ kind, message: (res && res.message) || '启动没有完成，请稍后重试。' });
    render(failedState);
  }

  async function choosePath() {
    if (busy || choosing) return;
    choosing = true;
    let res;
    try {
      res = await api.choose();
    } catch (err) {
      res = { ok: false, code: 'ipc', message: '无法打开文件选择窗口，请重试。' };
    }
    choosing = false;

    if (res && res.state) state = res.state;
    if (res && res.code === 'cancelled') {
      render(state);
      return;
    }
    if (res && res.ok) {
      showError(null);
      lastKey = keyOf(state);
      render(state);
      maybeAutoLaunch();
      return;
    }
    showError({ kind: 'path', message: (res && res.message) || '请选择微信主程序 Weixin.exe 或 WeChat.exe。' });
    render(state);
  }

  async function poll() {
    if (!booted || busy || choosing || !api) return;
    try {
      const st = await api.getState();
      if (!st || busy || choosing) return;
      const key = keyOf(st);
      if (key !== lastKey) {
        state = st;
        lastKey = key;
        showError(null);
        render(st);
        maybeAutoLaunch();
      }
    } catch (err) {
      /* 轮询失败保持当前画面，下一次继续 */
    }
  }

  async function boot(attempt = 0) {
    try {
      const st = await api.getState();
      if (!st || !st.phase) throw new Error('empty state');
      state = st;
      lastKey = keyOf(st);
      error = null;
      if (st.options) applyOptions(st.options);
      if (st.app && st.app.version) els.settingsVersion.textContent = `微双开 v${st.app.version}`;
      render(st);
      requestAnimationFrame(() => requestAnimationFrame(() => {
        app.classList.add('is-ready');
        maybeAutoLaunch();
        if (wantPanel) {
          clearTimeout(panelTimer);
          panelTimer = setTimeout(openSettings, 40);
        }
        if (wantContact) {
          setTimeout(openContact, wantPanel ? 500 : 60);
        }
      }));
    } catch (err) {
      if (attempt < 10) {
        setTimeout(() => boot(attempt + 1), 160);
      } else {
        setPill('初始化失败', 'bad');
        app.classList.add('is-ready');
      }
    }
  }

  function bindEvents() {
    if (eventsBound) return;
    eventsBound = true;

    els.ctaBtn.addEventListener('click', () => {
      if (busy || choosing || !state) return;
      if (!state.install || !state.install.found) {
        choosePath();
      } else if (state.can_launch) {
        runLaunch();
      }
    });

    els.pathBtn.addEventListener('click', () => {
      if (busy || choosing) return;
      choosePath();
    });

    els.minBtn.addEventListener('click', () => {
      try { if (api && api.minimize) api.minimize(); } catch (err) { /* ignore */ }
    });

    els.closeBtn.addEventListener('click', () => {
      try { if (api && api.close) api.close(); } catch (err) { /* ignore */ }
    });

    els.settingsBtn.addEventListener('click', () => {
      if (settingsOpen) closeSettings();
      else openSettings();
    });
    els.settingsClose.addEventListener('click', () => closeSettings());
    els.settingsScrim.addEventListener('click', () => closeSettings());
    els.switches.forEach((sw) => {
      sw.addEventListener('click', () => toggleSetting(sw.dataset.setting));
    });
    els.openDataBtn.addEventListener('click', openDataDir);
    els.resetSettingsBtn.addEventListener('click', resetSettings);
    els.contactBtns.forEach((btn) => btn.addEventListener('click', openContact));
    els.contactClose.addEventListener('click', () => closeContact());
    els.contactScrim.addEventListener('click', () => closeContact());
    els.contactCopyBtn.addEventListener('click', copyContactQQ);

    document.addEventListener('contextmenu', (e) => e.preventDefault());
    document.addEventListener('dragstart', (e) => e.preventDefault());
    document.addEventListener('keydown', (e) => {
      const k = e.key;
      if (contactOpen) {
        if (k === 'Escape') {
          e.preventDefault();
          closeContact();
          return;
        }
        if (k === 'Tab') {
          trapContactFocus(e);
          return;
        }
        return;
      }
      if (settingsOpen) {
        if (k === 'Escape') {
          e.preventDefault();
          closeSettings();
          return;
        }
        if (k === 'Tab') {
          trapFocus(e);
          return;
        }
        return;
      }
      if (k === 'F5' || k === 'F7' || k === 'F12' || ((e.ctrlKey || e.metaKey) && ['r', 'R', 'p', 'P', 's', 'S', 'u', 'U'].includes(k))) {
        e.preventDefault();
      }
    });
  }

  function setApi(impl) {
    api = impl;
    booted = true;
    bindEvents();
    clearInterval(pollTimer);
    pollTimer = setInterval(poll, 1000);
    boot();
  }

  /* ------------------------------------------------------------------------
     正式运行：pywebview 桥
     ------------------------------------------------------------------------ */
  function startReal() {
    if (booted) return;
    const py = window.pywebview && window.pywebview.api;
    if (!py) return;
    setApi({
      getState: () => py.get_state(),
      launch: () => py.launch_next(),
      choose: () => py.choose_exe(),
      minimize: () => py.minimize(),
      close: () => py.close(),
      setSetting: (key, value) => py.set_setting(key, value),
      openDataDir: () => py.open_data_dir(),
      resetSettings: () => py.reset_settings(),
    });
  }

  /* ------------------------------------------------------------------------
     预览模式（浏览器直接打开 index.html?preview=1&state=... 时启用，仅用于视觉验收）
     ------------------------------------------------------------------------ */
  function startPreview() {
    const params = new URLSearchParams(location.search);
    const initial = params.get('state') || 'one';
    const mode = params.get('mode') || '';
    const chooseMode = params.get('choose') || '';
    previewMode = true;
    wantPanel = params.get('panel') === '1';
    wantContact = params.get('contact') === '1';
    if (params.has('still')) app.classList.add('still');

    let count = initial === 'zero' || initial === 'no_install' ? 0 : initial === 'complete' ? 2 : initial === 'three' ? 3 : 1;
    let found = initial !== 'no_install';
    const install = {
      found,
      path: found ? 'D:\\Program Files\\Tencent\\Weixin\\Weixin.exe' : '',
      version: found ? '4.2.2.13' : '',
      kind: 'weixin',
      edition: '微信 4.x 桌面版',
      custom: false,
    };

    const makeState = () => {
      const phase = !found ? 'no_install' : count <= 0 ? 'zero' : count === 1 ? 'one' : 'complete';
      return {
        app: { name: '微双开', version: '1.3.0' },
        install: { ...install },
        count,
        max: 2,
        phase,
        can_launch: found && count < 2,
        options: { ...options },
      };
    };
    const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

    setApi({
      getState: async () => makeState(),
      setSetting: async (key, value) => {
        await sleep(160);
        if (!(key in OPTION_DEFAULTS) || typeof value !== 'boolean') {
          return { ok: false, code: 'invalid', message: '无法识别的设置项。', options: { ...options } };
        }
        options = { ...options, [key]: value };
        return { ok: true, code: 'saved', message: '', options: { ...options } };
      },
      openDataDir: async () => {
        await sleep(160);
        return { ok: true, code: 'opened', message: '' };
      },
      resetSettings: async () => {
        await sleep(160);
        options = { ...OPTION_DEFAULTS };
        return { ok: true, code: 'reset', message: '', options: { ...options } };
      },
      launch: async () => {
        await sleep(mode === 'busy' ? 8000 : 520);
        if (mode === 'error') {
          return {
            ok: false,
            code: 'timeout',
            message: '微信没有在预期时间内弹出窗口。它可能启动较慢，请稍等片刻；若仍未出现，再点一次重试。',
            state: makeState(),
          };
        }
        if (count < 2) count += 1;
        return { ok: true, code: 'launched', state: makeState() };
      },
      choose: async () => {
        await sleep(160);
        if (chooseMode === 'cancel') return { ok: false, code: 'cancelled', state: makeState() };
        if (chooseMode === 'invalid') {
          return {
            ok: false,
            code: 'invalid',
            message: '请选择微信主程序：Weixin.exe（4.x）或 WeChat.exe（3.x）。',
            state: makeState(),
          };
        }
        found = true;
        install.found = true;
        install.path = 'D:\\Program Files\\Tencent\\Weixin\\Weixin.exe';
        install.version = '4.2.2.13';
        return { ok: true, code: 'saved', state: makeState() };
      },
      minimize: async () => {},
      close: async () => {},
    });

    if (mode === 'busy' || mode === 'error' || mode === 'success') {
      setTimeout(() => {
        if (state && state.can_launch) runLaunch();
        else if (state && !install.found) choosePath();
      }, 1080);
    }
  }

  /* ------------------------------------------------------------------------
     启动入口
     ------------------------------------------------------------------------ */
  if (new URLSearchParams(location.search).has('preview')) {
    startPreview();
  } else if (window.pywebview && window.pywebview.api) {
    startReal();
  } else {
    window.addEventListener('pywebviewready', startReal, { once: true });
    const bridgeTimer = setInterval(() => {
      if (booted) {
        clearInterval(bridgeTimer);
        return;
      }
      if (window.pywebview && window.pywebview.api) {
        clearInterval(bridgeTimer);
        startReal();
      }
    }, 180);
    // 首次启动时 WebView2 需要初始化运行环境，给足时间；只有确实长时间没有桥接才提示失败
    setTimeout(() => {
      clearInterval(bridgeTimer);
      if (!booted) {
        setPill('初始化失败', 'bad');
        app.classList.add('is-ready');
      }
    }, 18000);
  }
})();
