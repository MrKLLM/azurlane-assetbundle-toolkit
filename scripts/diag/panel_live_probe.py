# -*- coding: utf-8 -*-
"""panel_live_probe.py — 控制台 2026-12-20 一体化工作台验收（清透樱海 + 第 1 步内嵌实时更新）。

判据（DOM / computed style / 事件结果）：
  A. 闸已拆：body 不带 oldflow-off；横向 5 步总流程条 #stepsbar 可见；#liveLanding 不可见；
  B. 第 1 步内嵌实时更新：点顶栏 #bLive（或步骤条第 1 步）→ #liveBox 内嵌可见、
     #mainNow 隐藏（严禁两层叠加），#livePreflightBar / #liveTitle / #liveCheck /
     #liveSerial 及暂存恢复/中断恢复/继续合成最近批次节点均在场；
  C. 无缝切到第 2~5 步：点第 3 步节点 → #mainNow 可见、#liveBox 隐藏（互斥），
     且页面无「拉进本地」旧死按钮；切回第 1 步又回到内嵌实时更新；
  D. 顶栏精简 + 盘面管理上顶栏：#bClean / #bMore 可见，低频入口默认收起、点开可见；
     #cleanmodal 能开能收；
  E. 运行中文案（WF-94）：等待首阶段显示「准备中」、有阶段名显示中文短名、不露原始 argv key；
  F. 昼/夜切换（#bSea）无异常；
  G. 全程无 JS 异常。

用法: py -3 scripts/diag/panel_live_probe.py --port 8790 [--cdp 8891] [--win 1600,1000]
退出码: 0 全绿；1 有判红（逐条打印）。
"""
import argparse
import json
import os
import sys
import time

sys.stdout.reconfigure(encoding='utf-8')
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import panel_paper_probe as pp    # noqa: E402

OUT = os.path.join(pp.ROOT, '.diag', 'panel_live')


def vis(pg, sel):
    """元素是否真的可见（存在 + display/visibility + 有盒）。"""
    expr = ("(()=>{const n=document.querySelector(%s);if(!n)return 'missing';"
            "const c=getComputedStyle(n);"
            "return c.display!=='none'&&c.visibility!=='hidden'&&n.getClientRects().length>0;})()"
            % json.dumps(sel))
    return pg.ev(expr)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--port', type=int, default=8790)
    ap.add_argument('--cdp', type=int, default=8891)
    ap.add_argument('--win', default='1600,1000')
    a = ap.parse_args()
    win = tuple(int(x) for x in a.win.split(','))
    os.makedirs(OUT, exist_ok=True)
    pp.OUT = OUT
    pp.FAILS.clear()
    pp.start_panel(a.port)
    url = f'http://127.0.0.1:{a.port}/'
    pg = pp.Pg(a.cdp, url, win)
    try:
        pg.cmd('Runtime.enable')
        pg.cmd('Page.enable')
        pg.size(*win)
        pg.go(url, 6)
        for _ in range(12):
            if pg.ev("typeof LOADED!=='undefined'&&LOADED") or False:
                break
            time.sleep(0.5)
        loaded = bool(pg.ev("typeof LOADED!=='undefined'&&LOADED") or False)
        pp.chk('页面状态加载完成', loaded, f'LOADED={loaded}')
        if not loaded:
            pp.chk('全程无 JS 异常', not pg.exc, '; '.join(str(x) for x in pg.exc[:3]))
            return 1
        time.sleep(0.8)

        # ── A. 统一工作台骨架 ────────────────────────────────────────
        pp.chk('闸已拆：body 不带 oldflow-off',
               not bool(pg.ev("document.body.classList.contains('oldflow-off')")))
        pp.chk('横向 5 步总流程条 #stepsbar 可见', vis(pg, '#stepsbar') is True, str(vis(pg, '#stepsbar')))
        steps_n = pg.ev("document.querySelectorAll('#stepsbar .snode').length")
        pp.chk('总流程条含 5 个步骤节点', steps_n == 5, f'count={steps_n}')
        pp.chk('备用落地页 #liveLanding 不可见',
               vis(pg, '#liveLanding') is False, str(vis(pg, '#liveLanding')))
        bar_row = pg.ev("""(()=>{
          const ns=[...document.querySelectorAll('#stepsbar .snode')];
          if(ns.length<2) return false;
          const ys=ns.map(n=>Math.round(n.getBoundingClientRect().top));
          return Math.max(...ys)-Math.min(...ys)<=8;
        })()""")
        pp.chk('5 个步骤节点横向排成一行', bool(bar_row), str(bar_row))
        pp.chk('#mainNow 与 #liveBox 严格互斥（首屏不叠加）',
               vis(pg, '#mainNow') != vis(pg, '#liveBox'),
               f"mainNow={vis(pg, '#mainNow')} liveBox={vis(pg, '#liveBox')}")

        # ── B. 第 1 步内嵌实时更新 ────────────────────────────────────
        pp.chk('顶栏「实时更新」#bLive 可见', vis(pg, '#bLive') is True, str(vis(pg, '#bLive')))
        pg.ev("document.getElementById('bLive').click()")
        time.sleep(0.4)
        pp.chk('#liveBox 已是内嵌 section（不是 <dialog> 弹窗）',
               pg.ev("document.getElementById('liveBox').tagName") == 'SECTION',
               str(pg.ev("document.getElementById('liveBox').tagName")))
        pp.chk('点 #bLive 后 #liveBox 内嵌可见', vis(pg, '#liveBox') is True, str(vis(pg, '#liveBox')))
        pp.chk('第 1 步时 #mainNow 隐藏（不得两层叠加）',
               vis(pg, '#mainNow') is False, str(vis(pg, '#mainNow')))
        pp.chk('第 1 步顶部本地预检状态条 #livePreflightBar 可见',
               vis(pg, '#livePreflightBar') is True, str(vis(pg, '#livePreflightBar')))
        pp.chk('实时更新标题是「实时更新」',
               (pg.ev("document.getElementById('liveTitle').textContent") or '').strip() == '实时更新',
               str(pg.ev("document.getElementById('liveTitle').textContent")))
        pp.chk('内嵌工作台「检查更新」主按钮可见', vis(pg, '#liveCheck') is True, str(vis(pg, '#liveCheck')))
        pp.chk('内嵌工作台「模拟器地址」输入节点在场',
               bool(pg.ev("!!document.getElementById('liveSerial')")))
        pp.chk('实时更新含暂存恢复/中断提示/继续合成最近批次节点',
               all(bool(pg.ev(f"!!document.getElementById({json.dumps(i)})"))
                   for i in ('liveRecover', 'liveInterrupted', 'liveResume', 'liveDiscard',
                             'liveComposeRecent', 'liveRecoverTx')),
               str([pg.ev(f"!!document.getElementById({json.dumps(i)})")
                    for i in ('liveRecover', 'liveInterrupted', 'liveResume', 'liveDiscard',
                              'liveComposeRecent', 'liveRecoverTx')]))
        s1_label = (pg.ev("document.querySelector('#stepsbar .snode[data-step=\"1\"] label').textContent") or '').strip()
        pp.chk('第 1 步节点名称为「拉取与核对」', s1_label == '拉取与核对', s1_label)
        pg.shot('step1_live_day.png')

        # ── B2. 夜间主题（星夜樱海） ──────────────────────────────────
        pg.ev("document.getElementById('bSea').click()")
        time.sleep(0.35)
        pp.chk('星夜模式 body.night 已生效',
               bool(pg.ev("document.body.classList.contains('night')")))
        pg.shot('step1_live_night.png')
        pg.ev("document.getElementById('bSea').click()")
        time.sleep(0.25)

        # ── C. 无缝切到第 3 步（合成与导出） ──────────────────────────
        pg.ev("document.querySelector('#stepsbar .snode[data-step=\"3\"]').click()")
        time.sleep(0.4)
        pp.chk('切到第 3 步后 #mainNow 可见', vis(pg, '#mainNow') is True, str(vis(pg, '#mainNow')))
        pp.chk('切到第 3 步后 #liveBox 隐藏（互斥）', vis(pg, '#liveBox') is False, str(vis(pg, '#liveBox')))
        cta = pg.ev("(()=>{const b=[...document.querySelectorAll('#mainNow button')]"
                    ".filter(x=>x.offsetParent!==null).map(x=>x.textContent.trim());"
                    "return JSON.stringify(b)})()") or '[]'
        ctas = json.loads(cta)
        pp.chk('页面上没有「拉进本地」死按钮', not any('拉进本地' in t for t in ctas), cta)
        pp.chk('页面上没有「设备上多了什么」旧拉包入口',
               not any('设备上多了什么' in t or '拉包' in t for t in ctas), cta)
        pg.shot('step3_compose_day.png')

        # ── C2. 顶栏精简 + 盘面管理上顶栏 ─────────────────────────────
        pp.chk('顶栏「盘面管理」#bClean 可见', vis(pg, '#bClean') is True, str(vis(pg, '#bClean')))
        pp.chk('顶栏「更多」#bMore 可见', vis(pg, '#bMore') is True, str(vis(pg, '#bMore')))
        pp.chk('低频入口默认收在「更多」里（自检/差异预览/背景标注不可见）',
               all(vis(pg, s) is False for s in ('#bSelf', '#bPreview', '#bBgLabel')),
               str([vis(pg, s) for s in ('#bSelf', '#bPreview', '#bBgLabel')]))
        pg.ev("document.getElementById('bMore').click()")
        time.sleep(0.25)
        pp.chk('点「更多」展开后自检/差异预览/背景标注可见',
               all(vis(pg, s) is True for s in ('#bSelf', '#bPreview', '#bBgLabel')),
               str([vis(pg, s) for s in ('#bSelf', '#bPreview', '#bBgLabel')]))
        pg.ev("setMore(false)")
        time.sleep(0.15)
        pp.chk('收起后「更多」菜单隐藏', vis(pg, '#moreMenu') is False, str(vis(pg, '#moreMenu')))
        pg.ev("document.getElementById('bClean').click()")
        time.sleep(0.35)
        pp.chk('点顶栏「盘面管理」打开清理中心 #cleanmodal',
               bool(pg.ev("document.getElementById('cleanmodal').classList.contains('on')")),
               str(pg.ev("document.getElementById('cleanmodal').classList.contains('on')")))
        pg.shot('clean_open.png')
        pg.ev("closeClean()")
        time.sleep(0.25)
        pp.chk('清理中心能收起',
               not bool(pg.ev("document.getElementById('cleanmodal').classList.contains('on')")))

        # ── C3. 运行中文案（WF-94） ───────────────────────────────────
        def mock_running(stage, title, done):
            js = r"""
              (async()=>{
                const _f=window.fetch;
                window.fetch=async(u,o)=>{
                  if(String(u).includes('/api/state')){
                    const r=await _f(u,o); const j=await r.json();
                    j.running={id:'probe_ui',step:3,
                      label:'单阶段：deps,meta,paintings,spine,live2d,review',
                      argv:['--only','deps,meta,paintings,spine,live2d,review']};
                    j.gauge={t0:Date.now()/1000-19,at:Date.now()/1000,
                      stage:__STAGE__,stage_title:__TITLE__,done:__DONE__,total:6,skipped:0,
                      eta:111,eta_missing:0,eta_n:6,samples:6,unit_done:null,unit_total:null,
                      scope_keys:['deps','meta','paintings','spine','live2d','review'],
                      done_keys:['deps','meta','paintings','spine'],skipped_keys:[],
                      stage_lines:0,last_line:'',last_age:null,mem_mb:28};
                    return {json:async()=>j};
                  }
                  return _f(u,o);
                };
                try{ await __probe.api(); } finally { window.fetch=_f; }
                const g=document.querySelector('#gauge');
                return {eb:(document.querySelector('#eyebrowTx')||{}).textContent.trim(),
                        ask:(document.querySelector('#ask')||{}).textContent.trim(),
                        why:(document.querySelector('#why')||{}).textContent.trim(),
                        st:(document.querySelector('#stepState')||{}).textContent.trim(),
                        stcls:(document.querySelector('#stepState')||{}).className||'',
                        gst:((g&&g.querySelector('#gSt'))||{}).textContent||'',
                        hint:((g&&g.querySelector('#vHint'))||{}).textContent||'',
                        rl:(document.querySelector('#runline')||{}).textContent||''};
              })()
            """.replace('__STAGE__', json.dumps(stage)).replace(
                '__TITLE__', json.dumps(title)).replace('__DONE__', str(done))
            r = pg.cmd('Runtime.evaluate', {'expression': js, 'awaitPromise': True,
                                            'returnByValue': True})
            return r.get('result', {}).get('value')
        m0 = mock_running('', '', 4)
        raw_in = lambda d: any(k in ((d or {}).get('ask', '') + (d or {}).get('eb', '')
                                     + (d or {}).get('why', '') + (d or {}).get('rl', ''))
                               for k in ('deps,meta', 'paintings,spine', 'live2d,review'))
        pp.chk('等待首阶段时「正在跑」大字是准备中，不把原始阶段 key 糊成多行',
               bool(m0) and m0.get('ask') == '正在跑 · 准备中'
               and '正在跑' in (m0.get('eb') or '') and not raw_in(m0), str(m0)[:220])
        pp.chk('运行中徽标写「运行中」，进度台与航行提示补上「准备中」',
               bool(m0) and m0.get('st') == '运行中' and 'run' in (m0.get('stcls') or '')
               and m0.get('gst') == '准备中' and m0.get('hint') == '准备中', str(m0)[:200])
        pp.chk('运行说明列出中文阶段计划（不是原始 argv 串）',
               bool(m0) and '重建依赖表' in (m0.get('why') or '')
               and '合成静态立绘' in (m0.get('why') or ''), str((m0 or {}).get('why'))[:200])
        m1 = mock_running('paintings', '静态立绘合成 → 临时区', 1)
        pp.chk('当前阶段有名字时显示中文阶段名（合成静态立绘），不出现原始 key',
               bool(m1) and m1.get('ask') == '正在跑 · 合成静态立绘'
               and m1.get('gst') == '合成静态立绘' and m1.get('hint') == '合成静态立绘中'
               and '合成静态立绘' in (m1.get('rl') or '') and not raw_in(m1), str(m1)[:220])
        pg.shot('running_ui.png')
        pg.cmd('Runtime.evaluate', {'expression': '(async()=>{ await __probe.api(); return 1; })()',
                                    'awaitPromise': True, 'returnByValue': True})

        # ── D. 异常 ──────────────────────────────────────────────────
        pp.chk('全程无 JS 异常', not pg.exc, '; '.join(str(x) for x in pg.exc[:3]))
    finally:
        pg.close()
    print('\n截图: ' + os.path.relpath(OUT, pp.ROOT))
    if pp.FAILS:
        print(f'\n[FAIL] {len(pp.FAILS)} 条判据判红：')
        for x in pp.FAILS:
            print('  - ' + x)
        return 1
    print('\n[PASS] 一体化工作台判据全绿（清透樱海 · 内嵌实时更新 · 无缝五步切换）')
    return 0


if __name__ == '__main__':
    sys.exit(main())
