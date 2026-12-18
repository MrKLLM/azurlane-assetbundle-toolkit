"""本地多文件发布与逆序撤销。调用方负责审批、来源认证及独占所有相关目录。

不连接设备、不改变生产闸。跨进程锁只协调本模块的调用者，不能防止无关进程
在最后一次检查与 replace/unlink 之间改盘（与 mumu_safe_store 同一约束）。
"""
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
import time

import mumu_safe_store as store
from mumu_safe_plan import validate_path

_HEX = re.compile('[0-9a-f]{64}')


def _check(ok, reason):
    if not ok:
        raise ValueError(reason)


def _hex(value):
    return isinstance(value, str) and _HEX.fullmatch(value) is not None


def _exact(parent, name):
    # NTFS 的大小写别名，及大小写敏感目录中的并存别名，都不许归并。
    with os.scandir(parent) as it:
        hits = [e.name for e in it if e.name.casefold() == name.casefold()]
    _check(not hits or hits == [name], '路径大小写冲突：' + name)
    _check(bool(hits) == (not store._absent(parent / name)), '存在路径别名：' + name)
    return bool(hits)


def _dir(base, *parts, create=False):
    store._check_dirs(base)
    for part in parts:
        child = base / part
        if not _exact(base, part):
            if not create:
                return None
            child.mkdir()
            store._flush_directory(base)
        store._check_dirs(child)
        base = child
    return base


def _target(root, rel, create=False):
    *parts, leaf = rel.split('/')
    parent = _dir(root, *parts, create=create)
    if parent is not None and _exact(parent, leaf):
        store._regular(parent / leaf)
    return root / rel


def _map(pid, path):
    _check(isinstance(path, str), '发布路径格式无效')
    if path.startswith('AssetBundles/'):
        validate_path(path)
        return 'files/' + path
    prefix = 'gallery/' + pid + '/'
    _check(path.startswith(prefix), '不允许的发布路径或画廊计划不匹配')
    suffix = path[len(prefix):]
    validate_path('AssetBundles/' + suffix)
    _check(suffix in ('index.html', 'report.json') or
           (suffix.startswith('assets/') and Path(suffix).suffix in ('.png', '.txt', '.wav')),
           '画廊文件不在允许范围内')
    return 'Output/gallery_v2/asset_updates/' + pid + '/' + suffix


def _validate(pid, items, *, staging):
    _check(_hex(pid) and isinstance(items, list) and items, '计划编号或发布清单无效')
    names, leaves = {}, set()
    keys = {'path', 'old', 'new'} | ({'stage'} if staging else set())
    for item in items:
        _check(isinstance(item, dict) and set(item) == keys, '发布项字段无效')
        rel = _map(pid, item['path'])
        old, new = item['old'], item['new']
        _check(_hex(new) and (old is None or _hex(old)) and old != new, '摘要无效或没有变化')
        _check(old is None or rel.startswith('files/'), '画廊只允许新增')
        _check(rel not in leaves, '重复目标：' + rel)
        leaves.add(rel)
        prefix = ''
        for part in rel.split('/'):
            prefix += '/' + part
            _check(names.setdefault(prefix.casefold(), prefix) == prefix, '计划中存在大小写别名')
    for leaf in leaves:
        _check(not any(p.as_posix() in leaves for p in Path(leaf).parents), '文件与目录冲突')


def _encode(data):
    return json.dumps(data, sort_keys=True, separators=(',', ':'), ensure_ascii=True).encode('ascii')


def _write(path, data):
    store._check_dirs(path.parent)
    if _exact(path.parent, path.name):
        store._regular(path)
    fd, tmp = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as f:
            f.write(_encode(data))
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
        store._flush_directory(path.parent)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def _read(path):
    store._check_dirs(path.parent)
    _check(_exact(path.parent, path.name), '缺少事务记录：' + path.name)
    f, _ = store._opened_file(path)
    with f:
        return json.load(f)


@contextmanager
def _locked(root):
    base = _dir(root, '.diag', 'live-updates', create=True)
    path = base / 'publish.lock'
    if _exact(base, path.name):
        store._regular(path)
    with path.open('a+b') as lock:
        store._regular(path)
        lock.seek(0)
        try:
            if os.name == 'nt':
                import msvcrt
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise ValueError('已有发布或回滚正在运行') from exc
        yield base  # 关闭描述符即释放锁，进程崩溃时也不会遗留死锁。


def _stack(base):
    active, high = [], 0
    for folder in base.iterdir():
        if not _hex(folder.name):
            continue
        store._check_dirs(folder)
        if store._absent(folder / 'state.json'):
            # 首次原子状态落盘之前不执行任何安装。损坏的已开始事务不能跳过。
            _check(store._absent(folder / 'forward'), '事务状态丢失：' + folder.name)
            continue
        s = _read(folder / 'state.json')
        _check(s['id'] == folder.name and type(s['seq']) is int and s['seq'] > 0
               and s['phase'] in ('publishing', 'committed', 'undo', 'undone'), '事务状态损坏')
        high = max(high, s['seq'])
        if s['phase'] != 'undone':
            active.append(s)
    active.sort(key=lambda s: s['seq'])
    _check(len({s['seq'] for s in active}) == len(active), '事务顺序冲突')
    return active, high


def _verified_plan(folder, state):
    items = _read(folder / 'plan.json')
    _check(hashlib.sha256(_encode(items)).hexdigest() == state['digest'], '发布清单摘要不符')
    _validate(folder.name, items, staging=False)
    return items


def published_hashes(root: Path) -> dict[str, str]:
    """只读叠加已提交源包摘要；调用方须另验实盘，不代表资产此刻未被修改。"""
    try:
        base = _dir(Path(root).absolute(), '.diag', 'live-updates')
        if base is None:
            return {}
        active, high = _stack(base)
        result = {}
        for state in active:
            if state['phase'] != 'committed':
                continue
            for item in _verified_plan(base / state['id'], state):
                if item['path'].startswith('AssetBundles/'):
                    result[item['path']] = item['new']
        _check(_stack(base) == (active, high), '读取期间发布状态变化')
        return result
    except Exception as exc:
        raise ValueError(f'读取已发布基线失败：{exc}') from exc


def committed(root: Path) -> str | None:
    """只读查询，供并发的画廊请求使用。顶层有未结束事务时不展示旧结果。"""
    try:
        base = _dir(Path(root).absolute(), '.diag', 'live-updates')
        if base is None:
            return None
        active, _ = _stack(base)
        if active and active[-1]['phase'] == 'committed':
            return active[-1]['id']
        return None
    except Exception as exc:
        raise ValueError(f'读取已提交事务失败：{exc}') from exc


def batches(root: Path) -> list[dict]:
    """已提交批次（新→旧），供界面查看与核对；只读，不改变状态。"""
    try:
        root = Path(root).absolute()
        if _dir(root, '.diag', 'live-updates') is None:
            return []
        with _locked(root) as base:
            active, high = _stack(base)
            out = []
            for state in reversed(active):
                if state['phase'] != 'committed':
                    continue
                items = _verified_plan(base / state['id'], state)
                src = [x for x in items if x['path'].startswith('AssetBundles/')]
                gal = [x for x in items if x['path'].startswith('gallery/')]
                folder = base / state['id']
                out.append(dict(id=state['id'], seq=state['seq'],
                                at=time.strftime('%Y-%m-%d %H:%M', time.localtime(folder.stat().st_mtime)),
                                count=len(src), new=sum(x['old'] is None for x in src),
                                replaced=sum(x['old'] is not None for x in src),
                                gallery=max(0, len(gal) - 2),
                                pruned=_exact(folder, 'backups-pruned.json')))
            _check(_stack(base) == (active, high), '读取期间发布状态变化')
            return out
    except Exception as exc:
        raise ValueError(f'读取批次历史失败：{exc}') from exc


def latest(root: Path) -> str | None:
    """返回栈顶事务；中断或未完成回滚的事务须优先处理。"""
    try:
        root = Path(root).absolute()
        if _dir(root, '.diag', 'live-updates') is None:
            return None
        with _locked(root) as base:
            stack, _ = _stack(base)
            return stack[-1]['id'] if stack else None
    except Exception as exc:
        raise ValueError(f'查询可回滚事务失败：{exc}') from exc


def _notify(progress, phase, done, total, path=''):
    """Observers receive a detached snapshot and never participate in the transaction."""
    if progress is None:
        return
    try:
        progress(dict(phase=phase, done=done, total=total, unit='文件',
                      bytes=0, total_bytes=0, path=path))
    except Exception:
        # A disconnected UI must not abort a write or prevent recovery.
        pass


def _preflight(root, pid, items, progress=None):
    _validate(pid, items, staging=True)
    targets, sources, signatures = set(), set(), []
    for i, item in enumerate(items):
        _notify(progress, '发布前核验', i, len(items), item['path'])
        rel = _map(pid, item['path'])
        dst = _target(root, rel)
        targets.add(str(dst).casefold())
        raw = item['stage']
        _check(isinstance(raw, str) and Path(raw).is_absolute(), '暂存路径必须绝对')
        stage = Path(raw)
        _check('..' not in stage.parts and raw in (str(stage), stage.as_posix()), '暂存路径未规范化')
        store._check_dirs(stage.parent)
        if os.name == 'nt':
            # Windows TEMP 常含 8.3 用户目录短名，先排除重解析点再展开父目录。
            # 文件本身不接受短名/大小写别名，也不能将 symlink 解析成其目的地。
            expanded = stage.parent.resolve(strict=True)
            if '~' not in str(stage.parent):
                _check(expanded.parts[1:] == stage.parent.parts[1:], '暂存目录大小写别名')
            stage = expanded / stage.name
            item['stage'] = str(stage)
        validate_path('AssetBundles/' + '/'.join(stage.parts[1:]))
        _check(_exact(stage.parent, stage.name), '暂存文件不存在')
        sources.add(str(stage).casefold())
        digest, sig = store._hash_file(stage)
        _check(digest == item['new'], '暂存文件摘要不符：' + rel)
        if item['old'] is None:
            _check(store._absent(dst), '新增目标已存在：' + rel)
            old_sig = None
        else:
            digest, old_sig = store._hash_file(dst)
            _check(digest == item['old'], '原文件摘要不符：' + rel)
        signatures.append((sig, old_sig))
    _check(not targets.intersection(sources), '暂存文件与发布目标重叠')
    _notify(progress, '发布前核验', len(items), len(items))
    return signatures


def _operations(root, folder, state, items):
    """仅识别本次 store_one 事务。prepared 不等于 installed。"""
    journal = _dir(folder, 'forward')
    if journal is None:
        return []
    store.pending_transactions(journal)  # 校验日志形状、事务状态机和终态摘要
    rows, seen = [], {}
    for event in store.read_journal(journal):
        tid = event['txid']
        if event['event'] == 'prepared':
            item = items[len(rows)]
            rel = _map(folder.name, item['path'])
            _check(event['relative_path'] == rel.split('/', 1)[1] and event['target_path'] == str(root / rel)
                   and event['expected_old_sha256'] == item['old']
                   and event['expected_new_sha256'] == item['new'], '安装日志与清单冲突')
            row = dict(item=item, rel=rel, tid=tid, installed=False)
            rows.append(row)
            seen[tid] = row
        elif event['event'] == 'installed':
            seen[tid]['installed'] = True
    # store_one 可在替换完成后、终态日志写入前返回 installed=True。
    # 仅接受来自当次调用的确切事务号，不以“目标内容碰巧相同”猜测所有权。
    if not store._absent(folder / 'installed-tail.json'):
        tail = _read(folder / 'installed-tail.json')
        _check(rows and tail == {'txid': rows[-1]['tid'], 'plan': state['digest']},
               '末项安装凭证与事务不符')
        rows[-1]['installed'] = True
    if state['phase'] == 'committed':
        _check(len(rows) == len(items) and all(x['installed'] for x in rows), '已完成事务日志不完整')
    return rows


def _inspect(root, folder, row, retry):
    item, rel = row['item'], row['rel']
    dst = _target(root, rel)
    value, identity = (None, None) if store._absent(dst) else store._hash_file(dst)
    if (retry or not row['installed']) and value == item['old']:
        return None
    _check(row['installed'], '安装在终态记录前中断，归属不明，保留现场：' + rel)
    _check(value == item['new'], '目标已被第三方更改，拒绝撤销：' + rel)
    backup = None
    if item['old'] is not None:
        backup = folder / 'backups' / ('backup-' + row['tid'] + '.bin')
        store._check_dirs(backup.parent)
        _check(store._hash_file(backup)[0] == item['old'], '原件备份损坏：' + rel)
    return dst, identity, backup


def _undo(root, folder, state, automatic=False, progress=None):
    phase = '自动回滚' if automatic else '回滚'
    _notify(progress, phase + '准备', 0, 0)
    items = _verified_plan(folder, state)
    rows = _operations(root, folder, state, items)
    retry = state['phase'] == 'undo'
    if not automatic:
        # 手动回滚先全量验证，避免后面的冲突导致前面的文件白白撤销。
        for i, row in enumerate(rows):
            _notify(progress, '回滚前核验', i, len(rows), row['item']['path'])
            _inspect(root, folder, row, retry)
        _notify(progress, '回滚前核验', len(rows), len(rows))
    state = dict(state, phase='undo')
    _write(folder / 'state.json', state)
    errors = []
    for i, row in enumerate(reversed(rows)):
        # Count verified/restored rows only, not previous failed attempts.
        _notify(progress, phase, i - len(errors), len(rows), row['item']['path'])
        try:
            check = _inspect(root, folder, row, retry)
            if check is None:
                continue
            dst, identity, backup = check
            item = row['item']
            store._check_target(dst, item['new'], identity)
            if backup is None:
                dst.unlink()
                store._flush_directory(dst.parent)
                _check(store._absent(dst), '撤销后目标重新出现')
            else:
                branch, name = row['rel'].split('/', 1)
                result = store.store_one(target_root=root / branch, backup_dir=folder / 'backups',
                                         journal_dir=folder / 'reverse', relative_path=name,
                                         staging_file=backup, expected_old_sha256=item['new'],
                                         expected_new_sha256=item['old'])
                _check(result['ok'], '恢复失败：' + result['code'])
                store._check_target(dst, item['old'], None)
        except Exception as exc:
            errors.append(f"{row['rel']}: {exc}")
    _check(not errors, '；'.join(errors))
    _write(folder / 'state.json', dict(state, phase='undone'))
    _notify(progress, phase, len(rows), len(rows))
    return {'ok': True, 'plan_id': folder.name, 'count': sum(r['installed'] for r in rows)}


def rollback(root: Path, plan_id: str, progress=None) -> dict:
    """Restore the latest batch; optional progress(snapshot) is observational only."""
    try:
        _notify(progress, '读取回滚记录', 0, 0)
        _check(_hex(plan_id), '计划编号无效')
        root = Path(root).absolute()
        with _locked(root) as base:
            active, _ = _stack(base)
            _check(active and active[-1]['id'] == plan_id, '不是最新事务、已撤销或不存在')
            if _exact(base / plan_id, 'backups-pruned.json'):
                raise ValueError('该批次旧备份已按保留策略回收，仅保留历史记录，不能再撤销')
            return _undo(root, base / plan_id, active[-1], progress=progress)
    except Exception as exc:
        raise ValueError(f'回滚未完成，请保留日志和备份：{exc}') from exc


def _dir_stats(path):
    files = size = 0
    for base, _, names in os.walk(path):
        for name in names:
            files += 1
            try:
                size += os.path.getsize(os.path.join(base, name))
            except OSError:
                pass
    return files, size


def prune_old_backups(root: Path, *, keep_latest=1, grace_seconds=72 * 3600,
                      dry_run=True, now=None) -> dict:
    """回收旧批次的 backups/；plan/state/forward/reverse 全部保留，最新批永不回收。

    被回收批次写入 backups-pruned.json，rollback 会明确拒绝（旧批次仅历史，不可回滚）。
    """
    root = Path(root).absolute()
    try:
        if _dir(root, '.diag', 'live-updates') is None:
            return dict(blocked='', entries=[], files=0, bytes=0, dry_run=dry_run, kept=0)
        with _locked(root) as base:
            active, _ = _stack(base)
            if any(s['phase'] != 'committed' for s in active):
                return dict(blocked='有中断事务未处理，暂不回收旧备份', entries=[],
                            files=0, bytes=0, dry_run=dry_run, kept=0)
            states = list(active)
            seen = {s['id'] for s in states}
            for folder in base.iterdir():
                if not _hex(folder.name) or folder.name in seen or not folder.is_dir():
                    continue
                if store._absent(folder / 'state.json'):
                    continue
                s = _read(folder / 'state.json')
                _check(s.get('id') == folder.name and s.get('phase') == 'undone', '事务状态损坏')
                states.append(s)
            committed = [s for s in states if s['phase'] == 'committed']
            keep = {s['id'] for s in committed[-keep_latest:]} if keep_latest > 0 else set()
            now = time.time() if now is None else float(now)
            entries = []
            for state in sorted(states, key=lambda s: (s['seq'], s['id'])):
                pid = state['id']
                if pid in keep:
                    continue
                folder = base / pid
                if _exact(folder, 'backups-pruned.json'):
                    continue
                if not _exact(folder, 'backups'):
                    continue
                files, size = _dir_stats(folder / 'backups')
                if files == 0:
                    continue
                mtime = (folder / 'state.json').stat().st_mtime
                if now - mtime < grace_seconds:
                    continue
                entries.append(dict(id=pid, seq=state['seq'], phase=state['phase'],
                                    at=time.strftime('%Y-%m-%d %H:%M', time.localtime(mtime)),
                                    files=files, bytes=size))
            if not dry_run and entries:
                events = []
                for entry in entries:
                    folder = base / entry['id']
                    backup_dir = folder / 'backups'
                    files, size = _dir_stats(backup_dir)
                    shutil.rmtree(backup_dir)
                    store._flush_directory(folder)
                    _write(folder / 'backups-pruned.json',
                           dict(schema=1, plan_id=entry['id'], seq=entry['seq'],
                                phase=entry['phase'], pruned_at=time.time(),
                                files=files, bytes=size,
                                kept=['plan.json', 'state.json', 'forward', 'reverse']))
                    entry['files'], entry['bytes'] = files, size
                    events.append(dict(at=time.strftime('%Y-%m-%d %H:%M', time.localtime()),
                                       plan_id=entry['id'], seq=entry['seq'],
                                       phase=entry['phase'], files=files, bytes=size))
                ledger = root / '.diag' / 'live-updates-pruned.json'
                try:
                    doc = json.loads(ledger.read_text(encoding='utf-8')) if ledger.exists() else {}
                except Exception:
                    doc = {}
                if not (isinstance(doc, dict) and doc.get('schema') == 1
                        and isinstance(doc.get('events'), list)):
                    doc = dict(schema=1, events=[])
                doc['events'] = list(doc['events']) + events
                _write(ledger, doc)
            return dict(blocked='', entries=entries,
                        files=sum(e['files'] for e in entries),
                        bytes=sum(e['bytes'] for e in entries),
                        dry_run=dry_run, kept=len(keep))
    except Exception as exc:
        raise ValueError(f'回收旧备份失败：{exc}') from exc


def retention_report(root: Path, *, grace_seconds=72 * 3600, now=None) -> dict:
    return prune_old_backups(root, keep_latest=1, grace_seconds=grace_seconds,
                             dry_run=True, now=now)


def publish(root: Path, plan_id: str, items: list[dict], progress=None) -> dict:
    """一次性发布；可选 progress(snapshot) 仅观察进度，不参与事务。"""
    try:
        _notify(progress, '准备发布', 0, 0)
        _check(_hex(plan_id), '计划编号无效')
        root = Path(root).absolute()
        _check(isinstance(items, list), '发布项必须为列表')
        items = [dict(x) if isinstance(x, dict) else x for x in items]
        with _locked(root) as base:
            active, high = _stack(base)
            _check(not active or active[-1]['phase'] == 'committed', '先回滚上次中断事务')
            _check(not _exact(base, plan_id), '计划已使用，禁止重放')
            signatures = _preflight(root, plan_id, items, progress)
            folder = base / plan_id
            folder.mkdir()
            store._flush_directory(base)
            plan = [{k: item[k] for k in ('path', 'old', 'new')} for item in items]
            _write(folder / 'plan.json', plan)
            state = dict(id=plan_id, seq=high + 1, phase='publishing',
                         digest=hashlib.sha256(_encode(plan)).hexdigest())
            _write(folder / 'state.json', state)
            try:
                for sub in ('backups', 'reverse', 'forward'):
                    _dir(folder, sub, create=True)
                for i, (item, (stage_sig, old_sig)) in enumerate(zip(items, signatures)):
                    _notify(progress, '发布', i, len(items), item['path'])
                    rel = _map(plan_id, item['path'])
                    dst = _target(root, rel, create=True)
                    stage = Path(item['stage'])
                    store._check_dirs(stage.parent)
                    store._check_target(stage, item['new'], stage_sig)
                    store._check_target(dst, item['old'], old_sig)
                    branch, name = rel.split('/', 1)
                    result = store.store_one(target_root=root / branch, backup_dir=folder / 'backups',
                                             journal_dir=folder / 'forward', relative_path=name,
                                             staging_file=stage, expected_old_sha256=item['old'],
                                             expected_new_sha256=item['new'])
                    if not result['ok'] and result.get('installed'):
                        _write(folder / 'installed-tail.json', {'txid': result['txid'], 'plan': state['digest']})
                    _check(result['ok'] and result['installed'], f"{rel} 安装失败：{result['code']}")
                    store._check_target(dst, item['new'], None)
                _notify(progress, '发布', len(items), len(items))
                _notify(progress, '核验安装日志', 0, 0)
                rows = _operations(root, folder, dict(state, phase='committed'), plan)
                _check(len(rows) == len(items), '安装记录缺失')
                for i, row in enumerate(rows):
                    _notify(progress, '发布后核验', i, len(rows), row['item']['path'])
                    _inspect(root, folder, row, False)
                _write(folder / 'state.json', dict(state, phase='committed'))
                _notify(progress, '发布后核验', len(rows), len(rows))
                return {'ok': True, 'plan_id': plan_id, 'count': len(items)}
            except Exception as exc:
                try:
                    _undo(root, folder, state, automatic=True, progress=progress)
                except Exception as undo_exc:
                    raise ValueError(f'发布失败：{exc}；自动回滚未完成，请保留现场：{undo_exc}') from exc
                raise ValueError(f'发布失败：{exc}；已自动回滚') from exc
    except Exception as exc:
        if isinstance(exc, ValueError) and str(exc).startswith('发布失败：'):
            raise
        raise ValueError(f'发布检查失败，未改目标，无需回滚：{exc}') from exc
