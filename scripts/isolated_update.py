"""Build an isolated update from a local, operator-supplied mirror. No live install.

The only writable roots are a private temporary workspace and a caller-owned
output stream. The mutable scratch tree is never exposed as a sync scope.
"""
import hashlib
import html
import io
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from diag import manifest_delta as delta
import mumu_safe_store as store
from mumu_safe_plan import (validate_path, _ALWAYS_EXCLUDED_CATEGORIES,
                            _MISSING_LOCAL_EXCLUDED_CATEGORIES)

MAX_BUNDLE = 128 << 20
MAX_TOTAL = 2 << 30


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _matches(data, row):
    return row == (len(data), hashlib.md5(data).hexdigest())


def _read(path):
    store._check_dirs(path.parent)
    stream, sig = store._opened_file(path)
    with stream:
        if sig[2] > MAX_BUNDLE:
            raise ValueError('单包超过 128 MiB，请缩小输入范围')
        data = stream.read(sig[2] + 1)
        if len(data) != sig[2] or store._signature(os.fstat(stream.fileno())) != sig:
            raise ValueError('读入时文件发生变化：' + path.name)
    return data


def _extract(data):
    """Compare decoded outputs, never call these whole-bundle equivalence."""
    import UnityPy
    UnityPy.config.FALLBACK_UNITY_VERSION = '2022.3.62f3'
    if not data.startswith(b'UnityFS\0'):
        return [], ['non-UnityFS']
    assets, other = [], set()
    for obj in UnityPy.load(data).objects:
        kind = obj.type.name
        if kind == 'AssetBundle':
            continue
        if kind not in ('Texture2D', 'TextAsset'):
            other.add(kind)
            continue
        item = obj.read()
        if kind == 'Texture2D':
            image = item.image.convert('RGBA')
            payload = io.BytesIO()
            image.save(payload, format='PNG')
            content = payload.getvalue()
            digest = _sha(str(image.size).encode() + image.tobytes())
            ext = 'png'
        else:
            raw = item.m_Script
            content = raw.encode('utf-8', 'surrogateescape') if isinstance(raw, str) else bytes(raw)
            digest = _sha(content)
            ext = 'txt'
        assets.append(((kind, item.m_Name, digest), ext, content))
    return sorted(assets, key=lambda x: x[0]), sorted(other)


def _install(work, rel, data, old):
    # store_one never receives a production root, even for a replacement.
    target = work / 'shadow' / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    if old is not None:
        with target.open('xb') as f:
            f.write(old)
    stage = work / 'staging' / 'candidate'
    stage.write_bytes(data)
    result = store.store_one(target_root=work / 'shadow', backup_dir=work / 'backups',
                             journal_dir=work / 'journal', relative_path=rel, staging_file=stage,
                             expected_old_sha256=_sha(old) if old is not None else None,
                             expected_new_sha256=_sha(data))
    if not result['ok'] or not result['installed']:
        raise ValueError('隔离安装失败：' + result['code'])
    installed = _read(target)
    if installed != data:
        raise ValueError('隔离安装回读失败')
    previous = None
    if old is not None:
        backup = Path(result['backup_path'])
        previous = _read(backup)
        if not result['backup_verified'] or previous != old:
            raise ValueError('备份回读失败')
        # Completed transactions cannot be recovered as interrupted ones. Install the
        # verified old bytes as a second, digest-bound transaction in the shadow.
        restored = store.store_one(target_root=work / 'shadow', backup_dir=work / 'backups',
                                   journal_dir=work / 'journal', relative_path=rel,
                                   staging_file=backup, expected_old_sha256=_sha(installed),
                                   expected_new_sha256=_sha(previous))
        if not restored['ok'] or _read(target) != old:
            raise ValueError('隔离恢复演练失败：' + result['txid'])
    return installed, previous


def _local(files, name):
    path = files / 'AssetBundles' / name
    # A missing leaf is not the same as a missing root or an unreadable ancestor.
    store._check_dirs(files / 'AssetBundles')
    current = files / 'AssetBundles'
    try:
        for part in name.split('/')[:-1]:
            current = current / part
            current.lstat()
            store._check_dirs(current)
        path.lstat()
    except FileNotFoundError:
        return None
    return _read(path)


def _write_index(z, report, *, live=False):
    heading = '本次更新画廊' if live else '隔离增量画廊'
    note = ('本批纹理、文本与音频，不代表角色合成或完整动画。' if live
            else '只比较纹理和文本，不代表整个包相同。未更新正式目录。')
    rows = []
    for item in report['items']:
        links = []
        for asset in item.get('assets', []):
            url = asset['file']
            title = html.escape(asset['name'])
            if url.endswith('.png'):
                links.append(f'<a href="{url}"><img loading="lazy" src="{url}" alt="{title}"></a>')
            elif url.endswith('.wav'):
                links.append(f'<p>{title} <audio controls preload="none" src="{url}"></audio></p>')
            else:
                links.append(f'<a download href="{url}">{title} · 文本</a>')
        rows.append('<section><b>' + html.escape(item['path']) + '</b> · '
                    + html.escape(item['status']) + '<div>' + ''.join(links) + '</div></section>')
    z.writestr('index.html', f'<!doctype html><meta charset="utf-8"><title>{heading}</title>'
               '<style>body{max-width:960px;margin:auto;background:#faf7ed;color:#24221e;font:16px/1.8 sans-serif}'
               'section{padding:14px;border-top:1px solid #ccc;overflow-wrap:anywhere}img{max-width:260px;max-height:300px}</style>'
               f'<h1>{heading}</h1><p>{note}</p>' + ''.join(rows))
    z.writestr('report.json', json.dumps(report, ensure_ascii=False, indent=2))


def _item(name, source, files, device, history, archived, work, z, index):
    rel = validate_path('AssetBundles/' + name)
    category = name.split('/')[0].casefold()
    row = {'path': name}
    if name in archived or category in _ALWAYS_EXCLUDED_CATEGORIES:
        return dict(row, status='归档或排除范围')
    old = _local(files, name)
    if old is None and (name in history or category in _MISSING_LOCAL_EXCLUDED_CATEGORIES):
        return dict(row, status='旧路径缺失或限制类别，待复核')
    if old is not None:
        if _matches(old, device[name]):
            return dict(row, status='文件指纹一致')
        if not _matches(old, history.get(name)):
            return dict(row, status='本地差异保护')
    incoming = _read(source)
    if not _matches(incoming, device[name]):
        raise ValueError('输入包与清单不符：' + name)
    fresh, other = _extract(incoming)
    previous, old_other = _extract(old) if old is not None else ([], [])
    row.update(new_sha256=_sha(incoming), old_sha256=_sha(old) if old is not None else None,
               unchecked=sorted(set(other + old_other)))
    if not fresh:
        return dict(row, status='无可核验纹理或文本，待复核')
    # Lists preserve multiplicity; path IDs and bundle serialization order do not matter.
    if [a[0] for a in fresh] == [a[0] for a in previous]:
        return dict(row, status='纹理/文本一致，其他对象未判定')
    installed, backup = _install(work, rel, incoming, old)
    if _local(files, name) != old:
        raise ValueError('本地基准在处理时发生变化：' + name)
    # Never use user-controlled paths, extensions or object names as archive members.
    prefix = f'packages/{index:06d}'
    z.writestr(prefix + '/new.bundle', installed)
    if backup is not None:
        z.writestr(prefix + '/previous.bundle', backup)
        row['restore_verified'] = True
    row.update(status='隔离新增' if old is None else '隔离变更', folder=prefix, assets=[])
    for i, ((kind, title, digest), ext, content) in enumerate(fresh):
        dest = f'{prefix}/{i:05d}.{ext}'
        z.writestr(dest, content)
        row['assets'].append(dict(kind=kind, name=title, digest=digest, file=dest))
    return row


def _build(root, output, serial, only_new):
    files = root / 'files'
    inbox = Path(os.environ.get('AL_UPDATE_SOURCE') or root / '.diag/update-inbox').absolute()
    if not inbox.is_dir():
        raise ValueError('没有本地更新源。请在 .diag/update-inbox 下提供 8 份设备清单及 AssetBundles 子目录。')
    store._check_dirs(inbox)
    store._independent_dirs(inbox, files)
    for shard in delta.SHARDS:
        store._regular(inbox / shard)
    device, hashes, _ = delta.device_snapshot(inbox, serial=serial)
    history_shards = delta._shards(files, delta.SHARDS | {'hashes-cipher.csv'})
    history = delta._parse(history_shards)
    book = root / 'ledger/pruned.json'
    book_hash = _sha(book.read_bytes())
    archived = delta.ledger(book)
    supplied = delta.local_index(inbox / 'AssetBundles')
    aliases = {}
    for source in (history, archived, device, supplied):
        for name in source:
            if aliases.setdefault(name.casefold(), name) != name:
                raise ValueError('清单或目录路径大小写冲突：' + name)
    if not supplied.keys() <= device.keys():
        raise ValueError('输入目录包含设备清单之外的包')
    input_count = len(supplied)
    if only_new:
        # A complete mounted mirror can be large. Restrict decoding to previously unseen
        # ordinary paths. Still check the real local leaf; history is not a disk index.
        excluded = _ALWAYS_EXCLUDED_CATEGORIES + _MISSING_LOCAL_EXCLUDED_CATEGORIES
        supplied = {name: entry for name, entry in supplied.items()
                    if name not in history and name not in archived
                    and name.split('/')[0].casefold() not in excluded}
    if sum(size for _, size in supplied.values()) > MAX_TOTAL:
        raise ValueError('请按批提供不超过 2 GiB 的待处理源包，不需要复制整个游戏')
    report = dict(scope='isolated', only_new=only_new, input_count=input_count,
                  executable=False, checked_serial=serial, manifest=hashes,
                  ledger_sha256=book_hash, supplied=len(supplied), device_count=len(device), items=[])
    with TemporaryDirectory(prefix='asset-shadow-') as tmp, ZipFile(output, 'w') as z:
        work = Path(tmp)
        for sub in ('shadow', 'journal', 'backups', 'staging'):
            (work / sub).mkdir()
        for i, name in enumerate(sorted(supplied)):
            row = _item(name, supplied[name][0], files, device, history, archived, work, z, i)
            report['items'].append(row)
            if output.tell() > MAX_TOTAL:
                raise ValueError('导出体积超过 2 GiB，请拆批')
        if store.pending_transactions(work / 'journal'):
            raise ValueError('隔离事务未完成')
        if (delta._shards(files, set(history_shards)) != history_shards
                or _sha(book.read_bytes()) != book_hash
                or delta.device_snapshot(inbox, serial=serial)[1] != hashes):
            raise ValueError('台账或清单已变化，请重新处理')
        for item in report['items']:
            if 'folder' not in item:
                continue
            prior = _local(files, item['path'])
            if ((_sha(prior) if prior is not None else None) != item['old_sha256']
                    or _sha(_read(supplied[item['path']][0])) != item['new_sha256']):
                raise ValueError('发布前源包或本地基准发生变化：' + item['path'])
        report['exported'] = sum('folder' in item for item in report['items'])
        _write_index(z, report)
    output.seek(0)
    with ZipFile(output) as check:
        if check.testzip() is not None:
            raise ValueError('增量包校验失败')
    output.seek(0)
    return report


def build(root, output, *, serial=None, only_new=False):
    """All-or-nothing publication: caller serves the stream only after success."""
    try:
        return _build(Path(root), output, serial, only_new)
    except Exception as exc:
        output.seek(0)
        output.truncate()
        raise ValueError(f'隔离更新已撤销：{exc}') from exc
