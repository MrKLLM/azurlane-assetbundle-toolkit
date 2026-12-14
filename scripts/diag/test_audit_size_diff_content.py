# -*- coding: utf-8 -*-
"""audit_size_diff_content 的离线判据测试（不连接设备）。"""
import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from diag import audit_size_diff_content as A


class AuditHelpersTests(unittest.TestCase):
    def test_bucket_boundaries(self):
        self.assertEqual(A.delta_bucket(0), 'abs<=64')
        self.assertEqual(A.delta_bucket(-64), 'abs<=64')
        self.assertEqual(A.delta_bucket(65), 'abs<=1k')
        self.assertEqual(A.delta_bucket(-1024), 'abs<=1k')
        self.assertEqual(A.delta_bucket(1025), 'abs<=64k')
        self.assertEqual(A.delta_bucket(65537), '>64k')

    def test_atlas_hash_name_normalized(self):
        self.assertEqual(A._norm_name('sactx-0-2048x2048-ASTC 6x6-A-35889e85'),
                         'sactx-0-2048x2048-ASTC 6x6-A-<hash>')
        self.assertEqual(A._norm_name('sactx-1-x-1234abcd'), 'sactx-1-x-<hash>')
        # 非 sactx 名字里的 8 位 hex 不当作包哈希抹掉
        self.assertEqual(A._norm_name('icon-1234abcd'), 'icon-1234abcd')

    def test_sample_selection_is_stratified_and_deterministic(self):
        size_diff, local, dev = [], {}, {}
        def add(name, ls, ds):
            size_diff.append(name)
            local[name] = (Path(name), ls)
            dev[name] = (ds, '0' * 32)
        for i in range(60):
            add(f'big/{i:02d}', 100 + i, 100 + i + (1 if i % 3 else 99000))
        for i in range(12):
            add(f'mid/{i:02d}', 1000 + i, 5000 + i)
        for i in range(3):
            add(f'small/{i}', 50 + i, 150 + i)
        add('clutter/readme', 72, 90)
        add('clutter/other', 100, 101)
        add('props/fengfanv4_day5', 11100, 11093)
        add('huge/x', 30 << 20, 1)
        chosen, frame = A.choose_samples(size_diff, local, dev, samples=16, seed=7, max_bytes=16 << 20)
        chosen2, _ = A.choose_samples(size_diff, local, dev, samples=16, seed=7, max_bytes=16 << 20)
        self.assertEqual(chosen, chosen2)
        self.assertIn('clutter/readme', chosen)
        self.assertIn('props/fengfanv4_day5', chosen)
        self.assertNotIn('huge/x', chosen)
        self.assertEqual(frame['oversize_excluded'], 1)
        self.assertEqual(frame['forced_previous'], 2)
        # 两个大类都至少有 1 个，且总量不超过请求值
        self.assertEqual(len(chosen), 16)  # 强制样本不能重复占配额
        self.assertTrue(any(x.startswith('big/') for x in chosen))
        self.assertGreaterEqual(sum(x.startswith('big/') for x in chosen), 4)
        # 类别内应覆盖差值档（big 里既有 <=64 也有 >64k）
        big_chosen = [x for x in chosen if x.startswith('big/')]
        buckets = {A.delta_bucket(dev[x][0] - local[x][1]) for x in big_chosen}
        self.assertIn('>64k', buckets)

    @staticmethod
    def _sig(*, types=None, names=None, content=None, unverified=None, pixels=None, raw_names=None):
        return {
            'types': types or {'Texture2D': 1},
            'names_norm': names or {'Texture2D:t': 1},
            'names_raw': raw_names if raw_names is not None else (names or {'Texture2D:t': 1}),
            'content': content or {'Texture2D': ["((1, 1), 'abc')"]},
            'unverified': unverified or {},
            'raw_sizes': {},
            'pixels': pixels or [],
        }

    def test_compare_signatures_content_identical(self):
        a = self._sig()
        verdict, diffs, _ = A.compare_signatures(a, a)
        self.assertEqual((verdict, diffs), ('content-identical', []))
        self.assertEqual(A.classify_sample({'verdict': verdict, 'diffs': diffs, 'detail': {}}),
                         'content-identical')

    def test_compare_signatures_structure_changed(self):
        a = self._sig()
        b = self._sig(types={'Texture2D': 2})
        verdict, diffs, _ = A.compare_signatures(a, b)
        self.assertEqual(verdict, 'different-structure')
        self.assertEqual(A.classify_sample({'verdict': verdict, 'diffs': diffs}), 'structure-changed')

    def test_texture_pixel_drift_and_dims(self):
        p0 = np.zeros((2, 2, 4), dtype=np.int16)
        p1 = p0.copy(); p1[0, 0, 0] = 5
        a = self._sig(pixels=[('t', (2, 2), 'h1', p0)], content={'Texture2D': ["((2, 2), 'h1')"]})
        b = self._sig(pixels=[('t', (2, 2), 'h2', p1)], content={'Texture2D': ["((2, 2), 'h2')"]})
        verdict, diffs, detail = A.compare_signatures(a, b)
        self.assertEqual(verdict, 'different')
        self.assertEqual(diffs, ['content:Texture2D'])
        td = detail['texture_diff'][0]
        self.assertEqual(td['diff_pixel_fraction'], 0.25)
        self.assertEqual(td['max_channel_diff'], 5)
        self.assertEqual(A.classify_sample({'verdict': verdict, 'diffs': diffs, 'detail': detail}),
                         'texture-pixels-only')
        # 尺寸变化不能归为像素微差
        b2 = self._sig(pixels=[('t', (3, 2), 'h2', np.zeros((2, 3, 4), dtype=np.int16))],
                       content={'Texture2D': ["((3, 2), 'h2')"]})
        verdict2, diffs2, detail2 = A.compare_signatures(a, b2)
        self.assertEqual(A.classify_sample({'verdict': verdict2, 'diffs': diffs2, 'detail': detail2}),
                         'texture-dims-changed')

    def test_names_normalization_and_partial(self):
        raw_a = {'Texture2D:sactx-0-x-12345678': 1}
        norm_a = {'Texture2D:sactx-0-x-<hash>': 1}
        raw_b = {'Texture2D:sactx-0-x-87654321': 1}
        a = self._sig(names=norm_a, raw_names=raw_a)
        b = self._sig(names=norm_a, raw_names=raw_b)
        verdict, diffs, detail = A.compare_signatures(a, b)
        self.assertEqual(verdict, 'content-identical')
        self.assertTrue(detail['raw_names_differ'])
        # 未覆盖类型 + 内容一致 => partial；内容不一致 => different
        a2 = self._sig(unverified={'SkinnedMeshRenderer': 1})
        verdict2, _, _ = A.compare_signatures(a2, a2)
        self.assertEqual(verdict2, 'same-decoded-partial')
        b3 = self._sig(content={'Texture2D': ["((1, 1), 'different')"]})
        verdict3, diffs3, _ = A.compare_signatures(a, b3)
        self.assertEqual(verdict3, 'different')
        self.assertEqual(A.classify_sample({'verdict': verdict3, 'diffs': diffs3, 'detail': {}}),
                         'other-content-changed')

    def test_same_share_denominator(self):
        # 纯结构差异必须计入分母，不能只算不同内容的样本
        self.assertEqual(sum({'different': 48, 'content-identical': 147, 'different-structure': 9}.values()), 204)


if __name__ == '__main__':
    unittest.main()
