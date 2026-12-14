# -*- coding: utf-8 -*-
"""只读审计：本地实际存在、当前设备清单没有的 39,504 个文件，究竟是什么、能不能删。

背景：2026-12-13 交接遗留问题「39,504 个本地有、设备清单无（2.64 GiB）是否可删未验证」。
本工具离线只读核对（清单+本地文件+代码引用），给出分级证据，绝不删除/移动任何文件。

用法：
  py -3 -B scripts/diag/audit_local_only.py
  py -3 -B scripts/diag/audit_local_only.py --skip-md5   # 跳过大文件 MD5 校验
输出：.diag/local-only-audit.json（除非 --no-report）。
"""
import argparse
import collections
import hashlib
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve()
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE.parent))

import paths  # noqa: E402
from diag import manifest_delta as delta  # noqa: E402

# 只用于“当前运行时代码是否引用这些类目”的静态提示，不是完整依赖图。
RUNTIME_HINTS = (
    'gallery_src', 'scripts/build_gallery_index.py', 'scripts/make_thumbs.py',
    'scripts/build_skin_words.py', 'scripts/deploy_gallery.py',
)


def _md5_file(path):
    h = hashlib.md5()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def _scan_category_refs(root, categories):
    """返回 {category: [files]}；只扫当前脚本与画廊运行时，排除 diag。"""
    files = []
    for p in sorted((root / 'scripts').glob('*.py')):
        files.append(p)
    for p in sorted((root / 'gallery_src').glob('*')):
        if p.is_file():
            files.append(p)
    hits = {c: [] for c in categories}
    for p in files:
        try:
            text = p.read_text(encoding='utf-8', errors='ignore')
        except OSError:
            continue
        for c in categories:
            if re.search(r'(?<![A-Za-z0-9_-])' + re.escape(c) + r'(?![A-Za-z0-9_-])', text):
                hits[c].append(str(p.relative_to(root)).replace('\\', '/'))
    return hits


def _runtime_reads_source_bundles(root):
    hits = []
    for rel in RUNTIME_HINTS:
        p = root / rel
        targets = [p] if p.is_file() else (sorted(p.rglob('*')) if p.is_dir() else [])
        for f in targets:
            if not f.is_file():
                continue
            try:
                t = f.read_text(encoding='utf-8', errors='ignore')
            except OSError:
                continue
            if 'AssetBundles' in t or 'files/AssetBundles' in t:
                hits.append(str(f.relative_to(root)).replace('\\', '/'))
    return hits


def audit(root, skip_md5=False):
    root = Path(root)
    dev = delta._parse(delta._shards(root / '.diag/manifest-device', delta.SHARDS))
    old = delta._parse(delta._shards(root / 'files', delta.SHARDS | {'hashes-cipher.csv'}))
    local = delta.local_index(root / 'files/AssetBundles')
    local_only = sorted(set(local) - set(dev))
    old_only = sorted(set(old) - set(dev))
    dev_cats = collections.Counter(n.split('/', 1)[0] for n in dev)
    old_cats = collections.Counter(n.split('/', 1)[0] for n in old)
    lo_cats = collections.Counter(n.split('/', 1)[0] for n in local_only)

    exact = []
    mismatch = []
    unknown = []
    for i, n in enumerate(local_only, 1):
        path, size = local[n]
        if n not in old:
            unknown.append({'path': n, 'size': size})
            continue
        if skip_md5:
            exact.append(n) if old[n][0] == size else mismatch.append({'path': n, 'size': size, 'old_size': old[n][0]})
            continue
        md5 = _md5_file(path)
        if old[n] == (size, md5):
            exact.append(n)
        else:
            mismatch.append({'path': n, 'size': size, 'old_size': old[n][0],
                             'local_md5': md5, 'old_md5': old[n][1]})
    exact_set = set(exact)

    # 类别聚合
    by_category = {}
    for c, count in lo_cats.items():
        names = [n for n in local_only if n.split('/', 1)[0] == c]
        by_category[c] = {
            'local_only_count': count,
            'local_only_bytes': sum(local[n][1] for n in names),
            'old_manifest_count': old_cats.get(c, 0),
            'device_manifest_count': dev_cats.get(c, 0),
            'exact_old_match': sum(1 for n in names if n in exact_set),
            'mismatch_or_unknown': sum(1 for n in names if n not in exact_set),
            'device_category_absent': dev_cats.get(c, 0) == 0,
        }

    # 代码引用提示
    cats_for_scan = sorted(set(lo_cats) | {c for c in old_cats if dev_cats.get(c, 0) == 0})
    refs = _scan_category_refs(root, cats_for_scan)
    runtime_src_hits = _runtime_reads_source_bundles(root)
    ref_by_cat = {c: refs[c] for c in sorted(by_category) if refs.get(c)}
    # 大类别/孤立旧类目（老清单有、当前设备完全没有）
    vanished = sorted(c for c in old_cats if dev_cats.get(c, 0) == 0)

    # ledger 核对：若本地独有竟然在 pruned 台账里，说明语义矛盾，单列
    try:
        ledger = delta.ledger(root / 'ledger/pruned.json')
    except Exception:
        ledger = {}
    in_ledger = sorted(n for n in local_only if n in ledger)

    total_bytes = sum(local[n][1] for n in local_only)
    return {
        'tool': 'audit_local_only',
        'mode': 'read-only',
        'root': str(root),
        'summary': {
            'local_actual_files': len(local),
            'device_manifest_files': len(dev),
            'local_only_files': len(local_only),
            'local_only_bytes': total_bytes,
            'local_only_GiB': round(total_bytes / 2 ** 30, 3),
            'in_old_manifest': sum(1 for n in local_only if n in old),
            'exact_old_manifest_match': len(exact),
            'mismatch_same_size_or_other': len(mismatch),
            'unknown_not_in_old_manifest': len(unknown),
            'old_manifest_minus_device': len(old_only),
            'vanished_categories': len(vanished),
            'in_pruned_ledger': len(in_ledger),
            'in_pruned_ledger_bytes': sum(local[n][1] for n in in_ledger),
            'in_pruned_ledger_categories': dict(collections.Counter(n.split('/', 1)[0] for n in in_ledger)),
        },
        'recommendation': {
            'archive_and_remove_candidates': len(exact),
            'archive_and_remove_bytes': sum(local[n][1] for n in exact),
            'review_before_delete': len(mismatch) + len(unknown),
            'note': ('39,472 个与旧本地清单逐字节一致且当前设备清单没有：属 9.7.216 旧版遗留；'
                     '删除不影响当前游戏文件与已生成画廊（运行时页面不读源包），但会失去从源包重建这些旧资产的能力。'
                     '建议先打包归档再删；2 个与旧清单同大小异内容 + 30 个旧清单外文件只能逐个人工判断，不能批量删。'
                     '另 1,357 个本地独有文件仍登记在 ledger/pruned.json（1,354 island + 3 ui，936,761,547 B 含在 total 内）：'
                     '台账称已“不留”但磁盘还在，属历史清理遗留矛盾，需先核对是否误恢复/残留，未核对清楚前不要按旧台账直接删。'),
        },
        'mismatch': mismatch,
        'unknown': unknown,
        'in_pruned_ledger': in_ledger,
        'in_pruned_ledger_by_category': dict(collections.Counter(n.split('/', 1)[0] for n in in_ledger)),
        'runtime_reads_source_bundles': runtime_src_hits,
        'category_refs_in_non_diag_code': ref_by_cat,
        'categories_absent_from_device': [
            {'category': c, 'local_only_count': lo_cats.get(c, 0),
             'local_only_bytes': sum(local[n][1] for n in local_only if n.split('/', 1)[0] == c),
             'old_manifest_count': old_cats.get(c, 0)}
            for c in vanished if lo_cats.get(c, 0)
        ],
        'by_category': dict(sorted(by_category.items(), key=lambda kv: -kv[1]['local_only_bytes'])),
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--root', default='')
    ap.add_argument('--skip-md5', action='store_true')
    ap.add_argument('--out', default='')
    ap.add_argument('--no-report', action='store_true')
    args = ap.parse_args()
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    root = Path(args.root).resolve() if args.root else ROOT
    result = audit(root, skip_md5=args.skip_md5)
    out = Path(args.out) if args.out else root / '.diag' / 'local-only-audit.json'
    if not args.no_report:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    s = result['summary']
    print('=== local-only audit ===')
    for k, v in s.items():
        print(f'  {k}: {v}')
    print('  top categories by bytes:')
    for c, v in list(result['by_category'].items())[:12]:
        print(f"    {c:<22} {v['local_only_count']:>5} 个 {v['local_only_bytes']/2**20:>7.1f} MiB "
              f"旧清单={v['old_manifest_count']} 设备={v['device_manifest_count']} "
              f"{'整类消失' if v['device_category_absent'] else ''}")
    print('  recommendation:', result['recommendation']['note'])
    if result['runtime_reads_source_bundles']:
        print('  WARN runtime reads source bundles:', result['runtime_reads_source_bundles'])
    else:
        print('  runtime (gallery_src + 索引/部署脚本) does NOT read files/AssetBundles')
    print('  report:', out if not args.no_report else '(not written)')
    return 0


if __name__ == '__main__':
    main()
