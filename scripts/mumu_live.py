"""Explicit live MuMu check -> private stage -> single-use review -> publish.

No client-supplied filenames are executed. A failed device check never falls back
onto a previous inventory. Only the new transaction endpoint can publish.
"""
import hashlib
import json
import secrets
import shlex
import subprocess
import tempfile
import time
from collections import Counter
from pathlib import Path

from diag import manifest_delta as delta
import isolated_update as isolated
import mumu_approval as approval
import mumu_compare
import mumu_strict_adb as adb
from mumu_safe_plan import (validate_path, _ALWAYS_EXCLUDED_CATEGORIES,
                            _MISSING_LOCAL_EXCLUDED_CATEGORIES)
import paths

REMOTE = '/sdcard/Android/data/com.bilibili.azurlane/files'
MAX_FILES = 500
MAX_BYTES = 512 << 20
TTL = 1800
_VERIFY_BATCH = 24
CHANGED_SCOPES = ('all', 'different', 'delta64', 'delta1k')
CONFIG_SOURCE_PREFIXES = ('sharecfgdata/',)
CONFIG_SOURCE_NAMES = frozenset({'scripts32', 'scripts64', 'dependencies'})


def _is_config_source(name):
    """Opaque game config sources that cannot be semantically compared as UnityFS."""
    return name.startswith(CONFIG_SOURCE_PREFIXES) or name in CONFIG_SOURCE_NAMES


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _digest(obj):
    return _sha(json.dumps(obj, sort_keys=True, separators=(',', ':')).encode())


def _run(argv):
    # CREATE_NO_WINDOW: detached callers (`DETACHED_PROCESS`) have no console; without
    # this every adb/MuMuManager child pops up a visible terminal window on Windows.
    proc = subprocess.run(argv, capture_output=True, timeout=25, check=True,
                          creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    return proc.stdout.decode('utf-8', 'replace')


def instances():
    """MuMuManager returns a single object or a map of instance objects."""
    if not paths.MUMU_ADB or not paths.MUMU_MANAGER:
        raise ValueError('未找到 MuMu 管理器或 ADB，请检查安装路径')
    data = json.loads(_run([paths.MUMU_MANAGER, 'info', '-v', 'all']))
    if not isinstance(data, dict):
        raise ValueError('不能识别 MuMu 实例列表')
    rows = [data] if 'adb_port' in data else data.values()
    found = set()
    for row in rows:
        if not isinstance(row, dict) or row.get('is_android_started') is not True:
            continue
        port = int(row.get('adb_port', 0))
        if 0 < port <= 65535 and row.get('adb_host_ip', '127.0.0.1') == '127.0.0.1':
            found.add(f'127.0.0.1:{port}')
    return sorted(found)


class Device:
    def __init__(self, serial, allow_unlisted=False):
        # Explicit serial + allow_unlisted: tolerate adb-visible instances that MuMuManager
        # does not list (e.g. headless/older MuMu 9 at 127.0.0.1:7555 while the nx_main
        # manager reports no running instance). The caller must pass the serial, so the
        # ambiguity guard for the default empty-serial path is unchanged.
        if allow_unlisted and serial:
            self.serial = serial
            _run([paths.MUMU_ADB, 'connect', serial])
            if self.command(['get-state']).strip() != b'device':
                raise ValueError('模拟器尚未就绪或未授权')
            return
        available = instances()
        if not available:
            raise ValueError('未检测到运行中的 MuMu，请等待 Android 启动完成')
        if not serial and len(available) == 1:
            serial = available[0]
        if serial not in available:
            raise ValueError('请指定当前运行的 MuMu 实例：' + '、'.join(available))
        self.serial = serial
        _run([paths.MUMU_ADB, 'connect', serial])
        if self.command(['get-state']).strip() != b'device':
            raise ValueError('模拟器尚未就绪或未授权')

    def command(self, args):
        return adb._adb(paths.MUMU_ADB, self.serial, args, timeout=120)

    def read(self, rel, maximum):
        path = shlex.quote(REMOTE + '/' + validate_path(rel))
        command = f'test -f {path} && test ! -L {path} && head -c {maximum + 1} {path}'
        data = self.command(['exec-out', command])
        if not data or len(data) > maximum:
            raise ValueError('设备读取失败或长度超限：' + rel)
        return data

    def snapshot(self):
        shards = {s: self.read(s, 11 << 20) for s in sorted(delta.SHARDS)}
        digests = {s: _sha(raw) for s, raw in shards.items()}
        device = delta._parse(shards)
        # The independent filesystem walk must finish, not merely have the same count.
        raw = self.command(['exec-out', 'cd ' + REMOTE +
                            " && find AssetBundles -type f -print0 && printf '__END__'"])
        names = raw.split(b'\0')
        if (names.pop() != b'__END__' or len(names) != len(device)
                or set(names) != {('AssetBundles/' + n).encode() for n in device}):
            raise ValueError('设备实际路径与清单不一致或枚举中断，请等游戏更新完成')
        self.check(digests)
        return device, digests

    def check(self, digests):
        delta._verify_device(self.serial, digests)

    def verify(self, expected):
        # Recheck selected paths in bounded batches before publication, never trust
        # a version stamp alone. Only canonical paths from the verified manifest.
        names = sorted(expected)
        for start in range(0, len(names), _VERIFY_BATCH):
            batch = names[start:start + _VERIFY_BATCH]
            quoted = ' '.join(shlex.quote(validate_path(n)) for n in batch)
            cmd = ('cd ' + REMOTE + ' && for f in ' + quoted + '; do '
                   'test -f "$f" && test ! -L "$f" && sha256sum -- "$f" || exit 1; done')
            response = self.command(['shell', cmd]).decode().splitlines()
            if response != [expected[n] + '  ' + n for n in batch]:
                raise ValueError('设备源包发生变化或哈希响应不完整，请重新检测')


def _thumbnail(png):
    """Optional first-texture preview. Never used to approve or compare content."""
    import base64
    import io
    from PIL import Image
    with Image.open(io.BytesIO(png)) as image:
        image.thumbnail((144, 112))
        stream = io.BytesIO()
        image.save(stream, 'WEBP', quality=74)
    return base64.b64encode(stream.getvalue()).decode('ascii')


def _audio(data):
    """Decode all ACB tracks. Never infer coverage from a successful first track."""
    import io
    import wave
    if (not paths.VGMSTREAM or data[:4] != b'@UTF' or len(data) < 16
            or int.from_bytes(data[4:8], 'big') + 8 != len(data)):
        raise ValueError('ACB 头或解码器无效')
    assets = []
    with tempfile.TemporaryDirectory(prefix='mumu-cue-') as temp:
        source = Path(temp) / 'cue.acb'
        source.write_bytes(data)
        info = json.loads(_run([paths.VGMSTREAM, '-m', '-I', str(source)]))
        total = info['streamInfo']['total'] or 1
        if type(total) is not int or not 1 <= total <= 256:
            raise ValueError('ACB 轨道数量无效')
        size = 0
        for i in range(1, total + 1):
            output = Path(temp) / f'{i}.wav'
            subprocess.run([paths.VGMSTREAM, '-i', '-s', str(i), '-o', str(output), str(source)],
                           capture_output=True, check=True, timeout=60,
                           creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            size += output.stat().st_size
            if size > MAX_BYTES:
                raise ValueError('音频解包超过单包预算')
            raw = output.read_bytes()
            with wave.open(io.BytesIO(raw)) as wav:
                fmt = (wav.getnchannels(), wav.getframerate(), wav.getsampwidth())
                samples = wav.readframes(wav.getnframes())
                if not samples or len(samples) != wav.getnframes() * fmt[0] * fmt[2]:
                    raise ValueError('音频为空或截断')
                digest = _sha(str(fmt).encode() + samples)
            assets.append((('Audio', f'音轨 {i}', digest), 'wav', raw))
    return assets, []


def _baseline(root):
    book = root / 'ledger/pruned.json'
    stamp = _sha(book.read_bytes())
    archived = delta.ledger(book)
    if stamp != _sha(book.read_bytes()):
        raise ValueError('归档台账读取中发生变化')
    source = delta._shards(root / 'files', delta.SHARDS | {'hashes-cipher.csv'})
    import mumu_publish
    installed = {p.removeprefix('AssetBundles/'): v for p, v in mumu_publish.published_hashes(root).items()}
    history_id = _digest([{k: _sha(v) for k, v in source.items()}, installed])
    return archived, delta._parse(source), stamp, history_id, installed


def _select(device, archived, history, local, prefix, changed, installed, progress=None,
            scope='all', allow_config_baseline=False):
    aliases = {}
    for index in (device, archived, history, local, installed):
        for n in index:
            if aliases.setdefault(n.casefold(), n) != n:
                raise ValueError('存在大小写冲突：' + n)
    counts = Counter()
    candidates = []
    for i, name in enumerate(sorted(device)):
        if progress and i % 256 == 0:
            progress('扫描候选', i, len(device), name)
        cat = name.split('/')[0].casefold()
        if name in archived:
            counts['archived_present' if name in local else 'archived'] += 1
        elif cat in _ALWAYS_EXCLUDED_CATEGORIES:
            counts['dorm_present' if name in local else 'dorm'] += 1
        elif name not in local and (name in history or name in installed):
            counts['lost'] += 1
        elif name not in local and cat in _MISSING_LOCAL_EXCLUDED_CATEGORIES:
            counts['excluded'] += 1
        elif not name.startswith(prefix) or (name in local) != changed:
            continue
        else:
            validate_path('AssetBundles/' + name)
            if (changed and name not in installed
                    and not (allow_config_baseline and _is_config_source(name))):
                # Same historic and device hash cannot justify an overwrite. Only
                # a byte-for-byte historical local baseline may be replaced.
                if name not in history or history[name] == device[name]:
                    counts['held'] += 1
                    continue
                if local[name][1] not in (device[name][0], history[name][0]):
                    counts['held'] += 1
                    continue
            size = device[name][0]
            if not 0 < size <= isolated.MAX_BUNDLE:
                counts['oversize'] += 1
                continue
            if changed:
                local_size = local[name][1]
                delta = size - local_size
                if scope == 'delta64' and abs(delta) <= 64:
                    continue
                if scope == 'delta1k' and abs(delta) <= 1024:
                    continue
                if scope == 'different' and local_size == size:
                    known = installed.get(name) or (history[name][1] if name in history else None)
                    if known == device[name][1]:
                        continue
                candidates.append({'path': name, 'size': size, 'local_size': local_size,
                                   'delta': delta})
            else:
                candidates.append({'path': name, 'size': size})
    if progress:
        progress('扫描候选', len(device), len(device))
    return candidates, dict(counts)


class LiveUpdate:
    """One panel process, serialized by the panel lock; nothing resumes on restart."""
    def __init__(self, root, device_factory=Device, *, allow_config_baseline=False):
        self.root = Path(root).resolve()
        self.device_factory = device_factory
        self.allow_config_baseline = bool(allow_config_baseline)
        self.temp = self.review = self.scan = None
        self.progress = ''
        self.meter = {}

    def _measure(self, phase, done=0, total=0, path='', *, received=0, planned=0):
        # The status handler reads this concurrently. Never mutate an exposed dict.
        self.meter = dict(phase=phase, done=done, total=total, unit='包',
                          bytes=received, total_bytes=planned, path=path)

    def _file_progress(self, snapshot):
        self.meter = snapshot

    def _verify(self, remote, expected, *, received=0, planned=0):
        # Match Device.verify's bounded commands, including on fake/offline adapters.
        names = sorted(expected)
        for start in range(0, len(names), _VERIFY_BATCH):
            batch = names[start:start + _VERIFY_BATCH]
            self._measure('核验设备包', start, len(names), batch[0].removeprefix('AssetBundles/'),
                          received=received, planned=planned)
            remote.verify({name: expected[name] for name in batch})
        self._measure('核验设备包', len(names), len(names), received=received, planned=planned)

    def clear(self):
        self.review = self.scan = None
        if self.temp:
            # Publication is already durable: cleanup must not misreport a successful commit.
            self.temp.cleanup()
            self.temp = None

    def check(self, serial='', prefix='', changed=False, scope='all'):
        self.clear()
        if (type(changed) is not bool or not isinstance(prefix, str) or len(prefix) > 256
                or (changed and not prefix) or not isinstance(serial, str)
                or scope not in CHANGED_SCOPES):
            raise ValueError('复核已有包时必须指定类别或前缀，例如 paintingface/')
        self.progress = '核对 MuMu 设备清单和实际路径…'
        self._measure('扫描设备清单')
        remote = self.device_factory(serial)
        device, hashes = remote.snapshot()
        self.progress = '核对归档记录和本地源包…'
        self._measure('扫描归档记录')
        archived, history, ledger_id, history_id, installed = _baseline(self.root)
        self._measure('扫描本地源包')
        local = delta.local_index(self.root / 'files/AssetBundles')
        rows, counts = _select(device, archived, history, local, prefix, changed, installed,
                               progress=self._measure, scope=scope if changed else 'all',
                               allow_config_baseline=self.allow_config_baseline)
        self._measure('复核设备清单')
        remote.check(hashes)
        scan_id = secrets.token_hex(16)
        self.scan = dict(id=scan_id, serial=remote.serial, device=device, hashes=hashes,
                         ledger=ledger_id, history=history_id, rows=rows, changed=changed,
                         scope=scope if changed else 'all', expires=time.monotonic() + TTL)
        return dict(scan_id=scan_id, serial=remote.serial, rows=rows, counts=counts,
                    total=len(device), max_files=MAX_FILES, max_bytes=MAX_BYTES,
                    scope=scope if changed else 'all', changed=changed)

    def _context(self, scan):
        remote = self.device_factory(scan['serial'])
        if remote.serial != scan['serial']:
            raise ValueError('实例已变化')
        remote.check(scan['hashes'])
        _, history, ledger_id, history_id, installed = _baseline(self.root)
        if (ledger_id, history_id) != (scan['ledger'], scan['history']):
            raise ValueError('本地台账或历史清单已变化，请重新检查')
        return remote, history, installed

    def stage(self, scan_id, selected, skip_pixels=False):
        scan = self.scan
        if not scan or scan['id'] != scan_id or time.monotonic() >= scan['expires']:
            raise ValueError('检测已过期，请重新检查')
        if type(skip_pixels) is not bool:
            raise ValueError('差异选项无效')
        if (not isinstance(selected, list) or not 1 <= len(selected) <= MAX_FILES
                or not all(type(i) is int and 0 <= i < len(scan['rows']) for i in selected)
                or len(set(selected)) != len(selected)):
            raise ValueError('选择范围无效或超过单批上限')
        rows = [scan['rows'][i] for i in sorted(selected)]
        planned = sum(row['size'] for row in rows)
        if planned > MAX_BYTES:
            raise ValueError('单批最多 512 MiB，请缩小选择范围')
        self.clear()
        self.temp = tempfile.TemporaryDirectory(prefix='mumu-stage-', ignore_cleanup_errors=True)
        try:
            return self._stage(scan, rows, planned, skip_pixels=skip_pixels)
        except Exception:
            self.clear()
            raise

    def _stage(self, scan, rows, planned, skip_pixels=False):
        folder = Path(self.temp.name)
        received = 0
        self._measure('核验下载环境', planned=planned)
        remote, history, installed = self._context(scan)
        checked, skipped, items, gallery = {}, [], [], []
        thumbs = {}
        outcomes = {}
        total = 0

        def note(name, outcome):
            if scan['changed']:
                outcomes[name] = outcome

        def put(path, content, old=None):
            nonlocal total
            total += len(content)
            if total > (2 << 30):
                raise ValueError('解包后超过 2 GiB，请拆批')
            stage = folder / str(len(items) + len(gallery))
            stage.write_bytes(content)
            row = dict(path=path, stage=str(stage), old=old, new=_sha(content))
            if path.startswith('AssetBundles/'):
                items.append(row)
            else:
                gallery.append(row)

        for i, row in enumerate(rows):
            name, size = row['path'], row['size']
            rel = validate_path('AssetBundles/' + name)
            self.progress = f'核验并暂存 {i+1}/{len(rows)}：{name}'
            self._measure('下载解包', i, len(rows), name, received=received, planned=planned)
            old = isolated._local(self.root / 'files', name)
            if (old is not None) != scan['changed']:
                raise ValueError('本地路径状态已变化：' + name)
            if old is not None:
                if isolated._matches(old, scan['device'][name]):
                    note(name, 'content-identical')
                    skipped.append([name, '已经一致'])
                    continue
                baseline_ok = (_sha(old) == installed[name] if name in installed
                               else isolated._matches(old, history.get(name)))
                if not baseline_ok and not (self.allow_config_baseline and _is_config_source(name)):
                    skipped.append([name, '本地差异保护'])
                    continue
            data = remote.read(rel, size)
            if not isolated._matches(data, scan['device'][name]):
                raise ValueError('设备包与清单不符：' + name)
            received += len(data)
            self._measure('下载解包', i, len(rows), name, received=received, planned=planned)
            checked[rel] = _sha(data)
            if _is_config_source(name):
                # Encrypted/compiled config sources are deliberately not decoded here;
                # replacement still uses device manifest verification, transaction backup
                # and rollback, and downstream config scripts own their format gates.
                note(name, 'raw-content-changed')
                put(rel, data, _sha(old) if old is not None else None)
                row.update(assets=[],
                           status=('替换源包 · 配置源（原样替换）' if old is not None
                                   else '新增源包 · 配置源'),
                           unchecked=['配置源包（原样替换）'])
                continue
            rich = None
            if old is not None and old.startswith(b'UnityFS\0') and data.startswith(b'UnityFS\0'):
                rich = mumu_compare.compare_bytes(old, data, name)
                outcome = rich['outcome']
                note(name, outcome)
                if outcome == 'content-identical':
                    skipped.append([name, '内容一致（重建），不覆盖'])
                    continue
                if outcome in ('same-decoded-partial', 'error'):
                    skipped.append([name, mumu_compare.outcome_label(outcome) + '，保留原件'])
                    continue
                if skip_pixels and outcome == 'texture-pixels-only':
                    skipped.append([name, '仅纹理像素微差（按选项跳过）'])
                    continue
            try:
                decode = _audio if name.startswith('cue/') and name.endswith('.b') else isolated._extract
                fresh, other = decode(data)
                before, previous_other = decode(old) if old is not None else ([], [])
            except Exception as exc:
                if rich is not None and mumu_compare.is_changed(rich['outcome']):
                    fresh, other, before, previous_other = [], ['解包失败：' + type(exc).__name__], [], []
                else:
                    note(name, 'error')
                    skipped.append([name, '解包失败，保留原件：' + type(exc).__name__])
                    continue
            if rich is None:
                if not fresh and (old is not None or not other or 'non-UnityFS' in other):
                    note(name, 'unsupported')
                    skipped.append([name, '没有可验证的 Unity 资源'])
                    continue
                if old is not None:
                    if not before or set(other + previous_other) - {'Sprite'}:
                        note(name, 'unsupported')
                        skipped.append([name, '含未支持的对象类型，不覆盖'])
                        continue
                    if [a[0] for a in fresh] == [a[0] for a in before]:
                        note(name, 'content-identical')
                        skipped.append([name, '纹理/文本相同，不覆盖'])
                        continue
                    note(name, 'other-content-changed')
            put(rel, data, _sha(old) if old is not None else None)
            assets = []
            for j, ((kind, title, digest), ext, payload) in enumerate(fresh):
                if ext == 'png' and name not in thumbs:
                    try:
                        thumbs[name] = _thumbnail(payload)
                    except Exception:
                        # Missing encoder / thumbnail failure cannot change eligibility.
                        thumbs[name] = ''
                dest = f'assets/{i:04d}-{j:04d}.{ext}'
                put(dest, payload)
                assets.append(dict(file=dest, name=title, kind=kind, digest=digest))
            status = ('替换' if assets else '替换源包 · 无独立纹理/文本') if old is not None else ('新增' if assets else '新增源包 · 无独立纹理/文本')
            row.update(assets=assets, status=status, unchecked=other)
        self._measure('下载解包', len(rows), len(rows), received=received, planned=planned)
        self._verify(remote, checked, received=received, planned=planned)
        self._measure('复核设备清单', received=received, planned=planned)
        remote.check(scan['hashes'])
        if not items:
            self.clear()
            return dict(approved=False, paths=[], skipped=skipped, details=[], outcomes=outcomes)
        self._measure('生成审阅清单', received=received, planned=planned)
        exported = [r for r in rows if 'assets' in r]
        details = []
        for entry in exported:
            counts = Counter(asset['kind'] for asset in entry['assets'])
            details.append(dict(path=entry['path'], textures=counts['Texture2D'],
                                texts=counts['TextAsset'], audio=counts['Audio'],
                                other=list(entry['unchecked'])))
        report = dict(items=exported, skipped=skipped, serial=remote.serial, manifest=scan['hashes'],
                      outcomes=outcomes)
        class GalleryWriter:
            def writestr(self, name, text):
                put(name, text.encode('utf-8'))
        isolated._write_index(GalleryWriter(), report, live=True)
        if not items or not gallery:
            raise ValueError('更新计划缺少源包或画廊')
        nonce = secrets.token_hex(16)
        plan_id = self._plan_id(nonce, scan, items, gallery)
        for entry in gallery:
            entry['path'] = 'gallery/' + plan_id + '/' + entry['path']
        token = secrets.token_hex(32)
        intent = self._intent(scan, plan_id, items)
        credential = approval.build_credential(**intent, secret=token, now=int(time.time()), ttl=TTL)
        self.review = dict(id=plan_id, nonce=nonce, scan=scan, items=items, gallery=gallery, credential=credential,
                           expires=time.monotonic() + TTL)
        return dict(plan_id=plan_id, token=token, paths=[x['path'] for x in items],
                    skipped=skipped, changed=scan['changed'], gallery_count=len(gallery)-2,
                    serial=remote.serial, bytes=total, details=details, thumbs=thumbs,
                    outcomes=outcomes)

    @staticmethod
    def _plan_id(nonce, scan, items, gallery, prefix=''):
        return _digest([nonce, scan['serial'], scan['hashes'], scan['ledger'], scan['history'],
                        [(x['path'], x['old'], x['new']) for x in items],
                        [(x['path'].removeprefix(prefix), x['new']) for x in gallery]])

    def _intent(self, scan, plan_id, items):
        return dict(serial=scan['serial'], remote_root=REMOTE, local_root=str(self.root / 'files'),
                    inventory_id=plan_id, pruned_ledger_sha256=scan['ledger'],
                    paths=[x['path'] for x in items], operation='replace_local_from_device')

    def apply(self, plan_id, token, confirm):
        import mumu_publish
        plan = self.review
        if (not plan or plan_id != plan['id'] or confirm != plan_id[:8]
                or time.monotonic() >= plan['expires']):
            raise ValueError('更新批次已失效或确认码不符，请重新检查')
        scan, items = plan['scan'], plan['items']
        if self._plan_id(plan['nonce'], scan, items, plan['gallery'], 'gallery/' + plan_id + '/') != plan_id:
            raise ValueError('暂存计划内容发生变化，请重新检查')
        approval.verify_credential(plan['credential'], secret=token, now=int(time.time()),
                                   **self._intent(scan, plan_id, items))
        self.review = None  # consume before touching either device or publication state
        try:
            self.progress = '发布前重新核对设备、路径及暂存内容…'
            self._measure('核验发布环境')
            remote, _, _ = self._context(scan)
            self._verify(remote, {i['path']: i['new'] for i in items})
            self._measure('复核设备清单')
            remote.check(scan['hashes'])
            self.progress = '正在备份、安装并校验画廊，请勿关闭服务…'
            mumu_publish.publish(self.root, plan_id, items + plan['gallery'], progress=self._file_progress)
            try:
                import mumu_updates_page
                mumu_updates_page.refresh(self.root)
            except Exception:
                pass  # 派生总览页失败不能把已提交的发布误报为失败
            return dict(plan_id=plan_id, count=len(items), gallery_count=len(plan['gallery']) - 2)
        finally:
            self.clear()

    def rollback(self, plan_id):
        import mumu_publish
        self.clear()
        self.progress = '正在恢复上一次更新…'
        result = mumu_publish.rollback(self.root, plan_id, progress=self._file_progress)
        try:
            import mumu_updates_page
            mumu_updates_page.refresh(self.root)
        except Exception:
            pass
        return result
