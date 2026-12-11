/* 浮生手账 · 无构建本地界面 */
'use strict';

/* =========================================================
   基础
   ========================================================= */
const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

const view = $('#view');
const modalRoot = $('#modalRoot');
const toasts = $('#toasts');

const state = {
  route: 'today',
  today: new Date(),
  heatYear: new Date().getFullYear(),
  journalMonth: '',
  journalLimit: 18,
  reportKind: 'monthly',
  insightsDays: 30,
  quoteFilter: 'all',
  settings: null,
  status: null,
  agentSession: (() => { try { return localStorage.getItem('fs-agent-session') || ''; } catch (_) { return ''; } })(),
};

const MOOD_PALETTES = {
  1: { label: '低落', color: '#7d8a93', a: '#9aa7ab', b: '#4a565c', glow: 'rgba(186, 202, 209, 0.38)' },
  2: { label: '疲惫', color: '#94897a', a: '#aa9d8c', b: '#514840', glow: 'rgba(208, 190, 164, 0.36)' },
  3: { label: '平静', color: '#7f977f', a: '#9aab96', b: '#4a5a49', glow: 'rgba(190, 208, 182, 0.34)' },
  4: { label: '松弛', color: '#c08a45', a: '#d5a868', b: '#76542f', glow: 'rgba(232, 202, 143, 0.45)' },
  5: { label: '雀跃', color: '#cf7257', a: '#dd9472', b: '#8a4532', glow: 'rgba(245, 190, 150, 0.5)' },
};

const WEEKDAYS = ['星期日', '星期一', '星期二', '星期三', '星期四', '星期五', '星期六'];
const WEEKDAYS_SHORT = ['一', '二', '三', '四', '五', '六', '日'];

const esc = (value) =>
  String(value ?? '').replace(/[&<>"']/g, (ch) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch]));

const icon = (name) => `<svg aria-hidden="true"><use href="#i-${name}"/></svg>`;
const pad = (n) => String(n).padStart(2, '0');

function parseDate(value) {
  const [y, m, d] = String(value || '').split('-').map(Number);
  return new Date(y, (m || 1) - 1, d || 1);
}
function dateKey(date) {
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
}
function todayKey() {
  return dateKey(new Date());
}
function displayDate(value) {
  const d = parseDate(value);
  return `${d.getFullYear()} 年 ${d.getMonth() + 1} 月 ${d.getDate()} 日`;
}
function weekdayName(value) {
  return WEEKDAYS[parseDate(value).getDay()];
}
function fmtDuration(seconds) {
  const value = Math.max(0, Math.round(Number(seconds) || 0));
  if (value < 60) return `${value} 秒`;
  const minutes = Math.round(value / 60);
  if (minutes < 60) return `${minutes} 分钟`;
  const hours = Math.floor(minutes / 60);
  const rest = minutes % 60;
  return rest ? `${hours} 小时 ${rest} 分` : `${hours} 小时`;
}
function durationParts(seconds) {
  const value = Math.max(0, Math.round(Number(seconds) || 0));
  if (value < 60) return [String(value), '秒'];
  if (value < 3600) return [String(Math.round(value / 60)), '分钟'];
  const hours = value / 3600;
  return [hours >= 10 ? String(Math.round(hours)) : hours.toFixed(1), '小时'];
}
function fmtNumber(value) {
  return Number(value || 0).toLocaleString('zh-CN');
}
function fmtTimeRange(start, end) {
  if (!start && !end) return '—';
  return `${start || '—'} – ${end || '—'}`;
}
function timeAgo(ts) {
  const value = Number(ts || 0);
  if (!value) return '';
  const diff = Math.max(0, Date.now() / 1000 - value);
  if (diff < 60) return '刚刚';
  if (diff < 3600) return `${Math.floor(diff / 60)} 分钟前`;
  if (diff < 86400) return `${Math.floor(diff / 3600)} 小时前`;
  if (diff < 86400 * 30) return `${Math.floor(diff / 86400)} 天前`;
  return new Date(value * 1000).toLocaleDateString('zh-CN');
}
function fmtDateTime(ts) {
  if (!ts) return '—';
  const d = new Date(Number(ts) * 1000);
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
}
function moodPalette(score) {
  const key = Math.max(1, Math.min(5, Number(score) || 3));
  return MOOD_PALETTES[key];
}
function moodInfo(score, label) {
  const key = Math.max(1, Math.min(5, Number(score) || 3));
  const palette = MOOD_PALETTES[key];
  return { ...palette, score: key, label: label || palette.label };
}

const WEATHER_ICONS = {
  clear: '☀️', clearNight: '🌙', partly: '🌤️', cloudy: '☁️', fog: '🌫️',
  drizzle: '🌦️', rain: '🌧️', snow: '🌨️', storm: '⛈️',
};
function weatherIcon(code, isDay = true) {
  const c = Number(code);
  if ([0].includes(c)) return isDay ? WEATHER_ICONS.clear : WEATHER_ICONS.clearNight;
  if ([1, 2].includes(c)) return WEATHER_ICONS.partly;
  if ([3].includes(c)) return WEATHER_ICONS.cloudy;
  if ([45, 48].includes(c)) return WEATHER_ICONS.fog;
  if (c >= 51 && c <= 57) return WEATHER_ICONS.drizzle;
  if ((c >= 61 && c <= 67) || (c >= 80 && c <= 82)) return WEATHER_ICONS.rain;
  if (c >= 71 && c <= 77) return WEATHER_ICONS.snow;
  if ([85, 86].includes(c)) return WEATHER_ICONS.snow;
  if (c >= 95) return WEATHER_ICONS.storm;
  return '🌥️';
}

function api(path, options = {}) {
  const opts = { method: options.method || 'GET', headers: {} };
  if (options.body !== undefined) {
    opts.headers['Content-Type'] = 'application/json';
    opts.body = JSON.stringify(options.body);
  }
  return fetch(path, opts).then(async (res) => {
    let payload = null;
    try { payload = await res.json(); } catch (_) { /* noop */ }
    if (!payload) throw new Error(`服务返回了无法解析的内容（HTTP ${res.status}）`);
    if (!payload.ok) throw new Error(payload.error || `请求失败（HTTP ${res.status}）`);
    return payload.data;
  });
}

/* =========================================================
   Toast / Modal / 任务轮询
   ========================================================= */
function toast(message, type = 'info', duration = 3600) {
  const el = document.createElement('div');
  el.className = `toast ${type}`;
  el.innerHTML = `<span class="t-icon">${type === 'error' ? icon('close') : type === 'ok' ? icon('check') : icon('spark')}</span><span class="t-msg">${esc(message)}</span>`;
  toasts.appendChild(el);
  if (duration > 0) setTimeout(() => { el.style.opacity = '0'; setTimeout(() => el.remove(), 260); }, duration);
  return el;
}
function updateToast(el, message, type) {
  if (!el || !el.isConnected) return;
  const msg = el.querySelector('.t-msg');
  if (msg) msg.textContent = message;
  if (type) el.className = `toast ${type}`;
}
function dismissToast(el) {
  if (!el || !el.isConnected) return;
  el.style.opacity = '0';
  setTimeout(() => el.remove(), 240);
}

let lastFocus = null;
function openModal(content, size = '') {
  if (modalRoot.hidden) lastFocus = document.activeElement;
  modalRoot.hidden = false;
  modalRoot.innerHTML = `
    <div class="modal-backdrop" data-close></div>
    <div class="modal ${size}" role="dialog" aria-modal="true" aria-label="浮生手账详情">
      <button class="modal-close" type="button" data-close aria-label="关闭">${icon('close')}</button>
      ${content}
    </div>`;
  document.body.style.overflow = 'hidden';
  const modal = $('.modal', modalRoot);
  if (modal) {
    const focusable = modal.querySelector('button, a, input, textarea, select');
    if (focusable) focusable.focus({ preventScroll: true });
  }
}
function closeModal() {
  if (modalRoot.hidden) return;
  modalRoot.hidden = true;
  modalRoot.innerHTML = '';
  document.body.style.overflow = '';
  if (lastFocus && lastFocus.focus) lastFocus.focus({ preventScroll: true });
}
document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape' && !modalRoot.hidden) closeModal();
  if ((e.key === 'Enter' || e.key === ' ')) {
    const actionable = e.target.closest?.('[role="button"][data-journal], [role="button"][data-report], [role="button"][data-heat-day], [role="button"][data-copy]');
    if (actionable) {
      e.preventDefault();
      handleGlobalAction({ target: actionable });
      return;
    }
  }
  if (!modalRoot.hidden && e.key === 'Tab') {
    const focusable = [...modalRoot.querySelectorAll('button, a[href], input, textarea, select, [tabindex]:not([tabindex="-1"])')].filter((el) => !el.disabled);
    if (!focusable.length) return;
    const first = focusable[0];
    const last = focusable[focusable.length - 1];
    if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
    else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
  }
});

function pollJob(jobId, handlers = {}) {
  const started = Date.now();
  const tick = async () => {
    try {
      const job = await api(`/api/jobs/${jobId}`);
      if (handlers.onProgress) handlers.onProgress(job);
      if (job.state === 'done') return handlers.onDone && handlers.onDone(job);
      if (job.state === 'error') return handlers.onError && handlers.onError(job);
      if (Date.now() - started > 600000) {
        return handlers.onError && handlers.onError({ error: '任务等了太久，去日志里看看吧。' });
      }
      setTimeout(tick, 1400);
    } catch (err) {
      if (Date.now() - started > 600000) return handlers.onError && handlers.onError({ error: err.message });
      setTimeout(tick, 2200);
    }
  };
  setTimeout(tick, 600);
}

/* =========================================================
   复制 / 图片灯箱 / 阅读器
   ========================================================= */
async function copyText(text) {
  try {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(text);
    } else {
      const area = document.createElement('textarea');
      area.value = text;
      area.style.position = 'fixed';
      area.style.opacity = '0';
      document.body.appendChild(area);
      area.select();
      document.execCommand('copy');
      area.remove();
    }
    toast('已经抄进剪贴板了', 'ok', 2200);
  } catch (_) {
    toast('复制失败，可以手动选中文字', 'error');
  }
}

function openLightbox(src, caption = '') {
  openModal(`<div class="lightbox"><img src="${esc(src)}" alt="${esc(caption || '截图')}"><div class="lb-caption">${esc(caption)}</div></div>`, 'lightbox');
}

async function openAllShots(day) {
  try {
    const data = await api(`/api/gallery?date=${encodeURIComponent(day)}`);
    const items = data.items || [];
    openModal(`<div class="modal-pad">
      <div class="page-head" style="margin-bottom:14px"><div><h2>${esc(displayDate(day))} 的截图</h2><div class="sub">共 ${items.length} 张 · 点任意一张放大</div></div></div>
      <div class="shots-strip" style="flex-wrap:wrap;gap:10px">
        ${items.map((item) => `<button class="shot" type="button" aria-label="查看 ${esc(item.hm)} 的截图" data-lightbox="/api/media/screenshot?id=${item.id}" data-caption="${esc(displayDate(day))} ${esc(item.hm)}"><img src="/api/media/screenshot?id=${item.id}" alt="" loading="lazy" data-img-fallback="remove"><time>${esc(item.hm)}</time></button>`).join('')}
      </div>
    </div>`, 'wide');
  } catch (err) {
    toast(err.message, 'error');
  }
}

function coverBlock(day, cover, score, className = 'hero-cover') {
  const mood = moodPalette(score);
  const d = parseDate(day);
  const image = cover
    ? `<img src="/api/media/cover?date=${encodeURIComponent(day)}" alt="${esc(displayDate(day))}的心情插画" data-img-fallback="remove">`
    : '';
  return `<div class="${className}" style="--cover-a:${mood.a};--cover-b:${mood.b};--cover-glow:${mood.glow}">
    <div class="cover-fallback">
      <div class="cf-top"><span aria-hidden="true">${d.getFullYear()} 年</span><span aria-hidden="true">第 ${String(Math.floor((d - new Date(d.getFullYear(), 0, 0)) / 86400000)).padStart(3, '0')} 天</span></div>
      <div><div class="cf-date">${pad(d.getDate())}</div><div class="cf-month">${d.getMonth() + 1} 月 · ${weekdayName(day).replace('星期', '周')}</div></div>
      <div class="cf-mood">${esc(mood.label)}</div>
    </div>
    ${image}
    ${cover ? '<span class="cover-hint">AI 心情插画</span>' : ''}
  </div>`;
}

function miniCover(day, cover, score) {
  const mood = moodPalette(score);
  const image = cover
    ? `<img src="/api/media/cover?date=${encodeURIComponent(day)}" alt="" loading="lazy" data-img-fallback="remove">`
    : '';
  return `<div class="journal-thumb" style="--cover-a:${mood.a};--cover-b:${mood.b}">
    <div class="mini-cover"><b>${pad(parseDate(day).getDate())}</b><span>${parseDate(day).getMonth() + 1} 月 · ${esc(mood.label)}</span></div>
    ${image}
  </div>`;
}

async function openReader(day) {
  openModal(`<div class="modal-pad"><div class="skeleton sk-line" style="width:40%"></div><div class="skeleton sk-line" style="width:70%;height:30px"></div><div class="skeleton sk-line" style="margin-top:24px"></div><div class="skeleton sk-line"></div><div class="skeleton sk-line" style="width:62%"></div></div>`, 'wide');
  try {
    const data = await api(`/api/journal?date=${encodeURIComponent(day)}`);
    const meta = data.meta || {};
    const mood = moodInfo(meta.mood_score, meta.mood);
    const tags = (meta.tags || []).map((t) => `<span class="tag">${esc(t)}</span>`).join('');
    const cover = meta.cover
      ? `<div class="rh-cover"><img src="/api/media/cover?date=${encodeURIComponent(day)}" alt="" data-img-fallback="remove"></div>`
      : '';
    openModal(`<div class="modal-pad">
      <div class="reader-head">
        ${cover}
        <div class="rh-copy">
          <div class="meta-note">${esc(displayDate(day))} · ${esc(weekdayName(day))}</div>
          <h2>${esc(meta.title || '无题')}</h2>
          <div class="rh-meta">
            <span class="mood-pin"><span class="mood-dot" style="--mood-color:${mood.color}"></span>${esc(mood.label)} · ${meta.mood_score || 3}/5</span>
            ${tags}
            <span class="tag">${meta.status === 'ok' ? '已写好' : esc(meta.status || '')}</span>
          </div>
          <div class="reader-actions">
            <button class="btn small" type="button" data-speak="${esc(day)}">${icon('volume')}朗读</button>
            <button class="btn small ghost" type="button" data-copy-md="${esc(day)}">${icon('copy')}复制原文</button>
            <a class="btn small ghost" href="/api/journal/raw?date=${encodeURIComponent(day)}">${icon('download')}下载 .md</a>
            <button class="btn small quiet" type="button" data-print>打印</button>
          </div>
        </div>
      </div>
      ${(meta.extra || {}).sound ? `<div class="sound-card panel-pad" style="margin:0 0 18px"><div class="serif" style="font-size:17px;margin:5px 0 8px">${esc(meta.extra.sound_title || '今天的背景音')}</div><audio controls preload="none" src="/${esc(meta.extra.sound)}"></audio></div>` : ''}
      <article class="journal-content">${data.html || '<p class="muted">这篇手账还没有内容。</p>'}</article>
      <div class="reader-note">自动生成于 ${fmtDateTime(meta.created_ts)} · ${esc((meta.extra || {}).source === 'llm' ? '大模型叙事' : '离线叙事')}${(meta.extra || {}).cover_provider ? ' · 封面由本机生成' : ''}${(meta.extra || {}).sound_provider ? ' · 旋律由本机合成' : ''}</div>
    </div>`, 'wide');
    const firstCover = $('.journal-content img.journal-image', modalRoot);
    if (firstCover) firstCover.closest('p')?.remove() || firstCover.remove();
    const md = data.markdown || '';
    const copyBtn = $('[data-copy-md]', modalRoot);
    if (copyBtn) copyBtn.dataset.copy = md;
    const printBtn = $('[data-print]', modalRoot);
    if (printBtn) printBtn.addEventListener('click', () => window.print());
  } catch (err) {
    openModal(`<div class="modal-pad"><div class="empty"><div class="glyph">空</div><h3>这一页还没写</h3><p>${esc(err.message)}</p></div></div>`, 'narrow');
  }
}

async function speakJournal(day) {
  try {
    await api('/api/speak', { method: 'POST', body: { date: day } });
    toast('正在轻声读给你听', 'ok');
  } catch (err) {
    toast(err.message, 'error');
  }
}

/* =========================================================
   路由 / 主题 / 顶栏
   ========================================================= */
const ROUTES = {
  today: renderToday,
  journal: renderJournal,
  reports: renderReports,
  insights: renderInsights,
  agent: renderAgent,
  garden: renderGarden,
  settings: renderSettings,
};

let renderSeq = 0;
let lastRoute = '';

function currentRoute() {
  const raw = (location.hash || '#/today').replace(/^#\/?/, '');
  const name = raw.split('?')[0];
  return ROUTES[name] ? name : 'today';
}

async function renderRoute() {
  const route = currentRoute();
  const changed = route !== lastRoute;
  lastRoute = route;
  state.route = route;
  const titles = { today: '今日', journal: '手账', reports: '报告', insights: '洞察', agent: '代理', garden: '花园', settings: '设置' };
  document.title = `${titles[route] || '今日'} · 浮生手账`;
  $$('.nav-link').forEach((a) => a.classList.toggle('active', a.dataset.route === route));
  const seq = ++renderSeq;
  if (changed) window.scrollTo({ top: 0, behavior: 'instant' in window ? 'instant' : 'auto' });
  view.innerHTML = skeleton();
  try {
    await ROUTES[route](seq);
  } catch (err) {
    if (seq !== renderSeq) return;
    view.innerHTML = `<div class="empty"><div class="glyph">…</div><h3>这一页暂时没有打开</h3><p>${esc(err.message)}</p><button class="btn ghost small" type="button" data-retry>再试一次</button></div>`;
    const retry = $('[data-retry]', view);
    if (retry) retry.addEventListener('click', renderRoute);
  }
}

function skeleton() {
  return `<div class="sk-hero"><div class="skeleton sk-cover"></div><div><div class="skeleton sk-line" style="width:28%"></div><div class="skeleton sk-title"></div><div class="skeleton sk-p"></div><div class="skeleton sk-p"></div><div class="skeleton sk-p short"></div></div></div>
    <div class="stat-grid">${Array.from({ length: 6 }).map(() => `<div class="stat"><div class="skeleton sk-line" style="width:55%"></div><div class="skeleton sk-line" style="width:72%;height:24px"></div></div>`).join('')}</div>
    <div class="split-main"><div class="panel panel-pad"><div class="skeleton sk-line" style="width:30%;height:20px"></div><div class="skeleton" style="height:130px;margin-top:18px"></div></div><div class="panel panel-pad"><div class="skeleton sk-line" style="width:45%"></div><div class="skeleton" style="height:100px;margin-top:14px"></div></div></div>`;
}

function setSub(text) {
  const el = $('#topbarSub');
  if (el) el.textContent = text;
}

function updateTopbar() {
  const now = new Date();
  const dateEl = $('#topbarDate');
  if (dateEl) dateEl.textContent = `${now.getFullYear()} 年 ${now.getMonth() + 1} 月 ${now.getDate()} 日 · ${WEEKDAYS[now.getDay()]}`;
}

function applyTheme(theme) {
  document.documentElement.dataset.theme = theme;
  const use = $('#themeIconUse');
  if (use) use.setAttribute('href', theme === 'dark' ? '#i-sun' : '#i-moon');
  try { localStorage.setItem('fushou-theme', theme); } catch (_) { /* noop */ }
}

function initTheme() {
  let theme = null;
  try { theme = localStorage.getItem('fushou-theme'); } catch (_) { /* noop */ }
  if (!theme) theme = window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
  applyTheme(theme);
}

function initChrome() {
  updateTopbar();
  setInterval(updateTopbar, 60000);
  setInterval(loadStatus, 60000);
  $('#themeBtn').addEventListener('click', () => {
    applyTheme(document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark');
  });
  $('#refreshBtn').addEventListener('click', renderRoute);
  window.addEventListener('hashchange', renderRoute);
  document.addEventListener('error', (event) => {
    const img = event.target;
    if (img && img.tagName === 'IMG' && img.dataset.imgFallback === 'remove') img.remove();
  }, true);
  document.addEventListener('click', handleGlobalAction);
}

function handleGlobalAction(event) {
  const close = event.target.closest('[data-close]');
  if (close) { closeModal(); return; }
  const retry = event.target.closest('[data-retry]');
  if (retry) { renderRoute(); return; }
  const journal = event.target.closest('[data-journal]');
  if (journal) { openReader(journal.dataset.journal); return; }
  const report = event.target.closest('[data-report]');
  if (report) { openReport(report.dataset.reportKind, report.dataset.period); return; }
  const light = event.target.closest('[data-lightbox]');
  if (light) { openLightbox(light.dataset.lightbox, light.dataset.caption); return; }
  const allShots = event.target.closest('[data-all-shots]');
  if (allShots) { openAllShots(allShots.dataset.allShots); return; }
  const copy = event.target.closest('[data-copy]');
  if (copy) { copyText(copy.dataset.copy); return; }
  const speak = event.target.closest('[data-speak]');
  if (speak) { speakJournal(speak.dataset.speak); return; }
  const openCapsule = event.target.closest('[data-open-capsule]');
  if (openCapsule) { openCapsuleNow(openCapsule.dataset.openCapsule); return; }
  const dayCell = event.target.closest('[data-heat-day]');
  if (dayCell && dayCell.dataset.hasJournal === '1') { openReader(dayCell.dataset.heatDay); }
}

async function loadStatus() {
  try {
    const status = await api('/api/status');
    state.status = status;
    const version = $('#appVersion');
    if (version) version.textContent = `v${status.app.version}`;
    const chip = $('#liveChip');
    if (chip) {
      const collectors = status.heartbeats || {};
      const offline = ['activity', 'window'].some((key) => !(collectors[key] && collectors[key].online));
      chip.classList.toggle('offline', offline);
      chip.title = offline ? '采集器还没全部醒来' : '采集器运行中 · 数据只保存在这台电脑上';
    }
  } catch (_) {
    const chip = $('#liveChip');
    if (chip) {
      chip.classList.add('offline');
      chip.title = '暂时连不上本地服务';
    }
  }
}

/* =========================================================
   图表
   ========================================================= */
function hourlyChart(hourly) {
  const values = Array.isArray(hourly) ? hourly.slice(0, 48) : [];
  while (values.length < 48) values.push(0);
  const max = Math.max(1, ...values.map((v) => Number(v) || 0));
  const bars = values.map((raw, index) => {
    const value = Number(raw) || 0;
    const height = Math.max(2, Math.round((value / max) * 100));
    const night = index < 10 || index >= 46 ? ' night' : '';
    const peak = value > 0 && value === max ? ' peak' : '';
    const label = `${pad(Math.floor(index / 2))}:${index % 2 ? '30' : '00'}`;
    return `<div class="hourly-bar${peak}${night}" role="img" aria-label="${label} 活跃 ${esc(fmtDuration(value))}" style="height:${height}%" title="${label} · ${esc(fmtDuration(value))}"></div>`;
  }).join('');
  return `<div class="hourly-wrap">
    <div class="hourly-chart">${bars}</div>
    <div class="hourly-axis">${[0, 3, 6, 9, 12, 15, 18, 21].map((h) => `<span>${pad(h)}:00</span>`).join('')}</div>
  </div>`;
}

function donutChart(categories) {
  const cats = (categories || []).filter((c) => Number(c.seconds) > 0).slice(0, 7);
  const total = cats.reduce((sum, c) => sum + Number(c.seconds || 0), 0);
  const C = 2 * Math.PI * 54;
  let offset = 0;
  const rings = cats.map((cat) => {
    const share = total ? Number(cat.seconds) / total : 0;
    const len = Math.max(0, share * C - 1.5);
    const ring = `<circle cx="70" cy="70" r="54" stroke="${esc(cat.color || '#9a958c')}" stroke-dasharray="${len.toFixed(2)} ${(C - len).toFixed(2)}" stroke-dashoffset="${(-offset).toFixed(2)}"></circle>`;
    offset += share * C;
    return ring;
  }).join('');
  const legend = cats.map((cat) => `<div class="cat-line"><i style="background:${esc(cat.color || '#9a958c')}"></i><span class="cat-name">${esc(cat.category)}</span><span class="cat-bar"><span style="width:${Math.round((cat.share || 0) * 100)}%;background:${esc(cat.color || '#9a958c')}"></span></span><span class="cat-share">${Math.round((cat.share || 0) * 100)}%</span></div>`).join('');
  return `<div class="donut-row">
    <div class="donut">
      <svg viewBox="0 0 140 140">${rings || '<circle cx="70" cy="70" r="54" stroke="var(--line)"></circle>'}</svg>
      <div class="donut-center"><strong>${total ? (total / 3600).toFixed(1) : '0'}</strong><span>小时 · 屏幕上</span></div>
    </div>
    <div class="cat-legend">${legend || '<span class="muted" style="font-size:11px">还没有分类数据</span>'}</div>
  </div>`;
}

function trendChart(points) {
  const data = (points || []).slice(-90);
  if (!data.length) return '<div class="empty" style="min-height:150px"><p>还没有足够的日期来画一条线。</p></div>';
  const W = 760, H = 220, left = 38, right = 12, top = 14, bottom = 28;
  const max = Math.max(60, ...data.map((p) => Math.max(Number(p.active_minutes) || 0, Number(p.slacking_minutes) || 0)));
  const x = (i) => left + (W - left - right) * (data.length <= 1 ? 0.5 : i / (data.length - 1));
  const y = (v) => top + (H - top - bottom) * (1 - (Number(v) || 0) / max);
  const activeLine = data.map((p, i) => `${i ? 'L' : 'M'}${x(i).toFixed(1)},${y(p.active_minutes).toFixed(1)}`).join(' ');
  const slackLine = data.map((p, i) => `${i ? 'L' : 'M'}${x(i).toFixed(1)},${y(p.slacking_minutes).toFixed(1)}`).join(' ');
  const area = `${activeLine} L${x(data.length - 1).toFixed(1)},${(H - bottom).toFixed(1)} L${x(0).toFixed(1)},${(H - bottom).toFixed(1)} Z`;
  const grid = [0, 0.25, 0.5, 0.75, 1].map((ratio) => {
    const gy = (top + (H - top - bottom) * ratio).toFixed(1);
    const value = Math.round(max * (1 - ratio));
    return `<line class="grid-line" x1="${left}" y1="${gy}" x2="${W - right}" y2="${gy}"></line><text class="axis-label" x="${left - 7}" y="${Number(gy) + 3}" text-anchor="end">${value}</text>`;
  }).join('');
  const step = Math.max(1, Math.floor(data.length / 6));
  const labels = data.map((p, i) => i % step === 0 || i === data.length - 1
    ? `<text class="axis-label" x="${x(i).toFixed(1)}" y="${H - 8}" text-anchor="middle">${String(p.day || '').slice(5)}</text>`
    : '').join('');
  const dots = data.map((p, i) => p.mood_score
    ? `<circle cx="${x(i).toFixed(1)}" cy="${y(p.active_minutes).toFixed(1)}" r="2.2" fill="${moodPalette(p.mood_score).color}" opacity=".9"></circle>`
    : '').join('');
  return `<div class="viz"><svg viewBox="0 0 ${W} ${H}" role="img" aria-label="每日活跃分钟趋势">
    ${grid}
    <path class="area" d="${area}"></path>
    <path class="line" d="${activeLine}"></path>
    <path class="line accent" d="${slackLine}" opacity=".8"></path>
    ${dots}${labels}
  </svg></div>
  <div class="chart-legend" style="margin-top:8px"><span><i class="legend-sage"></i>活跃分钟</span><span><i class="legend-accent"></i>娱乐社交</span><span><i style="background:var(--gold)"></i>圆点 = 当天心情</span></div>`;
}

function weekdayBars(rows) {
  const list = rows || [];
  const max = Math.max(1, ...list.map((r) => Number(r.active_minutes) || 0));
  return `<div class="weekday-bars">${list.map((row) => {
    const value = Number(row.active_minutes) || 0;
    return `<div class="wd-row"><span>${esc(row.label || '')}</span><span class="wd-track"><i style="width:${Math.max(2, Math.round((value / max) * 100))}%"></i></span><em>${value} 分</em></div>`;
  }).join('')}</div>`;
}

function heatmapBlock(heat, year) {
  const days = (heat && heat.days) || {};
  const start = new Date(year, 0, 1);
  const end = new Date(year, 11, 31);
  const startOffset = (start.getDay() + 6) % 7;
  const totalDays = Math.round((end - start) / 86400000) + 1;
  const weeks = Math.ceil((startOffset + totalDays) / 7);
  const cells = [];
  for (let w = 0; w < weeks; w += 1) {
    for (let d = 0; d < 7; d += 1) {
      const index = w * 7 + d;
      const dayIndex = index - startOffset;
      if (dayIndex < 0 || dayIndex >= totalDays) {
        cells.push('<div class="heat-cell blank"></div>');
        continue;
      }
      const cur = new Date(year, 0, 1 + dayIndex);
      const key = dateKey(cur);
      const info = days[key] || {};
      const active = Number(info.active_seconds) || 0;
      let level = '';
      if (active >= 18000) level = 'l4';
      else if (active >= 7200) level = 'l3';
      else if (active >= 1800) level = 'l2';
      else if (active >= 300) level = 'l1';
      const today = key === todayKey() ? ' today' : '';
      const mood = info.has_journal ? ' mood' : '';
      const title = `${key} · ${fmtDuration(active)}${info.has_journal ? ' · ' + (info.mood || '有手账') : ''}`;
      const canOpen = info.has_journal ? 1 : 0;
      const attrs = canOpen
        ? ` tabindex="0" role="button" aria-label="阅读 ${key} 的手账"`
        : ` aria-hidden="true"`;
      cells.push(`<div class="heat-cell ${level}${today}${mood}" data-heat-day="${key}" data-has-journal="${canOpen}" title="${esc(title)}"${attrs}></div>`);
    }
  }
  const monthLabels = [];
  for (let m = 0; m < 12; m += 1) {
    const first = new Date(year, m, 1);
    const week = Math.floor(((first.getDay() + 6) % 7 + Math.round((first - start) / 86400000)) / 7);
    monthLabels.push(`<span style="grid-column:${week + 1}">${m + 1}</span>`);
  }
  return `<div class="heat-scroll">
    <div class="heat-months" style="--heat-weeks:${weeks}">${monthLabels.join('')}</div>
    <div class="heat-body">
      <div class="heat-weekdays">${WEEKDAYS_SHORT.map((d, i) => `<span>${i % 2 === 0 ? d : ''}</span>`).join('')}</div>
      <div class="heat-grid" style="--heat-weeks:${weeks}">${cells.join('')}</div>
    </div>
    <div class="heat-legend"><span>少</span>${['', 'l1', 'l2', 'l3', 'l4'].map((l) => `<i class="heat-cell ${l}"></i>`).join('')}<span>多</span><span style="margin-left:8px">边框 = 有手账</span></div>
  </div>`;
}

/* =========================================================
   今日
   ========================================================= */
function liveOpening(stats, nickname) {
  const active = Number(stats.active_seconds) || 0;
  if (active < 60) return '屏幕还很安静。也许今天的故事，发生在屏幕之外。';
  const name = nickname || '你';
  const pieces = [`${name}今天在屏幕前停留了 ${fmtDuration(active)}`];
  if (stats.first_hm && stats.last_hm) pieces.push(`从 ${stats.first_hm} 到 ${stats.last_hm}`);
  pieces.push(`${stats.context_switches || 0} 次切换，${stats.sessions_count || 0} 段停留`);
  const focus = stats.longest_focus_minutes || 0;
  if (focus >= 25) pieces.push(`最长的一段专注有 ${focus} 分钟`);
  return pieces.join('，') + '。';
}

async function renderToday(seq) {
  const data = await api('/api/overview');
  if (seq !== renderSeq) return;
  state.today = data;
  const stats = data.stats || {};
  const journal = data.journal || null;
  const mood = moodInfo(journal ? journal.mood_score : (stats.mood || {}).score, journal ? journal.mood : (stats.mood || {}).label);
  const nickname = (state.status && state.status.config.app.nickname) || '';
  const hasJournal = data.has_journal;
  const cover = journal && journal.cover;
  const journalExtra = (journal && journal.extra) || {};
  const sound = journalExtra.sound || '';
  const soundTitle = journalExtra.sound_title || '今天的背景音';
  const title = hasJournal ? (journal.title || '无题') : (Number(stats.active_seconds) > 60 ? '今天，正在发生' : '今天，还是一张白纸');
  const summary = hasJournal ? (journal.summary || '') : liveOpening(stats, nickname);
  const tags = hasJournal ? (journal.tags || []) : (stats.keywords || []).slice(0, 3).map((k) => k.word);
  const weather = stats.weather || null;
  const weatherPayload = weather && weather.payload ? weather.payload : {};
  const current = weatherPayload.current || {};
  const daily = weatherPayload.daily || {};
  const rain = weather && [51,53,55,61,63,65,80,81,82,95,96,99].includes(Number(weather.code));
  const shots = (stats.screenshots || {}).items || [];
  const quotes = (stats.quotes || {}).items || [];
  const music = stats.music || {};
  const focus = stats.focus_sessions || [];
  const categories = stats.categories || [];
  const apps = stats.apps || [];
  const keywords = stats.keywords || [];
  const live = data.is_today ? (data.live || {}) : {};
  const liveMusic = live.music || {};
  const liveWindow = live.window || {};
  const liveText = liveMusic.song
    ? `正在听《${liveMusic.song}》${liveMusic.artist ? ' · ' + liveMusic.artist : ''}`
    : liveWindow.private
      ? '此刻在隐私应用里 · 只记录时长'
      : liveWindow.app
        ? `此刻停留在「${liveWindow.app}」`
        : '';

  setSub(`今日 · ${data.display || displayDate(data.date)} · 数据只在本机`);

  const journalActions = hasJournal
    ? `<button class="btn" type="button" id="regenJournal">${icon('spark')}重写今天</button>
       <button class="btn ghost" type="button" data-speak="${esc(data.date)}">${icon('volume')}朗读手账</button>
       <button class="btn quiet" type="button" data-journal="${esc(data.date)}">读全文 ${icon('arrow')}</button>`
    : `<button class="btn" type="button" id="makeJournal">${icon('spark')}生成今天的手账</button>
       <span class="muted" style="font-size:10.5px">晚上 22:00 也会自动写</span>`;

  const moodPin = `<span class="mood-pin"><span class="mood-dot" style="--mood-color:${mood.color}"></span>${esc(mood.label)} · ${journal ? (journal.mood_score || 3) : (stats.mood || {}).score || 3}/5</span>`;
  const tagHtml = (tags || []).map((t) => `<span class="tag">${esc(typeof t === 'string' ? t : t.tag || t.word || '')}</span>`).join('');

  const statItems = [
    { label: '活跃', icon: 'clock', value: durationParts(stats.active_seconds)[0], unit: durationParts(stats.active_seconds)[1], note: fmtTimeRange(stats.first_hm, stats.last_hm) },
    { label: '打字', icon: 'spark', value: stats.typing_minutes || 0, unit: '分钟', note: stats.typing_estimated ? '按活跃时长估算' : (stats.keystrokes ? `${fmtNumber(stats.keystrokes)} 次按键` : '键盘计数未启用') },
    { label: '深度专注', icon: 'compass', value: stats.longest_focus_minutes || 0, unit: '分钟', note: `${focus.length} 段专注` },
    { label: '娱乐社交', icon: 'music', value: durationParts(stats.slacking_seconds)[0], unit: durationParts(stats.slacking_seconds)[1], note: `${stats.context_switches || 0} 次切换` },
    { label: '音乐', icon: 'music', value: music.count || 0, unit: '段', note: music.top_song ? `最常听 ${music.top_song.song || '—'}` : '今天没有音乐' },
    { label: '碎片', icon: 'camera', value: (stats.screenshots || {}).count || 0, unit: '张截图', note: `${(stats.quotes || {}).count || 0} 条好句` },
  ];

  const todayLabel = data.is_today ? '今天' : displayDate(data.date);
  const eyebrow = `${todayLabel} · ${weekdayName(data.date)} · 第 ${data.is_today ? Math.ceil((new Date() - new Date(new Date().getFullYear(), 0, 0)) / 86400000) : '—'} 天`;

  view.innerHTML = `
    <section class="hero">
      ${coverBlock(data.date, cover, mood.score || 3)}
      <div class="hero-copy">
        <div class="hero-kicker"><span>${esc(eyebrow)}</span><span class="sep"></span><span>${hasJournal ? '自动写于 ' + fmtDateTime(journal.created_ts) : '等待被写下'}</span></div>
        <h1 class="hero-title">${esc(title)}<span class="title-mark">${hasJournal ? '' : '。'}</span></h1>
        <p class="hero-summary">${esc(summary)}</p>
        <div class="hero-meta">
          ${moodPin}
          ${weather ? `<span class="tag">${esc(weather.summary || '')}</span>` : '<span class="tag">天气未记录</span>'}
          ${tagHtml}
        </div>
        <div class="hero-actions">${journalActions}</div>
        <div class="hero-footnote">${hasJournal ? '手账已存进本地文件夹 · ' + (journal.extra && journal.extra.source === 'llm' ? '大模型叙事' : '离线叙事') : '零输入 · 后台悄悄收集 · 不上传云端'}</div>
      </div>
    </section>

    <div class="stat-grid">
      ${statItems.map((item) => `<div class="stat"><div class="stat-label">${icon(item.icon)}${esc(item.label)}</div><div class="stat-value">${esc(item.value)}<small>${esc(item.unit)}</small></div><div class="stat-note">${esc(item.note)}</div></div>`).join('')}
    </div>

    ${sound ? `<section class="panel panel-pad sound-card">
      <div class="panel-head"><div><h2>${esc(soundTitle)}</h2><div class="sub">由今天的情绪写成谱，再在本地合成 · 没有调用音乐 API</div></div><div class="spacer"></div><span class="tag">${journalExtra.sound_provider === 'offline' ? '离线谱' : '创作代理'}</span></div>
      <audio controls preload="none" src="/${esc(sound)}"></audio>
    </section>` : ''}

    <div class="split-main">
      <div class="stack">
        <section class="panel chart-card">
          <div class="panel-head">
            <div><h2>一天的时间形状</h2><div class="sub">每半小时一格，看你的注意力在哪里起落</div></div>
            <div class="spacer"></div>
            <div class="chart-legend"><span><i class="legend-sage"></i>活跃</span><span><i class="legend-accent"></i>峰值</span><span><i class="legend-blue"></i>深夜</span></div>
          </div>
          ${hourlyChart(stats.hourly)}
        </section>

        <div class="grid g2">
          <section class="panel panel-pad">
            <div class="panel-head"><div><h2>时间去了哪里</h2><div class="sub">按应用类别统计</div></div></div>
            ${donutChart(categories)}
          </section>
          <section class="panel panel-pad">
            <div class="panel-head"><div><h2>常出没的应用</h2><div class="sub">今天停留最久的几处</div></div></div>
            <div class="app-list">${apps.length ? apps.slice(0, 7).map((app) => {
              const maxSeconds = Number(apps[0].seconds) || 1;
              return `<div class="app-row"><span class="app-name">${esc(app.app)}<small>${esc(app.category || '')}</small></span><span class="app-track"><span style="width:${Math.max(3, Math.round((Number(app.seconds) / maxSeconds) * 100))}%"></span></span><span class="app-time">${fmtDuration(app.seconds)}</span></div>`;
            }).join('') : '<div class="empty" style="min-height:150px"><p>还没有应用窗口记录</p></div>'}</div>
          </section>
        </div>

        <section class="panel panel-pad">
          <div class="panel-head">
            <div><h2>今天的背景音</h2><div class="sub">${music.count ? `${music.count} 段 · ${music.songs_count || 0} 首` : '安静也是一种背景音'}</div></div>
            <div class="spacer"></div>
            ${music.top_artist ? `<span class="tag accent">${esc(music.top_artist.artist)}</span>` : ''}
          </div>
          ${music.count ? `<div class="music-top"><div class="music-disc"></div><div class="music-title"><strong>${esc((music.top_song || {}).song || '—')}</strong><span>${esc((music.top_song || {}).artist || '未知歌手')} · ${fmtDuration((music.top_song || {}).seconds)}</span></div><span class="spacer" style="flex:1"></span><span class="muted" style="font-size:11px">单曲循环了 ${(music.top_song || {}).plays || 0} 次</span></div>
          <div class="play-list">${(music.plays || []).slice(-6).reverse().map((play, index) => `<div class="play-row"><span class="idx">${pad(index + 1)}</span><span class="song">${esc(play.song || '未知曲目')} <em>${esc(play.artist || '')}</em></span><time>${esc(play.start_hm || '')}</time></div>`).join('')}</div>` : '<div class="empty" style="min-height:120px"><p>播放器打开时，这里会悄悄记下歌名。</p></div>'}
        </section>

        <section class="panel panel-pad">
          <div class="panel-head"><div><h2>专注时间线</h2><div class="sub">连续工作 / 学习超过 10 分钟会被串成一段</div></div><div class="spacer"></div><span class="tag">${focus.length} 段</span></div>
          ${focus.length ? `<div class="focus-list">${focus.slice(0, 5).map((item) => `<div class="focus-item"><span class="focus-time">${esc(item.start_hm)}<br>${esc(item.end_hm)}</span><div class="focus-body"><strong>${esc(item.app)}</strong><p>${esc(item.title || item.category || '')}</p></div><span class="focus-minutes">${item.minutes}′</span></div>`).join('')}</div>` : '<div class="empty" style="min-height:120px"><p>今天还没有超过 10 分钟的连续专注。碎片也没关系。</p></div>'}
        </section>

        <section class="panel panel-pad">
          <div class="panel-head"><div><h2>屏幕里的小事</h2><div class="sub">今天留下的截图 · ${shots.length} 张</div></div></div>
          ${shots.length ? `<div class="shots-strip">${shots.slice(0, 8).map((shot) => `<button class="shot" type="button" aria-label="查看 ${esc(shot.hm)} 的截图" data-lightbox="/api/media/screenshot?id=${shot.id}" data-caption="${esc(data.date)} ${esc(shot.hm)}"><img src="/api/media/screenshot?id=${shot.id}" alt="" loading="lazy" data-img-fallback="remove"><time>${esc(shot.hm)}</time></button>`).join('')}${(stats.screenshots || {}).count > 8 ? `<button class="shot-more" type="button" data-all-shots="${esc(data.date)}">还有 ${(stats.screenshots || {}).count - 8} 张</button>` : ''}</div>` : '<div class="empty" style="min-height:110px"><p>今天还没有截图。看到想留住的画面，截下来就好。</p></div>'}
        </section>

        <section class="panel panel-pad">
          <div class="panel-head"><div><h2>捡到的话</h2><div class="sub">复制过的句子会被轻轻收在这里</div></div><div class="spacer"></div><span class="tag">${(stats.quotes || {}).count || 0} 条</span></div>
          ${quotes.length ? quotes.slice(0, 4).map((quote) => `<div class="quote-mini"><p>${esc(quote.text)}</p><footer>${esc(quote.hm || '')}${quote.app ? ' · 来自 ' + esc(quote.app) : ''}</footer></div>`).join('') : '<div class="empty" style="min-height:110px"><p>复制一句喜欢的话，它会在下一次刷新时出现。</p></div>'}
        </section>
      </div>

      <aside class="stack">
        <section class="panel panel-pad weather-card">
          <div class="panel-head"><div><h2>${esc((weatherPayload.city) || '此刻天气')}</h2></div></div>
          ${weather ? `<div class="weather-main"><span class="weather-icon">${weatherIcon(weather.code, current.is_day)}</span><div><div class="weather-temp">${current.temperature != null ? Math.round(current.temperature) : '—'}<small>℃</small></div><div class="weather-desc">${esc((weather.summary || '天气已记录').replace(/^[^\s]+\s*/, ''))}</div></div></div>
          <div class="weather-extra"><span>体感 ${current.apparent != null ? Math.round(current.apparent) + '℃' : '—'}</span><span>湿度 ${current.humidity != null ? current.humidity + '%' : '—'}</span><span>${daily.temp_min != null ? '最低 ' + Math.round(daily.temp_min) + '℃' : ''} ${daily.temp_max != null ? '· 最高 ' + Math.round(daily.temp_max) + '℃' : ''}</span><span>${daily.sunrise ? '日出 ' + String(daily.sunrise).slice(11, 16) : ''}</span></div>` : '<div class="empty" style="min-height:110px;border:0"><p>天气还没有醒来。联网后会自动补上。</p></div>'}
        </section>

        <section class="panel panel-pad">
          <div class="panel-head"><div><h2>今日心情</h2></div></div>
          <div style="display:flex;align-items:center;gap:14px;padding:4px 0 12px">
            <div style="width:56px;height:56px;border-radius:50%;background:radial-gradient(circle at 35% 30%, ${mood.a}, ${mood.b});box-shadow:inset 0 0 0 1px rgba(255,255,255,.15),0 8px 20px -10px ${mood.b}"></div>
            <div><div class="serif" style="font-size:22px">${esc(mood.label)}</div><div class="muted" style="font-size:11px;margin-top:3px">${journal ? '由这一天的细节生成' : '时事估算 · 写完手账后会更懂你'}</div></div>
          </div>
          <div class="live-list">
            <div class="live-row"><span class="dot"></span><strong>${stats.first_hm ? '第一束光 ' + esc(stats.first_hm) : '还没开始'}</strong><span style="margin-left:auto">${stats.last_hm ? '最后 ' + esc(stats.last_hm) : ''}</span></div>
            <div class="live-row"><span class="dot" style="background:var(--gold);box-shadow:0 0 0 3px color-mix(in srgb,var(--gold) 16%,transparent)"></span><strong>${stats.night_owl ? '今天有点熬夜' : '作息还算温和'}</strong></div>
            <div class="live-row"><span class="dot" style="background:var(--accent);box-shadow:0 0 0 3px var(--accent-soft)"></span><strong>连续记录 ${stats.streak_days || 0} 天</strong></div>
            ${liveText ? `<div class="live-row"><span class="dot" style="background:var(--sage)"></span><strong>${esc(liveText)}</strong></div>` : ''}
          </div>
          <div class="privacy-note">${icon('lock')}<span>只记录应用名、窗口标题、时长与剪贴板文字。屏蔽应用和隐私应用不会被写进手账。</span></div>
        </section>

        ${data.capsules && data.capsules.length ? `<section class="capsule-due"><div class="seal">TIME CAPSULE · 今日开启</div>${data.capsules.map((c) => `<p>${esc(c.content)}</p>`).join('')}<div style="margin-top:10px"><span class="tag">写于 ${fmtDateTime(c.created_ts)}</span></div></section>` : ''}

        <section class="panel panel-pad">
          <div class="panel-head"><div><h2>今天的词</h2><div class="sub">从窗口标题里长出来的碎片</div></div></div>
          <div class="keyword-cloud">${keywords.length ? keywords.slice(0, 12).map((k) => `<span class="kw">${esc(k.word)} <b>${k.count}</b></span>`).join('') : '<span class="muted" style="font-size:11px">还没有足够的关键词</span>'}</div>
        </section>

        ${rain ? `<section class="panel panel-pad" style="background:linear-gradient(160deg,color-mix(in srgb,var(--blue) 12%,var(--card)),var(--card))"><p class="serif" style="margin-top:9px;font-size:13px;line-height:1.9;color:var(--ink-soft)">下雨天，屏幕里的字也会变得软一点。${Number(stats.active_seconds) > 7200 ? '今天坐得有点久，记得站起来看看窗外。' : '慢慢来，今天不用很用力。'}</p></section>` : ''}
      </aside>
    </div>`;

  const make = $('#makeJournal');
  if (make) make.addEventListener('click', () => startJournal(data.date, false));
  const regen = $('#regenJournal');
  if (regen) regen.addEventListener('click', () => startJournal(data.date, true));
}

async function startJournal(day, force) {
  if (force && !window.confirm('重写会用新的数据覆盖这一天已有的手账，继续吗？')) return;
  const tip = toast(force ? '正在重新写今天的手账…' : '正在把今天的碎片串起来…', 'info', 0);
  try {
    const result = await api('/api/generate/journal', { method: 'POST', body: { day, force } });
    pollJob(result.job_id, {
      onProgress: (job) => updateToast(tip, job.message || '正在生成…'),
      onDone: (job) => {
        const result = (job && job.result) || {};
        if (result.status === 'skipped') {
          updateToast(tip, result.reason || '今天还没有足够的数据。', 'error');
          setTimeout(() => dismissToast(tip), 4200);
          return;
        }
        updateToast(tip, result.status === 'exists' ? '这一天已经有手账了。' : '手账写好了，翻开来看看。', 'ok');
        setTimeout(() => dismissToast(tip), 2200);
        if (state.route === 'today') renderRoute();
      },
      onError: (job) => {
        updateToast(tip, job.error || '生成失败了，请看看日志。', 'error');
        setTimeout(() => dismissToast(tip), 4200);
      },
    });
  } catch (err) {
    updateToast(tip, err.message, 'error');
    setTimeout(() => dismissToast(tip), 4200);
  }
}

/* =========================================================
   手账书架
   ========================================================= */
async function renderJournal(seq) {
  const params = new URLSearchParams();
  if (state.journalMonth) params.set('month', state.journalMonth);
  if (state.journalLimit > 18) params.set('limit', String(state.journalLimit + 18));
  const listQuery = params.toString();
  const [list, heat] = await Promise.all([
    api(`/api/journals${listQuery ? `?${listQuery}` : ''}`),
    api(`/api/heatmap?year=${state.heatYear}`),
  ]);
  if (seq !== renderSeq) return;
  const journals = list.journals || [];
  const months = list.months || [];
  const visible = journals.slice(0, state.journalLimit);
  setSub(`手账书架 · ${journals.length} 篇 · 全部存在本地`);

  const cards = visible.map((item) => {
    const mood = moodInfo(item.mood_score, item.mood);
    const tags = (item.tags || []).slice(0, 2).map((t) => `<span class="tag">${esc(t)}</span>`).join('');
    return `<article class="journal-card" data-journal="${esc(item.day)}" tabindex="0" role="button" aria-label="阅读 ${esc(item.day)} 的手账">
      ${miniCover(item.day, item.cover, item.mood_score)}
      <div class="journal-body">
        <span class="journal-day">${esc(displayDate(item.day))} · ${esc(weekdayName(item.day))}</span>
        <h3>${esc(item.title || '无题')}</h3>
        <p class="journal-summary">${esc(item.summary || '这篇手账还留着一点空白。')}</p>
        <div class="journal-foot"><span class="mood-pin" style="font-size:9.5px;padding:2px 8px 2px 6px"><span class="mood-dot" style="--mood-color:${mood.color}"></span>${esc(mood.label)}</span>${tags}<time>${item.created_ts ? new Date(item.created_ts * 1000).toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit' }) : ''}</time></div>
      </div>
    </article>`;
  }).join('');

  view.innerHTML = `
    <div class="page-head">
      <div><h1>手账书架</h1><div class="sub">${journals.length} 篇被自动收好的日子 · 点开任意一张卡片阅读</div></div>
      <div class="spacer"></div>
      <div class="page-head-actions">
        <div class="search-box">${icon('search')}<input id="journalSearch" type="search" placeholder="搜一句话、一个日子…" autocomplete="off" aria-label="搜索手账"><div id="searchResults" hidden></div></div>
        <select id="monthFilter" aria-label="按月份筛选" style="width:auto;min-width:126px">
          <option value="">全部月份</option>
          ${months.map((m) => `<option value="${esc(m)}" ${state.journalMonth === m ? 'selected' : ''}>${esc(m.replace('-', ' 年 '))} 月</option>`).join('')}
        </select>
      </div>
    </div>

    <section class="panel heat-panel">
      <div class="heat-head">
        <h2>${state.heatYear} 年的痕迹</h2>
        <span class="tag">颜色越深，屏幕前越久</span>
        <div class="spacer"></div>
        <select id="heatYear" aria-label="选择年份" style="width:auto;min-width:96px">${[0, 1, 2, 3].map((n) => { const y = new Date().getFullYear() - n; return `<option value="${y}" ${state.heatYear === y ? 'selected' : ''}>${y} 年</option>`; }).join('')}</select>
      </div>
      ${heatmapBlock(heat, state.heatYear)}
    </section>

    <div class="journal-grid" id="journalGrid">${cards || `<div class="empty" style="grid-column:1/-1"><div class="glyph">页</div><h3>这个月还是一页空白</h3><p>等夜晚的 22:00，或者现在就让 AI 写一篇。</p><button class="btn small" type="button" data-make-today>写今天的手账</button></div>`}</div>
    ${journals.length > visible.length ? `<button class="load-more" type="button" id="loadMore">再看 ${Math.min(18, journals.length - visible.length)} 篇</button>` : ''}
  `;

  const monthFilter = $('#monthFilter');
  if (monthFilter) monthFilter.addEventListener('change', (e) => {
    state.journalMonth = e.target.value;
    state.journalLimit = 18;
    renderRoute();
  });
  const yearSelect = $('#heatYear');
  if (yearSelect) yearSelect.addEventListener('change', (e) => {
    state.heatYear = Number(e.target.value);
    renderRoute();
  });
  const loadMore = $('#loadMore');
  if (loadMore) loadMore.addEventListener('click', () => {
    state.journalLimit += 18;
    renderRoute();
  });
  const makeToday = $('[data-make-today]', view);
  if (makeToday) makeToday.addEventListener('click', () => startJournal(todayKey(), false));

  const search = $('#journalSearch');
  if (search) {
    let timer = null;
    search.addEventListener('input', () => {
      clearTimeout(timer);
      const q = search.value.trim();
      const box = $('#searchResults');
      if (q.length < 1) { box.hidden = true; box.innerHTML = ''; return; }
      timer = setTimeout(async () => {
        try {
          const result = await api(`/api/search?q=${encodeURIComponent(q)}`);
          const journalHits = (result.journals || []).map((hit) => `<button type="button" class="search-hit" data-journal="${esc(hit.day)}"><strong>${esc(hit.title || '无题')} · ${esc(hit.day)}</strong><p>${esc(hit.snippet || '')}</p></button>`).join('');
          const quoteHits = (result.quotes || []).map((hit) => `<button type="button" class="search-hit" data-copy="${esc(hit.text)}"><strong>摘抄 · ${esc(hit.day || '')}</strong><p>${esc(hit.text)}</p></button>`).join('');
          box.innerHTML = (journalHits + quoteHits) || '<div style="padding:12px" class="muted">没有找到，换个词试试？</div>';
          box.hidden = false;
        } catch (err) {
          box.innerHTML = `<div style="padding:12px" class="muted">${esc(err.message)}</div>`;
          box.hidden = false;
        }
      }, 300);
    });
    if (!state.searchOutsideBound) {
      state.searchOutsideBound = true;
      document.addEventListener('click', (e) => {
        if (!e.target.closest('.search-box')) {
          const box = $('#searchResults');
          if (box) box.hidden = true;
        }
      });
    }
  }
}

/* =========================================================
   报告
   ========================================================= */
async function renderReports(seq) {
  const data = await api(`/api/reports?kind=${state.reportKind}`);
  if (seq !== renderSeq) return;
  const reports = data.reports || [];
  const labels = { monthly: '月报', weekly: '周报', yearly: '年报' };
  const kind = state.reportKind;
  const latest = reports[0];
  setSub(`报告 · ${labels[kind] || ''} · 把一段时间折叠成一页`);

  const feature = latest ? `
    <section class="report-feature">
      <div>
        <div class="meta-note">最近${esc(labels[kind] || '')}</div>
        <h2>${esc(latest.title || `${latest.period} ${labels[kind] || ''}`)}</h2>
        <p class="lead">${esc(latest.summary || '这一段时间已经被收好，点开来看看那些被数字轻轻托住的日常。')}</p>
        <div class="meta-row">
          <span class="tag accent">${latest.mood_score ? '平均心情 ' + latest.mood_score + '/5' : '心情待写'}</span>
          <span class="tag">${latest.source === 'llm' ? '大模型叙事' : '离线叙事'}</span>
          <span class="tag">${fmtDateTime(latest.created_ts)}</span>
        </div>
        <div class="report-stats">
          <div><b>${(latest.highlights || []).length}</b><span>个高光</span></div>
          <div><b>${latest.has_sharecard ? '有' : '—'}</b><span>分享卡</span></div>
          <div><b>${kind === 'monthly' ? Number(latest.period.slice(-2)) + ' 月' : kind === 'weekly' ? latest.period.slice(-3) : latest.period}</b><span>周期</span></div>
        </div>
        <div class="page-head-actions" style="margin-top:18px">
          <button class="btn" type="button" data-report data-report-kind="${esc(latest.kind)}" data-period="${esc(latest.period)}">${icon('book')}阅读全文</button>
          ${latest.has_sharecard ? `<a class="btn ghost" href="/api/sharecard?period=${encodeURIComponent(latest.period)}" target="_blank" rel="noopener">${icon('download')}分享卡</a>` : ''}
          <button class="btn quiet" type="button" id="regenReport">${icon('refresh')}重新生成</button>
        </div>
      </div>
      <div class="report-mini-card">
        ${latest.has_sharecard && latest.kind === 'monthly' ? `<img src="/api/sharecard?period=${encodeURIComponent(latest.period)}" alt="${esc(latest.period)} 分享卡" data-img-fallback="remove">` : `<div style="padding:30px;text-align:center"><div style="font-family:var(--serif);font-size:60px;line-height:1;color:var(--accent)">${esc(latest.period.slice(-2) || '·')}</div><div class="muted" style="margin-top:8px;font-size:11px;letter-spacing:.1em">浮生手账 · 月度回顾</div></div>`}
      </div>
    </section>` : `<div class="empty" style="margin-bottom:20px"><div class="glyph">卷</div><h3>这一卷还没有装订</h3><p>等月末、周末或年末，它会自己来。也可以现在生成一份，看看已经走过的日子。</p><button class="btn small" type="button" id="makeReport">生成${esc(labels[kind] || '')}</button></div>`;

  const cards = reports.slice(latest ? 1 : 0).map((item) => `<article class="report-card" data-report data-report-kind="${esc(item.kind)}" data-period="${esc(item.period)}" tabindex="0" role="button" aria-label="阅读 ${esc(labels[item.kind] || item.kind)} ${esc(item.period)}">
    <div class="kind">${esc(labels[item.kind] || item.kind)} · ${esc(item.period)}</div>
    <h3>${esc(item.title || (item.summary ? item.summary.slice(0, 18) : '一段时间的手账'))}</h3>
    <p>${esc(item.summary || '把这段时间打开看看。')}</p>
    <footer><span>${fmtDateTime(item.created_ts).slice(0, 10)}</span>${item.mood_score ? `<span>· 心情 ${item.mood_score}/5</span>` : ''}</footer>
  </article>`).join('');

  view.innerHTML = `
    <div class="page-head">
      <div><h1>把日子折叠起来</h1><div class="sub">月报、周报、年报 · 自动从手账与采集数据里汇总</div></div>
      <div class="spacer"></div>
      <div class="page-head-actions">
        <div class="segmented" id="kindTabs">
          ${Object.entries(labels).map(([key, value]) => `<button type="button" data-kind="${key}" class="${state.reportKind === key ? 'active' : ''}" aria-pressed="${state.reportKind === key}">${value}</button>`).join('')}
        </div>
        <button class="btn small ghost" type="button" id="makeReportHead">${icon('plus')}生成一份</button>
      </div>
    </div>
    ${feature}
    ${reports.length > 1 ? `<div class="panel-head" style="margin:6px 2px 12px"><div><h2 style="font-size:15px">更早的卷宗</h2><div class="sub">${reports.length - 1} 份</div></div></div><div class="report-list">${cards}</div>` : ''}
  `;

  $$('#kindTabs button').forEach((btn) => btn.addEventListener('click', () => {
    state.reportKind = btn.dataset.kind;
    renderRoute();
  }));
  const makeHead = $('#makeReportHead');
  if (makeHead) makeHead.addEventListener('click', () => generateReport(kind));
  const make = $('#makeReport');
  if (make) make.addEventListener('click', () => generateReport(kind));
  const regen = $('#regenReport');
  if (regen) regen.addEventListener('click', () => generateReport(latest.kind, latest.period, true));
}

async function generateReport(kind, period = '', force = false) {
  if (force && !window.confirm('重新生成会覆盖这一份报告，继续吗？')) return;
  const label = { monthly: '月报', weekly: '周报', yearly: '年报' }[kind] || '报告';
  const tip = toast(`正在装订${label}…`, 'info', 0);
  try {
    const result = await api('/api/generate/report', { method: 'POST', body: { kind, period, force } });
    pollJob(result.job_id, {
      onProgress: (job) => updateToast(tip, job.message || '正在汇总…'),
      onDone: (job) => {
        const result = (job && job.result) || {};
        if (result.status === 'skipped') {
          updateToast(tip, result.reason || '这段时间还没有足够的数据。', 'error');
          setTimeout(() => dismissToast(tip), 4200);
          return;
        }
        updateToast(tip, result.status === 'exists' ? `这份${label}已经在了。` : `${label}做好了。`, 'ok');
        setTimeout(() => dismissToast(tip), 2600);
        if (state.route === 'reports') renderRoute();
      },
      onError: (job) => {
        updateToast(tip, job.error || '生成失败了，请看看日志。', 'error');
        setTimeout(() => dismissToast(tip), 4200);
      },
    });
  } catch (err) {
    updateToast(tip, err.message, 'error');
    setTimeout(() => dismissToast(tip), 4200);
  }
}

async function openReport(kind, period) {
  openModal(`<div class="modal-pad"><div class="skeleton sk-line" style="width:34%"></div><div class="skeleton sk-title"></div><div class="skeleton sk-p"></div><div class="skeleton sk-p"></div></div>`, 'wide');
  try {
    const data = await api(`/api/report?kind=${encodeURIComponent(kind)}&period=${encodeURIComponent(period)}`);
    const meta = data.meta || {};
    const labels = { monthly: '月报', weekly: '周报', yearly: '年报' };
    openModal(`<div class="modal-pad">
      <div class="reader-head">
        <div class="rh-copy" style="width:100%">
          <div class="meta-note">${esc(labels[kind] || kind)} · ${esc(period)}</div>
          <h2>${esc((meta.extra || {}).title || `${labels[kind] || '报告'} · ${period}`)}</h2>
          <div class="rh-meta">
            ${meta.mood_score ? `<span class="mood-pin"><span class="mood-dot" style="--mood-color:${moodPalette(meta.mood_score).color}"></span>平均心情 ${meta.mood_score}/5</span>` : ''}
            <span class="tag">${meta.extra && meta.extra.source === 'llm' ? '大模型叙事' : '离线叙事'}</span>
            <span class="tag">${fmtDateTime(meta.created_ts)}</span>
          </div>
          <div class="reader-actions">
            <a class="btn small ghost" href="/api/report/raw?kind=${encodeURIComponent(kind)}&period=${encodeURIComponent(period)}">${icon('download')}下载 .md</a>
            ${meta.sharecard_url ? `<a class="btn small ghost" href="${esc(meta.sharecard_url)}" target="_blank" rel="noopener">${icon('download')}分享卡</a>` : ''}
            <button class="btn small quiet" type="button" data-print>打印</button>
          </div>
        </div>
      </div>
      <article class="journal-content">${data.html || '<p class="muted">这份报告还没有内容。</p>'}</article>
    </div>`, 'wide');
    const printBtn = $('[data-print]', modalRoot);
    if (printBtn) printBtn.addEventListener('click', () => window.print());
  } catch (err) {
    openModal(`<div class="modal-pad"><div class="empty"><div class="glyph">卷</div><h3>暂时翻不开</h3><p>${esc(err.message)}</p></div></div>`, 'narrow');
  }
}

/* =========================================================
   洞察
   ========================================================= */
async function renderInsights(seq) {
  const data = await api(`/api/insights?days=${state.insightsDays}`);
  if (seq !== renderSeq) return;
  const summary = data.summary || {};
  const weather = data.weather || {};
  setSub(`洞察 · 最近 ${state.insightsDays} 天 · 只看趋势，不评价生活`);

  const ranges = [7, 30, 90, 365];
  const weatherBlock = (weather.rainy_days || weather.clear_days)
    ? `<div class="grid g2" style="gap:12px">
        <div class="insight-stat" style="border:0;background:var(--paper-raised)"><span>雨天 · ${weather.rainy_days || 0} 天</span><b>${weather.rain_active_avg != null ? Math.round(weather.rain_active_avg / 60) : '—'}<small style="font-family:var(--sans);font-size:11px;color:var(--muted)"> 分钟/天</small></b><small>雨天平均活跃</small></div>
        <div class="insight-stat" style="border:0;background:var(--paper-raised)"><span>晴天 · ${weather.clear_days || 0} 天</span><b>${weather.clear_active_avg != null ? Math.round(weather.clear_active_avg / 60) : '—'}<small style="font-family:var(--sans);font-size:11px;color:var(--muted)"> 分钟/天</small></b><small>晴天平均活跃</small></div>
      </div>
      <p style="margin-top:12px;color:var(--muted);font-size:11px;line-height:1.7">心情：雨天 ${weather.rain_mood_avg != null ? weather.rain_mood_avg + '/5' : '—'} · 晴天 ${weather.clear_mood_avg != null ? weather.clear_mood_avg + '/5' : '—'}</p>`
    : '<div class="empty" style="min-height:120px;border:0"><p>再攒几天天气，就能看出雨天与晴天的细微差别。</p></div>';

  const records = (data.records || []).map((record) => `<div class="record"><span class="ico">${record.icon || '·'}</span><div style="min-width:0"><b>${esc(record.label)} · ${esc(record.value)}</b><span>${esc(record.detail || '')}</span></div></div>`).join('');

  view.innerHTML = `
    <div class="page-head">
      <div><h1>时间留下的纹理</h1><div class="sub">${esc((data.range || {}).start || '')} — ${esc((data.range || {}).end || '')} · ${summary.days_active || 0}/${summary.days_total || 0} 天有痕迹</div></div>
      <div class="spacer"></div>
      <div class="page-head-actions"><div class="segmented" id="rangeTabs" role="group" aria-label="选择时间范围">${ranges.map((n) => `<button type="button" data-days="${n}" class="${state.insightsDays === n ? 'active' : ''}" aria-pressed="${state.insightsDays === n}">${n} 天</button>`).join('')}</div></div>
    </div>

    <div class="insight-stats">
      <div class="insight-stat"><span>屏幕前总时长</span><b>${summary.active_hours || 0}<small style="font-family:var(--sans);font-size:11px;color:var(--muted)"> 小时</small></b><small>日均 ${summary.avg_active_minutes || 0} 分钟</small></div>
      <div class="insight-stat"><span>熬夜的夜晚</span><b>${summary.night_owl_days || 0}<small style="font-family:var(--sans);font-size:11px;color:var(--muted)"> 天</small></b><small>23:30 后还在屏幕前</small></div>
      <div class="insight-stat"><span>平均心情</span><b>${summary.mood_avg != null ? summary.mood_avg : '—'}<small style="font-family:var(--sans);font-size:11px;color:var(--muted)"> /5</small></b><small>${summary.streak_current || 0} 天连续记录</small></div>
      <div class="insight-stat"><span>收集的碎片</span><b>${(summary.screenshots || 0) + (summary.quotes || 0)}<small style="font-family:var(--sans);font-size:11px;color:var(--muted)"> 枚</small></b><small>${summary.screenshots || 0} 张截图 · ${summary.quotes || 0} 条摘抄</small></div>
    </div>

    <section class="panel chart-card" style="margin-bottom:18px">
      <div class="panel-head"><div><h2>最近 ${state.insightsDays} 天的潮汐</h2><div class="sub">活跃与娱乐社交的起伏，圆点是那天的心情</div></div></div>
      ${trendChart(data.trend)}
    </section>

    <div class="split-main">
      <div class="stack">
        <section class="panel panel-pad">
          <div class="panel-head"><div><h2>一周的节奏</h2><div class="sub">按星期平均，看看哪一天最忙</div></div></div>
          ${weekdayBars(data.weekday)}
        </section>
        <section class="panel panel-pad">
          <div class="panel-head"><div><h2>天气与状态</h2><div class="sub">不是因果，只是一点温柔的观察</div></div></div>
          ${weatherBlock}
        </section>
        <section class="ask-box">
          
          <h2 style="margin-top:7px">问问你的这段时间</h2>
          <p>答案只根据本机的统计数据生成。</p>
          <form class="ask-form" id="askForm"><input id="askInput" type="text" placeholder="例如：我最近是不是熬夜太多了？" aria-label="向手账提问" autocomplete="off"><button class="btn" type="submit">${icon('spark')}问一问</button></form>
          <div class="ask-chips">${['我最常在什么时候专注？', '这个月最爱听什么歌？', '我熬夜多吗？', '给我一句建议'].map((q) => `<button type="button" class="ask-chip" data-ask="${esc(q)}">${esc(q)}</button>`).join('')}</div>
          <div id="askAnswer"></div>
        </section>
      </div>

      <aside class="stack">
        <section class="panel panel-pad">
          <div class="panel-head"><div><h2>个人记录</h2></div></div>
          <div class="record-list">${records || '<div class="empty" style="min-height:120px;border:0"><p>记录还太少，再等几天。</p></div>'}</div>
        </section>
        <section class="panel panel-pad">
          <div class="panel-head"><div><h2>反复播放</h2><div class="sub">${summary.music_plays || 0} 段播放 · ${(data.music || {}).songs_count || 0} 首歌</div></div></div>
          <div class="play-list" style="margin-top:0">${((data.music || {}).top || []).slice(0, 8).map((song, i) => `<div class="play-row"><span class="idx">${pad(i + 1)}</span><span class="song">${esc(song.song || '未知')} <em>${esc(song.artist || '')}</em></span><time>${fmtDuration(song.seconds)}</time></div>`).join('') || '<span class="muted" style="font-size:11px">还没有音乐记录</span>'}</div>
        </section>
        <section class="panel panel-pad">
          <div class="panel-head"><div><h2>关键词</h2></div></div>
          <div class="keyword-cloud">${(data.keywords || []).slice(0, 16).map((k) => `<span class="kw">${esc(k.word)} <b>${k.count}</b></span>`).join('') || '<span class="muted" style="font-size:11px">还没有足够的关键词</span>'}</div>
        </section>
      </aside>
    </div>
  `;

  $$('#rangeTabs button').forEach((btn) => btn.addEventListener('click', () => {
    state.insightsDays = Number(btn.dataset.days);
    renderRoute();
  }));
  const form = $('#askForm');
  if (form) form.addEventListener('submit', async (e) => {
    e.preventDefault();
    await askQuestion($('#askInput').value.trim());
  });
  $$('[data-ask]').forEach((btn) => btn.addEventListener('click', () => {
    $('#askInput').value = btn.dataset.ask;
    askQuestion(btn.dataset.ask);
  }));
}

async function askQuestion(question) {
  if (!question) { toast('先写下一个问题吧', 'error'); return; }
  const box = $('#askAnswer');
  box.innerHTML = '<div class="ask-answer"><span class="skeleton sk-line" style="width:70%"></span><span class="skeleton sk-line" style="width:45%"></span></div>';
  try {
    const result = await api('/api/ask', { method: 'POST', body: { question, days: state.insightsDays } });
    box.innerHTML = `<div class="ask-answer">${esc(result.answer)}<span class="ask-meta">${result.mode === 'llm' ? '大模型回答' : '离线规则回答'} · 依据最近 ${result.days || state.insightsDays} 天的数据</span></div>`;
  } catch (err) {
    box.innerHTML = `<div class="ask-answer">${esc(err.message)}</div>`;
  }
}

/* =========================================================
   代理：上下文 / 记忆 / 工具 / 权限
   ========================================================= */
function agentResultHtml(result) {
  const text = esc(result.answer || result.error || '代理没有留下回答。').replace(/\n/g, '<br>');
  const steps = (result.steps || []).map((step) => {
    const ok = step.status === 'ok';
    const symbol = ok ? '✓' : step.status === 'denied' ? '·' : '!';
    const detail = ok ? step.result : (step.error || '');
    return `<div class="agent-step ${ok ? 'ok' : 'warn'}"><span class="agent-step-icon">${symbol}</span><span class="agent-step-tool">${esc(step.tool)}</span><span class="agent-step-text">${esc(detail || '')}</span></div>`;
  }).join('');
  return `<div class="agent-run">
    <div class="agent-answer">${text}</div>
    ${steps ? `<details class="agent-trace"><summary>${(result.steps || []).length} 次工具调用 · ${esc(result.mode || '')}</summary>${steps}</details>` : ''}
    <div class="agent-foot">${result.status === 'ok' ? '完成' : esc(result.status || '')} · 会话 ${esc(result.session_id || '—')}</div>
  </div>`;
}

async function renderAgent(seq) {
  const [data, memoryData] = await Promise.all([
    api('/api/status'),
    api('/api/agent/memory').catch(() => ({ memories: [] })),
  ]);
  if (seq !== renderSeq) return;
  state.status = data;
  const cfg = data.config || {};
  const agentCfg = cfg.agent || {};
  const llm = data.llm || {};
  const memories = (memoryData && memoryData.memories) || [];
  const mode = agentCfg.mode || 'assistant';
  const backend = agentCfg.backend || 'builtin';
  const ready = typeof agentCfg.ready === 'boolean' ? agentCfg.ready : !!llm.ready;
  setSub(`代理 · ${backend === 'claude-code' ? 'Claude Code' : '内置后端'} · 上下文 / 记忆 / 工具 / 权限`);

  view.innerHTML = `
    <div class="page-head">
      <div>
        
        <h1>浮生代理</h1>
        <p>它能看到你的统计与手账，能调用工具、读写记忆、生成封面与旋律。当前后端 ${backend === 'claude-code' ? '<code>Claude Code</code>' : '<code>内置</code>'}：${backend === 'claude-code' ? 'Claude Code 负责规划与工具循环，只放行本项目的命令行。' : '模型只拿到工具说明，真正的执行与权限检查都在本机。'}</p>
      </div>
      <div class="page-head-actions">
        <a class="btn quiet" href="#/settings">${icon('settings')}权限设置</a>
      </div>
    </div>

    <section class="agent-shell">
      <div class="panel panel-pad agent-main">
        <div class="agent-status-row">
          <span class="tag ${ready ? 'accent' : ''}">${ready ? (backend === 'claude-code' ? 'Claude Code 就绪' : '大模型就绪') : (backend === 'claude-code' ? 'Claude Code 不可用' : '需要配置大模型')}</span>
          <span class="tag">后端 ${backend === 'claude-code' ? 'Claude Code' : '内置'}</span>
          <span class="tag">模式 ${mode === 'readonly' ? '只读' : mode === 'assistant' ? '助手' : '自主'}</span>
          <span class="tag">记忆 ${agentCfg.memory === false ? '关闭' : '开启'}</span>
          ${agentCfg.autonomous_daily ? '<span class="tag accent">夜间自主</span>' : ''}
          <span class="muted" style="margin-left:auto;font-size:11px">最多 ${Number(agentCfg.max_steps || 8)} 步工具调用</span>
        </div>
        <div class="agent-lane" id="agentLane">
          ${ready ? `<div class="agent-welcome">
            <div class="glyph">浮</div>
            <h3>今天想让代理做什么？</h3>
            <p>它可以先看数据，再决定生成什么。比如：</p>
            <div class="agent-examples">
              <button type="button" data-agent-example="复盘今天，生成手账、封面和一段旋律。">复盘今天，生成手账、封面和旋律</button>
              <button type="button" data-agent-example="看看我最近一周的状态，告诉我熬夜和专注的情况。">看看最近一周的作息</button>
              <button type="button" data-agent-example="记住：我喜欢安静的环境音，封面偏爱低饱和的蓝灰色。">记住我的偏好</button>
            </div>
          </div>` : `<div class="agent-empty" style="margin:auto">${backend === 'claude-code' ? '找不到本机 claude 命令。安装并登录 Claude Code，或在设置里切回内置后端。' : '代理需要文本大模型才能规划与调用工具。去 <a href="#/settings">设置 → 大模型叙事</a> 填写模型与 Key；离线叙事仍可写手账，但不能自主调用工具。'}</div>`}
        </div>
        <form class="agent-form" id="agentForm">
          <textarea id="agentTask" rows="3" placeholder="用一句话描述任务。代理会自己决定调用哪些工具。" ${ready ? '' : 'disabled'}></textarea>
          <div class="agent-controls">
            <label class="agent-check"><input type="checkbox" id="agentWrite" ${mode === 'autonomous' ? 'checked disabled' : ''}> 允许写入 / 生成媒体</label>
            <select id="agentMode">
              <option value="readonly" ${mode === 'readonly' ? 'selected' : ''}>只读</option>
              <option value="assistant" ${mode === 'assistant' ? 'selected' : ''}>助手（写入需勾选）</option>
              <option value="autonomous" ${mode === 'autonomous' ? 'selected' : ''}>自主</option>
            </select>
            <span class="spacer"></span>
            <button class="btn" type="submit" ${ready ? '' : 'disabled'}>${icon('spark')}让代理开始</button>
          </div>
        </form>
      </div>

      <aside class="stack">
        <section class="panel panel-pad">
          <div class="panel-head"><div><h2>它能做什么</h2></div></div>
          <div class="agent-tool-list">
            <div><b>读</b><span>日统计、手账、搜索、音乐、天气、胶囊</span></div>
            <div><b>写</b><span>手账、封面、环境音乐、月 / 周 / 年报</span></div>
            <div><b>记</b><span>长期偏好、习惯、目标；按需检索</span></div>
            <div><b>守</b><span>只读 / 助手 / 自主三档权限；审计留痕</span></div>
          </div>
        </section>
        <section class="panel panel-pad">
          <div class="panel-head"><div><h2>长期记忆</h2><div class="sub">${memories.length ? memories.length + ' 条' : '还没有记忆'}</div></div></div>
          ${memories.length ? `<div class="agent-memory-list">${memories.slice(0, 6).map((m) => `<div><span>${esc(m.kind || 'fact')}</span><p>${esc(m.text || '')}</p></div>`).join('')}</div>` : '<p class="agent-note">让代理记住一个长期偏好，比如「我喜欢安静的环境音」。</p>'}
        </section>
        <section class="panel panel-pad">
          <div class="panel-head"><div><h2>边界</h2></div></div>
          <p class="agent-note">代理不能执行 shell、不能访问网络、不能读写工具范围之外的文件。所有写入都会先经过权限判断，并记录在本机的运行记录里。记忆只存长期有用的偏好，不存密码、Key 与一次性数据。</p>
        </section>
        <section class="panel panel-pad">
          <div class="panel-head"><div><h2>对话</h2></div></div>
          <div class="agent-session">${state.agentSession ? `当前会话 <code>${esc(state.agentSession)}</code>` : '下一次任务会新建一个会话'}</div>
          <button class="btn quiet small" type="button" id="agentNewSession">开始新会话</button>
        </section>
      </aside>
    </section>
  `;

  const modeSelect = $('#agentMode');
  const writeBox = $('#agentWrite');
  const syncMode = () => {
    if (!modeSelect || !writeBox) return;
    if (modeSelect.value === 'readonly') {
      writeBox.checked = false;
      writeBox.disabled = true;
    } else if (modeSelect.value === 'autonomous') {
      writeBox.checked = true;
      writeBox.disabled = true;
    } else {
      writeBox.disabled = false;
    }
  };
  if (modeSelect) modeSelect.addEventListener('change', syncMode);
  syncMode();

  $$('[data-agent-example]').forEach((btn) => btn.addEventListener('click', () => {
    const input = $('#agentTask');
    if (input) { input.value = btn.dataset.agentExample; input.focus(); }
  }));

  const form = $('#agentForm');
  if (form) form.addEventListener('submit', async (event) => {
    event.preventDefault();
    const task = $('#agentTask').value.trim();
    if (!task) { toast('先写一句任务吧', 'error'); return; }
    const modeValue = modeSelect.value;
    const allowWrite = modeValue === 'autonomous' || (modeValue === 'assistant' && writeBox.checked);
    await runAgentTask(task, modeValue, allowWrite);
  });

  const newSession = $('#agentNewSession');
  if (newSession) newSession.addEventListener('click', () => {
    state.agentSession = '';
    try { localStorage.removeItem('fs-agent-session'); } catch (_) {}
    toast('下一次任务会开始新会话', 'ok');
    renderRoute();
  });
}

async function runAgentTask(task, mode, allowWrite) {
  const lane = $('#agentLane');
  const button = $('#agentForm button[type="submit"]');
  if (!lane) return;
  const welcome = $('.agent-welcome', lane);
  if (welcome) welcome.remove();
  lane.insertAdjacentHTML('beforeend', `<div class="agent-user">${esc(task)}</div>`);
  const progressId = `agentProgress${Date.now()}`;
  lane.insertAdjacentHTML('beforeend', `<div class="agent-progress" id="${progressId}">代理正在阅读上下文…</div>`);
  const progress = $(`#${progressId}`);
  if (button) { button.disabled = true; button.classList.add('loading'); }
  lane.scrollTop = lane.scrollHeight;
  try {
    const result = await api('/api/agent/run', {
      method: 'POST',
      body: { task, mode, allow_write: allowWrite, session_id: state.agentSession || undefined },
    });
    pollJob(result.job_id, {
      onProgress(job) {
        if (progress) progress.textContent = job.message || '代理正在思考…';
        lane.scrollTop = lane.scrollHeight;
      },
      onDone(job) {
        if (progress) progress.remove();
        const data = job.result || {};
        if (data.session_id) {
          state.agentSession = data.session_id;
          try { localStorage.setItem('fs-agent-session', data.session_id); } catch (_) {}
        }
        lane.insertAdjacentHTML('beforeend', agentResultHtml(data));
        lane.scrollTop = lane.scrollHeight;
        if (button) { button.disabled = false; button.classList.remove('loading'); }
        const input = $('#agentTask');
        if (input) input.value = '';
      },
      onError(job) {
        if (progress) progress.innerHTML = `<span class="agent-error">${esc(job.error || '代理运行失败')}</span>`;
        if (button) { button.disabled = false; button.classList.remove('loading'); }
      },
    });
  } catch (err) {
    if (progress) progress.innerHTML = `<span class="agent-error">${esc(err.message)}</span>`;
    if (button) { button.disabled = false; button.classList.remove('loading'); }
  }
}

/* =========================================================
   花园：摘抄、徽章、时间胶囊
   ========================================================= */
async function renderGarden(seq) {
  const [badgesData, quotesData, capsulesData] = await Promise.all([
    api('/api/achievements'),
    api('/api/quotes?limit=120&days=365'),
    api('/api/capsules'),
  ]);
  if (seq !== renderSeq) return;
  const badges = badgesData.badges || [];
  const quotes = quotesData.quotes || [];
  const capsules = capsulesData.capsules || [];
  const earned = badges.filter((b) => b.earned).length;
  setSub(`花园 · ${quotes.length} 句话 · ${earned}/${badges.length} 枚徽章 · ${capsules.length} 枚胶囊`);

  const filtered = state.quoteFilter === 'all' ? quotes : quotes.filter((q) => q.kind === state.quoteFilter);
  const wall = filtered.map((quote) => `
    <article class="wall-quote" data-copy="${esc(quote.text)}" tabindex="0" role="button" aria-label="复制这句话">
      <span class="pin">${icon('quote')}</span>
      <p>${esc(quote.text)}</p>
      <footer><span class="kind">${quote.kind === 'journal' ? '手账一句' : '复制摘抄'}</span><span>${esc(quote.day || '')}</span>${quote.mood ? `<span>· ${esc(quote.mood)}</span>` : ''}</footer>
    </article>`).join('');

  const badgeCards = badges.map((badge) => `<div class="badge ${badge.earned ? '' : 'locked'}">
    <div class="medal">${badge.earned ? (badge.icon || '✦') : '·'}</div>
    <b>${esc(badge.name)}</b>
    <span>${esc(badge.desc)}</span>
    ${badge.earned ? `<time>${badge.earned_ts ? fmtDateTime(badge.earned_ts).slice(0, 10) + ' 解锁' : '已解锁'}</time>` : `<div class="progress"><i style="width:${badge.progress || 0}%"></i></div><time>${badge.current_display}/${badge.target_display}${esc(badge.unit || '')}</time>`}
  </div>`).join('');

  const capsuleItems = capsules.map((capsule) => {
    const due = capsule.is_due;
    const opened = capsule.opened;
    const cls = opened ? 'opened' : due ? 'due' : 'locked';
    return `<div class="capsule ${cls}">
      <div class="capsule-head"><strong>${opened ? '已经打开' : due ? '今天可以开启' : '留给未来'}</strong><span>开启日 ${esc(capsule.open_day)} · 写于 ${fmtDateTime(capsule.created_ts).slice(0, 10)}</span>${opened ? '<span class="tag">已读</span>' : due ? '<span class="tag accent">到期</span>' : `<span class="tag">${icon('lock')}</span>`}</div>
      ${opened || due ? `<div class="capsule-content">${esc(capsule.content)}</div>` : '<div class="capsule-content">内容会在开启那天显形 · 现在先保密</div>'}
      ${due ? `<div class="capsule-actions"><button class="btn small" type="button" data-open-capsule="${capsule.id}">${icon('spark')}打开胶囊</button></div>` : ''}
    </div>`;
  }).join('');

  view.innerHTML = `
    <div class="page-head">
      <div><h1>浮生花园</h1><div class="sub">一些抄下来的话、一些被看见的努力，还有几枚寄给未来的胶囊</div></div>
      <div class="spacer"></div>
      <div class="page-head-actions"><button class="btn small" type="button" id="newCapsule">${icon('plus')}埋一枚时间胶囊</button></div>
    </div>

    <section class="panel panel-pad" style="margin-bottom:18px">
      <div class="panel-head">
        <div><h2>抄下来的光</h2><div class="sub">点击任意一张卡片，可以把它重新抄进剪贴板</div></div>
        <div class="spacer"></div>
        <div class="segmented" id="quoteTabs">
          <button type="button" data-filter="all" class="${state.quoteFilter === 'all' ? 'active' : ''}">全部</button>
          <button type="button" data-filter="clipboard" class="${state.quoteFilter === 'clipboard' ? 'active' : ''}">摘抄</button>
          <button type="button" data-filter="journal" class="${state.quoteFilter === 'journal' ? 'active' : ''}">手账一句</button>
        </div>
      </div>
      ${wall ? `<div class="quote-wall">${wall}</div>` : `<div class="empty"><div class="glyph">“</div><h3>墙还空着</h3><p>复制一句喜欢的诗或句子，它会自己贴到这里。</p></div>`}
    </section>

    <section class="panel panel-pad" style="margin-bottom:18px">
      <div class="panel-head"><div><h2>被看见的努力</h2><div class="sub">${earned} / ${badges.length} 枚已经点亮 · 不追也没关系，它们只是路标</div></div></div>
      <div class="badge-grid">${badgeCards || '<div class="empty"><p>徽章正在路上。</p></div>'}</div>
    </section>

    <section class="panel panel-pad">
      <div class="panel-head"><div><h2>写给未来</h2><div class="sub">把一句话埋进未来的某一天</div></div><div class="spacer"></div><span class="tag">${capsules.length} 枚</span></div>
      ${capsuleItems ? `<div class="capsule-timeline">${capsuleItems}</div>` : `<div class="empty"><div class="glyph">寄</div><h3>还没有埋下胶囊</h3><p>写给一年后的自己一句话。到那天，手账会替你打开。</p><button class="btn small" type="button" id="newCapsuleEmpty">埋下第一枚</button></div>`}
    </section>
  `;

  $$('#quoteTabs button').forEach((btn) => btn.addEventListener('click', () => {
    state.quoteFilter = btn.dataset.filter;
    renderRoute();
  }));
  const newBtn = $('#newCapsule');
  const newEmpty = $('#newCapsuleEmpty');
  if (newBtn) newBtn.addEventListener('click', openCapsuleForm);
  if (newEmpty) newEmpty.addEventListener('click', openCapsuleForm);
}

function openCapsuleForm() {
  const nextYear = new Date();
  nextYear.setFullYear(nextYear.getFullYear() + 1);
  const defaultDay = dateKey(nextYear);
  openModal(`<div class="modal-pad">
    
    <h2 style="margin-top:8px;font-size:24px">埋一枚时间胶囊</h2>
    <p class="muted" style="font-size:11.5px;margin-top:5px">写下此刻想对未来的自己说的话。到开启日之前，内容会被好好藏起来。</p>
    <form id="capsuleForm" style="margin-top:18px">
      <div class="field"><label for="capsuleText">胶囊内容</label><textarea id="capsuleText" placeholder="今天的你，想对未来的你说些什么？" maxlength="2000" required></textarea></div>
      <div class="field" style="margin-top:12px"><label for="capsuleDay">开启日期</label><input id="capsuleDay" type="date" value="${defaultDay}" min="${dateKey(new Date(Date.now() + 86400000))}" required><span class="help">至少要在明天之后。</span></div>
      <div class="settings-actions"><button class="btn" type="submit">${icon('clock')}埋进时间里</button><button class="btn ghost" type="button" data-close>再想想</button></div>
    </form>
  </div>`, 'narrow');
  const form = $('#capsuleForm', modalRoot);
  if (form) form.addEventListener('submit', async (e) => {
    e.preventDefault();
    const content = $('#capsuleText', modalRoot).value.trim();
    const openDay = $('#capsuleDay', modalRoot).value;
    try {
      await api('/api/capsule/create', { method: 'POST', body: { content, open_day: openDay } });
      closeModal();
      toast('胶囊已经埋进时间里', 'ok');
      if (state.route === 'garden') renderRoute();
    } catch (err) {
      toast(err.message, 'error');
    }
  });
}

async function openCapsuleNow(id) {
  try {
    const result = await api('/api/capsule/open', { method: 'POST', body: { id: Number(id) } });
    openModal(`<div class="modal-pad" style="text-align:center">
      <div style="font-size:42px;line-height:1;margin:10px 0 14px">✦</div>
      <div class="meta-note">时间胶囊 · ${esc(result.open_day)}</div>
      <p class="serif" style="margin-top:16px;font-size:16px;line-height:2;white-space:pre-line">${esc(result.content)}</p>
      <div class="settings-actions" style="justify-content:center"><button class="btn small" type="button" data-close>收好这句话</button></div>
    </div>`, 'narrow');
    if (state.route === 'garden') renderRoute();
  } catch (err) {
    toast(err.message, 'error');
  }
}

/* =========================================================
   设置
   ========================================================= */
function field(label, name, value, opts = {}) {
  const { type = 'text', placeholder = '', help = '', full = false, min, max, step } = opts;
  return `<div class="field ${full ? 'full' : ''}"><label for="f-${name}">${esc(label)}</label>
    <input id="f-${name}" name="${name}" type="${type}" value="${esc(value ?? '')}" placeholder="${esc(placeholder)}" ${min != null ? `min="${min}"` : ''} ${max != null ? `max="${max}"` : ''} ${step != null ? `step="${step}"` : ''}>
    ${help ? `<span class="help">${help}</span>` : ''}</div>`;
}
function selectField(label, name, value, options, help = '') {
  return `<div class="field"><label for="f-${name}">${esc(label)}</label><select id="f-${name}" name="${name}">${options.map(([val, text]) => `<option value="${esc(val)}" ${String(value) === String(val) ? 'selected' : ''}>${esc(text)}</option>`).join('')}</select>${help ? `<span class="help">${esc(help)}</span>` : ''}</div>`;
}
function toggle(label, name, checked, desc) {
  return `<div class="toggle-row"><div class="toggle-copy"><b id="t-${name}">${esc(label)}</b><span>${esc(desc || '')}</span></div><label class="switch"><input type="checkbox" name="${name}" aria-labelledby="t-${name}" ${checked ? 'checked' : ''}><i></i></label></div>`;
}

async function renderSettings(seq) {
  const [data, status] = await Promise.all([api('/api/settings'), api('/api/status')]);
  if (seq !== renderSeq) return;
  const c = data.config;
  const sched = c.schedule || {};
  const features = c.features || {};
  const collect = c.collect || {};
  const ai = c.ai || {};
  const image = c.image || {};
  const agent = c.agent || {};
  const storage = c.storage || {};
  const db = status.database || {};
  const counts = db.counts || {};
  const heartbeats = status.heartbeats || {};
  state.settings = c;
  setSub('设置 · 所有配置都在本地 config.json');

  const hbRows = ['activity', 'window', 'music', 'scheduler'].map((key) => {
    const hb = heartbeats[key];
    const online = hb && hb.online;
    return `<div class="diag-row"><span class="dot" style="${online ? '' : 'background:var(--faint);box-shadow:none'}"></span><span>${esc({ activity: '活动采集', window: '窗口采集', music: '音乐采集', scheduler: '调度器' }[key])}</span><b>${online ? '运行中' : '休息中'}</b></div>`;
  }).join('');

  view.innerHTML = `
    <div class="page-head">
      <div><h1>把手账调成你的样子</h1><div class="sub">改完保存即刻生效 · API Key 只留在本机</div></div>
      <div class="spacer"></div>
      <div class="page-head-actions"><button class="btn small ghost" type="button" id="viewLogs">${icon('book')}查看日志</button><button class="btn small ghost" type="button" id="clearCache">${icon('refresh')}清缓存</button></div>
    </div>

    <form id="settingsForm" class="settings-grid">
      <section class="panel settings-panel">
        <h2>关于你</h2>
        <div class="desc">手账里会用这个称呼和你说话。</div>
        <div class="form-grid">
          ${field('称呼', 'app.nickname', c.app.nickname, { placeholder: '你' })}
          ${field('城市', 'user.city', c.user.city, { placeholder: '例如：杭州' })}
          ${field('纬度', 'user.lat', c.user.lat, { type: 'number', step: '0.0001', help: '用于本地天气，可在网上查城市的经纬度' })}
          ${field('经度', 'user.lon', c.user.lon, { type: 'number', step: '0.0001' })}
        </div>
      </section>

      <section class="panel settings-panel">
        <h2>自动时刻</h2>
        <div class="desc">到点后调度器会在后台悄悄完成。</div>
        <div class="form-grid">
          ${field('每日手账', 'schedule.daily_time', sched.daily_time, { type: 'time' })}
          ${field('天气更新', 'schedule.weather_time', sched.weather_time, { type: 'time' })}
          ${field('月报日期', 'schedule.monthly_day', sched.monthly_day, { type: 'number', min: 1, max: 28, help: '每月几号生成上个月的月报' })}
          ${field('月报时间', 'schedule.monthly_time', sched.monthly_time, { type: 'time' })}
          ${field('周报时间', 'schedule.weekly_time', sched.weekly_time, { type: 'time', help: '周日晚上生成当周周报' })}
          ${field('熬夜提醒', 'schedule.night_reminder_time', sched.night_reminder_time, { type: 'time' })}
          ${field('久坐提醒（分钟）', 'schedule.sit_reminder_minutes', sched.sit_reminder_minutes, { type: 'number', min: 0, max: 240, help: '0 表示关闭' })}
        </div>
        <div style="margin-top:8px">
          ${toggle('周日生成周报', 'schedule.weekly_report', sched.weekly_report, '周日 21:00 后汇总这一周')}
          ${toggle('年初生成年报', 'schedule.yearly_report', sched.yearly_report, '每年 1 月上旬汇总上一年')}
          ${toggle('熬夜提醒', 'schedule.night_reminder', sched.night_reminder, '23:40 如果还在电脑前，轻轻提醒一句')}
        </div>
      </section>

      <section class="panel settings-panel">
        <h2>大模型叙事</h2>
        <div class="desc">不配置也能用：内置离线叙事引擎会写出有温度的中文手账。</div>
        <div class="form-grid">
          ${selectField('提供商', 'ai.provider', ai.provider, [['offline', '离线叙事（无需 Key）'], ['openai', 'OpenAI 兼容接口'], ['anthropic', 'Anthropic']])}
          ${field('模型', 'ai.model', ai.model, { placeholder: '例如：claude-sonnet-5-5' })}
          ${field('接口地址', 'ai.base_url', ai.base_url, { placeholder: 'https://api.openai.com/v1 或本地 Ollama', full: true })}
          ${field('API Key', 'ai.api_key', '', { type: 'password', placeholder: ai.key_set ? '已设置 · 留空则保持不变' : '粘贴你的 Key', help: ai.key_set ? `<span class="key-state">已保存在本机 config.json</span>` : '只写入本地配置文件，不会发到别处' })}
          ${field('温度', 'ai.temperature', ai.temperature, { type: 'number', min: 0, max: 2, step: 0.05, help: '越高越随性，0.8 - 1.0 比较合适' })}
        </div>
      </section>

      <section class="panel settings-panel">
        <h2>心情封面</h2>
        <div class="desc">每天生成一张封面，存进手账的 covers 文件夹。</div>
        <div class="form-grid">
          ${selectField('生图方式', 'image.provider', image.provider, [['agent', '创作代理 · 同一文本模型写画面谱（本地渲染）'], ['procedural', '本地程序化插画（离线）'], ['pollinations', 'Pollinations（免费，无需 Key）'], ['openai', 'OpenAI 生图']])}
          ${field('生图模型', 'image.model', image.model, { placeholder: '例如：gpt-image-1' })}
          ${field('生图接口', 'image.base_url', image.base_url, { placeholder: '留空使用默认地址', full: true })}
          ${field('生图 Key', 'image.api_key', '', { type: 'password', placeholder: image.key_set ? '已设置 · 留空则保持不变' : '可选' })}
        </div>
      </section>

      <section class="panel settings-panel">
        <h2>本地代理</h2>
        <div class="desc">代理负责规划任务、调用工具、读写记忆。内置后端零依赖；Claude Code 后端把任务交给本机成熟 harness。</div>
        <div class="form-grid">
          ${selectField('运行后端', 'agent.backend', agent.backend, [['builtin', '内置（零依赖，离线兜底）'], ['claude-code', 'Claude Code（本机 CLI）']], 'Claude Code 后端需已安装并登录；shell 仅放行 python -m auto_journal。')}
          ${selectField('默认权限', 'agent.mode', agent.mode, [['readonly', '只读'], ['assistant', '助手（写入需确认）'], ['autonomous', '自主（权限内直接写入）']])}
          ${field('最大工具步数', 'agent.max_steps', agent.max_steps, { type: 'number', min: 1, max: 24 })}
          ${field('Claude 命令', 'agent.claude_command', agent.claude_command, { placeholder: 'claude', help: '默认从 PATH 查找' })}
          ${field('Claude 模型', 'agent.claude_model', agent.claude_model, { placeholder: '留空使用 CLI 默认' })}
          ${field('Claude 超时（秒）', 'agent.claude_timeout', agent.claude_timeout, { type: 'number', min: 60, max: 3600 })}
          ${field('Claude 预算（USD）', 'agent.claude_max_budget_usd', agent.claude_max_budget_usd, { type: 'number', min: 0, step: 0.01, help: '0 表示不限制；每次运行的成本上限' })}
        </div>
        <div style="margin-top:8px">
          ${toggle('写入前确认', 'agent.confirm_write', agent.confirm_write, '助手模式下，生成手账 / 封面 / 音频前先询问')}
          ${toggle('长期记忆', 'agent.memory', agent.memory, '只保存长期偏好、习惯与目标，不保存密码与一次性数据')}
          ${toggle('启用代理', 'agent.enabled', agent.enabled, '关闭后网页与命令行仍可手动指定模式运行')}
          ${toggle('夜间自主手账', 'agent.autonomous_daily', agent.autonomous_daily, '到每日生成时间，让代理自主完成文字、封面与旋律；失败自动回退固定流水线')}
          ${toggle('生成后通知', 'features.journal_notify', features.journal_notify, '每晚手账写好时弹一条 Windows 通知')}
        </div>
      </section>

      <section class="panel settings-panel full">
        <h2>采集与隐私</h2>
        <div class="desc">只采集窗口、时长、音乐、截图目录与剪贴板文字。按下键盘时只计数，不记录按了什么键。</div>
        <div class="form-grid">
          ${field('空闲阈值（秒）', 'collect.idle_threshold', collect.idle_threshold, { type: 'number', min: 10, max: 3600, help: '超过这个时间没有输入，就算在摸鱼/离开' })}
          ${field('剪贴板最短字数', 'collect.clipboard_min_chars', collect.clipboard_min_chars, { type: 'number', min: 1, max: 5000 })}
          ${field('剪贴板最长字数', 'collect.clipboard_max_chars', collect.clipboard_max_chars, { type: 'number', min: 1, max: 5000 })}
          ${field('数据保留天数', 'storage.keep_days', storage.keep_days, { type: 'number', min: 0, max: 3650, help: '0 表示永久保留；手账与报告永远保留' })}
          <div class="field full"><label for="f-collect.blocked_apps">完全屏蔽的应用（每行一个）</label><textarea id="f-collect.blocked_apps" name="collect.blocked_apps" placeholder="例如：银行客户端">${esc((collect.blocked_apps || []).join('\n'))}</textarea><span class="help">这些应用出现时，窗口与音乐都不会记录。</span></div>
          <div class="field full"><label for="f-collect.private_apps">隐私应用（只记时长）</label><textarea id="f-collect.private_apps" name="collect.private_apps" placeholder="例如：微信、私人聊天">${esc((collect.private_apps || []).join('\n'))}</textarea><span class="help">只记录停留时长，不保存标题与具体内容。</span></div>
          <div class="field full"><label for="f-collect.blocked_title_keywords">标题屏蔽词（每行一个）</label><textarea id="f-collect.blocked_title_keywords" name="collect.blocked_title_keywords" placeholder="例如：工资、体检、密码">${esc((collect.blocked_title_keywords || []).join('\n'))}</textarea><span class="help">窗口标题包含这些词时，整个窗口都会被跳过。</span></div>
          <div class="field full"><label for="f-collect.screenshot_dirs">截图目录（每行一个）</label><textarea id="f-collect.screenshot_dirs" name="collect.screenshot_dirs" placeholder="留空自动使用系统图片文件夹">${esc((collect.screenshot_dirs || []).join('\n'))}</textarea></div>
        </div>
        <div style="margin-top:10px">
          ${toggle('收集剪贴板好句', 'collect.clipboard', collect.clipboard, '自动过滤密码、链接、手机号等敏感内容；重启后生效')}
          ${toggle('键盘计数', 'collect.keyboard_counter', collect.keyboard_counter, '只数按键次数，用于估算打字时长；重启后生效')}
        </div>
      </section>

      <section class="panel settings-panel">
        <h2>温柔的小动作</h2>
        <div class="desc">可以全部关掉，不影响手账生成。</div>
        <div>
          ${toggle('朗读手账', 'features.tts', features.tts, '写完手账后，用系统语音读给你听')}
          ${toggle('把封面设为壁纸', 'features.wallpaper', features.wallpaper, '每天换一张自己生成的心情插画')}
          ${toggle('徽章结算', 'features.achievements', features.achievements, '在花园里点亮一些路标')}
          ${toggle('分享卡', 'features.share_card', features.share_card, '月报生成一张 1080×1440 的 SVG 卡片')}
          ${toggle('时间胶囊', 'features.time_capsule', features.time_capsule, '年报时自动埋下一枚给未来的胶囊')}
          ${toggle('每日心情旋律', 'features.daily_soundtrack', features.daily_soundtrack, '用同一个文本模型写音乐谱，本地合成一段 20-40 秒环境音')}
        </div>
      </section>

      <section class="panel settings-panel">
        <h2>本机状态</h2>
        <div class="desc">数据只写在这台电脑上，Web 只监听 ${esc((c.web || {}).host || '127.0.0.1')}。</div>
        <div class="diag-list">
          <div class="diag-row"><span>版本</span><b>${esc(status.app.version)}</b></div>
          <div class="diag-row"><span>数据库</span><b>${(db.size / 1024 / 1024).toFixed(1)} MB</b></div>
          <div class="diag-row"><span>活跃分钟 / 手账</span><b>${counts.activity_minutes || 0} / ${counts.journals || 0}</b></div>
          <div class="diag-row"><span>截图 / 摘抄</span><b>${counts.screenshots || 0} / ${counts.clipboard_items || 0}</b></div>
          ${hbRows}
        </div>
        <div class="form-grid" style="margin-top:12px">
          <div class="field full"><label>数据目录</label><div class="help" style="font-family:var(--mono);font-size:9.5px;word-break:break-all">${esc((c.storage || {}).data_dir || '')}</div></div>
          <div class="field full"><label>手账目录</label><div class="help" style="font-family:var(--mono);font-size:9.5px;word-break:break-all">${esc((c.storage || {}).journal_dir || '')}</div></div>
        </div>
      </section>

      <div class="full settings-actions">
        <button class="btn" type="submit">${icon('check')}保存设置</button>
        <span class="settings-note" id="settingsNote">配置保存在 config.json，Key 不会显示在页面里。</span>
      </div>
    </form>
  `;

  const form = $('#settingsForm');
  if (form) form.addEventListener('submit', submitSettings);
  const logs = $('#viewLogs');
  if (logs) logs.addEventListener('click', openLogs);
  const clear = $('#clearCache');
  if (clear) clear.addEventListener('click', async () => {
    try { await api('/api/cache/clear', { method: 'POST', body: {} }); toast('界面缓存已经清空', 'ok'); } catch (err) { toast(err.message, 'error'); }
  });
}

function collectSettings() {
  const form = $('#settingsForm');
  if (!form) return {};
  const payload = {};
  const data = new FormData(form);
  for (const [name, raw] of data.entries()) {
    const value = String(raw);
    if (name.endsWith('api_key')) {
      if (value.trim()) payload[name] = value.trim();
      continue;
    }
    if (['collect.blocked_apps', 'collect.private_apps', 'collect.blocked_title_keywords', 'collect.screenshot_dirs'].includes(name)) {
      payload[name] = value.split(/\r?\n/).map((s) => s.trim()).filter(Boolean);
      continue;
    }
    if (name.startsWith('schedule.') && name.endsWith('_time')) { payload[name] = value; continue; }
    if (['schedule.monthly_day', 'schedule.sit_reminder_minutes', 'collect.idle_threshold', 'collect.clipboard_min_chars', 'collect.clipboard_max_chars', 'storage.keep_days', 'ai.temperature', 'agent.max_steps', 'agent.claude_timeout', 'agent.claude_max_budget_usd', 'user.lat', 'user.lon'].includes(name)) {
      payload[name] = Number(value);
      continue;
    }
    if (['schedule.weekly_report', 'schedule.yearly_report', 'schedule.night_reminder', 'features.tts', 'features.wallpaper', 'features.achievements', 'features.share_card', 'features.time_capsule', 'features.daily_soundtrack', 'features.journal_notify', 'agent.confirm_write', 'agent.memory', 'agent.enabled', 'agent.autonomous_daily', 'collect.clipboard', 'collect.keyboard_counter'].includes(name)) {
      payload[name] = form.querySelector(`[name="${name}"]`).checked;
      continue;
    }
    payload[name] = value;
  }
  ['schedule.weekly_report', 'schedule.yearly_report', 'schedule.night_reminder', 'features.tts', 'features.wallpaper', 'features.achievements', 'features.share_card', 'features.time_capsule', 'features.daily_soundtrack', 'features.journal_notify', 'agent.confirm_write', 'agent.memory', 'agent.enabled', 'agent.autonomous_daily', 'collect.clipboard', 'collect.keyboard_counter'].forEach((name) => {
    const input = form.querySelector(`[name="${name}"]`);
    if (input) payload[name] = input.checked;
  });
  return payload;
}

async function submitSettings(event) {
  event.preventDefault();
  const button = event.target.querySelector('button[type="submit"]');
  if (button) button.disabled = true;
  try {
    const result = await api('/api/settings', { method: 'POST', body: collectSettings() });
    const note = $('#settingsNote');
    if (note) note.textContent = `已保存 ${result.saved} 项。${result.restart_required ? '采集开关将在重启后生效。' : ''}`;
    if (result.errors && result.errors.length) toast(result.errors.join('；'), 'error', 6000);
    else toast(result.restart_required ? '设置已保存，部分开关需要重启生效' : '设置已经保存', 'ok');
    if (result.config) state.settings = result.config;
  } catch (err) {
    toast(err.message, 'error', 5000);
  } finally {
    if (button) button.disabled = false;
  }
}

async function openLogs() {
  openModal(`<div class="modal-pad"><h2 style="margin:7px 0 14px;font-size:24px">最近的日志</h2><div class="log-view" id="logView">读取中…</div><div class="settings-actions"><button class="btn small ghost" type="button" id="reloadLogs">${icon('refresh')}刷新</button><span class="settings-note">日志只在本机的 data/logs 里</span></div></div>`, 'wide');
  const load = async () => {
    const box = $('#logView', modalRoot);
    if (!box) return;
    try {
      const data = await api('/api/logs?lines=160');
      box.textContent = data.lines || '还没有日志。';
      box.scrollTop = box.scrollHeight;
    } catch (err) {
      box.textContent = err.message;
    }
  };
  await load();
  const reload = $('#reloadLogs', modalRoot);
  if (reload) reload.addEventListener('click', load);
}

/* =========================================================
   启动
   ========================================================= */
async function boot() {
  initTheme();
  initChrome();
  updateTopbar();
  await loadStatus();
  if (!location.hash) history.replaceState(null, '', '#/today');
  renderRoute();
}

boot();
