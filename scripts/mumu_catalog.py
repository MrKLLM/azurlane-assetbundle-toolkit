"""Display-only descriptions for MuMu asset rows. Never inspect the bundle or change eligibility."""
import json
from pathlib import Path
import re


# 顶层独立根包（仅在没有目录前缀时命中；避免单文件名如 'painting' 被误归类）
_ROOT_RULES = {
    'dependencies': ('core', '资源依赖表', '全库 AssetBundle 依赖关系表，立绘、动态与场景解析必拉。'),
    'scripts32': ('core', '脚本配置包 (32位)', '游戏 Lua 脚本配置源包，用于解码舰船/皮肤/台词表。'),
    'scripts64': ('core', '脚本配置包 (64位)', '游戏 Lua 脚本配置源包（64 位）。'),
    'shader': ('core', '着色器包', '游戏渲染着色器依赖包。'),
    'spineshader': ('core', 'Spine 着色器', 'Spine 动态立绘渲染着色器。'),
    'custom_builtin': ('core', '内置渲染资源', '游戏自定义内置渲染依赖包。'),
    'custom_builtin_shader': ('core', '内置着色器', '游戏内置渲染着色器依赖包。'),
}

# Match a whole directory component, never a substring such as 'icon' in 'iconframe'.
_RULES = {
    'sharecfgdata': ('core', '游戏配置表', '舰船、皮肤、活动与音乐配置表源包，每次更新必拉。'),
    'shader': ('core', '着色器包', '游戏渲染着色器依赖包。'),
    'spineshader': ('core', 'Spine 着色器', 'Spine 动态立绘渲染着色器。'),
    'custom_builtin': ('core', '内置渲染资源', '游戏自定义内置渲染依赖包。'),
    'custom_builtin_shader': ('core', '内置着色器', '游戏内置渲染着色器依赖包。'),
    'dorm3d': ('dorm', '3D 宿舍资源', '3D 宿舍角色、场景与家具资源（体积较大，默认不勾选，按需自选）。'),
    'painting': ('art', '舰船立绘', '立绘的布局或关联素材，可能需要与其他图层合成。'),
    'paintingface': ('art', '立绘表情', '立绘换脸用的表情素材，可能包含多张纹理。'),
    'metapainting': ('art', 'META 立绘', 'META 角色的立绘展示资源。'),
    'shoppainting': ('art', '商店立绘', '商店展示用的角色立绘。'),
    'activitypainting': ('art', '活动立绘', '活动展示用的角色立绘。'),
    'spinepainting': ('motion', 'Spine 动态立绘', '动态立绘的展示或装配资源。'),
    'live2d': ('motion', 'Live2D 模型', '角色互动模型的动态资源。'),
    'live2dmask': ('motion', 'Live2D 遮罩', '互动模型分层显示用的遮罩。'),
    'cue': ('audio', '音频包', '游戏声音资源，一个包可能包含多条音轨。'),
    'bg': ('scene', '场景背景', '游戏场景或界面的背景图。'),
    'commonbg': ('scene', '通用背景', '多个界面共用的背景图。'),
    'loadingbg': ('scene', '加载插画', '载入画面使用的插画。'),
    'loadingbg_hx': ('scene', '加载插画变体', '载入画面的 HX 版插画。'),
    'helpbg': ('scene', '帮助背景', '游戏帮助界面使用的背景图。'),
    'backyardbg': ('scene', '后宅背景', '后宅场景使用的背景图。'),
    'newshipbg': ('scene', '新船背景', '舰船获取展示使用的背景图。'),
    'worldhelpbg': ('scene', '大世界帮助背景', '大型作战帮助界面的背景图。'),
    'lotterybg': ('scene', '抽奖背景', '抽奖或扭蛋界面的背景图。'),
    'buildingbg': ('scene', '建造背景', '建造界面使用的背景。'),
    'actremasterbg': ('scene', '作战档案背景', '往期活动的档案界面背景。'),
    'gallerypic': ('scene', '图鉴插画', '画廊或图鉴中展示的图片。'),
    'mangapic': ('scene', '漫画图片', '漫画页面的图像资源。'),
    'iconframe': ('frame', '头像框', '头像周围的装饰边框。'),
    'iconframe4display': ('frame', '头像框预览', '用于展示头像框外观，不是舰船头像。'),
    'chatframe': ('frame', '聊天框', '聊天消息的气泡外观。'),
    'chatframe4display': ('frame', '聊天框预览', '用于展示聊天气泡外观。'),
    'herohrzicon': ('icon', '横版头像', '角色横向展示图标。'),
    'shipyardicon': ('icon', '船坞头像', '船坞列表使用的角色头像。'),
    'squareicon': ('icon', '方形头像', '角色或单位的方形图标。'),
    'qicon': ('icon', 'Q 版头像', '角色的迷你形象图标。'),
    'storyicon': ('icon', '剧情头像', '故事对话或剧情界面使用的头像。'),
    'memoryicon': ('icon', '回忆图标', '剧情回忆入口的图标。'),
    'skillicon': ('icon', '技能图标', '技能列表或说明中的图标。'),
    'chargeicon': ('icon', '充值商品图标', '充值或礼包界面的商品图标。'),
    'props': ('icon', '道具图标', '道具或奖励的展示素材。'),
    'furnitureicon': ('icon', '家具图标', '家具列表的展示图标。'),
    'item': ('icon', '物品素材', '物品或外观相关素材，不一定是独立图标。'),
    'equips': ('combat', '装备图标', '装备的展示素材，不是装备属性数据。'),
    'spweapon': ('combat', '特殊装备', '特殊装备的展示资源。'),
    'bulletall': ('combat', '弹幕外观', '战斗中弹幕或投射物的视觉资源。'),
    'orbit': ('combat', '环绕外观', '环绕效果或其界面预览素材。'),
    'effect': ('combat', '视觉特效', '游戏中的特效素材，不一定是角色模型。'),
    'shipmodels': ('combat', '舰船模型', '舰船单位的模型资源，不是静态立绘。'),
    'char': ('combat', '角色模型', '角色单位的模型或动画资源。'),
    'activitybanner': ('ui', '活动横幅', '活动入口的宣传横幅。'),
    'mainuibanner': ('ui', '主界面横幅', '主界面展示的入口横幅。'),
    'activityremaster': ('ui', '作战档案', '往期活动的档案界面素材。'),
    'actremastermapbtn': ('ui', '作战档案地图按钮', '往期活动地图的入口按钮。'),
    'actremastermapbtn_mellow': ('ui', '作战档案地图按钮变体', '地图入口的 Mellow 版按钮。'),
    'shopbanner_remaster': ('ui', '商店横幅', '往期活动相关的商店展示横幅。'),
    'linkbutton': ('ui', '跳转按钮', '活动或功能入口的跳转按钮。'),
    'linkbutton_mellow': ('ui', '跳转按钮变体', '跳转按钮的 Mellow 版。'),
    'collectionfiletitle': ('ui', '收藏档案标题', '收藏档案界面的标题素材。'),
    'combatuistyle': ('ui', '战斗界面样式', '战斗界面的视觉样式。'),
    'activityuitable': ('ui', '活动界面素材', '活动界面显示资源。'),
    'coreactivityuitable': ('ui', '活动页签', '活动页面的标题或页签素材。'),
    'memorystoryline': ('ui', '回忆剧情线', '回忆界面的剧情线展示。'),
    'metaship': ('ui', 'META 角色界面', 'META 角色的名称、横幅或状态展示。'),
    'metaworldboss': ('ui', 'META 首领界面', 'META 首领相关的界面资源。'),
    'ui': ('ui', '界面组件', '游戏界面布局或显示素材。'),
}
_OTHER = ('other', '其他资源', '仅凭路径无法进一步确定用途，请查看原始包名。')
_SHIP_DIRS = {'painting', 'paintingface', 'shoppainting', 'activitypainting', 'spinepainting',
              'live2d', 'live2dmask', 'herohrzicon', 'shipyardicon', 'squareicon', 'qicon',
              'storyicon', 'shipmodels', 'char'}
_VARIANTS = re.compile(r'_(?:tex|res|hx|n|rw[0-9]*|bj[0-9]*)$')
_CV = re.compile(r'cv[-_]([0-9]+)(?:[-_](.*))?$')


def _object(path):
    try:
        with path.open(encoding='utf-8-sig') as f:
            result = json.load(f)
        return result if isinstance(result, dict) else {}
    except (OSError, ValueError, RecursionError):
        return {}


def _text(value):
    if not isinstance(value, str) or '{namecode:' in value:
        return ''
    return value.strip()


def _ships(root):
    result = {}
    for key, row in _object(root / 'Output/ship_meta.json').items():
        if not isinstance(row, dict) or row.get('source') in ('unresolved', 'family', 'npc_family'):
            continue
        cn = _text(row.get('cn'))
        if cn:
            result[key.casefold()] = (cn, _text(row.get('skin_name')), _text(row.get('en')))
    return result


def _voice_groups(root, ships):
    # CV pack numbers are ship_group, not skin IDs. Do not ascribe a specific skin
    # to a shared voice bank or guess a ship when the group is ambiguous.
    groups = {}
    if ships:
        for row in _object(root / 'inputs/gamecfg/ship_skin_template.json').values():
            if not isinstance(row, dict):
                continue
            group = str(row.get('ship_group', ''))
            stem = _text(row.get('painting')).casefold()
            if group.isdecimal() and stem in ships:
                groups.setdefault(group, set()).add(ships[stem][0])
    return {key: next(iter(names)) for key, names in groups.items() if len(names) == 1}


def _ship(stem, ships):
    # Prefer an exact skin. Only remove known trailing render variants, never
    # infer that e.g. an _alter character has the same identity as its namesake.
    key = stem
    while key not in ships and _VARIANTS.search(key):
        key = key.rsplit('_', 1)[0]
    if key in ships:
        cn, skin, en = ships[key]
        return (cn + ' · ' + skin if skin and skin != cn else cn), [key, cn, skin, en]
    base, _, number = key.rpartition('_')
    if number.isdecimal() and base in ships:
        cn, _, en = ships[base]
        return f'{cn} · {key}', [base, key, cn, en]
    return '', []


def _specialize(cat, stem, kind, path=''):
    if cat == 'dorm3d':
        parts = path.split('/')
        sub = parts[1].casefold() if len(parts) > 2 else ''
        return {
            'character': '3D 宿舍角色',
            'scenes': '3D 宿舍场景',
            'scenesres': '3D 宿舍场景',
            'furniture': '3D 宿舍家具',
            'animations': '3D 宿舍动作',
        }.get(sub, kind)
    if cat == 'painting' and stem.endswith('_tex'):
        if re.search(r'_rw[0-9]*(?:_hx)?_tex$', stem):
            return '立绘人物层纹理'
        if re.search(r'_bj[0-9]*(?:_hx)?_tex$', stem):
            return '立绘背景层纹理'
        return '立绘纹理'
    if cat == 'spinepainting':
        if 'skeletondata.asset' in stem:
            return 'Spine 骨骼资源'
        if stem.endswith('_res'):
            return 'Spine 动态立绘资源'
    if cat == 'cue':
        cv = _CV.fullmatch(stem)
        if cv:
            return {'battle': '战斗语音', 'gift': '礼物语音'}.get(cv[2], '角色语音')
        if stem.startswith(('bgm-', 'bgm_')):
            return '背景音乐'
        if stem.startswith(('se-', 'se_')):
            return '游戏音效'
    if cat == 'chatframe':
        if stem.endswith('_self'):
            return '聊天框 · 自己'
        if stem.endswith('_other'):
            return '聊天框 · 对方'
    if cat == 'gallerypic' and stem.endswith('_t'):
        return '图鉴插画缩略图'
    if cat == 'coreactivityuitable' and stem.endswith('_selected'):
        return '活动页签 · 选中态'
    if cat == 'metaship':
        if stem.startswith('banner_'):
            return 'META 角色横幅'
        if stem.startswith('name_'):
            return 'META 角色名牌'
        if stem.startswith('toast_'):
            return 'META 角色提示'
        if stem.endswith(('_active', '_disactive')):
            return 'META 角色状态'
    return kind


def describe_rows(root: Path, rows: list[dict]) -> None:
    """Enrich rows in place. Metadata is optional and read at most once per batch."""
    root = Path(root)
    ships = voices = None
    for row in rows:
        path = row['path'].replace('\\', '/').strip('/')
        if path[:13].casefold() == 'assetbundles/':
            path = path[13:]
        top, _, tail = path.partition('/')
        cat = top.casefold() if tail else ''
        leaf = path.rsplit('/', 1)[-1]
        basename = leaf[:-2] if cat == 'cue' and leaf.lower().endswith('.b') else leaf
        stem = basename.casefold()
        if tail:
            group, kind, hint = _RULES.get(cat, _OTHER)
        else:
            group, kind, hint = _ROOT_RULES.get(top.casefold(), _OTHER)
        kind = _specialize(cat, stem, kind, path)
        title, aliases = '', []
        if cat in _SHIP_DIRS and 'skeletondata.asset' not in stem:
            if ships is None:
                ships = _ships(root)
            title, aliases = _ship(stem, ships)
        elif cat == 'cue' and (cv := _CV.fullmatch(stem)):
            if voices is None:
                if ships is None:
                    ships = _ships(root)
                voices = _voice_groups(root, ships)
            title = voices.get(cv[1], '')
        if group == 'frame':
            title = f'{kind} · {basename}'
        elif cat == 'spinepainting' and 'skeletondata.asset' in stem:
            hint = 'Spine 骨骼数据，仅凭路径不能确定对应角色。'
        elif cat == 'painting' and stem.endswith('_tex'):
            hint = '用于合成立绘的图像分层，不一定是一张完整立绘。'
        elif cat == 'cue' and kind == '背景音乐':
            hint = '场景或活动使用的背景音乐，曲名以游戏内标注为准。'
        elif cat == 'cue' and kind.endswith('语音'):
            hint = '按角色语音组打包，可能包含多条台词，不指向单一皮肤。'
        if not title:
            title = basename or leaf or '未命名资源'
        words = [path, stem, kind, title, *aliases]
        row.update(group=group, kind=kind, title=title,
                   keywords=' '.join(dict.fromkeys(w for w in words if w)), hint=hint)
