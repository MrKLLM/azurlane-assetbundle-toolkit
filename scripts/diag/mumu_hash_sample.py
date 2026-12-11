# -*- coding: utf-8 -*-
"""只读核对 1–3 个指定源包；不扫描目录、不拉包、不生成同步或导出清单。

哈希不同只表示字节不同，并不证明是官方新增、画面变化或值得覆盖。
用法（需明确指定 ADB 设备）：
    py -3 -B scripts/diag/mumu_hash_sample.py --device 127.0.0.1:16384 AssetBundles/paintingface/aierwen_2

本探针独立于现有 diff/sync 和控制台，不更改它们的判定或签字行为。
"""
import argparse
import hashlib
import json
import re
import shlex
import subprocess
import sys
from pathlib import Path, PurePosixPath

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import paths as P  # noqa: E402


class ProbeError(Exception):
    """不能判定一致时必须显式报错，绝不静默当作没有变化。"""


def relative_path(value):
    if not value or '\\' in value or any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise ValueError('路径必须是无控制字符、使用 / 的相对路径')
    parts = value.split('/')
    if any(p in ('', '.', '..') for p in parts) or parts[0] != 'AssetBundles' or len(parts) < 2:
        raise ValueError('只允许 AssetBundles/ 下的明确文件路径，不允许 .. 或空路径')
    return PurePosixPath(*parts).as_posix()


def adb_shell(adb, serial, command):
    try:
        p = subprocess.run([adb, '-s', serial, 'shell', command], capture_output=True,
                           text=True, encoding='utf-8', errors='replace', timeout=120)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise ProbeError(f'设备命令失败：{e}') from e
    if p.returncode:
        raise ProbeError(f'设备命令失败 rc={p.returncode}: {p.stderr.strip()[:200]}')
    return p.stdout.strip()


def remote_snapshot(adb, serial, remote):
    name = shlex.quote(remote)
    out = adb_shell(adb, serial, f"if [ -L {name} ]; then echo __SYMLINK__; "
                                f"elif [ -f {name} ]; then stat -c '%s|%i|%y|%z' {name}; "
                                f"elif [ ! -e {name} ]; then echo __MISSING__; "
                                "else echo __NOT_FILE__; fi")
    if out == '__MISSING__':
        return None
    match = re.fullmatch(r'(\d+)\|(\d+)\|([^|\n]+)\|([^|\n]+)', out)
    if not match:
        raise ProbeError(f'设备文件状态不可读或输出异常：{out[:200]}')
    return int(match.group(1)), int(match.group(2)), match.group(3), match.group(4)


def remote_sha256(adb, serial, remote):
    out = adb_shell(adb, serial, f'sha256sum -- {shlex.quote(remote)}')
    match = re.fullmatch(r'([0-9a-fA-F]{64})[ *]+(.+)', out)
    if not match or match.group(2) != remote:
        raise ProbeError(f'设备哈希输出不完整或路径不匹配：{out[:200]}')
    return match.group(1).lower()


def local_sha256(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def local_snapshot(path):
    try:
        st = path.stat()
    except FileNotFoundError:
        return None
    if not path.is_file():
        raise ProbeError('本地路径不是普通文件')
    return st.st_size, st.st_dev, st.st_ino, st.st_mtime_ns, st.st_ctime_ns


def compare_one(rel, local_root, remote_root, adb, serial):
    try:
        rel = relative_path(rel)
        root = Path(local_root).resolve()
        allowed = (root / 'AssetBundles').resolve()
        local = (root / Path(*rel.split('/'))).resolve()
        if not allowed.is_relative_to(root) or not local.is_relative_to(allowed):
            raise ProbeError('本地路径跳出源包目录')
        remote = remote_root.rstrip('/') + '/' + rel
        before_local = local_snapshot(local)
        before_remote = remote_snapshot(adb, serial, remote)
        result = {'path': rel, 'device': serial}
        if before_local is None or before_remote is None:
            result['classification'] = ('both_not_found_or_inaccessible' if before_local is None and before_remote is None
                                        else 'local_missing' if before_local is None
                                        else 'device_not_found_or_inaccessible')
            return result
        local_hash = local_sha256(local)
        remote_hash = remote_sha256(adb, serial, remote)
        local_hash_again = local_sha256(local)
        remote_hash_again = remote_sha256(adb, serial, remote)
        after_local = local_snapshot(local)
        after_remote = remote_snapshot(adb, serial, remote)
        if (before_local != after_local or before_remote != after_remote
                or local_hash != local_hash_again or remote_hash != remote_hash_again):
            raise ProbeError('哈希期间文件状态或内容变化，结果不可信')
        result.update(local_bytes=before_local[0], device_bytes=before_remote[0],
                      local_sha256=local_hash, device_sha256=remote_hash)
        result['classification'] = ('same_bytes' if local_hash == remote_hash and before_local[0] == before_remote[0]
                                    else 'different_size' if before_local[0] != before_remote[0]
                                    else 'same_size_different_bytes')
        return result
    except (OSError, ValueError, RuntimeError, ProbeError) as e:
        return {'path': rel, 'device': serial, 'classification': 'unknown', 'error': str(e)}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--device', required=True, help='明确指定已连接的 ADB 序列号；不自动选择设备')
    parser.add_argument('--adb', default=P.MUMU_ADB, help='adb 可执行文件路径')
    parser.add_argument('paths', nargs='+', help='1–3 个 AssetBundles/ 下的文件相对路径')
    args = parser.parse_args(argv)
    if not 1 <= len(args.paths) <= 3:
        parser.error('仅允许 1–3 个样本；此工具不支持全量扫描')
    if not args.adb:
        parser.error('找不到 adb，请使用 --adb 指定')
    try:
        rels = [relative_path(p) for p in args.paths]
    except ValueError as e:
        parser.error(str(e))
    if len(set(rels)) != len(rels):
        parser.error('样本路径不能重复')
    results = [compare_one(rel, P.FILES, '/sdcard/Android/data/com.bilibili.azurlane/files',
                           args.adb, args.device) for rel in rels]
    print(json.dumps({'scope': 'sample_only', 'note': '哈希不同仅表示字节不同；不代表视觉变化或自动覆盖建议。',
                      'results': results}, ensure_ascii=False, indent=2))
    verified = {'same_bytes', 'different_size', 'same_size_different_bytes'}
    return 0 if all(r['classification'] in verified for r in results) else 1


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    sys.exit(main())
