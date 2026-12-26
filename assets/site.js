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
