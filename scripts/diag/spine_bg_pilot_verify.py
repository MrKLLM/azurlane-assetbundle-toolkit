# -*- coding: utf-8 -*-
"""Spine 活跃背景层（MeshImage / UI.Image）隔离试导与全链路验收脚本。

在 `.diag/spine_bg_pilot/` 内完成全部提取、CG 导出、实时播放与开关验证，
**零污染**正式区 `Output/Spine_v2/`、`Output/CG_v2/`、`Output/gallery_v2/`。

执行项：
  1. 提取 3 个代表样本（kaiersheng_2 / kalangshitade / huben_2）+ 2 个对照组（tianjinfeng_2 / aersasi）
     到临时目录，校验 parts.json schema 与绘制序。
  2. 反向校验：试提取缺顶层背景包的 `banerwei_2`，断言非零退出且明报错因。
  3. 起内存隔离 HTTP 服务：`/gallery_v2/*.{html,css,js}` 读仓库 `gallery_src/`，
     `/Spine_v2/<target>/*` 读临时目录，`/save_cg` 写临时 `CG_v2/`，其余回退读 `Output/`。
  4. 无头 Chrome 跑 `cg_export.html`（生产口径：size=2400, animFrame=1, redo=1），
     硬断言对照组 `maxdiff == 0` 且尺寸全等。
  5. 无头 Chrome 跑 `index.html` 实时播放，验证 `#spBgToggle` 显隐开关可逆且无控制台报错。
  6. 生成 5 格横向对照图：`[旧 CG | 新 CG | 静态立绘 | 实时(背景开) | 实时(背景关)]`。

用法: py -3 scripts/diag/spine_bg_pilot_verify.py
"""
import base64
import functools
import http.server
import json
import mimetypes
import os
import shutil
import socket
import socketserver
import subprocess
import sys
import threading
import time
import urllib.request
from urllib.parse import parse_qs, urlparse

import numpy as np
from PIL import Image, ImageDraw, ImageFont

sys.stdout.reconfigure(encoding="utf-8")

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
sys.path.insert(0, os.path.join(ROOT, "scripts", "diag"))
import paths as P
import websocket

PILOT = os.path.join(ROOT, ".diag", "spine_bg_pilot")
TMP_SPINE = os.path.join(PILOT, "Spine_v2")
TMP_SPINE_NEG = os.path.join(PILOT, "Spine_v2_neg")
TMP_CG = os.path.join(PILOT, "CG_v2")
GALLERY_SRC = os.path.join(ROOT, "gallery_src")
OUT_ROOT = os.path.join(ROOT, "Output")

SAMPLES = ["kaiersheng_2", "kalangshitade", "huben_2"]
CONTROLS = ["tianjinfeng_2", "aersasi"]
TARGETS = SAMPLES + CONTROLS
NEG_SAMPLE = "banerwei_2"

CHROME = P.CHROME.replace(os.sep, "/")
if not CHROME:
    raise SystemExit("找不到 Chrome，请设置 AL_CHROME")


def free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def step_extract():
    print("=== [1] 提取 3 样本 + 2 对照组到临时目录 ===")
    if os.path.isdir(TMP_SPINE):
        shutil.rmtree(TMP_SPINE)
    os.makedirs(TMP_SPINE, exist_ok=True)
    cmd = [sys.executable, os.path.join(ROOT, "scripts", "extract_spine_v2.py"),
           "--out", TMP_SPINE, *TARGETS]
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    print(r.stdout.strip())
    if r.returncode != 0:
        print(r.stderr)
        raise SystemExit(f"提取失败 rc={r.returncode}")
    for nm in SAMPLES:
        pj = json.load(open(os.path.join(TMP_SPINE, nm, "parts.json"), encoding="utf-8"))
        imgs = [l for l in pj["layers"] if l.get("type") == "image"]
        skels = [l for l in pj["layers"] if l.get("type") == "skeleton"]
        assert imgs, f"{nm}: 缺少 image 背景层"
        assert skels, f"{nm}: 缺少 skeleton 层"
        for im in imgs:
            fp = os.path.join(TMP_SPINE, nm, im["imageFile"])
            assert os.path.isfile(fp) and os.path.getsize(fp) > 1024, f"{nm}: 背景图缺失或过小 {fp}"
        if nm == "kalangshitade":
            assert imgs[0]["order"] < skels[0]["order"], (
                f"kalangshitade: 绘制序错误 bg={imgs[0]['order']} skel={skels[0]['order']}")
        print(f"  [OK] {nm}: {len(imgs)} image + {len(skels)} skeleton, orders="
              f"{[(l['node'], l['type'], l.get('sortingOrder'), l.get('order')) for l in pj['layers']]}")
    for nm in CONTROLS:
        pj = json.load(open(os.path.join(TMP_SPINE, nm, "parts.json"), encoding="utf-8"))
        imgs = [l for l in pj["layers"] if l.get("type") == "image"]
        assert not imgs, f"对照组 {nm} 不应包含 image 层"
        print(f"  [OK] 对照 {nm}: {len(pj['layers'])} skeleton, 0 image")

    print("\n=== [2] 反向校验：缺顶层背景包必须非零退出 ===")
    if os.path.isdir(TMP_SPINE_NEG):
        shutil.rmtree(TMP_SPINE_NEG)
    os.makedirs(TMP_SPINE_NEG, exist_ok=True)
    cmd_neg = [sys.executable, os.path.join(ROOT, "scripts", "extract_spine_v2.py"),
               "--out", TMP_SPINE_NEG, NEG_SAMPLE]
    rn = subprocess.run(cmd_neg, capture_output=True, text=True, encoding="utf-8", errors="replace")
    print(f"  rc={rn.returncode} | {rn.stdout.strip().splitlines()[0] if rn.stdout.strip() else ''}")
    assert rn.returncode != 0, f"反向校验失败：{NEG_SAMPLE} 缺背景包却返回了 exit 0！"
    assert "CAB" in rn.stdout or "不在本地" in rn.stdout or "✗" in rn.stdout, "反向校验未打印明确缺包原因"
    print(f"  [PASS] 反向校验通过（非零退出且明确报错）")


def make_handler():
    target_set = set(TARGETS)

    class PilotHandler(http.server.BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            pass

        def _send_bytes(self, data, ctype="application/octet-stream", status=200):
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def _resolve_file(self, url_path):
            rel = url_path.lstrip("/")
            parts = rel.split("/")
            if parts[0] == "gallery_v2" and len(parts) >= 2:
                sub = os.path.join(*parts[1:])
                cand = os.path.join(GALLERY_SRC, sub)
                if os.path.isfile(cand):
                    return cand
                cand2 = os.path.join(OUT_ROOT, "gallery_v2", sub)
                if os.path.isfile(cand2):
                    return cand2
            if parts[0] == "Spine_v2" and len(parts) >= 3 and parts[1] in target_set:
                cand = os.path.join(TMP_SPINE, *parts[1:])
                if os.path.isfile(cand):
                    return cand
                return None
            cand = os.path.join(OUT_ROOT, *parts)
            return cand if os.path.isfile(cand) else None

        def do_GET(self):
            pu = urlparse(self.path)
            if pu.path == "/cg_exists":
                self._send_bytes(b"0", "text/plain")
                return
            fp = self._resolve_file(pu.path)
            if not fp:
                self._send_bytes(b"Not Found", "text/plain", 404)
                return
            ct, _ = mimetypes.guess_type(fp)
            with open(fp, "rb") as f:
                data = f.read()
            self._send_bytes(data, ct or "application/octet-stream")

        def do_POST(self):
            pu = urlparse(self.path)
            if pu.path == "/save_cg":
                name = (parse_qs(pu.query).get("name") or [""])[0]
                n = int(self.headers.get("Content-Length", "0"))
                body = self.rfile.read(n)
                os.makedirs(TMP_CG, exist_ok=True)
                with open(os.path.join(TMP_CG, name + ".png"), "wb") as f:
                    f.write(body)
                self._send_bytes(b"ok", "text/plain")
                return
            self._send_bytes(b"Not Found", "text/plain", 404)

    return PilotHandler


class ThreadedTCPServer(socketserver.ThreadingMixIn, socketserver.TCPServer):
    allow_reuse_address = True
    daemon_threads = True


def launch_chrome(url, port, profile_dir, win="1440,960"):
    if os.path.isdir(profile_dir):
        shutil.rmtree(profile_dir, ignore_errors=True)
    os.makedirs(profile_dir, exist_ok=True)
    return subprocess.Popen([
        CHROME, "--headless=new", f"--remote-debugging-port={port}",
        "--remote-allow-origins=*", f"--user-data-dir={profile_dir}",
        "--no-first-run", "--no-default-browser-check",
        "--disable-background-timer-throttling", "--enable-unsafe-swiftshader",
        "--use-angle=swiftshader", f"--window-size={win}", url,
    ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def connect_cdp(port, url_substr):
    for _ in range(80):
        try:
            tabs = json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/json", timeout=2))
            for t in tabs:
                if url_substr in t.get("url", "") and t.get("webSocketDebuggerUrl"):
                    return websocket.create_connection(t["webSocketDebuggerUrl"], timeout=60)
        except Exception:
            pass
        time.sleep(0.3)
    raise RuntimeError(f"CDP 未就绪: {url_substr}")


class CDP:
    def __init__(self, ws):
        self.ws = ws
        self._id = 0
        self.console_errs = []
        self.call("Runtime.enable")
        self.call("Page.enable")

    def call(self, method, params=None):
        self._id += 1
        mid = self._id
        self.ws.send(json.dumps({"id": mid, "method": method, "params": params or {}}))
        while True:
            msg = json.loads(self.ws.recv())
            if msg.get("method") == "Runtime.exceptionThrown":
                det = msg.get("params", {}).get("exceptionDetails", {})
                self.console_errs.append(det.get("text") or str(det))
            elif msg.get("method") == "Runtime.consoleAPICalled":
                p = msg.get("params", {})
                if p.get("type") == "error":
                    txt = " ".join(str(a.get("value", a.get("description", ""))) for a in p.get("args", []))
                    self.console_errs.append(txt)
            if msg.get("id") == mid:
                return msg.get("result", {})

    def ev(self, expr, await_promise=False):
        r = self.call("Runtime.evaluate", {
            "expression": expr, "returnByValue": True, "awaitPromise": await_promise
        })
        return r.get("result", {}).get("value")

    def shot(self, out_path):
        r = self.call("Page.captureScreenshot", {"format": "png"})
        data = base64.b64decode(r["data"])
        with open(out_path, "wb") as f:
            f.write(data)
        return out_path


def step_cg_export(srv_port):
    print("\n=== [3] 无头 Chrome 跑 cg_export.html (3 样本 + 2 对照组, size=2400, animFrame=1) ===")
    if os.path.isdir(TMP_CG):
        shutil.rmtree(TMP_CG)
    os.makedirs(TMP_CG, exist_ok=True)
    cport = free_port()
    prof = os.path.join(PILOT, "chrome_cg")
    url = (f"http://127.0.0.1:{srv_port}/gallery_v2/cg_export.html"
           f"?autostart=1&size=2400&redo=1&animFrame=1&only={','.join(TARGETS)}&_t={int(time.time())}")
    proc = launch_chrome(url, cport, prof, "1280,900")
    try:
        cdp = CDP(connect_cdp(cport, "cg_export"))
        t0 = time.time()
        last = ""
        done = False
        while time.time() - t0 < 240:
            prog = cdp.ev("document.querySelector('#prog')?.textContent||''") or ""
            tail = cdp.ev("(function(){var l=document.querySelectorAll('#log div');return l.length?l[l.length-1].textContent:''})()") or ""
            line = f"{prog} | {tail[:120]}"
            if line != last:
                print(f"  [{int(time.time()-t0):3d}s] {line}")
                last = line
            if "全部结束" in tail or "已停止" in tail:
                done = True
                break
            time.sleep(1.5)
        assert done, "cg_export.html 超时未结束"
        all_logs = cdp.ev("[...document.querySelectorAll('#log div')].map(d=>d.textContent)") or []
        for l in all_logs:
            if "✗" in l:
                raise AssertionError(f"CG 导出出现失败: {l}")
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()

    print("\n=== [4] 对照组零回退逐像素校验 ===")
    for nm in CONTROLS:
        old_p = os.path.join(OUT_ROOT, "CG_v2", f"{nm}.png")
        new_p = os.path.join(TMP_CG, f"{nm}.png")
        assert os.path.isfile(new_p), f"缺新导出对照图 {new_p}"
        im_old = np.asarray(Image.open(old_p).convert("RGBA"), np.int16)
        im_new = np.asarray(Image.open(new_p).convert("RGBA"), np.int16)
        if im_old.shape != im_new.shape:
            raise AssertionError(f"对照组 {nm} 尺寸变化: old={im_old.shape} new={im_new.shape}")
        maxdiff = int(np.abs(im_old - im_new).max())
        print(f"  对照组 {nm}: shape={im_new.shape[:2]} maxdiff={maxdiff}")
        if maxdiff != 0:
            raise AssertionError(f"对照组 {nm} 回退: maxdiff={maxdiff}")
    print("  [PASS] 2 个对照组尺寸全等且 maxdiff == 0")

    for nm in SAMPLES:
        old_p = os.path.join(OUT_ROOT, "CG_v2", f"{nm}.png")
        new_p = os.path.join(TMP_CG, f"{nm}.png")
        assert os.path.isfile(new_p), f"缺新导出样本 {new_p}"
        o_sz = Image.open(old_p).size
        n_sz = Image.open(new_p).size
        print(f"  样本 {nm}: old={o_sz} -> new={n_sz} ({os.path.getsize(new_p)//1024} KB)")


def step_viewer_verify(srv_port):
    print("\n=== [5] 无头 Chrome 验证 index.html 实时播放与「背景」开关 ===")
    cport = free_port()
    prof = os.path.join(PILOT, "chrome_viewer")
    url = f"http://127.0.0.1:{srv_port}/gallery_v2/index.html?_t={int(time.time())}"
    proc = launch_chrome(url, cport, prof, "1440,960")
    results = {}
    try:
        cdp = CDP(connect_cdp(cport, "index.html"))
        ready = cdp.ev("""(async()=>{
          for(let i=0;i<100 && !(window.GALLERY && typeof openShip==='function');i++)
            await new Promise(r=>setTimeout(r,200));
          return !!(window.GALLERY && typeof openShip==='function');
        })()""", await_promise=True)
        assert ready, "index.html 未完成初始化"

        for nm in SAMPLES:
            cdp.console_errs.clear()
            info = cdp.ev(f"""(async()=>{{
              const t=ms=>new Promise(r=>setTimeout(r,ms));
              let ship=null, sk=null;
              for(const s of GALLERY.ships){{
                const k=(s.skins||[]).find(x=>x.key==={json.dumps(nm)});
                if(k){{ship=s;sk=k;break;}}
              }}
              if(!sk) return {{err:'skin not found'}};
              openShip(ship); setSkin(sk); buildSkinList(ship);
              const tab=[...document.querySelectorAll('#mTabs .tab')].find(x=>x.dataset.k==='spine');
              if(!tab) return {{err:'no spine tab'}};
              tab.click();
              const t0=performance.now();
              while(!(window.__spLayers && window.__spLayers.length && document.getElementById('spBgToggle'))){{
                if(performance.now()-t0>45000) break;
                await t(200);
              }}
              await t(900);
              const btn=document.getElementById('spBgToggle');
              const cv=document.querySelector('#spcwrap canvas');
              const r=cv?cv.getBoundingClientRect():null;
              return {{
                ok:!!btn && !!window.__spLayers,
                nLayers: window.__spLayers?window.__spLayers.length:0,
                layerNames: window.__spLayers?window.__spLayers.map(l=>[l.name, l.type||'skeleton']):[],
                bgVisible: btn?getComputedStyle(btn).display!=='none':false,
                bgOn: btn?btn.classList.contains('on'):false,
                frame: window.__frameInfo?window.__frameInfo():null,
                cvRect: r?[Math.round(r.x),Math.round(r.y),Math.round(r.width),Math.round(r.height)]:null,
              }};
            }})()""", await_promise=True)
            print(f"  样本 {nm}: {info}")
            assert info and info.get("ok") and info.get("bgVisible") and info.get("bgOn"), f"{nm} 加载或开关异常: {info}"

            on_p = os.path.join(PILOT, f"{nm}_viewer_on.png")
            off_p = os.path.join(PILOT, f"{nm}_viewer_off.png")
            back_p = os.path.join(PILOT, f"{nm}_viewer_back.png")

            # 暂停以消除动画时间差对开关可逆性比对的干扰（用 IIFE 避免跨样本 const 重定义）
            paused = cdp.ev("(()=>{const p=document.getElementById('spPlay'); if(p && p.textContent==='暂停') p.click(); return p?p.textContent:'';})()")
            assert paused == "播放", f"{nm}: 未能暂停播放 (btn={paused})"
            time.sleep(0.25)
            cdp.shot(on_p)

            cdp.ev("document.getElementById('spBgToggle').click();")
            time.sleep(0.35)
            off_state = cdp.ev("document.getElementById('spBgToggle').classList.contains('on')")
            assert off_state is False, f"{nm}: 点击后 #spBgToggle 未去掉 .on"
            cdp.shot(off_p)

            cdp.ev("document.getElementById('spBgToggle').click();")
            time.sleep(0.35)
            back_state = cdp.ev("document.getElementById('spBgToggle').classList.contains('on')")
            assert back_state is True, f"{nm}: 再次点击后 #spBgToggle 未恢复 .on"
            cdp.shot(back_p)

            # 仅裁剪 canvas 区域比对差异
            rx, ry, rw, rh = info["cvRect"]
            a_on = np.asarray(Image.open(on_p).convert("RGB"))[ry:ry+rh, rx:rx+rw].astype(np.int16)
            a_off = np.asarray(Image.open(off_p).convert("RGB"))[ry:ry+rh, rx:rx+rw].astype(np.int16)
            a_back = np.asarray(Image.open(back_p).convert("RGB"))[ry:ry+rh, rx:rx+rw].astype(np.int16)
            diff_toggle = float((np.abs(a_on - a_off).max(axis=2) > 8).mean())
            diff_rev = float((np.abs(a_on - a_back).max(axis=2) > 8).mean())
            print(f"    开关差异={diff_toggle*100:.2f}% | 恢复误差={diff_rev*100:.3f}% | console_errs={len(cdp.console_errs)}")
            if cdp.console_errs:
                print(f"    ERRS: {cdp.console_errs}")
            assert diff_toggle > 0.01, f"{nm}: 隐藏背景后画面几乎无变化 ({diff_toggle:.4f})"
            assert diff_rev < 0.01, f"{nm}: 恢复背景后画面未还原 ({diff_rev:.4f})"
            assert len(cdp.console_errs) == 0, f"{nm}: 出现控制台报错 {cdp.console_errs}"
            results[nm] = {"cvRect": info["cvRect"], "diff_toggle": diff_toggle, "diff_rev": diff_rev}

            cdp.ev("if(typeof closeShip==='function') closeShip();")
            time.sleep(0.2)
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()
    return results


def _fit_panel(im, tw, th, bg=(28, 32, 40)):
    im = im.convert("RGBA")
    back = Image.new("RGBA", (tw, th), (*bg, 255))
    s = min(tw / max(im.width, 1), th / max(im.height, 1))
    nw, nh = max(1, int(im.width * s)), max(1, int(im.height * s))
    rs = im.resize((nw, nh), Image.LANCZOS)
    px, py = (tw - nw) // 2, (th - nh) // 2
    back.alpha_composite(rs, (px, py))
    return back.convert("RGB")


def step_compose_cmp(viewer_results):
    print("\n=== [6] 生成 5 格横向对比图 ===")
    try:
        font = ImageFont.truetype(r"C:\Windows\Fonts\msyh.ttc", 20)
    except Exception:
        font = ImageFont.load_default()
    PW, PH, HDR = 420, 420, 38
    for nm in SAMPLES:
        rx, ry, rw, rh = viewer_results[nm]["cvRect"]
        panels = [
            ("旧 CG_v2 (无背景)", Image.open(os.path.join(OUT_ROOT, "CG_v2", f"{nm}.png"))),
            ("新 CG (含背景)", Image.open(os.path.join(TMP_CG, f"{nm}.png"))),
            ("官方立绘 Paintings_v2", Image.open(os.path.join(OUT_ROOT, "Paintings_v2", f"{nm}.png"))),
            ("实时播放 (背景开)", Image.open(os.path.join(PILOT, f"{nm}_viewer_on.png")).crop((rx, ry, rx+rw, ry+rh))),
            ("实时播放 (背景关)", Image.open(os.path.join(PILOT, f"{nm}_viewer_off.png")).crop((rx, ry, rx+rw, ry+rh))),
        ]
        sheet = Image.new("RGB", (PW * len(panels) + 12 * (len(panels) + 1), PH + HDR + 24), (18, 21, 27))
        draw = ImageDraw.Draw(sheet)
        for i, (label, pim) in enumerate(panels):
            x = 12 + i * (PW + 12)
            draw.text((x + 6, 8), f"{nm} · {label}", fill=(235, 240, 248), font=font)
            sheet.paste(_fit_panel(pim, PW, PH), (x, HDR + 10))
        out_p = os.path.join(PILOT, f"cmp_{nm}.png")
        sheet.save(out_p)
        print(f"  [OK] {out_p} ({sheet.size[0]}x{sheet.size[1]})")


def main():
    os.makedirs(PILOT, exist_ok=True)
    step_extract()
    srv_port = free_port()
    srv = ThreadedTCPServer(("127.0.0.1", srv_port), make_handler())
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    try:
        step_cg_export(srv_port)
        v_res = step_viewer_verify(srv_port)
        step_compose_cmp(v_res)
    finally:
        srv.shutdown()
        srv.server_close()
    print("\nALL PASS — 对照图已生成于 .diag/spine_bg_pilot/cmp_*.png")


if __name__ == "__main__":
    main()
