# -*- coding: utf-8 -*-
"""全图鉴官方 SD 小人（shipmodels）按需提取与缓存服务。

覆盖 `files/AssetBundles/shipmodels/` 全部 2,500+ 官方 Q 版模型贴图，
按 `Output/ship_meta.json` 归并角色与皮肤列表，提供：
  - `list_chibis(repo_root)` → 全量角色与服装清单（进程内缓存）
  - `render_chibi_webp(repo_root, bundle_id)` → 裁剪留边、高 144px WebP 字节
    （内存 LRU + `.diag/chibi_cache/` 磁盘缓存，避免重复解包）
"""
from collections import OrderedDict
import io
import json
import os
import re
import threading

SAFE_ID = re.compile(r'^[A-Za-z0-9_]{1,80}$')
FEATURED = [
    'hailunna', 'qiye', 'beierfasite', 'lafei', 'lingbo', 'biaoqiang', 'z23',
    'xinzexi', 'xinnong', 'wuzang', 'bisimai', 'dafeng', 'daofeng', 'chaijun',
    'ankeleiqi', 'tiancheng', 'guanghui', 'dujiaoshou',
]

_LOCK = threading.Lock()
_LIST_CACHE = {}        # repo_root -> dict
_WEBP_LRU = OrderedDict()  # (repo_root, bid) -> bytes
_LRU_CAP = 128


def _skin_label(bid, base, meta_entry):
    if bid == base:
        return '原皮'
    if isinstance(meta_entry, dict):
        sn = (meta_entry.get('skin_name') or '').strip()
        if sn and '{namecode:' not in sn:
            return sn
    suf = bid[len(base) + 1:] if bid.startswith(base + '_') else ''
    if suf == 'g':
        return '改造'
    if suf == 'h':
        return '誓约'
    if suf == 'alter':
        return 'META'
    if suf == 'younv':
        return '小号'
    if suf.isdigit():
        return f'换装 {suf}'
    return suf or bid


def _resolve_base(bid, meta, all_ids):
    # Strip known skin suffixes first so hailunna_2 / qiye_10 / hailunna_h / hailunna_alter
    # group cleanly under their base shipgirl instead of becoming 2,400 single-skin entries!
    parts = bid.split('_')
    if len(parts) >= 2:
        for i in range(1, len(parts)):
            cand = '_'.join(parts[:i])
            if cand in all_ids:
                return cand
        for i in range(len(parts) - 1, 0, -1):
            cand = '_'.join(parts[:i])
            if cand in meta:
                return cand
    return bid


def list_chibis(repo_root):
    root = os.path.abspath(repo_root)
    with _LOCK:
        cached = _LIST_CACHE.get(root)
        if cached is not None:
            return cached

    ab_dir = os.path.join(root, 'files', 'AssetBundles', 'shipmodels')
    meta_path = os.path.join(root, 'Output', 'ship_meta.json')
    if not os.path.isdir(ab_dir):
        return {'total_chars': 0, 'total_skins': 0, 'chars': []}

    all_files = sorted(f for f in os.listdir(ab_dir)
                       if SAFE_ID.match(f) and os.path.isfile(os.path.join(ab_dir, f)))
    all_set = set(all_files)
    meta = {}
    if os.path.isfile(meta_path):
        try:
            with open(meta_path, encoding='utf-8') as fh:
                raw = json.load(fh)
            if isinstance(raw, dict):
                meta = raw
        except Exception:
            meta = {}

    groups = {}
    for bid in all_files:
        # Skip pure _hx duplicate if non-_hx twin exists
        if bid.endswith('_hx') and bid[:-3] in all_set:
            continue
        base = _resolve_base(bid, meta, all_set)
        groups.setdefault(base, []).append(bid)

    feat_rank = {k: i for i, k in enumerate(FEATURED)}
    chars = []
    total_skins = 0
    for base, bids in groups.items():
        bmeta = meta.get(base) if isinstance(meta.get(base), dict) else {}
        cn = (bmeta.get('cn') or '').strip()
        if not cn:
            for b in bids:
                bm = meta.get(b)
                if isinstance(bm, dict) and (bm.get('cn') or '').strip():
                    cn = bm['cn'].strip()
                    break
        if not cn:
            cn = base
        en = (bmeta.get('en') or '').strip()
        faction = (bmeta.get('faction') or '').strip()
        rarity = (bmeta.get('rarity') or '').strip()
        ship_type = (bmeta.get('type') or '').strip()
        if not (faction and rarity and ship_type):
            for b in bids:
                bm = meta.get(b)
                if not isinstance(bm, dict):
                    continue
                if not faction and (bm.get('faction') or '').strip():
                    faction = bm['faction'].strip()
                if not rarity and (bm.get('rarity') or '').strip():
                    rarity = bm['rarity'].strip()
                if not ship_type and (bm.get('type') or '').strip():
                    ship_type = bm['type'].strip()
                if faction and rarity and ship_type:
                    break

        def skin_order(x):
            if x == base:
                return (0, 0, x)
            if x == base + '_g':
                return (1, 0, x)
            if x == base + '_h':
                return (2, 0, x)
            if x == base + '_younv':
                return (3, 0, x)
            if x == base + '_alter':
                return (4, 0, x)
            suf = x[len(base) + 1:] if x.startswith(base + '_') else x
            if suf.isdigit():
                return (5, int(suf), x)
            return (6, 0, x)

        bids_sorted = sorted(bids, key=skin_order)
        skins = [{'id': b, 'label': _skin_label(b, base, meta.get(b))} for b in bids_sorted]
        total_skins += len(skins)
        chars.append({
            'id': base,
            'cn': cn,
            'en': en,
            'faction': faction,
            'rarity': rarity,
            'type': ship_type,
            'skins': skins,
        })

    chars.sort(key=lambda c: (0, feat_rank[c['id']], '') if c['id'] in feat_rank else (1, 0, c['id']))
    result = {
        'total_chars': len(chars),
        'total_skins': total_skins,
        'chars': chars,
    }
    with _LOCK:
        _LIST_CACHE[root] = result
    return result


def render_chibi_webp(repo_root, bundle_id):
    if not bundle_id or not SAFE_ID.match(bundle_id):
        return None
    root = os.path.abspath(repo_root)
    key = (root, bundle_id)
    with _LOCK:
        hit = _WEBP_LRU.get(key)
        if hit is not None:
            _WEBP_LRU.move_to_end(key)
            return hit

    cache_dir = os.path.join(root, '.diag', 'chibi_cache')
    cache_path = os.path.join(cache_dir, bundle_id + '.webp')
    if os.path.isfile(cache_path):
        try:
            with open(cache_path, 'rb') as fh:
                raw = fh.read()
            if raw:
                with _LOCK:
                    _WEBP_LRU[key] = raw
                    while len(_WEBP_LRU) > _LRU_CAP:
                        _WEBP_LRU.popitem(last=False)
                return raw
        except Exception:
            pass

    src_path = os.path.join(root, 'files', 'AssetBundles', 'shipmodels', bundle_id)
    if not os.path.isfile(src_path):
        return None

    import UnityPy
    from PIL import Image

    env = UnityPy.load(src_path)
    img = None
    for obj in env.objects:
        if obj.type.name == 'Texture2D':
            img = obj.read().image.convert('RGBA')
            break
    if img is None:
        return None

    bbox = img.getbbox()
    if bbox:
        l, t, r, b = bbox
        l = max(0, l - 2)
        t = max(0, t - 2)
        r = min(img.width, r + 2)
        b = min(img.height, b + 2)
        img = img.crop((l, t, r, b))

    target_h = 144
    target_w = max(1, round(img.width * target_h / max(1, img.height)))
    img = img.resize((target_w, target_h), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, format='WEBP', quality=92, method=4)
    raw = buf.getvalue()

    try:
        os.makedirs(cache_dir, exist_ok=True)
        tmp = cache_path + '.tmp'
        with open(tmp, 'wb') as fh:
            fh.write(raw)
        os.replace(tmp, cache_path)
    except Exception:
        pass

    with _LOCK:
        _WEBP_LRU[key] = raw
        while len(_WEBP_LRU) > _LRU_CAP:
            _WEBP_LRU.popitem(last=False)
    return raw
