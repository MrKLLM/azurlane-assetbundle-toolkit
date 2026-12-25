# -*- coding: utf-8 -*-
"""l2d_drag_longpress_probe.py — 验证官方 ship_l2d 拖拽与长按双交互（含拉破丝袜方向与长按读秒）。

代表样本（3 个）：
  1. qianwei_2（前卫·摇摆不定的伪装）：
     - ① 在 TouchDrag 上向下拖拽 200px 并保持 0.6s ⇒ touchdrag 升至 >0.95 且播出 touch_drag；
     - ② 回默认后在 TouchDrag 上原地长按 0.85s ⇒ 自动平滑拉满并播出 touch_drag。
  2. xinzexi_3（新泽西·盛夏的闲暇）：
     - ① TouchDrag3（type=3 DRAG_DOWN_ACTION）原地长按 1.2s ⇒ 触发 touch_idle1；
     - ② TouchDrag6（type=2 多动作列表）点击 ⇒ 触发 touch_drag5/6/7 之一。
  3. dafeng_6（大凤·海滨的白日美梦）：
     - TouchDrag3（type=3 双段递增长按 1s/3s）按住 1.2s 触发 touch_idle1，继续按住至 3.25s 触发 touch_idle2。

用法:
  py -3 scripts/diag/l2d_drag_longpress_probe.py
"""
import json
import os
import socket
import subprocess
import sys
import threading
import time
import urllib.request

sys.stdout.reconfigure(encoding='utf-8')
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(ROOT, 'scripts'))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, 'gallery_src'))
import cdp_slot                      # noqa: E402
import chrome_tree                   # noqa: E402
import paths as P                    # noqa: E402
import _gallery_server as GS         # noqa: E402

FAIL = []


def say(cond, msg):
    print(('  PASS  ' if cond else '  FAIL  ') + msg)
    if not cond:
        FAIL.append(msg)


def free_port():
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


def main():
    print('[probe] starting server & chrome')
    if not P.CHROME:
        print('[FAIL] 找不到 Chrome/Edge（设 AL_CHROME）')
        return 2
    hport = free_port()
    httpd = GS.make_server(port=hport, root=P.OUT)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    cport, profile = cdp_slot.slot(ROOT, 'l2dlp')
    proc = subprocess.Popen([
        P.CHROME, '--headless=new', f'--remote-debugging-port={cport}',
        '--remote-allow-origins=*', f'--user-data-dir={profile}',
        '--no-first-run', '--no-default-browser-check',
        '--disable-background-timer-throttling', '--enable-unsafe-swiftshader',
        '--use-angle=swiftshader', '--window-size=1280,900',
        f'http://127.0.0.1:{hport}/gallery_v2/index.html',
    ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    chrome_tree.install(proc)
    ws = None
    _id = 0
    try:
        for _ in range(80):
            try:
                tabs = json.load(urllib.request.urlopen(f'http://127.0.0.1:{cport}/json'))
                u = [t['webSocketDebuggerUrl'] for t in tabs
                     if t.get('type') == 'page' and 'index.html' in t.get('url', '') and t.get('webSocketDebuggerUrl')]
                if u:
                    import websocket
                    ws = websocket.create_connection(u[0], timeout=120, max_size=None)
                    break
            except Exception:
                pass
            time.sleep(0.4)
        if ws is None:
            print('[FAIL] 无法连接无头 Chrome')
            return 2

        def ev(expr, timeout=120):
            nonlocal _id
            _id += 1
            mid = _id
            ws.send(json.dumps({
                'id': mid,
                'method': 'Runtime.evaluate',
                'params': {'expression': expr, 'returnByValue': True, 'awaitPromise': True},
            }))
            ws.settimeout(timeout)
            while True:
                r = json.loads(ws.recv())
                if r.get('id') == mid:
                    res = r.get('result', {})
                    if res.get('exceptionDetails'):
                        return {'__err': str(res['exceptionDetails'].get('text'))[:240]}
                    val = res.get('result', {}).get('value') if 'value' in res.get('result', {}) else res.get('result')
                    return val

        for _ in range(40):
            if 'index.html' in str(ev('location.href')):
                break
            time.sleep(0.25)
        ready = ev(r"""(async()=>{
          for(let i=0;i<150;i++){
            try{
              if(typeof GALLERY!=='undefined' && GALLERY && GALLERY.ships && typeof renderLive2D==='function' && typeof stopLive2D==='function')
                return true;
            }catch(e){}
            await new Promise(r=>setTimeout(r,200));
          }
          return false;
        })()""")
        say(ready is True, f'画廊运行时就绪: {ready}')

        HELPER = r"""
        const t = ms => new Promise(r => setTimeout(r, ms));
        const waitTicks = async (ms) => {
          const end = performance.now() + ms;
          while (performance.now() < end) {
            try { if (l2State && l2State.app) { l2State.app.ticker.update(performance.now()); l2State.app.render(); } } catch(e){}
            await t(60);
          }
        };
        const loadKey = async (key) => {
          let ship=null, sk=null;
          for (const s of GALLERY.ships) {
            const k = s.skins.find(x => x.key === key);
            if (k && (s.live2dSkins||[]).includes(key)) { ship=s; sk=k; break; }
          }
          if (!sk) return null;
          stopLive2D();
          await renderLive2D(ship, sk);
          for (let i=0;i<60 && !(window.__L2_DRAGZONES && window.__L2_DRAGZONES().length);i++) await t(200);
          await waitTicks(700);
          const m = l2State.app.stage.children[0], im = m.internalModel, core = im.coreModel, ppu = im.pixelsPerUnit || 1;
          const wrap = document.getElementById('l2wrap'), wr = wrap.getBoundingClientRect();
          const cux = im.width / ppu, cuy = im.height / ppu;
          const centerOf = (draw) => {
            const idx = core.getDrawableIndex(draw);
            if (idx < 0) return null;
            const p = core.getDrawableVertexPositions(idx);
            if (!p || !p.length) return null;
            let sx=0, sy=0, n=0;
            for (let k=0;k+1<p.length;k+=2) { sx+=p[k]; sy+=p[k+1]; n++; }
            const g = m.toGlobal(new PIXI.Point((sx/n + cux/2)*ppu, (cuy/2 - sy/n)*ppu));
            return { x: wr.left + g.x, y: wr.top + g.y, idx };
          };
          const mk = (ty, x, y) => new PointerEvent(ty, { bubbles:true, clientX:x, clientY:y, button:0, pointerId:1, isPrimary:true });
          return { m, im, core, mm: im.motionManager, wrap, centerOf, mk, waitTicks, t };
        };
        """

        print('== 样本 1: qianwei_2（拉破丝袜：向下拖拽 + 原地长按）==')
        q1 = ev(r"""(async()=>{""" + HELPER + r"""
          const h = await loadKey('qianwei_2');
          if (!h) return { err: 'missing qianwei_2' };
          const c = h.centerOf('TouchDrag');
          if (!c) return { err: 'missing TouchDrag drawable' };
          const pIdx = h.core.getParameterIndex('touchdrag');
          // ① 向下拖拽 200px 并保持 0.65s
          h.wrap.dispatchEvent(h.mk('pointerdown', c.x, c.y));
          for (let i=1;i<=5;i++) {
            window.dispatchEvent(h.mk('pointermove', c.x, c.y + i*40));
            await h.waitTicks(40);
          }
          const valMid = pIdx>=0 ? h.core.getParameterValueByIndex(pIdx) : null;
          await h.waitTicks(650);
          const grpDrag = h.mm.state.currentGroup;
          window.dispatchEvent(h.mk('pointerup', c.x, c.y + 200));
          await h.waitTicks(400);
          // ② 回默认后原地长按 0.9s
          const home = document.getElementById('l2Home');
          if (home) home.click();
          await h.waitTicks(600);
          const c2 = h.centerOf('TouchDrag');
          h.wrap.dispatchEvent(h.mk('pointerdown', c2.x, c2.y));
          let maxValHold = 0, grpHold = null;
          const endHold = performance.now() + 1350;
          while (performance.now() < endHold) {
            await h.waitTicks(60);
            const v = pIdx>=0 ? h.core.getParameterValueByIndex(pIdx) : 0;
            if (v > maxValHold) maxValHold = v;
            const g = h.mm.state.currentGroup;
            if (g === 'touch_drag') grpHold = g;
          }
          const valHold = maxValHold;
          window.dispatchEvent(h.mk('pointerup', c2.x, c2.y));
          return { valMid, grpDrag, valHold, grpHold };
        })()""")
        say(isinstance(q1, dict) and (q1.get('valMid') or 0) > 0.9 and q1.get('grpDrag') == 'touch_drag',
            f"qianwei_2 向下拉 200px 停驻触发: {q1}")
        say(isinstance(q1, dict) and (q1.get('valHold') or 0) >= 0.85 and q1.get('grpHold') == 'touch_drag',
            f"qianwei_2 原地长按自动拉满触发: {q1}")

        print('== 样本 2: xinzexi_3（type=3 长按 + type=2 多动作列表）==')
        q2 = ev(r"""(async()=>{""" + HELPER + r"""
          const h = await loadKey('xinzexi_3');
          if (!h) return { err: 'missing xinzexi_3' };
          const zs = window.__L2_DRAGZONES();
          const z3 = zs.find(z=>z.draw==='TouchDrag3');
          const z6 = zs.find(z=>z.draw==='TouchDrag6');
          const c3 = h.centerOf('TouchDrag3');
          const c6 = h.centerOf('TouchDrag6');
          let grp3 = null, grp6 = null;
          if (c3) {
            h.wrap.dispatchEvent(h.mk('pointerdown', c3.x, c3.y));
            await h.waitTicks(1250);
            grp3 = h.mm.state.currentGroup;
            window.dispatchEvent(h.mk('pointerup', c3.x, c3.y));
            await h.waitTicks(400);
          }
          if (c6) {
            const home = document.getElementById('l2Home');
            if (home) home.click();
            await h.waitTicks(500);
            const c6b = h.centerOf('TouchDrag6');
            h.wrap.dispatchEvent(h.mk('pointerdown', c6b.x, c6b.y));
            window.dispatchEvent(h.mk('pointerup', c6b.x, c6b.y));
            await h.waitTicks(500);
            grp6 = h.mm.state.currentGroup;
          }
          return { z3, z6, c3:!!c3, c6:!!c6, grp3, grp6 };
        })()""")
        say(isinstance(q2, dict) and q2.get('grp3') == 'touch_idle1',
            f"xinzexi_3 TouchDrag3 长按 1.2s 触发 touch_idle1: grp3={q2.get('grp3') if isinstance(q2,dict) else q2}")
        say(isinstance(q2, dict) and q2.get('grp6') in ('touch_drag5', 'touch_drag6', 'touch_drag7'),
            f"xinzexi_3 TouchDrag6 多动作列表点击触发: grp6={q2.get('grp6') if isinstance(q2,dict) else q2}")

        print('== 样本 3: dafeng_6（type=3 双段递增长按 1s / 3s）==')
        q3 = ev(r"""(async()=>{""" + HELPER + r"""
          const h = await loadKey('dafeng_6');
          if (!h) return { err: 'missing dafeng_6' };
          const c = h.centerOf('TouchDrag3');
          if (!c) return { err: 'missing TouchDrag3 drawable' };
          h.wrap.dispatchEvent(h.mk('pointerdown', c.x, c.y));
          await h.waitTicks(1250);
          const grp1 = h.mm.state.currentGroup;
          await h.waitTicks(2050);
          const grp2 = h.mm.state.currentGroup;
          window.dispatchEvent(h.mk('pointerup', c.x, c.y));
          return { grp1, grp2 };
        })()""")
        say(isinstance(q3, dict) and q3.get('grp1') == 'touch_idle1' and q3.get('grp2') == 'touch_idle2',
            f"dafeng_6 双段长按 1s→3s 递进触发: {q3}")

        print('== 样本 4: 全自动交互指南 4 模型校验 + 前卫悬停高亮截图 ==')
        g_res = ev(r"""(async()=>{""" + HELPER + r"""
          const out = {};
          for (const key of ['qianwei_2', 'xinzexi_3', 'dafeng_6', 'lingbo']) {
            const h = await loadKey(key);
            if (!h) { out[key] = { err: 'missing' }; continue; }
            const btn = document.getElementById('l2GuideBtn');
            if (!btn) { out[key] = { err: 'no l2GuideBtn' }; continue; }
            btn.click();
            await h.waitTicks(200);
            const sum = window.__L2_GUIDE_SUMMARY();
            const txt = document.getElementById('l2guide').innerText;
            out[key] = {
              open: sum.open, badge: sum.badge,
              specialCount: sum.specialCount, tuneCount: sum.tuneCount, basicCount: sum.basicCount,
              hasDownDrag: txt.includes('向下拖动'),
              hasHold: txt.includes('长按'),
              hasStage: txt.includes('1s') && txt.includes('3s'),
              hasClick: txt.includes('点按') || txt.includes('轻点'),
              hasEmptyMsg: txt.includes('无额外专属拖拽/长按配置')
            };
          }
          // 切回前卫，打开指南并悬停 TouchDrag 触发画布高亮 + 验证试播按钮
          const hq = await loadKey('qianwei_2');
          document.getElementById('l2GuideBtn').click();
          await hq.waitTicks(200);
          const card = document.querySelector('#l2guide .l2g-item[data-draw="TouchDrag"]');
          if (card) card.dispatchEvent(new PointerEvent('pointerenter', { bubbles: false }));
          await hq.waitTicks(250);
          out.qianwei_hoverActive = window.__L2_GUIDE_SUMMARY().hoverActive;
          return out;
        })()""")
        say(isinstance(g_res, dict) and g_res.get('qianwei_2', {}).get('open') and g_res['qianwei_2'].get('hasDownDrag') and g_res['qianwei_2'].get('hasHold'),
            f"交互指南 qianwei_2 自动翻译向下拖动/长按: {g_res.get('qianwei_2') if isinstance(g_res,dict) else g_res}")
        say(isinstance(g_res, dict) and (g_res.get('xinzexi_3', {}).get('specialCount') or 0) >= 2 and g_res['xinzexi_3'].get('hasHold') and g_res['xinzexi_3'].get('hasClick'),
            f"交互指南 xinzexi_3 含长按与点按: {g_res.get('xinzexi_3') if isinstance(g_res,dict) else g_res}")
        say(isinstance(g_res, dict) and g_res.get('dafeng_6', {}).get('hasStage'),
            f"交互指南 dafeng_6 含 1s→3s 分段长按: {g_res.get('dafeng_6') if isinstance(g_res,dict) else g_res}")
        say(isinstance(g_res, dict) and g_res.get('lingbo', {}).get('hasEmptyMsg') and (g_res['lingbo'].get('basicCount') or 0) >= 1,
            f"交互指南 lingbo 优雅回退基础判定区: {g_res.get('lingbo') if isinstance(g_res,dict) else g_res}")
        say(isinstance(g_res, dict) and bool(g_res.get('qianwei_hoverActive')),
            f"交互指南悬停高亮激活: {g_res.get('qianwei_hoverActive') if isinstance(g_res,dict) else g_res}")

        import base64
        _id += 1
        _sid = _id
        ws.send(json.dumps({'id': _sid, 'method': 'Page.captureScreenshot', 'params': {'format': 'png'}}))
        ws.settimeout(60)
        while True:
            _r = json.loads(ws.recv())
            if _r.get('id') == _sid:
                shot = _r.get('result', {})
                break
        os.makedirs(os.path.join(ROOT, '.diag'), exist_ok=True)
        shot_p = os.path.join(ROOT, '.diag', 'verify_l2d_guide_qianwei.png')
        with open(shot_p, 'wb') as f:
            f.write(base64.b64decode(shot['data']))
        print(f'  截图已保存: {shot_p} ({os.path.getsize(shot_p)} B)')

        # 验证指南里的「试播」按钮可触发 touch_drag
        p_btn = ev(r"""(async()=>{""" + HELPER + r"""
          const btn = document.querySelector('#l2guide .l2g-item[data-draw="TouchDrag"] [data-gplay]');
          if (!btn) return { err: 'no play btn' };
          btn.click();
          await new Promise(r=>setTimeout(r, 450));
          const el = document.getElementById('l2Motion');
          return { clicked: btn.dataset.gplay, sel: el ? el.value : null };
        })()""")
        say(isinstance(p_btn, dict) and p_btn.get('clicked') == 'touch_drag' and p_btn.get('sel') == 'touch_drag',
            f"交互指南前卫「试播」触发 touch_drag: {p_btn}")

        print()
        if FAIL:
            print(f'[FAIL] {len(FAIL)} 条未过')
            return 1
        print('[PASS] Live2D 拖拽、长按与全自动交互指南 4 样本全部通过')
        return 0
    finally:
        try:
            if ws:
                ws.close()
        except Exception:
            pass
        chrome_tree.kill_tree(proc.pid)
        httpd.shutdown()
        httpd.server_close()


if __name__ == '__main__':
    sys.exit(main())
