# -*- coding: utf-8 -*-
"""已提交更新批次的画廊总览页（只读派生索引）。

由真实发布/回滚后刷新，也供控制台 /live-gallery/ 直接渲染；
不参与事务、不改正式资产，链接指向 Output/gallery_v2/asset_updates/<id>/。
"""
import html
import os
import tempfile
from pathlib import Path

import mumu_publish


def render(batches):
    rows = []
    for b in batches:
        label = (f"{b['new']} 新增" if b['new'] else '') + ((' / ' if b['new'] else '') + f"{b['replaced']} 替换" if b['replaced'] else '')
        rows.append(
            '<tr>'
            f'<td><code>{html.escape(b["at"])}</code></td>'
            f'<td><code>{html.escape(b["id"][:12])}</code></td>'
            f'<td>{b["count"]} 个源包（{html.escape(label)}）</td>'
            f'<td>{b["gallery"]} 个画廊文件</td>'
            f'<td><a href="{html.escape(b["id"])}/index.html">打开增量画廊 ↗</a> · '
            f'<a href="{html.escape(b["id"])}/report.json">报告</a></td>'
            '</tr>'
        )
    body = (
        '<table><thead><tr><th>时间</th><th>批次</th><th>内容</th><th>画廊</th><th>入口</th></tr></thead>'
        '<tbody>' + ''.join(rows) + '</tbody></table>' if rows else
        '<p class="empty">还没有已提交的更新批次。回到控制台完成一次「检查 → 挑选 → 核验 → 确认」后会出现在这里。</p>'
    )
    return (
        '<!doctype html><html lang="zh-CN"><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<title>资产更新画廊</title><style>'
        'body{margin:0;background:#f4f1ea;color:#17212b;font:15px/1.75 "Microsoft YaHei",system-ui,sans-serif}'
        'main{max-width:980px;margin:0 auto;padding:42px 22px}h1{font-size:26px;margin:0 0 6px}'
        '.sub{color:#5b6772;font-size:13px;margin:0 0 24px}a{color:#a4402f;font-weight:600}'
        'table{width:100%;border-collapse:collapse;background:#fff;border:1px solid #ddd7cc}'
        'th,td{text-align:left;padding:10px 12px;border-bottom:1px solid #ebe6dc;vertical-align:top}'
        'th{font-size:12px;color:#5b6772;background:#faf8f3}code{font:12px Consolas,monospace}'
        '.empty{padding:22px;background:#fff;border:1px solid #ddd7cc;border-radius:8px}'
        '.back{display:inline-block;margin-top:20px}'
        '</style><main><h1>资产更新画廊</h1>'
        '<p class="sub">只列出通过批次确认并已落盘的真实增量批次（新增或替换源包）。'
        '完整角色合成与主画廊重建不在本页范围内；本页也不代表历史批次已全部复核。</'
        '</p>' + body + '<a class="back" href="../index.html">← 返回主画廊</a></main></html>'
    )


def refresh(root):
    """把总览页写到运行目录；返回 (path, batch_count)。只写一个派生 HTML。"""
    root = Path(root).resolve()
    batches = mumu_publish.batches(root)
    target = root / 'Output/gallery_v2/asset_updates/index.html'
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=target.parent, suffix='.tmp')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8', newline='\n') as f:
            f.write(render(batches))
        os.replace(tmp, target)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    return target, len(batches)


if __name__ == '__main__':
    path, n = refresh(Path(__file__).resolve().parents[1])
    print(f'已刷新批次总览：{n} 个批次 → {path}')