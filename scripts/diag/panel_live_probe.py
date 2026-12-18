# -*- coding: utf-8 -*-
"""panel_live_probe.py — 控制台 2026-12-17 首屏验收（闸已拆：旧五步与实时更新并存）。

背景：安全总闸已于 2026-12-17 拆除（SAFE_SCOPE_BLOCKED=false / SAFE_UPDATE_SCOPE_READY=True），
旧五步流水线恢复写入，首屏回到 #mainNow；「实时更新」仍在顶栏 #bLive。
本探针只判页面自己声称的东西（DOM / computed style / 事件结果）：

  A. 闸已拆：body 不带 oldflow-off；旧主屏 #mainNow 与步骤栏 #stepsbar 可见；
  B. **两层主屏不得同时可见**（#mainNow 与 #liveLanding 互斥）——
     这是拆闸当天真实出过的事故：.now 带 display:flex!important，
     压过 #liveLanding{display:none}，两层文字叠在一起；
  B2. **旧拉包死按钮已清除**：第 1 步主按钮指向「实时更新」，
     页面上不许再有「拉进本地」（旧 st_pull 签字后必然判红）；
  C. 实时更新在场：顶栏 #bLive 可见；点它能弹出 #liveBox（标题「实时更新」），
     #liveCheck / #liveSerial 可见；关闭后不再自动弹回；
  D. 全程无 JS 异常。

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
    pp.OUT = OUT                 # Pg 的截图/临时 profile 跟着走（Pg.shot 读的是 pp.OUT）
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
        time.sleep(0.8)                     # 等首帧与任何 150ms 定时器

        # ── A. 闸已拆 ────────────────────────────────────────────────
        pp.chk('闸已拆：body 不带 oldflow-off',
               not bool(pg.ev("document.body.classList.contains('oldflow-off')")))
        pp.chk('旧主屏 #mainNow 可见', vis(pg, '#mainNow') is True, str(vis(pg, '#mainNow')))
        pp.chk('旧步骤栏 #stepsbar 可见', vis(pg, '#stepsbar') is True, str(vis(pg, '#stepsbar')))

        # ── B. 两层主屏互斥（拆闸当天的事故回归线） ──────────────────
        pp.chk('实时更新落地页 #liveLanding 不可见（不得与 #mainNow 叠加）',
               vis(pg, '#liveLanding') is False, str(vis(pg, '#liveLanding')))
        pp.chk('#mainNow 与 #liveLanding 不同时可见',
               not (vis(pg, '#mainNow') is True and vis(pg, '#liveLanding') is True),
               f"mainNow={vis(pg, '#mainNow')} liveLanding={vis(pg, '#liveLanding')}")
        pp.chk('首屏不自动弹出 #liveBox',
               not bool(pg.ev("document.getElementById('liveBox').open")),
               str(pg.ev("document.getElementById('liveBox').open")))

        # ── B2. 旧拉包死按钮已清除（2026-12-17 用户实测） ──────────────
        # 第 1 步主按钮必须指向「实时更新」，且页面上不许再出现「拉进本地」
        # （旧 st_pull 签字后必然判红，是个点了必失败的死按钮）。
        cta = pg.ev("(()=>{const b=[...document.querySelectorAll('#mainNow button')]"
                    ".filter(x=>x.offsetParent!==null).map(x=>x.textContent.trim());"
                    "return JSON.stringify(b)})()") or '[]'
        ctas = json.loads(cta)
        pp.chk('第 1 步主按钮指向「实时更新」', any('实时更新' in t for t in ctas), cta)
        pp.chk('页面上没有「拉进本地」死按钮', not any('拉进本地' in t for t in ctas), cta)
        pp.chk('页面上没有「看设备上多了什么」等旧拉包入口',
               not any('设备上多了什么' in t or '拉包' in t for t in ctas), cta)
        # 同屏不许有多个同义预检按钮（2026-12-17 用户截图：卡点 1 个 + 主区 2 个）
        pre_n = sum(1 for t in ctas if '预检' in t or '先查一遍' in t)
        pp.chk('同屏只有一个预检入口（不许重复摆同义按钮）', pre_n <= 1, f'预检按钮 {pre_n} 个 :: {cta}')
        pp.chk('第 1 步名称已改为「确认输入在位」',
               '确认输入在位' in (pg.ev("document.getElementById('ask').textContent") or '')
               or '确认输入在位' in (pg.ev("document.getElementById('railCur').textContent") or '')
               or '确认输入在位' in (pg.ev("document.getElementById('stepsbar').textContent") or ''),
               str(pg.ev("document.getElementById('stepsbar').textContent") or '')[:160])
        pg.shot('main_now.png')

        # ── C. 实时更新在场 ──────────────────────────────────────────
        pp.chk('顶栏「实时更新」#bLive 可见', vis(pg, '#bLive') is True, str(vis(pg, '#bLive')))
        pg.ev("document.getElementById('bLive').click()")
        time.sleep(0.4)
        pp.chk('点顶栏入口能弹出 #liveBox',
               bool(pg.ev("document.getElementById('liveBox').open")),
               str(pg.ev("document.getElementById('liveBox').open")))
        pp.chk('弹窗标题是「实时更新」',
               (pg.ev("document.getElementById('liveTitle').textContent") or '').strip() == '实时更新',
               str(pg.ev("document.getElementById('liveTitle').textContent")))
        pp.chk('弹窗里「检查更新」主按钮可见', vis(pg, '#liveCheck') is True, str(vis(pg, '#liveCheck')))
        pp.chk('弹窗里「模拟器地址」输入可见', vis(pg, '#liveSerial') is True, str(vis(pg, '#liveSerial')))
        # 2026-12-18：中断恢复/旧备份管理入口必须在场（无残留时横幅隐藏但节点存在）
        pp.chk('实时更新含暂存恢复/中断提示/继续合成最近批次节点',
               all(bool(pg.ev(f"!!document.getElementById({json.dumps(i)})"))
                   for i in ('liveRecover', 'liveInterrupted', 'liveResume', 'liveDiscard',
                             'liveComposeRecent', 'liveRecoverTx')),
               str([pg.ev(f"!!document.getElementById({json.dumps(i)})")
                    for i in ('liveRecover', 'liveInterrupted', 'liveResume', 'liveDiscard',
                              'liveComposeRecent', 'liveRecoverTx')]))
        pg.shot('live_open.png')
        pg.ev("document.getElementById('liveClose').click()")
        time.sleep(0.4)
        pp.chk('点关闭后弹窗收起', not bool(pg.ev("document.getElementById('liveBox').open")))
        pp.chk('关闭后仍停在旧主屏（不落回落地页）',
               vis(pg, '#mainNow') is True and vis(pg, '#liveLanding') is False,
               f"mainNow={vis(pg, '#mainNow')} liveLanding={vis(pg, '#liveLanding')}")

        # ── C2. 顶栏精简 + 盘面管理上顶栏（2026-12-18） ──────────────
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

        # ── C3. 运行中文案（2026-12-18 用户截图：原始 deps,meta 串糊成三行大字）──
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
        print(f'\n[FAIL] {len(pp.FAILS)} 条首屏判据判红：')
        for x in pp.FAILS:
            print('  - ' + x)
        return 1
    print('\n[PASS] 控制台首屏判据全绿（闸已拆 · 两层主屏不叠加 · 实时更新可开）')
    return 0


if __name__ == '__main__':
    sys.exit(main())
