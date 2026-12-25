/* 音乐库 · WebGL2 光学冰海棱镜光液槽 & 弹性液态透镜滑块引擎（window.BgmLiquid）
   设计要点（2026-12-25）：
     ① OpticalTide（#tideCv）：
        - WebGL2 GLSL ES 3.00 实时片元着色器渲染居中圆角琉璃槽（固定 28px 画布内
          平时 11.5px 纤雅晶液槽，悬停/拖拽弹簧舒展至 19.5px，零布局抖动）。
        - 双层域扭曲有机焦散光网 + 表面张力弯月面 + 管壁菲涅耳反射 + 克制 RGB 棱镜微色散。
        - 同着色器内渲染 iOS 26 弹性液态玻璃微透镜滑块：真光学 1.18x 折射放大底层光液
          与弯月面，拖拽时按速度弹性拉长变形，点击/松手向两侧扩散最多 4 道光学涟漪。
        - 无 WebGL2 时自动回退到高完成度 Canvas 2D 渲染。
     ② AudioMeter（安全 Web Audio 双通道探针）：
        - 懒创建，严格 src.connect(analyser) && analyser.connect(ctx.destination)
        - 输出 energy（低中频平滑能量）与 bass（低频正向瞬态鼓点脉冲），全 try/catch 保护。
   颜色全部从 CSS token 动态读取，监听 data-theme 切换即时刷新。 */
(function () {
  'use strict';
  if (window.BgmLiquid) return;

  const RM = matchMedia('(prefers-reduced-motion: reduce)');
  const clamp = (v, lo, hi) => (v < lo ? lo : v > hi ? hi : v);
  const lerp = (a, b, t) => a + (b - a) * t;

  /* ── 主题色解析（支持 #rgb / #rrggbb / rgb / rgba） ───────────────── */
  const _colorCache = new Map();
  function parseColor(str, fb) {
    const key = (str || '').trim();
    if (_colorCache.has(key)) return _colorCache.get(key);
    let out = fb;
    if (key.startsWith('#')) {
      const h = key.slice(1);
      if (h.length === 3) {
        out = [
          parseInt(h[0] + h[0], 16) / 255,
          parseInt(h[1] + h[1], 16) / 255,
          parseInt(h[2] + h[2], 16) / 255,
          1,
        ];
      } else if (h.length === 6 || h.length === 8) {
        out = [
          parseInt(h.slice(0, 2), 16) / 255,
          parseInt(h.slice(2, 4), 16) / 255,
          parseInt(h.slice(4, 6), 16) / 255,
          h.length === 8 ? parseInt(h.slice(6, 8), 16) / 255 : 1,
        ];
      }
    } else {
      const m = key.match(/rgba?\(([^)]+)\)/i);
      if (m) {
        const parts = m[1].replace(/\//g, ' ').split(/[ ,]+/).filter(Boolean).map(Number);
        if (parts.length >= 3 && parts.every(Number.isFinite)) {
          out = [parts[0] / 255, parts[1] / 255, parts[2] / 255, parts.length > 3 ? parts[3] : 1];
        }
      }
    }
    _colorCache.set(key, out);
    return out;
  }

  function readPalette() {
    const cs = getComputedStyle(document.body);
    const v = (k, fb) => (cs.getPropertyValue(k) || '').trim() || fb;
    const isDark = document.documentElement.dataset.theme === 'dark';
    const w1 = v('--lq-water-1', isDark ? '#7be9ff' : '#49d6ff');
    const w2 = v('--lq-water-2', isDark ? '#1ea4dc' : '#0d96d4');
    const wd = v('--lq-water-deep', isDark ? 'rgba(9,68,118,0.82)' : 'rgba(7,98,154,0.74)');
    const ca = v('--lq-caustic', isDark ? 'rgba(205,248,255,0.72)' : 'rgba(255,255,255,0.82)');
    const tb = v('--lq-tube-bg', isDark ? 'rgba(6,20,34,0.40)' : 'rgba(18,74,116,0.12)');
    const te = v('--lq-tube-edge', isDark ? 'rgba(182,238,255,0.42)' : 'rgba(255,255,255,0.88)');
    const bf = v('--lq-buf', isDark ? 'rgba(120,218,252,0.22)' : 'rgba(22,140,202,0.20)');
    return {
      isDark,
      water1: w1,
      water2: w2,
      waterDeep: wd,
      caustic: ca,
      spec: v('--lq-spec', 'rgba(255,255,255,0.94)'),
      tubeBg: tb,
      tubeEdge: te,
      bufFill: bf,
      prism: v('--lq-prism', isDark ? 'rgba(92,224,255,0.46)' : 'rgba(66,196,245,0.42)'),
      rgba: {
        w1: parseColor(w1, [0.48, 0.91, 1.0, 1.0]),
        w2: parseColor(w2, [0.12, 0.64, 0.86, 1.0]),
        wd: parseColor(wd, [0.04, 0.27, 0.46, 0.82]),
        ca: parseColor(ca, [0.80, 0.97, 1.0, 0.72]),
        tb: parseColor(tb, [0.02, 0.08, 0.13, 0.40]),
        te: parseColor(te, [0.71, 0.93, 1.0, 0.42]),
        bf: parseColor(bf, [0.47, 0.85, 0.99, 0.22]),
      },
    };
  }

  /* ── ② 安全 Web Audio 双通道探针（energy + bass 鼓点瞬态） ────────── */
  const meter = {
    audio: null,
    ctx: null,
    analyser: null,
    src: null,
    bins: null,
    energy: 0,
    bass: 0,
    bassBase: 0,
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
        analyser.smoothingTimeConstant = 0.72;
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

  function sampleAudio(dt) {
    let rawE = 0;
    let rawB = 0;
    const playing = !!(meter.audio && !meter.audio.paused && meter.audio.src);
    if (playing && meter.analyser && meter.bins && !meter.failed) {
      try {
        meter.analyser.getByteFrequencyData(meter.bins);
        const nE = Math.min(15, meter.bins.length);
        let sumE = 0;
        for (let i = 0; i < nE; i++) sumE += meter.bins[i];
        rawE = nE ? sumE / (nE * 255) : 0;

        const nB = Math.min(5, meter.bins.length);
        let sumB = 0;
        for (let i = 0; i < nB; i++) sumB += meter.bins[i];
        rawB = nB ? sumB / (nB * 255) : 0;
      } catch (_) {
        rawE = 0;
        rawB = 0;
      }
    }
    /* 未激活或纯本地静音时给柔和自然呼吸基底，避免完全静止 */
    if (playing && rawE < 0.006) {
      const t = performance.now() * 0.0032;
      rawE = 0.16 + 0.08 * Math.sin(t) + 0.04 * Math.sin(t * 2.1);
      rawB = 0.18 + 0.12 * Math.max(0, Math.sin(t * 1.45));
    }
    const kE = rawE > meter.energy ? 11.0 : 4.2;
    meter.energy = lerp(meter.energy, rawE, clamp(dt * kE, 0, 1));

    meter.bassBase = lerp(meter.bassBase, rawB, clamp(dt * 3.0, 0, 1));
    const transient = clamp((rawB - meter.bassBase * 0.84) * 2.1 + rawB * 0.42, 0, 1);
    const kB = transient > meter.bass ? 18.0 : 5.2;
    meter.bass = lerp(meter.bass, playing ? transient : 0, clamp(dt * kB, 0, 1));
    return { energy: meter.energy, bass: meter.bass };
  }

  /* ── WebGL2 GLSL ES 3.00 着色器源码 ───────────────────────────────── */
  const VERT_SRC = `#version 300 es
  in vec2 a_pos;
  out vec2 v_uv;
  void main() {
    v_uv = a_pos * 0.5 + 0.5;
    gl_Position = vec4(a_pos, 0.0, 1.0);
  }`;

  const FRAG_SRC = `#version 300 es
  precision highp float;
  in vec2 v_uv;
  out vec4 fragColor;

  uniform vec2 u_res;
  uniform float u_time;
  uniform float u_prog;
  uniform float u_buf;
  uniform float u_expand;
  uniform float u_drag;
  uniform float u_dragVel;
  uniform float u_play;
  uniform float u_energy;
  uniform float u_bass;
  uniform float u_dark;
  uniform vec4 u_ripples[4];
  uniform vec3 u_w1;
  uniform vec3 u_w2;
  uniform vec3 u_wd;
  uniform vec3 u_caustic;
  uniform vec4 u_tubeBg;
  uniform vec4 u_tubeEdge;
  uniform vec4 u_bufCol;

  float sdCapsuleH(vec2 p, float x0, float x1, float cy, float r) {
    float cx = clamp(p.x, x0, x1);
    return length(vec2(p.x - cx, p.y - cy)) - r;
  }

  float sdEllipse(vec2 p, vec2 r) {
    vec2 q = p / r;
    float k0 = length(q);
    float k1 = length(q / r);
    return k0 * (k0 - 1.0) / max(k1, 1e-4);
  }

  /* 双层域扭曲干涉焦散：平滑、有机、无硬网格感 */
  float causticField(vec2 uv, float t) {
    vec2 p = uv;
    float warp1 = sin(p.x * 1.45 - t * 0.92 + sin(p.y * 2.1 + t * 0.55) * 0.65);
    float warp2 = cos(p.x * 2.15 + t * 0.68 - cos(p.y * 1.8 - t * 0.48) * 0.58);
    float a = sin((p.x * 2.2 + warp1 * 0.85) + (p.y * 2.6 + warp2 * 0.55) - t * 1.05);
    float b = sin((p.x * 3.1 - warp2 * 0.72) - (p.y * 2.0 + warp1 * 0.62) + t * 0.82);
    float ridge = 1.0 - abs(a * b);
    return pow(clamp(ridge, 0.0, 1.0), 3.6);
  }

  float rippleSum(float nx) {
    float s = 0.0;
    for (int i = 0; i < 4; i++) {
      vec4 rp = u_ripples[i];
      if (rp.z > 0.002 && rp.y >= 0.0 && rp.y < 1.8) {
        float dist = abs(nx - rp.x);
        float front = rp.y * 0.34;
        float env = exp(-rp.y * 2.35) * exp(-abs(dist - front) * 26.0);
        s += sin((dist - front) * 85.0) * env * rp.z;
      }
    }
    return s;
  }

  /* 采样槽内光学像素（用于主槽渲染以及透镜滑块 1.18x 折射放大） */
  vec4 sampleTide(vec2 p, float x0, float x1, float cy, float gh, float halfH) {
    float dTube = sdCapsuleH(p, x0, x1, cy, halfH);
    float tubeMask = 1.0 - smoothstep(-0.75, 0.95, dTube);
    if (tubeMask <= 0.001) return vec4(0.0);

    float span = max(1.0, x1 - x0);
    float nx = clamp((p.x - x0) / span, 0.0, 1.0);
    float ny = clamp((p.y - cy) / max(1.0, halfH), -1.0, 1.0);
    float nz = sqrt(max(0.06, 1.0 - ny * ny));
    float fresnel = pow(1.0 - nz, 2.3);

    /* 1. 未播玻璃内腔底 + 顶/底镜面反射 */
    vec3 col = u_tubeBg.rgb;
    float alpha = u_tubeBg.a;

    /* 玻璃管内顶部柔光弧与底边回光 */
    float topRefl = exp(-pow((ny + 0.62) * 3.1, 2.0)) * mix(0.28, 0.16, u_dark);
    float botRefl = exp(-pow((ny - 0.72) * 3.6, 2.0)) * mix(0.18, 0.10, u_dark);
    col = mix(col, vec3(1.0), topRefl * 0.85 + botRefl * 0.45);
    alpha = clamp(alpha + topRefl * 0.35 + botRefl * 0.18, 0.0, 0.98);

    /* 2. 缓冲雾光 */
    float bufEdge = x0 + u_buf * span;
    float bufMask = 1.0 - smoothstep(bufEdge - 6.0, bufEdge + 2.0, p.x);
    if (u_buf > 0.005) {
      col = mix(col, u_bufCol.rgb, bufMask * u_bufCol.a * 1.15);
      alpha = max(alpha, bufMask * u_bufCol.a * 1.05);
    }

    /* 3. 已播冰海棱镜晶液 + 表面张力弯月面 + 扩散波纹 */
    float rip = rippleSum(nx);
    float waveAmt = mix(0.18, 1.0, u_play) * (0.65 + u_energy * 0.95 + u_bass * 0.75);
    float meniscusCurve = (1.0 - ny * ny) * (2.6 + u_expand * 1.4);
    float dragLean = u_dragVel * ny * 3.6;
    float frontWave = sin(ny * 3.8 + u_time * 2.1) * (0.45 * waveAmt) + rip * 4.2;
    float frontX = x0 + u_prog * span + meniscusCurve + dragLean + frontWave;
    float liqMask = (u_prog > 0.001) ? (1.0 - smoothstep(frontX - 1.3, frontX + 1.3, p.x)) : 0.0;

    if (liqMask > 0.002) {
      /* 圆柱透镜折射采样坐标 */
      float refractY = ny * (0.72 + 0.28 * nz);
      vec2 cuv1 = vec2(p.x * 0.048 - u_time * (0.58 + u_energy * 0.35), refractY * 1.7 + sin(nx * 14.0 + u_time * 0.9) * 0.22);
      vec2 cuv2 = vec2(p.x * 0.072 + u_time * (0.41 + u_energy * 0.24), refractY * 2.1 - cos(nx * 20.0 - u_time * 0.7) * 0.18);

      float c1 = causticField(cuv1, u_time * 0.85);
      float c2 = causticField(cuv2, -u_time * 0.62);
      float cMix = clamp((c1 * 0.68 + c2 * 0.56) * (0.55 + u_play * 0.45 + u_energy * 0.65 + u_bass * 0.60), 0.0, 1.35);

      /* 垂直光液景深渐变：上清透冰青、中湛蓝、下深海折射 */
      float depthT = smoothstep(-0.92, 0.95, ny + sin(nx * 18.0 - u_time * 1.9) * 0.08 * waveAmt + rip * 0.35);
      vec3 bodyCol = mix(u_w1, u_w2, clamp(depthT * 0.78, 0.0, 1.0));
      bodyCol = mix(bodyCol, u_wd, smoothstep(0.32, 1.05, depthT) * mix(0.62, 0.82, u_dark));

      /* 前沿高亮度流动光核（靠近当前进度） */
      float leadGlow = exp(-pow((frontX - p.x) / (18.0 + u_expand * 12.0), 2.0));
      bodyCol += mix(vec3(0.08, 0.24, 0.32), vec3(0.18, 0.34, 0.42), u_dark) * leadGlow * (0.55 + u_bass * 0.45);

      /* 焦散光网与脉冲闪烁 */
      vec3 cTint = mix(vec3(1.0, 1.0, 1.0), u_caustic, mix(0.28, 0.52, u_dark));
      bodyCol = mix(bodyCol, cTint, clamp(cMix * mix(0.46, 0.62, u_dark), 0.0, 0.78));

      /* 克制 RGB 棱镜色散（集中在弯月面前沿与上下玻璃内壁） */
      float dispMask = clamp(leadGlow * 0.85 + fresnel * 0.78, 0.0, 1.0);
      vec2 dispOff = vec2(1.4, -0.5) * (0.45 + u_expand * 0.55);
      float cR = causticField(cuv1 + dispOff * 0.025, u_time * 0.85);
      float cB = causticField(cuv1 - dispOff * 0.025, u_time * 0.85);
      vec3 prism = vec3(cR * 0.95, (cR + cB) * 0.36, cB * 1.15) * dispMask * (0.28 + u_bass * 0.26);
      bodyCol += prism * mix(0.55, 0.85, u_dark);

      /* 扩散波纹的清透高光峰 */
      bodyCol += vec3(0.75, 0.95, 1.0) * max(0.0, rip) * 0.58;

      /* 管顶锐利液面镜面反射丝带 + 底沿全反射亮带 */
      float hiLine = exp(-pow((ny + 0.56 - sin(nx * 26.0 - u_time * 2.4) * 0.04 * waveAmt) * (4.4 + u_expand * 0.8), 2.0));
      float loLine = exp(-pow((ny - 0.74) * 5.2, 2.0));
      bodyCol = mix(bodyCol, vec3(1.0), hiLine * mix(0.62, 0.52, u_dark));
      bodyCol += mix(vec3(0.85, 0.96, 1.0), vec3(0.45, 0.88, 1.0), u_dark) * loLine * 0.38;

      /* 弯月面前沿亮缘 */
      float rimFront = exp(-pow((p.x - frontX) * 0.85, 2.0)) * (0.72 + u_bass * 0.25);
      bodyCol = mix(bodyCol, vec3(1.0, 1.0, 1.0), rimFront * 0.78);

      float liqAlpha = mix(0.88, 0.94, u_dark);
      col = mix(col, bodyCol, liqMask);
      alpha = mix(alpha, liqAlpha, liqMask);
    }

    /* 4. 立体玻璃管外沿细锐描边（上沿偏暖白高光、下沿带冰青棱镜回光） */
    float rim = exp(-pow((dTube + 0.55) / 0.85, 2.0));
    vec3 rimCol = mix(u_tubeEdge.rgb, vec3(0.56, 0.92, 1.0), smoothstep(-0.3, 0.8, ny) * 0.45);
    col = mix(col, rimCol, rim * clamp(u_tubeEdge.a * mix(1.0, 1.25, u_expand), 0.0, 0.95));
    alpha = max(alpha, rim * u_tubeEdge.a * 0.85);

    return vec4(col, alpha) * tubeMask;
  }

  void main() {
    vec2 p = vec2(v_uv.x * u_res.x, (1.0 - v_uv.y) * u_res.y);
    float cy = u_res.y * 0.5;
    float gh = mix(11.5, 19.5, u_expand);
    float halfH = gh * 0.5;
    float x0 = halfH + 2.5;
    float x1 = max(x0 + 4.0, u_res.x - halfH - 2.5);

    /* 基础琉璃光液槽 */
    vec4 base = sampleTide(p, x0, x1, cy, gh, halfH);

    /* 5. 同着色器内 iOS 26 弹性液态玻璃微透镜滑块 */
    float velAbs = clamp(abs(u_dragVel), 0.0, 1.0);
    float rxBase = mix(6.8, 10.6, u_expand);
    float ryBase = mix(6.8, 9.0, u_expand);
    float lensRx = mix(rxBase, 14.5 + velAbs * 4.5, u_drag);
    float lensRy = mix(ryBase, 10.2 - velAbs * 0.8, u_drag);
    float span = max(1.0, x1 - x0);
    float lx = clamp(x0 + u_prog * span, lensRx + 2.0, u_res.x - lensRx - 2.0);
    vec2 lp = p - vec2(lx, cy);
    float dLens = sdEllipse(lp, vec2(lensRx, lensRy));

    /* 透镜外柔投影 + 淡冰青辉光 */
    float shadow = exp(-pow(max(0.0, sdEllipse(lp - vec2(0.0, 1.4), vec2(lensRx, lensRy))) / 3.8, 1.6))
                   * mix(0.24, 0.42, u_dark) * (1.0 - smoothstep(-1.0, 0.5, dLens));
    vec3 outCol = mix(vec3(0.02, 0.09, 0.16), base.rgb, base.a);
    float outA = max(base.a, shadow);

    float lensGlow = exp(-pow(max(0.0, dLens) / 5.5, 1.5)) * (0.20 + u_expand * 0.18 + u_bass * 0.22);
    outCol = mix(outCol, mix(vec3(0.35, 0.85, 1.0), vec3(0.55, 0.94, 1.0), u_dark), lensGlow * (1.0 - smoothstep(-0.8, 0.2, dLens)));
    outA = max(outA, lensGlow * 0.65);

    /* 透镜内部：真光学 1.18x 折射放大 + 边缘微色散 + 双高光弧 */
    float lensMask = 1.0 - smoothstep(-0.7, 0.85, dLens);
    if (lensMask > 0.002) {
      vec2 luv = lp / vec2(lensRx, lensRy);
      float r2 = clamp(dot(luv, luv), 0.0, 1.0);
      float lnz = sqrt(max(0.0, 1.0 - r2));
      float lfres = pow(1.0 - lnz, 2.2);

      /* 凸透镜折射偏移：中心放大 1.18x，边缘弯曲加微色散 */
      vec2 mag = lp / mix(1.16, 1.24, u_drag) - lp * lfres * 0.34;
      vec2 chroma = normalize(lp + vec2(1e-4)) * lfres * (1.55 + u_drag * 0.85);
      vec4 sR = sampleTide(vec2(lx, cy) + mag + chroma, x0, x1, cy, gh, halfH);
      vec4 sG = sampleTide(vec2(lx, cy) + mag, x0, x1, cy, gh, halfH);
      vec4 sB = sampleTide(vec2(lx, cy) + mag - chroma, x0, x1, cy, gh, halfH);
      vec3 lensBg = vec3(sR.r, sG.g, sB.b);

      /* 清透水晶基底色（让透镜哪怕在未播透明段也晶莹立体） */
      vec3 crystalBase = mix(vec3(0.94, 0.985, 1.0), vec3(0.76, 0.94, 1.0), u_dark);
      vec3 lensCol = mix(crystalBase, lensBg, sG.a * 0.68);
      lensCol = mix(lensCol, vec3(1.0), mix(0.26, 0.16, u_dark));

      /* 内部底部冰青焦散聚光 */
      float innerCaustic = exp(-pow(length(luv - vec2(0.08, 0.56)) * 2.1, 2.0)) * (0.48 + u_bass * 0.3);
      lensCol += mix(vec3(0.24, 0.72, 0.96), vec3(0.42, 0.92, 1.0), u_dark) * innerCaustic * 0.55;

      /* 边缘微色散棱镜环 */
      vec3 rimPrism = mix(vec3(1.0, 0.86, 0.96), vec3(0.56, 0.96, 1.0), smoothstep(-0.6, 0.6, luv.x));
      lensCol = mix(lensCol, rimPrism, lfres * 0.55);

      /* 顶部弧形主高光 + 左下反光点 */
      float specMain = exp(-pow(length((luv - vec2(-0.22, -0.44)) * vec2(1.0, 1.85)) * 2.8, 2.0));
      float specSub = exp(-pow(length(luv - vec2(0.28, 0.42)) * 4.5, 2.0));
      lensCol = mix(lensCol, vec3(1.0), clamp(specMain * 0.92 + specSub * 0.42, 0.0, 1.0));

      /* 锐利玻璃外框 */
      float lensRim = exp(-pow((dLens + 0.55) / 0.8, 2.0));
      lensCol = mix(lensCol, vec3(1.0), lensRim * mix(0.92, 0.84, u_dark));

      float lensAlpha = mix(0.90, 0.94, u_drag);
      outCol = mix(outCol, lensCol, lensMask);
      outA = mix(outA, lensAlpha, lensMask);
    }

    /* 预乘 alpha 输出 */
    fragColor = vec4(outCol * outA, outA);
  }`;

  function compileShader(gl, type, src) {
    const sh = gl.createShader(type);
    gl.shaderSource(sh, src);
    gl.compileShader(sh);
    if (!gl.getShaderParameter(sh, gl.COMPILE_STATUS)) {
      const log = gl.getShaderInfoLog(sh) || 'unknown';
      gl.deleteShader(sh);
      throw new Error(log);
    }
    return sh;
  }

  /* ── ① OpticalTide：WebGL2 主渲染器 + Canvas 2D 优雅兜底 ─────────── */
  class OpticalTide {
    constructor(host, canvas) {
      this.host = host;
      this.cv = canvas;
      this.w = 0;
      this.h = 0;
      this.dpr = 1;
      this.time = 0;
      this.prog = 0;
      this.buf = 0;
      this.holdProg = null;
      this.hovering = false;
      this.dragging = false;
      this.expand = 0;
      this.drag = 0;
      this.play = 0;
      this.dragVel = 0;
      this.lastProg = 0;
      this.frames = 0;
      this.ripples = new Float32Array(16); /* 4 x (normX, age, strength, 0) */
      this.rippleCursor = 0;
      this.renderer = '2d';
      this.gl = null;
      this.ctx2d = null;
      this.u = null;
      this.program = null;
      this.vbo = null;
      this._initGL();
      this.resize();
    }

    _initGL() {
      let gl = null;
      try {
        gl = this.cv.getContext('webgl2', {
          alpha: true,
          antialias: false,
          premultipliedAlpha: true,
          preserveDrawingBuffer: true,
        });
      } catch (_) {
        gl = null;
      }
      if (!gl) {
        this.renderer = '2d';
        this.ctx2d = this.cv.getContext('2d');
        return;
      }
      try {
        const vs = compileShader(gl, gl.VERTEX_SHADER, VERT_SRC);
        const fs = compileShader(gl, gl.FRAGMENT_SHADER, FRAG_SRC);
        const prog = gl.createProgram();
        gl.attachShader(prog, vs);
        gl.attachShader(prog, fs);
        gl.linkProgram(prog);
        gl.deleteShader(vs);
        gl.deleteShader(fs);
        if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) {
          throw new Error(gl.getProgramInfoLog(prog) || 'link failed');
        }
        const vbo = gl.createBuffer();
        gl.bindBuffer(gl.ARRAY_BUFFER, vbo);
        gl.bufferData(
          gl.ARRAY_BUFFER,
          new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]),
          gl.STATIC_DRAW
        );
        const loc = gl.getAttribLocation(prog, 'a_pos');
        gl.enableVertexAttribArray(loc);
        gl.vertexAttribPointer(loc, 2, gl.FLOAT, false, 0, 0);

        this.gl = gl;
        this.program = prog;
        this.vbo = vbo;
        this.u = {
          res: gl.getUniformLocation(prog, 'u_res'),
          time: gl.getUniformLocation(prog, 'u_time'),
          prog: gl.getUniformLocation(prog, 'u_prog'),
          buf: gl.getUniformLocation(prog, 'u_buf'),
          expand: gl.getUniformLocation(prog, 'u_expand'),
          drag: gl.getUniformLocation(prog, 'u_drag'),
          dragVel: gl.getUniformLocation(prog, 'u_dragVel'),
          play: gl.getUniformLocation(prog, 'u_play'),
          energy: gl.getUniformLocation(prog, 'u_energy'),
          bass: gl.getUniformLocation(prog, 'u_bass'),
          dark: gl.getUniformLocation(prog, 'u_dark'),
          ripples: gl.getUniformLocation(prog, 'u_ripples[0]'),
          w1: gl.getUniformLocation(prog, 'u_w1'),
          w2: gl.getUniformLocation(prog, 'u_w2'),
          wd: gl.getUniformLocation(prog, 'u_wd'),
          caustic: gl.getUniformLocation(prog, 'u_caustic'),
          tubeBg: gl.getUniformLocation(prog, 'u_tubeBg'),
          tubeEdge: gl.getUniformLocation(prog, 'u_tubeEdge'),
          bufCol: gl.getUniformLocation(prog, 'u_bufCol'),
        };
        this.renderer = 'webgl2';
      } catch (err) {
        try {
          console.warn('[BgmLiquid] WebGL2 shader fallback to 2D:', err);
        } catch (_) {}
        this.gl = null;
        this.renderer = '2d';
        this.ctx2d = this.cv.getContext('2d');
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
      if (this.gl) {
        this.gl.viewport(0, 0, this.cv.width, this.cv.height);
      }
    }

    splash(normX, impulse = 0.85) {
      const slot = (this.rippleCursor % 4) * 4;
      this.rippleCursor++;
      this.ripples[slot] = clamp(normX, 0, 1);
      this.ripples[slot + 1] = 0;
      this.ripples[slot + 2] = clamp(Math.abs(impulse), 0.1, 1.5);
      this.ripples[slot + 3] = 0;
    }

    update(dt, prog, buf, playing, energy, bass) {
      const safeDt = Math.min(0.033, Math.max(0.001, dt));
      const targetProg = clamp(this.holdProg != null ? this.holdProg : prog, 0, 1);
      const rawVel = (targetProg - this.lastProg) / safeDt;
      this.lastProg = targetProg;
      this.prog = targetProg;
      this.buf = clamp(buf, 0, 1);

      const targetExpand = this.hovering || this.dragging ? 1 : 0;
      const targetDrag = this.dragging ? 1 : 0;
      const targetPlay = playing ? 1 : 0;

      this.expand = lerp(this.expand, targetExpand, clamp(safeDt * (targetExpand ? 13 : 7.5), 0, 1));
      this.drag = lerp(this.drag, targetDrag, clamp(safeDt * (targetDrag ? 16 : 9), 0, 1));
      this.play = lerp(this.play, targetPlay, clamp(safeDt * (targetPlay ? 4.5 : 2.0), 0, 1));

      const velClamped = clamp(rawVel * (this.dragging ? 0.24 : 0.08), -1, 1);
      this.dragVel = lerp(this.dragVel, this.dragging ? velClamped : 0, clamp(safeDt * 12, 0, 1));

      if (!RM.matches) {
        this.time += safeDt * (0.55 + this.play * (0.95 + energy * 0.75 + bass * 0.4));
      }

      for (let i = 0; i < 4; i++) {
        const k = i * 4;
        if (this.ripples[k + 2] > 0.002) {
          this.ripples[k + 1] += safeDt;
          if (this.ripples[k + 1] > 1.8) {
            this.ripples[k + 2] = 0;
          }
        }
      }
    }

    draw(pal, playing, energy, bass) {
      if (this.w < 4 || this.h < 4) return;
      if (this.gl && this.renderer === 'webgl2') {
        const gl = this.gl;
        const u = this.u;
        const rc = pal.rgba;
        gl.useProgram(this.program);
        gl.bindBuffer(gl.ARRAY_BUFFER, this.vbo);
        gl.clearColor(0, 0, 0, 0);
        gl.clear(gl.COLOR_BUFFER_BIT);
        gl.uniform2f(u.res, this.w, this.h);
        gl.uniform1f(u.time, this.time);
        gl.uniform1f(u.prog, this.prog);
        gl.uniform1f(u.buf, this.buf);
        gl.uniform1f(u.expand, this.expand);
        gl.uniform1f(u.drag, this.drag);
        gl.uniform1f(u.dragVel, this.dragVel);
        gl.uniform1f(u.play, this.play);
        gl.uniform1f(u.energy, energy);
        gl.uniform1f(u.bass, bass);
        gl.uniform1f(u.dark, pal.isDark ? 1.0 : 0.0);
        gl.uniform4fv(u.ripples, this.ripples);
        gl.uniform3f(u.w1, rc.w1[0], rc.w1[1], rc.w1[2]);
        gl.uniform3f(u.w2, rc.w2[0], rc.w2[1], rc.w2[2]);
        gl.uniform3f(u.wd, rc.wd[0], rc.wd[1], rc.wd[2]);
        gl.uniform3f(u.caustic, rc.ca[0], rc.ca[1], rc.ca[2]);
        gl.uniform4f(u.tubeBg, rc.tb[0], rc.tb[1], rc.tb[2], rc.tb[3]);
        gl.uniform4f(u.tubeEdge, rc.te[0], rc.te[1], rc.te[2], rc.te[3]);
        gl.uniform4f(u.bufCol, rc.bf[0], rc.bf[1], rc.bf[2], rc.bf[3]);
        gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
        this.frames++;
        return;
      }
      this._draw2D(pal, playing, energy, bass);
    }

    _draw2D(pal, playing, energy, bass) {
      const ctx = this.ctx2d;
      if (!ctx) return;
      const w = this.w;
      const h = this.h;
      const gh = lerp(11.5, 19.5, this.expand);
      const gy = (h - gh) * 0.5;
      const rad = gh * 0.5;
      const x0 = 2.5;
      const tw = Math.max(4, w - 5);
      const fillW = tw * this.prog;

      ctx.save();
      ctx.scale(this.dpr, this.dpr);
      ctx.clearRect(0, 0, w, h);

      const pill = (x, y, rw, rh, rr) => {
        const r = Math.min(rr, rw * 0.5, rh * 0.5);
        ctx.beginPath();
        ctx.moveTo(x + r, y);
        ctx.arcTo(x + rw, y, x + rw, y + rh, r);
        ctx.arcTo(x + rw, y + rh, x, y + rh, r);
        ctx.arcTo(x, y + rh, x, y, r);
        ctx.arcTo(x, y, x + rw, y, r);
        ctx.closePath();
      };

      pill(x0, gy, tw, gh, rad);
      ctx.fillStyle = pal.tubeBg;
      ctx.fill();

      ctx.save();
      pill(x0 + 0.5, gy + 0.5, tw - 1, gh - 1, rad - 0.5);
      ctx.clip();
      if (this.buf > 0.005) {
        ctx.fillStyle = pal.bufFill;
        ctx.fillRect(x0, gy, tw * this.buf, gh);
      }
      if (fillW > 1) {
        const grad = ctx.createLinearGradient(0, gy, 0, gy + gh);
        grad.addColorStop(0, pal.water1);
        grad.addColorStop(0.55, pal.water2);
        grad.addColorStop(1, pal.waterDeep);
        ctx.fillStyle = grad;
        ctx.fillRect(x0, gy, fillW, gh);
        ctx.fillStyle = pal.caustic;
        ctx.globalAlpha = playing ? 0.25 + energy * 0.2 + bass * 0.2 : 0.14;
        ctx.fillRect(x0, gy + gh * 0.2, fillW, gh * 0.22);
        ctx.globalAlpha = 1;
      }
      ctx.restore();

      pill(x0 + 0.5, gy + 0.5, tw - 1, gh - 1, rad - 0.5);
      ctx.strokeStyle = pal.tubeEdge;
      ctx.lineWidth = 1;
      ctx.stroke();

      const rx = lerp(lerp(6.8, 10.6, this.expand), 14.5 + Math.abs(this.dragVel) * 4, this.drag);
      const ry = lerp(lerp(6.8, 9.0, this.expand), 10.2, this.drag);
      const lx = clamp(x0 + fillW, rx + 2, w - rx - 2);
      const ly = h * 0.5;
      ctx.beginPath();
      ctx.ellipse(lx, ly, rx, ry, 0, 0, Math.PI * 2);
      const lg = ctx.createRadialGradient(lx - rx * 0.3, ly - ry * 0.3, 1, lx, ly, Math.max(rx, ry));
      lg.addColorStop(0, 'rgba(255,255,255,0.96)');
      lg.addColorStop(0.65, pal.isDark ? 'rgba(170,238,255,0.72)' : 'rgba(215,244,255,0.86)');
      lg.addColorStop(1, pal.water2);
      ctx.fillStyle = lg;
      ctx.fill();
      ctx.strokeStyle = pal.spec;
      ctx.lineWidth = 1.1;
      ctx.stroke();

      ctx.restore();
      this.frames++;
    }
  }

  /* ── ①b OrbitalPlayButton：随鼠标 3D 旋转的透明卫星轨道球体（无地球实体） ── */
  const ORB_SPECS = [
    /* 4 条交错倾角 / 升交点 / 微差半径 / 双向角速度的 3D 轨道 */
    { inc: 0.42, asc: 0.21, rMul: 0.88, speed: 0.92, sats: [0.4, 3.55], tint: 0 },
    { inc: 1.19, asc: 2.06, rMul: 0.94, speed: -0.74, sats: [1.3], tint: 1 },
    { inc: 2.02, asc: 3.94, rMul: 0.99, speed: 1.14, sats: [2.2, 5.1], tint: 2 },
    { inc: 2.69, asc: 5.45, rMul: 0.84, speed: -1.06, sats: [0.95], tint: 1 },
  ];

  class OrbitalPlayButton {
    constructor(btn, bar, canvas) {
      this.btn = btn;
      this.bar = bar;
      this.cv = canvas;
      this.ctx = canvas.getContext('2d');
      this.w = 0;
      this.h = 0;
      this.dpr = 1;
      this.frames = 0;
      this.rotX = 0.28;
      this.rotY = -0.35;
      this.targetX = 0.28;
      this.targetY = -0.35;
      this.velX = 0;
      this.velY = 0;
      this.phase = 0;
      this.hover = false;
      this.lastPX = null;
      this.lastPY = null;
      this._bind();
      this.resize();
    }

    _bind() {
      const btn = this.btn;
      btn.addEventListener('pointerenter', (e) => {
        this.hover = true;
        this.lastPX = e.clientX;
        this.lastPY = e.clientY;
      }, { passive: true });
      btn.addEventListener('pointermove', (e) => {
        const r = btn.getBoundingClientRect();
        const dx = clamp((e.clientX - (r.left + r.width * 0.5)) / (r.width * 0.5), -1.3, 1.3);
        const dy = clamp((e.clientY - (r.top + r.height * 0.5)) / (r.height * 0.5), -1.3, 1.3);
        this.targetY = -0.35 + dx * 0.95;
        this.targetX = 0.28 - dy * 0.85;
        if (this.lastPX != null && this.lastPY != null) {
          const mdx = clamp(e.clientX - this.lastPX, -40, 40);
          const mdy = clamp(e.clientY - this.lastPY, -40, 40);
          this.velY += mdx * 0.048;
          this.velX -= mdy * 0.042;
        }
        this.lastPX = e.clientX;
        this.lastPY = e.clientY;
      }, { passive: true });
      btn.addEventListener('pointerleave', () => {
        this.hover = false;
        this.lastPX = null;
        this.lastPY = null;
        this.targetX = 0.28;
        this.targetY = -0.35;
      }, { passive: true });

      if (this.bar) {
        this.bar.addEventListener('pointermove', (e) => {
          if (this.hover) return;
          const r = btn.getBoundingClientRect();
          const dx = clamp((e.clientX - (r.left + r.width * 0.5)) / 360, -1, 1);
          const dy = clamp((e.clientY - (r.top + r.height * 0.5)) / 180, -1, 1);
          this.targetY = -0.35 + dx * 0.36;
          this.targetX = 0.28 - dy * 0.26;
        }, { passive: true });
        this.bar.addEventListener('pointerleave', () => {
          if (!this.hover) {
            this.targetX = 0.28;
            this.targetY = -0.35;
          }
        }, { passive: true });
      }
    }

    resize() {
      const rect = this.cv.getBoundingClientRect();
      if (rect.width < 8 || rect.height < 8) return;
      this.dpr = Math.min(2, window.devicePixelRatio || 1);
      this.w = rect.width;
      this.h = rect.height;
      this.cv.width = Math.max(2, Math.round(this.w * this.dpr));
      this.cv.height = Math.max(2, Math.round(this.h * this.dpr));
    }

    _project(x, y, z, cx, cy) {
      const fov = 140;
      const sc = fov / (fov - z);
      return { px: cx + x * sc, py: cy + y * sc, z, sc };
    }

    _rotPoint(x, y, z, rx, ry) {
      const cy = Math.cos(ry), sy = Math.sin(ry);
      const x1 = x * cy + z * sy;
      const z1 = -x * sy + z * cy;
      const cx = Math.cos(rx), sx = Math.sin(rx);
      const y2 = y * cx - z1 * sx;
      const z2 = y * sx + z1 * cx;
      return [x1, y2, z2];
    }

    _orbitPoint(spec, theta, baseR) {
      const r = baseR * spec.rMul;
      const ox = r * Math.cos(theta);
      const oy = r * Math.sin(theta);
      const ci = Math.cos(spec.inc), si = Math.sin(spec.inc);
      const y1 = oy * ci;
      const z1 = oy * si;
      const ca = Math.cos(spec.asc), sa = Math.sin(spec.asc);
      return [ox * ca - y1 * sa, ox * sa + y1 * ca, z1];
    }

    update(dt, playing, energy, bass) {
      const safeDt = Math.min(0.033, Math.max(0.001, dt));
      if (!RM.matches) {
        /* 惯性角速度衰减 + 弹性回追鼠标倾斜 */
        this.rotX += this.velX * safeDt;
        this.rotY += this.velY * safeDt;
        const damp = Math.exp(-3.4 * safeDt);
        this.velX *= damp;
        this.velY *= damp;
        if (!this.hover) {
          this.targetY += safeDt * (playing ? 0.34 : 0.08);
        }
        const k = clamp(safeDt * (this.hover ? 8.5 : 3.2), 0, 1);
        this.rotX = lerp(this.rotX, this.targetX, k);
        this.rotY = lerp(this.rotY, this.targetY, k);
        this.phase += safeDt * (playing ? 1.15 + energy * 0.55 + bass * 0.25 : 0.22);
      }
    }

    draw(pal, playing, bass) {
      const ctx = this.ctx;
      const w = this.w;
      const h = this.h;
      if (!ctx || w < 8 || h < 8) return;
      ctx.save();
      ctx.scale(this.dpr, this.dpr);
      ctx.clearRect(0, 0, w, h);

      const cx = w * 0.5;
      const cy = h * 0.5;
      const baseR = Math.min(w, h) * 0.415;
      const glassR = Math.min(w, h) * 0.395;
      const dark = pal.isDark;
      const orbitCols = dark
        ? ['125,235,255', '235,248,255', '175,205,255']
        : ['6,112,168', '16,162,212', '48,118,188'];
      const backCols = dark
        ? ['92,188,232', '185,220,242', '132,162,218']
        : ['22,94,142', '32,126,168', '58,108,162'];

      const drawHalf = (front) => {
        const segs = 56;
        for (let oi = 0; oi < ORB_SPECS.length; oi++) {
          const spec = ORB_SPECS[oi];
          const rgb = front ? orbitCols[spec.tint] : backCols[spec.tint];
          const baseAlpha = front
            ? (dark ? 0.72 + bass * 0.16 : 0.68 + bass * 0.14)
            : (dark ? 0.24 : 0.22);
          ctx.lineWidth = front ? 1.25 : 0.85;
          ctx.lineCap = 'round';
          for (let s = 0; s < segs; s++) {
            const t0 = (s / segs) * Math.PI * 2;
            const t1 = ((s + 1) / segs) * Math.PI * 2;
            const p0 = this._rotPoint(...this._orbitPoint(spec, t0, baseR), this.rotX, this.rotY);
            const p1 = this._rotPoint(...this._orbitPoint(spec, t1, baseR), this.rotX, this.rotY);
            const zm = (p0[2] + p1[2]) * 0.5;
            if ((zm >= 0) !== front) continue;
            const q0 = this._project(p0[0], p0[1], p0[2], cx, cy);
            const q1 = this._project(p1[0], p1[1], p1[2], cx, cy);
            const depthK = clamp(0.65 + (zm / baseR) * 0.35, 0.35, 1.0);
            ctx.beginPath();
            ctx.moveTo(q0.px, q0.py);
            ctx.lineTo(q1.px, q1.py);
            ctx.strokeStyle = `rgba(${rgb},${(baseAlpha * depthK).toFixed(3)})`;
            ctx.stroke();
          }

          /* 轨道上的卫星光点 + 28° 渐隐尾迹 */
          for (let si = 0; si < spec.sats.length; si++) {
            const th = spec.sats[si] + this.phase * spec.speed;
            const sp = this._rotPoint(...this._orbitPoint(spec, th, baseR), this.rotX, this.rotY);
            if ((sp[2] >= 0) !== front) continue;
            const dir = spec.speed >= 0 ? -1 : 1;
            const tailSteps = 7;
            for (let k = 0; k < tailSteps; k++) {
              const ta = th + dir * k * 0.07;
              const tb = th + dir * (k + 1) * 0.07;
              const a3 = this._rotPoint(...this._orbitPoint(spec, ta, baseR), this.rotX, this.rotY);
              const b3 = this._rotPoint(...this._orbitPoint(spec, tb, baseR), this.rotX, this.rotY);
              const qa = this._project(a3[0], a3[1], a3[2], cx, cy);
              const qb = this._project(b3[0], b3[1], b3[2], cx, cy);
              const f = (1 - k / tailSteps) * (front ? 0.85 : 0.35);
              ctx.beginPath();
              ctx.moveTo(qa.px, qa.py);
              ctx.lineTo(qb.px, qb.py);
              ctx.lineWidth = front ? 1.75 : 1.05;
              ctx.strokeStyle = `rgba(${front ? (dark ? '240,252,255' : '6,112,168') : rgb},${f.toFixed(3)})`;
              ctx.stroke();
            }
            const q = this._project(sp[0], sp[1], sp[2], cx, cy);
            const rSat = (front ? 2.15 : 1.35) + (playing ? bass * 0.45 : 0);
            if (front) {
              const glow = ctx.createRadialGradient(q.px, q.py, 0.2, q.px, q.py, rSat * 3.1);
              glow.addColorStop(0, dark ? 'rgba(235,252,255,0.95)' : 'rgba(22,175,232,0.85)');
              glow.addColorStop(1, 'rgba(120,225,255,0)');
              ctx.fillStyle = glow;
              ctx.beginPath();
              ctx.arc(q.px, q.py, rSat * 3.1, 0, Math.PI * 2);
              ctx.fill();
            }
            ctx.beginPath();
            ctx.arc(q.px, q.py, rSat, 0, Math.PI * 2);
            ctx.fillStyle = dark ? '#f4fcff' : (front ? '#05639c' : 'rgba(14,120,175,0.72)');
            ctx.fill();
          }
        }
      };

      /* 1. 后半侧交错轨道（无地球实体，纯粹空心透视） */
      drawHalf(false);

      /* 2. 极清透空心玻璃球缘（仅菲涅耳边缘环 + 左上弧形反光） */
      const shell = ctx.createRadialGradient(cx, cy, glassR * 0.62, cx, cy, glassR);
      shell.addColorStop(0, 'rgba(255,255,255,0)');
      shell.addColorStop(0.76, dark ? 'rgba(140,228,255,0.06)' : 'rgba(18,120,180,0.05)');
      shell.addColorStop(1, dark ? 'rgba(205,246,255,0.28)' : 'rgba(255,255,255,0.52)');
      ctx.beginPath();
      ctx.arc(cx, cy, glassR, 0, Math.PI * 2);
      ctx.fillStyle = shell;
      ctx.fill();

      ctx.beginPath();
      ctx.arc(cx, cy, glassR, -Math.PI * 0.92, -Math.PI * 0.42);
      ctx.strokeStyle = dark ? 'rgba(235,250,255,0.58)' : 'rgba(255,255,255,0.86)';
      ctx.lineWidth = 1.4;
      ctx.lineCap = 'round';
      ctx.stroke();

      /* 3. 前半侧交错轨道 + 明亮卫星光点 */
      drawHalf(true);

      ctx.restore();
      this.frames++;
    }
  }

  /* ── 总控制器 ─────────────────────────────────────────────────────── */
  const state = {
    inited: false,
    bar: null,
    audio: null,
    tide: null,
    orb: null,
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
    const { energy, bass } = sampleAudio(dt);

    if (state.bar) {
      state.bar.style.setProperty('--beat', (playing ? Math.max(energy, bass * 0.9) : 0).toFixed(3));
    }
    if (state.tide) {
      state.tide.update(dt, prog, buf, playing, energy, bass);
      state.tide.draw(state.pal, playing, energy, bass);
    }
    if (state.orb) {
      state.orb.update(dt, playing, energy, bass);
      state.orb.draw(state.pal, playing, bass);
    }
    state.raf = requestAnimationFrame(frame);
  }

  function init(opts) {
    if (!opts || !opts.bar || !opts.tide || !opts.tideCanvas) return;
    if (state.inited) return;
    state.inited = true;
    state.bar = opts.bar;
    state.audio = opts.audio || null;
    meter.audio = state.audio;
    state.pal = readPalette();
    state.tide = new OpticalTide(opts.tide, opts.tideCanvas);
    if (opts.playBtn && opts.orbCanvas) {
      state.orb = new OrbitalPlayButton(opts.playBtn, opts.bar, opts.orbCanvas);
    }

    if (window.ResizeObserver) {
      state.ro = new ResizeObserver(() => {
        if (state.tide) state.tide.resize();
        if (state.orb) state.orb.resize();
      });
      state.ro.observe(opts.bar);
      state.ro.observe(opts.tide);
      if (opts.orbCanvas) state.ro.observe(opts.orbCanvas);
    } else {
      window.addEventListener('resize', () => {
        if (state.tide) state.tide.resize();
        if (state.orb) state.orb.resize();
      });
    }

    opts.tide.addEventListener('pointerenter', () => {
      if (state.tide) state.tide.hovering = true;
    }, { passive: true });
    opts.tide.addEventListener('pointerleave', () => {
      if (state.tide && !state.tide.dragging) {
        state.tide.hovering = false;
        state.tide.holdProg = null;
      }
    }, { passive: true });

    new MutationObserver(() => {
      _colorCache.clear();
      state.pal = readPalette();
    }).observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });

    state.lastTs = performance.now();
    const { prog, buf, playing } = getProgress();
    state.tide.update(1 / 60, prog, buf, playing, 0, 0);
    state.tide.draw(state.pal, playing, 0, 0);
    if (state.orb) {
      state.orb.update(1 / 60, playing, 0, 0);
      state.orb.draw(state.pal, playing, 0);
    }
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
    setDragging(flag) {
      if (!state.tide) return;
      state.tide.dragging = !!flag;
      if (flag) state.tide.hovering = true;
    },
    splash(normX, impulse) {
      if (state.tide) state.tide.splash(normX, impulse);
    },
    pulseDrops() {},
    resize() {
      if (state.tide) state.tide.resize();
      if (state.orb) state.orb.resize();
    },
    stats() {
      return {
        inited: state.inited,
        renderer: state.tide ? state.tide.renderer : 'none',
        frames: state.tide ? state.tide.frames : 0,
        orbFrames: state.orb ? state.orb.frames : 0,
        tideW: state.tide ? state.tide.cv.width : 0,
        tideH: state.tide ? state.tide.cv.height : 0,
        expand: state.tide ? +state.tide.expand.toFixed(3) : 0,
        drag: state.tide ? +state.tide.drag.toFixed(3) : 0,
        audioEnergy: +meter.energy.toFixed(3),
        audioBass: +meter.bass.toFixed(3),
        audioFailed: meter.failed,
      };
    },
  };
})();
