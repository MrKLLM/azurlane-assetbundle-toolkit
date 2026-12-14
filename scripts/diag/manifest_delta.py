"""离线差异预览：复用 _manifest_delta 的等长才读 MD5 策略，不生成更新范围。"""
import csv
import hashlib
import json
import os
import re
import stat
from datetime import datetime
from pathlib import Path

if __name__ == '__main__':
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mumu_strict_inventory import _unique_object

SHARDS = {'hashes.csv', 'hashes-painting.csv', 'hashes-dorm.csv', 'hashes-cv.csv',
          'hashes-manga.csv', 'hashes-live2d.csv', 'hashes-pic.csv', 'hashes-map.csv'}
LABELS = {
    'new': '新增候选 · 普通', 'dorm': '新增候选 · 3D 宿舍',
    'lost': '旧路径缺失 · 待修复核查', 'arch_diff': '已归档 · 大小变化',
    'arch_same': '已归档 · 同大小', 'protect': '本地差异 · 保护',
    'changed': '文件变化 · 内容待核实', 'same': '文件指纹一致',
    'local': '仅本地存在 · 保留',
}


def manifest(folder, expected):
    try:
        return _read_manifest(folder, expected)
    except csv.Error as exc:
        raise ValueError('清单 CSV 损坏') from exc


def _read_manifest(folder, expected):
    paths = sorted(folder.glob('hashes*.csv'))
    if {p.name for p in paths} != expected:
        raise ValueError('清单分片缺失或集合变化，请核对设备缓存与本地历史清单')
    result = {}
    for path in paths:
        with path.open(encoding='utf-8-sig', newline='') as f:
            count = 0
            for name, size, digest in csv.reader(f, strict=True):
                if (not re.fullmatch('[0-9]+', size) or not re.fullmatch('[a-fA-F0-9]{32}', digest)
                        or any(x in ('', '.', '..') for x in name.split('/'))
                        or any(c in name for c in '\\:\x00\r\n')):
                    raise ValueError('清单格式错误：' + path.name)
                row = int(size), digest.lower()
                if result.setdefault(name, row) != row:
                    raise ValueError('清单同路径记录冲突：' + path.name)
                count += 1
            if not count:
                raise ValueError('空清单：' + path.name)
    return result


def ledger(path):
    data = json.loads(path.read_text(encoding='utf-8'), object_pairs_hook=_unique_object)
    if (not isinstance(data, dict) or type(data.get('schema')) is not int
            or data['schema'] != 1 or not isinstance(data.get('pruned'), dict)):
        raise ValueError('归档台账格式错误')
    result = {}
    for key, entry in data['pruned'].items():
        if (not key.startswith('AssetBundles/') or not isinstance(entry, list) or len(entry) != 3
                or type(entry[0]) is not int or entry[0] < 0
                or not all(isinstance(v, str) for v in entry[1:])):
            raise ValueError('归档记录不完整')
        result[key.removeprefix('AssetBundles/')] = entry[0]
    return result


def local_index(folder):
    # 只使用实际枚举的文件名访问磁盘，绝不把清单中的路径拼进 open。
    result = {}
    pending = [folder]
    while pending:
        base = pending.pop()
        info = base.lstat()
        if not stat.S_ISDIR(info.st_mode) or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError('本地目录不是普通目录')
        with os.scandir(base) as entries:
            for entry in entries:
                info = entry.stat(follow_symlinks=False)
                path = Path(entry.path)
                if getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                    raise ValueError('本地含重解析点，无法安全枚举')
                if stat.S_ISDIR(info.st_mode):
                    pending.append(path)
                elif stat.S_ISREG(info.st_mode):
                    result[path.relative_to(folder).as_posix()] = (path, info.st_size)
                else:
                    raise ValueError('本地存在非常规文件')
    if not result:
        raise ValueError('本地源包目录为空，不推断全量新增')
    return result


def classify(name, device, history, archived, local):
    if name not in device:
        return 'local'
    size, digest = device[name]
    if name not in local:
        if name in archived:
            return 'arch_same' if archived[name] == size else 'arch_diff'
        if name in history:
            return 'lost'
        return 'dorm' if name.startswith('dorm3d/') else 'new'
    path, actual = local[name]
    if size == actual:
        with path.open('rb') as f:
            if hashlib.file_digest(f, 'md5').hexdigest() == digest:
                return 'same'
    return 'protect' if history.get(name) == device[name] else 'changed'


def preview(root, *, samples=None):
    root = Path(root)
    cache = root / '.diag/manifest-device'
    files = root / 'files'
    device = manifest(cache, SHARDS)
    history = manifest(files, SHARDS | {'hashes-cipher.csv'})
    archived = ledger(root / 'ledger/pruned.json')
    if samples is None:
        # 大批量扫描仅由用户在面板或命令行明确触发。
        local = local_index(files / 'AssetBundles')
        names = device.keys() | local.keys()
    else:
        # 测试入口只枚举指定的本地样本，不能由 HTTP 请求传入。
        from mumu_strict_inventory import _path
        names = set(samples)
        if not 1 <= len(names) <= 3:
            raise ValueError('只允许 1–3 个样本')
        local = {}
        for name in names:
            p = files / _path('AssetBundles/' + name)
            try:
                local[name] = p, p.stat().st_size
            except FileNotFoundError:
                if name not in device:
                    raise ValueError('样本两端均不存在')
    # Windows 的大小写别名不能同时报为“新增”和“仅本地”。
    aliases = {}
    for index in (device, history, archived, local):
        for name in index:
            if aliases.setdefault(name.casefold(), name) != name:
                raise ValueError('清单、台账或本地路径大小写冲突：' + name)
    groups = {key: dict(label=label, count=0, bytes=0, examples=[]) for key, label in LABELS.items()}
    for name in sorted(names):
        key = classify(name, device, history, archived, local)
        group = groups[key]
        group['count'] += 1
        group['bytes'] += local[name][1] if key == 'local' else device[name][0]
        if len(group['examples']) < 3:
            group['examples'].append(name)
    oldest = min((cache / s).stat().st_mtime for s in SHARDS)
    return dict(executable=False, sample=samples is not None, groups=groups,
                cache_time=datetime.fromtimestamp(oldest).isoformat(' ', 'minutes'))


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--sample', action='append', help='相对 AssetBundles 的路径，最多三项')
    args = parser.parse_args()
    print(json.dumps(preview(Path(__file__).resolve().parents[2], samples=args.sample),
                     ensure_ascii=False, indent=2))
