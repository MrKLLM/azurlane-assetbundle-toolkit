/* 音乐库 · 拟真液态水播放条 & 播放器框上光学水珠引擎（window.BgmLiquid）
   三件事都在这一份零依赖模块里完成：
     ① LiquidTide（#tideCv）：透明玻璃细管内的 1D 弹簧高度场活水
        - 96 列耦合弹簧柱 + 弯月面（meniscus）+ 流动焦散丝带 + 上浮微气泡
        - 点击 / 拖动在落点注入物理冲量并激起飞沫粒子
        - 前沿自带晶莹光学露珠滑块与管壁双层镜面反射
     ② FrameDroplets（#barDrops）：包裹播放器边框的 10~12 颗高拟真光学水珠
        - 表面张力贴边微扁/梨形轮廓 + 偏右下柔投影 + 底部焦散亮斑 + 双高光点 + 极淡棱镜边
        - 指针掠过或切歌时弹性微颤；每隔 10~18 秒随机 1 颗侧边饱满水珠缓滑并留淡出水痕后重新凝结
     ③ AudioMeter（安全 Web Audio 低频能量探针）：
        - 懒创建，严格 src.connect(analyser) && analyser.connect(ctx.destination)
        - 全 try/catch 包裹，任何异常立即返回 0，绝不影响原生 <audio> 播放
   颜色全部从 CSS token 动态读取，监听 data-theme 切换即时刷新。 */
(function () {
  'use strict';
  if (window.BgmLiquid) return;

  const RM = matchMedia('(prefers-reduced-motion: reduce)');
  const clamp = (v, lo, hi) => (v < lo ? lo : v > hi ? hi : v);
  const lerp = (a, b, t) => a + (b - a) * t;

  /* ── 主题色板读取 ─────────────────────────────────────────────────── */
  function readPalette() {
    const cs = getComputedStyle(document.body);
    const v = (k, fb) => (cs.getPropertyValue(k) || '').trim() || fb;
    return {
      water1: v('--lq-water-1', '#5ce1ff'),
      water2: v('--lq-water-2', '#1ea3d8'),
      waterDeep: v('--lq-water-deep', 'rgba(14, 78, 130, 0.72)'),
      caustic: v('--lq-caustic', 'rgba(210, 250, 255, 0.55)'),
      spec: v('--lq-spec', 'rgba(255, 255, 255, 0.88)'),
      tubeBg: v('--lq-tube-bg', 'rgba(180, 225, 245, 0.14)'),
      tubeEdge: v('--lq-tube-edge', 'rgba(220, 248, 255, 0.42)'),
      bufFill: v('--lq-buf', 'rgba(145, 220, 248, 0.24)'),
      dropTint: v('--lq-drop-tint', 'rgba(186, 238, 255, 0.26)'),
      dropEdge: v('--lq-drop-edge', 'rgba(255, 255, 255, 0.68)'),
      dropShade: v('--lq-drop-shade', 'rgba(8, 28, 52, 0.34)'),
      dropCaustic: v('--lq-drop-caustic', 'rgba(142, 234, 255, 0.72)'),
      prism: v('--lq-prism', 'rgba(120, 225, 255, 0.48)'),
      isDark: document.documentElement.dataset.theme === 'dark',
    };
  }

  /* ── ③ 安全 Web Audio 能量探针 ────────────────────────────────────── */
  const meter = {
    audio: null,
    ctx: null,
    analyser: null,
    src: null,
    bins: null,
    energy: 0,
    failed: false,
  };

  function wakeAudio() {
    if (!meter.audio || meter.failed) return;
    try {
      if (!meter.ctx) {
        const AC = window.AudioContext || window.webkitAudioContext;
        if (!AC) {
          meter.failed = true;
          return;
        }
        const ctx = new AC();
        const src = ctx.createMediaElementSource(meter.audio);
        const analyser = ctx.createAnalyser();
        analyser.fftSize = 128;
        analyser.smoothingTimeConstant = 0.78;
        /* 必须接回 destination，否则 <audio> 会被静音 */
        src.connect(analyser);
        analyser.connect(ctx.destination);
        meter.ctx = ctx;
        meter.src = src;
        meter.analyser = analyser;
        meter.bins = new Uint8Array(analyser.frequencyBinCount);
      }
      if (meter.ctx.state === 'suspended') {
        meter.ctx.resume().catch(() => {});
      }
    } catch (_) {
      meter.failed = true;
    }
  }

  function sampleEnergy(dt) {
    let raw = 0;
    if (meter.analyser && meter.bins && meter.audio && !meter.audio.paused && !meter.failed) {
      try {
        meter.analyser.getByteFrequencyData(meter.bins);
        let sum = 0;
        const n = Math.min(12, meter.bins.length);
        for (let i = 0; i < n; i++) sum += meter.bins[i];
        raw = sum / (n * 255);
      } catch (_) {
        raw = 0;
      }
    }
    /* 未激活或纯本地静音时给一个轻微自然呼吸基底，避免完全死水 */
    if (raw < 0.005 && meter.audio && !meter.audio.paused) {
      raw = 0.14 + 0.08 * Math.sin(performance.now() * 0.0038);
    }
    const k = raw > meter.energy ? 10 : 4.5;
    meter.energy = lerp(meter.energy, raw, clamp(dt * k, 0, 1));
    return meter.energy;
  }

  /* ── 圆角胶囊路径 helper ──────────────────────────────────────────── */
  function roundRectPath(ctx, x, y, w, h, r) {
    const rr = Math.min(r, w * 0.5, h * 0.5);
    ctx.beginPath();
    ctx.moveTo(x + rr, y);
    ctx.arcTo(x + w, y, x + w, y + h, rr);
    ctx.arcTo(x + w, y + h, x, y + h, rr);
    ctx.arcTo(x, y + h, x, y, rr);
    ctx.arcTo(x, y, x + w, y, rr);
    ctx.closePath();
  }

  /* ── ① LiquidTide：透明玻璃细管内的 1D 弹簧高度场活水 ─────────────── */
  class LiquidTide {
    constructor(host, canvas) {
      this.host = host;
      this.cv = canvas;
      this.ctx = canvas.getContext('2d');
      this.w = 0;
      this.h = 0;
      this.dpr = 1;
      this.N = 96;
      this.y = new Float32Array(this.N);
      this.v = new Float32Array(this.N);
      this.lD = new Float32Array(this.N);
      this.rD = new Float32Array(this.N);
      this.phase = 0;
      this.amp = 0;
      this.prog = 0;
      this.buf = 0;
      this.hovering = false;
      this.holdProg = null;
      this.bubbles = [];
      this.splashes = [];
      this._initBubbles();
      this.resize();
    }

    _initBubbles() {
      this.bubbles = [];
      for (let i = 0; i < 16; i++) {
        this.bubbles.push({
          x: Math.random(),
          y: Math.random(),
          r: 0.7 + Math.random() * 1.45,
          spd: 0.14 + Math.random() * 0.24,
          sway: Math.random() * Math.PI * 2,
          swayA: 0.002 + Math.random() * 0.004,
          alpha: 0.28 + Math.random() * 0.42,
        });
      }
    }

    resize() {
      const rect = this.host.getBoundingClientRect();
      if (rect.width < 4 || rect.height < 4) return;
      this.dpr = Math.min(2, window.devicePixelRatio || 1);
      this.w = rect.width;
      this.h = rect.height;
      this.cv.width = Math.max(2, Math.round(this.w * this.dpr));
      this.cv.height = Math.max(2, Math.round(this.h * this.dpr));
    }

    splash(normX, impulse = 0.85) {
      const cx = clamp(normX, 0, 1);
      const idx = Math.round(cx * (this.N - 1));
      const str = clamp(impulse, -1.6, 1.6) * 16;
      for (let k = -4; k <= 4; k++) {
        const i = idx + k;
        if (i >= 0 && i < this.N) {
          this.v[i] += str * Math.cos((k / 5) * Math.PI * 0.5);
        }
      }
      if (RM.matches) return;
      const count = 6 + Math.floor(Math.random() * 5);
      const px = cx * this.w;
      const baseY = this.h * 0.46;
      for (let i = 0; i < count; i++) {
        this.splashes.push({
          x: px + (Math.random() - 0.5) * 10,
          y: baseY - Math.random() * 2,
          vx: (Math.random() - 0.5) * 68,
          vy: -(32 + Math.random() * 56) * Math.min(1.2, Math.abs(impulse)),
          r: 1.0 + Math.random() * 1.9,
          life: 0,
          maxLife: 0.42 + Math.random() * 0.34,
        });
      }
    }

    update(dt, prog, buf, playing, energy) {
      const safeDt = Math.min(0.033, Math.max(0.001, dt));
      this.prog = clamp(this.holdProg != null ? this.holdProg : prog, 0, 1);
      this.buf = clamp(buf, 0, 1);

      const targetAmp = playing ? 1 : 0;
      this.amp = lerp(this.amp, targetAmp, clamp(safeDt * (playing ? 3.2 : 1.4), 0, 1));
      if (!RM.matches) {
        this.phase += safeDt * (playing ? 2.4 + energy * 1.6 : 0.65);
      }

      /* 1D 弹簧柱波动方程（稳定子步） */
      const tension = 115;
      const damp = playing ? 2.6 : 3.8;
      const spread = 0.24;
      const N = this.N;
      const y = this.y;
      const v = this.v;

      if (!RM.matches) {
        for (let i = 0; i < N; i++) {
          let drive = 0;
          if (playing) {
            const nx = i / (N - 1);
            drive =
              Math.sin(nx * 19.5 - this.phase * 1.35) * (1.2 + energy * 5.2) +
              Math.sin(nx * 37.0 + this.phase * 2.15) * (0.45 + energy * 2.1);
          }
          const acc = -tension * y[i] - damp * v[i] + drive * 2.2;
          v[i] += acc * safeDt;
          y[i] += v[i] * safeDt;
        }
        /* 两遍邻域波耦合传播 */
        for (let pass = 0; pass < 2; pass++) {
          for (let i = 0; i < N; i++) {
            if (i > 0) {
              this.lD[i] = spread * (y[i] - y[i - 1]);
              v[i - 1] += this.lD[i] * 8.5 * safeDt;
            }
            if (i < N - 1) {
              this.rD[i] = spread * (y[i] - y[i + 1]);
              v[i + 1] += this.rD[i] * 8.5 * safeDt;
            }
          }
          for (let i = 0; i < N; i++) {
            if (i > 0) y[i - 1] += this.lD[i] * 0.12;
            if (i < N - 1) y[i + 1] += this.rD[i] * 0.12;
          }
        }
      }

      /* 气泡上浮（仅在水体里） */
      const bSpeed = playing ? 1 + energy * 1.3 : 0.3;
      for (let i = 0; i < this.bubbles.length; i++) {
        const b = this.bubbles[i];
        if (!RM.matches) {
          b.y -= b.spd * bSpeed * safeDt;
          b.sway += safeDt * 2.2;
          if (b.y < 0.08) {
            b.y = 0.96 + Math.random() * 0.06;
            b.x = Math.random() * Math.max(0.06, this.prog);
          }
        }
      }

      /* 管内飞沫抛物线 */
      for (let i = this.splashes.length - 1; i >= 0; i--) {
        const p = this.splashes[i];
        p.life += safeDt;
        if (p.life >= p.maxLife) {
          this.splashes.splice(i, 1);
          continue;
        }
        p.vy += 170 * safeDt;
        p.x += p.vx * safeDt;
        p.y += p.vy * safeDt;
      }
    }

    _surfaceY(nx, baseOffset) {
      const i = clamp(nx * (this.N - 1), 0, this.N - 1);
      const i0 = Math.floor(i);
      const i1 = Math.min(this.N - 1, i0 + 1);
      const disp = lerp(this.y[i0], this.y[i1], i - i0);
      const micro =
        Math.sin(nx * 24 - this.phase) * (0.45 + this.amp * 1.1) +
        Math.sin(nx * 51 + this.phase * 1.6) * (0.2 + this.amp * 0.55);
      const base = this.h * 0.36 + baseOffset;
      return clamp(base + disp * 0.34 + micro, 1.5, this.h - 2.2);
    }

    draw(pal, playing, energy) {
      const ctx = this.ctx;
      const w = this.w;
      const h = this.h;
      if (!ctx || w < 4 || h < 4) return;
      ctx.save();
      ctx.scale(this.dpr, this.dpr);
      ctx.clearRect(0, 0, w, h);

      const rad = h * 0.5;
      const waterX = this.prog * w;

      /* ① 透明玻璃管内腔底 */
      roundRectPath(ctx, 0.5, 0.5, w - 1, h - 1, rad);
      ctx.fillStyle = pal.tubeBg;
      ctx.fill();

      /* ② 裁剪进管内画水体、弯月面、焦散与气泡 */
      ctx.save();
      roundRectPath(ctx, 1, 1, w - 2, h - 2, rad - 0.5);
      ctx.clip();

      /* 缓冲进度淡雾 */
      if (this.buf > 0.005) {
        ctx.fillStyle = pal.bufFill;
        ctx.fillRect(0, 0, this.buf * w, h);
      }

      if (waterX > 0.5) {
        const endX = Math.min(w, waterX);
        const step = Math.max(4, w / 96);

        /* 后层深水波（视差偏移） */
        ctx.beginPath();
        ctx.moveTo(0, h + 1);
        for (let x = 0; x <= endX; x += step) {
          const nx = x / w;
          const by = this._surfaceY((nx + 0.04) % 1, 1.7) + Math.sin(nx * 16 + this.phase * 0.8) * (0.6 + this.amp * 0.8);
          ctx.lineTo(x, by);
        }
        const tailBack = this._surfaceY(endX / w, 2.2);
        ctx.quadraticCurveTo(endX + 4, (tailBack + h) * 0.5, Math.max(0, endX - 2), h + 1);
        ctx.closePath();
        ctx.fillStyle = pal.waterDeep;
        ctx.fill();

        /* 前层澄澈冰青主水体 + 真实弯月面前沿 */
        const waterGrad = ctx.createLinearGradient(0, 0, 0, h);
        waterGrad.addColorStop(0, pal.water1);
        waterGrad.addColorStop(0.55, pal.water2);
        waterGrad.addColorStop(1, pal.waterDeep);

        ctx.beginPath();
        ctx.moveTo(0, h + 1);
        for (let x = 0; x <= endX; x += step) {
          ctx.lineTo(x, this._surfaceY(x / w, 0));
        }
        const frontY = this._surfaceY(endX / w, 0);
        const meniscusPull = Math.min(11, endX * 0.35);
        /* 表面张力弯月面：前沿微凸再圆润回扣到管底 */
        ctx.bezierCurveTo(
          endX + 3.2, frontY + 1.4,
          endX + 2.8, h * 0.72,
          Math.max(0, endX - meniscusPull * 0.16), h + 1
        );
        ctx.closePath();
        ctx.fillStyle = waterGrad;
        ctx.fill();

        /* 内部有机流动焦散光带（双层错相正弦光带，柔和不生硬） */
        ctx.save();
        ctx.clip();
        ctx.globalCompositeOperation = 'lighter';
        for (let layer = 0; layer < 2; layer++) {
          const speed = layer === 0 ? 18 : -11;
          const period = layer === 0 ? 74 : 58;
          const shift = ((this.phase * speed) % period + period) % period;
          const yMid = h * (layer === 0 ? 0.56 : 0.72);
          ctx.strokeStyle = pal.caustic;
          ctx.lineWidth = layer === 0 ? 1.5 : 1.1;
          ctx.globalAlpha = (playing ? 0.22 + energy * 0.18 : 0.12) * (layer === 0 ? 1 : 0.7);
          for (let cx = -period + shift; cx < endX + period; cx += period) {
            ctx.beginPath();
            ctx.moveTo(cx, h - 1);
            ctx.bezierCurveTo(
              cx + period * 0.26, yMid - 4,
              cx + period * 0.56, yMid + 5,
              cx + period * 0.78, h * 0.34
            );
            ctx.stroke();
          }
        }
        ctx.globalCompositeOperation = 'source-over';
        /* 水体底沿反射亮带（玻璃管底内折射） */
        const innerBot = ctx.createLinearGradient(0, h - 5, 0, h);
        innerBot.addColorStop(0, 'rgba(255,255,255,0)');
        innerBot.addColorStop(1, pal.isDark ? 'rgba(130, 232, 255, 0.38)' : 'rgba(255, 255, 255, 0.56)');
        ctx.globalAlpha = 1;
        ctx.fillStyle = innerBot;
        ctx.fillRect(0, h - 5, endX, 5);

        /* 水下微气泡 */
        for (let i = 0; i < this.bubbles.length; i++) {
          const b = this.bubbles[i];
          const bx = b.x * w + Math.sin(b.sway) * b.swayA * w;
          if (bx > endX - 3 || bx < 3) continue;
          const by = lerp(this._surfaceY(bx / w, 1.5), h - 2, b.y);
          ctx.beginPath();
          ctx.arc(bx, by, b.r, 0, Math.PI * 2);
          ctx.fillStyle = pal.spec;
          ctx.globalAlpha = b.alpha * (playing ? 0.88 : 0.55);
          ctx.fill();
        }
        ctx.restore();

        /* 液面亮高光丝线 */
        ctx.beginPath();
        for (let x = 0; x <= endX; x += step) {
          const sy = this._surfaceY(x / w, 0.25);
          if (x === 0) ctx.moveTo(x, sy);
          else ctx.lineTo(x, sy);
        }
        ctx.strokeStyle = pal.spec;
        ctx.globalAlpha = playing ? 0.72 + energy * 0.2 : 0.48;
        ctx.lineWidth = 1.25;
        ctx.stroke();
        ctx.globalAlpha = 1;
      }

      /* 管内空气腔飞沫 */
      for (let i = 0; i < this.splashes.length; i++) {
        const p = this.splashes[i];
        const a = 1 - p.life / p.maxLife;
        ctx.beginPath();
        ctx.arc(p.x, clamp(p.y, 1.5, h - 1.5), p.r * (0.65 + 0.35 * a), 0, Math.PI * 2);
        ctx.fillStyle = pal.spec;
        ctx.globalAlpha = a * 0.9;
        ctx.fill();
      }
      ctx.globalAlpha = 1;

      /* ③ 玻璃管顶层镜面高光（上下内壁） */
      const topSheen = ctx.createLinearGradient(0, 0, 0, h * 0.42);
      topSheen.addColorStop(0, pal.isDark ? 'rgba(255,255,255,0.28)' : 'rgba(255,255,255,0.62)');
      topSheen.addColorStop(1, 'rgba(255,255,255,0)');
      ctx.fillStyle = topSheen;
      ctx.fillRect(0, 0, w, h * 0.42);
      ctx.restore();

      /* ④ 玻璃管细锐外缘 */
      roundRectPath(ctx, 0.5, 0.5, w - 1, h - 1, rad);
      ctx.strokeStyle = pal.tubeEdge;
      ctx.lineWidth = 1;
      ctx.stroke();

      /* ⑤ 前沿晶莹光学露珠滑块 */
      if (w > 12) {
        const bx = clamp(waterX, 7, w - 7);
        const by = h * 0.5;
        const br = this.hovering || this.holdProg != null ? 8.2 : 6.8;

        /* 露珠柔光投影 */
        ctx.save();
        ctx.beginPath();
        ctx.arc(bx, by + 1.2, br + 2.5, 0, Math.PI * 2);
        const halo = ctx.createRadialGradient(bx, by + 1.2, 1, bx, by + 1.2, br + 2.5);
        halo.addColorStop(0, pal.prism);
        halo.addColorStop(1, 'rgba(120,225,255,0)');
        ctx.fillStyle = halo;
        ctx.fill();

        /* 珠体 */
        const bg = ctx.createRadialGradient(bx - br * 0.34, by - br * 0.34, br * 0.1, bx, by, br);
        bg.addColorStop(0, 'rgba(255,255,255,0.96)');
        bg.addColorStop(0.55, pal.isDark ? 'rgba(165,235,255,0.72)' : 'rgba(195,240,255,0.78)');
        bg.addColorStop(1, pal.water2);
        ctx.beginPath();
        ctx.arc(bx, by, br, 0, Math.PI * 2);
        ctx.fillStyle = bg;
        ctx.fill();
        ctx.lineWidth = 1.1;
        ctx.strokeStyle = pal.spec;
        ctx.stroke();

        /* 主高光点 */
        ctx.beginPath();
        ctx.ellipse(bx - br * 0.28, by - br * 0.32, br * 0.32, br * 0.19, -0.55, 0, Math.PI * 2);
        ctx.fillStyle = 'rgba(255,255,255,0.95)';
        ctx.fill();
        ctx.restore();
      }

      ctx.restore();
    }
  }

  /* ── ② FrameDroplets：播放器边框高拟真光学水珠 ────────────────────── */
  class FrameDroplets {
    constructor(bar, canvas) {
      this.bar = bar;
      this.cv = canvas;
      this.ctx = canvas.getContext('2d');
      this.PAD = 14;
      this.w = 0;
      this.h = 0;
      this.dpr = 1;
      this.drops = [];
      this.trails = [];
      this.slideTimer = 7 + Math.random() * 6;
      this.hoverX = -999;
      this.hoverY = -999;
      this._build();
      this.resize();
    }

    _build() {
      /* 11 颗大小错落、紧贴圆角边框的露珠布局：顶边 6 + 侧边/圆角 3 + 底角 2 */
      this.drops = [
        { edge: 'top', t: 0.085, rx: 6.4, ry: 5.2, wob: 0, wv: 0, scale: 1, alpha: 1 },
        { edge: 'top', t: 0.17, rx: 3.9, ry: 3.5, wob: 0, wv: 0, scale: 1, alpha: 1 },
        { edge: 'top', t: 0.31, rx: 8.1, ry: 6.2, wob: 0, wv: 0, scale: 1, alpha: 1 },
        { edge: 'top', t: 0.56, rx: 5.0, ry: 4.3, wob: 0, wv: 0, scale: 1, alpha: 1 },
        { edge: 'top', t: 0.78, rx: 7.4, ry: 5.6, wob: 0, wv: 0, scale: 1, alpha: 1 },
        { edge: 'top', t: 0.89, rx: 4.2, ry: 3.7, wob: 0, wv: 0, scale: 1, alpha: 1 },
        { edge: 'left', t: 0.36, rx: 4.6, ry: 6.8, wob: 0, wv: 0, scale: 1, alpha: 1, slideable: true, dy: 0, vy: 0, sliding: false, regrow: 0 },
        { edge: 'right', t: 0.28, rx: 5.2, ry: 7.6, wob: 0, wv: 0, scale: 1, alpha: 1, slideable: true, dy: 0, vy: 0, sliding: false, regrow: 0 },
        { edge: 'right', t: 0.62, rx: 3.8, ry: 5.0, wob: 0, wv: 0, scale: 1, alpha: 1, slideable: true, dy: 0, vy: 0, sliding: false, regrow: 0 },
        { edge: 'bottom', t: 0.14, rx: 5.8, ry: 4.6, wob: 0, wv: 0, scale: 1, alpha: 1 },
        { edge: 'bottom', t: 0.86, rx: 6.5, ry: 4.9, wob: 0, wv: 0, scale: 1, alpha: 1 },
      ];
    }

    resize() {
      const rect = this.bar.getBoundingClientRect();
      if (rect.width < 20 || rect.height < 20) return;
      this.dpr = Math.min(2, window.devicePixelRatio || 1);
      this.w = rect.width;
      this.h = rect.height;
      this.cv.width = Math.max(2, Math.round((this.w + this.PAD * 2) * this.dpr));
      this.cv.height = Math.max(2, Math.round((this.h + this.PAD * 2) * this.dpr));
    }

    pulse(str = 0.9) {
      for (const d of this.drops) {
        d.wv += (Math.random() > 0.5 ? 1 : -1) * (1.8 + Math.random() * 1.4) * str;
      }
    }

    setPointer(localX, localY) {
      this.hoverX = localX;
      this.hoverY = localY;
      for (const d of this.drops) {
        const pos = this._posOf(d);
        const dist = Math.hypot(localX - pos.x, localY - pos.y);
        if (dist < 42) {
          d.wv += ((42 - dist) / 42) * 0.65 * (Math.random() > 0.5 ? 1 : -1);
        }
      }
    }

    clearPointer() {
      this.hoverX = -999;
      this.hoverY = -999;
    }

    _posOf(d) {
      const w = this.w;
      const h = this.h;
      const rad = Math.min(28, h * 0.4);
      if (d.edge === 'top') return { x: lerp(rad, w - rad, d.t), y: 1.5 };
      if (d.edge === 'bottom') return { x: lerp(rad, w - rad, d.t), y: h - 1.5 };
      if (d.edge === 'left') return { x: 1.8, y: lerp(rad * 0.72, h - rad * 0.72, d.t) + (d.dy || 0) };
      return { x: w - 1.8, y: lerp(rad * 0.72, h - rad * 0.72, d.t) + (d.dy || 0) };
    }

    update(dt) {
      const safeDt = Math.min(0.05, Math.max(0.001, dt));
      if (!RM.matches) {
        this.slideTimer -= safeDt;
        if (this.slideTimer <= 0) {
          this.slideTimer = 10 + Math.random() * 8;
          const cands = this.drops.filter((d) => d.slideable && !d.sliding && d.regrow <= 0);
          if (cands.length) {
            const pick = cands[Math.floor(Math.random() * cands.length)];
            pick.sliding = true;
            pick.dy = 0;
            pick.vy = 4;
          }
        }
      }

      for (const d of this.drops) {
        /* 弹簧微颤 */
        const acc = -72 * d.wob - 6.8 * d.wv;
        d.wv += acc * safeDt;
        d.wob += d.wv * safeDt;

        if (d.sliding) {
          const prev = this._posOf(d);
          d.vy = Math.min(48, d.vy + 22 * safeDt);
          d.dy += d.vy * safeDt;
          const cur = this._posOf(d);
          this.trails.push({ x: cur.x, y0: prev.y - 2, y1: cur.y, w: d.rx * 0.42, life: 0, maxLife: 1.35 });
          if (cur.y >= this.h - 14) {
            d.sliding = false;
            d.dy = 0;
            d.vy = 0;
            d.regrow = 1;
            d.scale = 0.2;
            d.alpha = 0.35;
          }
        } else if (d.regrow > 0) {
          d.scale = lerp(d.scale, 1, clamp(safeDt * 1.15, 0, 1));
          d.alpha = lerp(d.alpha, 1, clamp(safeDt * 1.25, 0, 1));
          if (d.scale > 0.985) {
            d.scale = 1;
            d.alpha = 1;
            d.regrow = 0;
          }
        }
      }

      for (let i = this.trails.length - 1; i >= 0; i--) {
        this.trails[i].life += safeDt;
        if (this.trails[i].life >= this.trails[i].maxLife) {
          this.trails.splice(i, 1);
        }
      }
    }

    draw(pal) {
      const ctx = this.ctx;
      if (!ctx || this.w < 20 || this.h < 20) return;
      const PAD = this.PAD;
      ctx.save();
      ctx.scale(this.dpr, this.dpr);
      ctx.clearRect(0, 0, this.w + PAD * 2, this.h + PAD * 2);
      ctx.translate(PAD, PAD);

      /* 淡出细水痕 */
      for (const tr of this.trails) {
        const a = (1 - tr.life / tr.maxLife) * 0.42;
        ctx.strokeStyle = pal.spec;
        ctx.globalAlpha = a;
        ctx.lineWidth = Math.max(0.8, tr.w);
        ctx.lineCap = 'round';
        ctx.beginPath();
        ctx.moveTo(tr.x, tr.y0);
        ctx.lineTo(tr.x, tr.y1);
        ctx.stroke();
      }
      ctx.globalAlpha = 1;

      for (const d of this.drops) {
        const pos = this._posOf(d);
        const sq = clamp(1 + d.wob * 0.09, 0.84, 1.16);
        const rx = d.rx * d.scale * sq;
        const ry = (d.ry * d.scale) / sq;
        if (rx < 1.2 || ry < 1.2) continue;

        ctx.save();
        ctx.translate(pos.x, pos.y);
        ctx.globalAlpha = d.alpha;

        /* ① 偏右下柔投影 */
        ctx.beginPath();
        ctx.ellipse(rx * 0.16, ry * 0.34, rx * 0.98, ry * 0.92, 0, 0, Math.PI * 2);
        ctx.fillStyle = pal.dropShade;
        ctx.fill();

        /* ② 底部焦散亮斑（caustic） */
        const cg = ctx.createRadialGradient(rx * 0.24, ry * 0.48, 0.4, rx * 0.24, ry * 0.48, rx * 0.72);
        cg.addColorStop(0, pal.dropCaustic);
        cg.addColorStop(1, 'rgba(120,225,255,0)');
        ctx.beginPath();
        ctx.ellipse(rx * 0.22, ry * 0.44, rx * 0.72, ry * 0.56, 0, 0, Math.PI * 2);
        ctx.fillStyle = cg;
        ctx.fill();

        /* ③ 水珠本体（贴边轻微梨形/椭圆轮廓） */
        const body = ctx.createRadialGradient(-rx * 0.32, -ry * 0.34, Math.max(0.5, rx * 0.12), 0, 0, Math.max(rx, ry) * 1.05);
        body.addColorStop(0, 'rgba(255,255,255,0.42)');
        body.addColorStop(0.58, pal.dropTint);
        body.addColorStop(0.88, pal.isDark ? 'rgba(90, 200, 240, 0.28)' : 'rgba(28, 128, 198, 0.22)');
        body.addColorStop(1, pal.isDark ? 'rgba(220, 248, 255, 0.55)' : 'rgba(255, 255, 255, 0.72)');

        ctx.beginPath();
        if (d.edge === 'left' || d.edge === 'right') {
          /* 竖向微坠梨形 */
          ctx.moveTo(0, -ry * 1.05);
          ctx.bezierCurveTo(rx * 0.96, -ry * 0.48, rx * 1.06, ry * 0.52, 0, ry * 1.02);
          ctx.bezierCurveTo(-rx * 1.06, ry * 0.52, -rx * 0.96, -ry * 0.48, 0, -ry * 1.05);
        } else {
          /* 贴边扁圆水珠 */
          ctx.ellipse(0, 0, rx, ry, 0, 0, Math.PI * 2);
        }
        ctx.closePath();
        ctx.fillStyle = body;
        ctx.fill();

        /* ④ 菲涅尔亮边 + 极淡棱镜边 */
        ctx.lineWidth = 0.85;
        ctx.strokeStyle = pal.dropEdge;
        ctx.stroke();

        /* ⑤ 左上主高光月牙 */
        ctx.beginPath();
        ctx.ellipse(-rx * 0.34, -ry * 0.32, rx * 0.33, ry * 0.2, -0.58, 0, Math.PI * 2);
        ctx.fillStyle = 'rgba(255,255,255,0.94)';
        ctx.fill();

        /* ⑥ 右下内反射次高光点 */
        ctx.beginPath();
        ctx.arc(rx * 0.32, ry * 0.32, Math.max(0.65, Math.min(rx, ry) * 0.14), 0, Math.PI * 2);
        ctx.fillStyle = 'rgba(255,255,255,0.72)';
        ctx.fill();

        ctx.restore();
      }

      ctx.restore();
    }
  }

  /* ── 总控制器 ─────────────────────────────────────────────────────── */
  const state = {
    inited: false,
    bar: null,
    audio: null,
    tide: null,
    drops: null,
    pal: null,
    raf: 0,
    lastTs: 0,
    knownDur: 0,
    ro: null,
  };

  function getProgress() {
    const a = state.audio;
    if (!a) return { prog: 0, buf: 0, playing: false };
    const dur = isFinite(a.duration) && a.duration > 0 ? a.duration : state.knownDur;
    const prog = dur > 0 ? clamp(a.currentTime / dur, 0, 1) : 0;
    let buf = 0;
    try {
      if (a.buffered && a.buffered.length && dur > 0) {
        buf = clamp(a.buffered.end(a.buffered.length - 1) / dur, 0, 1);
      }
    } catch (_) {}
    return { prog, buf, playing: !a.paused && !!a.src };
  }

  function frame(ts) {
    const dt = state.lastTs ? Math.min(0.05, (ts - state.lastTs) / 1000) : 1 / 60;
    state.lastTs = ts;
    const { prog, buf, playing } = getProgress();
    const energy = sampleEnergy(dt);

    if (state.bar) {
      state.bar.style.setProperty('--beat', (playing ? energy : 0).toFixed(3));
    }
    if (state.tide) {
      state.tide.update(dt, prog, buf, playing, energy);
      state.tide.draw(state.pal, playing, energy);
    }
    if (state.drops && state.bar && state.bar.classList.contains('on')) {
      state.drops.update(dt);
      state.drops.draw(state.pal);
    }
    state.raf = requestAnimationFrame(frame);
  }

  function init(opts) {
    if (!opts || !opts.bar || !opts.dropsCanvas || !opts.tide || !opts.tideCanvas) return;
    if (state.inited) return;
    state.inited = true;
    state.bar = opts.bar;
    state.audio = opts.audio || null;
    meter.audio = state.audio;
    state.pal = readPalette();
    state.tide = new LiquidTide(opts.tide, opts.tideCanvas);
    state.drops = new FrameDroplets(opts.bar, opts.dropsCanvas);

    if (window.ResizeObserver) {
      state.ro = new ResizeObserver(() => {
        if (state.tide) state.tide.resize();
        if (state.drops) state.drops.resize();
      });
      state.ro.observe(opts.bar);
      state.ro.observe(opts.tide);
    } else {
      window.addEventListener('resize', () => {
        if (state.tide) state.tide.resize();
        if (state.drops) state.drops.resize();
      });
    }

    opts.bar.addEventListener('pointermove', (e) => {
      const r = opts.bar.getBoundingClientRect();
      if (state.drops) state.drops.setPointer(e.clientX - r.left, e.clientY - r.top);
    }, { passive: true });
    opts.bar.addEventListener('pointerleave', () => {
      if (state.drops) state.drops.clearPointer();
    }, { passive: true });

    opts.tide.addEventListener('pointerenter', () => {
      if (state.tide) state.tide.hovering = true;
    }, { passive: true });
    opts.tide.addEventListener('pointerleave', () => {
      if (state.tide) {
        state.tide.hovering = false;
        state.tide.holdProg = null;
      }
    }, { passive: true });

    new MutationObserver(() => {
      state.pal = readPalette();
    }).observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });

    state.lastTs = performance.now();
    /* 首帧立刻落像素，确保无头截屏或 RM 模式下也有完整光学效果 */
    const { prog, buf, playing } = getProgress();
    state.tide.update(1 / 60, prog, buf, playing, 0);
    state.tide.draw(state.pal, playing, 0);
    state.drops.draw(state.pal);
    state.raf = requestAnimationFrame(frame);
  }

  window.BgmLiquid = {
    init,
    wakeAudio,
    setKnownDuration(d) {
      state.knownDur = d > 0 ? d : 0;
    },
    setHoldProgress(f) {
      if (state.tide) state.tide.holdProg = f == null ? null : clamp(f, 0, 1);
    },
    splash(normX, impulse) {
      if (state.tide) state.tide.splash(normX, impulse);
    },
    pulseDrops(str) {
      if (state.drops) state.drops.pulse(str);
    },
    resize() {
      if (state.tide) state.tide.resize();
      if (state.drops) state.drops.resize();
    },
    stats() {
      return {
        inited: state.inited,
        tideW: state.tide ? state.tide.cv.width : 0,
        tideH: state.tide ? state.tide.cv.height : 0,
        dropsW: state.drops ? state.drops.cv.width : 0,
        dropsH: state.drops ? state.drops.cv.height : 0,
        dropCount: state.drops ? state.drops.drops.length : 0,
        audioEnergy: +meter.energy.toFixed(3),
        audioFailed: meter.failed,
      };
    },
  };
})();
