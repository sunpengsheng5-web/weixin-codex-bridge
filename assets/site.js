// Stay usable with scripts disabled. Native links expose every section and ZIP.
(() => {
  'use strict';
  const $ = selector => document.querySelector(selector);
  const all = selector => Array.from(document.querySelectorAll(selector));
  const en = document.documentElement.lang === 'en';
  const tr = (zh, english) => en ? english : zh;
  const examples = all('[data-example]');
  const tracks = all('[data-track]');
  const language = $('[data-language]');
  const languageUrl = language.href;
  const resetChecks = new Map();

  function select(links, key) {
    for (const link of links) {
      const selected = link.hash === '#' + key;
      document.getElementById(link.hash.slice(1)).hidden = !selected;
      if (selected) link.setAttribute('aria-current', 'true');
      else link.removeAttribute('aria-current');
    }
  }

  function sync() {
    const hash = location.hash;
    const example = examples.find(a => a.hash === hash);
    const track = tracks.find(a => a.hash === hash);
    select(examples, example?.dataset.example || 'session');
    select(tracks, track?.dataset.track || 'stable');
    for (const [panel, reset] of resetChecks) {
      if (panel.hidden) reset();
    }
    language.href = languageUrl + (example || track || hash === '#workbench' ? hash : '');
  }

  // Do not jump down past the package switcher when selecting another build.
  for (const link of [...tracks, ...examples]) {
    link.addEventListener('click', event => {
      if (event.metaKey || event.altKey || event.shiftKey || event.ctrlKey || event.button !== 0) return;
      event.preventDefault();
      history.replaceState(null, '', link.hash);
      sync();
    });
  }
  sync();
  window.addEventListener('hashchange', sync);

  // Never submit a file, filename or checksum. Limit allocations to known build sizes.
  const packages = all('.package');
  function verified(panel) {
    const result = panel.querySelector('.verification');
    result.dataset.state = 'ok';
    result.textContent = '✓ ' + panel.dataset.version + tr(' 校验通过。文件与发布的 ZIP 一致。',
      ' verified. The file matches the published ZIP.');
  }

  // Carry only the verified release across the user's explicit choice, never the File.
  function switchButton(match) {
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'switch-verified';
    button.textContent = tr('查看 ', 'View ') + match.dataset.version;
    button.addEventListener('click', () => {
      const track = tracks.find(link => link.hash === '#' + match.id);
      track.click();
      verified(match);
      track.focus();
    });
    return button;
  }

  for (const panel of packages) {
    const choose = panel.querySelector('.verify');
    const input = panel.querySelector('input[type=file]');
    const result = panel.querySelector('.verification');
    let generation = 0;
    function show(state, message) {
      result.dataset.state = state;
      result.textContent = message;
    }
    resetChecks.set(panel, () => {
      ++generation;
      show('', '');
      panel.classList.remove('dragging');
    });
    async function verify(files) {
      if (panel.hidden) return;
      const run = ++generation;
      if (files.length !== 1) {
        show('error', tr('请一次选择一个 ZIP。', 'Select one ZIP at a time.'));
        return;
      }
      const file = files[0];
      const possible = packages.filter(p => Number(p.dataset.bytes) === file.size);
      if (!possible.length) {
        show('error', tr('文件大小与两个版本都不符。请检查下载是否完整，暂勿运行。',
          'File size differs from both builds. Check the download before running it.'));
        return;
      }
      show('pending', tr('正在本机核对 SHA-256…', 'Checking SHA-256 on this device…'));
      try {
        const hash = await window.crypto.subtle.digest('SHA-256', await file.arrayBuffer());
        if (run !== generation) return;
        const hex = Array.from(new Uint8Array(hash), b => b.toString(16).padStart(2, '0')).join('');
        const match = possible.find(p => p.querySelector('.digest').textContent.trim() === hex);
        if (match === panel) {
          verified(panel);
        } else if (match) {
          show('error', tr('所选文件与当前版本不符，已匹配另一版本。', 'This ZIP matches a different build. '));
          result.append(switchButton(match));
        } else {
          show('error', tr('SHA-256 不匹配。请勿运行，重新从发布页下载。',
            'SHA-256 mismatch. Do not run this file. Download it again from Releases.'));
        }
      } catch {
        if (run === generation) show('error', tr('浏览器无法完成校验，请按下方说明用 PowerShell 核对。',
          'Verification failed. Follow the PowerShell instructions below.'));
      }
    }
    choose.hidden = false;
    choose.addEventListener('click', () => {
      ++generation;
      show('', tr('文件只在本机校验，不上传。', 'Checked on your device. No upload.'));
      input.click();
    });
    input.addEventListener('change', () => {
      verify(Array.from(input.files));
      input.value = '';
    });
    panel.addEventListener('dragover', event => {
      if (!event.dataTransfer.types.includes('Files')) return;
      event.preventDefault();
      panel.classList.add('dragging');
    });
    panel.addEventListener('dragleave', event => {
      if (!panel.contains(event.relatedTarget)) panel.classList.remove('dragging');
    });
    panel.addEventListener('drop', event => {
      event.preventDefault();
      panel.classList.remove('dragging');
      verify(Array.from(event.dataTransfer.files));
    });
  }

  const manual = $('#manual');
  const notice = $('#notice');
  let timer;
  for (const copy of all('[data-copy]')) {
    copy.hidden = false;
    copy.addEventListener('click', async () => {
      const text = copy.dataset.copy;
      try {
        await navigator.clipboard.writeText(text);
        notice.textContent = /^[0-9a-f]{64}$/.test(text)
          ? tr('校验值已复制', 'Checksum copied')
          : tr('已复制，粘贴给电脑上的智能体即可', 'Copied. Paste into your local agent.');
        clearTimeout(timer);
        timer = setTimeout(() => { notice.textContent = ''; }, 3300);
      } catch {
        const field = manual.querySelector('textarea');
        field.value = text;
        if (typeof manual.showModal !== 'function') {
          window.prompt(tr('复制以下内容', 'Copy this text'), text);
          return;
        }
        manual.showModal();
        field.focus();
        field.select();
      }
    });
  }

  const viewer = $('#viewer');
  if (!viewer || typeof viewer.showModal !== 'function') return;
  const media = $('#media');
  const caption = $('#caption');
  for (const link of all('[data-zoom], [data-film]')) {
    link.addEventListener('click', event => {
      if (event.metaKey || event.altKey || event.shiftKey || event.ctrlKey || event.button !== 0) return;
      event.preventDefault();
      const film = link.hasAttribute('data-film');
      const item = document.createElement(film ? 'video' : 'img');
      if (film) {
        item.src = link.href;
        item.controls = true;
        item.playsInline = true;
        item.muted = true;
        caption.textContent = link.dataset.film === 'desktop'
          ? tr('Windows 工作台实录 · 演示数据，未连接真实账号', 'Windows app recording with sample data and no live accounts.')
          : tr('离线演示 · 模拟微信与智能体，实际执行了 30 项本地测试。', 'Offline demo with simulated messaging and agent. The 30 local tests actually ran.');
      } else {
        const image = link.querySelector('img');
        item.alt = image.alt;
        item.src = image.currentSrc || image.src;
        caption.textContent = link.nextElementSibling.textContent;
      }
      media.replaceChildren(item);
      viewer.showModal();
      if (film) item.play().catch(() => {});
    });
  }
  function openLinkedDemo() {
    const film = all('[data-film]').find(link => '#' + link.id === location.hash);
    if (film && !viewer.open) film.click();
  }
  window.addEventListener('hashchange', openLinkedDemo);
  openLinkedDemo();
  viewer.addEventListener('close', () => {
    if (location.hash === '#progress' || location.hash === '#desktop') {
      history.replaceState(null, '', location.pathname + location.search);
    }
    media.querySelector('video')?.pause();
    media.replaceChildren();
  });
  viewer.addEventListener('click', e => {
    if (e.target === viewer) viewer.close();
  });
})();
