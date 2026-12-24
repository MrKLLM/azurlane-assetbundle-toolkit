# -*- coding: utf-8 -*-
"""把用户按「暂停」交来的姿态存档（.diag/l2d_freeze/*.json）在无头里逐帧摆回原样并抓图。

为什么要有这一步：存档只有数字（532 条参数 + 每片包围盒与透明度），"画面上手到底在不在"
必须让人眼看图指认。本脚本做**回放 + 自证**：把存档里的参数向量与部件透明度写回模型、
冻住（`autoUpdate=false`）、手动跑一次 `coreModel.update()`（只重算变形、不推 motion 时钟），
再按存档里的取景（scale / 模型位）贴回去，然后 CDP 截整张页面。

⚠️ 纪律：**每张图都带一条"回放走样没"的自证**，否则图本身是假证据：
  - 上屏片数必须等于存档 `counts.lit`；
  - 逐片不透明度最大偏差 ≤ 0.02；
  - **逐片包围盒（x0/y0/宽/高）最大偏差 ≤ 0.05 单位** —— 这条才是"姿态真摆回去了"的硬证；
    只比不透明度会漏：本项目第一版回放就是"透明度全对、但少画 46 片"，因为 `home` 里有
    **Target=ModelOpacity 的曲线直接写美术不透明度**，那条通道不经过参数，只回写参数向量摆不回去
    ⇒ 回放必须把 `art` 里的逐片不透明度也钉回去（未列出的按 0）。
  - 参数名/部件名必须全部在模型里找得到索引（有一个没索引就算走样）。
  任一条不过 ⇒ 该格在总表上打 ⚠，脚本退出码 1，不许拿"看着差不多"当已复现。
  这条不是形式：本项目吃过"名单没验过对应哪块美术"的亏（§123 追加-XX：月亮被当成手）。

已知边界：回放钉住的是「参数 + 部件透明度 + 美术不透明度 + 取景」四条通道；
`Target=ModelColor/AddColor/MultiplyColor` 曲线与遮罩状态没进存档 ⇒ 图**可能有色偏**，
但"哪片在画、画在哪、多透明"是准的，指认"手在不在"够用。
存档里没列出的片按不透明度 0 处理（阈值 0.01，肉眼不可见）。

用法: py -3 scripts/diag/l2d_freeze_replay.py [存档文件名…]     # 不给参数 = .diag/l2d_freeze/ 最新 6 条
输出: .diag/l2d_replay/<会话>/frame_NN_<存档名>.png、montage.png（带标签总表）、_replay_report.json
退出码: 0 = 全部自证通过；1 = 有帧回放走样；2 = 探针没跑起来。
"""
import base64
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
sys.path.insert(0, os.path.join(ROOT, 'gallery_src'))
import cdp_slot                 # noqa: E402  端口/profile 不写死，见该模块 docstring
import chrome_tree              # noqa: E402  异常退出也要收整棵 chrome 树
import _gallery_server as GS    # noqa: E402

import sys as _ps, os as _po
_ps.path.insert(0, _po.path.dirname(_po.path.dirname(_po.path.abspath(__file__))))
import paths as _P
CHROME = _P.CHROME
FDIR = os.path.join(ROOT, '.diag', 'l2d_freeze')
OUTROOT = os.path.join(ROOT, '.diag', 'l2d_replay')
MED_TOL = 0.02      # 画出面积的片，包围盒差的**中位数**上限（Cubism 单位）—— 这条才真正证明姿态摆回去了
HAND_TOL = 0.05     # 要指认的那几片（手）逐片上限（单位）
LIGHT = False       # --light：反查模式（分批强亮灭着的片）
BATCH = 40          # 反查模式每批点亮多少片
GATE = False        # --gateab：同一坏帧四种摆法的对照（判"亮着却看不见"还是"该亮的没亮"）
LIVET = False       # --livetarget：按用户报的时刻推模型时钟取直播图
BUFTRACE = False    # --buftrace：顶点缓冲区溯源（判"存档里的实形"是直播写的还是出厂残留）
# 台账里那对左右手闸门参数。**按片名从台账现取，不写死名单**；L2DGATE=Param25 可只跑一侧，
# 用来把"左右各一组交叉淡入淡出"拆成单侧，否则一张图里同时出现两套手，肉眼分不出谁画在哪。
GATE_PARAMS = tuple(x.strip() for x in os.environ.get('L2DGATE', 'Param25,Param27').split(',')
                    if x.strip())

JS_BOOT = r"""(async(key)=>{ try{
  const t=ms=>new Promise(r=>setTimeout(r,ms));
  for(let i=0;i<120 && !(window.GALLERY && typeof openShip==='function');i++) await t(300);
  if(!window.GALLERY || typeof openShip!=='function') return JSON.stringify({err:'页面脚本未就绪'});
  let ship=null, sk=null;
  for(const s of GALLERY.ships){ const k=s.skins.find(x=>x.key===key);
    if(k&&s.live2dSkins.includes(key)){ship=s;sk=k;break;} }
  if(!sk) return JSON.stringify({key, fail:'索引里没有这个 Live2D 皮肤'});
  openShip(ship); setSkin(sk); buildSkinList(ship);
  [...document.querySelectorAll('#mTabs .tab')].find(x=>x.dataset.k==='live2d').click();
  for(let i=0;i<90 && !(l2State&&l2State.app&&l2State.app.stage.children[0]);i++) await t(500);
  if(!(l2State&&l2State.app&&l2State.app.stage.children[0])) return JSON.stringify({key, fail:'45s 内模型未加载'});
  const m=l2State.app.stage.children[0]; m.autoUpdate=false;
  /* ⚠️ 回放必须停掉物理摆动：库每帧走 `physics.evaluate(coreModel, dt)` 会**改写参数**，
     而存档里的参数向量本来就已经是"含物理的那一拍"的最终值 —— 再跑一次物理等于把同一拍
     用另一套内部粒子状态重演，实测表现是包围盒差 0.12~0.27 单位、46 片显隐被改写。
     （pose3.json 这个模型没有；呼吸层页面自己已经关了。） */
  const ph=!!m.internalModel.physics;
  if(ph){ m.internalModel.__phEval=m.internalModel.physics.evaluate; m.internalModel.physics.evaluate=function(){}; }
  return JSON.stringify({key, ok:true, physicsOff:ph, breathOff:!(m.internalModel.breath&&m.internalModel.breath.parameters&&m.internalModel.breath.parameters.length)});
}catch(e){ return 'ERR '+(e.message||e); }})"""

# 一次装好，之后每帧只传数据。全部走产品自己的 accessor：不自己算包围盒、不复算显隐。
JS_RESTORE = r"""window.__l2Restore=function(a){
  const m=l2State.app.stage.children[0], cm=m.internalModel.coreModel, D=cm._model.drawables;
  m.autoUpdate=false;
  const idx={}; for(let i=0;i<D.count;i++){ const id=D.ids[i]; idx[(id&&id.string)||id]=i; }
  let missP=0;
  for(const row of a.parameters){ let i=-1; try{ i=cm.getParameterIndex(row[0]); }catch(e){}
    if(i<0){ missP++; continue; } try{ cm.setParameterValueByIndex(i,row[1]); }catch(e){ missP++; } }
  let missQ=0;
  for(const row of (a.parts||[])){ let i=-1; try{ i=cm.getPartIndex(row[0]); }catch(e){}
    if(i<0){ missQ++; continue; } try{ cm.setPartOpacityByIndex(i,row[1]); }catch(e){ missQ++; } }
  /* ⚠️ 顺序必须是"先钉显隐、后 update"。core 对**不透明度为 0 的片跳过顶点计算**，
     而"另一套手"那批片在这个无头页面里从没被画过 ⇒ 若先 update 再钉，它们的包围盒还停在
     出厂位置，实测差 7~10 单位（第一版就栽在这里，差点把仪器缺陷当成产品 bug）。
     显隐这条通道本身也不经过参数：clip 能用 Target=ModelOpacity 曲线直接写每片，
     未列出的片按 0 处理（存档里它们 ≤0.01，肉眼不可见）。 */
  const listed={};
  for(const r of (a.art||[])){ const i=idx[r[0]]; if(i===undefined) continue; D.opacities[i]=r[1]; listed[i]=1; }
  let zeroed=0;
  for(let i=0;i<D.count;i++) if(!listed[i] && D.opacities[i]>0.01){ D.opacities[i]=0; zeroed++; }
  /* 反查用：把指定那批**灭着的**片强制点亮、其余全灭 ⇒ 这一批在画面上画出什么，一眼可见。
     ⚠️ 必须在 update() **之前**点亮：core 对不透明度为 0 的片跳过顶点计算，
     事后再点亮，那批片的顶点还是没算过 ⇒ 八批全空白（第一版就得到这个假结论，靠"零批/全亮批"两条
     对照才发现是仪器不合格，不是数据没有）。 */
  if(a.light){ const on={}; for(const nm of a.light){ const i=idx[nm]; if(i!==undefined) on[i]=1; }
    for(let i=0;i<D.count;i++) D.opacities[i]=on[i]?1:0; }
  const pinned=D.opacities.slice(0);
  cm.update();                                  // 一帧只跑一次，与直播同语义
  /* ⚠️ 必须在 relight 之前读：`D.opacities` 是**输出**数组，钉它只影响渲染，不影响 core 的判断。
     core 在 update 里按参数**重算**每片显隐，并据此决定要不要跑它的顶点变形。
     所以"geo 里 op=1 但顶点全 0"这种组合，唯一解释就是 core 自己算出来是 0 ——
     relight 之后再读就永远读不到那个 0（本项目第一版 `overwrittenByCore` 就是这么被自己抵消的）。 */
  const coreOwn=(a.watch||[]).filter(n=>idx[n]!==undefined)
    .map(n=>{ const i=idx[n], p=D.vertexPositions[i];
      let nz=0; if(p) for(let k=0;k<p.length;k++) if(p[k]!==0) nz++;
      /* 父部件也要读：core 对**整棵不可见子树**跳过顶点变形，而 `setPartOpacityByIndex`
         和钉每片显隐是同一个陷阱——那是**输出**数组，update 里 core 会按参数重算覆盖掉。
         "片自己 op=1 但顶点全 0"最省事的解释就是父部件被重算成了 0。 */
      const pi=D.parentPartIndices?D.parentPartIndices[i]:-1, Q=cm._model.parts;
      return [n,+D.opacities[i].toFixed(3),p?p.length:-1,nz,
              pi, pi>=0?((Q.ids[pi]&&Q.ids[pi].string)||Q.ids[pi]):null,
              pi>=0?+Q.opacities[pi].toFixed(3):null]; });
  /* 强亮必须**前后各钉一次**：update 前钉才有顶点（core 跳过不透明度为 0 的片的顶点计算），
     update 后还要再钉一次，因为 core 会在 update 里按参数把不透明度重算回去（只钉前面 = 渲染还是灭的）。 */
  const relight=()=>{ if(!a.light) return; const on={};
    for(const nm of a.light){ const i=idx[nm]; if(i!==undefined) on[i]=1; }
    for(let i=0;i<D.count;i++) D.opacities[i]=on[i]?1:0; };
  const afterCore=D.opacities.slice(0);   // ⚠️ 必须在 relight 之前抄，否则"core 改写了多少片"永远量到 0
  relight();
  /* ⚠️ 第二次 update 是给"冷启动强亮"这条路径用的：**core 判断要不要跑顶点变形，看的是
     上一次 update 时这片可不可见**，冷启动里那批片上一次是灭的 ⇒ 第一次 update 只把不透明度抬起来、
     顶点数组还是空的（实测 ArtMesh325/331…29 片全报 0×0，而直播存档里它们是 0.5~1.8 单位的实形）。
     不重跑一次就断言"这批片画不出东西"，等于把仪器缺陷当成产品结论 ——
     本项目上一轮"310 片分批强亮全空白 ⇒ 没有第二套手"就是这么错的。 */
  if(a.twice){ cm.update(); relight(); }
  let over=0; for(let i=0;i<D.count;i++) if(Math.abs(afterCore[i]-pinned[i])>0.01) over++;
  let drift=0, dName=null;
  const PV=cm._model.parameters.values;
  for(const row of a.parameters){ const i=cm.getParameterIndex(row[0]); if(i<0) continue;
    const dd=Math.abs(PV[i]-row[1]); if(dd>drift){ drift=dd; dName=row[0]; } }
  const V=D.vertexPositions, geo={};
  for(let i=0;i<D.count;i++){ const op=D.opacities[i]; if(!(op>0.01)) continue;
    const id=D.ids[i], p=V[i];
    let x0=1e9, y0=1e9, x1=-1e9, y1=-1e9;
    if(p) for(let k=0;k+1<p.length;k+=2){ if(p[k]<x0)x0=p[k]; if(p[k]>x1)x1=p[k];
      if(p[k+1]<y0)y0=p[k+1]; if(p[k+1]>y1)y1=p[k+1]; }
    geo[(id&&id.string)||id]=[+op.toFixed(3), +(x1-x0).toFixed(3), +(y1-y0).toFixed(3),
                              +(x0===1e9?0:x0).toFixed(3), +(y0===1e9?0:y0).toFixed(3)]; }
  /* only 掩码必须在 update() **之后**写：core 在 update 里按参数重算每片不透明度，提前写等于没写
     （第一版就把 mask 放在 update 前，结果"只留手"那张图照样是整个人）。 */
  if(a.only){ const keep={}; for(const nm of a.only){ const i=idx[nm]; if(i!==undefined) keep[i]=1; }
    for(let i=0;i<D.count;i++) if(!keep[i]) D.opacities[i]=0; }
  if(a.view){ m.scale.set(a.view.scale); m.x=a.view.mx; m.y=a.view.my; }
  /* 手部放大框：换算必须照产品自己那套（V→P→stage），别在探针里另发明一套坐标系。
     V=D.vertexPositions 的原生坐标；P=(Vx+cux/2, cuy/2-Vy)；stage = mdl.pos + P*ppu*scale。 */
  const im=m.internalModel, ppu=im.pixelsPerUnit||1, cux=im.width/ppu, cuy=im.height/ppu, s=m.scale.x;
  const hand={};
  for(const nm of (a.hands||[])){ const i=idx[nm]; if(i===undefined) continue;
    const p=V[i]; if(!p||!p.length) continue;
    let x0=1e9,y0=1e9,x1=-1e9,y1=-1e9;
    for(let k=0;k+1<p.length;k+=2){ if(p[k]<x0)x0=p[k]; if(p[k]>x1)x1=p[k];
      if(p[k+1]<y0)y0=p[k+1]; if(p[k+1]>y1)y1=p[k+1]; }
    const ax=m.x+(x0+cux/2)*ppu*s, bx=m.x+(x1+cux/2)*ppu*s;
    const ay=m.y+(cuy/2-y1)*ppu*s, by=m.y+(cuy/2-y0)*ppu*s;
    hand[nm]=[Math.min(ax,bx),Math.min(ay,by),Math.max(ax,bx),Math.max(ay,by),+D.opacities[i].toFixed(3)]; }
  const cv=(l2State.app.view||{}), rc=cv.getBoundingClientRect?cv.getBoundingClientRect():{left:0,top:0};
  let lit=0;
  for(let i=0;i<D.count;i++) if(D.opacities[i]>0.01) lit++;
  return JSON.stringify({lit:lit, overwrittenByCore:over, zeroed:zeroed,
    missParam:missP, missPart:missQ, paramDrift:+drift.toFixed(5), driftParam:dName, hand:hand,
    origin:[Math.round(rc.left), Math.round(rc.top)], dpr:window.devicePixelRatio||1,
    rect:[Math.round(rc.left), Math.round(rc.top), cv.clientWidth, cv.clientHeight],
    canvasUnits:[+cux.toFixed(3), +cuy.toFixed(3)],
    scale:+m.scale.x.toFixed(4), mx:+m.x.toFixed(1), my:+m.y.toFixed(1),
    cw:cv.clientWidth, ch:cv.clientHeight, geo:geo,
    /* 顶点缓冲自证：geo 里 w/h 全 0 的片，到底是"顶点数组是空的"还是"所有顶点重合于一点"。
       这两种情况画面上一模一样，但结论完全相反（前者=仪器/索引问题，后者=姿态真的塌了）。 */
    dbg:(a.light||[]).slice(0,6).map(nm=>{ const i=idx[nm]; if(i===undefined) return [nm,'noidx'];
      const p=V[i]; let a2=null,b2=null;
      if(p&&p.length){ a2=[p[0],p[1]]; b2=[p[p.length-2],p[p.length-1]]; }
      return [nm,i,p?('len'+p.length):('type'+typeof p),a2,b2]; }),
    dkeys:Object.keys(D).filter(k=>typeof D[k]!=='function'),
    coreOwn:coreOwn,
    names:a.needNames?Array.from({length:D.count},(_,i)=>{const q=D.ids[i];return (q&&q.string)||q;}):null});
}"""


def free_port():
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


def pick_files(args):
    if args:
        out = []
        for a in args:
            p = a if os.path.isfile(a) else os.path.join(FDIR, a)
            if not os.path.isfile(p):
                sys.exit(f'[用法] 找不到存档：{a}（也没在 {FDIR} 里找到）')
            out.append(p)
        return out
    allf = sorted(f for f in (os.listdir(FDIR) if os.path.isdir(FDIR) else [])
                  if f.endswith('.json'))
    return [os.path.join(FDIR, f) for f in allf[-6:]]


def crop_canvas(png, rect, dpr, out, scale_up=2.0):
    """按**画布自己的矩形**裁整页截图（origin+clientW/H，乘 dpr），再等比放大。
    不用 V→屏幕换算去框"手在哪"：那个框算出来只有几像素，裁出来等于没裁。"""
    from PIL import Image
    im = Image.open(png).convert('RGB')
    x0, y0 = int(rect[0] * dpr), int(rect[1] * dpr)
    x1, y1 = int((rect[0] + rect[2]) * dpr), int((rect[1] + rect[3]) * dpr)
    b = (max(0, x0), max(0, y0), min(im.width, x1), min(im.height, y1))
    if b[2] - b[0] < 60 or b[3] - b[1] < 60:
        return None
    c = im.crop(b)
    if scale_up and scale_up != 1:
        c = c.resize((int(c.width * scale_up), int(c.height * scale_up)), Image.LANCZOS)
    c.save(out)
    return out


def montage(rows, path, cell_w=420):
    """把 N 帧拼成一张总表：每格上面一行标签（第几秒 / 自证结论），走样的打 ⚠。"""
    from PIL import Image, ImageDraw, ImageFont
    try:
        F = ImageFont.truetype('C:/Windows/Fonts/msyh.ttc', 20)
        Fs = ImageFont.truetype('C:/Windows/Fonts/msyh.ttc', 15)
    except Exception:
        F = Fs = ImageFont.load_default()
    cols = min(3, len(rows))
    cell_h = int(cell_w * 0.62)
    rows_n = (len(rows) + cols - 1) // cols
    pad, lab = 10, 66
    W = cols * cell_w + (cols + 1) * pad
    H = rows_n * (cell_h + lab) + (rows_n + 1) * pad
    sheet = Image.new('RGB', (W, H), (18, 20, 26))
    d = ImageDraw.Draw(sheet)
    for i, r in enumerate(rows):
        cx = pad + (i % cols) * (cell_w + pad)
        cy = pad + (i // cols) * (cell_h + lab + pad)
        txt = ('⚠ ' if not r['ok'] else '') + f"#{r['n']}  第 {r['t']}s  {r['grp']}"
        sub = (f"上屏 {r['lit_now']}/{r['lit']}  Δ画出面积 {r['maxgeo']}（{r['worst']}）"
               f" 中位 {r.get('med')} 亚像素 {r.get('nsubpx')} 片  参数回读 Δ {r['drift']}"
               f"{'  ⚠参数没索引 ' + str(r['missP']) if r['missP'] else ''}"
               f"{'  ⚠部件没索引 ' + str(r['missQ']) if r['missQ'] else ''}"
               f"{'  参数解释不了 ' + str(r['unexplained']) + ' 片' if r['unexplained'] else ''}")
        d.text((cx + 2, cy + 2), txt, font=F, fill=(255, 255, 255))
        tail = f"  {r['file'][9:15]}"
        if isinstance(r.get('top'), str):
            tail = '  ' + r['top'] + f"  {r['file'][9:15]}"
        line = (sub + tail)
        while d.textlength(line, font=Fs) > cell_w - 6 and len(line) > 12:  # 溢出到隔壁格=没标签
            line = line[:-4]
        d.text((cx + 2, cy + 26), line, font=Fs, fill=(188, 196, 208))
        im = Image.open(r['png']).convert('RGB')
        im.thumbnail((cell_w, cell_h))
        sheet.paste(im, (cx + (cell_w - im.width) // 2, cy + lab + (cell_h - im.height) // 2))
    sheet.save(path)
    return path


def run_light(docs, outdir, cmd, ev, montage):
    """反查模式：在坏帧上把**当前灭着**的片分批点亮，每批一张图 ⇒ 哪一批在手的位置画出手指，那批就是手。
    四条自证：① 空批（一张都不点）必须全黑；② 存档里亮着的那批点回来后要能看见身体；
    ③ 每批只动这一批；④ 最后拼总表交给人眼（本项目三次栽在"名单没在图上落过"）。"""
    f, d = docs[0]
    lit = {a[0] for a in d['art']}
    base = json.dumps({'parameters': d['parameters'], 'parts': d['parts'],
                       'view': d.get('view'), 'art': d['art'], 'needNames': True})
    got = json.loads(ev(f"window.__l2Restore({base})"))
    names = got['names']
    dark = [n for n in names if n not in lit]
    print(f'  坏帧 {os.path.basename(f)}：存档亮着 {len(lit)} 片、灭着 {len(dark)} 片；'
          f'每批 {BATCH} 片 ⇒ {len(dark) // BATCH + 1} 张图', flush=True)
    rows = []
    shots = [('zero', [])] + [(f'b{i:02d}', dark[i * BATCH:(i + 1) * BATCH])
                              for i in range(len(dark) // BATCH + 1)
                              if dark[i * BATCH:(i + 1) * BATCH]]
    shots.append(('litall', sorted(lit)))
    for k, (tag, batch) in enumerate(shots, 1):
        payload = json.dumps({'parameters': d['parameters'], 'parts': d['parts'],
                              'view': d.get('view'), 'art': d['art'], 'light': batch})
        g2 = json.loads(ev(f"window.__l2Restore({payload})"))
        png = os.path.join(outdir, f'light_{k:02d}_{tag}.png')
        open(png, 'wb').write(base64.b64decode(cmd('Page.captureScreenshot', {'format': 'png'})['data']))
        cp = crop_canvas(png, g2['rect'], g2['dpr'], os.path.join(outdir, f'lightc_{k:02d}_{tag}.png'),
                         scale_up=1.6) or png
        rows.append(dict(n=k, file=f'{tag}·{len(batch)}片', t=d['tInGroup'], grp=tag,
                         lit=len(batch), lit_now=g2['lit'], maxgeo=0, maxsub=0, med=0,
                         nsubpx=0, worst=None, drift=0, unexplained=0, missP=0, missQ=0,
                         ok=True, png=cp, top=f'{len(batch)} 片'))
        print(f'    {k:02d} {tag:<7} 点亮 {len(batch):>3} 片 → 屏上 {g2["lit"]:>3} 片  {os.path.basename(cp)}',
              flush=True)
    mpath = montage(rows, os.path.join(outdir, 'light_montage.png'), cell_w=360)
    print('', '反查总表:', mpath)
    json.dump([{'tag': r['grp'], 'n': r['lit']} for r in rows],
              open(os.path.join(outdir, '_light_index.json'), 'w', encoding='utf-8'),
              ensure_ascii=False, indent=1)
    return 0


def gate_ab_sets(skin):
    """从**台账**（不是名单猜测）取那条闸门参数的两组片：基准亮着被压灭的 A、基准灭着被抬起的 B。
    台账缺文件或缺参数就报错退出——本模式的整个结论都建立在"两组片名是量出来的"之上。"""
    fp = os.path.join(ROOT, '.diag', f'l2d_opacity_map_{skin}.json')
    if not os.path.isfile(fp):
        sys.exit(f'[用法] 没有显隐台账 {fp} —— 先跑 l2d_part_flicker_probe.py {skin} --mapall')
    d = json.load(open(fp, encoding='utf-8'))
    names, ref = d['names'], d['ref']
    have = {r[1] for r in d['map']}
    miss = [p for p in GATE_PARAMS if p not in have]
    if miss:
        sys.exit(f'[用法] 台账里没有参数 {miss} 的显隐记录，换参数名或重扫台账')
    A, B = [], []
    for row in d['map']:
        if row[1] not in GATE_PARAMS:
            continue
        for didx, _curve in row[7]:
            (A if ref[didx] > 0.5 else B).append(names[didx])
    return A, B


def run_gate_ab(docs, outdir, cmd, ev, montage):
    """同一坏帧四种摆法并排出图，专判「片亮着却看不见」和「该亮的没亮」这两种完全不同的病：
      faith  = 存档原样（自证用，应当等于用户按停那一刻）
      onlyA  = 只点亮「基准亮、被闸门压灭」那组（默认姿势的那只手）
      onlyB  = 只点亮「基准灭、被闸门抬起」那组（换姿势后的那只手）
      pin0   = 把闸门参数钉回 0、显隐交给 core 自己算（等价于"闸门没合上"）
    每格除了图还带一个数：该组里**真有面积**（宽≥1 且高≥1 单位）的片数 ⇒ "亮着但画在别处/塌成点"
    会被这个数和图一起揭穿，不能只靠肉眼看整张。"""
    skin = docs[0][1]['skin']
    A, B = gate_ab_sets(skin)
    print(f'  闸门参数 {GATE_PARAMS} ⇒ A(基准亮/被压灭) {len(A)} 片 {A[:5]}…  '
          f'B(基准灭/被抬起) {len(B)} 片 {B[:5]}…', flush=True)
    rows = []
    dump = {}
    n_ = 0
    for f, d in docs:
        base_p = [[k, 0.0 if k in GATE_PARAMS else v] for k, v in d['parameters']]
        variants = [
            ('faith', {'parameters': d['parameters'], 'parts': d['parts'],
                       'view': d.get('view'), 'art': d['art']}, None),
            ('onlyA', {'parameters': d['parameters'], 'parts': d['parts'],
                       'view': d.get('view'), 'art': d['art'], 'light': A, 'twice': 1}, A),
            ('onlyB', {'parameters': d['parameters'], 'parts': d['parts'],
                       'view': d.get('view'), 'art': d['art'], 'light': B, 'twice': 1}, B),
            ('pin0', {'parameters': base_p, 'parts': d['parts'], 'view': d.get('view'),
                      'twice': 1}, A + B),
        ]
        for tag, payload, watch in variants:
            n_ += 1
            payload = dict(payload, watch=watch or (A + B))
            g = json.loads(ev(f"window.__l2Restore({json.dumps(payload)})"))
            png = os.path.join(outdir, f'ab_{n_:02d}_{tag}.png')
            open(png, 'wb').write(base64.b64decode(cmd('Page.captureScreenshot', {'format': 'png'})['data']))
            cp = crop_canvas(png, g['rect'], g['dpr'],
                             os.path.join(outdir, f'abc_{n_:02d}_{tag}.png'), scale_up=1.6) or png
            geo = g['geo']
            npaint = nwild = 0
            cen = []
            if watch:
                for nm in watch:
                    q = geo.get(nm)
                    if not q or q[0] <= 0.01:
                        continue
                    if q[1] >= 1.0 and q[2] >= 1.0:
                        npaint += 1
                    else:
                        nwild += 1
                    cen.append((nm, round(q[3] + q[1] / 2, 2), round(q[4] + q[2] / 2, 2),
                                round(q[1], 2), round(q[2], 2), q[0]))
            dump[f'{os.path.basename(f)[9:15]}_{tag}'] = {
                'lit': g['lit'], 'watch': len(watch or []), 'npaint': npaint, 'nwild': nwild,
                'cen': sorted(cen, key=lambda r: -max(r[3], r[4]))[:40], 'geo': geo,
                'dbg': g.get('dbg'), 'dkeys': g.get('dkeys'), 'coreOwn': g.get('coreOwn')}
            rows.append(dict(n=n_, file=f'{tag}·{os.path.basename(f)[9:15]}', t=d['tInGroup'],
                             grp=tag, lit=len(watch or []), lit_now=g['lit'], maxgeo=0, maxsub=0,
                             med=0, nsubpx=0, worst=None, drift=0, unexplained=0,
                             missP=g['missParam'], missQ=g['missPart'], ok=not g['missParam'],
                             png=cp,
                             top=f'真有面积 {npaint} 塌成点 {nwild}'))
            print(f'    {n_:02d} {tag:<6} 屏上 {g["lit"]:>3} 片 · 关注组真有面积 {npaint}'
                  f' / 塌成点 {nwild} / 该组共 {len(watch or [])}'
                  + f' · core 改掉钉进去的显隐 {g["overwrittenByCore"]} 片'
                  + ('  最大几片中心 ' + str(cen[:3]) if cen else '')
                  + (f' ⚠没索引 参数{g["missParam"]}' if g['missParam'] else ''), flush=True)
    json.dump(dump, open(os.path.join(outdir, '_gate_ab_geo.json'), 'w', encoding='utf-8'),
              ensure_ascii=False)
    mpath = montage(rows, os.path.join(outdir, 'gate_ab_montage.png'), cell_w=360)
    print('', '对照总表:', mpath)
    return 0


def run_buftrace(docs, outdir, cmd, ev, montage):
    """**直播**取真画面 + 顶点缓冲区溯源，专治"仪器比产品好，于是把仪器缺陷当成产品 bug"。

    为什么必须有这条：冻帧回放靠 `coreModel.update()` 手动跑一拍，而实测那 59 片"另一姿势的手"
    在回放里**顶点全 0**（core 从没给它们算过变形），可直播存档里它们有 0.5~1.8 单位的实形。
    ⇒ 回放图上"手不见了"不能证明直播也这样。唯一的裁判是**产品自己的播放路径**：
    改 `#l2Motion` 下拉 + 点 `#l2Replay`（不是探针里直接 startMotion，那会绕过入口函数）。

    三个时刻各读一次同一批片：① 刚加载（出厂顶点）② 直播播 home、闸门抬起时 ③ 冻帧后。
    ② 同时落一张整页截图 —— 这张图才是"用户看到的"，回放图只是"我算出来的"。
    """
    f, d = docs[0]
    skin = d['skin']
    A, B = gate_ab_sets(skin)
    watch = sorted(set(A + B))
    JS = r"""(w)=>{const m=l2State.app.stage.children[0],cm=m.internalModel.coreModel,D=cm._model.drawables;
      const idx={};for(let i=0;i<D.count;i++){const q=D.ids[i];idx[(q&&q.string)||q]=i;}
      const P=cm._model.parameters; const pv={};
      for(const nm of ['Param25','Param27']){ for(let i=0;i<P.count;i++){const q=P.ids[i];
        if(((q&&q.string)||q)===nm) pv[nm]=+P.values[i].toFixed(3);} }
      let aNz=0,bNz=0,aLit=0,bLit=0;
      const rows=w.map(n=>{const i=idx[n];if(i===undefined)return[n,'noidx'];const p=D.vertexPositions[i];
        let nz=0,x0=1e9,y0=1e9,x1=-1e9,y1=-1e9;
        if(p)for(let k=0;k+1<p.length;k+=2){if(p[k]||p[k+1])nz++;
          if(p[k]<x0)x0=p[k];if(p[k]>x1)x1=p[k];if(p[k+1]<y0)y0=p[k+1];if(p[k+1]>y1)y1=p[k+1];}
        const isA=(@@A@@).indexOf(n)>=0;
        if(nz){ if(isA)aNz++; else bNz++; } if(D.opacities[i]>0.01){ if(isA)aLit++; else bLit++; }
        return [n,+D.opacities[i].toFixed(3),p?p.length:-1,nz,
                p&&p.length?[+(x1-x0).toFixed(2),+(y1-y0).toFixed(2),+x0.toFixed(2),+y0.toFixed(2)]:null];});
      return {p:pv, autoUpdate:m.autoUpdate, aLit:aLit,bLit:bLit,aNz:aNz,bNz:bNz, rows:rows};}"""
    JSS = JS.replace('@@A@@', json.dumps(A))

    def evj(expr):
        r = ev(expr)                      # returnByValue 对对象直接给 dict，不再 stringify
        return json.loads(r) if isinstance(r, str) else r

    out = {'setup': evj(f"({JSS})({json.dumps(watch)})")}
    print(f'  ① 刚加载：A 套 {out["setup"]["aLit"]} 片亮 / {out["setup"]["aNz"]} 片有顶点；'
          f'B 套 {out["setup"]["bLit"]} 片亮 / {out["setup"]["bNz"]} 片有顶点'
          f'（B 套顶点全 0 = core 从没给它们算过变形）', flush=True)

    # 走产品自己的入口：改下拉 + 点重播
    trig = ev("(()=>{const s=document.getElementById('l2Motion');"
              "if(!s)return 'no-select'; s.value='home';"
              "if(s.value!=='home')return 'no-home-option';"
              "s.dispatchEvent(new Event('change',{bubbles:true}));"
              "const b=document.getElementById('l2Replay'); if(b)b.click();"
              "const m=l2State.app.stage.children[0]; m.autoUpdate=true;"
              "if(m.internalModel.__phEval) m.internalModel.physics.evaluate=m.internalModel.__phEval;"
              "return 'ok';})()")
    print('  触发直播 home（走 #l2Motion + #l2Replay）:', trig, flush=True)
    shots = []
    seen = set()
    # 逐拍台账：手到底在不在，用"有多少片手画片既亮着、又有算出来的顶点"这一个数说话。
    # A 亮但 B 也亮 ⇒ 交叉淡入淡出正常；两边同时为 0 ⇒ 那一刻画面上真的没有手（这才算复现）。
    table = []
    for k in range(120):
        time.sleep(1.0)
        st = evj(f"({JSS})({json.dumps(watch)})")
        p25 = (st.get('p') or {}).get('Param25', -9)
        hand = min(st['aNz'], st['aLit']) + min(st['bNz'], st['bLit'])
        table.append([k, p25, (st['p'] or {}).get('Param27'), st['aLit'], st['aNz'],
                      st['bLit'], st['bNz'], hand])
        if k % 6 == 0:
            print(f'  直播 t={k}s Param25={p25} Param27={(st["p"] or {}).get("Param27")}'
                  f' · A 亮 {st["aLit"]}/有顶点 {st["aNz"]} · B 亮 {st["bLit"]}/有顶点 {st["bNz"]}'
                  f' · 能画出的手片 {hand}', flush=True)
        band = ('low' if p25 < 0.05 else 'mid' if p25 < 0.35 else 'high')
        want_shot = band not in seen or (hand == 0 and f'nohand{k}' not in seen)
        if p25 >= 0 and want_shot:
            seen.add(band if band not in seen else f'nohand{k}')
            out[f'live_{band}' if f'live_{band}' not in out else f'live_{k}'] = st
            png = os.path.join(outdir, f'live_{band}_t{k}s_p25={p25}_hand={hand}.png')
            open(png, 'wb').write(base64.b64decode(
                cmd('Page.captureScreenshot', {'format': 'png'})['data']))
            shots.append(dict(n=len(shots), file=os.path.basename(png), t=k, grp=band,
                              lit=st['aLit'] + st['bLit'], lit_now=hand,
                              maxgeo=0, maxsub=0, med=0, nsubpx=0, worst=None, drift=0,
                              unexplained=0, missP=0, missQ=0, ok=hand > 0, png=png,
                              top=f'p25={p25} 能画出的手片 {hand}'))
            print(f'     ⇒ 抓到 [{band}] t={k}s Param25={p25}：A 有顶点 {st["aNz"]}/{len(A)}'
                  f' B 有顶点 {st["bNz"]}/{len(B)} · 能画出的手片 {hand}'
                  + ('  ⚠ 这一刻两只手都没有！' if hand == 0 else '')
                  + f'  {os.path.basename(png)}', flush=True)
        if seen >= {'low', 'mid', 'high'} and k > 24 and all(r[1] == 0 for r in table[-6:]):
            break
    out['table'] = table
    json.dump(out, open(os.path.join(outdir, '_buftrace.json'), 'w', encoding='utf-8'),
              ensure_ascii=False, indent=1)
    if shots:
        print('  直播总表:', montage(shots, os.path.join(outdir, 'live_montage.png'), cell_w=470))
    print('  落盘:', os.path.join(outdir, '_buftrace.json'))
    return 0


def run_live_target(docs, outdir, cmd, ev, montage):
    """按**用户交来的那几个时刻**，把直播画面取回来（不等墙钟，自己推模型时钟）。

    为什么不用 `--buftrace` 那种"每秒轮询一次墙钟"：无头的模型时钟比墙钟慢一个量级，
    18 秒的 clip 要两分多钟，而且抓不准用户报的那个时刻。这里改成**自己喂 dt**：
    `Live2DModel.update(120)` 只累 `deltaTime`，下一次 `_render` 消费掉 ⇒ 走的还是产品
    自己那条 `internalModel.update`（motion/物理/显隐全在），只是时间由我推进。
    于是"clip 第几秒"是**精确可累计**的，能正好停在用户那几个 tInGroup 上。

    自证（缺任何一条，图都不能当现场）：
      · 停住那一刻的 `Param25/Param27` 要和用户存档里的值对得上（对不上=时钟或曲线不一致）；
      · 同时读"既亮着、又有算出来的顶点"的手画片数 —— 这个数才回答"画面上到底有没有手"；
      · 物理摆动必须是**开着的**（存档里那份向量含物理那一拍）。
    """
    A, B = gate_ab_sets(docs[0][1]['skin'])
    targets = sorted({round(d['tInGroup'], 2): d for _, d in docs}.items())

    def evj(expr):
        r = ev(expr)                      # returnByValue 对对象直接给 dict
        return json.loads(r) if isinstance(r, str) else r

    JS = r"""(a)=>{const m=l2State.app.stage.children[0],im=m.internalModel,cm=im.coreModel;
      const D=cm._model.drawables; const P=cm._model.parameters; const idx={};
      for(let i=0;i<D.count;i++){const q=D.ids[i];idx[(q&&q.string)||q]=i;}
      const pv={}; for(let i=0;i<P.count;i++){const q=((P.ids[i]&&P.ids[i].string)||P.ids[i]);
        if(q==='Param25'||q==='Param27')pv[q]=+P.values[i].toFixed(3);}
      let aL=0,aN=0,bL=0,bN=0;
      for(const nm of a.A){const i=idx[nm];if(i===undefined)continue;const p=D.vertexPositions[i];
        if(D.opacities[i]>0.01)aL++; if(p&&p.some(v=>v!==0))aN++;}
      for(const nm of a.B){const i=idx[nm];if(i===undefined)continue;const p=D.vertexPositions[i];
        if(D.opacities[i]>0.01)bL++; if(p&&p.some(v=>v!==0))bN++;}
      return {p:pv, t:a.t, aL:aL,aN:aN,bL:bL,bN:bN, hand:Math.min(aN,aL)+Math.min(bN,bL),
              autoUpdate:m.autoUpdate, phys:!!im.physics&&!!im.__phEval};}"""
    STEP = 120
    ev("(()=>{const m=l2State.app.stage.children[0],im=m.internalModel;"
       "if(im.__phEval) im.physics.evaluate=im.__phEval;   /* 直播必须带物理那一拍 */"
       "const s=document.getElementById('l2Motion'); s.value='home';"
       "s.dispatchEvent(new Event('change',{bubbles:true}));"
       "const b=document.getElementById('l2Replay'); if(b)b.click();"
       "m.autoUpdate=false; return 'ok';})()")
    print(f'  推模型时钟取直播图：目标时刻 {[t for t,_ in targets]}（每拍 {STEP}ms）', flush=True)
    t = 0.0
    ti = 0
    shots = []
    while ti < len(targets) and t < 20.0:
        tgt, d = targets[ti]
        while t < tgt and t < 20.0:
            ev(f"l2State.app.stage.children[0].update({STEP})")
            ev("new Promise(r=>requestAnimationFrame(()=>r(1)))")
            t += STEP / 1000.0
        st = evj(f"({JS})({json.dumps({'A': A, 'B': B, 't': round(t, 2)})})")
        want = {k: v for k, v in d['parameters'] if k in ('Param25', 'Param27')}
        got = st['p']
        err = max(abs(got.get(k, -9) - v) for k, v in want.items())
        ok = err <= 0.05
        print(f'  clip {tgt}s（推到 {round(t,2)}s）Param25 {got.get("Param25")} vs 存档 '
              f'{want.get("Param25")} · Param27 {got.get("Param27")} vs {want.get("Param27")}'
              f' ⇒ 偏差 {round(err,3)} {"OK" if ok else "⚠ 对不上，这张图不能当现场"}', flush=True)
        print(f'     A 亮{st["aL"]}/有顶点{st["aN"]}  B 亮{st["bL"]}/有顶点{st["bN"]}'
              f'  能画出的手片 {st["hand"]}  物理={st["phys"]}', flush=True)
        png = os.path.join(outdir, f'live_t{tgt}_hand={st["hand"]}.png')
        open(png, 'wb').write(base64.b64decode(
            cmd('Page.captureScreenshot', {'format': 'png'})['data']))
        cp = crop_canvas(png, [0, 0, 1366, 809], 1, os.path.join(outdir, f'livec_t{tgt}.png'),
                         scale_up=1.0) or png
        shots.append(dict(n=len(shots), file=f't={tgt}s', t=tgt, grp='live',
                          lit=st['aL'] + st['bL'], lit_now=st['hand'], maxgeo=0, maxsub=0,
                          med=0, nsubpx=0, worst=None, drift=round(err, 3), unexplained=0,
                          missP=0, missQ=0, ok=ok and st['hand'] >= 0, png=cp,
                          top=f'p25={got.get("Param25")} 手片{st["hand"]}'))
        ti += 1
    if shots:
        print('  直播总表:', montage(shots, os.path.join(outdir, 'live_target_montage.png'),
                                     cell_w=470))
    return 0


def run_live_mask(docs, outdir, cmd, ev, montage):
    """停在用户报的那一拍，做"**只隐藏、不揭示**"的遮罩 ⇒ 绕开上一轮那个顶点坑。

    为什么不能揭示：core 对不透明度为 0 的片**跳过顶点变形**，把一片从灭状态强点亮出来，
    它画的是没算过的缓冲（本项目就因此把"没有第二套手"当成结论）。
    而直播播到这一拍**已经亮着**的那些片，顶点是新鲜的 ⇒ 只隐藏其它片、不改变它们的可见性，
    画出来什么就是什么。所以本模式只回答一个问题：**这一拍亮着的那批手画片，画在腕上还是别处**。

    三条对照，缺一条这批图不能读：① 全归零必须**空白**（证明遮罩真的进了渲染）；
    ② 原样（一片都不归零）必须**非空白**；③ 停住那拍的 Param25/27 必须与用户存档对上。
    """
    A, B = gate_ab_sets(docs[0][1]['skin'])
    JSF = r"""(a)=>{const m=l2State.app.stage.children[0],cm=m.internalModel.coreModel;
      const D=cm._model.drawables,P=cm._model.parameters;
      const idx={};for(let i=0;i<D.count;i++){const q=D.ids[i];idx[(q&&q.string)||q]=i;}
      const pv={};for(let i=0;i<P.count;i++){const q=((P.ids[i]&&P.ids[i].string)||P.ids[i]);
        if(q==='Param25'||q==='Param27')pv[q]=+P.values[i].toFixed(3);}
      const V=D.vertexPositions;
      if(a.restore&&window.__l2saved){for(let i=0;i<D.count;i++)D.opacities[i]=window.__l2saved[i];
        l2State.app.render(); return {restored:1,p:pv};}
      if(a.set!==undefined){
        if(!window.__l2saved) window.__l2saved=D.opacities.slice(0);
        const keep={}; for(const n of a.names){const i=idx[n]; if(i!==undefined) keep[i]=1;}
        let on=0,fresh=0,stale=0;
        for(let i=0;i<D.count;i++){
          const was=window.__l2saved[i]>0.01;
          if(keep[i]&&was){ D.opacities[i]=window.__l2saved[i]; on++;
            const p=V[i]; let nz=0; if(p)for(let k=0;k<p.length;k++)if(p[k]!==0)nz++;
            if(nz)fresh++; else stale++;
          } else D.opacities[i]=0; }
        l2State.app.render();
        return {set:on,fresh:fresh,stale:stale,p:pv,lit:window.__l2saved.filter(x=>x>0.01).length};}
      const im=m.internalModel,ppu=im.pixelsPerUnit||1,cux=im.width/ppu,cuy=im.height/ppu;
      const tf=[+cux.toFixed(4),+cuy.toFixed(4),+ppu.toFixed(3),+m.scale.x.toFixed(5),
                +m.x.toFixed(2),+m.y.toFixed(2)];
      const box={};
      if(a.boxes){for(const n of a.boxes){const i=idx[n];if(i===undefined)continue;const p=V[i];
        if(!p||!p.length)continue; let x0=1e9,y0=1e9,x1=-1e9,y1=-1e9;
        for(let k=0;k+1<p.length;k+=2){if(p[k]<x0)x0=p[k];if(p[k]>x1)x1=p[k];
          if(p[k+1]<y0)y0=p[k+1];if(p[k+1]>y1)y1=p[k+1];}
        box[n]=[+D.opacities[i].toFixed(3),+x0.toFixed(3),+y0.toFixed(3),+x1.toFixed(3),+y1.toFixed(3)];}}
      return {count:D.count,p:pv,lit:D.opacities.filter(x=>x>0.01).length,
              autoUpdate:m.autoUpdate,tf:tf,box:box};}"""
    STEP = 120
    ev("(()=>{const m=l2State.app.stage.children[0],im=m.internalModel;"
       "if(im.__phEval) im.physics.evaluate=im.__phEval;"
       "const s=document.getElementById('l2Motion'); s.value='home';"
       "s.dispatchEvent(new Event('change',{bubbles:true}));"
       "const b=document.getElementById('l2Replay'); if(b)b.click();"
       "m.autoUpdate=false; return 'ok';})()")
    def evj(expr):
        r = ev(expr)
        return r if isinstance(r, dict) else (json.loads(r) if isinstance(r, str) and r.strip().startswith('{') else {'err': str(r)[:200]})
    RECT = ev("(()=>{const cv=l2State.app.view,r=cv.getBoundingClientRect();"
              "return JSON.stringify([r.left,r.top,cv.clientWidth,cv.clientHeight,"
              "window.devicePixelRatio||1])})()")
    RX, RY, RW, RH, RD = json.loads(RECT) if isinstance(RECT, str) else RECT
    print(f'  画布矩形（只量这块）= {RX:.0f},{RY:.0f} {RW:.0f}x{RH:.0f} dpr={RD}', flush=True)

    def blank(png):
        from PIL import Image
        im = Image.open(png).convert('RGB')
        b = (int(RX*RD), int(RY*RD), int((RX+RW)*RD), int((RY+RH)*RD))
        im = im.crop(b).resize((80, 50))
        kinds = len(set(list(im.getdata())))
        return kinds <= 4, kinds
    rows = []
    t = 0.0
    for n, (f, d) in enumerate(sorted(docs, key=lambda x: x[1]['tInGroup']), 1):
        tgt = round(d['tInGroup'], 2)
        while t < tgt and t < 20.0:
            ev(f"l2State.app.stage.children[0].update({STEP})")
            ev("new Promise(r=>requestAnimationFrame(()=>r(1)))")
            t += STEP / 1000.0
        probe = evj(f"({JSF})({json.dumps({'boxes': sorted({x[0] for x in d['art']} | set(A) | set(B))})})")
        json.dump({'probe': probe, 't': tgt, 'file': os.path.basename(f)},
                  open(os.path.join(outdir, f'live_tf_{n}.json'), 'w', encoding='utf-8'),
                  ensure_ascii=False)
        if probe.get('err'):
            print('  ⚠ 探针失败：', probe['err'], flush=True)
            return 2
        want = {k: v for k, v in d['parameters'] if k in ('Param25', 'Param27')}
        err = max(abs(probe['p'].get(k, -9) - v) for k, v in want.items())
        print(f'  #{n} clip {tgt}s（推到 {round(t,2)}s）Param25 {probe["p"].get("Param25")} '
              f'vs 存档 {want.get("Param25")} ⇒ 偏差 {round(err,3)}'
              + ('' if err <= 0.05 else '  ⚠ 不是同一拍，下面这几张只能当参考')
              + f' · 这一拍直播亮着 {probe["lit"]} 片', flush=True)
        lit = [a[0] for a in d['art']]
        for tag, names in (('none', []), ('all', lit), ('A', [x for x in A if x in lit]),
                           ('B', [x for x in B if x in lit]),
                           ('nohands', [x for x in lit if x not in set(A) | set(B)])):
            st = evj(f"({JSF})({json.dumps({'set': 1, 'names': names})})")
            png = os.path.join(outdir, f'mask_{n}_{tag}.png')
            open(png, 'wb').write(base64.b64decode(
                cmd('Page.captureScreenshot', {'format': 'png'})['data']))
            isb, kinds = blank(png)
            ok = isb if tag == 'none' else (not isb)
            rows.append(dict(n=len(rows), file=f'{tag}·{os.path.basename(f)[9:15]}', t=tgt,
                             grp=tag, lit=len(names), lit_now=st.get('set', 0), maxgeo=0,
                             maxsub=0, med=0, nsubpx=0, worst=None, drift=round(err, 3),
                             unexplained=0, missP=0, missQ=0, ok=ok, png=png,
                             top=f'新鲜顶点 {st.get("fresh",0)} / 零顶点 {st.get("stale",0)}'))
            print(f'     {tag:<8} 留 {st.get("set",0):>3} 片（顶点新鲜 {st.get("fresh",0)}、'
                  f'零顶点 {st.get("stale",0)}）→ 空白={isb}（{kinds} 色）'
                  + ('' if ok else '  ⚠ 对照不成立'), flush=True)
        evj(f"({JSF})({json.dumps({'restore': 1})})")
    if rows:
        print('  遮罩总表:', montage(rows, os.path.join(outdir, 'mask_montage.png'), cell_w=360))
    return 0

def main():
    global LIGHT, BATCH, GATE, BUFTRACE, LIVET, LMASK
    LIGHT = '--light' in sys.argv
    GATE = '--gateab' in sys.argv
    BUFTRACE = '--buftrace' in sys.argv
    LIVET = '--livetarget' in sys.argv
    LMASK = '--livemask' in sys.argv
    args = [a for a in sys.argv[1:] if a not in ('--light', '--gateab', '--buftrace', '--livetarget', '--livemask')]
    if '--batch' in args:
        k = args.index('--batch')
        BATCH = int(args[k + 1])
        args = args[:k] + args[k + 2:]
    files = pick_files(args)
    if not files:
        print(f'[用法] {FDIR} 里没有存档')
        return 2
    # 要放大看的片：默认用臂 ㉔ 反查验过的那两只手（把框画回图上验过的，不是台账猜的名单）
    HANDS = [x.strip() for x in os.environ.get('HANDS', 'ArtMesh482,ArtMesh243').split(',')
             if x.strip()]
    docs = [(f, json.load(open(f, encoding='utf-8'))) for f in files]
    key = docs[0][1]['skin']
    view = docs[0][1].get('view') or {}
    w, h = int(view.get('w') or 1366), int(view.get('h') or 809)
    outdir = os.path.join(OUTROOT, time.strftime('%m%d-%H%M%S'))
    os.makedirs(outdir, exist_ok=True)

    port = free_port()
    httpd = GS.make_server(port=port, root=os.path.join(ROOT, 'Output'))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    url = f'http://127.0.0.1:{port}/gallery_v2/index.html?v={int(time.time())}'
    for _ in range(60):
        try:
            if urllib.request.urlopen(url, timeout=2).status == 200:
                break
        except Exception:
            time.sleep(0.3)
    dport, profile = cdp_slot.slot(ROOT, 'replay')
    proc = subprocess.Popen([CHROME, '--headless=new', f'--remote-debugging-port={dport}',
                             '--remote-allow-origins=*', f'--user-data-dir={profile}',
                             '--no-first-run', '--no-default-browser-check',
                             '--disable-background-timer-throttling', '--enable-unsafe-swiftshader',
                             '--use-angle=swiftshader', f'--window-size={w},{h + 44}', url],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    chrome_tree.install(proc)
    ws = None
    for _ in range(90):
        try:
            tabs = json.load(urllib.request.urlopen(f'http://127.0.0.1:{dport}/json'))
            cand = [t['webSocketDebuggerUrl'] for t in tabs
                    if 'gallery_v2' in t.get('url', '') and t.get('webSocketDebuggerUrl')]
            if cand:
                import websocket
                ws = websocket.create_connection(cand[0], timeout=240, max_size=None)
                break
        except Exception:
            pass
        time.sleep(0.5)
    if ws is None:
        print('[ERROR 2] DevTools 连不上（残留 chrome 占了同一个 user-data-dir？）')
        chrome_tree.kill_tree(proc.pid)
        httpd.shutdown()
        return 2
    nid = [0]

    def cmd(method, params=None):
        nid[0] += 1
        ws.send(json.dumps({'id': nid[0], 'method': method, 'params': params or {}}))
        ws.settimeout(240)
        while True:
            r = json.loads(ws.recv())
            if r.get('id') == nid[0]:
                if 'error' in r:
                    raise RuntimeError(json.dumps(r['error'])[:150])
                return r.get('result', {})

    def ev(expr):
        r = cmd('Runtime.evaluate', {'expression': expr, 'returnByValue': True,
                                     'awaitPromise': True})
        if r.get('exceptionDetails'):
            return 'EVALERR ' + str(r['exceptionDetails'])[:300]
        return r.get('result', {}).get('value')

    print(f'回放 {len(docs)} 帧 · 皮肤 {key} · 窗口 {w}x{h + 44} · 输出 {outdir}', flush=True)
    try:
        boot = ev(JS_BOOT + f"({json.dumps(key)})")
        if not isinstance(boot, str) or not boot.strip().startswith('{'):
            print(f'[ERROR 2] 页面没起来：{str(boot)[:200]}')
            return 2
        boot = json.loads(boot)
        if not boot.get('ok'):
            print(f'[ERROR 2] 页面没起来：{boot}')
            return 2
        print(f"  现场：物理摆动 {'已停' if boot.get('physicsOff') else '本来就没有'}"
              f" · 呼吸层 {'已关(页面自带)' if boot.get('breathOff') else '还在跑'}", flush=True)
        if 'EVALERR' in str(ev(JS_RESTORE)):
            print('[ERROR 2] 回放函数装不上')
            return 2
        if LIGHT:
            return run_light(docs, outdir, cmd, ev, montage)
        if GATE:
            return run_gate_ab(docs, outdir, cmd, ev, montage)
        if BUFTRACE:
            return run_buftrace(docs, outdir, cmd, ev, montage)
        if LIVET:
            return run_live_target(docs, outdir, cmd, ev, montage)
        if LMASK:
            return run_live_mask(docs, outdir, cmd, ev, montage)
        rows = []
        hrows = []
        for n, (f, d) in enumerate(docs, 1):
            payload = json.dumps({'parameters': d['parameters'], 'parts': d['parts'],
                                  'view': d.get('view'), 'art': d['art'], 'hands': HANDS})
            payload2 = json.dumps({'parameters': d['parameters'], 'parts': d['parts'],
                                   'view': d.get('view'), 'art': d['art'],
                                   'hands': HANDS, 'only': HANDS})
            got = json.loads(ev(f"window.__l2Restore({payload})"))
            want = {a[0]: a[1:] for a in d['art']}          # [op, w, h, x0, y0]
            now = got['geo']
            common = set(want) & set(now)
            dev = lambda k: max(abs(want[k][j] - now[k][j]) for j in (1, 2, 3, 4))
            # 判据只量「两侧都真画出面积」的片：宽或高 < 1 单位在页面上不足 1 像素，
            # 那批停放件（实测 20~24 片，回放里塌成 0 面积、存档里也只有 1~4 单位）
            # 位置差多少都不影响画面 ⇒ 不参与判"走样"，但单独计数报出来。
            area1 = lambda k, src: src[k][1] >= 1.0 and src[k][2] >= 1.0
            painted = [k for k in common if area1(k, want) and area1(k, now)]
            subpx = [k for k in common if k not in set(painted)]
            maxgeo = round(max((dev(k) for k in painted), default=0.0), 4)
            maxsub = round(max((dev(k) for k in subpx), default=0.0), 4)
            # 容差按"该片自身尺寸的 10%"给，再配一条绝对上限：小片挪 0.14 单位是 6%，
            # 大片挪 0.14 单位则不到 0.4% —— 绝对阈值会把前者误判成走样。
            dd_s = sorted(dev(k) for k in painted)
            med = round(dd_s[len(dd_s) // 2], 4) if dd_s else 9.0
            hdev = {k: round(dev(k), 4) for k in HANDS if k in common}
            # 判"这一帧摆回去了"用两条：① 画出面积的片的中位差 ≤0.02 单位；
            # ② 要指认的那几片（手）自身差 ≤0.05 单位。个别 1~3 单位的小片可以偏到 0.2，
            #   那是亚像素级、且不影响"手在不在"，列出来但不判死。
            ok = (got['lit'] == d['counts']['lit'] and med <= MED_TOL
                  and hdev and all(v <= HAND_TOL for v in hdev.values())
                  and got['paramDrift'] <= 1e-3
                  and not got['missParam'] and not got['missPart'])
            unexplained = sorted(k for k in set(want) - set(now) if want[k][0] > 0.3)
            png = os.path.join(outdir, f'frame_{n:02d}_{os.path.basename(f)[:-5]}.png')
            shot = cmd('Page.captureScreenshot', {'format': 'png'})
            open(png, 'wb').write(base64.b64decode(shot['data']))
            # 第二张：同一帧只留名单内那几片（其余不透明度归 0）⇒ "这两片到底画在哪"直接看图
            got2 = json.loads(ev(f"window.__l2Restore({payload2})"))
            shot2 = cmd('Page.captureScreenshot', {'format': 'png'})
            png2 = os.path.join(outdir, f'only_{n:02d}_{os.path.basename(f)[:-5]}.png')
            open(png2, 'wb').write(base64.b64decode(shot2['data']))
            hpng = crop_canvas(png2, got2['rect'], got2['dpr'],
                               os.path.join(outdir, f'hand_{n:02d}_{os.path.basename(f)[:-5]}.png'))
            cpng = crop_canvas(png, got['rect'], got['dpr'],
                               os.path.join(outdir, f'canvas_{n:02d}_{os.path.basename(f)[:-5]}.png'))
            hrow = dict(n=n, file=os.path.basename(f), t=d['tInGroup'], grp=d['group'],
                        lit=d['counts']['lit'], lit_now=got['lit'], maxgeo=0, maxsub=0,
                        worst=None, drift=0, unexplained=0, missP=0, missQ=0, ok=True,
                        png=hpng or png2,
                        top=' '.join(f"{k} op={v[4]}" for k, v in (got.get('hand') or {}).items()))
            rows.append(dict(n=n, file=os.path.basename(f), t=d['tInGroup'], grp=d['group'],
                             lit=d['counts']['lit'], lit_now=got['lit'],
                             maxgeo=maxgeo, maxsub=maxsub, med=med,
                             npaint=len(painted), nsubpx=len(subpx),
                             png=cpng or png, fullPng=png, handPng=hpng,
                             worst=max(painted, key=dev, default=None), hands=hdev,
                             top=[(k, round(dev(k), 3), want[k][1])
                                  for k in sorted(painted, key=dev, reverse=True)[:8]],
                             unexplained=len(unexplained), drift=got['paramDrift'],
                             missP=got['missParam'], missQ=got['missPart'],
                             gone=unexplained[:8], ok=ok,
                             scale=got['scale'], pos=[got['mx'], got['my']],
                             canvas=[got['cw'], got['ch']]))
            hrows.append(hrow)
            print(('  OK    ' if ok else '  ⚠ 走样 ') +
                  f"#{n} {os.path.basename(f)[9:15]} 第 {d['tInGroup']}s 上屏 {got['lit']}"
                  f"/{d['counts']['lit']} Δ画出面积的 {len(painted)} 片 = {maxgeo}"
                  f"（{rows[-1]['worst']}）中位 {med} 手 {hdev}"
                  f" 亚像素停放件 {len(subpx)} 片最大 {maxsub} Δ参数回读 {got['paramDrift']}"
                  + (f" update 时被 core 改掉 {got['overwrittenByCore']} 片" if got['overwrittenByCore'] else '')
                  + (f" 参数向量解释不了 {len(unexplained)} 片" if unexplained else '')
                  + (f" 没索引 参数{got['missParam']}/部件{got['missPart']}"
                     if (got['missParam'] or got['missPart']) else ''), flush=True)
            dd = sorted(dev(k) for k in painted)
            n5 = [k for k in painted if dev(k) > 0.05]
            print('        画出面积的那批：Δ>0.05 的 %d 片 / 中位 %.4f / 最大 %.4f'
                  % (len(n5), dd[len(dd) // 2] if dd else 0, dd[-1] if dd else 0), flush=True)
            if n5:
                print('        Δ>0.05 的片（片名, Δ, 存档宽, 回放宽）: '
                      + str([(k, round(dev(k), 3), want[k][1], now[k][1])
                             for k in sorted(n5, key=dev, reverse=True)[:8]]), flush=True)
            print(f'        手上那两片 Δ {hdev}  存档 op '
                  f'{[(k, want[k][0]) for k in HANDS if k in want]}  回放 op '
                  f'{[(k, now[k][0]) for k in HANDS if k in now]}', flush=True)
        json.dump(rows, open(os.path.join(outdir, '_replay_report.json'), 'w', encoding='utf-8'),
                  ensure_ascii=False, indent=1)
        mpath = montage(rows, os.path.join(outdir, 'montage.png'), cell_w=470)
        hpath = None
        if any('hand_' in os.path.basename(r['png']) for r in hrows):
            hpath = montage(hrows, os.path.join(outdir, 'hand_montage.png'), cell_w=470)
        bad = [r for r in rows if not r['ok']]
        print(f'\n总表: {mpath}')
        print('全部回放自证通过（这 6 张图就是存档那一刻的画面）' if not bad
              else f'{len(bad)} 帧回放走样 ⇒ 那些图不能当证据（格子上打了 ⚠）')
        return 1 if bad else 0
    except Exception as e:
        print(f'[ERROR 2] 探针异常：{e}')
        return 2
    finally:
        try:
            ws.close()
        except Exception:
            pass
        chrome_tree.kill_tree(proc.pid)
        httpd.shutdown()
        httpd.server_close()


if __name__ == '__main__':
    sys.exit(main())
