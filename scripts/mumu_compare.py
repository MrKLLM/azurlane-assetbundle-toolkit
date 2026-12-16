# -*- coding: utf-8 -*-
"""跨版本 AssetBundle 语义比较（供实时更新复用已审计判据）。

核心比较逻辑与 2026-12-14 的 200 样本审计共用 `diag.audit_size_diff_content`，
保证「界面复核结果」和「审计报告」不是两套口径：
  - 忽略 AssetBundle 的 CAB 依赖哈希 / preload pathID 与 sactx 包哈希名；
  - Texture2D 比像素(RGBA)+尺寸，TextAsset 比文本，Sprite 比矩形+渲染像素，
    Mesh 比导出文本，其余对象比归一化 typetree（忽略 m_PathID/m_FileID/m_Offset）；
  - 产物：content-identical / texture-pixels-only / texture-dims-changed /
    structure-changed / other-content-changed / same-decoded-partial / error。

注意：这里只比较解码后的语义内容，不替代逐字节哈希；用于决定旧包是否值得替换。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from diag import audit_size_diff_content as _audit  # noqa: E402

OUTCOME_LABELS = {
    'content-identical': '内容一致（重建）',
    'texture-pixels-only': '仅纹理像素微差',
    'texture-dims-changed': '纹理尺寸变化',
    'structure-changed': '结构变化',
    'other-content-changed': '内容变化',
    'same-decoded-partial': '部分对象未判定',
    'error': '比较失败',
    'raw-content-changed': '配置源包（原样替换）',
}
CHANGED_OUTCOMES = {'texture-pixels-only', 'texture-dims-changed', 'structure-changed', 'other-content-changed'}


def outcome_label(outcome):
    return OUTCOME_LABELS.get(outcome, outcome or '')


def compare_bytes(local_bytes, device_bytes, name=''):
    """比较本地旧包与设备新包。仅对 UnityFS 包做语义比较。

    返回 dict(outcome, verdict, diffs, detail, comparable, error)。
    不是 UnityFS 或任一侧解包失败时 comparable=False/outcome=error，由调用方回退到旧逻辑。
    """
    if not (local_bytes.startswith(b'UnityFS\0') and device_bytes.startswith(b'UnityFS\0')):
        return dict(outcome='error', verdict='error', diffs=['not-unityfs'], detail={},
                    comparable=False, error='not-unityfs')
    try:
        old_sig = _audit._signature(local_bytes, name)
        new_sig = _audit._signature(device_bytes, name)
        verdict, diffs, detail = _audit.compare_signatures(old_sig, new_sig)
    except Exception as exc:  # 保留原始异常类别，便于定位坏包
        return dict(outcome='error', verdict='error', diffs=['decode'], detail={},
                    comparable=True, error=type(exc).__name__)
    if verdict == 'content-identical':
        outcome = 'content-identical'
    elif verdict == 'different-structure':
        outcome = 'structure-changed'
    elif verdict == 'same-decoded-partial':
        outcome = 'same-decoded-partial'
    else:
        outcome = _audit.classify_sample(dict(verdict=verdict, diffs=diffs, detail=detail))
    return dict(outcome=outcome, verdict=verdict, diffs=diffs, detail=detail, comparable=True, error=None)


def is_changed(outcome):
    return outcome in CHANGED_OUTCOMES


def summary(outcome, detail=None):
    """给界面/计划用的一行摘要，不改变判据。"""
    label = outcome_label(outcome)
    if outcome == 'texture-pixels-only' and detail:
        td = detail.get('texture_diff') or []
        vals = [x for x in td if 'diff_pixel_fraction' in x]
        if vals:
            worst = max(vals, key=lambda x: x['diff_pixel_fraction'])
            pct = round(worst['diff_pixel_fraction'] * 100, 2)
            label += f"（{pct}% 像素，最大通道差 {worst['max_channel_diff']}）"
    return label
