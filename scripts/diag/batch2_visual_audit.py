# -*- coding: utf-8 -*-
"""第 2 批（Phase 2A）只读视觉审计脚本：生成 2.1 / 2.2 / 2.3 的改前改后对照图到 `.diag/batch2_preview/`。

绝不修改 Output/Paintings_v2/、Output/ship_meta.json、Output/gallery_v2/index.json 或 gallery_src/。
包含三项审计：
  1. 剧情 CG / 记忆立绘候选总览表 -> story_cg_candidates.png
  2. 叠脸门控（draw_order 层级修正 + prefab 自带 face.m_Sprite）对照图 ->
     face_draworder_4.png、face_prefab_sprite_cmp.png + 47 个带标签样本回归表
  3. 4 张全关闭层皮肤（§6.15）与 qiye_dark_memory 四帧展开表 -> qiye_dark_memory_frames.png

用法：py -3 scripts/diag/batch2_visual_audit.py
"""
import json
import math
import os
import re
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFont

sys.stdout.reconfigure(encoding='utf-8')
HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.dirname(HERE)
sys.path.insert(0, SCRIPTS)
import paths as P  # noqa: E402
import compose_paintings_v2 as C  # noqa: E402
import diag.face_gate_labels_check as L  # noqa: E402

OUT_DIR = os.path.join(P.ROOT, '.diag', 'batch2_preview')
os.makedirs(OUT_DIR, exist_ok=True)


def get_font(size=18):
    for fp in (r'C:\Windows\Fonts\msyh.ttc', r'C:\Windows\Fonts\simhei.ttf',
               r'C:\Windows\Fonts\arial.ttf'):
        if os.path.isfile(fp):
            try:
                return ImageFont.truetype(fp, size)
            except Exception:
                pass
    return ImageFont.load_default()


def fit_thumb(im, box_w, box_h, bg=(24, 28, 36, 255)):
    canvas = Image.new('RGBA', (box_w, box_h), bg)
    if im is None:
        return canvas
    c = im.convert('RGBA')
    scale = min(box_w / max(1, c.width), box_h / max(1, c.height))
    nw, nh = max(1, int(round(c.width * scale))), max(1, int(round(c.height * scale)))
    r = c.resize((nw, nh), Image.LANCZOS)
    x, y = (box_w - nw) // 2, (box_h - nh) // 2
    canvas.paste(Image.alpha_composite(canvas.crop((x, y, x + nw, y + nh)), r), (x, y))
    return canvas


def clear_caches():
    C._env_cache.clear()
    C._obj_cache.clear()
    C._img_cache.clear()


def render_variant(bundle, mode='baseline'):
    """mode:
      - 'baseline': 现网逻辑（face 门控放在所有层最后，含 prefab face 自身）
      - 'draworder': 仅把 paintingface 门控与叠层放到 Unity draw_order 中 face_pid 的真实位置
      - 'respect_prefab': draw_order + 若 prefab 的 face 节点自身 m_IsActive==True 且自带 m_Sprite，
                          直接使用 prefab 自身 face，不再额外叠 paintingface/1；若 face 为关闭态但带
                          m_Sprite，不因 FACE_SLOT_EXEMPT 硬画关闭的 face。
    返回 (PIL RGBA 裁切图, gate_info dict, crop_rect (fpx,fpy,fww,fwh) or None, meta dict)
    """
    clear_caches()
    rects, go_names, fm, cm, parts, deps = C.parse_painting(bundle)
    if not parts:
        return None, None, None, {'error': 'no parts'}

    if mode == 'respect_prefab':
        kept = [p for p in parts
                if p.get('active', True) or (p['name'] in C.FACE_SLOT_EXEMPT and p['spr_pid'] == 0)]
    else:
        kept = [p for p in parts if p.get('active', True) or p['name'] in C.FACE_SLOT_EXEMPT]
    if not kept:
        kept = list(parts)

    boxes, mirrors, roots = C.layout_all(rects, fm, cm)
    order = C.draw_order(rects, fm, cm)
    face_pid = next((rp for rp in rects if go_names.get(rp) == 'face'), None)
    face_part_active_sprite = any(
        p['rect_pid'] == face_pid and p.get('active', True) and p['spr_pid'] != 0
        for p in parts
    ) if face_pid is not None else False
    face_part_any_sprite = any(
        p['rect_pid'] == face_pid and p['spr_pid'] != 0
        for p in parts
    ) if face_pid is not None else False
    face_part_active = next(
        (p.get('active', True) for p in parts if p['rect_pid'] == face_pid), None
    ) if face_pid is not None else None

    by_rect = {}
    for p in kept:
        by_rect.setdefault(p['rect_pid'], []).append(p)

    def place(part, pid):
        try:
            res = C.build_part(dict(part))
        except Exception:
            return None
        if res is None:
            return None
        arr, bbox, frame = res
        if C.LIGHTING_SKIP and C.is_lighting(arr):
            return None, None, f'lighting-skip:{part["name"]}'
        rx, ry, rw, rh = boxes.get(pid, (0, 0, frame[0], frame[1]))
        sx = rw / frame[0] if frame[0] else 1
        sy = rh / frame[1] if frame[1] else 1
        x0, y0, x1, y1 = bbox
        mx, my = mirrors.get(pid, (False, False))
        if mx:
            x0, x1 = frame[0] - x1, frame[0] - x0
        if my:
            y0, y1 = frame[1] - y1, frame[1] - y0
        wx0, wy0 = rx + x0 * sx, ry + y0 * sy
        ww = max(1, int(round((x1 - x0) * sx)))
        wh = max(1, int(round((y1 - y0) * sy)))
        img = Image.fromarray(arr.astype(np.uint8), 'RGBA').transpose(Image.FLIP_TOP_BOTTOM)
        if mx:
            img = img.transpose(Image.FLIP_LEFT_RIGHT)
        if my:
            img = img.transpose(Image.FLIP_TOP_BOTTOM)
        if (img.width, img.height) != (ww, wh):
            img = img.resize((ww, wh), Image.BILINEAR)
        return img, (wx0, wy0, ww, wh), (part['name'] or str(pid))

    placed_by_pid = {}
    all_placed_rects = []
    for pid in order:
        lst = []
        for part in by_rect.get(pid, []):
            got = place(part, pid)
            if got is not None:
                lst.append(got)
                if got[1] is not None:
                    all_placed_rects.append(got[1])
        if lst:
            placed_by_pid[pid] = lst

    ox, oy, cw, ch = C.canvas_frame(all_placed_rects + list(boxes.values()))
    canvas = Image.new('RGBA', (cw, ch), (0, 0, 0, 0))
    gate_info = None
    frect_canvas = None
    applied_overlay = False

    def try_face_gate():
        nonlocal gate_info, frect_canvas, applied_overlay
        if face_pid is None or face_pid not in boxes:
            return
        if mode == 'respect_prefab' and face_part_active_sprite:
            gate_info = {'frac_opaque': 1.0, 'mad': 0.0, 'hole': False, 'via': 'prefab_active_sprite'}
            rx, ry, rw, rh = boxes[face_pid]
            frect_canvas = (int(round(rx - ox)), int(round(ch - ((ry - oy) + rh))),
                            max(1, int(round(rw))), max(1, int(round(rh))))
            return
        rx, ry, rw, rh = boxes[face_pid]
        fpx = int(round(rx - ox))
        fpy = int(round(ch - ((ry - oy) + rh)))
        fww = max(1, int(round(rw)))
        fwh = max(1, int(round(rh)))
        frect_canvas = (fpx, fpy, fww, fwh)
        fx = C.paintingface_face(bundle, os.environ.get('FACE_DEFAULT', '1'))
        if fx is None or fww <= 8 or fwh <= 8:
            return
        fimg, _ = fx
        mx, my = mirrors.get(face_pid, (False, False))
        fimg = fimg.transpose(Image.FLIP_TOP_BOTTOM)
        if mx:
            fimg = fimg.transpose(Image.FLIP_LEFT_RIGHT)
        if my:
            fimg = fimg.transpose(Image.FLIP_TOP_BOTTOM)
        if (fimg.width, fimg.height) != (fww, fwh):
            fimg = fimg.resize((fww, fwh), Image.BILINEAR)
        sp = np.asarray(fimg).astype(int)
        foot = sp[..., 3] > 200
        n_foot = int(foot.sum())
        if n_foot < 64:
            return
        sub = np.asarray(canvas.crop((fpx, fpy, fpx + fww, fpy + fwh))).astype(int)
        rgb = sub[..., :3]
        opq = (sub[..., 3] >= 250) & foot
        frac_opaque = float(opq.sum()) / n_foot
        mad = float(np.abs(sp[..., :3] - rgb)[opq].mean()) if int(opq.sum()) >= 64 else None
        hole = frac_opaque < C.FACE_OPAQUE_MIN or mad is None or mad > C.FACE_MAD_MAX
        gate_info = {'frac_opaque': frac_opaque, 'mad': mad, 'hole': hole, 'via': 'gate'}
        if hole:
            C.over(canvas, fimg, fpx, fpy)
            applied_overlay = True

    face_done = False
    for pid in order:
        if mode in ('draworder', 'respect_prefab') and pid == face_pid and not face_done:
            # 若 face 节点自身无 m_Sprite，或处于 respect_prefab，先量/叠在它自己所在层级
            if not (mode == 'respect_prefab' and face_part_active_sprite):
                try_face_gate()
                face_done = True
        for img, rect, name in placed_by_pid.get(pid, []):
            if img is None:
                continue
            wx0, wy0, ww, wh = rect
            px = int(round(wx0 - ox))
            py = int(round(ch - ((wy0 - oy) + wh)))
            C.over(canvas, img, px, py)
        if mode == 'respect_prefab' and pid == face_pid and face_part_active_sprite and not face_done:
            try_face_gate()
            face_done = True

    if mode == 'baseline' and not face_done:
        try_face_gate()
    elif mode in ('draworder', 'respect_prefab') and not face_done:
        try_face_gate()

    bb = canvas.getbbox() or (0, 0, cw, ch)
    crop = canvas.crop(bb)
    crop_frect = None
    if frect_canvas is not None:
        fx0, fy0, fw, fh = frect_canvas
        crop_frect = (fx0 - bb[0], fy0 - bb[1], fw, fh)
    meta = {
        'applied': applied_overlay,
        'face_has_sprite': face_part_any_sprite,
        'face_active': face_part_active,
        'face_active_sprite': face_part_active_sprite,
        'bbox': bb,
        'canvas': (cw, ch),
    }
    return crop, gate_info, crop_frect, meta


def diff_stats(im_a, im_b):
    if im_a is None or im_b is None:
        return -1, -1
    if im_a.size != im_b.size:
        w, h = max(im_a.width, im_b.width), max(im_a.height, im_b.height)
        ca = Image.new('RGBA', (w, h), (0, 0, 0, 0))
        cb = Image.new('RGBA', (w, h), (0, 0, 0, 0))
        ca.paste(im_a, (0, 0))
        cb.paste(im_b, (0, 0))
        A = np.asarray(ca, np.int16)
        B = np.asarray(cb, np.int16)
    else:
        A = np.asarray(im_a, np.int16)
        B = np.asarray(im_b, np.int16)
    d = np.abs(A - B)
    vis = int((d.sum(axis=2) >= 12).sum())
    return vis, int(d.max())


def crop_region(im, frect, pad_ratio=0.5):
    if im is None or frect is None:
        return None
    x, y, w, h = frect
    pw, ph = int(w * pad_ratio), int(h * pad_ratio)
    x0 = max(0, x - pw)
    y0 = max(0, y - ph)
    x1 = min(im.width, x + w + pw)
    y1 = min(im.height, y + h + ph)
    if x1 <= x0 or y1 <= y0:
        return im
    return im.crop((x0, y0, x1, y1))


def make_cmp_sheet(rows, out_path, title, col_labels=('现网', '新方案')):
    """rows: list of (label, im_old, im_new, frect_old, frect_new, note)"""
    if not rows:
        return
    font = get_font(17)
    font_sm = get_font(14)
    cell_w, cell_h = 260, 260
    pad = 12
    header_h = 46
    row_h = cell_h + 44
    cols = 4  # full old | full new | crop old | crop new
    W = cols * (cell_w + pad) + pad
    H = header_h + len(rows) * row_h + pad
    sheet = Image.new('RGBA', (W, H), (18, 21, 28, 255))
    dr = ImageDraw.Draw(sheet)
    dr.text((pad, 12), f'{title}  （列：{col_labels[0]} 全图 | {col_labels[1]} 全图 | '
            f'{col_labels[0]} 脸部 | {col_labels[1]} 脸部）', font=font, fill=(235, 240, 248))
    for i, (label, old_im, new_im, fo, fn, note) in enumerate(rows):
        y = header_h + i * row_h
        dr.text((pad, y + 4), f'{label}  {note}', font=font_sm, fill=(180, 210, 245))
        panels = [
            fit_thumb(old_im, cell_w, cell_h),
            fit_thumb(new_im, cell_w, cell_h),
            fit_thumb(crop_region(old_im, fo), cell_w, cell_h),
            fit_thumb(crop_region(new_im, fn), cell_w, cell_h),
        ]
        for j, p in enumerate(panels):
            x = pad + j * (cell_w + pad)
            sheet.paste(p, (x, y + 26))
    sheet.convert('RGB').save(out_path)
    print(f'[SHEET] {out_path} ({W}x{H}, {len(rows)} rows)')


def audit_2_1_story_cg():
    print('\n=== 2.1 Story CG / Memory 候选盘点 ===')
    meta = json.load(open(P.SHIP_META, encoding='utf-8'))
    stems = sorted(os.path.splitext(f)[0] for f in os.listdir(P.PAINT_OUT) if f.endswith('.png'))
    cands = []
    seen = set()
    for s in stems:
        sl = s.lower()
        p = os.path.join(P.PAINT_OUT, s + '.png')
        im = Image.open(p)
        w, h = im.size
        m = meta.get(s, {})
        is_named = bool(re.search(r'(^cg_|_cg$|_memory$)', sl))
        is_wide_story = (
            m.get('category') != 'ship'
            and w >= 1600 and 1.55 <= (w / max(1, h)) <= 1.95
            and not re.match(r'^(npc|left|mid|right)', sl)
            and not sl.endswith('_n') and not sl.endswith('_n_hx')
        )
        if is_named or is_wide_story:
            tag = 'NAMED' if is_named else 'WIDE_STORY'
            cands.append((s, w, h, m.get('category', ''), m.get('source', ''), m.get('cn', ''), tag))
            seen.add(s)
    print(f'候选共 {len(cands)} 张（命名 cg_*/_memory={sum(1 for x in cands if x[6]=="NAMED")}, '
          f'宽屏非舰船={sum(1 for x in cands if x[6]=="WIDE_STORY")}）')
    for c in cands:
        print(f'  {c[0]:26s} {c[1]:4d}x{c[2]:<4d} {c[6]:10s} cat={c[3]:5s} src={c[4]:11s} cn={c[5]}')

    # Contact sheet
    cols = 4
    cw, ch = 320, 220
    pad = 12
    font = get_font(17)
    font_sm = get_font(13)
    rows_n = max(1, math.ceil(len(cands) / cols))
    W = cols * (cw + pad) + pad
    H = 48 + rows_n * (ch + 38 + pad) + pad
    sheet = Image.new('RGBA', (W, H), (18, 21, 28, 255))
    dr = ImageDraw.Draw(sheet)
    dr.text((pad, 12), f'2.1 剧情 CG / Memory 候选总览（共 {len(cands)} 张）', font=font, fill=(235, 240, 248))
    for i, (s, w, h, cat, src, cn, tag) in enumerate(cands):
        r_i, c_i = divmod(i, cols)
        x = pad + c_i * (cw + pad)
        y = 48 + r_i * (ch + 38 + pad)
        im = Image.open(os.path.join(P.PAINT_OUT, s + '.png'))
        sheet.paste(fit_thumb(im, cw, ch), (x, y))
        col = (255, 215, 130) if tag == 'NAMED' else (150, 215, 255)
        dr.text((x + 2, y + ch + 3), f'{s} ({w}x{h})', font=font_sm, fill=col)
        dr.text((x + 2, y + ch + 20), f'{tag} | cat={cat} | {cn}', font=font_sm, fill=(200, 208, 220))
    out_p = os.path.join(OUT_DIR, 'story_cg_candidates.png')
    sheet.convert('RGB').save(out_p)
    print(f'[SHEET] {out_p} ({W}x{H})')


def audit_2_2_face_gate():
    print('\n=== 2.2 叠脸门控：draw_order 与 prefab face.m_Sprite 全量审计 ===')
    # A. 4 个 active 层位于 face 之后的皮肤
    do_targets = ['xinzexi_h', 'bisimaiz', 'gaoxiong', 'haitian_5']
    do_rows = []
    for b in do_targets:
        im0, g0, f0, m0 = render_variant(b, 'baseline')
        im1, g1, f1, m1 = render_variant(b, 'draworder')
        vis, mx = diff_stats(im0, im1)
        print(f'  [DO] {b:18s} base={g0} -> new={g1} | vis_px={vis:,} max_d={mx}')
        if vis > 0:
            mad0 = f"{g0['mad']:.1f}" if (g0 and g0['mad'] is not None) else 'n/a'
            mad1 = f"{g1['mad']:.1f}" if (g1 and g1['mad'] is not None) else 'n/a'
            note = f"MAD {mad0}->{mad1} | 叠:{m0['applied']}->{m1['applied']} | diff={vis:,}px"
            do_rows.append((b, im0, im1, f0, f1, note))
    if do_rows:
        make_cmp_sheet(do_rows, os.path.join(OUT_DIR, 'face_draworder_4.png'),
                       '2.2A Face Draw-Order 修复对照', ('现网(置顶)', '修复(原层级)'))

    # B. 全库 92 个 prefab face 自带 m_Sprite != 0 的皮肤
    paint_dir = os.path.join(P.AB, 'painting')
    face_dir = os.path.join(P.AB, 'paintingface')
    pfaces = set(os.listdir(face_dir))
    cands = sorted(f for f in os.listdir(paint_dir) if f in pfaces and os.path.isfile(os.path.join(paint_dir, f)))
    prefab_sprite_skins = []
    for b in cands:
        try:
            clear_caches()
            rects, go_names, fm, cm, parts, deps = C.parse_painting(b)
        except Exception:
            continue
        face_pid = next((rp for rp in rects if go_names.get(rp) == 'face'), None)
        if face_pid is None:
            continue
        fps = [p for p in parts if p['rect_pid'] == face_pid]
        if fps:
            prefab_sprite_skins.append((b, fps[0]['active'], fps[0]['spr_bundle'], fps[0]['spr_pid']))
    print(f'\n全库 prefab face 自带 m_Sprite: {len(prefab_sprite_skins)} 个')

    b_changed = []
    for b, f_act, f_sb, f_spid in prefab_sprite_skins:
        im0, g0, f0, m0 = render_variant(b, 'baseline')
        im1, g1, f1, m1 = render_variant(b, 'respect_prefab')
        vis, mx = diff_stats(im0, im1)
        if vis > 0:
            mad0 = f"{g0['mad']:.1f}" if (g0 and g0['mad'] is not None) else 'n/a'
            print(f'  [PF-CHG] {b:22s} f_act={str(f_act):5s} base_ov={str(m0["applied"]):5s} '
                  f'new_ov={str(m1["applied"]):5s} base_mad={mad0:>5s} vis_px={vis:,} max_d={mx}')
            note = f"f_act={f_act} MAD={mad0} 叠:{m0['applied']}->{m1['applied']} diff={vis:,}px"
            b_changed.append((b, im0, im1, f0, f1, note))
    print(f'Variant B 实际改变像素: {len(b_changed)} / {len(prefab_sprite_skins)}')
    if b_changed:
        # 每张图最多 12 行，避免单图过长
        for idx in range(0, len(b_changed), 12):
            chunk = b_changed[idx:idx + 12]
            suffix = '' if len(b_changed) <= 12 else f'_{idx // 12 + 1}'
            make_cmp_sheet(chunk, os.path.join(OUT_DIR, f'face_prefab_sprite_cmp{suffix}.png'),
                           f'2.2B 尊重 Prefab face.m_Sprite 对照 ({idx + 1}-{idx + len(chunk)}/{len(b_changed)})',
                           ('现网', '尊重Prefab'))

    # C. 47 个带标签样本回归表
    print('\n=== 47 带标签样本回归表（Baseline vs DrawOrder vs RespectPrefab）===')
    samples = ([(b, '洞') for b in L.HOLE_TRANSPARENT + L.HOLE_BLOCK]
               + [(b, '好脸') for b in L.BAKED]
               + [(b, '—') for b in L.NEUTRAL]
               + [('yunlong_3', '期望洞/保留真脸'), ('xinzexi_h', '期望好脸')])
    flips = []
    for b, want in samples:
        if not os.path.isfile(os.path.join(paint_dir, b)):
            continue
        _, g0, _, m0 = render_variant(b, 'baseline')
        _, g1, _, m1 = render_variant(b, 'draworder')
        _, g2, _, m2 = render_variant(b, 'respect_prefab')
        d0 = '叠' if m0['applied'] else '不叠'
        d1 = '叠' if m1['applied'] else '不叠'
        d2 = '叠' if m2['applied'] else '不叠'
        if d0 != d1 or d0 != d2 or b in ('yunlong_3', 'xinzexi_h', 'bangkeshan_2', 'missd'):
            flips.append((b, want, d0, d1, d2, g0, g1, g2))
            print(f'  {b:22s} want={want:14s} base={d0:2s} do={d1:2s} pf={d2:2s} '
                  f'face_act={m0["face_active"]} face_spr={m0["face_has_sprite"]}')
    print(f'关键变化/必看样本数: {len(flips)}')


def audit_2_3_inactive():
    print('\n=== 2.3 全关闭层皮肤（§6.15）与 qiye_dark_memory 四帧 ===')
    for b in ('qiye_4', 'kelifulan_4', 'unknown2_memory'):
        pp = os.path.join(P.PAINT_OUT, b + '.png')
        bp = os.path.join(P.AB, 'painting', b)
        sz = Image.open(pp).size if os.path.isfile(pp) else None
        print(f'  {b:20s} bundle_exists={os.path.isfile(bp)} png_size={sz}')

    # Render qiye_dark_memory frame_0..3 individually
    b = 'qiye_dark_memory'
    clear_caches()
    rects, go_names, fm, cm, parts, deps = C.parse_painting(b)
    boxes, mirrors, roots = C.layout_all(rects, fm, cm)
    ox, oy, cw, ch = C.canvas_frame(list(boxes.values()))
    by_name = {p['name']: p for p in parts}
    panels = []
    for nm in ('frame_0', 'frame_1', 'frame_2', 'frame_3'):
        p = by_name.get(nm)
        if not p:
            panels.append((nm, None))
            continue
        res = C.build_part(dict(p))
        if not res:
            panels.append((nm, None))
            continue
        arr, bbox, frame = res
        rx, ry, rw, rh = boxes[p['rect_pid']]
        sx, sy = rw / frame[0], rh / frame[1]
        x0, y0, x1, y1 = bbox
        ww, wh = max(1, int(round((x1 - x0) * sx))), max(1, int(round((y1 - y0) * sy)))
        img = Image.fromarray(arr.astype(np.uint8), 'RGBA').transpose(Image.FLIP_TOP_BOTTOM)
        if img.size != (ww, wh):
            img = img.resize((ww, wh), Image.BILINEAR)
        canvas = Image.new('RGBA', (cw, ch), (0, 0, 0, 0))
        px = int(round(rx + x0 * sx - ox))
        py = int(round(ch - ((ry + y0 * sy - oy) + wh)))
        C.over(canvas, img, px, py)
        bb = canvas.getbbox()
        panels.append((f'{nm} ({img.width}x{img.height})', canvas.crop(bb) if bb else canvas))
        print(f'  qiye_dark_memory {nm}: active={p["active"]} bbox={bb} size={img.size}')
    cur_im = Image.open(os.path.join(P.PAINT_OUT, b + '.png'))
    panels.append((f'现网叠合 ({cur_im.width}x{cur_im.height})', cur_im))

    cell_w, cell_h = 300, 320
    pad = 12
    font = get_font(17)
    font_sm = get_font(14)
    W = len(panels) * (cell_w + pad) + pad
    H = 48 + cell_h + 36 + pad
    sheet = Image.new('RGBA', (W, H), (18, 21, 28, 255))
    dr = ImageDraw.Draw(sheet)
    dr.text((pad, 12), '2.3 qiye_dark_memory 四层独立展开 vs 现网叠合', font=font, fill=(235, 240, 248))
    for i, (lbl, im) in enumerate(panels):
        x = pad + i * (cell_w + pad)
        sheet.paste(fit_thumb(im, cell_w, cell_h), (x, 48))
        dr.text((x + 4, 48 + cell_h + 8), lbl, font=font_sm, fill=(210, 222, 240))
    out_p = os.path.join(OUT_DIR, 'qiye_dark_memory_frames.png')
    sheet.convert('RGB').save(out_p)
    print(f'[SHEET] {out_p} ({W}x{H})')


def main():
    audit_2_1_story_cg()
    audit_2_2_face_gate()
    audit_2_3_inactive()
    print('\nAUDIT-DONE')


if __name__ == '__main__':
    main()
