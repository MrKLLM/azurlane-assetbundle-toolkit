#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""52_publish_ship_l2d.py — 发布官方 `ship_l2d` 交互表并生成前端索引 `l2d_interact.json`。

来源：`.diag/sharecfg_re/lua_json/ship_l2d.json`（4,246 行 / 140 皮肤，LuaJIT 2.1 VM 完整解码）。
产物：
  1. `inputs/gamecfg/ship_l2d.json`（去表头 `__name`、按 id 排序）+ 更新 `inputs/gamecfg/MANIFEST.json`
  2. `Output/gallery_v2/l2d_interact.json`（映射到 `Output/Live2D/` 存在的 136 个模型，供画廊双交互直读）

用法:
  py -3 tools/sharecfg_re/52_publish_ship_l2d.py
"""
import collections
import datetime as dt
import hashlib
import json
import os
import sys

sys.stdout.reconfigure(encoding='utf-8')
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
sys.path.insert(0, os.path.join(ROOT, 'scripts'))
import paths as P  # noqa: E402
import skin_table  # noqa: E402

SRC = os.path.join(P.ROOT, '.diag', 'sharecfg_re', 'lua_json', 'ship_l2d.json')
DST_CFG = os.path.join(P.ROOT, 'inputs', 'gamecfg', 'ship_l2d.json')
MANIFEST = os.path.join(P.ROOT, 'inputs', 'gamecfg', 'MANIFEST.json')
DST_FRONT = os.path.join(P.GALLERY_OUT, 'l2d_interact.json')


def sha256_bytes(b):
    return hashlib.sha256(b).hexdigest()


def main():
    if not os.path.isfile(SRC):
        raise SystemExit(f'缺源表: {SRC}（先跑 tools/sharecfg_re/41_export_lua_tables.py --only ship_l2d）')
    raw = json.load(open(SRC, encoding='utf-8'))
    rows = [v for v in raw.values() if isinstance(v, dict) and '__name' not in v and v.get('id') is not None]
    rows.sort(key=lambda r: int(r['id']))

    # 1. 发布权威表 inputs/gamecfg/ship_l2d.json
    out_cfg = {str(r['id']): r for r in rows}
    cfg_bytes = json.dumps(out_cfg, ensure_ascii=False, indent=1, sort_keys=True).encode('utf-8')
    os.makedirs(os.path.dirname(DST_CFG), exist_ok=True)
    with open(DST_CFG, 'wb') as f:
        f.write(cfg_bytes)

    # 2. 生成前端直读索引 Output/gallery_v2/l2d_interact.json
    st = skin_table.load()
    sid2paint = {}
    for r in st.values():
        if isinstance(r, dict) and r.get('id'):
            p = str(r.get('painting') or '').strip().lower()
            if p:
                sid2paint[int(r['id'])] = p
    l2d_dirs = set(os.listdir(P.LIVE2D_OUT)) if os.path.isdir(P.LIVE2D_OUT) else set()

    models = collections.defaultdict(list)
    total_rules = 0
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
        models[model].append(item)
        total_rules += 1

    front_obj = {
        'gen': dt.datetime.now().isoformat(timespec='seconds'),
        'models': {k: models[k] for k in sorted(models)},
    }
    os.makedirs(os.path.dirname(DST_FRONT), exist_ok=True)
    with open(DST_FRONT, 'w', encoding='utf-8') as f:
        json.dump(front_obj, f, ensure_ascii=False, separators=(',', ':'))

    # 3. 更新 inputs/gamecfg/MANIFEST.json
    man = json.load(open(MANIFEST, encoding='utf-8'))
    regen = man.setdefault('provenance', {}).setdefault('regenerate_via', [])
    script_ref = 'tools/sharecfg_re/52_publish_ship_l2d.py'
    if script_ref not in regen:
        regen.append(script_ref)

    entry = {
        'path': 'ship_l2d.json',
        'bytes': len(cfg_bytes),
        'sha256': sha256_bytes(cfg_bytes),
        'rows': len(rows),
        'role': '官方 Live2D 交互规则表（draw_able_name/parameter/range/drag_direct/revert/action_trigger 等）',
        'consumers': ['gallery_src/index.html (via Output/gallery_v2/l2d_interact.json)'],
        'source': '.diag/sharecfg_re/lua_json/ship_l2d.json',
        'produced_by': script_ref,
        'coverage': f'{len(rows)} 行 / {len({r.get("ship_skin_id") for r in rows})} 皮肤；映射本地 Live2D {len(models)} 模型 / {total_rules} 条含 drawable 规则',
    }
    files = man.setdefault('files', [])
    files = [x for x in files if x.get('path') != 'ship_l2d.json']
    files.append(entry)
    files.sort(key=lambda x: str(x.get('path') or ''))
    man['files'] = files
    with open(MANIFEST, 'w', encoding='utf-8') as f:
        json.dump(man, f, ensure_ascii=False, indent=1)
        f.write('\n')

    print(f'[OK] inputs/gamecfg/ship_l2d.json: {len(rows)} rows, {len(cfg_bytes)} B, sha256={entry["sha256"][:16]}...')
    print(f'[OK] Output/gallery_v2/l2d_interact.json: {len(models)} models, {total_rules} rules, {os.path.getsize(DST_FRONT)} B')


if __name__ == '__main__':
    main()
