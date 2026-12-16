# -*- coding: utf-8 -*-
"""Controlled local full-main-gallery rebuild after source/config live updates.

Phases:
  --phase export  : prep backups/archive, deps, bg export, staged paintings/spine/live2d, meta
  --phase publish : painting review/swap-in, promote Spine/Live2D, audio, bgm, labels,
                    CG export, thumbnails/words/index/deploy and WF-16 regression
  --phase all     : both phases in order
Stages are checkpointed in .diag/rebuild-gallery/state.json; long staging loops checkpoint
per batch/model so a crashed process can be resumed safely. Live writes remain backed up
under Output/_OLD_bak/pre_rebuild_20261215/ and per-stem pipeline backups.
"""
import argparse
import glob
import json
import os
import re
import shutil
import sys
import time
import subprocess
from pathlib import Path

sys.stdout.reconfigure(encoding='utf-8', errors='replace')
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'scripts'))
import update_pipeline as up  # noqa: E402

WORK = Path(up.WORK)
OUT = Path(up.OUT)
AB = Path(up.AB)
PY = sys.executable
STATE_DIR = ROOT / '.diag' / 'rebuild-gallery'
STATE_PATH = STATE_DIR / 'state.json'
BACKUP_ROOT = OUT / '_OLD_bak' / 'pre_rebuild_20261215'
PNG_IEND = b'\x00\x00\x00\x00IEND\xaeB`\x82'


def log(msg):
    print(f'[{time.strftime("%H:%M:%S")}] {msg}', flush=True)


def load_state():
    if STATE_PATH.is_file():
        return json.loads(STATE_PATH.read_text(encoding='utf-8'))
    return {'version': 1, 'stages': {}, 'progress': {}}


def save_state(st):
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    tmp = STATE_PATH.with_suffix('.json.tmp')
    tmp.write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding='utf-8')
    os.replace(tmp, STATE_PATH)


def mark(st, key, detail=''):
    st.setdefault('stages', {})[key] = {'done': True, 'at': time.strftime('%Y-%m-%d %H:%M:%S'),
                                      'detail': detail}
    save_state(st)


def done(st, key):
    return bool((st.get('stages') or {}).get(key, {}).get('done'))


def verify_png(path):
    p = Path(path)
    if not p.is_file() or p.stat().st_size < 32:
        return False
    with p.open('rb') as f:
        f.seek(-12, os.SEEK_END)
        return f.read(12) == PNG_IEND


def _copy_tree_marked(src, dst, marker='_BACKUP_DONE', ignore=None):
    src, dst = Path(src), Path(dst)
    mark_file = dst / marker
    if mark_file.is_file():
        return
    if dst.exists():
        shutil.rmtree(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    if src.is_dir():
        shutil.copytree(src, dst, ignore=ignore)
    else:
        shutil.copy2(src, dst)
    mark_file.write_text(time.strftime('%Y-%m-%d %H:%M:%S'), encoding='utf-8')


def stage_prep(st):
    log('prep: archiving old staging and backing up outputs/inputs')
    for name in ('inputs/gamecfg',):
        src = ROOT / name
        dst = BACKUP_ROOT / Path(name).name
        if not (dst / '_backup_sha256.json').is_file():
            if dst.exists():
                shutil.rmtree(dst)
            shutil.copytree(src, dst)
            import hashlib
            hashes = {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                      for p in sorted(dst.iterdir()) if p.is_file()}
            (dst / '_backup_sha256.json').write_text(
                json.dumps(hashes, ensure_ascii=False, indent=1), encoding='utf-8')
    for rel in ('ship_meta.json', 'dependency_manifest.json'):
        src = OUT / rel
        if src.is_file():
            dst = BACKUP_ROOT / rel
            if not dst.is_file():
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dst)
    for name in ('Raw', 'Audio', 'CG_v2'):
        log(f'prep: backup Output/{name} -> {BACKUP_ROOT / name}')
        _copy_tree_marked(OUT / name, BACKUP_ROOT / name)
    log('prep: backup Output/gallery_v2 (excluding asset_updates)')
    _copy_tree_marked(OUT / 'gallery_v2', BACKUP_ROOT / 'gallery_v2',
                      ignore=shutil.ignore_patterns('asset_updates'))
    arch = WORK / 'archive' / 'pre_rebuild_20261215'
    arch.mkdir(parents=True, exist_ok=True)
    for name in ('Paintings_v2', 'Spine_v2', 'Live2D'):
        src = WORK / name
        if src.exists():
            dst = arch / name
            if dst.exists():
                shutil.rmtree(dst)
            shutil.move(str(src), str(dst))
        (WORK / name).mkdir(parents=True, exist_ok=True)
    mark(st, 'prep', f'backup={BACKUP_ROOT}')


def stage_deps(st):
    log('deps: regenerate official dependency manifest')
    ok = up.st_deps({'deps'})
    if not ok:
        # The game's new dependency table can drop entries for old packages that were
        # intentionally archived by the local-only cleanup. Accept only that proven case;
        # any other loss still stops the rebuild.
        tmp = WORK / 'dependency_manifest.json'
        old_p = OUT / 'dependency_manifest.json'
        arc_p = OUT / '_OLD_bak' / 'old_local_only_20261215.manifest.json'
        if not tmp.is_file() or not old_p.is_file() or not arc_p.is_file():
            raise RuntimeError('deps stage failed: ' + json.dumps(up.RESULTS.get('deps'), ensure_ascii=False))
        old = json.loads(old_p.read_text(encoding='utf-8'))
        new = json.loads(tmp.read_text(encoding='utf-8'))
        fatal, benign = up.deps_classify(old, new)
        archived = {x['path'] for x in json.loads(arc_p.read_text(encoding='utf-8'))['candidates']}
        not_ok = [k for k in fatal if k not in archived or (AB / k).exists()]
        if not fatal or not_ok:
            raise RuntimeError('deps stage failed: ' + json.dumps(up.RESULTS.get('deps'), ensure_ascii=False))
        shutil.copy2(old_p, WORK / 'dependency_manifest.prev.json')
        shutil.copy2(tmp, old_p)
        detail = (f'已换入：旧 {len(old)} → 新 {len(new)}；丢失 {len(fatal)} 个消费项均为 2026-12-15 '
                  f'本地独有归档清单内且本地不存在：{fatal}')
        mark(st, 'deps', detail)
        log('deps: ' + detail)
        return
    mark(st, 'deps', (up.RESULTS.get('deps') or {}).get('detail', ''))


def stage_bg(st):
    log('bg: export all background target images to Output/Raw')
    ok = up.st_bg_export({'bg'}, True)
    if not ok:
        raise RuntimeError('bg stage failed: ' + json.dumps(up.RESULTS.get('bg'), ensure_ascii=False))
    mark(st, 'bg', (up.RESULTS.get('bg') or {}).get('detail', ''))


def stage_paintings(st):
    import run_v2_full as rv
    tgt = WORK / 'Paintings_v2'
    tgt.mkdir(parents=True, exist_ok=True)
    targets = rv.baseline_targets()
    done_set = set(st.setdefault('progress', {}).get('paintings_done', []))
    pending = [s for s in targets if s not in done_set]
    workers = max(1, min(4, int(os.environ.get('AL_REBUILD_PAINT_WORKERS', '2'))))
    log(f'paintings: targets={len(targets)} done={len(done_set)} pending={len(pending)} workers={workers}')
    batches = [pending[i:i + 50] for i in range(0, len(pending), 50)]

    plog_dir = STATE_DIR / 'paintlogs'
    plog_dir.mkdir(parents=True, exist_ok=True)
    queue = list(batches)
    running = {}
    while queue or running:
        while queue and len(running) < workers:
            batch = queue.pop(0)
            lf = open(plog_dir / f'{len(done_set)}_{batch[0]}.log', 'w', encoding='utf-8')
            proc = subprocess.Popen([PY, 'scripts/compose_paintings_v2.py'] + batch + ['--out', str(tgt)],
                                    cwd=str(ROOT), env=up.ENV, stdout=lf, stderr=subprocess.STDOUT)
            running[proc] = (batch, lf)
        finished = [p for p in running if p.poll() is not None]
        if not finished:
            time.sleep(1)
            continue
        for proc in finished:
            batch, lf = running.pop(proc)
            rc = proc.returncode
            lf.close()
            log_path = lf.name
            so = ''
            try:
                so = Path(log_path).read_text(encoding='utf-8', errors='replace')
            except OSError:
                pass
            m = re.search(r'完成\s*(\d+)，失败\s*(\d+)', so)
            failed = []
            if rc or not m:
                failed = list(batch)
                fail_note = f'batch rc={rc} missing summary: {so[-300:]}'
            else:
                failed = re.findall(r'^\s*✗\s+([^:\s]+)\s*:', so, re.M)
                fail_note = ''
            failed_set = set(failed)
            ok_batch = [s for s in batch if s not in failed_set]
            bad = [s for s in ok_batch if not verify_png(tgt / (s + '.png'))]
            if bad:
                failed_set.update(bad)
                ok_batch = [s for s in ok_batch if s not in failed_set]
                fail_note = (fail_note + ' invalid png: ' + ', '.join(bad[:10])).strip()
            done_set.update(ok_batch)
            fail_rec = st['progress'].setdefault('paintings_failed', {})
            for s in sorted(failed_set):
                fail_rec[s] = fail_note or 'compose failed'
            for s in ok_batch:
                fail_rec.pop(s, None)
            st['progress']['paintings_failed'] = fail_rec
            st['progress']['paintings_done'] = sorted(done_set)
            save_state(st)
            log(f'paintings: {len(done_set)}/{len(targets)} staged; failed={len(fail_rec)}')
    missing = [s for s in targets if not verify_png(tgt / (s + '.png'))]
    if missing:
        raise RuntimeError('paintings missing/invalid at end: ' + ', '.join(missing[:20]))
    mark(st, 'paintings', f'{len(targets)} stems staged')


def stage_spine(st):
    d = AB / 'spinepainting'
    names = sorted(f for f in os.listdir(d)
                   if (d / f).is_file() and not f.endswith('_res'))
    tgt = WORK / 'Spine_v2'
    tgt.mkdir(parents=True, exist_ok=True)
    done_set = set(st.setdefault('progress', {}).get('spine_done', []))
    pending = [n for n in names if n not in done_set]
    log(f'spine: names={len(names)} done={len(done_set)} pending={len(pending)}')
    for i in range(0, len(pending), 25):
        batch = pending[i:i + 25]
        rc, so, se = up.run([PY, 'scripts/extract_spine_v2.py'] + batch + ['--out', str(tgt)],
                            timeout=3600, echo=['成功', '失败', '✗'])
        fails = [l for l in (so or '').splitlines() if l.startswith('✗')]
        failed_names = set()
        for l in fails:
            m = re.match(r'✗\s+([^:\s]+)\s*:', l)
            if m:
                failed_names.add(m.group(1))
        if rc and not failed_names:
            failed_names = set(batch)
        ok_batch = [n for n in batch if n not in failed_names and (tgt / n).is_dir()]
        failed_names.update(n for n in batch if n not in ok_batch)
        done_set.update(ok_batch)
        fail_rec = st.setdefault('progress', {}).setdefault('spine_failed', {})
        for n in sorted(failed_names):
            fail_rec[n] = (fails[:1] or [f'rc={rc}'])[0][:200]
        for n in ok_batch:
            fail_rec.pop(n, None)
        st['progress']['spine_failed'] = fail_rec
        st['progress']['spine_done'] = sorted(done_set)
        save_state(st)
        log(f'spine: {len(done_set)}/{len(names)} extracted; failed={len(fail_rec)}')
    ok_names = [n for n in names if n in done_set]
    rc, so, se = up.run([PY, 'scripts/extract_spine_v2.py', '--parts-only'] + ok_names
                        + ['--out', str(tgt)], timeout=1800, echo=['成功', '失败'])
    missing = [n for n in names if not (tgt / n / 'parts.json').is_file()]
    if rc or missing:
        raise RuntimeError(f'spine parts failed rc={rc} missing={missing[:10]}')
    mark(st, 'spine', f'{len(names)} dirs staged')


def stage_live2d(st):
    src = AB / 'live2d'
    models = sorted(os.listdir(src))
    tgt = WORK / 'Live2D'
    tgt.mkdir(parents=True, exist_ok=True)
    done_set = set(st.setdefault('progress', {}).get('live2d_done', []))
    pending = [m for m in models if m not in done_set]
    log(f'live2d: models={len(models)} done={len(done_set)} pending={len(pending)}')
    old_env = dict(up.ENV)
    up.ENV['L2D_MOTION_LINEAR'] = '1'
    up.ENV['L2D_MOTION_EMIT_CONST'] = '1'
    os.environ['L2D_MOTION_LINEAR'] = '1'
    os.environ['L2D_MOTION_EMIT_CONST'] = '1'
    try:
        for m in pending:
            md = tgt / m
            if md.exists():
                shutil.rmtree(md)
            rc, so, se = up.run([PY, 'scripts/reconstruct_live2d.py', '--name', m,
                                 '--out', str(tgt)], timeout=1800, echo=['完成', '失败'])
            if rc or not (tgt / m).is_dir():
                raise RuntimeError(f'reconstruct_live2d failed {m} rc={rc} {(so or se)[-400:]}')
            rc2, so2, se2 = up.run([PY, 'scripts/extract_motions.py', '--name', m,
                                    '--out', str(tgt)], timeout=1800, echo=['SUMMARY', '失败'])
            summ = re.findall(r'\[SUMMARY\] 模型 (\d+)/(\d+) 处理完', so2 or '')
            # extract_motions exits 1 when a clip has zero curves (e.g. empty `effect`);
            # the existing production gate accepts the complete [SUMMARY] line and omits
            # such clips, matching old Output/Live2D. Only missing/truncated summary fails.
            if rc2 not in (0, 1) or not summ or summ[-1][0] != summ[-1][1]:
                raise RuntimeError(f'extract_motions failed {m} rc={rc2} summ={summ} {(so2 or se2)[-400:]}')
            done_set.add(m)
            st['progress']['live2d_done'] = sorted(done_set)
            save_state(st)
            log(f'live2d: {len(done_set)}/{len(models)} done ({m})')
        up.ENV['L2D_OUT_DIR'] = str(tgt)
        os.environ['L2D_OUT_DIR'] = str(tgt)
        rc, so, se = up.run([PY, 'scripts/fix_model3.py'], timeout=1800)
        if rc:
            raise RuntimeError(f'fix_model3 failed rc={rc}: {(so or se)[-500:]}')
        gates = {}
        for name, argv in (('texorder', ['scripts/diag/l2d_texorder_check.py']),
                           ('tex_completeness', ['scripts/diag/l2d_tex_completeness.py']),
                           ('motion_audit', ['scripts/diag/l2d_motion_audit.py'])):
            rcg, sog, seg = up.run([PY] + argv, timeout=3600, echo=['shell', 'misassign', 'missing', '升序'])
            gates[name] = rcg
        if gates.get('texorder') != 0 or gates.get('tex_completeness') != 0:
            raise RuntimeError('live2d gates red: ' + json.dumps(gates))
        mark(st, 'live2d', f'{len(models)} models staged; gates={gates}')
    finally:
        up.ENV.clear()
        up.ENV.update(old_env)
        for k in ('L2D_OUT_DIR', 'L2D_MOTION_LINEAR', 'L2D_MOTION_EMIT_CONST'):
            os.environ.pop(k, None) if k not in old_env else os.environ.__setitem__(k, old_env[k])


def stage_meta(st):
    log('meta: rebuild ship_meta after staged paintings/spine/live2d')
    ok = up.st_meta({'meta'})
    if not ok:
        raise RuntimeError('meta stage failed: ' + json.dumps(up.RESULTS.get('meta'), ensure_ascii=False))
    mark(st, 'meta', (up.RESULTS.get('meta') or {}).get('detail', ''))


def stage_review(st):
    log('review: compare staged Paintings_v2 against live')
    ok = up.st_review()
    if not ok:
        raise RuntimeError('review failed')
    detail = (up.RESULTS.get('review') or {}).get('detail', '')
    mark(st, 'review', detail)


def stage_swap_in(st):
    log('swap_in: backup and replace changed paintings')
    ok = up.st_swapin({'swap-in'})
    if not ok:
        raise RuntimeError('swap-in failed: ' + json.dumps(up.RESULTS.get('swap-in'), ensure_ascii=False))
    mark(st, 'swap_in', (up.RESULTS.get('swap-in') or {}).get('detail', ''))


def stage_promote(st):
    log('promote: staged Spine_v2 / Live2D -> Output with per-stem backups')
    sroot = WORK / 'Spine_v2'
    stems = sorted(d.name for d in sroot.iterdir() if d.is_dir())
    copied, replaced, skipped, failed, notes, bak = up.promote_staged('Spine_v2', stems)
    log(f'spine promote: added={copied} replaced={replaced} skipped={skipped} failed={failed} bak={bak}')
    if failed:
        raise RuntimeError('spine promote failed: ' + '; '.join(notes[:5]))
    lroot = WORK / 'Live2D'
    lstems = sorted(d.name for d in lroot.iterdir() if d.is_dir())
    copied2, replaced2, skipped2, failed2, notes2, bak2 = up.promote_staged('Live2D', lstems)
    log(f'live2d promote: added={copied2} replaced={replaced2} skipped={skipped2} failed={failed2} bak={bak2}')
    if failed2:
        raise RuntimeError('live2d promote failed: ' + '; '.join(notes2[:5]))
    mark(st, 'promote', json.dumps({'spine': [copied, replaced, skipped, failed, str(bak)],
                                     'live2d': [copied2, replaced2, skipped2, failed2, str(bak2)]},
                                    ensure_ascii=False))


def stage_audio(st):
    log('audio: decode CV voice updates and audits')
    ok = up.st_audio({'audio'})
    if not ok:
        raise RuntimeError('audio stage failed: ' + json.dumps(up.RESULTS.get('audio'), ensure_ascii=False))
    mark(st, 'audio', (up.RESULTS.get('audio') or {}).get('detail', ''))


def stage_bgm(st):
    log('bgm: decode new BGM cues to FLAC')
    ok = up.st_bgm({'bgm'}, True)
    if not ok:
        raise RuntimeError('bgm stage failed: ' + json.dumps(up.RESULTS.get('bgm'), ensure_ascii=False))
    mark(st, 'bgm', (up.RESULTS.get('bgm') or {}).get('detail', ''))


def stage_bg_labels_inputs(st):
    log('bg_labels_inputs: refresh bg scene refs (49) and root labels (50)')
    for script in ('tools/sharecfg_re/49_publish_bg_scene.py',
                   'tools/sharecfg_re/50_publish_bg_roots.py'):
        rc, so, se = up.run([PY, script], timeout=1800, echo=['闸门', 'WRITE', 'FAIL'])
        if rc:
            raise RuntimeError(f'{script} failed rc={rc}: {(so or se)[-600:]}')
    mark(st, 'bg_labels_inputs', '49/50 published')


def stage_labels(st):
    log('labels: rebuild bg_meta/bgm.json and bg thumbnails')
    ok = up.st_labels({'labels'}, True)
    if not ok:
        raise RuntimeError('labels stage failed: ' + json.dumps(up.RESULTS.get('labels'), ensure_ascii=False))
    mark(st, 'labels', (up.RESULTS.get('labels') or {}).get('detail', ''))


def stage_index_pre_cg(st):
    log('index_pre_cg: rebuild gallery index for CG export input')
    rc, so, se = up.run([PY, 'scripts/build_gallery_index.py'], timeout=1800, echo=['DONE'])
    if rc or 'DONE' not in (so or ''):
        raise RuntimeError(f'build_gallery_index failed rc={rc}: {(so or se)[-600:]}')
    mark(st, 'index_pre_cg', 'DONE')


def stage_cg(st):
    log('cg: full Spine CG export (needs 8777 gallery server)')
    if not up.gallery_reachable():
        raise RuntimeError('gallery server 8777 unreachable; start it before CG export')
    rc, so, se = up.run([PY, 'scripts/diag/run_cg_export.py', '--size', '2400',
                         '--extra', 'animFrame=1', '--redo'], timeout=7200,
                        echo=['全部结束', '完成', '失败'])
    txt = (so or '') + '\n' + (se or '')
    m = re.search(r'完成(\d+) 跳过(\d+) 失败(\d+)', txt)
    if not m:
        raise RuntimeError(f'cg missing summary rc={rc}: {txt[-800:]}')
    ok_n, skip_n, fail_n = map(int, m.groups())
    if rc or fail_n or ok_n <= 0:
        raise RuntimeError(f'cg failed rc={rc} ok={ok_n} skip={skip_n} fail={fail_n}: {txt[-800:]}')
    mark(st, 'cg', f'ok={ok_n} skip={skip_n} fail={fail_n}')


def stage_derive(st):
    log('derive: thumbs, skin words, gallery index, deploy')
    chg_path = WORK / 'changed_paintings.txt'
    chg = [l.strip() for l in chg_path.read_text(encoding='utf-8').splitlines() if l.strip()] \
        if chg_path.is_file() else []
    thumbs = OUT / 'gallery_v2' / 'thumbs'
    removed = 0
    for s in chg:
        p = thumbs / f'{s}.webp'
        if p.is_file():
            p.unlink(); removed += 1
    for p in thumbs.glob('*_cg.webp'):
        p.unlink(); removed += 1
    log(f'derive: removed {removed} stale thumbnails (changed paintings + all CG thumbs)')
    rc, so, se = up.run([PY, 'scripts/make_thumbs.py'], timeout=3600, echo=['完成'])
    m = re.search(r'完成 ok=(\d+) skip=(\d+) err=(\d+)', so or '')
    if rc or not m or int(m.group(3)) != 0:
        raise RuntimeError(f'make_thumbs failed rc={rc}: {(so or se)[-600:]}')
    rc_w, so_w, se_w = up.run([PY, 'scripts/build_skin_words.py'], timeout=1800,
                              echo=['已写出', '正文字条', '产物'])
    if rc_w or '已写出' not in (so_w or ''):
        raise RuntimeError(f'build_skin_words failed rc={rc_w}: {(so_w or se_w)[-500:]}')
    old_idx = WORK / 'index.prev.json'
    cur_idx = OUT / 'gallery_v2' / 'index.json'
    if cur_idx.is_file():
        shutil.copy2(cur_idx, old_idx)
    rc_i, so_i, se_i = up.run([PY, 'scripts/build_gallery_index.py'], timeout=1800, echo=['DONE'])
    if rc_i or 'DONE' not in (so_i or ''):
        raise RuntimeError(f'build_gallery_index failed rc={rc_i}: {(so_i or se_i)[-600:]}')
    rc2, so2, se2 = up.run([PY, 'scripts/diag/gallery_index_diff_check.py', str(old_idx),
                            str(cur_idx)], timeout=600, echo=['PASS', 'FAIL', '差异'])
    if rc2:
        fail_log = STATE_DIR / 'index_diff_fail.txt'
        fail_log.write_text((so2 or '') + '\n' + (se2 or ''), encoding='utf-8')
        raise RuntimeError(f'index diff gate red rc={rc2}; see {fail_log}')
    rc_d, so_d, se_d = up.run([PY, 'scripts/deploy_gallery.py'], timeout=300)
    if rc_d:
        raise RuntimeError(f'deploy_gallery failed rc={rc_d}: {(so_d or se_d)[-400:]}')
    rc_c, so_c, se_c = up.run([PY, 'scripts/deploy_gallery.py', '--check'], timeout=120)
    if rc_c:
        raise RuntimeError(f'deploy_gallery --check failed rc={rc_c}: {(so_c or se_c)[-400:]}')
    mark(st, 'derive', 'thumbs/words/index/deploy OK')


def stage_regress(st):
    log('regress: WF-16 regression (skip hit_verify)')
    ok = up.st_regress(set())
    if not ok:
        raise RuntimeError('regression failed: ' + json.dumps(up.RESULTS.get('regress'), ensure_ascii=False))
    mark(st, 'regress', (up.RESULTS.get('regress') or {}).get('detail', ''))


EXPORT_STAGES = ['prep', 'deps', 'bg', 'paintings', 'spine', 'live2d', 'meta']
PUBLISH_STAGES = ['review', 'swap_in', 'promote', 'audio', 'bgm', 'bg_labels_inputs',
                  'labels', 'index_pre_cg', 'cg', 'derive', 'regress']
ALL_STAGES = EXPORT_STAGES + PUBLISH_STAGES
FUNCS = {k: globals()['stage_' + k] for k in ALL_STAGES}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--phase', choices=('export', 'publish', 'all'), default='all')
    ap.add_argument('--only', default='')
    args = ap.parse_args()
    if args.only:
        stages = [x.strip() for x in args.only.split(',') if x.strip()]
        bad = [x for x in stages if x not in FUNCS]
        if bad:
            raise SystemExit('unknown stages: ' + ','.join(bad))
    elif args.phase == 'export':
        stages = EXPORT_STAGES
    elif args.phase == 'publish':
        stages = PUBLISH_STAGES
    else:
        stages = ALL_STAGES
    st = load_state()
    for key in stages:
        if done(st, key):
            log(f'{key}: already done, skip')
            continue
        log(f'=== {key} ===')
        try:
            FUNCS[key](st)
        except Exception as exc:
            import traceback
            traceback.print_exc()
            print(f'REBUILD_GALLERY_FAIL {key}: {type(exc).__name__}: {exc}', flush=True)
            return 1
        log(f'=== {key} OK ===')
    print('REBUILD_GALLERY_OK ' + ' '.join(stages), flush=True)
    return 0


if __name__ == '__main__':
    sys.exit(main())
