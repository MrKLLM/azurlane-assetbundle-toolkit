# -*- coding: utf-8 -*-
"""只读审计：大小不同（size_diff）包到底是 rebuild 假象还是内容真变了。

背景：2026-12-13 只抽了 4 个 size_diff 样本，无法估整体比例（§243 / WF-81）。
本工具分层抽样（类别 × 大小差档），从在线 MuMu 只读读取设备包，与本地包逐对象比较
语义内容，输出可复核 JSON。只读设备、只写 .diag/ 报告；不下载覆盖、不改正式目录。

判据（避免把“重建”与“真改”搞反）：
  - 先比对象类型清单与每个对象的名字（m_Name）；不同 ⇒ 结构/名称变了。
  - 可解码内容逐对象比：Texture2D 像素(RGBA)+尺寸、TextAsset 文本、Sprite 矩形+渲染图、
    Mesh 导出文本、其余类型读 typetree 后忽略 m_PathID/m_FileID/m_Offset 再比。
  - 以上全同且所有对象都被覆盖 ⇒ content-identical（rebuild 假象）；
    只有部分类型可比而无可比类型差异 ⇒ same-decoded-partial（不得冒充全同）；
    任一内容或结构不同 ⇒ different；读失败/哈希对不上 ⇒ error。

用法：
  py -3 -B scripts/diag/audit_size_diff_content.py --samples 64
  py -3 -B scripts/diag/audit_size_diff_content.py --samples 12 --seed 7 --no-report
"""
import argparse
import collections
import hashlib
import io
import json
import random
import re
import sys
import time
import warnings
from pathlib import Path

HERE = Path(__file__).resolve()
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE.parent))

import paths  # noqa: E402
from diag import manifest_delta as delta  # noqa: E402

PREVIOUS = [
    'clutter/readme', 'props/fengfanv4_day5', 'paintingface/yilishabai_2',
    'chapter/yidaliv2_ii_hard_s2_1',
]
BUCKETS = ('abs<=64', 'abs<=1k', 'abs<=64k', '>64k')
CONTENT_TYPES = {'Texture2D', 'TextAsset', 'Sprite', 'Mesh'}


def delta_bucket(value):
    a = abs(value)
    if a <= 64:
        return 'abs<=64'
    if a <= 1024:
        return 'abs<=1k'
    if a <= 65536:
        return 'abs<=64k'
    return '>64k'


def _category(path):
    return path.split('/', 1)[0]


def _major_categories(cats, minimum=20):
    return {c: n for c, n in cats.items() if n >= minimum}


def choose_samples(size_diff, local, dev, *, samples=64, seed=20261214, max_bytes=16 << 20, include_small=2, min_category=50):
    """按类别与差值档分层选样。返回 (chosen, frame_stats)。

    - 覆盖率：所有 count>=min_category 的类别必抽（+旧探针所在类别），小类随机抽 include_small 个。
    - 每类内部按 |大小差| 四档轮转覆盖；类别内不够则取 random。
    - 候选只取本地文件 <= max_bytes；超限数量在报告 frame 里明示。
    """
    rng = random.Random(seed)
    by_cat = collections.defaultdict(list)
    oversize = collections.Counter()
    for name in size_diff:
        if name not in local or name not in dev:
            continue
        if local[name][1] > max_bytes:
            oversize[_category(name)] += 1
            continue
        by_cat[_category(name)].append(name)
    cats = {c: len(v) for c, v in by_cat.items()}
    forced = [n for n in PREVIOUS if any(n in v for v in by_cat.values())]
    forced_in = collections.Counter(_category(n) for n in forced)
    major = {c: n for c, n in cats.items() if n >= min_category}
    cover = set(major) | set(forced_in)
    small = {c: n for c, n in cats.items() if c not in cover}
    chosen = set(forced)
    if len(cover) + include_small > samples:
        raise ValueError(f'samples={samples} 不足以覆盖 {len(cover)} 个主类 + {include_small} 个小类')
    remaining = samples - len(cover) - (include_small if small else 0)
    total_major = sum(cats[c] for c in major) or 1
    extra = {c: 0 for c in cover}
    # Hamilton 分配剩余名额（只在 major 中加权；forced 小类不参与加权）
    if remaining > 0:
        quota = {c: remaining * cats[c] / total_major for c in major}
        for c, q in quota.items():
            extra[c] = int(q)
        left = remaining - sum(extra.values())
        for c in sorted(major, key=lambda c: (-(quota[c] - int(quota[c])), c))[:left]:
            extra[c] += 1
    for c in sorted(cover):
        quota = 1 + extra.get(c, 0)
        have = [x for x in forced if _category(x) == c]
        need = max(0, quota - len(have))
        pool = [x for x in by_cat[c] if x not in chosen]
        buckets = collections.defaultdict(list)
        for x in pool:
            buckets[delta_bucket(dev[x][0] - local[x][1])].append(x)
        for k in buckets:
            rng.shuffle(buckets[k])
        order = [b for b in BUCKETS if buckets.get(b)]
        picked = []
        round_i = 0
        while need > 0 and order:
            progressed = False
            for b in order:
                if need <= 0:
                    break
                if round_i < len(buckets[b]):
                    picked.append(buckets[b][round_i])
                    need -= 1
                    progressed = True
            if not progressed:
                break
            round_i += 1
        # 极端情况（类别候选少于配额）：从全类别池随机补
        if need > 0:
            rest = [x for x in pool if x not in picked]
            rng.shuffle(rest)
            picked.extend(rest[:need])
        chosen.update(picked)
    if small and include_small > 0:
        picked_cats = rng.sample(sorted(small), min(include_small, len(small)))
        for c in picked_cats:
            pool = [x for x in by_cat[c] if x not in chosen]
            if pool:
                chosen.add(rng.choice(pool))
    return sorted(chosen), {
        'size_diff_total': len(size_diff),
        'categories_total': len(cats),
        'cover_categories': len(cover),
        'major_categories': len(major),
        'small_categories': len(small),
        'oversize_excluded': sum(oversize.values()),
        'forced_previous': len(forced),
        'alloc': {c: 1 + extra.get(c, 0) for c in sorted(cover)},
        'covered_counts': sum(cats[c] for c in cover),
        'covered_share': round(sum(cats[c] for c in cover) / max(1, sum(cats.values())), 4),
    }


def _norm(v, depth=0):
    """把 UnityPy typetree 值变成跨 rebuild 稳定的可比较结构。"""
    if depth > 40:
        return '<deep>'
    if isinstance(v, dict):
        return {k: (0 if k == 'm_PathID' else _norm(x, depth + 1))
                for k, x in v.items() if k not in ('m_FileID', 'fileID', 'pathID', 'm_Offset')}
    if isinstance(v, (list, tuple)):
        return [_norm(x, depth + 1) for x in v]
    if hasattr(v, '__dict__'):
        return _norm({k: x for k, x in vars(v).items() if not k.startswith('_')}, depth + 1)
    if isinstance(v, (str, int, float, bool)) or v is None:
        return v
    return str(v)


def _hash_obj(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, default=str).encode()).hexdigest()[:16]


def _norm_name(name):
    # SpriteAtlas 打包纹理名尾随 8 位包哈希（sactx-...-35889e85）；重建/重打包会变，不代表内容变。
    if name.startswith('sactx-'):
        return re.sub(r'-[0-9a-f]{8}$', '-<hash>', name)
    return name


def _signature(data, name=''):
    """提取一个 bundle 的可比较内容指纹：类型计数、规范对象名、逐类型内容多重集、纹理像素数组。"""
    import UnityPy
    import numpy as np
    UnityPy.config.FALLBACK_UNITY_VERSION = '2022.3.62f3'
    if name.endswith('.b') and name.startswith('cue/'):
        import mumu_live
        assets, _ = mumu_live._audio(data)
        return {
            'types': {'Audio': len(assets)},
            'names_norm': {'Audio:': len(assets)},
            'names_raw': {'Audio:': len(assets)},
            'content': {'Audio': sorted(str(a[0]) for a in assets)},
            'unverified': {},
            'raw_sizes': {},
            'pixels': [],
        }
    env = UnityPy.load(data)
    types = collections.Counter()
    names_norm = collections.Counter()
    names_raw = collections.Counter()
    content = collections.defaultdict(list)
    unverified = collections.Counter()
    raw_sizes = collections.defaultdict(list)
    pixels = []
    for obj in env.objects:
        t = obj.type.name
        types[t] += 1
        try:
            raw_sizes[t].append(len(obj.get_raw_data()))
        except Exception:
            pass
        nm = ''
        try:
            val = obj.read()
            nm = str(getattr(val, 'm_Name', '') or '')
        except Exception:
            val = None
        names_norm[f'{t}:{_norm_name(nm)}'] += 1
        names_raw[f'{t}:{nm}'] += 1
        try:
            if t == 'AssetBundle':
                # AssetBundle 对象携带 CAB 依赖哈希/preload pathID，会随 rebuild/重打包变；不算内容。
                continue
            if t == 'Texture2D':
                im = val.image.convert('RGBA')
                arr = np.asarray(im, dtype=np.int16)
                sha = hashlib.sha256(im.tobytes()).hexdigest()
                content[t].append((im.size, sha))
                pixels.append((_norm_name(nm), im.size, sha, arr))
            elif t == 'TextAsset':
                raw = val.m_Script
                raw = raw.encode('utf-8', 'surrogateescape') if isinstance(raw, str) else bytes(raw)
                content[t].append(hashlib.sha256(raw).hexdigest())
            elif t == 'Sprite':
                im = val.image
                dims = im.size if im is not None else None
                ph = hashlib.sha256(im.convert('RGBA').tobytes()).hexdigest() if im is not None else None
                rect = _norm(val.m_Rect)
                content[t].append((json.dumps(rect, sort_keys=True, default=str), dims, ph))
            elif t == 'Mesh':
                content[t].append(hashlib.sha256(str(val.export()).encode('utf-8', 'replace')).hexdigest())
            else:
                try:
                    content[t].append(_hash_obj(_norm(obj.read_typetree())))
                except Exception:
                    unverified[t] += 1
        except Exception:
            unverified[t] += 1
    norm_content = {t: sorted((repr(x) for x in vals)) for t, vals in content.items()}
    return {
        'types': dict(types),
        'names_norm': dict(names_norm),
        'names_raw': dict(names_raw),
        'content': norm_content,
        'unverified': dict(unverified),
        'raw_sizes': {t: sorted(v) for t, v in raw_sizes.items()},
        'pixels': pixels,
    }


def _pixel_stats(local_pixels, dev_pixels):
    import numpy as np
    la = sorted(local_pixels, key=lambda x: (x[0], x[1], x[2]))
    da = sorted(dev_pixels, key=lambda x: (x[0], x[1], x[2]))
    stats = []
    if len(la) != len(da):
        return [{'note': f'texture count differs {len(la)} vs {len(da)}'}]
    for (ln, ld, ls, larr), (dn, dd, ds, darr) in zip(la, da):
        if larr.shape != darr.shape:
            stats.append({'name': ln, 'note': f'dims differ {larr.shape} vs {darr.shape}'})
            continue
        if ls == ds:
            continue
        diff = np.abs(larr - darr).astype(np.int32)
        stats.append({
            'name': ln, 'dims': list(larr.shape[:2]),
            'diff_pixel_fraction': round(float((diff.max(axis=2) > 0).mean()), 4),
            'max_channel_diff': int(diff.max()),
            'mean_abs_diff': round(float(diff.mean()), 4),
        })
    return stats


def compare_signatures(local_sig, dev_sig):
    if local_sig['types'] != dev_sig['types']:
        return 'different-structure', ['types'], {}
    diffs = []
    if local_sig['names_norm'] != dev_sig['names_norm']:
        diffs.append('names')
    for t in sorted(set(local_sig['content']) | set(dev_sig['content'])):
        if local_sig['content'].get(t) != dev_sig['content'].get(t):
            diffs.append('content:' + t)
    if local_sig['unverified'] != dev_sig['unverified']:
        diffs.append('unverified')
    if diffs:
        detail = {'raw_names_differ': local_sig['names_raw'] != dev_sig['names_raw']}
        if 'content:Texture2D' in diffs:
            detail['texture_diff'] = _pixel_stats(local_sig['pixels'], dev_sig['pixels'])
        return 'different', diffs, detail
    unv = sorted(t for t in set(local_sig['unverified']) | set(dev_sig['unverified'])
                 if local_sig['unverified'].get(t, 0) + dev_sig['unverified'].get(t, 0))
    if unv:
        return 'same-decoded-partial', ['unverified:' + ','.join(unv)], {}
    return 'content-identical', [], {'raw_names_differ': local_sig['names_raw'] != dev_sig['names_raw']}



def classify_sample(item):
    """把逐样本结果归入面向决策的类别（在 verdict 之上再细分纹理噪声）。"""
    v = item.get('verdict')
    diffs = item.get('diffs') or []
    if v == 'content-identical':
        return 'content-identical'
    if v == 'different-structure':
        return 'structure-changed'
    if diffs and set(diffs) <= {'content:Texture2D', 'content:Sprite', 'names'}:
        td = (item.get('detail') or {}).get('texture_diff') or []
        if any(('dims differ' in str(x)) or ('count differs' in str(x)) for x in td):
            return 'texture-dims-changed'
        if td:
            return 'texture-pixels-only'
        if diffs == ['names']:
            return 'names-only'
    return 'other-content-changed'


def _read_device(serial, root):
    import mumu_live
    dev = mumu_live.Device(serial)
    return dev


def run(args):
    warnings.filterwarnings('ignore', message='No valid Unity version found.*')
    root = Path(args.root).resolve() if args.root else ROOT
    dev_dir = Path(args.device_manifest) if args.device_manifest else root / '.diag' / 'manifest-device'
    files = root / 'files'
    local = delta.local_index(files / 'AssetBundles')
    dev = delta._parse(delta._shards(dev_dir, delta.SHARDS))
    size_diff = sorted(n for n in dev.keys() & local.keys() if dev[n][0] != local[n][1])
    chosen, frame = choose_samples(size_diff, local, dev, samples=args.samples, seed=args.seed,
                                   max_bytes=int(args.max_file_mb * 1048576))
    report = {
        'tool': 'audit_size_diff_content',
        'mode': 'read-only',
        'root': str(root),
        'serial': args.serial or 'auto',
        'seed': args.seed,
        'samples_requested': args.samples,
        'max_file_mb': args.max_file_mb,
        'frame': frame,
        'samples': [],
    }
    if args.no_device:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0
    device = _read_device(args.serial or '', root)
    report['serial'] = device.serial
    started = time.time()
    counts = collections.Counter()
    for i, name in enumerate(chosen, 1):
        lpath, lsize = local[name]
        dsize, dmd5 = dev[name]
        item = {'path': name, 'category': _category(name), 'local_size': lsize, 'device_size': dsize,
                'delta': dsize - lsize, 'bucket': delta_bucket(dsize - lsize)}
        try:
            lb = lpath.read_bytes()
            db = device.read('AssetBundles/' + name, dsize)
            if len(db) != dsize or hashlib.md5(db).hexdigest() != dmd5:
                raise ValueError('device bytes mismatch manifest (size/md5)')
            ls, ds = _signature(lb, name), _signature(db, name)
            verdict, diffs, detail = compare_signatures(ls, ds)
            item.update(verdict=verdict, diffs=diffs, detail=detail,
                        outcome=classify_sample(dict(verdict=verdict, diffs=diffs, detail=detail)),
                        raw_sizes_equal=ls['raw_sizes'] == ds['raw_sizes'],
                        types={k: ls['types'][k] for k in sorted(ls['types'])})
        except Exception as exc:
            item.update(verdict='error', error=f'{type(exc).__name__}: {exc}')
        counts[item['verdict']] += 1
        report['samples'].append(item)
        print(f'[{i}/{len(chosen)}] {item["verdict"]:<20} {name}  ({item.get("error", "")})', flush=True)
    report['elapsed_seconds'] = round(time.time() - started, 1)
    report['summary'] = dict(counts)
    class_counts = collections.Counter(s['outcome'] for s in report['samples'])
    report['classes'] = dict(class_counts)
    # 按类别/差值档汇总
    by_cat = collections.defaultdict(collections.Counter)
    by_bucket = collections.defaultdict(collections.Counter)
    for item in report['samples']:
        by_cat[item['category']][item['verdict']] += 1
        by_bucket[item['bucket']][item['verdict']] += 1
    report['by_category'] = {k: dict(v) for k, v in sorted(by_cat.items())}
    report['by_bucket'] = {k: dict(v) for k, v in sorted(by_bucket.items())}
    usable = counts['content-identical'] + counts['same-decoded-partial'] + counts['different'] + counts['different-structure']
    if usable:
        report['same_share_among_decoded'] = round(
            (counts['content-identical'] + counts['same-decoded-partial']) / usable, 4)
        report['strict_same_share'] = round(counts['content-identical'] / usable, 4)
        # 分层加权（按类别候选数加权；仅覆盖已抽样类别；含强制旧探针，属近似）
        eligible = collections.Counter(_category(n) for n in size_diff if local[n][1] <= int(args.max_file_mb * 1048576))
        denom = sum(eligible[c] for c in by_cat)
        if denom:
            w = {}
            for c in by_cat:
                n = sum(by_cat[c].values()) or 1
                for k, v in by_cat[c].items():
                    w[k] = w.get(k, 0) + eligible[c] * v / n
            report['weighted_class_share'] = {k: round(v / denom, 4) for k, v in sorted(w.items())}
    out = Path(args.out) if args.out else root / '.diag' / 'audit-size-diff.json'
    if not args.no_report:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print('\n=== SUMMARY ===')
    print('frame:', json.dumps(frame, ensure_ascii=False))
    print('samples:', len(chosen), 'summary:', dict(counts))
    print('same_share_among_decoded:', report.get('same_share_among_decoded'), 'strict:', report.get('strict_same_share'))
    print('classes:', json.dumps(report['classes'], ensure_ascii=False), 'weighted:', json.dumps(report.get('weighted_class_share'), ensure_ascii=False))
    print('by_bucket:', json.dumps(report['by_bucket'], ensure_ascii=False))
    print('report:', out if not args.no_report else '(not written)')
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--root', default='', help='项目根，默认脚本向上两级')
    ap.add_argument('--device-manifest', default='', help='设备清单分片目录，默认 .diag/manifest-device')
    ap.add_argument('--samples', type=int, default=64)
    ap.add_argument('--seed', type=int, default=20261214)
    ap.add_argument('--max-file-mb', type=float, default=16.0)
    ap.add_argument('--serial', default='', help='MuMu 回环地址；留空自动识别单实例')
    ap.add_argument('--out', default='')
    ap.add_argument('--no-report', action='store_true')
    ap.add_argument('--no-device', action='store_true', help='只打印抽样框架（不连接设备）')
    args = ap.parse_args()
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.exit(run(args))


if __name__ == '__main__':
    main()
