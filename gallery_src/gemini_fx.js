/* ══════════════════════════════════════════════════════════════════════
   gemini_fx.js — 画廊共享微交互层（2026-12-20 星辰大海版）
   特点：静时 0 CPU / 零 backdrop-filter / 零光标星尘与 Gemini 图标 / 严守 prefers-reduced-motion。
   能力：
     1. 点击轻水波涟漪（Ripple）
     2. 卡片随视角轻柔 3D 倾斜（若页面已挂载 __nativeCardTilt 则自动跳过）
     3. 收藏星标轻弹反馈（favbtn pop）
     4. 顶栏原创「航星罗盘 / Celestial Astrolabe」徽标
     5. 昼/夜切换圆形扩散坐标记录（供 backgrounds / bgm 配合 View Transition）
   ══════════════════════════════════════════════════════════════════════ */
(function(){
'use strict';
if (window.__gemFxMounted) return;
window.__gemFxMounted = true;

const RM = window.matchMedia ? window.matchMedia('(prefers-reduced-motion: reduce)') : { matches: false };

/* ── 0. 注入零玻璃共享动效样式 ── */
if (!document.getElementById('gemfx-css')) {
  const st = document.createElement('style');
  st.id = 'gemfx-css';
  st.textContent = `
    .g-rip-host{position:relative;overflow:hidden}
    .g-rip{position:absolute;border-radius:50%;pointer-events:none;
      transform:scale(0);opacity:.34;
      background:radial-gradient(circle,color-mix(in srgb,var(--brand,#1B4D9C) 38%,transparent) 0%,
        color-mix(in srgb,var(--brand,#7CC4FA) 14%,transparent) 62%,transparent 100%);
      animation:gRipOut .54s cubic-bezier(.2,0,0,1) forwards;z-index:5}
    @keyframes gRipOut{to{transform:scale(1);opacity:0}}

    .gem-spark{display:inline-flex;align-items:center;justify-content:center;
      width:24px;height:24px;margin-right:8px;vertical-align:middle;cursor:pointer;
      color:var(--brand,#1B4D9C);flex:none;line-height:0;
      transition:transform .42s cubic-bezier(.22,1,.36,1);user-select:none}
    .gem-spark svg{width:24px;height:24px;display:block}
    .gem-spark:hover{transform:rotate(45deg) scale(1.12)}

    .favbtn.g-favpop{animation:gFavPop .44s cubic-bezier(.2,1.5,.4,1)}
    @keyframes gFavPop{
      0%{transform:scale(1)}40%{transform:scale(1.32)}100%{transform:scale(1)}
    }

    @media (prefers-reduced-motion: reduce){
      .g-rip,.favbtn.g-favpop{animation:none!important;display:none}
    }
  `;
  document.head.appendChild(st);
}

/* ── 1. 点击轻水波涟漪 ── */
document.addEventListener('pointerdown', (e) => {
  if (RM.matches || e.button !== 0) return;
  const host = e.target.closest && e.target.closest('button, .chip, .card, .skin, .tab, .play, a.back');
  if (!host || host.disabled) return;
  const cs = getComputedStyle(host);
  if (cs.position === 'static') host.classList.add('g-rip-host');
  else if (cs.overflow === 'visible') host.style.overflow = 'hidden';
  const r = host.getBoundingClientRect();
  const sz = Math.max(r.width, r.height, 44) * 2.1;
  const rip = document.createElement('span');
  rip.className = 'g-rip';
  rip.style.width = rip.style.height = sz + 'px';
  rip.style.left = (e.clientX - r.left - sz / 2) + 'px';
  rip.style.top = (e.clientY - r.top - sz / 2) + 'px';
  host.appendChild(rip);
  rip.addEventListener('animationend', () => rip.remove(), { once: true });
  setTimeout(() => { if (rip.parentNode) rip.remove(); }, 700);
}, { passive: true });

/* ── 2. 卡片随视角轻柔 3D 倾斜（若页面已挂载 __nativeCardTilt 则自动跳过，避免重复监听） ── */
let activeCard = null, cardRect = null, tiltRaf = 0, lastEv = null;
function tiltReset() {
  if (activeCard) {
    activeCard.style.setProperty('--rx', '0deg');
    activeCard.style.setProperty('--ry', '0deg');
    activeCard.classList.remove('g-hov');
    activeCard = null;
    cardRect = null;
  }
}
function flushCardTilt() {
  tiltRaf = 0;
  if (!lastEv || !activeCard || RM.matches) return;
  if (!cardRect) cardRect = activeCard.getBoundingClientRect();
  if (!cardRect.width || !cardRect.height) return;
  const dx = (lastEv.clientX - cardRect.left) / cardRect.width - 0.5;
  const dy = (lastEv.clientY - cardRect.top) / cardRect.height - 0.5;
  activeCard.style.setProperty('--ry', (dx * 11).toFixed(2) + 'deg');
  activeCard.style.setProperty('--rx', (-dy * 9).toFixed(2) + 'deg');
}
function mountTilt() {
  if (window.__nativeCardTilt) return;
  document.addEventListener('pointermove', (e) => {
    if (window.__nativeCardTilt || RM.matches) { tiltReset(); return; }
    const c = e.target.closest && e.target.closest('.card');
    if (c !== activeCard) {
      tiltReset();
      activeCard = c;
      if (activeCard) { activeCard.classList.add('g-hov'); cardRect = activeCard.getBoundingClientRect(); }
    }
    if (activeCard) {
      lastEv = e;
      if (!tiltRaf) tiltRaf = requestAnimationFrame(flushCardTilt);
    }
  }, { passive: true });
  document.addEventListener('scroll', () => { cardRect = null; }, { passive: true, capture: true });
  document.addEventListener('pointerleave', tiltReset);
  window.addEventListener('blur', tiltReset);
}
if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', mountTilt);
else mountTilt();

/* ── 3. 收藏星标轻弹反馈（零粒子迸发） ── */
document.addEventListener('click', (e) => {
  const btn = e.target.closest && e.target.closest('.favbtn');
  if (!btn || RM.matches) return;
  setTimeout(() => {
    if (btn.classList.contains('on')) {
      btn.classList.remove('g-favpop');
      void btn.offsetWidth;
      btn.classList.add('g-favpop');
    }
  }, 16);
}, true);

/* ── 4. 顶栏原创「航星罗盘 / Celestial Astrolabe」徽标 ── */
function starCompassSVG() {
  return `<svg viewBox="0 0 32 32" fill="none" xmlns="http://www.w3.org/2000/svg" aria-hidden="true">
    <circle cx="16" cy="16" r="12.5" stroke="currentColor" stroke-width="1.2" opacity=".55"/>
    <ellipse cx="16" cy="16" rx="14" ry="5.5" transform="rotate(-24 16 16)" stroke="#d4a84f" stroke-width="1.1" opacity=".88"/>
    <path d="M16 5.2L17.9 14.1L26.8 16L17.9 17.9L16 26.8L14.1 17.9L5.2 16L14.1 14.1Z" fill="currentColor"/>
    <circle cx="16" cy="16" r="1.9" fill="var(--bg,#ffffff)"/>
    <circle cx="24.2" cy="8.4" r="1.6" fill="#d4a84f"/>
  </svg>`;
}
function mountCompass() {
  const h1 = document.querySelector('header h1');
  if (!h1 || h1.querySelector('.gem-spark')) return;
  const sp = document.createElement('span');
  sp.className = 'gem-spark';
  sp.setAttribute('aria-hidden', 'true');
  sp.innerHTML = starCompassSVG();
  if (getComputedStyle(h1).flexDirection === 'column') {
    h1.style.display = 'inline-flex';
    h1.style.flexDirection = 'row';
    h1.style.alignItems = 'center';
  }
  h1.insertBefore(sp, h1.firstChild);
}
if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', mountCompass);
else mountCompass();

/* ── 5. 主题切换圆形扩散坐标记录（供 backgrounds / bgm 配合 View Transition） ── */
document.addEventListener('click', (e) => {
  const b = e.target.closest && e.target.closest('#gTheme button, #theme button, .theme-btn');
  if (!b) return;
  const r = b.getBoundingClientRect();
  const h = document.documentElement;
  h.style.setProperty('--cx', ((r.left + r.width / 2) / Math.max(1, h.clientWidth) * 100).toFixed(2) + '%');
  h.style.setProperty('--cy', ((r.top + r.height / 2) / Math.max(1, h.clientHeight) * 100).toFixed(2) + '%');
}, true);

window.GeminiFx = {
  starCompassSVG,
  tilting: () => !!activeCard
};
})();
