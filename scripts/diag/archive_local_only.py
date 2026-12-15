# -*- coding: utf-8 -*-
"""旧版遗留包归档工具：只归档「与旧本地清单逐字节一致、且不在 pruned 台账」的本地独有文件。

背景：2026-12-14 审计确认本地独有 39,504 个 / 2.64 GiB，其中 39,472 个与 9.7.216 旧清单
逐字节一致；1,357 个仍挂在 ledger/pruned.json（台账矛盾）必须排除；2 个同大小异内容、
30 个旧清单外文件也必须排除。本工具默认只生成计划，归档后可按清单回读校验。

用法：
  py -3 -B scripts/diag/archive_local_only.py --plan     # 只写归档清单到 .diag/
  py -3 -B scripts/diag/archive_local_only.py --build    # 打包并逐条回读 MD5 校验
  py -3 -B scripts/diag/archive_local_only.py --build --remove  # 校验后再删除原件

归档结构：zip 内路径为 files/AssetBundles/<原路径>，根目录含 _ARCHIVE_MANIFEST.json；
恢复：把 zip 解压到项目根目录（或按 manifest 逐文件写回）。默认不删除原件。
"""
import argparse
import collections
import hashlib
import json
import os
import sys
import time
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve()
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE.parent))

from diag import manifest_delta as delta  # noqa: E402


def _md5(path):
    h = hashlib.md5()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def collect(root):
    """返回 (candidates, excluded)。candidates 仅含 exact-old 且不在台账中的本地独有文件。"""
    root = Path(root)
    dev = delta._parse(delta._shards(root / '.diag/manifest-device', delta.SHARDS))
    old = delta._parse(delta._shards(root / 'files', delta.SHARDS | {'hashes-cipher.csv'}))
    local = delta.local_index(root / 'files/AssetBundles')
    ledger = delta.ledger(root / 'ledger/pruned.json')
    local_only = sorted(set(local) - set(dev))
    candidates, excluded = [], collections.Counter()
    for n in local_only:
        path, size = local[n]
        if n in ledger:
            excluded['ledger_conflict'] += 1
            continue
        if n not in old:
            excluded['unknown'] += 1
            continue
        if old[n][0] != size or _md5(path) != old[n][1]:
            excluded['old_mismatch'] += 1
            continue
        candidates.append(dict(path=n, size=size, md5=old[n][1]))
    return candidates, dict(excluded)


def write_plan(root, candidates, excluded, path=None):
    root = Path(root)
    target = Path(path) if path else root / '.diag/local-only-archive-plan.json'
    target.parent.mkdir(parents=True, exist_ok=True)
    data = dict(schema=1, created=time.strftime('%Y-%m-%d %H:%M:%S'),
                source='local-only exact-old, excluding ledger-conflict/mismatch/unknown',
                count=len(candidates), bytes=sum(x['size'] for x in candidates),
                excluded=excluded, candidates=candidates)
    target.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding='utf-8')
    return target


def build(root, candidates=None, excluded=None, stamp=None):
    """打包到 Output/_OLD_bak/old_local_only_<stamp>.zip，并逐条回读 MD5 校验。"""
    root = Path(root).resolve()
    if candidates is None:
        candidates, excluded = collect(root)
    if not candidates:
        raise ValueError('没有可归档的本地独有旧包')
    stamp = stamp or time.strftime('%Y%m%d')
    out = root / 'Output/_OLD_bak'
    out.mkdir(parents=True, exist_ok=True)
    archive = out / f'old_local_only_{stamp}.zip'
    manifest = out / f'old_local_only_{stamp}.manifest.json'
    if archive.exists() or manifest.exists():
        raise ValueError(f'归档目标已存在：{archive.name}')
    meta = dict(schema=1, created=time.strftime('%Y-%m-%d %H:%M:%S'),
                archive=archive.name, count=len(candidates),
                bytes=sum(x['size'] for x in candidates), excluded=excluded or {},
                restore='解压到项目根目录；文件会回到 files/AssetBundles/<path>',
                candidates=candidates)
    with zipfile.ZipFile(archive, 'w', compression=zipfile.ZIP_STORED, allowZip64=True) as z:
        z.writestr('_ARCHIVE_MANIFEST.json', json.dumps(meta, ensure_ascii=False, indent=1))
        for i, item in enumerate(candidates, 1):
            src = root / 'files/AssetBundles' / item['path']
            if _md5(src) != item['md5']:
                raise ValueError('打包时源文件已变化：' + item['path'])
            z.write(src, 'files/AssetBundles/' + item['path'])
            if i % 2000 == 0:
                print(f'  打包 {i}/{len(candidates)}', flush=True)
    # 回读：条目数、每个候选 MD5、manifest 完整。
    with zipfile.ZipFile(archive) as z:
        bad = z.testzip()
        if bad is not None:
            raise ValueError('归档 CRC 校验失败：' + bad)
        names = set(z.namelist())
        for item in candidates:
            name = 'files/AssetBundles/' + item['path']
            if name not in names:
                raise ValueError('归档缺少条目：' + item['path'])
            h = hashlib.md5()
            with z.open(name) as f:
                for chunk in iter(lambda: f.read(1 << 20), b''):
                    h.update(chunk)
            if h.hexdigest() != item['md5']:
                raise ValueError('归档条目 MD5 不符：' + item['path'])
    manifest.write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding='utf-8')
    return dict(archive=str(archive), manifest=str(manifest), count=len(candidates),
                bytes=meta['bytes'], archive_bytes=archive.stat().st_size)


def remove(root, candidates, archive):
    """仅删除已通过回读校验的归档内文件；删除前逐个重算 MD5。"""
    root = Path(root).resolve()
    archive = Path(archive)
    if not archive.is_file():
        raise ValueError('归档不存在')
    with zipfile.ZipFile(archive) as z:
        if z.testzip() is not None:
            raise ValueError('归档 CRC 校验失败，拒绝删除原件')
        for item in candidates:
            name = 'files/AssetBundles/' + item['path']
            h = hashlib.md5()
            with z.open(name) as f:
                for chunk in iter(lambda: f.read(1 << 20), b''):
                    h.update(chunk)
            if h.hexdigest() != item['md5']:
                raise ValueError('归档条目损坏：' + item['path'])
    removed = 0
    for item in candidates:
        src = root / 'files/AssetBundles' / item['path']
        if _md5(src) != item['md5']:
            raise ValueError('删除前原件已变化：' + item['path'])
        src.unlink()
        removed += 1
    return removed


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--root', default=str(ROOT))
    ap.add_argument('--plan', action='store_true', help='只写归档计划 JSON（默认）')
    ap.add_argument('--build', action='store_true', help='打包并逐条回读校验')
    ap.add_argument('--remove', action='store_true', help='归档校验后删除原件（需 --build）')
    ap.add_argument('--stamp', default=time.strftime('%Y%m%d'))
    args = ap.parse_args()
    root = Path(args.root)
    candidates, excluded = collect(root)
    print(f'可归档：{len(candidates)} 个 / {sum(x["size"] for x in candidates)} B；排除：{excluded}')
    if not args.build:
        target = write_plan(root, candidates, excluded)
        print('已写归档清单：', target)
        return
    result = build(root, candidates, excluded, stamp=args.stamp)
    print('归档完成并回读校验通过：', result)
    if args.remove:
        n = remove(root, candidates, result['archive'])
        print(f'已删除原件 {n} 个（归档保留：{result["archive"]}）')


if __name__ == '__main__':
    main()