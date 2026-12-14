"""离线差异预览：复用 _manifest_delta 的等长才读 MD5 策略，不生成更新范围。"""
import base64
import csv
import io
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


def _shards(folder, expected):
    paths = sorted(folder.glob('hashes*.csv'))
    if {p.name for p in paths} != expected:
        raise ValueError('清单分片缺失或集合变化，请核对设备缓存与本地历史清单')
    return {p.name: p.read_bytes() for p in paths}


def _parse(shards):
    try:
        return _read_manifest(shards)
    except csv.Error as exc:
        raise ValueError('清单 CSV 损坏') from exc


def _read_manifest(shards):
    result = {}
    for filename, content in shards.items():
        f = io.StringIO(content.decode('utf-8-sig'), newline='')
        count = 0
        for name, size, digest in csv.reader(f, strict=True):
            if (not re.fullmatch('[0-9]+', size) or not re.fullmatch('[a-fA-F0-9]{32}', digest)
                    or any(x in ('', '.', '..') for x in name.split('/'))
                    or any(c in name for c in '\\:\x00\r\n')):
                raise ValueError('清单格式错误：' + filename)
            row = int(size), digest.lower()
            if result.setdefault(name, row) != row:
                raise ValueError('清单同路径记录冲突：' + filename)
            count += 1
        if not count:
            raise ValueError('空清单：' + filename)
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


def _verify_device(serial, digests):
    """仅对已连接的本地实例查询指纹。命令固定，不传入用户给的文件名。"""
    from mumu_strict_adb import _adb, AdbInventoryError
    from paths import MUMU_ADB
    if not isinstance(serial, str) or not re.fullmatch(r'127\.0\.0\.1:[1-9][0-9]{0,4}', serial) or int(serial.split(':')[1]) > 65535:
        raise ValueError('请填写已连接的本地模拟器地址，例如 127.0.0.1:16384')
    if not MUMU_ADB:
        raise ValueError('找不到 ADB，请检查项目 AL_ADB 配置')
    # 通配符也会包含未来新增的分片；不能只查已知的八个。
    cmd = 'cd /sdcard/Android/data/com.bilibili.azurlane/files && sha256sum hashes*.csv'
    try:
        raw = _adb(MUMU_ADB, serial, ['shell', cmd], timeout=30)
    except AdbInventoryError as exc:
        raise ValueError('无法核对设备，请检查已连接的实例及游戏清单；未回退到旧缓存') from exc
    seen = {}
    for line in raw.decode('ascii').splitlines():
        m = re.fullmatch(r'([a-fA-F0-9]{64})[ \t]+[*]?(hashes[-a-z0-9]*[.]csv)', line)
        if not m or m[2] in seen:
            raise ValueError('设备返回的指纹格式异常或分片重复')
        seen[m[2]] = m[1].lower()
    if set(seen) != SHARDS:
        raise ValueError('设备清单分片不完整或集合已变化，不能使用当前清单')
    changed = sorted(name for name in seen if seen[name] != digests[name])
    if changed:
        raise ValueError('与设备不一致，请重新选择同一版本的完整清单：' + '、'.join(changed))


def device_snapshot(cache, upload=None, serial=None):
    if upload is None:
        shards = _shards(cache, SHARDS)
        oldest = min((cache / s).stat().st_mtime for s in SHARDS)
        stamp = datetime.fromtimestamp(oldest).isoformat(' ', 'minutes')
    else:
        if (not isinstance(upload, dict) or set(upload) != SHARDS
                or not all(isinstance(v, str) for v in upload.values())):
            raise ValueError('请选择完整的 8 个设备清单分片，不含本地 hashes-cipher.csv')
        shards = {k: base64.b64decode(v, validate=True) for k, v in upload.items()}
        stamp = None
    device = _parse(shards)
    digests = {k: hashlib.sha256(v).hexdigest() for k, v in shards.items()}
    if serial is not None:
        _verify_device(serial, digests)
    return device, digests, stamp


def preview(root, *, samples=None, upload=None, serial=None):
    root = Path(root)
    files = root / 'files'
    device, digests, stamp = device_snapshot(root / '.diag/manifest-device', upload, serial)
    history = _parse(_shards(files, SHARDS | {'hashes-cipher.csv'}))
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
    if serial is not None:
        _verify_device(serial, digests)
    return dict(executable=False, sample=samples is not None, groups=groups,
                cache_time=stamp, source='cache' if upload is None else 'selected',
                checked_serial=serial, device_count=len(device))


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--sample', action='append', help='相对 AssetBundles 的路径，最多三项')
    args = parser.parse_args()
    print(json.dumps(preview(Path(__file__).resolve().parents[2], samples=args.sample),
                     ensure_ascii=False, indent=2))
