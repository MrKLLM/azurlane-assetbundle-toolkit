#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""52_publish_ship_l2d.py — 发布官方 `ship_l2d` / `ship_l2d_tips` 交互表并生成前端索引 `l2d_interact.json`。

来源：
  - `.diag/sharecfg_re/lua_json/ship_l2d.json`（4,246 行 / 140 皮肤，LuaJIT 2.1 VM 完整解码）
  - `.diag/sharecfg_re/lua_json/ship_l2d_tips.json`（71 皮肤官方交互图标提示）
产物：
  1. `inputs/gamecfg/ship_l2d.json`（去表头 `__name`、按 id 排序）+ `inputs/gamecfg/ship_l2d_tips.json`（若源表在位）
  2. 更新 `inputs/gamecfg/MANIFEST.json`
  3. `Output/gallery_v2/l2d_interact.json`（映射到 `Output/Live2D/` 存在的模型，含规则与官方 `tips` 提示图标）

用法:
  py -3 tools/sharecfg_re/52_publish_ship_l2d.py              # 闸门通过后写 inputs/gamecfg 与前端索引
  py -3 tools/sharecfg_re/52_publish_ship_l2d.py --check      # 只读闸门断言，不写任何文件
  py -3 tools/sharecfg_re/52_publish_ship_l2d.py --front-only # 仅刷新 Output/gallery_v2/l2d_interact.json
"""
import argparse
import collections
import datetime as dt
import hashlib
import json
import os
import re
import sys

sys.stdout.reconfigure(encoding='utf-8')
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, os.path.join(ROOT, 'scripts'))
import paths as P  # noqa: E402
import skin_table  # noqa: E402

SRC_L2D = os.path.join(P.ROOT, '.diag', 'sharecfg_re', 'lua_json', 'ship_l2d.json')
SRC_TIPS = os.path.join(P.ROOT, '.diag', 'sharecfg_re', 'lua_json', 'ship_l2d_tips.json')
DST_CFG = os.path.join(P.ROOT, 'inputs', 'gamecfg', 'ship_l2d.json')
DST_TIPS = os.path.join(P.ROOT, 'inputs', 'gamecfg', 'ship_l2d_tips.json')
MANIFEST = os.path.join(P.ROOT, 'inputs', 'gamecfg', 'MANIFEST.json')
DST_FRONT = os.path.join(P.GALLERY_OUT, 'l2d_interact.json')

BAD_LIST_STR_RE = re.compile(r"^\s*\[['\"]")


def sha256_bytes(b):
    return hashlib.sha256(b).hexdigest()


def _clean_rows(raw):
    rows = [v for v in (raw or {}).values() if isinstance(v, dict) and '__name' not in v and v.get('id') is not None]
    rows.sort(key=lambda r: int(r['id']))
    return rows


def _tips_map_for_skin(tip_row):
    out = {}
    if not isinstance(tip_row, dict):
        return out
    for entry in tip_row.get('tips_icon') or []:
        if not isinstance(entry, dict):
            continue
        icon = str(entry.get('icon') or '').strip()
        if not icon:
            continue
        for dn in entry.get('drawable') or []:
            dn = str(dn or '').strip()
            if dn:
                out[dn] = icon
    return out


def _build_front(rows, tip_rows):
    st = skin_table.load()
    sid2paint = {}
    for r in st.values():
        if isinstance(r, dict) and r.get('id'):
            p = str(r.get('painting') or '').strip().lower()
            if p:
                sid2paint[int(r['id'])] = p
    l2d_dirs = set(os.listdir(P.LIVE2D_OUT)) if os.path.isdir(P.LIVE2D_OUT) else set()

    sid_tips = {}
    for tr in tip_rows:
        try:
            sid_tips[int(tr['id'])] = _tips_map_for_skin(tr)
        except (TypeError, ValueError):
            continue

    models = collections.defaultdict(list)
    model_tips = {}
    total_rules = 0
    bad_acts = 0
    for r in rows:
        sid = r.get('ship_skin_id')
        model = sid2paint.get(int(sid)) if sid else None
        if not model or model not in l2d_dirs:
            continue
        draw = str(r.get('draw_able_name') or '').strip()
        if not draw:
            continue
        param = str(r.get('parameter') or '').strip()
        rng = r.get('range')
        if isinstance(rng, list) and len(rng) >= 2:
            try:
                lo, hi = float(rng[0]), float(rng[1])
            except (TypeError, ValueError):
                lo, hi = 0.0, 1.0
        else:
            lo, hi = 0.0, 1.0
        at = r.get('action_trigger') if isinstance(r.get('action_trigger'), dict) else {}
        item = {
            'id': int(r['id']),
            'draw': draw,
            'param': param,
            'range': [lo, hi],
            'abs': int(r.get('range_abs') or 0),
            'sv': float(r.get('start_value') or 0),
            'dir': int(r.get('drag_direct') or 0),
            'ox': float(r.get('offset_x') or 0),
            'oy': float(r.get('offset_y') or 0),
            'revert': float(r.get('revert') or 0),
            'mode': int(r.get('mode') or 1),
        }
        ata = r.get('action_trigger_active')
        if isinstance(ata, dict):
            item['active'] = {
                'idle': ata.get('idle'),
                'enable': [str(x).strip() for x in (ata.get('enable') or []) if str(x).strip()],
                'ignore': [str(x).strip() for x in (ata.get('ignore') or []) if str(x).strip()],
            }
        raw_act = at.get('action')
        if isinstance(raw_act, list):
            acts = [str(x).strip() for x in raw_act if str(x).strip()]
        elif isinstance(raw_act, str) and raw_act.strip():
            if BAD_LIST_STR_RE.match(raw_act):
                bad_acts += 1
            acts = [raw_act.strip()]
        else:
            acts = []
        if acts:
            item['acts'] = acts
            item['act'] = acts[0]
        if at.get('type') is not None:
            try:
                item['type'] = int(at.get('type'))
            except (TypeError, ValueError):
                item['type'] = at.get('type')
        if at.get('num') is not None:
            item['num'] = at.get('num')
        if at.get('time') is not None:
            try:
                item['time'] = float(at.get('time'))
            except (TypeError, ValueError):
                pass
        if at.get('last'):
            item['last'] = int(at.get('last') or 0)
        if at.get('reset'):
            item['reset'] = int(at.get('reset') or 0)
        if at.get('delta') is not None:
            try:
                item['delta'] = float(at.get('delta'))
            except (TypeError, ValueError):
                pass
        raw_alist = at.get('action_list')
        if isinstance(raw_alist, list):
            base_t = item.get('time')
            alist = []
            for entry in raw_alist:
                if not isinstance(entry, dict):
                    continue
                an = str(entry.get('action') or '').strip()
                if not an:
                    continue
                et = entry.get('time')
                if et is not None:
                    try:
                        et_v = float(et)
                    except (TypeError, ValueError):
                        et_v = float(base_t or 0)
                else:
                    et_v = float(base_t or 0)
                alist.append({'act': an, 'time': et_v})
            if alist:
                item['alist'] = alist

        tmap = sid_tips.get(int(sid)) if sid else None
        if tmap:
            if model not in model_tips:
                model_tips[model] = tmap
            if draw in tmap:
                item['tip'] = tmap[draw]

        models[model].append(item)
        total_rules += 1

    # Also capture tips for models present in Output/Live2D even if no rule matched a draw
    for sid_i, tmap in sid_tips.items():
        model = sid2paint.get(sid_i)
        if model and model in l2d_dirs and tmap and model not in model_tips:
            model_tips[model] = tmap

    return models, model_tips, total_rules, bad_acts


def _gate(rows, tip_rows, models, bad_acts, has_tips_src):
    errs = []
    if len(rows) < 3500:
        errs.append(f'ship_l2d 行数异常偏少: {len(rows)} < 3500')
    if len(models) < 100:
        errs.append(f'映射到本地 Live2D 的模型数偏少: {len(models)} < 100')
    if bad_acts != 0:
        errs.append(f'存在 {bad_acts} 条未展开的列表字符串 action')
    qw = [r for r in models.get('qianwei_2', []) if r.get('draw') == 'TouchDrag']
    if not any(r.get('oy') == 180.0 and r.get('dir') == 2 and r.get('act') == 'touch_drag' for r in qw):
        errs.append('锚点 qianwei_2 TouchDrag(oy=180, dir=2, act=touch_drag) 校验失败')
    if has_tips_src and len(tip_rows) < 50:
        errs.append(f'ship_l2d_tips 皮肤数异常偏少: {len(tip_rows)} < 50')
    return errs


def _write_manifest(entries, script_ref):
    man = json.load(open(MANIFEST, encoding='utf-8'))
    regen = man.setdefault('provenance', {}).setdefault('regenerate_via', [])
    if script_ref not in regen:
        regen.append(script_ref)
    target_paths = {e['path'] for e in entries}
    files = [x for x in man.setdefault('files', []) if x.get('path') not in target_paths]
    files.extend(entries)
    files.sort(key=lambda x: str(x.get('path') or ''))
    man['files'] = files
    with open(MANIFEST, 'w', encoding='utf-8') as f:
        json.dump(man, f, ensure_ascii=False, indent=1)
        f.write('\n')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--check', action='store_true', help='只跑闸门断言，不写任何文件')
    ap.add_argument('--front-only', action='store_true', help='仅刷新 Output/gallery_v2/l2d_interact.json')
    a = ap.parse_args()

    if a.front_only:
        src_l2d = DST_CFG if os.path.isfile(DST_CFG) else SRC_L2D
        src_tips = DST_TIPS if os.path.isfile(DST_TIPS) else SRC_TIPS
    else:
        src_l2d = SRC_L2D
        src_tips = SRC_TIPS

    if not os.path.isfile(src_l2d):
        print(f'[FAIL] 缺源表: {src_l2d}（先跑 tools/sharecfg_re/41_export_lua_tables.py --only ship_l2d）')
        return 1

    rows = _clean_rows(json.load(open(src_l2d, encoding='utf-8')))
    has_tips_src = os.path.isfile(src_tips)
    tip_rows = _clean_rows(json.load(open(src_tips, encoding='utf-8'))) if has_tips_src else []

    models, model_tips, total_rules, bad_acts = _build_front(rows, tip_rows)
    errs = _gate(rows, tip_rows, models, bad_acts, has_tips_src)
    if errs:
        print('[FAIL] 闸门红: ' + '；'.join(errs))
        return 1

    if a.check:
        print(f'[OK] 闸门全绿：ship_l2d {len(rows)} 行 / 本地映射 {len(models)} 模型 / '
              f'{total_rules} 条规则 / 坏串 {bad_acts} / tips {len(tip_rows)} 皮肤（未写文件）')
        return 0

    front_obj = {
        'gen': dt.datetime.now().isoformat(timespec='seconds'),
        'models': {k: models[k] for k in sorted(models)},
        'tips': {k: model_tips[k] for k in sorted(model_tips)},
    }
    os.makedirs(os.path.dirname(DST_FRONT), exist_ok=True)
    with open(DST_FRONT, 'w', encoding='utf-8') as f:
        json.dump(front_obj, f, ensure_ascii=False, separators=(',', ':'))

    if a.front_only:
        print(f'[WRITE] Output/gallery_v2/l2d_interact.json: {len(models)} models, '
              f'{total_rules} rules, {len(model_tips)} tips, {os.path.getsize(DST_FRONT)} B')
        return 0

    # 1. 发布权威表 inputs/gamecfg/ship_l2d.json
    out_cfg = {str(r['id']): r for r in rows}
    cfg_bytes = json.dumps(out_cfg, ensure_ascii=False, indent=1, sort_keys=True).encode('utf-8')
    os.makedirs(os.path.dirname(DST_CFG), exist_ok=True)
    with open(DST_CFG, 'wb') as f:
        f.write(cfg_bytes)

    script_ref = 'tools/sharecfg_re/52_publish_ship_l2d.py'
    manifest_entries = [{
        'path': 'ship_l2d.json',
        'bytes': len(cfg_bytes),
        'sha256': sha256_bytes(cfg_bytes),
        'rows': len(rows),
        'role': '官方 Live2D 交互规则表（draw_able_name/parameter/range/drag_direct/revert/action_trigger 等）',
        'consumers': ['gallery_src/index.html (via Output/gallery_v2/l2d_interact.json)'],
        'source': '.diag/sharecfg_re/lua_json/ship_l2d.json',
        'produced_by': script_ref,
        'coverage': f'{len(rows)} 行 / {len({r.get("ship_skin_id") for r in rows})} 皮肤；映射本地 Live2D {len(models)} 模型 / {total_rules} 条含 drawable 规则',
    }]

    # 2. 发布官方提示表 inputs/gamecfg/ship_l2d_tips.json（若源表在位）
    if has_tips_src:
        out_tips = {str(r['id']): r for r in tip_rows}
        tips_bytes = json.dumps(out_tips, ensure_ascii=False, indent=1, sort_keys=True).encode('utf-8')
        with open(DST_TIPS, 'wb') as f:
            f.write(tips_bytes)
        manifest_entries.append({
            'path': 'ship_l2d_tips.json',
            'bytes': len(tips_bytes),
            'sha256': sha256_bytes(tips_bytes),
            'rows': len(tip_rows),
            'role': '官方 Live2D 部位交互提示图标表（tips_icon/tips_offset/tips_scale）',
            'consumers': ['gallery_src/index.html (via Output/gallery_v2/l2d_interact.json)'],
            'source': '.diag/sharecfg_re/lua_json/ship_l2d_tips.json',
            'produced_by': script_ref,
            'coverage': f'{len(tip_rows)} 皮肤；映射本地 Live2D {len(model_tips)} 模型',
        })

    _write_manifest(manifest_entries, script_ref)

    print(f'[WRITE] inputs/gamecfg/ship_l2d.json: {len(rows)} rows, {len(cfg_bytes)} B, sha256={manifest_entries[0]["sha256"][:16]}...')
    if has_tips_src:
        print(f'[WRITE] inputs/gamecfg/ship_l2d_tips.json: {len(tip_rows)} rows, {manifest_entries[1]["bytes"]} B, sha256={manifest_entries[1]["sha256"][:16]}...')
    print(f'[WRITE] Output/gallery_v2/l2d_interact.json: {len(models)} models, {total_rules} rules, {len(model_tips)} tips, {os.path.getsize(DST_FRONT)} B')
    return 0


if __name__ == '__main__':
    sys.exit(main())
