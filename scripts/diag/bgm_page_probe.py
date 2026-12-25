# -*- coding: utf-8 -*-
"""BGM 页验收：数据能载入、配色 token 生效、**点了真的在响**、潮水进度真的在动、
   拖动水面真的找位，并且**深浅两套主题各拍一张图交人看**。

判据全部落在产品可见状态上（DOM 文本 / SVG 路径 / 截图），故意不去够页面闭包里的 `A`——
探针替产品造钩子 = 自证循环（WF-16 硬规则 4）。
⚠️ 无头 Chrome 的自动播放策略会把 `A.play()` 静默拒掉（`element.click()` 不算用户手势），
   所以必须带 `--autoplay-policy=no-user-gesture-required`，否则"没在播"是假红灯。
⚠️ 服务器自己起一份（`make_server`），不复用 8777：那台可能跑着改动前的代码，
   而且另一个会话的探针可能正在用它（端口/profile 走 `cdp_slot`，写死会让两个会话灌进同一个页面）。
"""
import argparse
import json
import os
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
import cdp_slot                      # noqa: E402
import chrome_tree                   # noqa: E402
import paths as P                    # noqa: E402
sys.path.insert(0, os.path.join(ROOT, 'gallery_src'))
import _gallery_server as GS         # noqa: E402

CHROME = P.CHROME
PORT, PROFILE = cdp_slot.slot(ROOT, 'bgmp')
OUT_SHOTS = os.path.join(P.ROOT, '.diag')
FAIL = []
_httpd = None
_port = None


def say(cond, msg):
    print(('  PASS  ' if cond else '  FAIL  ') + msg)
    if not cond:
        FAIL.append(msg)


def free_port():
    import socket
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


def base():
    return f'http://127.0.0.1:{_port}/gallery_v2/'


def serve_up():
    global _httpd, _port
    _port = free_port()
    _httpd = GS.make_server(port=_port, root=P.OUT)
    threading.Thread(target=_httpd.serve_forever, daemon=True).start()
    try:
        b = urllib.request.urlopen(base() + 'bgm.json', timeout=8).read()
        return len(b) >= 20000, len(b)
    except Exception as e:
        print(f'  ! bgm.json 取不到: {e}')
        return False, 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--win', default='1280,900',
                    help='视口宽高，例如 390,844 做窄屏验收（走 CDP Emulation，不受 Chrome 最小窗口宽度影响）')
    a = ap.parse_args()
    try:
        win_w, win_h = [int(x) for x in a.win.split(',')]
    except ValueError:
        print('[FAIL] --win 需要 WIDTH,HEIGHT')
        return 2
    if not CHROME:
        print('[FAIL] 找不到 Chrome/Edge（设 AL_CHROME）')
        return 2
    ok, n = serve_up()
    if not ok:
        print(f'[FAIL] 自起的服务器取不到 bgm.json（{n} 字节）⇒ 先跑 build_bgm_index.py / deploy_gallery.py')
        return 2
    proc = subprocess.Popen([CHROME, '--headless=new', f'--remote-debugging-port={PORT}',
                             '--remote-allow-origins=*', f'--user-data-dir={PROFILE}',
                             '--no-first-run', '--no-default-browser-check',
                             '--autoplay-policy=no-user-gesture-required',
                             '--disable-background-timer-throttling',
                             '--use-angle=swiftshader', f'--window-size={win_w},{win_h}',
                             base() + 'bgm.html'],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    chrome_tree.install(proc)
    ws = None
    try:
        for _ in range(90):
            try:
                tabs = json.load(urllib.request.urlopen(f'http://127.0.0.1:{PORT}/json'))
                u = [t['webSocketDebuggerUrl'] for t in tabs
                     if 'bgm.html' in t.get('url', '') and t.get('webSocketDebuggerUrl')]
                if u:
                    import websocket
                    ws = websocket.create_connection(u[0], timeout=120, max_size=None)
                    break
            except Exception:
                pass
            time.sleep(0.5)
        if ws is None:
            print('[FAIL] 128 秒内没连上浏览器')
            return 2
        _id = 0

        def cmd(m, p=None):
            nonlocal _id
            _id += 1
            ws.send(json.dumps({'id': _id, 'method': m, 'params': p or {}}))
            ws.settimeout(120)
            while True:
                r = json.loads(ws.recv())
                if r.get('id') == _id:
                    if 'error' in r:
                        raise RuntimeError(json.dumps(r['error'])[:160])
                    return r.get('result', {})

        def ev(e):
            r = cmd('Runtime.evaluate', {'expression': e, 'returnByValue': True, 'awaitPromise': True})
            if r.get('exceptionDetails'):
                return {'__err': str(r['exceptionDetails'].get('text'))[:200]}
            return r.get('result', {}).get('value')

        def shot(tag, sel=None):
            """整页截图；给 `sel` 时只裁那个元素 —— 潮水条在全页图里只有几十像素高，
            不裁根本看不出波形对不对（`scale:2.2` 放大再看）。"""
            cmd('Page.enable')
            args = {'format': 'png'}
            if sel:
                box = cmd('Runtime.evaluate', {
                    'expression': '(function(){var e=document.querySelector('
                                  + json.dumps(sel) + ');if(!e)return "";'
                                  'var b=e.getBoundingClientRect();'
                                  # 固定层（.bar）的 rect 是视口坐标；clip 要的是页面坐标，
                                  # 页面滚动过之后再加 scrollY，否则会裁到页面顶部（实测）。
                                  'return JSON.stringify({x:b.x+(window.scrollX||0),'
                                  'y:b.y+(window.scrollY||0),width:b.width,height:b.height});})()',
                    'returnByValue': True})
                try:
                    r = json.loads(box['result']['value'])
                except (KeyError, ValueError):
                    r = None
                if r and r.get('width'):
                    args['clip'] = {'x': r['x'], 'y': r['y'], 'width': r['width'],
                                    'height': r['height'], 'scale': 2.2}
                else:
                    print(f'  ! 取不到 {sel} 的包围盒，退回整页')
            b64 = cmd('Page.captureScreenshot', args)['data']
            fp = os.path.join(OUT_SHOTS, f'bgm_shot_{tag}.png')
            with open(fp, 'wb') as f:
                import base64 as _b
                f.write(_b.b64decode(b64))
            return fp

        # 用 CDP 强制视口，而不是只靠 --window-size：Windows 上 Chrome 有最小窗口宽度，
        # 390px 截图会在布局仍是 500px 的情况下被裁掉右边，看起来像"横向溢出"。
        cmd('Page.enable')
        cmd('Emulation.setDeviceMetricsOverride',
            {'width': win_w, 'height': win_h, 'deviceScaleFactor': 1, 'mobile': win_w <= 600})
        cmd('Page.reload', {'ignoreCache': True})
        time.sleep(1.5)

        print('== 数据与样式 ==')
        d = ev(r"""(async()=>{
          const t=ms=>new Promise(r=>setTimeout(r,ms));
          for(let i=0;i<80 && !document.querySelector('.row');i++) await t(250);
          await t(1100);
          const water=window.WaterBg?WaterBg.stats():null;
          return {rows:document.querySelectorAll('.row').length, water,
                  sub:(document.getElementById('sub')||{}).textContent||'',
                  brand:getComputedStyle(document.documentElement).getPropertyValue('--brand').trim(),
                  ease:getComputedStyle(document.documentElement).getPropertyValue('--ease-ios').trim(),
                  bodyBg:getComputedStyle(document.body).backgroundImage,
                  paper:getComputedStyle(document.body).getPropertyValue('--ch-paper').trim(),
                  chartBg:getComputedStyle(document.querySelector('.chartlayer')||document.body).backgroundImage,
                  glass:getComputedStyle(document.querySelector('.bar')||document.body)
                          .backdropFilter||getComputedStyle(document.querySelector('.row')||document.body).backdropFilter,
                  tagRows:document.querySelectorAll('.row .tag').length,
                  chips:document.querySelectorAll('.chip').length,
                  rowNext:document.querySelectorAll('#list .rownext').length,
                  deco:document.querySelectorAll('.kicker,.coord,.waxseal').length,
                  bgImg:getComputedStyle(document.querySelector('.chartbg')||document.body).backgroundImage,
                  bgStatus:(await fetch('bgm_chart_bg.webp')).status,
                  vw:innerWidth, sw:document.documentElement.scrollWidth,
                  err:(document.getElementById('list')||{}).textContent||''};
        })()""")
        if isinstance(d, dict) and '__err' in d:
            say(False, f"页面 JS 异常: {d['__err']}")
        else:
            say(d['rows'] >= 500, f"列表渲染 {d['rows']} 行（期望 ≥500）")
            say('小时' in d['sub'] and '有出处' in d['sub'], f"计数条文案: {d['sub'][:72]}")
            say(bool(d['brand']) and bool(d['ease']),
                f"theme.css 生效：--brand={d['brand']!r} --ease-ios={d['ease'][:20]!r}")
            say(bool(d.get('paper')) and 'gradient' in str(d.get('chartBg', '')),
                f"海图纸色 token + 海图层渐变生效: {d.get('paper')!r} / {str(d.get('chartBg'))[:52]}")
            say(d.get('bgStatus') == 200 and 'bgm_chart_bg.webp' in str(d.get('bgImg', '')),
                f"专属海图背景已加载: {d.get('bgStatus')} / {str(d.get('bgImg'))[:64]}")
            say(d.get('deco') == 0, f"页头英文小标/坐标/蜡封已移除（残留 {d.get('deco')}）")
            say(d.get('rowNext') == d.get('rows'), f"主列表每行都有下一首播放（{d.get('rowNext')}）")
            say(isinstance(d.get('water'), dict) and d['water'].get('hasCanvas')
                and d['water'].get('frames', 0) > 0 and d['water'].get('siteBg') is False,
                f"水波层真的在跑（force-water 覆盖站用背景）: {d.get('water')}")
            say(d['tagRows'] >= 200, f"带归属徽章的行 {d['tagRows']} 个（出处/专辑/舰名）")
            say(d['chips'] >= 15, f"筛选 chip {d['chips']} 个（用途/出处/专辑三组）")
            say(d['sw'] <= d['vw'] + 1, f"无横向溢出（scrollWidth {d['sw']} / viewport {d['vw']}）")

        print('== 播放与潮水 ==')
        d2 = ev(r"""(async()=>{
          const t=ms=>new Promise(r=>setTimeout(r,ms));
          document.querySelector('.play').click();
          const barOn=document.getElementById('bar').classList.contains('on');
          const playing=document.querySelector('.row.playing')!==null;
          const cur=document.getElementById('cur').textContent;
          /* 轮询到"真的开始出声计时"再量 —— 固定 await 600ms 对首曲（要现取现解码 1.8MB）
             不够，就会把"还在缓冲"读成"没在播"。这是 WF-16 踩坑第 1 条的原样复现。 */
          for(let i=0;i<40 && document.getElementById('t0').textContent==='0:00';i++) await t(250);
          const w0=document.getElementById('w1').getAttribute('d')||'';
          const t0a=document.getElementById('t0').textContent;
          for(let i=0;i<40 && document.getElementById('t0').textContent===t0a;i++) await t(250);
          const w1=document.getElementById('w1').getAttribute('d')||'';
          const t0b=document.getElementById('t0').textContent;
          const bead=document.getElementById('bead').getAttribute('cx');
          const prog=w1!==w0;
          // 「退平」要量**振幅**（波峰-波谷的高度差），不是量路径是否一模一样：
          // 静止时水面仍会极慢漂移（设计如此），拿字符串相等当判据会把它误报成"没退平"。
          /* 先拖到 50% 再量振幅：刚播 1 秒时水面只占进度条 0.9%，
             那一段正弦本来就几乎不弯（上一版在这里量出 0.35px 并误判成"没退平"）。 */
          const el=document.getElementById('tide'),r=el.getBoundingClientRect();
          const mk=(type)=>new PointerEvent(type,{bubbles:true,
            clientX:r.left+r.width*0.5,clientY:r.top+r.height/2,pointerId:1,isPrimary:true});
          el.dispatchEvent(mk('pointerdown'));el.dispatchEvent(mk('pointermove'));
          el.dispatchEvent(mk('pointerup'));
          const s0=document.getElementById('t0').textContent;
          for(let i=0;i<24 && document.getElementById('t0').textContent===s0;i++) await t(250);
          await t(300);
          /* 只能量 #crest（纯水面线）：#w1 是填充路径，末尾 `L x 46Z` 把水底算进 y 范围，
             量它恒得 ~26px，看不出波有没有退平。 */
          const ampOf=s=>{const ys=[...(s.match(/[ML]([-\d.]+) ([-\d.]+)/g)||[])]
            .map(x=>+x.split(' ')[1]).filter(y=>y<40);
            return ys.length?+(Math.max(...ys)-Math.min(...ys)).toFixed(2):0};
          const ampPlay=ampOf(document.getElementById('crest').getAttribute('d')||'');
          const seeked=document.getElementById('t0').textContent;
          const rip=document.getElementById('rip').classList.contains('go');
          const durTxt=document.getElementById('t1').textContent;
          document.getElementById('pp').click(); await t(2200);
          const ampPause=ampOf(document.getElementById('crest').getAttribute('d')||'');
          return {barOn,playing,cur,t0a,t0b,bead,prog,ampPlay,ampPause,seeked,durTxt,rip};
        })()""")
        if isinstance(d2, dict) and '__err' in d2:
            say(False, f"播放 JS 异常: {d2['__err']}")
        else:
            say(d2['barOn'] and d2['playing'], f"播放器浮起且当前行高亮（{d2['cur'][:24]}）")
            say(d2['t0a'] != d2['t0b'], f"进度在走：{d2['t0a']} → {d2['t0b']}")
            say(d2['prog'], "潮水路径随时间变化（波在动，不是静态图）")
            say(float(d2['bead']) > 0, f"水珠沿水面右移 cx={d2['bead']}")


        print('== 拖动水面找位（只有支持 Range 的服务器才可能过）==')
        say(isinstance(d2, dict) and 'Infinity' not in str(d2.get('durTxt', '')),
            f"总时长用的是已知真值（不是 Infinity:NaN）: {d2.get('durTxt') if isinstance(d2,dict) else d2}")
        if isinstance(d2, dict) and not d2.get('__err'):
            hh,mm=d2['durTxt'].split(':'); th=d2['seeked'].split(':')
            want=int(hh)*60+int(mm); got=int(th[0])*60+int(th[1])
            say(abs(got-want/2)<=4, f"拖到 50% 后落在 {d2['seeked']}（目标 ≈ {want//2} 秒）")
            say(d2['rip'], "松手甩出涟漪（.rip.go 已触发）")
            say(d2['ampPlay']>5 and d2['ampPause']<d2['ampPlay']*0.55,
                f"潮水随播放状态涨落：播放中振幅 {d2['ampPlay']}px → 暂停后 {d2['ampPause']}px")

        print('== 播放队列与模式 ==')
        d3 = ev(r"""(async()=>{
          const t=ms=>new Promise(r=>setTimeout(r,ms));
          document.querySelector('.play').click(); await t(700);
          document.getElementById('playlistBtn').click(); await t(250);
          const open=document.getElementById('queue').classList.contains('on');
          const rows=document.querySelectorAll('#qlist .qrow').length;
          const onIdx=[...document.querySelectorAll('#qlist .qrow')].findIndex(x=>x.classList.contains('on'));
          const mbs=[...document.querySelectorAll('.modes [data-mode]')];
          const labels=mbs.map(b=>b.textContent.trim());
          const mode0=(mbs.find(b=>b.classList.contains('on'))||{}).dataset?.mode;
          const lp=mbs.find(b=>b.dataset.mode==='loop');
          lp.click(); await t(120);
          const mode1=(mbs.find(b=>b.classList.contains('on'))||{}).dataset?.mode;
          const pressed=mbs.filter(b=>b.getAttribute('aria-pressed')==='true').length;
          const qm=document.getElementById('qmode').textContent;
          /* 四种模式逐一点一遍：每次只能有一个 on / aria-pressed，qmode 必须同步全名。 */
          const cycle=[];
          for(const m of ['seq','loop','one','shuffle']){
            mbs.find(b=>b.dataset.mode===m).click(); await t(60);
            cycle.push({m, on:mbs.filter(x=>x.classList.contains('on')).map(x=>x.dataset.mode),
              pressed:mbs.filter(x=>x.getAttribute('aria-pressed')==='true').length,
              qm:document.getElementById('qmode').textContent});
          }
          document.querySelectorAll('#qlist .qrow')[5].click(); await t(500);
          const qOn=[...document.querySelectorAll('#qlist .qrow')].findIndex(x=>x.classList.contains('on'));
          const cur=document.getElementById('cur').textContent;
          document.getElementById('qclose').click(); await t(200);
          const closed=!document.getElementById('queue').classList.contains('on');
          return {open,rows,onIdx,labels,mode0,mode1,pressed,cycle,qm,qOn,cur,closed};
        })()""")
        if isinstance(d3, dict) and '__err' in d3:
            say(False, f"队列 JS 异常: {d3['__err']}")
        else:
            say(d3['open'] and d3['rows']>=100, f"播放列表打开且含队列（{d3['rows']} 行）")
            say(d3['onIdx']>=0, f"播放列表高亮当前曲（第 {d3['onIdx']+1} 行）")
            say(d3.get('labels') == ['顺序', '列表循环', '单曲循环', '随机'],
                f"四种播放模式以文字常驻显示：{d3.get('labels')}")
            say(d3['mode0'] != d3['mode1'] and d3.get('pressed') == 1 and bool(d3['qm']),
                f"模式键可切换且只有一项按下（{d3['mode0']} → {d3['mode1']}，"
                f"pressed={d3.get('pressed')}，{d3['qm']}）")
            want = {'seq': '顺序播放', 'loop': '列表循环',
                    'one': '单曲循环', 'shuffle': '随机播放'}
            cyc = d3.get('cycle') or []
            say(len(cyc) == 4 and all(c.get('on') == [c.get('m')] and c.get('pressed') == 1
                                      and c.get('qm') == want.get(c.get('m')) for c in cyc),
                f"四种模式逐项可选中且 qmode 同步: {cyc}")
            say(d3['qOn']==5, f"点播放列表第 6 行切曲 → 当前行 {d3['qOn']+1}（{d3['cur'][:24]}）")
            say(d3['closed'], "播放列表能关闭")
            # 队列自成一屏：单独留一张，检查拖动把手、删除/下一首按钮和顶部复位键是否真的在。
            ev("document.getElementById('playlistBtn').click()")
            time.sleep(0.45)
            say(os.path.getsize(shot('queue')) > 20000, f"队列：{shot('queue')}")
            d3b = ev(r"""(async()=>{
              const t=ms=>new Promise(r=>setTimeout(r,ms));
              const rows=()=>[...document.querySelectorAll('#qlist .qrow')];
              const title=i=>{const r=rows()[i];return r?r.querySelector('.qt').firstChild.textContent.trim():''};
              const before=[title(0),title(1),title(2)];
              const dt=new DataTransfer();
              const r0=rows()[0], r2=rows()[2], rr=r2.getBoundingClientRect();
              r0.dispatchEvent(new DragEvent('dragstart',{bubbles:true,dataTransfer:dt}));
              r2.dispatchEvent(new DragEvent('dragover',{bubbles:true,dataTransfer:dt,
                clientY:rr.bottom-2}));
              r2.dispatchEvent(new DragEvent('drop',{bubbles:true,dataTransfer:dt,
                clientY:rr.bottom-2}));
              await t(120);
              const moved=[title(0),title(1),title(2)];
              const orderBtn=!document.getElementById('qorder').hidden;
              document.getElementById('qorder').click(); await t(120);
              const restoredOrder=[title(0),title(1),title(2)];
              const curIdx=rows().findIndex(r=>r.classList.contains('on'));
              const pick=title(3);
              rows()[3].querySelector('.qnext').click(); await t(120);
              const afterNext=rows().map((_,i)=>title(i));
              const idxPick=afterNext.indexOf(pick);
              const n0=rows().length, delTitle=title(1);
              rows()[1].querySelector('.qdel').click(); await t(120);
              const n1=rows().length;
              const hasDel=rows().some((_,i)=>title(i)===delTitle);
              const list=document.getElementById('qlist');
              list.scrollTop=140; await t(60);
              const saved=list.scrollTop;
              document.getElementById('qclose').click(); await t(120);
              document.getElementById('playlistBtn').click(); await t(260);
              const reopened=document.getElementById('qlist').scrollTop;
              document.getElementById('qreset').click(); await t(520);
              const reset=document.getElementById('qlist').scrollTop;
              document.getElementById('qclose').click();
              return {before,moved,orderBtn,restoredOrder,curIdx,pick,idxPick,n0,n1,hasDel,saved,reopened,reset,
                handles:document.querySelectorAll('#qlist .qhandle').length,
                nextBtns:document.querySelectorAll('#qlist .qnext').length,
                delBtns:document.querySelectorAll('#qlist .qdel').length};
            })()""")
            if isinstance(d3b, dict) and '__err' in d3b:
                say(False, f"队列交互 JS 异常: {d3b['__err']}")
            else:
                say(d3b.get('handles', 0) > 0 and d3b.get('nextBtns', 0) > 0
                    and d3b.get('delBtns', 0) > 0,
                    f"队列行有拖动把手/下一首/删除（{d3b.get('handles')} / "
                    f"{d3b.get('nextBtns')} / {d3b.get('delBtns')}）")
                say(d3b.get('moved') == [d3b['before'][1], d3b['before'][2], d3b['before'][0]]
                    and d3b.get('orderBtn'),
                    f"拖动首行到第三行后顺序变化: {d3b.get('before')} → {d3b.get('moved')}")
                say(d3b.get('restoredOrder') == d3b.get('before'),
                    f"「原序」恢复初始顺序: {d3b.get('restoredOrder')}")
                want_idx = d3b.get('curIdx', 0) if 3 < d3b.get('curIdx', 0) else d3b.get('curIdx', 0) + 1
                say(d3b.get('idxPick') == want_idx,
                    f"「下一首播放」把第 4 行插到当前曲之后（当前 {d3b.get('curIdx')}，"
                    f"新位置 {d3b.get('idxPick')}，期望 {want_idx}）")
                say(d3b.get('n1') == d3b.get('n0') - 1 and not d3b.get('hasDel'),
                    f"删除一行后队列 {d3b.get('n0')} → {d3b.get('n1')}，被删曲不再出现")
                say(d3b.get('saved', 0) > 0 and abs(d3b.get('reopened', 0) - d3b.get('saved', 0)) <= 2,
                    f"关闭再打开记住滚动位置（{d3b.get('saved')} → {d3b.get('reopened')}）")
                say(d3b.get('reset') == 0, f"顶部复位键回到顶部（scrollTop={d3b.get('reset')}）")
                d3c = ev(r"""(async()=>{
                  const t=ms=>new Promise(r=>setTimeout(r,ms));
                  const rows=[...document.querySelectorAll('#list .row')];
                  const pick=rows[7].querySelector('.nm').textContent.trim();
                  rows[7].querySelector('.rownext').click(); await t(80);
                  const flash=rows[7].classList.contains('nextflash');
                  document.getElementById('playlistBtn').click(); await t(240);
                  const q=[...document.querySelectorAll('#qlist .qrow')];
                  const on=q.findIndex(r=>r.classList.contains('on'));
                  const idx=q.findIndex(r=>r.querySelector('.qt').firstChild.textContent.trim()===pick);
                  document.getElementById('qclose').click();
                  return {pick,flash,on,idx};
                })()""")
                if isinstance(d3c, dict) and '__err' in d3c:
                    say(False, f"主列表下一首 JS 异常: {d3c['__err']}")
                else:
                    say(d3c.get('flash'), f"主列表「下一首播放」有落点反馈（{d3c.get('pick')}）")
                    say(d3c.get('idx') == d3c.get('on', -1) + 1,
                        f"主列表曲目插到当前曲之后（当前 {d3c.get('on')}，"
                        f"新位置 {d3c.get('idx')}）")

        print('== 筛选与搜索 ==')
        d4 = ev(r"""(async()=>{
          const t=ms=>new Promise(r=>setTimeout(r,ms)); const n0=document.querySelectorAll('.row').length;
          const q=document.getElementById('q'); q.value='灾厄'; q.dispatchEvent(new Event('input')); await t(300);
          const n1=document.querySelectorAll('.row').length;
          q.value=''; q.dispatchEvent(new Event('input')); await t(300);
          const cu=[...document.querySelectorAll('.chip[data-k=usage]')][0]; cu.click(); await t(300);
          const n2=document.querySelectorAll('.row').length; const on1=cu.classList.contains('on');
          const cs0=getComputedStyle(cu), fg=cs0.color;
          const bg=cs0.backgroundColor;
          const rgb=s=>{let m=s.match(/color\(srgb\s+([\d.]+)\s+([\d.]+)\s+([\d.]+)/i);
            if(m)return [+m[1],+m[2],+m[3]];m=s.match(/rgba?\(([^)]+)\)/i);
            if(m)return m[1].replace(/\//g,' ').split(/[ ,]+/).filter(Boolean).slice(0,3).map(Number);
            m=s.match(/oklab\(\s*([\d.]+)\s+([-\d.]+)\s+([-\d.]+)/i);if(!m)return null;
            const L=+m[1],a=+m[2],b=+m[3],l=L+.3963377774*a+.2158037573*b,
              m0=L-.1055613458*a-.0638541728*b,n=L-.0894841775*a-1.291485548*b;
            return [4.0767416621*l**3-3.3077115913*m0**3+.2309699292*n**3,
              -1.2684380046*l**3+2.6097574011*m0**3-.3413193965*n**3,
              -.0041960863*l**3-.7034186147*m0**3+1.707614701*n**3].map(x=>Math.max(0,Math.min(1,x<=.0031308?12.92*x:1.055*x**(1/2.4)-.055))*255)};
          const lum=a=>{if(!a)return NaN;const c=a.map(x=>x>1?x/255:x).map(x=>x<=.04045?x/12.92:((x+.055)/1.055)**2.4);
            return .2126*c[0]+.7152*c[1]+.0722*c[2]};
          const lf=lum(rgb(fg)), lb=lum(rgb(bg)), contrast=Number.isFinite(lf+lb)?(Math.max(lf,lb)+.05)/(Math.min(lf,lb)+.05):0;
          cu.click(); await t(300); const n3=document.querySelectorAll('.row').length;
          const cs=[...document.querySelectorAll('.chip[data-k=scene]')][0]; cs.click(); await t(300);
          const n4=document.querySelectorAll('.row').length; cs.click(); await t(300);
          return {n0,n1,n2,n3,n4,on1,first:cu.dataset.v,scene:cs.dataset.v,fg,bg,contrast};
        })()""")
        if isinstance(d4, dict) and '__err' not in d4:
            say(d4['n1'] >= 1 and d4['n1'] < d4['n0'], f"搜「灾厄」得 {d4['n1']} 行")
            say(0 < d4['n2'] < d4['n0'] and d4['on1'], f"按用途「{d4['first']}」筛出 {d4['n2']} 行且 chip 高亮")
            say(d4['contrast'] >= 4.5,
                f"昼主题选中 chip 字/底对比度 ≥4.5:1（{d4['contrast']:.2f}:1，{d4['fg']} / {d4['bg']}）")
            say(d4['n3'] == d4['n0'], f"再点一次取消筛选，恢复 {d4['n3']} 行")
            say(0 < d4['n4'] < d4['n0'], f"按出处「{d4['scene']}」筛出 {d4['n4']} 行")
        else:
            say(False, f"筛选 JS 异常: {d4}")

        print('== 两套主题截图（交人看，不由脚本判审美）==')
        # 水波只在指针划过时起浪；先真的划两笔，再截昼图，才能证明"水波回来了"。
        w = ev(r"""(async()=>{
          const t=ms=>new Promise(r=>setTimeout(r,ms));
          const fire=(ty,x,y)=>window.dispatchEvent(new PointerEvent(ty,{bubbles:true,
            clientX:x,clientY:y,pointerId:9,isPrimary:true}));
          fire('pointerdown',140,360);
          for(let i=0;i<24;i++){ fire('pointermove',140+i*34,360+Math.sin(i/2)*26); await t(22); }
          fire('pointerup',970,360); await t(220);
          return window.WaterBg?WaterBg.stats():null;
        })()""")
        say(isinstance(w, dict) and w.get('strokes', 0) > 0 and w.get('peak', 0) > 0
            and w.get('frames', 0) > 1,
            f"划过海面后水波真的起浪: {w}")
        say(os.path.getsize(shot('light')) > 20000, f"昼：{shot('light')}")
        # 潮水特写：拖到 42% 再裁 #bar，2.2 倍放大 —— 全页图里那条只有几十像素高，看不出波与水珠
        ev("""(()=>{const el=document.getElementById('tide'),r=el.getBoundingClientRect();
            const mk=(ty)=>new PointerEvent(ty,{bubbles:true,clientX:r.left+r.width*0.42,
              clientY:r.top+r.height/2,pointerId:7,isPrimary:true});
            el.dispatchEvent(mk('pointerdown'));el.dispatchEvent(mk('pointermove'));
            el.dispatchEvent(mk('pointerup'));return 1})()""")
        time.sleep(1.0)
        say(os.path.getsize(shot('bar', '#bar')) > 8000, f"昼播放器与液态水特写：{shot('bar', '#bar')}")
        # 标签行特写：窄屏下首行可能被折叠前的筛选栏推下视口，先滚入视口再裁
        ev("(()=>{const r=document.querySelector('.row');if(r)r.scrollIntoView({block:'center'});return 1})()")
        time.sleep(0.25)
        say(os.path.getsize(shot('row', '.row')) > 8000, f"首行特写：{shot('row', '.row')}")
        # 上一组筛选可能把正在播的曲子筛出列表（`.row.playing` 就不存在了），
        # 所以量材质前先就地重播当前视图的第一行——也让夜主题截图里能看到在播行。
        ev("""(()=>{document.querySelector('.row .play').click();return 1})()""")
        time.sleep(0.8)
        ev("""(()=>{document.querySelector('#gTheme [data-t=dark]').click();return 1})()""")
        time.sleep(1.2)
        say(os.path.getsize(shot('dark')) > 20000, f"夜：{shot('dark')}")
        # 拖到 56% 再截夜色播放器 2.2x 特写（先收拢回 11.5px 平时态）
        ev("""(()=>{const el=document.getElementById('tide'),r=el.getBoundingClientRect();
            const mk=(ty)=>new PointerEvent(ty,{bubbles:true,clientX:r.left+r.width*0.56,
              clientY:r.top+r.height/2,pointerId:8,isPrimary:true});
            el.dispatchEvent(mk('pointerdown'));el.dispatchEvent(mk('pointermove'));
            el.dispatchEvent(mk('pointerup'));
            el.dispatchEvent(new PointerEvent('pointerleave',{bubbles:true,pointerId:8,isPrimary:true}));
            return 1})()""")
        time.sleep(0.95)
        say(os.path.getsize(shot('bar_dark', '#bar')) > 8000, f"夜播放器与光液槽特写：{shot('bar_dark', '#bar')}")
        # 悬停 + 按住拖拽态：验证光液槽展开至 ~20px、液态透镜拉伸变形且时间气泡浮出
        d_drag = ev(r"""(async()=>{
          const t=ms=>new Promise(r=>setTimeout(r,ms));
          const el=document.getElementById('tide'),r=el.getBoundingClientRect();
          const mk=(ty,f)=>new PointerEvent(ty,{bubbles:true,clientX:r.left+r.width*f,
            clientY:r.top+r.height/2,pointerId:11,isPrimary:true});
          el.dispatchEvent(mk('pointerenter',0.58));
          el.dispatchEvent(mk('pointerdown',0.58));
          el.dispatchEvent(mk('pointermove',0.64));
          await t(260);
          el.dispatchEvent(mk('pointermove',0.66));
          await t(180);
          const bub=document.getElementById('bub');
          const bubOp=bub?parseFloat(getComputedStyle(bub).opacity||'0'):0;
          const liq=window.BgmLiquid?BgmLiquid.stats():null;
          return {bubOp,bubTxt:bub?bub.textContent:'',liq};
        })()""")
        say(os.path.getsize(shot('bar_drag', '#bar')) > 8000, f"夜播放器拖拽态特写：{shot('bar_drag', '#bar')}")
        ev("""(()=>{const el=document.getElementById('tide'),r=el.getBoundingClientRect();
            el.dispatchEvent(new PointerEvent('pointerup',{bubbles:true,clientX:r.left+r.width*0.66,
              clientY:r.top+r.height/2,pointerId:11,isPrimary:true}));
            el.dispatchEvent(new PointerEvent('pointerleave',{bubbles:true,pointerId:11,isPrimary:true}));
            return 1})()""")
        time.sleep(0.35)
        d5 = ev(r"""(()=>{const el=document.querySelector('.row.playing');
            const bf=x=>x?getComputedStyle(x).backdropFilter:'(无元素)';
            const hasPx=id=>{const c=document.getElementById(id);if(!c||!c.width||!c.height)return false;
              let x=c.getContext('2d');
              if(!x){const tmp=document.createElement('canvas');tmp.width=c.width;tmp.height=c.height;
                x=tmp.getContext('2d');if(!x)return false;try{x.drawImage(c,0,0);}catch(e){return false;}}
              const d=x.getImageData(0,0,c.width,c.height).data;
              for(let i=3;i<d.length;i+=40){if(d[i]>20)return true;}return false;};
            const barEl=document.querySelector('.bar');
            const barBf=bf(barEl);
            const dropNodes=[...document.querySelectorAll('#barDrops .drop, .bar-drops .drop')];
            const hasDropFilter=!!document.getElementById('dropLens');
            const n=[...document.querySelectorAll('.row')].slice(0,40)
              .every(r=>(getComputedStyle(r).backdropFilter||'none')==='none');
            const chip=document.querySelector('.chip[data-k=usage]');chip.click();
            const s=getComputedStyle(chip), fg=s.color, bg=s.backgroundColor;
            const rgb=v=>{let m=v.match(/color\(srgb\s+([\d.]+)\s+([\d.]+)\s+([\d.]+)/i);
              if(m)return [+m[1],+m[2],+m[3]];m=v.match(/rgba?\(([^)]+)\)/i);
              if(m)return m[1].replace(/\//g,' ').split(/[ ,]+/).filter(Boolean).slice(0,3).map(Number);
              m=v.match(/oklab\(\s*([\d.]+)\s+([-\d.]+)\s+([-\d.]+)/i);if(!m)return null;
              const L=+m[1],a=+m[2],b=+m[3],l=L+.3963377774*a+.2158037573*b,
                m0=L-.1055613458*a-.0638541728*b,n=L-.0894841775*a-1.291485548*b;
              return [4.0767416621*l**3-3.3077115913*m0**3+.2309699292*n**3,
                -1.2684380046*l**3+2.6097574011*m0**3-.3413193965*n**3,
                -.0041960863*l**3-.7034186147*m0**3+1.707614701*n**3].map(x=>Math.max(0,Math.min(1,x<=.0031308?12.92*x:1.055*x**(1/2.4)-.055))*255)};
            const lum=a=>{if(!a)return NaN;const x=a.map(v=>v>1?v/255:v).map(v=>v<=.04045?v/12.92:((v+.055)/1.055)**2.4);
              return .2126*x[0]+.7152*x[1]+.0722*x[2]};
            const l1=lum(rgb(fg)),l2=lum(rgb(bg)),contrast=Number.isFinite(l1+l2)?(Math.max(l1,l2)+.05)/(Math.min(l1,l2)+.05):0;
            const lg=window.LiquidGlass?{on:LiquidGlass.on,buckets:LiquidGlass.buckets,filters:LiquidGlass.filters}:null;
            const liq=window.BgmLiquid?BgmLiquid.stats():null;
            return {barBf,barHasBglg:barEl.classList.contains('bglg'),lg,liq,
              tideHasPx:hasPx('tideCv'),orbHasPx:hasPx('ppOrb'),
              dropCount:dropNodes.length,hasDropFilter,
              play:bf(el),plainZero:n,fg,bg,contrast}})()""")
        # 2026-12-25：纯粹冰海琉璃 —— 移除外壳假水滴(#dropLens / .drop)；
        # 播放器单盒挂载 LiquidGlass 真边缘折射，591 条普通曲目行严格零 backdrop-filter；
        # WebGL2 光学棱镜光液槽(#tideCv)与透明卫星轨道球体播放键(#ppOrb)就绪。
        say(isinstance(d5, dict) and 'blur' in str(d5.get('barBf', ''))
            and d5.get('plainZero') is True
            and (not d5.get('lg') or d5['lg'].get('buckets', 0) <= 2),
            f"夜主题：播放器玻璃折射生效（桶数 ≤2）且普通曲目行零 backdrop-filter: {d5}")
        liq = d5.get('liq') if isinstance(d5, dict) else None
        say(isinstance(d5, dict) and d5.get('tideHasPx') and d5.get('orbHasPx')
            and d5.get('dropCount', -1) == 0 and d5.get('hasDropFilter') is False
            and isinstance(liq, dict) and liq.get('inited') is True
            and liq.get('renderer') in ('webgl2', 'webgl', '2d')
            and liq.get('frames', 0) >= 1 and liq.get('orbFrames', 0) >= 1,
            f"假水滴已移除且 WebGL2 光液槽(#tideCv)与轨道球体(#ppOrb)渲染正常: "
            f"tide={d5.get('tideHasPx') if isinstance(d5,dict) else None}, "
            f"orb={d5.get('orbHasPx') if isinstance(d5,dict) else None}, "
            f"drops={d5.get('dropCount') if isinstance(d5,dict) else None}, "
            f"dropFilter={d5.get('hasDropFilter') if isinstance(d5,dict) else None}, "
            f"liq={liq}")
        d_liq = d_drag.get('liq') if isinstance(d_drag, dict) else None
        say(isinstance(d_drag, dict) and isinstance(d_liq, dict)
            and d_liq.get('expand', 0) > 0.5 and d_liq.get('drag', 0) > 0.5
            and d_drag.get('bubOp', 0) > 0.5,
            f"悬停/拖拽展开态生效（expand>0.5, drag>0.5, 气泡可见）: {d_drag}")
        say(isinstance(d5, dict) and d5.get('contrast', 0) >= 4.5,
            f"夜主题选中 chip 字/底对比度 ≥4.5:1（{d5.get('contrast', 0):.2f}:1，"
            f"{d5.get('fg')} / {d5.get('bg')}）")

        # 纯净听歌模式：切换后 body.zen 生效并截图，再还原
        z1 = ev("""(()=>{const b=document.getElementById('zenBtn');if(!b)return {ok:false};
            b.click();const on=document.body.classList.contains('zen');return {ok:true,on}})()""")
        time.sleep(0.5)
        say(os.path.getsize(shot('zen')) > 12000, f"纯净听歌模式：{shot('zen')}")
        z2 = ev("""(()=>{const b=document.getElementById('zenBtn');if(!b)return false;
            b.click();return !document.body.classList.contains('zen')})()""")
        say(isinstance(z1, dict) and z1.get('on') and z2 is True,
            f"纯净听歌模式可进入并还原: enter={z1}, exit={z2}")

        # 站用壁纸下仍保持冰海琉璃视觉层级（普通行无模糊、背景图正常透出）
        d5b = ev(r"""(()=>{const r=document.documentElement;
            r.classList.add('has-sitebg');
            r.style.setProperty('--site-bg','url("data:image/svg+xml,%3Csvg xmlns=%27http://www.w3.org/2000/svg%27 width=%2710%27 height=%2710%27%3E%3Crect width=%2710%27 height=%2710%27 fill=%27%231b5e7a%27/%3E%3C/svg%3E")');
            const bf=s=>getComputedStyle(document.querySelector(s)).backdropFilter;
            const bg=s=>getComputedStyle(document.querySelector(s)).backgroundColor;
            return {chip:bf('.chip'),q:bf('input.q'),row:bf('.row'),bar:bf('.bar'),
              chipBg:bg('.chip'),
              bodyImg:getComputedStyle(document.body).backgroundImage.startsWith('url("data:')}})()""")
        say(isinstance(d5b, dict) and d5b.get('row') == 'none' and d5b.get('chip') == 'none'
            and d5b.get('q') == 'none' and 'blur' in str(d5b.get('bar', '')) and d5b.get('bodyImg') is True,
            f"站用壁纸下：普通行/chip/搜索零模糊，播放器保持玻璃折射，壁纸已透出: {d5b}")

        print('== 主页入口 ==')
        d6 = ev("""(async()=>{ const r=await fetch('index.html'); const b=await r.text();
                    return {status:r.status, has:b.includes(\"location.href='bgm.html'\")}; })()""")
        say(isinstance(d6, dict) and d6.get('status') == 200 and d6.get('has'),
            f"index.html 可取且含「音乐库」入口按钮")
        print()
        if FAIL:
            print(f'[FAIL] {len(FAIL)} 条判据未过')
            return 1
        print('[PASS] BGM 页全部判据通过（截图在 .diag/bgm_shot_*.png，需人眼过一遍）')
        return 0
    finally:
        try:
            if ws:
                ws.close()
        except Exception:
            pass
        chrome_tree.kill_tree(proc.pid)
        if _httpd:
            _httpd.shutdown()
            _httpd.server_close()


if __name__ == '__main__':
    sys.exit(main())
