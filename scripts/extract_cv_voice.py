#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""按「船级语音包」去重导出全部台词语音，并生成「皮肤 → 语音」映射 skin_voice.json。

与 extract_live2d_voice.py 的两点根本差别：
  1) 不再只按 Live2D 目录跑，而是覆盖全部皮肤（静态立绘 / Spine / Live2D 共用同一份音频）；
     同一语音包只解码一次，皮肤侧只写引用，不再出现 gin / gin_hx 各存一份的情况。
  2) 修掉「皮肤序号」语义错：cue 名尾部的 `_N` 是**皮肤序号**（= skin id 末位），不是随机变体。
     取证：cv-10501 内华达三个皮肤 idx=0/1/9(neihuada_g)，包内恰好是 detail / detail_1 / detail_9；
           cv-10001 两皮肤只有 detail / detail_1；`_9` 不可能来自"第三条随机台词"。
     取词规则：本皮肤序号档优先，逐条回退基础档（改造皮肤 _g 即 idx=9，包里常无独有台词）。

cue 名切分必须走「最长已知类别前缀」，不能直接剥尾部数字：`main_1`/`touch_1` 本身就是类别名，
`main_1_2` 才是「类别 main_1 的 1 号皮肤」。类别表 = inputs/gamecfg/character_voice.json
(resource_key / l2d_action / voice_name) + 表没覆盖但包内实际存在的类别名。

用法:
  py -3 scripts/extract_cv_voice.py --probe gin_3,neihuada_g,guying_g     # 只解码+选词，不落盘
  py -3 scripts/extract_cv_voice.py --sample gin_3,...                    # 小样本落盘到 .diag/_cv
  py -3 scripts/extract_cv_voice.py --all [--jobs 4] [--only a,b] [--limit N]
产物:
  Output/Audio/CV2/cv-<语音包号>/<cue>.ogg
  Output/gallery_v2/skin_voice.json  {皮肤: {cv, idx, src, l2d:{动作组:[路径]}, tap:{}, lines:[]}}
"""
import os, sys, re, json, tempfile, argparse, collections
from concurrent.futures import ThreadPoolExecutor
import sys as _p_sys, os as _p_os
_p_sys.path.insert(0, _p_os.path.dirname(_p_os.path.abspath(__file__)))
import paths as P  # 仓库根与外部工具位置：见 scripts/paths.py（AL_ASSETS_ROOT 可覆盖）
import skin_table  # 皮肤表唯一读取口：azdata 快照 + 设备侧权威表逐字段合并（见 scripts/skin_table.py）
import audio_common  # ACB 解码 / ogg 转码唯一实现（与 extract_live2d_voice 共用）

sys.stdout.reconfigure(encoding='utf-8')
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
CUE_DIR = os.path.join(ROOT, 'files', 'AssetBundles', 'cue')
PAINT_DIR = os.path.join(ROOT, 'Output', 'Paintings_v2')
L2D_DIR = os.path.join(ROOT, 'Output', 'Live2D')
SPINE_DIR = os.path.join(ROOT, 'Output', 'Spine_v2')
AZDATA = os.path.join(ROOT, 'inputs', 'azdata')
GAMECFG = os.path.join(ROOT, 'inputs', 'gamecfg')
DIAG = os.path.join(ROOT, '.diag')
DEF_AUDIO = os.path.join(ROOT, 'Output', 'Audio', 'CV2')
DEF_MAP = os.path.join(ROOT, 'Output', 'gallery_v2', 'skin_voice.json')

# META 补桥表（tools/sharecfg_re/48 发布，§108）：游戏配置里「有船行、没有皮肤行」的 META 实体。
# 取包路径的起点是皮肤行，缺行就永远看不见她的包 —— 实测 `cv-970113.b`(灵敏·META，2.3MB)
# 早在 10-01 的 cue 转储里，却被剥后缀借了本体灵敏的 `cv-70109`。
# 档位固定 0：**65/65** 条 `_alter` 基皮行的档位都是 0（`sid//10 == ship_group` 且 `sid%10 == 0`）。
try:
    META_BRIDGE = {k: {'cv': v['group'], 'idx': 0}
                   for k, v in json.load(open(os.path.join(GAMECFG, 'meta_group_bridge.json'),
                                              encoding='utf-8')).items()}
except Exception:
    META_BRIDGE = {}
    print('!! 缺 inputs/gamecfg/meta_group_bridge.json（跑 py -3 tools/sharecfg_re/'
          '48_publish_meta_group_bridge.py）——META 补桥实体的语音会继续借同船别人的包',
          file=sys.stderr)

VGMSTREAM = P.VGMSTREAM

# 皮肤目录名里的「后处理变体」：同一皮肤的另一张画法，语音与皮肤序号都不受影响。
# ⚠️ 不含 _g/_meta/_asmr —— 它们是独立皮肤（guying_g 在皮肤表里有自己的行、idx=9），剥掉会串到基础皮肤。
VAR = re.compile(r'(_hx|_n|_rw|_bj|_jz|_alter|_heihei|_hei)+$')
# ── 后缀三分类（2026-10-02 用户领域裁定定下来的口径，见 docs/TROUBLESHOOTING.md §83）──
# 旧 `VAR` 是**一次贪婪剥掉整串**，于是 `X_alter_n`（改造皮肤的另一张画）被直接剥回 `X`
# —— 拿到的是**改造之前**那套皮肤的语音包。按来源分档实测影响 55 个皮肤名。
#   · 画法后缀：同一张皮肤的另一幅画/层 ⇒ 可以一层层剥，每剥一层都要重新查行。
ART_SUF = re.compile(r'(_n|_hx|_rw|_bj|_jz)$')
#   · `_alter` 改造：**同一个角色的另一套皮肤**（用户口径"相当于皮肤"）⇒ 允许剥，
#     但只能作为**最后一级**回退（先给它自己的行留位置），且剥完仍要逐层查行。
ALTER_SUF = re.compile(r'_alter$')
#   · `_hei`/`_heihei` 黑化：**独立发声实体** ⇒ 既不剥、也不许走同船回退。
#     拿本体台词派给黑化版，与 §57 判死的 `_wjz` 那三类同源。
HEI_SUF = re.compile(r'(_heihei|_hei)$')
#   · `_alter`/`_memory`/`_dark` 形态族：立绘属于**另一张卡**（META / 「记忆」/ 「暗黑」形态），
#     不是宿主船的皮肤。用户 2026-10-03 拍板：画廊里不进皮肤区、单独成档。
#     ⚠️ 语音层仍按 §83 允许 `_alter` 末级回退到本体（那是"没有自己的行就别错派"的取数规则），
#     与画廊的分区规则是两回事，别拿这条去改语音层。
FORM_SUF = re.compile(r'_(alter|memory|dark)$')
# 「第几号皮肤」尾缀：定位船名(stem)时要剥掉；_g/_h 这类不带数字的也是独立皮肤
SKIN_TAIL = re.compile(r'(_\d+|_h|_g|_meta|_asmr|_gv|_rw|_bj|_jz|_alter|_heihei|_hei)$')
SONG = re.compile(r'^vocal_')           # 歌曲人声，不是台词
EVENT = re.compile(r'_ex(\d+)$')        # 活动限定台词后缀：导出并列出，但不进点击/动作触发

# character_voice 表没覆盖、但包里实际存在的类别名 → 中文标签
EXTRA_LABEL = {
    'get': '获得', 'unlock': '获得', 'present_like': '秘书舰喜欢', 'present_dislike': '秘书舰不喜欢',
    'title': '标题', 'chime': '互动彩蛋', 'extra': '额外',
    'skill_1': '技能1', 'skill_2': '技能2',
}
# 点击触发用的触摸类别（不同船包里写法不一：touch / touch_1 都算普通触摸）
TAP_CATS = {'touch': 'touch_body', 'touch_1': 'touch_body',
            'touch_2': 'touch_special', 'touch_head': 'touch_head'}


def load_table():
    """cue 基名 → {cat, label, l2d_action, spine_action}。"""
    rows = json.load(open(os.path.join(GAMECFG, 'character_voice.json'), encoding='utf-8'))
    by_cue = {}
    for cat, r in rows.items():
        rk = (r.get('resource_key') or cat).strip() or cat
        ent = {'cat': cat, 'label': (r.get('voice_name') or cat).strip() or cat,
               'l2d_action': (r.get('l2d_action') or '').strip(),
               'spine_action': (r.get('spine_action') or '').strip()}
        by_cue.setdefault(rk, ent)
        by_cue.setdefault(cat, by_cue[rk])
    for k, v in EXTRA_LABEL.items():
        by_cue.setdefault(k, {'cat': k, 'label': v, 'l2d_action': '', 'spine_action': ''})
    for i in range(1, 10):        # main_1..main_9 / feeling1..9 本身就是带数字的类别名
        by_cue.setdefault('main_%d' % i, {'cat': 'main%d' % i, 'label': '主界面%d' % i,
                                          'l2d_action': 'main_%d' % i, 'spine_action': 'normal'})
        by_cue.setdefault('feeling%d' % i, {'cat': 'feeling%d' % i, 'label': '心情%d' % i,
                                            'l2d_action': 'feeling%d' % i, 'spine_action': 'normal'})
    for i in range(1, 20):        # -battle.b 内常见 link8..link11，character_voice 只列到 link7
        by_cue.setdefault('link%d' % i, {'cat': 'link%d' % i, 'label': '战场互动%d' % i,
                                         'l2d_action': '', 'spine_action': ''})
    return by_cue


CUE2CAT = load_table()
CATS_SORTED = sorted(CUE2CAT, key=len, reverse=True)      # 最长前缀优先


def split_cue(n):
    """cue 名 → (类别基名, 皮肤序号 or None, 活动码 or None)；切不出类别时返回 None。"""
    ev = None
    m = EVENT.search(n)
    if m:
        ev, n = m.group(1), n[:m.start()]
    for c in CATS_SORTED:
        if n == c:
            return c, None, ev
        if n.startswith(c + '_') and n[len(c) + 1:].isdigit():
            return c, int(n[len(c) + 1:]), ev
    return None, None, ev


def load_skin_rows():
    """painting（磁盘皮肤名）→ [(语音包号, 包内档位, 表行主键)]，按 (包号, 档位) 升序。

    ⚠️ 三个量**各自权威**，谁也不是谁的算式（旧版在这里写 `id//10, id%10`，把三件事当一件，
    于是台词层拿 `cv*10+idx` 反推主键会撞船，见 docs/TROUBLESHOOTING.md §86）：
      · **语音包号 = 表里的 `ship_group`**（实测 2865 行全有值；`aisaikesi_10` 行 137090 → 10709）；
      · **表行主键 = `id`**，只能查、不能推；
      · **包内档位**：老号段（`id//10 == ship_group`）就是 `id % 10`；皮肤序号上到 10 之后游戏
        另开 `+3000` 号段（28 行，偏移分布实测只有 0 与 3000 两种），那里 `id % 10` 是
        **批次内顺序号**（按上线顺序，不是皮肤序号：`lafei_11`=0 / `lafei_10`=1 / `lafei_12`=2），
        档位 = `10 + 批次顺序号`。8 个多行组的顺序号全部连续无重复。
    档位算不出来的行（偏移既不是 0 也不是 3000，如 900xxx 剧情档）留 `None`，由调用方回退，
    **不许猜一个档**。

    ⚠️ 表键一律小写归一：皮肤表里 `2B`/`A2`/`HDN101` 这类是大写，而磁盘目录名是小写，
    原样查表会让 145 张明明有包的皮肤掉进「无解」（2026-09-27 普查 499 无解时查出）。"""
    d = skin_table.load()
    by = collections.defaultdict(list)
    for k, r in d.items():
        if not isinstance(r, dict):
            continue
        p = str(r.get('painting') or '').strip()
        if not p:
            continue
        sid = int(r.get('id') or k)
        grp = r.get('ship_group')
        if not isinstance(grp, int):
            continue
        off = sid // 10 - grp
        tier = sid % 10 if off == 0 else (10 + sid % 10 if off == 3000 else None)
        by[p.lower()].append((grp, tier, sid))
    return {p: sorted(v, key=lambda t: (t[0], t[1] if t[1] is not None else 1 << 30))
            for p, v in by.items()}


def gallery_keys(extra=None):
    keys = set()
    if os.path.isdir(PAINT_DIR):
        for f in os.listdir(PAINT_DIR):
            if f.lower().endswith('.png') and not f.startswith(('_', '.')):
                keys.add(os.path.splitext(f)[0])
    for d in (L2D_DIR, SPINE_DIR):
        if os.path.isdir(d):
            for name in os.listdir(d):
                if not name.startswith(('_', '.')) and os.path.isdir(os.path.join(d, name)):
                    keys.add(name)
    # 换入前的新皮肤只在临时区（.diag/pipeline）。audio 阶段跑在 swap-in 之前，
    # 不扫这里就会出现「4 个有 Spine 的新皮肤有声音、5 个新船/3 个纯皮肤/2 个 Live2D 没声音」
    # ——不是表藏了，是这些 painting 根本没进语音映射（2026-10-23 实测）。
    if extra:
        for sub, d in (('Paintings_v2', os.path.join(extra, 'Paintings_v2')),
                       ('Spine_v2', os.path.join(extra, 'Spine_v2')),
                       ('Live2D', os.path.join(extra, 'Live2D'))):
            if not os.path.isdir(d):
                continue
            if sub == 'Paintings_v2':
                for f in os.listdir(d):
                    if f.lower().endswith('.png') and not f.startswith(('_', '.')):
                        keys.add(os.path.splitext(f)[0])
            else:
                for name in os.listdir(d):
                    if not name.startswith(('_', '.')) and os.path.isdir(os.path.join(d, name)):
                        keys.add(name)
    return sorted(keys)


def banks_on_disk():
    """扫描主包 `cv-<id>.b` 与变体包 `cv-<id>-{battle,gift}.b`。

    返回 `{cv_id: [主包路径, -battle.b 路径, -gift.b 路径]}`（按主包优先排序）。
    """
    order = {'': 0, 'battle': 1, 'gift': 2}
    grouped = collections.defaultdict(list)
    for f in os.listdir(CUE_DIR):
        m = re.match(r'^cv-(\d+)(?:-(battle|gift))?\.b$', f)
        if m:
            cid, suf = int(m.group(1)), m.group(2) or ''
            grouped[cid].append((order.get(suf, 9), f, os.path.join(CUE_DIR, f)))
    return {cid: [p for _, _, p in sorted(v)] for cid, v in grouped.items()}


def ship_stem(k):
    """皮肤目录名 → 船名（反复剥掉画法变体与皮肤尾缀）。"""
    s, prev = k, None
    while s != prev:
        prev = s
        s = SKIN_TAIL.sub('', VAR.sub('', s))
    return s


def art_chain(name):
    """原名 + 逐层剥一个「画法后缀」得到的候选链（先长后短）。

    为什么要**逐层**而不是一次剥光：`X_alter_n` 一次剥光会直接变成 `X`，跳过 `X_alter`
    这个"改造版自己那一行"；逐层剥才能在 `X_alter` 上停下来（实测影响 37 个皮肤名）。"""
    out, cur = [name], name
    while True:
        m = ART_SUF.search(cur)
        if not m:
            return out
        cur = cur[:m.start()]
        out.append(cur)


def row_candidates(kl):
    """一个皮肤名「该用哪一行的数据」候选序列（按优先级，全部小写）。

    这是**唯一的**一份三分类落地：语音归属（`resolve`）与台词归属（`build_skin_words`）都从这里取，
    免得同一套语义在两个脚本里各写一遍、改一处漏一处（本轮台词层就是这么漏掉 12 个黑化键的）。
      · 画法后缀：逐层剥，每层都是一个合法候选（同一张皮肤的另一幅画）；
      · 黑化后缀：到此为止 —— 独立发声实体，不产生任何回退候选；
      · 改造后缀：放在**最后** —— 同一角色的另一套皮肤，实在没有自己的行才借用本体。"""
    out = art_chain(kl)
    stem = out[-1]
    if HEI_SUF.search(stem):
        return out
    if ALTER_SUF.search(stem):
        for c in art_chain(ALTER_SUF.sub('', stem)):
            if c not in out:
                out.append(c)
    return out


def row_id_for(kl, rows, prefer_cv=None):
    """皮肤名 → 它在皮肤表里那一行的**主键 id**（按 `row_candidates` 的优先级取第一个有行的）。

    ⚠️ 这个 id **不能**由「语音包号 × 10 + 包内档位」反算出来 —— 那是两件不同的事：
      · 表主键：老批次恰好长得像 `cv*10+idx`；皮肤序号上到 10 之后游戏换了号段
        （第二位 0→3，如 `aisaikesi_10` = **137090**、`z23_10` = 431232、`biaoqiang_10` = 231211），
        末位是批次内顺序号、不是皮肤序号；
      · 包内档位：`cv-10709.b` 里那条 cue 叫 `touch_1_10`。
    拿算术式当主键，`10709*10+10 = 107100` 会进位撞进**下一艘船**的行（实测撞上约克城II）。

    `prefer_cv`：同一个 painting 在表里可能有多行（META/联动给它另开一档，如 `aerjiliya`
    同时有 900419 与 903020）。台词与音频必须出自**同一个发声实体** ⇒ 有语音包号时先挑
    包号一致的那一行，挑不到才退回第一行。漏了这一步会把 9 个 META 档的 262 条台词判成无词。
    """
    for cand in row_candidates(kl):
        hit = rows.get(cand)
        if not hit:
            continue
        if prefer_cv is not None:
            same = [t for t in hit if t[0] == int(prefer_cv)]
            if same:
                hit = same
        return hit[0][2]
    return None


def _counts_no_row(k, rows):
    """no-row 类只计「真无行」或「有正常行但缺包/缺档」。

    有行但**全为 900xxx 独立实体行**（tier=None）的不算：那是该号段的正确形态
    （与下面 unknown-offset 的排除同口径），且游戏永久不给这个号段发语音包
    （实测盘上 cv-900xxx 为 0），无语音可派 ⇒ 不构成降级。解析器对 `_hei`
    「宁缺勿错派」照旧（resolve 不动），只是这里不再把正确形态报成新增
    （2026-11-13 changshehao_hei / nichao_hei 误判，§206）。"""
    r = rows.get(k.lower()) or []
    return not r or not all(t[1] is None and t[2] >= 900000 for t in r)


def degradation_report(res, miss, keys, rows):
    """把「静默降级」点名成清单——供 `scripts/diag/check_degradation.py` 与台账比对。

    这四类今天都有**很小的存量**，所以判据不是"有没有"而是"有没有变多"：
    例行的拉取-还原应当一路绿；只有**新出现**的条目才说明游戏改了形状、需要人看一眼。
    每一项存的是**具体皮肤名**，不是计数——计数会把"3 条旧的换成 3 条新的"这种
    最该报警的情况吞掉。
    """
    kinds = {
        'borrow-pack': sorted(k for k, e in res.items() if e['src'] == 'sibling-base'),
        'tier-allocated': sorted(k for k, e in res.items() if e['src'] == 'sibling-tier'),
        'no-row': sorted(k for k in miss if _counts_no_row(k, rows)),
    }
    # 号段偏移不认识：只算"磁盘上真有这张皮肤、表里也有它的行、但档位推不出来"的那些。
    # ⚠️ 900xxx 剧情/独立实体行**不算降级**——它们的 `ship_group` 存的是组首 id（如 900001 的组是 900001
    #    本身），偏移天然不是 0/+3000，"没有档位"是正确状态（实测这类 372 行、全部 id≥900000）。
    #    但也不能只看 `id≥900000`：900xxx 里有 369 行偏移恰好是 0（如 900269 的组是 90026），
    #    那样会把能用的行误判成剧情行。⇒ 判据是「偏移不认识 **且** 不是 900xxx 号段」。
    odd = []
    for k in keys:
        for cand in row_candidates(k.lower()):
            hit = rows.get(cand)
            if not hit:
                continue
            # load_skin_rows 把"能算出档位"的排在前面，所以第一行就是该用的那一行
            if hit[0][1] is None and hit[0][2] < 900000:
                odd.append(k)
            break
    kinds['unknown-offset'] = sorted(set(odd))
    return kinds


def resolve(keys, rows, banks):
    """皮肤 → {cv, idx or None, src}。idx=None 表示等解码出包内序号档后再定（同船回退）。

    候选一律小写（表已按小写归一，见 load_skin_rows）。后缀按**三分类**处理
    （`ART_SUF` / `ALTER_SUF` / `HEI_SUF`，口径来自 2026-10-02 用户领域裁定，见 §83）：
      1. 这张皮肤自己的行 —— 原名，或逐层剥「画法后缀」后的名字；
      2. 改造版没有自己的行时，允许回退到本体（**同一角色的另一套皮肤**）；
      3. 黑化版（`_hei`/`_heihei`）是**独立发声实体**：既不剥后缀也不走同船回退，直接判无解。
    **不做其它身份后缀剥离**：`_memory/_rank/_heihua/_ex/_wjz` 这类可能是另一个发声实体，
    剥错就是把别人的台词派给它。"""
    res, miss = {}, []
    rows_l = {p.lower(): v for p, v in rows.items()}
    stems = {p: ship_stem(p) for p in rows_l}

    def pick(name, orig):
        """按 `row_candidates` 的优先级找第一个"有行、包在盘上、**档位算得出来**"的。
        src 必须相对**最初那个名字** orig 判定 —— 否则从 `_alter` 回退进来的那一层会把自己
        标成 `row`（本轮实测错过：把"回退"伪装成"命中自有行"，虚报 6 个）。
        ⚠️ META 补桥表排在**皮肤表命中之前**（同一候选名上）：她的包是按她的组号存的，
        不先认桥就会剥到本体、把本体的台词标成她的（`src='strip'`）。"""
        for cand in row_candidates(name):
            b = META_BRIDGE.get(cand)
            if b and b['cv'] in banks:
                return {'cv': b['cv'], 'idx': b['idx'],
                        'src': 'bridge' if cand == orig else 'bridge_strip'}
            hit = [t for t in rows_l.get(cand, []) if t[0] in banks and t[1] is not None]
            if hit:
                return {'cv': hit[0][0], 'idx': hit[0][1],
                        'src': 'row' if cand == orig else 'strip'}
        return None

    def tier_key(t):
        return (t[0], 1 << 30 if t[1] is None else t[1])

    for k in keys:
        kl = k.lower()
        got = pick(kl, kl)
        if got:
            res[k] = got
            continue
        if HEI_SUF.search(row_candidates(kl)[-1]):
            miss.append(k)                       # 独立实体：宁缺勿错派
            continue
        st = ship_stem(kl)
        alt = sorted((t for p in rows_l if stems[p] == st for t in rows_l[p] if t[0] in banks),
                     key=tier_key)
        if alt:
            res[k] = {'cv': alt[0][0], 'idx': None, 'src': 'sibling'}
        else:
            miss.append(k)
    return res, miss


def art_root(k, present):
    """画法变体往上第一个「自己也在表里」的名字 —— 那才是这张皮肤的代表。

    只穿 `ART_SUF`（`_n`/`_hx`…），不穿 `_alter`：改造版是另一套皮肤，有自己的行。"""
    cur, best = k.lower(), k.lower()
    while True:
        m = ART_SUF.search(cur)
        if not m:
            return best
        cur = cur[:m.start()]
        if cur in present:
            best = cur


def form_root(k):
    """这张立绘**属于哪个实体**：只穿画法后缀(`_n`/`_hx`…)，不穿形态后缀。

    `aisaikesi_alter_n` -> `aisaikesi_alter`（META 那张卡自己的无背景版，本来就归它），
    `qiye_dark_memory`  -> `qiye_dark_memory`（企业的 `_dark_memory` 是外来实体，画廊据此判外迁）。
    和 `art_root` 的区别是这里不问"在不在表里"，只要剥到剥不动 —— 分区要的是名字归属，不是取数。"""
    cur = k.lower()
    while True:
        m = ART_SUF.search(cur)
        if not m:
            return cur
        cur = cur[:m.start()]


def assign_pending_idx(res, cue_sets):
    """快照缺行的皮肤分配皮肤序号：取「包内实际存在的序号档」里还没被同船其它皮肤占用的。

    不拿目录名尾缀硬算——实测 `_N`→N-1 这条推断对配置表已知行也只有 78% 正确（lafei_8 实际 idx=5）。
    分不到档的退回基础档 idx=0。

    ⚠️ 画法变体（`X_n`/`X_hx` = 同一张皮肤的另一幅画）**不参与分配**，分配完从 `X` 继承：
    按目录名一个名字占一档，会让变体各吃掉一档（实测 15 个），既让变体播到别的皮肤的台词，
    又把真皮肤该拿的档挤掉（`z23_10_hx/_n/_n_hx` 占走 11/12/13，`z23_11` 被推到 14）。
    """
    present = {k.lower() for k in res}
    pend = collections.defaultdict(list)
    for k, e in res.items():
        if e['idx'] is None and art_root(k, present) == k.lower():
            pend[(e['cv'], ship_stem(k))].append(k)
    for (cv, stem), ks in pend.items():
        used = {e['idx'] for e in res.values() if e['cv'] == cv and e['idx'] is not None}
        tiers = {s for n in cue_sets.get(cv, []) for s in [split_cue(n)[1]] if s is not None}
        free = sorted(tiers - used)
        for k in sorted(ks, key=lambda x: (re.findall(r'\d+', VAR.sub('', x)) or ['999'])[-1]):
            e = res[k]
            if free:
                e['idx'], e['src'] = free.pop(0), 'sibling-tier'
            else:
                e['idx'], e['src'] = 0, 'sibling-base'
    for k, e in res.items():
        if e['idx'] is not None:
            continue
        a = art_root(k, present)
        src = [res[s] for s in res if s.lower() == a and res[s]['idx'] is not None]
        if src:
            e['cv'], e['idx'], e['src'] = src[0]['cv'], src[0]['idx'], 'art-inherit'


def decode_bank(acb, tmp):
    """一个语音包 → {cue 名: wav 路径}（一次 vgmstream 调用取全部流）。"""
    return audio_common.decode_acb(acb, tmp)


def to_ogg(wav, dst):
    audio_common.to_ogg(wav, dst)


def pick_for(names):
    """包内全部流 → {类别: {皮肤序号(基础档记 0): {活动码 or None: cue 名}}}，另给出切不出类别的名字。"""
    by_cat = collections.defaultdict(lambda: collections.defaultdict(dict))
    unknown = []
    for n in names:
        if SONG.match(n):
            continue
        cat, sidx, ev = split_cue(n)
        if not cat:
            unknown.append(n)
            continue
        by_cat[cat][sidx or 0][ev] = n
    return by_cat, unknown


def tier_for(slots, idx):
    """本皮肤可用台词档：本皮肤序号档优先，逐条（含活动码）回退基础档；别的皮肤的独有台词不进表。"""
    mine, base = slots.get(idx) or {}, slots.get(0) or {}
    return {ev: mine.get(ev, base.get(ev)) for ev in set(mine) | set(base)}


def build_entry(cv, idx, src, names, rel):
    by_cat, unknown = pick_for(names)
    lines, l2d, tap = [], {}, {}
    for cat, slots in sorted(by_cat.items()):
        ent = CUE2CAT.get(cat, {})
        for ev, name in sorted(tier_for(slots, idx).items(), key=lambda kv: str(kv[1])):
            if not name:
                continue
            item = {'cat': cat, 'label': ent.get('label') or cat, 'f': rel(cv, name)}
            if ev:
                item['ev'] = ev
            lines.append(item)
            if not ev:
                if ent.get('l2d_action'):
                    l2d.setdefault(ent['l2d_action'], []).append(item['f'])
                if cat in TAP_CATS:
                    tap[TAP_CATS[cat]] = item['f']
    return ({'cv': cv, 'idx': idx, 'src': src,
             'l2d': {g: sorted(v) for g, v in sorted(l2d.items())},
             'tap': tap, 'lines': lines}, unknown)


def _bank_sources_path(dst_dir):
    return os.path.join(dst_dir, '.sources.json')


def _read_bank_sources(dst_dir):
    p = _bank_sources_path(dst_dir)
    if os.path.isfile(p):
        try:
            d = json.load(open(p, encoding='utf-8'))
            return d if isinstance(d, dict) else None
        except Exception:
            return None
    return None


def _bank_pending(cv, acb_list, dst_dir, skip_done=False, want=None):
    """返回本轮需要解码的源包列表（与 skip_done / .sources.json 兼容）。"""
    if isinstance(acb_list, str):
        acb_list = [acb_list]
    if not (skip_done and os.path.isdir(dst_dir)):
        return list(acb_list)
    have = sorted(os.path.splitext(f)[0] for f in os.listdir(dst_dir)
                  if f.endswith('.ogg') and os.path.getsize(os.path.join(dst_dir, f)) >= 1024)
    if not have:
        return list(acb_list)
    # 兼容存量 958 个已解主包但无 .sources.json 的目录：视主包已解，仅补解未记录的变体包
    sources = _read_bank_sources(dst_dir)
    if sources is None:
        sources = {}
        main_name = 'cv-%d.b' % cv
        for p in acb_list:
            if os.path.basename(p) == main_name:
                sources[main_name] = os.path.getsize(p)
    pending = [p for p in acb_list
               if sources.get(os.path.basename(p)) != os.path.getsize(p)]
    if pending:
        return pending
    if want and not all(w in have for w in want):
        return list(acb_list)
    return []


def process_bank(cv, acb_list, out_audio, skip_done=False, want=None):
    if isinstance(acb_list, str):
        acb_list = [acb_list]
    dst_dir = os.path.join(out_audio, 'cv-%d' % cv)
    os.makedirs(dst_dir, exist_ok=True)
    have = sorted(os.path.splitext(f)[0] for f in os.listdir(dst_dir)
                  if f.endswith('.ogg') and os.path.getsize(os.path.join(dst_dir, f)) >= 1024)
    pending = _bank_pending(cv, acb_list, dst_dir, skip_done=skip_done, want=want)
    if not pending:
        return cv, have
    if skip_done and have and want and len(pending) == len(acb_list) and not all(w in have for w in want):
        lack = sorted(w for w in want if w not in have)
        print('  cv-%d 复用不成立：缺 %d 条（%s …）⇒ 整包重解'
              % (cv, len(lack), ', '.join(lack[:4])), flush=True)
    sources = _read_bank_sources(dst_dir)
    if sources is None:
        sources = {}
        main_name = 'cv-%d.b' % cv
        for p in acb_list:
            if have and os.path.basename(p) == main_name:
                sources[main_name] = os.path.getsize(p)
    with tempfile.TemporaryDirectory(dir=DIAG) as tmp:
        for i, acb in enumerate(pending):
            sub = os.path.join(tmp, 'b%d' % i)
            os.makedirs(sub, exist_ok=True)
            names = decode_bank(acb, sub)
            keep = [n for n in names if not SONG.match(n)]
            for n in keep:
                to_ogg(names[n], os.path.join(dst_dir, n + '.ogg'))
            sources[os.path.basename(acb)] = os.path.getsize(acb)
    # 写入本目录已消费的源包台账（仅记录本次实际在盘且已处理/继承的包）
    json.dump(sources, open(_bank_sources_path(dst_dir), 'w', encoding='utf-8'),
              ensure_ascii=False, indent=1, sort_keys=True)
    all_have = sorted(os.path.splitext(f)[0] for f in os.listdir(dst_dir)
                      if f.endswith('.ogg') and os.path.getsize(os.path.join(dst_dir, f)) >= 1024)
    return cv, all_have


NPC_LABELS = {'chuxi': '除夕问候', 'genghuan': '更换外形', 'huodong': '活动问候',
              'qingrenjie': '情人节', 'shengdan': '圣诞节', 'wansheng': '万圣节',
              'xinnian': '新年', 'zhongqiu': '中秋', 'login': '登录', 'mail': '邮件提醒',
              'touch': '普通触摸', 'mission': '任务提醒', 'mission_complete': '任务完成',
              'expedition': '委托完成', 'home': '回港'}


def npc_label(cue):
    """秘书舰 cue 名 → 中文标签。cue 名与表里的台词字段名**逐字相同**，不做任何语义推断。"""
    if cue.startswith('chime_'):
        return '报时 %d 点' % int(cue.split('_', 1)[1])
    if re.fullmatch(r'main_\d+', cue):
        return '秘书舰台词 %s' % cue.split('_', 1)[1]
    return NPC_LABELS.get(cue) or (CUE2CAT.get(cue) or {}).get('label') or cue


def load_npc_voice_table():
    """`inputs/gamecfg/npc_voice.json`（47 号脚本从 secretary_special_ship 发布）。缺表就返回空。"""
    p = os.path.join(ROOT, 'inputs', 'gamecfg', 'npc_voice.json')
    return json.load(open(p, encoding='utf-8')) if os.path.exists(p) else {}


def npc_entry(cv, names, rel):
    """一个秘书舰形态 → 一条皮肤语音映射。

    ⚠️ **不复用 `build_entry`**：那条路径把 `main_1..5` 当成"皮肤 1..5 的档位"、
    把 `chime_0..23` 经 `split_cue` 判成"第 N 个皮肤的 chime"⇒ 24 条报时会折叠成 1 条。
    秘书舰包是**一个形态一个包**，包内每条 cue 就是一句独立台词，直接平铺。
    `l2d`/`tap` 留空：这些立绘没有 Live2D 模型，"点画面出声"那条链对它们不存在（不假装）。
    """
    lines = [{'cat': n, 'label': npc_label(n), 'f': rel(cv, n)} for n in sorted(names)]
    return {'cv': cv, 'idx': 0, 'src': 'npc', 'l2d': {}, 'tap': {}, 'lines': lines}


def run(skin_keys, mode, out_audio, map_path, jobs, skip_done=False):
    rows = load_skin_rows()
    banks = banks_on_disk()
    if not banks:
        print('!! %s 下没有任何 cv-*.b' % CUE_DIR)
        return 2
    if not os.path.exists(VGMSTREAM):
        print('!! 缺 vgmstream: %s' % VGMSTREAM)
        return 2
    os.makedirs(DIAG, exist_ok=True)
    res, miss = resolve(skin_keys, rows, banks)
    need = sorted({e['cv'] for e in res.values()})
    print('皮肤 %d | 可定位包 %d | 无解 %d | 需解码 %d 包 | 来源 %s'
          % (len(skin_keys), len(res), len(miss), len(need),
             dict(collections.Counter(e['src'] for e in res.values()))))
    rel = lambda cv, n: 'Audio/CV2/cv-%d/%s.ogg' % (cv, n)

    cue_sets = {}
    if mode == 'probe':
        for cv in need:
            merged = set()
            with tempfile.TemporaryDirectory(dir=DIAG) as tmp:
                for i, acb in enumerate(banks[cv]):
                    sub = os.path.join(tmp, 'b%d' % i)
                    os.makedirs(sub, exist_ok=True)
                    merged.update(decode_bank(acb, sub).keys())
            cue_sets[cv] = sorted(merged)
    else:
        os.makedirs(out_audio, exist_ok=True)
        if skip_done:
            to_do = sum(1 for cv in need
                        if _bank_pending(cv, banks[cv], os.path.join(out_audio, 'cv-%d' % cv),
                                         skip_done=True))
            print('增量：全部已最新 %d / %d，需新解/补变体 %d 个包组'
                  % (len(need) - to_do, len(need), to_do), flush=True)
        done = fail = 0
        with ThreadPoolExecutor(max_workers=max(1, jobs)) as ex:
            futs = [ex.submit(process_bank, cv, banks[cv], out_audio, skip_done) for cv in need]
            for f in futs:
                try:
                    cv, names = f.result()
                    cue_sets[cv] = names
                except Exception as e:
                    fail += 1
                    print('!! 语音包失败:', str(e)[:200])
                    continue
                done += 1
                if done % 25 == 0 or done == len(need):
                    print('  已导出 %d/%d 包 (失败 %d)' % (done, len(need), fail))
    assign_pending_idx(res, cue_sets)
    deg = degradation_report(res, miss, skin_keys, rows)
    print('静默降级清单（逐项点名，台账比对交给 check_degradation.py）: %s'
          % {k: len(v) for k, v in sorted(deg.items())})
    os.makedirs(DIAG, exist_ok=True)
    json.dump(deg, open(os.path.join(DIAG, 'degradation_now.json'), 'w', encoding='utf-8'),
              ensure_ascii=False, indent=1, sort_keys=True)

    map_out, unknown_all = {}, collections.Counter()
    for k in skin_keys:
        cv = res.get(k, {}).get('cv')
        if not cv or not cue_sets.get(cv):
            continue
        e = res[k]
        ent, unk = build_entry(cv, e['idx'], e['src'], cue_sets[cv], rel)
        for n in unk:
            unknown_all[n] += 1
        if ent['lines']:
            map_out[k] = ent
    # ---------- 秘书舰 NPC（领航员-TB / 领洋者-娜比娅 / 探索者-艾普洛）----------
    # 包号来自 `secretary_special_ship` 的 `voice` 列（cv-1000..cv-3300 共 13 个）。
    # 这 41 张立绘**不在皮肤表里** ⇒ 上面「皮肤行 → ship_group → 包号」那条取包路径完全看不到它们，
    # 所以它们一直是"无声无词"——不是没有音频，是从来没人去解那 13 个包。
    # 本段只往 map_out 里加自己那 41 个键；`skin_keys` 不含它们 ⇒ 本轮的撤回逻辑不会误伤。
    npc_tab = load_npc_voice_table()
    npc_added, npc_cue = 0, 0
    if npc_tab and mode != 'probe':
        need_npc = sorted({int(str(r['voice_pack']).split('-')[1])
                           for r in npc_tab.values() if str(r.get('voice_pack') or '').startswith('cv-')})
        for cv in need_npc:
            if cv in cue_sets:
                continue
            if cv not in banks:
                print('  !! 秘书舰语音包缺源: cv-%d.b（源包目录 %s）' % (cv, CUE_DIR))
                continue
            _, names = process_bank(cv, banks[cv], out_audio, skip_done)
            cue_sets[cv] = names
        for stem, r in sorted(npc_tab.items()):
            vp = str(r.get('voice_pack') or '')
            if not vp.startswith('cv-'):
                continue
            names = cue_sets.get(int(vp.split('-')[1])) or []
            ent = npc_entry(int(vp.split('-')[1]), names, rel)
            if ent['lines']:
                map_out[stem] = ent
                npc_added += 1
                npc_cue += len(ent['lines'])
        print('秘书舰 NPC：解码 %d 包 → %d 张立绘挂上语音，台词条目 %d 条'
              % (len(need_npc), npc_added, npc_cue))
        if npc_added:
            chk = map_out.get('linghangyuan1_2') or {}
            # ⚠️ 必须对着**本轮实际落盘的目录**量：`--sample` 模式产物在 .diag/_cv/CV2 下，
            #    写死 Output/ 会把 44 条全部误报成"磁盘缺文件"（本轮真撞到过一次）。
            have = [l['f'] for l in chk.get('lines') or []]
            gone = [f for f in have
                    if not os.path.exists(os.path.join(out_audio, f.split('CV2/', 1)[-1]))]
            print('  抽查 linghangyuan1_2：台词 %d 条，磁盘缺文件 %d 条%s'
                  % (len(have), len(gone), ('：' + ', '.join(gone[:4])) if gone else ''))
            if gone:
                return 2
    print('映射 %d 皮肤 | 可点击(有触摸) %d | 台词条目 %d | 未识别 cue 种类 %d'
          % (len(map_out), sum(1 for e in map_out.values() if e['tap']),
             sum(len(e['lines']) for e in map_out.values()), len(unknown_all)))
    if unknown_all:
        print('  未识别 cue 前 12:', [u for u, _ in unknown_all.most_common(12)])
    probe = ['detail', 'home', 'main_1', 'touch_1', 'touch_2', 'touch_head']
    for k in skin_keys:
        e = map_out.get(k)
        if not e:
            print('  %-18s 无语音' % k)
            continue
        got = {p: [l['f'].rsplit('/', 1)[1] for l in e['lines'] if l['cat'] == p] for p in probe}
        print('  %-18s cv=%-8d idx=%-2d src=%-13s 动作组=%-3d 台词=%-3d tap=%s %s'
              % (k, e['cv'], e['idx'], e['src'], len(e['l2d']), len(e['lines']),
                 sorted(e['tap']), json.dumps(got, ensure_ascii=False)))
    if map_path and mode != 'probe':
        old = {}
        if os.path.exists(map_path):
            try:
                old = json.load(open(map_path, encoding='utf-8'))
            except Exception:
                old = {}
        # 合并是**必须**的（增量跑时不能把本轮没看的皮肤抹掉），但只合并就会留下
        # "归属规则改了、错映射还在"：本轮把 12 个黑化版判成无解之后，它们仍以
        # src=strip 挂着本体的包（90302/30405/10705…），画廊照样能播——错派被缓存吃掉了。
        # ⇒ 撤回范围严格限定在**本轮看过的键**里，且只撤"算不出归属"或"包号已变"这两种，
        #   其余（有行但没台词等）保守留着，不误伤增量跑。
        retracted = []
        for k in skin_keys:
            if k in map_out or k not in old:
                continue
            r = res.get(k)
            if r is None or old[k].get('cv') != r['cv']:
                old.pop(k)
                retracted.append(k)
        old.update(map_out)
        os.makedirs(os.path.dirname(map_path), exist_ok=True)
        json.dump(old, open(map_path, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
        print('映射表: %s（%d 皮肤）%s' % (map_path, len(old),
              f'｜撤回本轮已不该存在的陈旧映射 {len(retracted)} 条 {retracted[:6]}'
              if retracted else ''))
    if miss:
        p = os.path.join(DIAG, '_cv_voice_miss.json')
        json.dump(sorted(miss), open(p, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
        print('无解清单: %s（%d）' % (p, len(miss)))
    return 0


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--probe', metavar='K1,K2')
    ap.add_argument('--sample', metavar='K1,K2')
    ap.add_argument('--all', action='store_true')
    ap.add_argument('--only', default='')
    ap.add_argument('--limit', type=int, default=0)
    ap.add_argument('--jobs', type=int, default=4)
    ap.add_argument('--out-dir', default='')
    ap.add_argument('--map', default='')
    ap.add_argument('--skip-done', action='store_true',
                    help='磁盘上已解过的包不再解码，只复用现有 ogg 重建映射（增量重跑）')
    ap.add_argument('--work', default='',
                    help='额外扫描的临时区（.diag/pipeline）：换入前的新皮肤只在这里')
    a = ap.parse_args()
    keys = gallery_keys(a.work or None)
    sel = [x for x in (a.probe or a.sample or a.only).split(',') if x]
    if a.probe:
        sys.exit(run([k for k in keys if k in sel], 'probe', '', None, a.jobs))
    if a.sample:
        sys.exit(run([k for k in keys if k in sel], 'sample',
                     a.out_dir or os.path.join(DIAG, '_cv', 'CV2'),
                     a.map or os.path.join(DIAG, 'skin_voice_sample.json'), a.jobs))
    if a.all:
        if sel:
            keys = [k for k in keys if k in sel]
        if a.limit:
            keys = keys[:a.limit]
        sys.exit(run(keys, 'all', a.out_dir or DEF_AUDIO, a.map or DEF_MAP, a.jobs,
                   skip_done=a.skip_done))
    print(__doc__)
    sys.exit(1)
