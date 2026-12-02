#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""权威闸门两条新判据的正/反向对照（2026-12-02，§230）。

闸门里的判据不能只靠"跑一遍全绿"——绿可能只是判据恒真。这里对
`nationality_code_fix` / `group_table_fix` 各造正向与反向样本，
要求正向 True、反向一律 False，退出码即结论。
"""
import importlib.util
import os
import sys
from types import SimpleNamespace

sys.stdout.reconfigure(encoding='utf-8')
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))

spec = importlib.util.spec_from_file_location(
    'smd', os.path.join(ROOT, 'scripts', 'diag', 'ship_meta_authority_diff.py'))
smd = importlib.util.module_from_spec(spec)
spec.loader.exec_module(smd)

mod = SimpleNamespace(
    NATIONALITY={97: 'META', 118: '联动-2.5次元的诱惑'},
    TYPE={1: '驱逐'},
    SHIP_GROUPS={970113: {'nationality': 97, 'type': 1},
                 970114: {'nationality': 97, 'type': 1},
                 1180001: {'nationality': 118, 'type': 6}},
)
K = 'lilisha'
cases = []


def add(name, got, want):
    cases.append((name, bool(got), bool(want)))


# ---- 阵营码补映射：只有「码不变 + 旧标签是兜底 + 新标签逐字等于码表」才放行 ----
old = {'nationality_code': 118, 'faction': '其他'}
add('阵营码 118 其他→官方标签', smd.nationality_code_fix(
    (K, 'faction', '其他', '联动-2.5次元的诱惑'),
    {'nationality_code': 118, 'faction': '联动-2.5次元的诱惑'}, old, mod.NATIONALITY), True)
add('反向：官方标签→其他', smd.nationality_code_fix(
    (K, 'faction', '联动-2.5次元的诱惑', '其他'), old,
    {'nationality_code': 118, 'faction': '联动-2.5次元的诱惑'}, mod.NATIONALITY), False)
add('换码不许放行', smd.nationality_code_fix(
    (K, 'faction', '其他', '联动-2.5次元的诱惑'),
    {'nationality_code': 117, 'faction': '联动-2.5次元的诱惑'}, old, mod.NATIONALITY), False)
add('旧标签不是兜底值不许放行', smd.nationality_code_fix(
    (K, 'faction', '白鹰', '联动-2.5次元的诱惑'),
    {'nationality_code': 118, 'faction': '联动-2.5次元的诱惑'}, old, mod.NATIONALITY), False)
add('新标签与码表不符不许放行', smd.nationality_code_fix(
    (K, 'faction', '其他', '联动-尼尔'),
    {'nationality_code': 118, 'faction': '联动-尼尔'}, old, mod.NATIONALITY), False)
add('改别的列不许放行', smd.nationality_code_fix(
    (K, 'type', '其他', '轻航'),
    {'nationality_code': 118, 'faction': '联动-2.5次元的诱惑'}, old, mod.NATIONALITY), False)

# ---- META 组表补舰级：只有带 group_via + nat=97 + 单向字段变化才放行 ----
old_m = {'faction': '', 'type': '', 'category': 'story'}
new_m = {'group_via': 'group_table:970113', 'nationality_code': 97, 'type_code': 1,
         'faction': 'META', 'type': '驱逐', 'category': 'ship'}
for f, a, b in (('faction', '', 'META'), ('type', '', '驱逐'), ('category', 'story', 'ship')):
    add('META 组表正向 ' + f, smd.group_table_fix((K, f, a, b), new_m, old_m, mod), True)
add('反向 faction META→空', smd.group_table_fix(
    (K, 'faction', 'META', ''), old_m, new_m, mod), False)
add('反向 category ship→story', smd.group_table_fix(
    (K, 'category', 'ship', 'story'), old_m, new_m, mod), False)
add('无 group_via 不许放行', smd.group_table_fix(
    (K, 'faction', '', 'META'), dict(new_m, group_via=''), old_m, mod), False)
add('非 META 组不许放行', smd.group_table_fix(
    (K, 'faction', '', '联动-2.5次元的诱惑'),
    dict(new_m, group_via='group_table:1180001'), old_m, mod), False)
add('组号查不到不许放行', smd.group_table_fix(
    (K, 'faction', '', 'META'), dict(new_m, group_via='group_table:999999'), old_m, mod), False)
add('type_code 与组表不符不许放行', smd.group_table_fix(
    (K, 'type', '', '驱逐'), dict(new_m, type_code=6), old_m, mod), False)
add('旧阵营非空时 category 不许改', smd.group_table_fix(
    (K, 'category', 'story', 'ship'), new_m, dict(old_m, faction='北方联合'), mod), False)
add('cn 列不许借组表放行', smd.group_table_fix(
    (K, 'cn', '灵敏', '凯尔圣'), new_m, old_m, mod), False)

# ---- 人工裁定：只认白名单字段 + 逐字等于裁定值 + 带出处 ----
manual = {'entries': {'lingmin_alter': {
    'fields': {'rarity': '精锐', 'rarity_code': 4},
    'via': 'wiki + 用户 2026-12-02', 'at': '2026-12-02'}}}
new_o = {'manual_via': 'wiki + 用户 2026-12-02', 'rarity': '精锐', 'rarity_code': 4}
old_o = {'rarity': '', 'rarity_code': None}
add('人工裁定正向 rarity', smd.manual_fix(
    ('lingmin_alter', 'rarity', '', '精锐'), new_o, old_o, manual), True)
add('人工裁定正向 rarity_code', smd.manual_fix(
    ('lingmin_alter', 'rarity_code', None, 4), new_o, old_o, manual), True)
add('人工裁定反向：有值→空', smd.manual_fix(
    ('lingmin_alter', 'rarity', '精锐', ''), old_o, new_o, manual), False)
add('人工裁定改别的列不许放行', smd.manual_fix(
    ('lingmin_alter', 'cn', '灵敏', '凯尔圣'), new_o, old_o, manual), False)
add('人工裁定无出处不许放行', smd.manual_fix(
    ('lingmin_alter', 'rarity', '', '精锐'), dict(new_o, manual_via=''), old_o, manual), False)
add('人工裁定值不符不许放行', smd.manual_fix(
    ('lingmin_alter', 'rarity', '', '稀有'), dict(new_o, rarity='稀有'), old_o, manual), False)
add('未裁定的条目不许放行', smd.manual_fix(
    ('other_ship', 'rarity', '', '精锐'), new_o, old_o, manual), False)
add('变体按 base_painting 跟本体裁定', smd.manual_fix(
    ('lingmin_alter_n', 'rarity', '', '精锐'),
    dict(new_o, base_painting='lingmin_alter'), old_o, manual), True)

bad = [n for n, got, want in cases if got != want]
for n, got, want in cases:
    print('%s %s (期望 %s / 实得 %s)' % ('✗' if got != want else '✓', n, want, got))
print('判据对照 %d 条，失败 %d 条' % (len(cases), len(bad)))
sys.exit(1 if bad else 0)
