/* ══════════════════════════════════════════════════════════════════════
   gemini_fx.js — 画廊共享微交互与轻动效引擎（2026-12-20）
   特点：静时 0 CPU / 零 backdrop-filter / 严守 prefers-reduced-motion。
   能力：
     1. Material 3 点击水波涟漪（Ripple）
     2. 指针追踪玻璃柔光（仅更新当前悬停那一张 .card 的 --mx/--my）
     3. 收藏星爆彩蛋（favchange 触发 6 颗 Gemini 四色星芒迸发）
     4. 顶栏 Gemini ✦ 星芒徽标交互彩蛋（悬停微旋 / 点击 8 颗星芒绽放）
     5. 指针星尘微粒层（#gemDust，停手淡净后立刻 cancelAnimationFrame + clearRect）
     6. 昼/夜切换圆形扩散转场（供未内置 startViewTransition 的子页自动复用）
   ══════════════════════════════════════════════════════════════════════ */
(function(){
'use strict';
if (window.__gemFxMounted) return;
window.__gemFxMounted = true;

const RM = window.matchMedia ? window.matchMedia('(prefers-reduced-motion: reduce)') : { matches: false };
const GEM_COLORS = ['#FB7185', '#FBBF24', '#34D399', '#3B82F6', '#60A5FA', '#A78BFA'];
const isDark = () => (document.documentElement.dataset.theme === 'dark') || document.body.classList.contains('night');

/* ── 0. 注入零玻璃共享动效样式 ── */
if (!document.getElementById('gemfx-css')) {
  const st = document.createElement('style');
  st.id = 'gemfx-css';
  st.textContent = `
    .g-rip-host{position:relative;overflow:hidden}
    .g-rip{position:absolute;border-radius:50%;pointer-events:none;
      transform:scale(0);opacity:.38;
      background:radial-gradient(circle,color-mix(in srgb,var(--brand,#0B57D0) 42%,transparent) 0%,
        color-mix(in srgb,#9B72CB 20%,transparent) 58%,transparent 100%);
      animation:gRipOut .56s cubic-bezier(.2,0,0,1) forwards;z-index:5}
    @keyframes gRipOut{to{transform:scale(1);opacity:0}}

    .gem-spark{display:inline-flex;align-items:center;justify-content:center;
      width:26px;height:26px;margin-right:8px;vertical-align:middle;cursor:pointer;
      flex:none;border-radius:50%;line-height:0;
      filter:drop-shadow(0 4px 9px rgba(59,130,246,.30)) drop-shadow(0 1px 2px rgba(244,63,94,.16));
      transition:transform .38s cubic-bezier(.22,1,.36,1),filter .24s ease;user-select:none}
    .gem-spark svg{width:26px;height:26px;display:block;overflow:visible}
    .gem-spark:hover{transform:scale(1.18) rotate(14deg);
      filter:drop-shadow(0 6px 13px rgba(59,130,246,.42)) drop-shadow(0 2px 5px rgba(244,63,94,.24))}
    .gem-spark.pop{animation:gSparkPop .58s cubic-bezier(.2,0,0,1)}
    @keyframes gSparkPop{
      0%{transform:scale(1) rotate(0deg)}
      42%{transform:scale(1.36) rotate(130deg);color:#D96570}
      100%{transform:scale(1) rotate(180deg)}
    }

    .g-burst{position:fixed;pointer-events:none;z-index:9999;width:10px;height:10px;
      margin:-5px 0 0 -5px;transform-origin:center;
      animation:gBurst .58s cubic-bezier(.16,.84,.44,1) forwards}
    @keyframes gBurst{
      0%{transform:translate(0,0) scale(.35) rotate(0deg);opacity:1}
      75%{opacity:1}
      100%{transform:translate(var(--tx,0px),var(--ty,0px)) scale(1.15) rotate(var(--rot,140deg));opacity:0}
    }

    .favbtn.g-favpop{animation:gFavPop .46s cubic-bezier(.2,1.5,.4,1)}
    @keyframes gFavPop{
      0%{transform:scale(1)}40%{transform:scale(1.36)}100%{transform:scale(1)}
    }

    #gemDust{position:fixed;inset:0;width:100%;height:100%;pointer-events:none;z-index:2}

    @media (prefers-reduced-motion: reduce){
      .g-rip,.g-burst,.favbtn.g-favpop,.gem-spark.pop{animation:none!important;display:none}
      #gemDust{display:none!important}
    }
  `;
  document.head.appendChild(st);
}

/* ── 工具：从某点迸发 N 颗 Gemini 四角星芒 ── */
function sparkPath() {
  return 'M12 2C12.7 7.6 16.4 11.3 22 12C16.4 12.7 12.7 16.4 12 22C11.3 16.4 7.6 12.7 2 12C7.6 11.3 11.3 7.6 12 2Z';
}
function burst(x, y, count, radius) {
  if (RM.matches) return;
  const n = count || 6, r = radius || 34;
  for (let i = 0; i < n; i++) {
    const ang = (Math.PI * 2 * i / n) + (Math.random() - 0.5) * 0.4;
    const dist = r * (0.68 + Math.random() * 0.55);
    const el = document.createElement('span');
    el.className = 'g-burst';
    el.style.left = x + 'px';
    el.style.top = y + 'px';
    el.style.setProperty('--tx', (Math.cos(ang) * dist).toFixed(1) + 'px');
    el.style.setProperty('--ty', (Math.sin(ang) * dist).toFixed(1) + 'px');
    el.style.setProperty('--rot', Math.round((Math.random() > 0.5 ? 1 : -1) * (90 + Math.random() * 140)) + 'deg');
    const col = GEM_COLORS[i % GEM_COLORS.length];
    el.innerHTML = `<svg viewBox="0 0 24 24" width="11" height="11" fill="${col}"><path d="${sparkPath()}"/></svg>`;
    document.body.appendChild(el);
    el.addEventListener('animationend', () => el.remove(), { once: true });
    setTimeout(() => { if (el.parentNode) el.remove(); }, 700);
  }
}

/* ── 1. Material 3 点击水波涟漪 ── */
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

/* ── 3. 收藏星爆彩蛋 ── */
document.addEventListener('click', (e) => {
  const btn = e.target.closest && e.target.closest('.favbtn');
  if (!btn || RM.matches) return;
  setTimeout(() => {
    if (btn.classList.contains('on')) {
      btn.classList.remove('g-favpop');
      void btn.offsetWidth;
      btn.classList.add('g-favpop');
      const r = btn.getBoundingClientRect();
      burst(r.left + r.width / 2, r.top + r.height / 2, 6, 30);
    }
  }, 16);
}, true);

/* ── 4. 品牌 Gemini ✦ 星芒交互彩蛋 ── */
const PRISM_D = 'M50 6 C54.5 6 56.5 14.5 60.8 25.0 C65.5 36.2 66.2 37.0 77.2 41.2 C86.8 44.8 94 46.2 94 50 C94 53.8 86.8 55.2 77.2 58.8 C66.2 63.0 65.5 63.8 60.8 75.0 C56.5 85.5 54.5 94 50 94 C45.5 94 43.5 85.5 39.2 75.0 C34.5 63.8 33.8 63.0 22.8 58.8 C13.2 55.2 6 53.8 6 50 C6 46.2 13.2 44.8 22.8 41.2 C33.8 37.0 34.5 36.2 39.2 25.0 C43.5 14.5 45.5 6 50 6 Z';
function prismStarSVG(uid) {
  const u = String(uid || 'g').replace(/[^a-zA-Z0-9_-]/g, '');
  return `<svg viewBox="0 0 100 100" xmlns="http://www.w3.org/2000/svg" aria-hidden="true">
    <defs>
      <clipPath id="cp-${u}"><path d="${PRISM_D}"/></clipPath>
      <filter id="b-${u}" x="-35%" y="-35%" width="170%" height="170%"><feGaussianBlur stdDeviation="3.4"/></filter>
      <filter id="sb-${u}" x="-45%" y="-45%" width="190%" height="190%"><feGaussianBlur stdDeviation="1.35"/></filter>
      <radialGradient id="gBase-${u}" cx="58%" cy="52%" r="60%">
        <stop offset="0%" stop-color="#1D4ED8"/>
        <stop offset="48%" stop-color="#3B82F6"/>
        <stop offset="85%" stop-color="#60A5FA"/>
        <stop offset="100%" stop-color="#818CF8"/>
      </radialGradient>
      <radialGradient id="gTop-${u}" cx="50%" cy="50%" r="50%">
        <stop offset="0%" stop-color="#FF4D6D" stop-opacity="1"/>
        <stop offset="45%" stop-color="#FB7185" stop-opacity=".95"/>
        <stop offset="75%" stop-color="#F472B6" stop-opacity=".45"/>
        <stop offset="100%" stop-color="#F472B6" stop-opacity="0"/>
      </radialGradient>
      <radialGradient id="gLeft-${u}" cx="50%" cy="50%" r="50%">
        <stop offset="0%" stop-color="#FDE047" stop-opacity="1"/>
        <stop offset="48%" stop-color="#FBBF24" stop-opacity=".95"/>
        <stop offset="78%" stop-color="#FB923C" stop-opacity=".42"/>
        <stop offset="100%" stop-color="#FB923C" stop-opacity="0"/>
      </radialGradient>
      <radialGradient id="gMint-${u}" cx="50%" cy="50%" r="50%">
        <stop offset="0%" stop-color="#34D399" stop-opacity=".95"/>
        <stop offset="55%" stop-color="#4ADE80" stop-opacity=".55"/>
        <stop offset="100%" stop-color="#34D399" stop-opacity="0"/>
      </radialGradient>
      <radialGradient id="gBot-${u}" cx="50%" cy="50%" r="50%">
        <stop offset="0%" stop-color="#6EE7B7" stop-opacity="1"/>
        <stop offset="48%" stop-color="#34D399" stop-opacity=".90"/>
        <stop offset="78%" stop-color="#38BDF8" stop-opacity=".35"/>
        <stop offset="100%" stop-color="#38BDF8" stop-opacity="0"/>
      </radialGradient>
      <radialGradient id="gRight-${u}" cx="50%" cy="50%" r="50%">
        <stop offset="0%" stop-color="#93C5FD" stop-opacity=".92"/>
        <stop offset="60%" stop-color="#60A5FA" stop-opacity=".42"/>
        <stop offset="100%" stop-color="#60A5FA" stop-opacity="0"/>
      </radialGradient>
      <radialGradient id="gDome-${u}" cx="36%" cy="32%" r="60%">
        <stop offset="0%" stop-color="#FFFFFF" stop-opacity=".30"/>
        <stop offset="52%" stop-color="#FFFFFF" stop-opacity=".08"/>
        <stop offset="100%" stop-color="#FFFFFF" stop-opacity="0"/>
      </radialGradient>
      <linearGradient id="gSpec1-${u}" x1="51" y1="11" x2="89" y2="49" gradientUnits="userSpaceOnUse">
        <stop offset="0%" stop-color="#FFFFFF" stop-opacity=".2"/>
        <stop offset="18%" stop-color="#FFFFFF" stop-opacity=".98"/>
        <stop offset="55%" stop-color="#FFFFFF" stop-opacity=".98"/>
        <stop offset="100%" stop-color="#FFFFFF" stop-opacity=".25"/>
      </linearGradient>
      <linearGradient id="gSpec2-${u}" x1="11" y1="51" x2="49" y2="89" gradientUnits="userSpaceOnUse">
        <stop offset="0%" stop-color="#FFFFFF" stop-opacity=".2"/>
        <stop offset="22%" stop-color="#FFFFFF" stop-opacity=".94"/>
        <stop offset="62%" stop-color="#FFFFFF" stop-opacity=".94"/>
        <stop offset="100%" stop-color="#FFFFFF" stop-opacity=".22"/>
      </linearGradient>
    </defs>
    <g clip-path="url(#cp-${u})">
      <rect width="100" height="100" fill="url(#gBase-${u})"/>
      <g filter="url(#b-${u})">
        <circle cx="49" cy="14" r="35" fill="url(#gTop-${u})"/>
        <circle cx="13" cy="49" r="33" fill="url(#gLeft-${u})"/>
        <circle cx="32" cy="65" r="22" fill="url(#gMint-${u})"/>
        <circle cx="50" cy="89" r="29" fill="url(#gBot-${u})"/>
        <circle cx="88" cy="50" r="28" fill="url(#gRight-${u})"/>
      </g>
      <path d="${PRISM_D}" fill="url(#gDome-${u})"/>
      <path d="${PRISM_D}" fill="none" stroke="rgba(255,255,255,.52)" stroke-width="2.4"/>
      <path d="M 52.6 10.6 C 55.8 18.2 60.4 30.8 67.8 37.6 C 74.4 43.4 82.8 46.2 89.2 48.0" fill="none" stroke="rgba(255,255,255,.62)" stroke-width="4.4" stroke-linecap="round" filter="url(#sb-${u})"/>
      <path d="M 52.6 10.6 C 55.8 18.2 60.4 30.8 67.8 37.6 C 74.4 43.4 82.8 46.2 89.2 48.0" fill="none" stroke="url(#gSpec1-${u})" stroke-width="2.3" stroke-linecap="round"/>
      <path d="M 10.8 52.0 C 17.2 53.8 25.6 56.6 32.2 62.4 C 39.6 69.2 44.2 81.8 47.4 89.4" fill="none" stroke="rgba(255,255,255,.54)" stroke-width="3.8" stroke-linecap="round" filter="url(#sb-${u})"/>
      <path d="M 10.8 52.0 C 17.2 53.8 25.6 56.6 32.2 62.4 C 39.6 69.2 44.2 81.8 47.4 89.4" fill="none" stroke="url(#gSpec2-${u})" stroke-width="2.05" stroke-linecap="round"/>
    </g>
    <path d="${PRISM_D}" fill="none" stroke="rgba(255,255,255,.32)" stroke-width=".9"/>
  </svg>`;
}
function mountSpark() {
  const h1 = document.querySelector('header h1');
  if (!h1 || h1.querySelector('.gem-spark')) return;
  const sp = document.createElement('span');
  sp.className = 'gem-spark';
  sp.title = '点一下试试 ✦';
  sp.setAttribute('aria-hidden', 'true');
  sp.innerHTML = prismStarSVG('gal');
  sp.addEventListener('click', (ev) => {
    ev.preventDefault(); ev.stopPropagation();
    sp.classList.remove('pop'); void sp.offsetWidth; sp.classList.add('pop');
    const r = sp.getBoundingClientRect();
    burst(r.left + r.width / 2, r.top + r.height / 2, 8, 42);
  });
  if (getComputedStyle(h1).flexDirection === 'column') {
    h1.style.display = 'inline-flex';
    h1.style.flexDirection = 'row';
    h1.style.alignItems = 'center';
  }
  h1.insertBefore(sp, h1.firstChild);
}
if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', mountSpark);
else mountSpark();

/* ── 5. 柔和指针星尘微粒层（静止 0 CPU，零像素残留） ── */
const dustCv = document.createElement('canvas');
dustCv.id = 'gemDust';
dustCv.setAttribute('aria-hidden', 'true');
if (document.body) document.body.appendChild(dustCv);
else document.addEventListener('DOMContentLoaded', () => document.body.appendChild(dustCv));

const ctx = dustCv.getContext('2d');
let dW = 0, dH = 0, dDpr = 1, dustRaf = 0, lastDustT = 0, lastX = -999, lastY = -999;
const parts = [];
function resizeDust() {
  dDpr = Math.min(1.5, window.devicePixelRatio || 1);
  dW = window.innerWidth; dH = window.innerHeight;
  dustCv.width = Math.round(dW * dDpr);
  dustCv.height = Math.round(dH * dDpr);
  if (ctx) ctx.setTransform(dDpr, 0, 0, dDpr, 0, 0);
}
resizeDust();
window.addEventListener('resize', resizeDust, { passive: true });

function drawStar(c, x, y, r, rot, color, alpha) {
  c.save();
  c.translate(x, y); c.rotate(rot);
  c.globalAlpha = alpha;
  c.fillStyle = color;
  c.beginPath();
  c.moveTo(0, -r);
  c.quadraticCurveTo(r * 0.16, -r * 0.16, r, 0);
  c.quadraticCurveTo(r * 0.16, r * 0.16, 0, r);
  c.quadraticCurveTo(-r * 0.16, r * 0.16, -r, 0);
  c.quadraticCurveTo(-r * 0.16, -r * 0.16, 0, -r);
  c.closePath();
  c.fill();
  c.restore();
}
function spawnDust(x, y, n, speed) {
  if (RM.matches || !ctx) return;
  const pal = isDark()
    ? ['#A8C7FA', '#C5A3FF', '#F2B8B5', '#FFFFFF']
    : ['#4285F4', '#9B72CB', '#D96570', '#8AB4F8'];
  for (let i = 0; i < n; i++) {
    const a = Math.random() * Math.PI * 2;
    const v = (speed || 0.7) * (0.4 + Math.random() * 0.9);
    parts.push({
      x, y, vx: Math.cos(a) * v, vy: Math.sin(a) * v - 0.18,
      r: 3 + Math.random() * 4.2, rot: Math.random() * Math.PI,
      vr: (Math.random() - 0.5) * 0.08,
      t0: performance.now(), life: 560 + Math.random() * 240,
      col: pal[(Math.random() * pal.length) | 0]
    });
  }
  if (parts.length > 64) parts.splice(0, parts.length - 64);
  if (!dustRaf) dustRaf = requestAnimationFrame(tickDust);
}
function tickDust(now) {
  dustRaf = 0;
  if (!ctx) return;
  ctx.clearRect(0, 0, dW, dH);
  for (let i = parts.length - 1; i >= 0; i--) {
    const p = parts[i], age = now - p.t0;
    if (age >= p.life) { parts.splice(i, 1); continue; }
    const k = age / p.life;
    p.x += p.vx; p.y += p.vy; p.vx *= 0.96; p.vy *= 0.96; p.rot += p.vr;
    const al = (1 - k) * (1 - k) * (isDark() ? 0.72 : 0.58);
    drawStar(ctx, p.x, p.y, p.r * (1 - k * 0.35), p.rot, p.col, al);
  }
  if (parts.length) dustRaf = requestAnimationFrame(tickDust);
}
window.addEventListener('pointermove', (e) => {
  if (RM.matches) return;
  const now = performance.now();
  const dist = Math.hypot(e.clientX - lastX, e.clientY - lastY);
  if (dist < 18 || now - lastDustT < 38) return;
  lastX = e.clientX; lastY = e.clientY; lastDustT = now;
  spawnDust(e.clientX, e.clientY, 1, 0.55);
}, { passive: true });
window.addEventListener('pointerdown', (e) => {
  if (RM.matches || e.button !== 0) return;
  if (e.target.closest && e.target.closest('input, textarea, select')) return;
  spawnDust(e.clientX, e.clientY, 5, 1.55);
}, { passive: true });

/* ── 6. 主题切换圆形扩散坐标记录（供 backgrounds / bgm 配合 View Transition） ── */
document.addEventListener('click', (e) => {
  const b = e.target.closest && e.target.closest('#gTheme button, #theme button, .theme-btn');
  if (!b) return;
  const r = b.getBoundingClientRect();
  const h = document.documentElement;
  h.style.setProperty('--cx', ((r.left + r.width / 2) / Math.max(1, h.clientWidth) * 100).toFixed(2) + '%');
  h.style.setProperty('--cy', ((r.top + r.height / 2) / Math.max(1, h.clientHeight) * 100).toFixed(2) + '%');
}, true);

window.GeminiFx = {
  burst,
  prismStarSVG,
  spark: (x, y) => spawnDust(x, y, 6, 1.4),
  activeDust: () => parts.length,
  rafActive: () => !!dustRaf,
  tilting: () => !!activeCard
};
})();
