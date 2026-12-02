#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""人工裁定正本：权威表拿不到、又不许按名字猜的字段在这里补，带出处。

设计约束（2026-12-02）：
  · 正本放 `annotations/manual_overrides.json`（和 bg_char_labels 一样属人工标注，不进
    `inputs/*/MANIFEST.json` 的机器派生台账），改动可 review、可回滚；
  · 只允许补白名单字段；每条必须写 `via`（依据）与 `at`（日期），没有出处不写；
  · 消费方是 `build_ship_meta.py`（写 `manual_via` 留痕）与
    `scripts/diag/ship_meta_authority_diff.py`（方向性判据放行）。
"""
import datetime
import json
import os
import tempfile

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
PATH = os.path.join(ROOT, 'annotations', 'manual_overrides.json')
FIELDS = ('rarity', 'rarity_code', 'type', 'type_code', 'cn', 'category', 'faction')
CATEGORIES = ('ship', 'story', 'other')


def blank():
    return {'schema_version': 1,
            'purpose': '权威表缺失字段的人工裁定；每条必须带 via（依据）与 at（日期）',
            'entries': {}, 'nationality_labels': {}}


def load():
    try:
        d = json.load(open(PATH, encoding='utf-8'))
    except Exception:
        return blank()
    d.setdefault('entries', {})
    d.setdefault('nationality_labels', {})
    return d


def save(d):
    """原子写：先同目录临时文件再 os.replace，避免中途失败留下半份裁定。"""
    os.makedirs(os.path.dirname(PATH), exist_ok=True)
    body = json.dumps(d, ensure_ascii=False, indent=1) + '\n'
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(PATH), suffix='.tmp')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            f.write(body)
        os.replace(tmp, PATH)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    return len(body.encode('utf-8'))


def _clean(v):
    return str(v or '').strip()


def set_entry(d, key, field, value, via):
    """按 stem/base_painting 补一个字段；返回错误串或 None。"""
    key, field, via = _clean(key), _clean(field), _clean(via)
    value = _clean(value)
    if not key or not key.replace('_', '').isalnum():
        return '键只能是拼音 stem'
    if field not in FIELDS:
        return '字段不在白名单：' + field
    if not value:
        return '值不能为空'
    if not via:
        return '必须写依据（via），不许无出处裁定'
    if field == 'category' and value not in CATEGORIES:
        return 'category 只能是 ship/story/other'
    if field in ('rarity_code', 'type_code') and not value.lstrip('-').isdigit():
        return '码字段必须是整数'
    rec = d['entries'].setdefault(key, {'fields': {}, 'via': via,
                                        'at': datetime.date.today().isoformat()})
    rec['fields'][field] = (int(value) if field.endswith('_code') else value)
    rec['via'] = via
    rec['at'] = datetime.date.today().isoformat()
    return None


def set_label(d, code, faction, via):
    """给一个新阵营码补官方标签（如 118 → 联动-2.5次元的诱惑）。"""
    code, via = _clean(code), _clean(via)
    faction = _clean(faction)
    if not code.isdigit():
        return '阵营码必须是整数'
    if not faction or not via:
        return '标签和依据都不能为空'
    d['nationality_labels'][code] = {'faction': faction, 'via': via,
                                     'at': datetime.date.today().isoformat()}
    return None
