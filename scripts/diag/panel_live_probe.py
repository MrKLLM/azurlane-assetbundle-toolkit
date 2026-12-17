# -*- coding: utf-8 -*-
"""panel_live_probe.py — 控制台 2026-12-17 首屏验收（实时更新为唯一写入入口）。

背景：旧五步流水线（update_pipeline）被安全总闸挡住（SAFE_SCOPE_BLOCKED），
控制台首屏改为：自动弹出「实时更新」窗口；关掉后落回 #liveLanding 入口。
本探针只判改版自己声称的东西（DOM / computed style / 事件结果）：

  A. 旧流水线退场：body 带 oldflow-off；#mainNow / #stepsbar 不可见；
     被总闸挡住的 #bNew / #bBgLabel / #bClean / #bScan 不可见；
  B. 实时更新在场：打开页面自动弹出 #liveBox（open=true、标题「实时更新」），
     #liveCheck / #liveSerial 可见；
  C. 关闭后： #liveLanding 可见、文案含「实时更新」；点 #liveOpen 能再次打开弹窗；
     #bLive 在顶栏可见；
  D. 全程无 JS 异常。

用法: py -3 scripts/diag/panel_live_probe.py --port 8790 [--cdp 8891] [--win 1600,1000]
退出码: 0 全绿；1 有判红（逐条打印）。
"""
import argparse
import base64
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
        time.sleep(0.8)                     # 等自动弹窗的 150ms 定时器与首帧
        pp.chk('body 带 oldflow-off 类（旧流水线退场）',
               bool(pg.ev("document.body.classList.contains('oldflow-off')")))
        pp.chk('旧主屏 #mainNow 不可见', vis(pg, '#mainNow') is False, str(vis(pg, '#mainNow')))
        pp.chk('旧步骤栏 #stepsbar 不可见', vis(pg, '#stepsbar') is False, str(vis(pg, '#stepsbar')))
        for sel, name in (('#bNew', '新一轮'), ('#bBgLabel', '背景标注'),
                          ('#bClean', '盘面管理'), ('#bScan', '重建清单')):
            pp.chk(f'被总闸挡住的「{name}」入口不可见', vis(pg, sel) is False, str(vis(pg, sel)))
        pp.chk('顶栏「实时更新」#bLive 可见', vis(pg, '#bLive') is True, str(vis(pg, '#bLive')))
        pp.chk('打开页面自动弹出 #liveBox',
               bool(pg.ev("document.getElementById('liveBox').open")),
               str(pg.ev("document.getElementById('liveBox').open")))
        pp.chk('弹窗标题是「实时更新」',
               (pg.ev("document.getElementById('liveTitle').textContent") or '').strip() == '实时更新',
               str(pg.ev("document.getElementById('liveTitle').textContent")))
        pp.chk('弹窗里「检查更新」主按钮可见', vis(pg, '#liveCheck') is True, str(vis(pg, '#liveCheck')))
        pp.chk('弹窗里「模拟器地址」输入可见', vis(pg, '#liveSerial') is True, str(vis(pg, '#liveSerial')))
        pg.shot('live_open.png')
        pg.ev("document.getElementById('liveClose').click()")
        time.sleep(0.3)
        pp.chk('点关闭后弹窗收起', not bool(pg.ev("document.getElementById('liveBox').open")))
        pp.chk('关闭后显示 #liveLanding 首屏', vis(pg, '#liveLanding') is True, str(vis(pg, '#liveLanding')))
        landing = pg.ev("document.getElementById('liveLanding').textContent") or ''
        pp.chk('首屏文案指向「实时更新」与旧流水线停用',
               '实时更新' in landing and '停用' in landing, landing[:140])
        pp.chk('首屏主按钮「打开实时更新」可见', vis(pg, '#liveOpen') is True, str(vis(pg, '#liveOpen')))
        pg.shot('live_landing.png')
        pg.ev("document.getElementById('liveOpen').click()")
        time.sleep(0.3)
        pp.chk('点「打开实时更新」能重新打开弹窗',
               bool(pg.ev("document.getElementById('liveBox').open")))
        pp.chk('全程无 JS 异常', not pg.exc, '; '.join(str(x) for x in pg.exc[:3]))
    finally:
        pg.close()
    print('\n截图: ' + os.path.relpath(OUT, pp.ROOT))
    if pp.FAILS:
        print(f'\n[FAIL] {len(pp.FAILS)} 条首屏判据判红：')
        for x in pp.FAILS:
            print('  - ' + x)
        return 1
    print('\n[PASS] 控制台实时更新首屏判据全绿')
    return 0


if __name__ == '__main__':
    sys.exit(main())
