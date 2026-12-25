"""Offline tests, no repository data, device, filesystem writes or third-party imports."""
from io import StringIO
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import mumu_catalog as catalog


class CatalogTests(unittest.TestCase):
    def rows(self, *names):
        rows = [dict(path=name, size=i, previous='retained') for i, name in enumerate(names)]
        identities = list(map(id, rows))
        self.assertIsNone(catalog.describe_rows(Path('fake-root'), rows))
        self.assertEqual(identities, list(map(id, rows)))
        for i, row in enumerate(rows):
            self.assertEqual((row['path'], row['size'], row['previous']), (names[i], i, 'retained'))
            for field in ('group', 'kind', 'title', 'keywords', 'hint'):
                self.assertIsInstance(row[field], str)
                self.assertTrue(row[field].strip())
        return rows

    @patch.object(catalog, '_object', return_value={})
    def test_all_current_top_directories(self, _):
        groups = {
            'core': 'sharecfgdata shader spineshader custom_builtin custom_builtin_shader',
            'dorm': 'dorm3d',
            'art': 'painting paintingface metapainting',
            'motion': 'spinepainting live2d',
            'scene': 'actremasterbg bg buildingbg gallerypic mangapic helpbg backyardbg newshipbg worldhelpbg lotterybg',
            'frame': 'iconframe iconframe4display chatframe chatframe4display',
            'audio': 'cue',
            'icon': ('chargeicon herohrzicon item memoryicon props qicon shipyardicon '
                     'skillicon squareicon storyicon'),
            'combat': 'bulletall effect equips orbit shipmodels spweapon',
            'ui': ('activitybanner activityremaster actremastermapbtn actremastermapbtn_mellow '
                   'collectionfiletitle combatuistyle coreactivityuitable linkbutton linkbutton_mellow '
                   'mainuibanner memorystoryline metaship metaworldboss shopbanner_remaster'),
            'other': 'unknown iconframes',
        }
        for group, categories in groups.items():
            for cat in categories.split():
                with self.subTest(cat=cat):
                    self.assertEqual(self.rows(cat + '/123')[0]['group'], group)
        for root_pkg in ('dependencies', 'scripts32', 'scripts64', 'shader', 'spineshader',
                         'custom_builtin', 'custom_builtin_shader'):
            with self.subTest(root_pkg=root_pkg):
                self.assertEqual(self.rows(root_pkg)[0]['group'], 'core')

    @patch.object(catalog, '_object', return_value={})
    def test_subtypes_and_prefix(self, _):
        cases = {
            r'AssetBundles\PAINTING\Daofeng_8_n_rw_hx_tex': '立绘人物层纹理',
            'painting/npckelaimengsuo_alter_bj1_tex': '立绘背景层纹理',
            'painting/970115_tex': '立绘纹理',
            'gallerypic/gallerypic_loading_award2_t': '图鉴插画缩略图',
            'chatframe/613_self': '聊天框 · 自己', 'chatframe/613_other': '聊天框 · 对方',
            'cue/cv-970115-battle.b': '战斗语音', 'cue/cv-970115-gift.b': '礼物语音',
            'cue/cv-970115.b': '角色语音', 'cue/bgm-theme-maxiimmelmann-ironbloodmeta.b': '背景音乐',
            'spinepainting/611_self_up_skeletondata.asset_res': 'Spine 骨骼资源',
            'dorm3d/character/tianlangxing_db': '3D 宿舍角色',
            'dorm3d/scenesres/room01': '3D 宿舍场景',
            'dorm3d/furniture/bed01': '3D 宿舍家具',
            'dorm3d/animations/idle': '3D 宿舍动作',
            'x/painting/abc': '其他资源', 'painting': '其他资源',
        }
        self.assertEqual([r['kind'] for r in self.rows(*cases)], list(cases.values()))

    def test_skin_exact_new_and_unrelated(self):
        ships = {'hero': {'cn': '测试舰', 'en': 'Test', 'skin_name': '旧名'},
                 'hero_2': {'cn': '测试舰', 'skin_name': '已有换装'},
                 'hero_2_n': {'cn': '测试舰', 'skin_name': '{namecode:1}'},
                 '22': {'cn': '联动舰'}, 'broken': []}
        with patch.object(catalog, '_object', return_value=ships) as load:
            exact, new, unknown, numeric, valid, special, broken = self.rows(
                'spinepainting/hero_2_res', 'painting/hero_7_n_rw_hx_tex', 'painting/hero_alter_tex',
                'props/22', 'painting/22_tex', 'squareicon/hero_2_n', 'painting/broken')
        load.assert_called_once()
        self.assertEqual(exact['title'], '测试舰 · 已有换装')
        self.assertIn('测试舰', new['title'])
        self.assertIn('hero_7', new['title'])
        self.assertIn('Test', new['keywords'])
        self.assertNotIn('旧名', new['keywords'])
        self.assertNotIn('测试舰', unknown['keywords'])
        self.assertNotIn('联动舰', numeric['keywords'])
        self.assertIn('联动舰', valid['keywords'])
        self.assertNotIn('namecode', special['keywords'])
        self.assertEqual(broken['title'], 'broken')

    def test_voice_requires_unambiguous_group_not_skin_id(self):
        ships = {'hero': {'cn': '测试舰'}, 'other': {'cn': '其他舰'}}
        skin = {'5000': {'ship_group': 111, 'painting': 'hero'},
                '7000': {'ship_group': 222, 'painting': 'hero'},
                '7001': {'ship_group': 222, 'painting': 'other'}}
        with patch.object(catalog, '_object', side_effect=[ships, skin]) as load:
            ok, conflict, missing, unknown = self.rows('cue/cv-111-battle.b', 'cue/cv-222.b',
                                                      'cue/cv-500.b', 'cue/cv-970115.b')
        self.assertEqual(load.call_count, 2)
        self.assertEqual(ok['title'], '测试舰')
        self.assertEqual([r['title'] for r in (conflict, missing, unknown)],
                         ['cv-222', 'cv-500', 'cv-970115'])

    def test_optional_data_fails_soft(self):
        for error in (FileNotFoundError, PermissionError):
            with patch.object(Path, 'open', side_effect=error):
                self.assertEqual(self.rows('painting/abc')[0]['title'], 'abc')
        for text in ('[]', '{', 'null', '{"bad":{"cn":false}}'):
            with patch.object(Path, 'open', return_value=StringIO(text)):
                self.assertEqual(self.rows('painting/bad')[0]['title'], 'bad')

    def test_no_per_row_io(self):
        with patch.object(catalog, '_object', return_value={'hero': {'cn': '示例'}}) as load:
            self.rows('iconframe4display/10001', 'chatframe/613_self', 'props/abc')
            load.assert_not_called()
            rows = [dict(path='painting/hero_2_tex', size=1) for _ in range(10000)]
            catalog.describe_rows(Path('fake-root'), rows)
            load.assert_called_once()
            self.assertIn('示例', rows[-1]['title'])


if __name__ == '__main__':
    unittest.main()
