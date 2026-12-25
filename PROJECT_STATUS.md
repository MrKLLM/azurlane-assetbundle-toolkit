# 碧蓝航线 AssetBundles 解包项目 — 进度总结

> **生成时间**: 2026-12-25（**更新台进度条重绘为「碧蓝航线 · 精致星海破浪」双主题磨砂卡片**；同日音乐库透明卫星轨道球体播放键 + 更新台挑选区扩容/分类重构/3D 宿舍可选扫描与必拉默认勾选（§279）、音乐库去水滴与 WebGL2 冰海棱镜光液槽（§278）、全站水波定频柔化与纯净模式（§277）、Spine 4.3 CG 重导完成（§275））
现行做法：AGENTS.md「体量红线」改成**四项棘轮预算**（总行数 ≤460 / §6 ≤190 行 / 总字节 ≤96,000 / 最长单物理行 ≤4,800 字节，**字节口径**，非字符），由 `pre-commit` 新增的**闸 3** 在每次提交时量暂存区 blob 强制；绕行 `LINE_CHECK_SKIP=1`。装闸自测又抓到四个假绿灯（合规分支没触发、字符/字节口径混用、temp index 还原方向写反、退出码被管道吃掉），全记在 **§132 补二**；流程见 **WF-39**，红线为何会失效见 **§132**。
> 结论知识见 `docs/TROUBLESHOOTING.md` / `docs/WORKFLOWS.md`；本文只留当前状态。核验见 **WF-39 / §132**。
> **最近三轮**：立绘层序修复（§110/WF-27）｜磁盘盘点与备份闸（§111/WF-28）｜立绘画框修复并全量换入（§114/WF-29）｜背景库收官（§118~119/WF-33~34）｜3D宿舍页面与验证闭环（§128~131/WF-38）。细节已外迁A22~A27。
> **用途**: 跨会话对接。**v1 时代历史已外迁 `docs/archive/PROJECT_STATUS_历史归档.md`**，本文只保留当前状态与主线。当前待办见 §6。
>
> **【其它待办】**~~§6.11 HitAreas 生成规则漏了 `touch_*` 组名~~ **已于 2026-09-22 修复落地**（13 模型真实判定区、全库 806/807）｜**官方交互层**：用 `CubismRaycastable` 真点击区替换现在猜的 `Touch*` drawable HitAreas、以及 `CubismExpressionController` 表情还原（注意运行时不读 pose3.json/exp 需验证）｜~~§6 待办 7「晶环联盟阵营码」+ 21 容器字段~~ **已全部收官（2026-12-24 VM 解码 238,665/238,665 精确边界，§269）**｜~~剧情 CG 混进 `Paintings_v2/`~~ **已逻辑分离为「剧情 CG」分页（14 条，零动盘路径，2026-12-24）**｜~~76 个脚本硬编码绝对路径~~ **已全量迁至 `scripts/paths.py`（`check_paths.py --strict` PASS 0，2026-12-24）**｜
**控制台执行侧（2026-10-01 体检，见 §71）**：13 阶段全串行、同一时刻 1 个子进程、**稳态约 0.7GB**，
跟 MuMu 不冲突（只有第 1 步要设备）；立绘 ≈1.25 秒/张 ⇒ 全量 4488 张 ≈1.5 小时、一把梭全量 4~6 小时
约 41GB 写入；`deps` 实测 3 秒 / 0.20GB（旧文档"依赖表 43 分钟"是报错的数）。§71~§75 那几轮的逐轮流水
已逐字外迁 **A18 段**，结论在 §71 / §74 / §75。
> **承重铁律（原 2026-10-02 快照保留；其余流水与控制台第五/六轮逐字外迁 A31 段，详见 §73/§76/§82）**：
> ① 权威皮肤表 = 设备侧 + 快照逐字段合并（`scripts/skin_table.py` 唯一读取口）；② 语音/台词归属唯一规则 `extract_cv_voice.row_candidates()`（`_hei` 不回退）；③ 跑流水线前先 `scripts/diag/test_pipeline_gating.py`；④ 语音可确定性再生（体检 `scripts/diag/l2d_voice_inventory.py`），不可复原资产仅 `inputs/azdata`；⑤ 2026-12-20 起控制台已改为 Gemini 极简风格（WF-97 / §266）。

---

## 1. 项目概览

- 对碧蓝航线 Unity AssetBundle 解包、分类、导出、还原。
- 源路径 `D:\Azur Lane Assets\files\AssetBundles`，**196 类目 / 71,393 文件 / 21.89 GB**（2026-10-06 按类目清理：删 dorm3d/island/char/ui 共 **21,286 个源包 / 7.53 GB**，删除与登记同时落 `ledger/pruned.json` ⇒ `mumu_sync` 不再把它们报成"新增"；清理前 240 类 / 92,679 文件 / 29.42 GB。判据与过程 **§111 / WF-28**）；产物侧 `Output/` 48.5 GB，全仓约 **70 GB**（口径统一 = `scripts/diag/check_disk_footprint.py`，GiB）。
- **当前主线 = v2 数据驱动管线**（见 §9）：零猜测、零手调，已全量收官。

### 仓库治理 ✅
- 忽略规则收敛为「保留源码与文档，忽略游戏资产与生成产物」：忽略 `files/`、`Output/`、`tools/`、`.micode/`、`.mimocode/`。
- 生成产物与资产元数据已从 Git 索引移除，避免再次提交游戏资产。

---

## 2. 各部分进度

### 2.1 目录扫描 ⚠️
| 指标 | 数值 |
|---|---|
| 本地旧基准 | 71,393文件 / 21.89GB / 111类（10-06）；清理前 76,295 / 24.57GB；清理后 38,180 / 22.83GB（2026-12-15）；恢复 18 个旧皮肤归档依赖后 38,198（2026-12-16） |
| 设备核对 | 设备 50,675；本地 38,198（12-16 实时 check counts：archived 12,228 / archived_present 1,039 / dorm 1,616 / dorm_present 223 / excluded 98 / lost 5）；**游戏自带清单 8 分片合并 50,675 = 设备实际文件数（100% 覆盖，清单 MD5 两端已验真）**；清单法 65s 交叉验证 = 逐文件哈希 1,477s（同 5,314 / 异 273，完全一致） |
| 安全状态 | 2026-12-17 用户要求**拆除临时总闸**（`SAFE_UPDATE_SCOPE_READY=True`，前端 `SAFE_SCOPE_BLOCKED=false`）：实时更新确认换入后自动落范围清单，完成页新增「接着合成到对照图」；换入正式区仍需看图签字（§258 / WF-90 追加）；四页 UI 统一海图纸本（WF-91）；拆闸后首屏两层主屏叠加已修（`#liveLanding` 隐藏规则补 `!important`，§259）；**旧式 `sync --apply` 拉包路径已按用户要求整体删除**（`st_pull` + `pull` 阶段），五步第 1 步改名「确认输入在位」只剩只读预检，拉包唯一入口是「实时更新」（§260）；**12-18** 盘面管理 `#bClean` 上顶栏（自检/差异预览/背景标注/新一轮收进「更多」下拉），清理中心新增 `mumu_stage`（`%TEMP%\mumu-stage-*`）并按「推倒重来」清掉 202 候选暂存 1.12 GB；`.diag/live-updates` 是已换入事务的回滚备份+发布基线（WF-85 承重），plan/state/日志与最新备份受保护，旧批次 `backups/` 可回收（自动 72h，手动 DELETE 立即）；`%TEMP%\mumu-stage-*` 现带落盘状态+文件锁，可跨面板重启 24h 内恢复或自动清扫；`_OLD_bak` 归档 zip+manifest 永久保护，旧成品快照 14 天自动回收/手输 DELETE 即时回收；运行中主屏/顶栏/进度台阶段名改中文短名并随 gauge 局部同步（不再露 `deps,meta` 原始 key，§262 / §263 / WF-93 / WF-94）。**2026-12-18 15:22 增量**：游戏更新的普通新增 821 项不含设备上已变更的配置源（普通新增只收新文件）；按 WF-95 复核 dependencies（6,717,550 B / `bd8ef9e2…`）、sharecfgdata 24 包、scripts32/64 2 包，cfg 发布 5 表（皮肤行 2907→2929，+22），依赖表 91410→92037（+627，丢失 0），ship_meta 闸门允许新增独立 `cg_*` story（旧无源 3 条不变；新增 `cg_kongxiang_1`）；本轮立绘 40/40 换入（review 0 变更、4531 张逐字节同），Spine +7（255）、CG +7、Live2D +3（索引 276）、bg 重导 1422/0 失败、bg_meta 1951、labels 新词根 2 自动命名、deploy --check 15/15 同 inode、WF-16 五件全绿；16:10 二次运行暴露放宽后旧表含 4 条无源自咬，已改为旧无源保留 ≥3/旧有源不得退化（60/60），meta 复跑绿（§264 / WF-95）。 |

**2026-12-15/16 主线（9.8.160）**：① 配置源 25 包原样替换并跑通配置链（32 表 / 皮肤行 2903→2907 / 4 新行），41–48 发布、`check_inputs gamecfg` 全一致；② 主画廊源包按类目复核应用 cue 2 / painting 9 / live2d 272 / spinepainting 471 / custom_builtin+shader+spineshader 3，语义不变的跳过；③ 新依赖表 91,410（5 个归档丢失项放行；从 12-15 归档恢复 18 个旧皮肤仍引用的依赖）；④ 主画廊完整重建（导出+发布+回归）完成：Paintings 4531 目标/正式 4578、Spine 248、Live2D 273、CG 248/248、ship_meta 4585、bg_meta 1932、RAW 1945、`check_inputs` 绿、`deploy_gallery --check` 15/15、WF-16 全绿；⑤ Spine 运行时由 3.8 升级 4.3.13（§253）。事务 `.diag/live-updates/` 的 plan/state/日志与最新备份禁删（旧批次 `backups/` 按 §262 回收）；本地独有归档 `Output/_OLD_bak/old_local_only_20261215.zip`（+manifest）保留，其余旧成品快照已按用户确认回收 74,218 文件/25.02 GiB。**其余非画廊旧包复核 C 已完成**（2026-12-17）：82 前缀全 done（另 3 顶层文件），累计 103 批、应用 614 包、gallery 2240 资产；无未完成事务（续跑遇 safe-delete 垫片致 `unsafe_hardlink`，根因与修法见 §256；已加固 `mumu_safe_store._install_new`，Windows 新增文件改 `os.rename`，`test_mumu_safe_store` 28/28）。
> ✅ 2026-10-06 重建：上一份停在 06-19 的 86,849 / 26.62 GB（三个月没跑，且那批数里含已按类目删除的 dorm3d/island/char/ui）。新数与 `scripts/diag/check_disk_footprint.py` 独立量出的 71,393 **逐位吻合**（两套工具同一结论才算数）。⚠️ 顺带否掉我上一轮的一句话：这份 manifest **没有**"只扫一层"的缺陷（它的 `path` 用反斜杠，最深 9 层，20,407 条是嵌套包）——那条误判来自我用 `/` 数层级，属判据自身写错，见 §112。

### 2.2 立绘导出 ✅
43,520 导出 / 0 失败（`scripts/export_assets.py`，v1 用途）。**2026-12-16 主画廊重建**：Paintings_v2 4531 目标全部重绘成功、review 194 swap（10 新增+184 变更）、正式 4578 张 / 16.5 GiB；旧成品快照已按 §262 回收（归档 `old_local_only_20261215.zip` + manifest 保留）。**2026-12-18 增量**：新版本 40 个 stem（含 `cg_kongxiang_1` 独立剧情 CG）全部合成成功并换入正式区（review 新增 40 / 21 组 / 10 皮肤，0 变更，4531 张逐字节相同；两张对照表 `.diag/pipeline/sheet_paintings.png`、`sheet_paintings_bases.png`）；ship_meta 4625 条（+40，无源 4 条=旧 3+独立 CG 1）。

### 2.3 背景导出 ✅
1,945 张（bg 1,324 + helpbg 364 + commonbg 111 + loadingbg 76 + loadingbg_hx 13 + newshipbg 14 + worldhelpbg 29 + lotterybg 12 + backyardbg 2）；2026-12-16 重导新增 2 张（bg_deepecho_15 / bg_logo_jinghuan），旧 1,943 张逐字节不变。输出 `Output/Raw/{bg,commonbg,loadingbg,helpbg,...}/`。
> 2026-09-16 随源包更新全量重导 1897/1897；修 `export_assets.py` 漏设 `FALLBACK_UNITY_VERSION` 致新包加载失败。**2026-10-07 补两张** `bg_worldcruise_14`/`_tip`：源包比导出层新 8 天（不是解析失败），用 `--target bg --only <包名>` 定点补导——整目录重导会覆写 1,897 张已验证产物。⚠️ `Output/Raw/` 现 = **纯背景层（1,922 png / 2.0 GB）**，5 档管线不写不读，同日已删同层非背景 87 件 / 80.1 MB。✅ 画廊页 `backgrounds.html` 读 `Output/gallery_v2/bg_meta.json`（1,909 条，缩略图 `bg_thumbs/<类目>/` 720px / 76 MB）。命名**四档如实分开**：`exact 284` 配置表字段整值 / `baked 6` 图内烤字（OCR + 3× 目视双路径）/ `inferred 420` 同词根系列名 / `none 1,199` 按类目说明；每条可回指"表.字段 行号"，**背景不需要"还原"**（1 包 1 张 Texture2D 直出）。页面依赖 `Output/Raw/` ⇒ 已进 WF-15 承重白名单（删它=背景页全空）。判据 **WF-30** / 取证 **§115 + §116** + §111。
> ✅ **2026-10-07 导出层「同名覆盖」已修（§118 / WF-33）**：`loadingbg` 22 个多图包里 21 个装的是两张不同的画、Sprite tight-bounds 裁剪版顶掉整图、`login_260924` 整包漏导 ⇒ `EXPORT_TARGETS["bg"]["dedupe"]="distinct"` 按解码像素指纹分组（内容不同全留，第 2 张起 `__N`，只发「推断」名）；净增 23 张、缩略图 400→720px。⚠️ 源纹理天花板 `ASTC_RGB_6x6`（1024×576），**「无损」只指 PNG 封装**。**类目**：一级 = 场景背景 1,305 / 登录·加载 72 / 其他 532；`_hx` 并进登录（`root_dir` 留真目录、标「和谐版」）；合并后同类目内 13 个逐字节相同 ⇒ 按内容去重 **1,922 文件 → 1,909 条**（净增 23 张、**15 种新画面**）。**画面筛选**：1,305 张场景背景人工逐格标注（拼板 5×5 只印序号 + 17 格裁定）⇒ **有角色 535 / 无角色 770**；登录与其他 604 张未标注 = **不带 `has_char` 字段**（不是 0）。发布件 `inputs/gamecfg/bg_char_flags.json`，标注正本 `annotations/bg_char_{adjudications,labels}.json`；schema 3 + 五道闸门，默认「隐藏无角色 1,139」+ 常驻「已隐藏 770 张」。判据 **§119 / WF-34**。新图由「背景标注」复核台逐张补判（WF-55）。
> ✅ **2026-10-19 词根中文名补齐（§159）**：`memory_group.title` 是活动名正本，与词根靠**活动名拼音**（`activity_sp_story.story`）+ **养成计划拼音**（`child2_ending.performance`）桥接 ⇒ 发布器证据路线 3→**5 条**（memory > story > re_map > perform > child2）；消费端新增 `category` 类目档（44 条，**非官方名、单列一档**）。**有中文名 54 组 / 591 张**（原 26 组 / 216 张），**英文显示词根 70 个 / 460 张 → 9 个 / 58 张**（剩 9 个全表零引用，保留英文不硬凑）。
> ✅ **2026-11-24 筛选区改常驻（§221）**：三行始终可见，chipset 固定右列。**2026-12-25 优化（§272）**：重排为「类目（紧接细分）→ 画面 → 命名档（配 `?` 说明气泡）」、顶栏补「音乐库」入口、搜索带清空与重置按钮。`bg_page_probe` 全量通过。

### 2.4 音频导出 ✅（2026-12-24 第 3 批收官）
| 指标 | 数值 |
|---|---|
| 本地 BGM（2026-12-24） | 源包 **591** / FLAC **591**（`base.apk` 10 首 + 热更 `9.8.174` / `version-bgm=0.0.1400` 581 首）；`bgm.json` 591 首（官方中文名 54 / 专辑 10 / 有出处 414 / 活动回忆 89）；`--check` 缺 0 |
| CV2 语音与台词（2026-12-24） | **4,334** 皮肤 / **161,198** 条台词（含拉菲 `cv-10117` 主+战斗包及全库 `-battle.b`/`-gift.b` 变体包，增量台账 `.sources.json`）；`skin_words.json` 配上 **4,293** 皮肤 / **151,372** 条正文；`voice_text_skins` **44→2**，冗余 `voiceExtra` 已清 |

**第 3 批闭环（§270 / WF-17 / WF-50）**：从 MuMu `9.8.3` `base.apk` 补回 `bgm-sailawayjustice.b`、`bgm-story-5.b`、`cv-10117.b`、`cv-10117-battle.b`，从设备热更补回 `bgm-story-jazznight-party-pv.b`、`bgm-story-room-yorktown.b`（均已验字节与 MD5）；原 4 个未匹配 BGM 中 `SailAwayJustice`/`story-5` 已精确命中，另 2 个 `storys-commander-up`/`stoy-6` 在 `base.apk` 与设备 `hashes.csv` 均不存在（确证为官方配置表拼写错误）。其余 10 个缺主包船号在 `base.apk` 与 `hashes-cv.csv` 亦确认无主包。降级检查 `borrow-pack` 5→3、`no-row` 198→156（0 新增）。

### 2.5 Live2D 模型还原 ✅（2026-12-18 增量后：276 模型）
273/273 还原（`_ab` 为历史遗留目录，不计）；输出 `Output/Live2D/` **5.18 GiB**；2026-12-16 全量重导，纹理索引/完整性/动作审计通过。2026-12-18 新增 3 个（`aerbien_5` / `kongxiang_2` / `nuomandi_2`）→ 276，motion 收尾 3/3、texorder/tex_completeness 红数 0，并经开 derive 换入正式区。脚本 `reconstruct_live2d.py` / `fix_model3.py` / `extract_motions.py`。
| 指标 | 数值 |
|---|---|
| motion 文件 | **8567** 条（2026-12-16 全量重导） |
| 曲线总数 | **2,935,678**（2026-12-16 全量重导；PartOpacity 曲线 113,854 条） |
| PartOpacity 换装曲线 | 79 模型（`gaoxiong_7` 3548 条、`kebensi_2` 2940 条、`chaijun_3` 2492 条等），此前整层丢弃 |
| 审计 | shell **7** / misassign **0** / clips **8907**（`scripts/diag/l2d_motion_audit.py`，2026-12-20 全量 276 模型多项式贝塞尔重导；PartOpacity 86 模型；`clip_order_not_ascending` 仍为历史提示项） |
| HitAreas（model3） | min 3 / max 78 / mean 12.3，**无 0 判定区模型**（2026-09-24 `fix_model3.py` 全库补登 `Touch*`）。⚠️ 其中**多数框静止态落在画布外**（抽样 11 模型 323/379=85%）——那是**换装/互动按钮的停放位**，播对应动作时随部件进画面才可点，**不是脏数据、不得按几何批量删**（2026-09-27 逐动作组实测，见 §51 / `l2d_hit_offcanvas.py --sweep`） |
| 资产层真为空的 clip | 7（*_3 的 effect、wuqi_3 的 idle11 等），已从 model3 引用剔除 |
| 贴图索引顺序闸门 | **273/273 升序**（2026-12-16 重导后通过，`scripts/diag/l2d_texorder_check.py`） |
| 贴图完整性对账 | **273/273 全绿**（2026-12-16 重导后通过，`scripts/diag/l2d_tex_completeness.py`；`fix_model3.py` 仍承重） |
| 目视覆盖（Live2D 画面） | **26/269**（2026-09-24 基线；12-16 全量重导只做自动闸门，未重刷目视覆盖） |
> **2026-09-21 根因重建**：旧产物 5037/8154 条是 `"Curves": []` 空壳、其余曲线名全部错位（按位置猜），现按 `genericBindings[i].path == crc32("Parameters/<名>")` 权威映射重建。见 §17。
已知限制：StreamedClip 未完全逆向；HitAreas 用 moc3 `Touch<X>` drawable 而非官方 `CubismRaycastable` 真点击区（**2026-09-22 §6.11 修后全部 269 模型均带真实 HitAreas**，仅 `z46_3` Special 框嵌 Body 属模型自带歧义）；0.226% 绑定（疑 Drawable 颜色）运行时无对应 target，跳过。
> **网页交互层状态（2026-12-25，§272）**：`52_publish_ship_l2d.py` 已补齐 `abs/sv/active/acts/time/last/reset/delta/alist`（修复 16 条 `action` 列表字符串化坏数据）；`index.html` 修正 `offset_x/y + dir + range_abs` 位移映射（打通前卫 `qianwei_2` 下拉破丝袜）、补齐帧循环长按读秒（`type=3` 双段/轮换与 `type=1` 停驻+原地自动拉满）、移除加载首帧 `geomOf` 误删、提升官方点击框优先权，3 样本探针 `l2d_drag_longpress_probe.py` 全绿。12-24 接通 135 模型 / 3,853 规则与 `[ / ]` 快捷键（§271）；12-20 物理定频与贝塞尔重导已收官（§267）。
> ✅ 四条已闭环事故注记（判定区幽灵标签 **§51**｜语音被掐 **§41**｜代理指标假绿灯 **§40**｜全量重导覆写事故 **§25**）已外迁 A15 段；目视覆盖 26/269 见上表同一行，不重复。
> ⚠️ **动效验证必须在播放窗口内高频采样**：运行时把每条 idle 解析成 `isLoop:false`（全 269 模型一致的既有特性），idle 只播一次即回静；等 ~12s 后两次快照比对会因短 idle(5~8s) 已播完而假报 `moved=0`。

### 2.6 Spine 动态立绘 ✅（2026-12-18 增量后：255 主包 + CG 257 张）
> ✅ **2026-09-29 分层改认权威清单**：每个 `Output/Spine_v2/<目录>/parts.json` 由 prefab 的
> `SkeletonGraphic` 节点落盘（层名 + `localScale` + `startingAnimation` + `initialSkinName` + 位移），
> 索引与 viewer 与 `cg_export.html` **都只读它**，缺文件非零退出不回落 glob。
> 修掉 30 个目录多画 / 15 对本体与和谐版逐像素相同的 CG。做法 **WF-14 追加**、踩坑 **§64**。
`scripts/extract_spine_v2.py` 双结构兼容提取到 `Output/Spine_v2/`，**248 主包**（2026-12-16；2026-12-18 增量 +7 → 255，CG 增量导出 7 张全成功）；9.8.160 源包为 Spine 4.3.23/4.3.26，gallery 运行时由 3.8.75 升级到 **4.3.13**（`gallery_src/vendor/spine/spine-all.js`；API 迁移与 `drawSkeleton` 参数陷阱见 §253），`index.html` / `cg_export.html` 两页已迁移。**全屏 CG 导出**：`cg_export.html` 渲染 setup pose/动画第 0 帧批量落盘 `Output/CG_v2/`；2026-12-16 全量 `--redo` **248/248 成功 0 失败**（另有 2 张历史 `*_CMP_*` 对照图保留）。**2026-09-19 三修复**：①相机视口（`SceneRenderer.resize()` 不更新 viewport → 比例怪）②`my` 变量遮蔽 TDZ（假「N 层失败」+ 取消失效）③过滤 0 秒空占位动画、默认播 `normal`、缺动画层回落 normal；另支持 JSON 骨架（beierfasite_g）。
> ✅ **2026-09-26 Spine 三修**（补 `setSkin`｜CG 按 `animFrame` 全量重导｜弹窗取景 `boundsOf` 不再把"挂了附件"当成"会画出来"）结论与判据在 **§42 / §45 / §46** 与 WF-14 追加，流水外迁 A15 段。两条承重事实：**设 skin 前后画面大小不变、只是腿回来了**；**光加 `setSkin` 对 CG 导出无效**（CG 渲 setup pose，腿是动画第 0 帧的 AttachmentTimeline 挂上去的）。
> ⚠️ **遗留**：① 取景**第二类已修**（同日第三轮，见上方 §46 段与 WF-14 追加）：不透明纯色巨幕（`heimu`/`1heidi`）alpha=1、真的在渲染，"会不会落笔"拦不住；判据改为「区域纹素 × `slot.data.color` 后，落笔里 `max(r,g,b)>40` 的占比 ≥0.05」，全库 17/325 受影响（最大 2.79 倍），12 个对照指标逐字相同。✅ **CG_v2 已全量重导**（用户拍板后，参数与上一版一致 `--size 2400 --extra animFrame=1 --redo`）：234/234 完成 0 失败；与备份逐文件 md5 比对 **64 张变化、170 张逐字节相同**；逐张量"非近黑内容占画布长轴"→ **变好 19 / 持平 45 / 变差 0**（持平是画布收紧，如 qinli_2 2400×2125→2400×1342）；64 张缩略拼图 + 6 张改前/改后对照均目视过，无裁切。备份 `Output/_OLD_bak/CG_v2_pre_inkframing_20260926/`**（2026-09-26 已瘦身：其中 170 张与现网逐字节相同者删除、释放 659 MB，现存 64 张即全部"旧口径独一无二"的图，回滚能力未减）**。⚠️ 一个踩坑：扫描预测只有 24 个目录会变，实际 64——因为**扫描算 setup pose、CG 渲动画第 0 帧**，附件集合不同 ⇒ "子集式零误伤闸门"要求预测与产物走同一条渲染路径，否则只能直接量产物（§46 追加）。另有**第三类未修**（半透明确实在画的稀疏高亮面/雾：`weikesibao_3` 有效占满 0.387、`hu_2` 0.306、`mojiaduoer_5` 0.539、`z15_2` 0.629、`fage_2` 0.704）——再收要加"落笔覆盖率过低也不算内容"的第二阈值，会裁掉有意画在边缘的光束/雾，属审美判断，交人拍板。② `suweiaitongmeng_4` / `yuanchou` / `yuanchou_hx` 三个报 `Region not found in atlas`。归因**当天改了三次**，当前版本：文件两侧确实都是合法 UTF-8（`图层 664` 逐字节相同），但 mojibake **不是**我日志的 GBK 解码假象——直接读日志原始字节得 `ef bf a5…` = U+FFE5 U+FF9B… = **每个字符恰为 `0xFF00+原字节`**，即**浏览器内的 skel 字符串读取路径**在做单字节解码（cp932/shift_jis/euc_jp/big5 均抛错，latin-1 给 U+00E5，所以不是常见换码表，未查死）。另 `suweiaitongmeng_4` 缺的 `ab_sync_3_1_zuoxiong_1_2` 是**纯 ASCII**，与怨仇不同因。

### 2.7 UI/图标导出 ⏳ 未处理
`ui/` 4,059 文件 + 各 icon 目录数万，可复用 `export_assets.py`。优先级最低。
> ⚠️ **前置条件已变（2026-10-06）**：`ui/` 的 4,278 个源包按用户裁定删除，**只留 `ui/commonui_atlas`**（它是 `a2_2` / `2b_2` 两个已还原皮肤的 atlas 页依赖，删了重提取会缺页）⇒ 这条待办现在**必须先 `mumu_sync` 重拉 `ui` 类目**才能开工（`pruned.json` 已登记，diff 会把它们列成"归档"而不是"新增"，重拉要显式点名）。

### 2.8 资源分类整理 ❌ 裁定不补（2026-10-07）
`scripts/organize.py` 已写从未跑，现判定**不补**：它按 06-19 的 Raw 目录名写死（`Raw/painting` 单数已不存在→立绘整段 no-op；10 个背景类目只认 5 个，`backyardbg/newshipbg/worldhelpbg/lotterybg` 会被静默丢弃；`Raw/{metapainting,shoppainting,paintings}` 落进 `processed` 名单谁都不处理），而唯一真会执行的动作是 `organize_live2d` 把 7 张裸 `texture_0N.png` 复制进**生产目录** `Output/Live2D/`。它产出的分类结构也与 v2 产物（`Paintings_v2/Spine_v2/Paintingface/Audio`）重复。⇒ Raw 侧真实缺口已于同日接完：画廊「背景库」页 + 配置表来的中文命名（**WF-30** / **§115**），见 §2.3 与待办第 8 条。脚本本体留在 `scripts/` 未删。

### 2.9 Wiki 舰船数据 ✅
862 舰 / JSON(name,faction,ship_type,rarity) / `Output/WikiData/ship_data.json`。脚本 `scrape_wiki_fast.py`(8线程92秒)。已知：148 艘缺阵营（联动/特殊舰）。

---

## 3. 已加工资产清单

| 类别 | 文件数 | 大小 | 说明 |
|---|---|---|---|
| Paintings_v2 | 4,578 | ~16.5 GiB | v2 静态立绘（正式产物；4531 目标 + 47 未删旧图，2026-12-16 重建） |
| Spine_v2 | 248 主包 | ~4.6 GiB | v2 Spine 提取（Spine 4.3.23/4.3.26） |
| Live2D | 273 | ~5.2 GiB | Live2D 模型（2026-12-16 重建；另 `_ab` 遗留目录） |
| Audio | ~49,143 ogg + 580 flac | ~12.3 GiB | BGM/CV/Other/SE |
| Raw/bg 等 | 1,945 | ~2.0 GiB | 背景/加载/帮助图原件（2026-12-16 重导） |
| gallery_v2 | 4,828 thumbs + 250 CG thumbs | ~8.0 GiB | 本地浏览平台（含 asset_updates 批次资产） |
| files/AssetBundles | 38,198 | 23.3 GiB | 源数据（含 12-16 恢复的 18 个旧依赖） |

（v1 旧产物与历次调试目录已清理；**2026-09-20 磁盘清理 126 项/7.3GB 与硬链接去重 531 文件/~358MB 的完整流水**（含"重复资产被画廊按文件名引用故不能删"的判据）见归档 A3 段与 `windows-hardlink-dedup-verify` 技能。）

---

## 4. 工具链

| 工具 | 版本 | 用途 | 状态 |
|---|---|---|---|
| Python | 3.11 / 3.13 | 运行脚本 | ✅（v2 用 `py -3`） |
| UnityPy | 1.25.3 | 读取/导出 AssetBundle | ✅ 用户级 pip |
| Pillow | 12.x | 图像处理 | ✅ |
| ffmpeg | 7.1 | 音视频处理 | ✅ |
| vgmstream | v2117 | CRIWARE 音频解码 | ✅ |
| ALPA | 1.0.5.1 | 立绘注入/预览（参考真值） | ✅ 需 Java 17 |
| AssetStudio | v2.4.1 | 可视化预览/导出 | ✅ |
| spine-all.js | 4.3.13 | Spine 运行时（gallery 复用；2026-12-16 由 3.8.75 升级） | ✅ |

---

## 5. 关键文件清单

**核心脚本**：`scan_assets.py`、`export_assets.py`、`reconstruct_live2d.py`、`extract_motions.py`、`compose_paintings_v2.py`、`extract_spine_v2.py`、`build_gallery_index.py`、`deploy_gallery.py`、`mumu_sync.py`、`run_v2_full.py` 与 `update_pipeline.py`（更新阶段机，流程见 WF-15/WF-23）。

**可复用诊断/验证工具 `scripts/diag/`**：目录包含资产审计、浏览器验收、更新安全和控制台回归工具；具体可执行入口以目录脚本及 WF 文档为准。`scan_faces.py`/`make_face_cmp.py`（立绘审计）、`l2d_motion_audit.py`/`l2d_sweep.py`（Live2D动作审计）、`hit_verify.py`/`interact_verify.py`（真实交互回归）、`run_cg_export.py`（Spine导出）、`dedup_plan.py`/`dedup_apply.py`（硬链去重）、`pipeline_panel.py`与`panel_ui_probe.py`（更新控制台）、`check_diag_hygiene.py`（临时诊断卫生）。

**文档/技能**：入口见 `README.md`、规则见 `AGENTS.md`；操作记录在 `docs/`，项目技能在 `.agents/skills/`。

**数据**：`asset_manifest.json`、`Output/dependency_manifest.json`(86,398 条官方依赖表)、`Output/WikiData/ship_data.json`、`Output/gallery_v2/index.json`、`Output/ship_meta.json`（4575；补记 16 + META 组表/联动 118/精锐裁定，§229~231，已换入）。

---

## 6. 接下来的任务
### ★ 2026-09-29 画廊视觉（Q 轮）已定稿；2026-12-20 起为 Gemini 极简风格 + 控制台一体化 + 真透明卡片（新会话先读这条）
**✅ 2026-12-16 9.8.160 主画廊重建已完成；✅ 2026-12-17 其余非画廊旧包复核 C 已完成**：82 前缀全 done（另 3 顶层文件），累计 103 批 / 应用 614 包 / gallery 2240；无未完成事务（§252 / §253 / §256 / WF-89）。
**已定（别再回头问）**：背景 = CPU 波动方程 + WebGL 着色的**水面**（静止一帧都不画，
划过才起浪，着色器里没有 noise/fbm/curl）；样板页**已刷进正本**（回滚锚点 = 换入前 `ee931aa`，
4/4 同 inode、探针打正本 24 条 `EXIT=0`）；底部 76px 空带**已删**；**2026-12-20 十一轮定案**：星海4预设+双栏桌宠(826)+去小字+顶栏/步骤条同宽统一（WF-97/§266）；
§6.18 五条真缺陷全部关闭（含 ④`:focus-visible` 键盘焦点环、⑤开关用 LED 与瞬时动作区分）；
**不要**跟着鼠标发光、**不许**回弹/压扁（有回弹=果冻，只有亮度变化=iOS）、
弹层三个原生下拉不换自绘。做法与判据见 **WF-16 追加（2026-09-29）**，踩坑见 **§62**。

**待办（按序）**
1~4. ✅ 已闭环（① WF-16 全量回归六件套已过 ② 元数据兜底顺序换「配置优先」并换入 64 组 ③ `.diag/` 已清 + 散落代码债已还（防复发闸门 `scripts/diag/check_diag_hygiene.py`）④ 本文体量红线以 `wc -l` 为准、只有整段逐字外迁才压得下去，工具 `scripts/diag/doc_verbatim_archive.py`）。原文逐字见 **A25 段**。
5. ✅ **根因定案 + 修在导出层（2026-10-16 夜，闭环 5b/5c）**：源包里 `Param25/27` 是 **Stepped 段**（参照
   `Param25` 27 段全步进、`Param27` 26/27），而 `L2D_MOTION_LINEAR=1` 把它们写成线性 ⇒ 滑过作者没写过的
   中间值、进交叉淡变带 → 手虚影/错手势。修法＝`extract_motions.py` 按「段起点三字段 (c1,c2,c3)≈0」发
   `type=2`（618 曲线零误差，闭环 §26 item 4）。**全库 269 已换入**；v6~v8 已退回 v5。**§145 / §147**。
6. ✅ **服务器"半死"已取证到底并堵掉一条无界泄漏**（已证死 `socketserver.handle_error` 往 stderr 打 traceback 时**每次客户端取消永久楔死一个 handler 线程**：2600 次掐断 ⇒ 线程 5→2605；修法落 `_gallery_server.py` 并配对照组证明没咽掉真异常，预检红路径已桩测）。**剩余靠现场不靠赌**：预检判红时会打一行进程外部 `pid/threads/handles/parentAlive`。两条否证 + 剂量学在 **§63**，流水外迁 **A21 段**。

> 1~4、6~12. ✅ 已闭环，细节与结论在 `docs/archive/`（A4/A5 段）与 §13~§20；其中含 5 处手抄表错名纠正记录（hdn101/lafeiii/i13/missr/haixiao）。
5. ✅ **元数据重建（A/B/C/D 全部落地，2026-10-04 销账）**：
    - **脚本** `scripts/build_ship_meta.py`（`--diag` 只读 / `--write` 产 `Output/ship_meta.json`）；**闸门** `scripts/diag/ship_meta_authority_diff.py`（退出码即结论）。
    - 桥接路径、数值码→中文标签表（NATIONALITY/RARITY/TYPE）、`voice_actor` 只存数字 id 等决议已写进脚本常量与 docstring；A/B/C/D 四步与 `name_via=npc_table:*` 唯一放行口径见 docs/TROUBLESHOOTING.md §39。
> 6~12. ✅ 已闭环（细节见归档 A5 段、结论 §13~§20）。**接手前端先读 WF-16 六条硬规则**。

> 诊断产物/缓存均在 `.diag/`（不入库，本机可继续用）。画廊前端**直接改 `gallery_src/` 里的正本即生效**（与 `Output/gallery_v2/` 已硬链，2026-09-26 起 4/4）；`py -3 scripts/deploy_gallery.py --check` 查有没有静默断链，`--relink` 补链，默认模式是断链后的 copy 回退。换机器/清过 `Output/` 后先 `py -3 scripts/fetch_gallery_vendor.py` 补运行时库（只双击 `Output\gallery_v2\` 里的 bat）。

### 既有待办

**优先级高（2026-10-17 用户新交接 —— 接手者先读这三条，均待其他会话认领）**

A. ✅ **还原管线端到端验证已闭环**（2026-10-17）：新增 `scripts/diag/verify_pipeline_e2e.py`，输入 sha256 → 7 类样本重跑比对 → 输出引用闭合 → 基线，21 PASS；`--selftest` 红路径有效。已知语义差异只有 Live2D 遗留别名组（§148）。判据 **WF-45**；同日控制台五步文案/动作对齐 + 动作回执（**§152 / WF-47**）。
B. ✅ **音乐库与语音变体包已闭环（2026-12-24 第 3 批，§270 / WF-17 / WF-50）**：BGM **591/591** FLAC（`base.apk` 10 首 + 热更 `9.8.174` 581 首），原 4 个未匹配名中 `SailAwayJustice`/`story-5` 已命中，`storys-commander-up`/`stoy-6` 确证为官方表拼写错误；CV2 补回拉菲 `cv-10117` 主+战斗包并全量接入 `-battle.b`/`-gift.b`（4,334 皮肤 / 161,198 台词、`voice_text_skins` 44→2、冗余 `voiceExtra` 已清）。
C. ✅ **背景库命名+完整性已闭环（10-17 晚，10-19 补命名）**：34 个"缺失"全是大小写假缺；真缺口只有 loadingbg 5 包 ⇒ staging 重导+像素比对换入。命名：`51_publish_bg_series.py` 五条表内路线（+story 拼音桥 / +养成 performance 桥）⇒ **54 组 / 591 张**，词根中文名 **108/117**，英文根 **70→9**（剩 9 个零引用不硬凑）；类目档 44 条。取证 **§153 / §159 / WF-48 追加**。

**优先级低**
5. UI/图标批量导出（~2 万）、3D 宿舍资源、资源分类整理 `organize.py`。⚠️ 前两项的源包（`ui/` 除 `commonui_atlas`、`dorm3d`、`island`、`char`）已于 2026-10-06 按裁定删除 ⇒ 开工前**必须先撤销 `ledger/pruned.json` 里的对应登记**（否则 `mumu_sync` 按「已归档」跳过它们，`--only ui` 也拉不回来；工具还没有 `--revive`，见 WF-28 已知缺口）。🔴 **归档闸现状（2026-12-11）**：台账现有 dorm3d 5,989 条、总计 21,286 条；旧版按大小变化会重拉，现已封旧拉包；安全计划待接入，勿自行撤销台账。
   step 0~5 全过程逐字见 **`docs/archive/2026-10-07_3D宿舍复刻可行性取证.md`（追加 I~IX）**（设备侧 5,981 包/3.44 GB 零漂移、16 文件 md5 全等、蒙皮权重「13,412 顶点 100% 有权重、权重和恰为 1.0000」、手搓 GLB `scripts/dorm3d_to_gltf.py`、`skin` 必须挂 node / 属性名是 `WEIGHTS_0` 复数、`read_plain_channel` 把 UNorm16 当 float16 读导致骨号全 0、`texRefs=0` 恒 0 假读数、真材质由 prefab 外链 PPtr 引用）。⚠️ **旧指针勘误**：原文曾写「逐字见 A25 段」，实测 A25 段并无这些内容，真身在上面那份取证文档——别再按 A25 去找。做法 **WF-28 / WF-32 / WF-37**，字段坑 **§116**。
   （step 0~5 全过程逐字见 **A25 段**：归档闸撤除与复验、16 文件 md5 全等、「真·蒙皮权重已证实完整可读」、手搓 GLB 装配器 `scripts/dorm3d_to_gltf.py`、两个「产物正常但前端静默不蒙皮」的 bug（`skin` 必须挂 node / 属性名是 `WEIGHTS_0` 复数）、`read_plain_channel` 把 UNorm16 与 uint16 按 float16 读导致骨号全 0 + NaN 权重（⇒ **内部不变式挡不住保持该不变式的系统性错误**）、静态部分 ✅ 通过（逐顶点偏差 1.2e-06~1.9e-06）、48/48 clip 是 Humanoid 肌肉优化格式属独立子项目、房间 1 已定界并拉完 453 包 md5 全等且**没有 shadowmap**。）✅ **跨包 PPtr 解析已打通（2026-10-08）**：348 个 MeshFilter = **外链命中 315 / 本包 2 / Unity 内置原语 31 / 未命中 0**；
    ⏸ **3D 宿舍线自 2026-10-10 20:12 起由用户搁置**（"效果不太尽人意，暂时不想搞了"；时间取 ⏸ 标记提交
    `788f8a3` 的真实提交时刻）⇒ **不要自行重启这条线**，
    包括不要主动去修下面 ⑤ 两条未决、不要为了"看着更像游戏"再加渲染层旋钮；产物与页面都留着、随时可接。
    **首页入口按钮已按用户要求摘掉**（同日 20:17，提交 `e1ae86d`）⇒ 画廊里点不到这一页，只能直连
    `http://127.0.0.1:8777/gallery_v2/room3d.html`；要接回来第一步就是往 `index.html` 顶栏
    「页面」组里重新加那颗按钮（其余一切照旧可用）。
    **3D 宿舍 · 房间轮（2026-10-08 ~ 10-09）已收官，并已接进画廊（2026-10-10）**。
    逐字流水（装配器落地与八条判据、烘焙 lightmap 接进 glTF、透明三信号、灯朝向 180° 真身、云/叶通道语义推断、`skyf` 起名起错被参照图否证、饱和度天花板定性、机位表迁到构建期、vendor import 闭包缺件）见 **A27 段**。
    结论口径只留六条：
    ① 产物正本 `Output/gallery_v2/dorm3d/room.glb`：299 对象 / 219,244 顶点 / 120,961 三角 / 151 材质（含 33 个 `alphaMode=BLEND`）/ 5 页 lightmap / 5 盏灯，sidecar 四张（`.truth.json`、`.lightmaps.json`、`.render.json`、`.views.json`）由同一次构建落盘；
    ② **亮度已贴住参照**（mean 0.463 vs 0.473、med 0.500 vs 0.500、分位+饱和距离 0.068），**饱和度 0.12 vs 0.178 是当前路线天花板**——本包 65 个 MonoBehaviour 带 TypeTree 的为 0 个 ⇒ Bakery `Skylight` 与 URP `Volume` 读不到，**不许再用"再调个常数"伪装成已还原**；
    ③ 分区亮度分布反转（kitchen 0.567~0.628 已超参照 0.437，bedroom/living 仍偏低）与 ② 同因同归，单一全局曝光修不好；
    ④ 画廊页 `gallery_src/room3d.html`（入口在首页「页面」组）：包内数据默认全开，三条**推断**（窗外天海 / 白云 / 绿叶）默认关且带角标；**行走漫游**（WASD + 按住左键转向，眼高 1.45）与环绕可切换、可逆；**角色已接进来**（`tianlangxing.glb` 9,654 KB / 唯一顶点 22,606 == 源包逐网格声明值之和；站位取 `_base_scene` 的 `Player` + 四个 `PlayerPoint`，各自带朝向，`床边` 距 GLB 的 `Bed` 节点 1.63 m 为跨源锚点；**默认开着** + 一颗「走近看她」，因为默认机位离她十几米、人只有一小条）；验收 `py -3 scripts/diag/room3d_page_probe.py` 全绿；⚠️ 已知观感问题（未修）：开着天海+白云两层推断时，`走近看她` 的特写左半幅会糊白（窗外高亮叠泛光 0.6 在近景扩散），泛光拉到 0.2 就不糊，默认三推断全关时不存在 —— 见 **§131 追加（同日第三轮）**；
    ⑤ ⚠️ **未决 A**：窗外那团暗红**不是**三条云层材质（`cloudw` 单独开关对左窗裁剪区逐像素零差，而 GLB 里 `^mat_Layer_(Day|Night)_` 只匹配到 3 张且全被刷白）⇒ 归属未定，要查先在页面挂射线拾取列出"那个像素上是哪个对象/哪个材质"，**没有权威依据不许猜色**。见 **§126 追加（2026-10-10）**；
    ⑤ ⚠️ **未决 B**：角色的**动画**不在静态通路里（48 个 clip 曲线全 0、数据在 `m_MuscleClipSize` 的 Humanoid 肌肉格式）⇒ 页面只能 setup pose，HUD 已如实标注；要她动起来是独立的肌肉映射子项目，**别当成"再导一次就有"**。
    ⑥ 一处**主动降级**：灯朝向的全矢量跨源比对仍差一个 Y 号 ⇒ 判据只判「GLB 侧平行光 y<0」（与链约定无关），源包矢量降级为审计打印。错位的锚点比没有锚点更糟。
    做法 **WF-38**（含八段追加）、根因与假绿灯 **§124~§127 / §128~§131**、闭包闸 `py -3 scripts/diag/check_vendor_closure.py`。
   首页入口已上线（`0cb3eeb`，`deploy --check` 8/8 同 inode）；该提交同时接管了另一会话留在 `gallery_src/index.html` 的未提交改动（纯注释/格式、无行为改动），溯源以那个提交为准，该撤销本身的事实归属仍是 §6 第 37 条与 §123 追加-XIII。
6. ✅→⏳ **声优中文姓名补全（已完成并写盘 2026-09-25 E1）**：`voice_actor_cn` 525 条到手、真实 id 覆盖率 100%（「CV 姓名表未缓存」前提作废）；`Output/ship_meta.json` 重写后 **4041/4495 条带 `voice_actor_name`**、既有值变化 0 / 字段消失 0，无名 454 = 427 剧情角色 + 27 个 voice_actor 为 0/-1。备份 `Output/_OLD_bak/ship_meta_pre_25.json`。结论与取证见 **§36**，本条逐字流水外迁 **A29 段**。
7. ✅ **`sharecfgdata` 全 32 表 + `ship_l2d` 完整 LuaJIT 虚拟机解码已收官（2026-12-24，§269 / WF-20 追加）**：
   定位 `(nhash, narray)` 互换 + 指令 `A/B` 掩码，12 指令 VM 在 32 表上 **238,665/238,665 精确边界、0 未知指令**；`ship_skin_template` 标量 99.9517%（真缺 0）、**全部 21 个容器字段 99.8368%（真缺 0）**；`ship_l2d` 还原 **4,246 行 / 140 皮肤**（3,817 条嵌套 `action_trigger`、4,246 条 `range`），供第 4 批直接接线。
8. ✅ **磁盘优化收干 + 背景侧接线完成（2026-10-07）**：`Output/Raw/` 现只含背景家族 **1,922 png / 2.0 GB**；背景**不需要「还原」**（1 包 1 张 Texture2D 直出，无多层可拼，不同于立绘的 v2 合成）。✅ 已接成画廊「背景库」页：`gallery_src/backgrounds.html` + `bg_meta.json`（**1,899 条**）+ `bg_thumbs/`（1,899 张 webp / 32 MB）。
   ⚠️ **中文命名的四档口径（唯一副本，别处没有，口径别混）**：**确定 284 (15.0%)**＝某表背景语义字段整值 == 文件名（`activity_sp_story.change_background` / `expedition_data_by_map.default_background`）/ **图内文字 6 (0.3%)**＝`*_tip` 横幅把活动名烤在像素里，走 §116 的 OCR+目视双路径，是**第二条独立源、不并进「确定」** / **推断 419 (22.1%)**＝只给系列名不冒充具体关卡 / **类目中文说明 1,190 (62.7%)**。每条可回指「表.字段 行号」或取证方式。判据 **WF-30** / 取证 **§115**（含两条否证：`bgm` 名模板反推章节、`icon` 字段面）。
   ✅ 同日已收：补上两张缺图（`bg_worldcruise_14` / `_tip` 源包比导出层新 8 天，不是解析失败，用 `export_assets.py --target bg --only <包名>` 定点补导，索引跟着重建 1,897→**1,899**）；删掉 Raw 里非背景的 **87 件 / 80.1 MB**（v1 附属件，判据 **§111 追加**，逐件 md5 清单 `.diag/cleanup/raw_v1_removed_20261007.json`）；`scripts/organize.py` **裁定不补**（目录前提已烂且会往 `Output/Live2D/` 复制垃圾）；BGM 改 FLAC 并删净 wav/opus（回收 12.81 GB，**§113**）。「规模结论过期」那条已结案（15.74 GiB 换前备份经用户实见确认后由归属会话删除，`_OLD_bak` 回到 2.99 GB，另删闸门 scratch 3.42 GB，**§114**）。
     **10-16 清盘**：删 10-12 前 Chrome profile（488→145）与 9 月 `_OLD_bak`（2.9 GB），`.diag` 66.3→30.4 GB；余批次目录 footprint 脚本不扫，清须另起一轮按批核账，勿顺手 `rm`。
   ✅ 本轮已做：按类目删 `dorm3d/island/char/ui` 共 **21,286 个源包 / 7.53 GB**（删除与登记同时落 `ledger/pruned.json`；依赖闭包闸门独立拦下 `ui/commonui_atlas`，阴性对照 `--cat painting` 全拦、`artresource` 按深层传递依赖拦 105 个）。⚠️ **仍然生效的硬闸**：`extract_spine_v2.py` 写正式区**必须带 `--bak`**（覆写前逐份取前身字节 + md5 全等 + `MANIFEST.json`）——顺带修掉 `main()` 丢返回值造成的「拒绝覆写也 exit 0」。判据 **WF-28** / 取证 **§111**。
8. ✅ **ship_meta `{namecode:XX}` 占位符名（已于 2026-09-20 随 B 根因修复关闭）**：根因=`build_ship_meta.py` 舰名取 `ship_skin_template.name`（皮肤名，含占位符）——**改取 `ship_data_statistics.name`（0 占位符）**后，237 个 ship 级占位符全归零、名称与阵营自洽（`weizhang`→尾张、`xinzexi`→新泽西 等）。残余 ~52 占位符全为 `story` 类（NPC/剧情/2b 联动变体，本就无 stats 舰名，非缺漏）。**2026-09-25 追加**：`name_code` 表已可读（456 行）**且 `{namecode:NNN}` ↔ `name_code.id` 已证成**（自称率 2.13% vs 随机重分配零假设 0.03% = 80×；1760/1760 码可查；替换后语义自洽：拉菲→[比叡]、布里→[明石]）⇒ 需要真名时可直接解占位符，不必再靠 stats 绕。见 §36。详见 §6 第 5 条 B 已完成。
9. ✅ **Live2D 动作数据全量重导落到 269 个模型**（clips 8154 / shell 7 / misassign 0 / PartOpacity 79 模型，曲线 944,136→2,662,615，`l2d_sweep` 269/269 失败 0；`hit_verify` 判据 = WIRING 必须为 0；⚠️ **约 7% 贝塞尔段是数据源天花板，别再攻**，见 §25 / WF-16）。原文逐字见 **A25 段**。
10. ✅ **Live2D 动作语音全线完成**（v1 270 皮肤 → 253 命中 ACB；v2 按船级包去重解码 889 包 / 41,193 音频 / 可定位 4140 皮肤；修掉的语义错 = cue 尾部 `_N` 是**皮肤序号**，§47；剩余 354 无解见 §57，「走设备补取」已否证 §49）。管线 **WF-17** / 证据 **§23**，原文逐字见 **A25 段**。
11. ✅ **已闭环**：摩尔曼斯克「皮肤2」脸上盖着不透明灰梯形（2026-09-26 用户报，09-27 查清并换入 13 张）—— 根因是**判据演进留下的隐形漏检**（旧判据下该值 1.000 → 判"已烤好"根本没进候选；收紧后只重渲了旧清单 35 张、全库从未重扫）。判据已换成两段式 `洞 = 脸谱落笔处不透明占比<0.5 或 MAD(底图 vs 脸谱)>30`，闸门 `scripts/diag/face_gate_labels_check.py` 在 47 个目视裁定样本上 **47/47 全对**；**全库 4488 张「盘上 == 当前管线」不变式已恢复，可当每次系统性修复的回归闸门**。全过程见 **§48 / §52**，流水外迁 **A13 / A21 段**。
12. ⏳ **一批"静止态就在画面内、却没登记"的判定区（2026-09-27 §51 顺带查出，另起一轮）**：
     `fix_model3.py` 登记 `Touch<X>` 的硬前提是"存在同名 `touch_<x>` 动作组"，于是**画面内、不透明度 1、
     但没有同名组**的标记被整批漏掉——实测 `yuanchou_3` 的 `TouchDrag20~23`、`qiershazhi_2` 的
     `TouchDrag7`（6.4×6.2 的大框压在角色身上）、`suweiaitongmeng_2` 的 5 个 `TouchDrag*`。
     游戏侧把这些按钮绑到哪条动作/哪个开关参数**没有权威依据**（`touch_drag20` 这类组根本不存在），
     不能猜着登记。取证工具已就位：`py -3 scripts/diag/l2d_hit_offcanvas.py <key>` 第 ② 段直接列全
     「moc3 里所有 `Touch*` drawable × 是否登记 × 此刻在不在视口内」。
     已知的相关机制（供下一轮起点）：换装状态是**各 clip 用定值曲线锁住 `TouchSiwa`/`Paramaixin` 这类开关参数**，
     所以只要找到"哪条 clip 锁成 1"，就能反推该按钮该播哪条。
13. ✅ **台词字幕 / 两个全局开关 / 索引新口径全部落地（2026-09-27 立项 → 10-03 换入）**：详情页底部字幕条 + 顶部「点击出声 / 显示台词」两开关（localStorage 持久化、互相独立）；换入后 `sibling-tier` 25→**0**、索引 counts 未动、WF-16 五件全绿 112s。原文逐字见 **A25 段**。
14. ✅ **天津风皮肤2「少了空中那份」真根因 = 层绘制序按名字后缀猜**（**§110** / **WF-27**，五条结论已并入该节）。原文逐字见 **A23 段**。

15. ✅ **4 张「整张画的每一层都是关闭态」的皮肤已闭环（2026-12-24，§269）**：
     `qiye_4` / `kelifulan_4` 单层兜底完整；`unknown2_memory` 本地无源包（维持现图）；`qiye_dark_memory`（`frame_0..3` 全关序列）已改为取首帧 `frame_0`（清晰黑白暗黑企业立绘）并换入 `Output/Paintings_v2/` + 重建缩略图，备份 `Output/_OLD_bak/batch2_paintings_20261224/`。

16. ✅ **「有表行、主包未下发」的 44 张皮肤补上「仅台词」档 + `{namecode:NN}` 占位符展开**（2026-09-27 落地）—— 词表第二趟 44 张/565 条正文、索引 `voiceText`、前端 tab 判据 `voiceCount>0 || voiceText>0`、台词行不带播放器。见 **§60**、做法 **WF-22**、流水外迁 **A21 段**。
17. ✅ **Spine 分层不再按目录 glob 猜，改认 prefab 权威清单 `parts.json`**（2026-09-29 落地）—— 234 目录多画 30→0 / 少画 0 / 缺文件 0，15 对本体与 `_hx` 的 CG 全部拉开。见 **§64**、做法 **WF-14 追加**、原五步清单在 **A16 段**。

18、20. ✅ 已闭环（按钮/交互反馈五缺陷关闭 §62/WF-16；CDP 探针端口/profile 走 `scripts/cdp_slot.py` §89）：原文逐字见 **A21 / A25 / A31 段**。
21. ⏳ **变体包按条切分，让 44 张「仅台词」皮肤也能点播**（用户未拍板，先不做）：那 36 张的 `voiceExtra`
     是 v1 时代**整包**导出的单个 wav（`Audio/CV/cv-<n>-<battle|gift>.wav`），对不到具体类别 ⇒
22~27. ✅ 已闭环（`yuanchou_2_hx` 离群槽位剔除 §96–97 / 降级台账 `check_degradation.py` §91 / 画廊皮肤真名 §92–94 / `_dark` 入「其他」§102 / 同名假组键合并 §95）：原文逐字见 **A25 / A31 段**。
28~32. ✅ 已闭环（META 卡无阵营无语音 / 三档制 + 秘书舰三族并回 / 秘书舰语音台词接线 / 配置表链并进更新台 / 静态立绘两处系统性偏差 + 4496 张全量重渲换入）：原文逐字见 **A23 / A24 段**，结论另在 **§101~§108 / §114**，做法 **WF-23 / WF-29**。
     4496/4496 重渲换入全绿，换前备份已于 2026-10-07 删除（唯一回滚路径 = `git show 12eb0db^` 重渲）。原文逐字见 **A24 段**。

33. ⏳ **本轮查出来、与本轮改动无关的待办**：
     ① ~~`face_gate_labels_check.py` 那 4 条既有标签债~~ **已结案（2026-10-06 用户实见）**：
       `makeboluo`/`missd`/`feiteliedadi`/`dunkeerke` 四张对照图用户看过后判"没什么问题"
       ⇒ 维持现状（不叠），标签集不动、判据不动。
     ② ✅ **叠脸门控已按 Unity 原层级与 Prefab 激活态修正（2026-12-24，§269）**：
       `xinzexi_h` 根因是此前在前景面纱 `xinzexi_h_front` **之后**量脸才得 MAD=33.9 并切出硬边；挪回 `draw_order` 原层级后 **MAD=5.4**、硬边消失。全库 92 个自带 `face.m_Sprite` 皮肤同步尊重 `m_IsActive`（12 个关闭态回退原脸，`yunlong_3` 不重复叠 `paintingface/1`）；15 张备份换入、3 对照组 `maxdiff=0`、`make_thumbs` `ok=15/err=0`。
     ③ ~~`gezi_2` Live2D 花瓣固定不动~~ 结案口径**已修正（22:00 那版）**：不是丢曲线，是**画廊只播 `idle`
       一条 clip**（`main_1` 里 10 个 `hxhb*` 会动，要到第 8.12 秒才开始）。但同句里"`idle` 里 14 个花瓣
       参数 0 个会动"**是探针正则漏测**（默认 `^(hxhb|uibh|Paramfh)` 不含 `MB_` 下落一族）——换 `^(MB_|hxhb)`
       后 idle 有 11 个参数会动；真因见 §6.36 / §123。上一轮两条嫌疑都被证据收回，见 §117 开头。

35. ⛔ **Live2D「环境层 + 轮播池」已整体撤销（§117 第四轮）**——错在前提：源包 AnimatorController 实测 `effect` 是**独立一层的默认状态**（权重 1.0 / Override / Loop，全库 224/224 皆如此），网页不该拿它当「轮播池」。第二轮修掉的「抽搐 + 僵硬」：抽搐 = **交接塌帧**（等 motionFinish 才起下一条 ⇒ 旧 clip 淡出退回基准），改成当前 clip 保持循环 + 提前 1.2 秒交叉淡入 + 8 秒最短驻留；僵硬 = 「环境层别抢 pose 参数」做过头，源包那层本是 Override 权重 1.0。轮播权重量法改用**裁过 moc3 量程的可见位移**（`l2d_gallery_capture.py` + `l2d_motion_energy.py`，与游戏录像同一把尺子）。**仍差一截**：游戏角色区 125.8‰ vs 我们 45.5‰，调度器的挑条概率与间隔在 C#/Lua 里、**无权威依据**。原文逐字见 **A25 段**。

34. ✅ **Spine 活跃 `MeshImage`/`UI.Image` 背景层已全量补齐（2026-12-24，§268 / WF-14 追加）**：
     按祖先链 `m_IsActive` 精确筛出 **14 个皮肤 / 15 个真背景层**（自动排除 `*_shophx` 与 `2b_2`/`a2_2` 关闭子节点）；缺失的 5 个顶层包从设备 9.8.160 `base.apk` 基础层 `.ys` 无损拉回。绘制序升级为 `(Canvas.m_SortingOrder, DFS先序)`，精确还原 `haerbin_3`/`kalangshitade` 前后序与 `gaoxiong_6` 双背景夹层；导出页与实时播放均纳入取景并集并新增 `#spBgToggle` 独立背景开关。14/14 提取+CG 重导（`size=2400, animFrame=1`）目视全过、对照组 `maxdiff=0`、`make_thumbs` `ok=14/err=0`、`index.json` diff 零意外变更、8777 实页 5/5 全绿。备份 `Output/_OLD_bak/spine_bg_20261224/`。


36. ✅ **Live2D「花瓣不下落 / 动作后半段冻住」第六~九轮已闭环（2026-10-08→10-09，§123 追加-I…XIII / WF-36）**：
     花瓣＝相位参数越界只硬钳不回绕（运行时补丁 ⑤ 按 ModF 取模，gezi_2 白名单 22 个）；「切动作瞬间部件闪一下」根因＝`Param25` 是两套互斥手部美术的开关，游戏用 `Animator.Play()` 瞬时切换（源包 layer0 462 状态、出边过渡 0 条）从不落在中间，而我们走 2s 淡化必穿过中间那段 ⇒ 修法 (b) 已落：只对互斥美术开关类在切换时钉住进来 clip 的边界值（表 `Output/Live2D/<model>/<model>.snapswitch.json`，判据脚本 `scripts/diag/l2d_snap_criterion_scan.py --emit`，gezi_2 进表 33 参数、相位/口型类零误伤）。
     ↳ **主症状「手一闪一闪」未解决 → 交接见下一条 §6.37**；本条逐字流水（含 追加-III/VI/VII/VIII/IX/X/XI/XII/XIII 的原文与撤回的假设）见 `docs/archive/PROJECT_STATUS_S6重条目瘦身_逐字外迁_2026-10-10.md`（A28 段，原第 286-364 行）。
     ⚠️ 两条本修法**没有回答**的遗留：(1) `ArtMesh325-330`（台账说 `Param25≥0.2` 该亮）在 `home` 实态仍全暗＝B 组还被另一道门关着（画面实测手在，`.diag/zoom_f055.png`）；(2) `ParamJTEyeOpen` 进了表但无效——眨眼层在 `afterMotionUpdate` 之后才写它，钉值被盖掉。
     ⚠️ **待拍板**：snapswitch 表目前只有 gezi_2 一份，且在 gitignore 的 `Output/` 里；臂 ⑤+⑨ 每模型都要跑一次无头 ⇒ 全库 260 皮肤批量 ≈ 9~17 小时。并进资产更新台，还是按需单模型生成？清过 `Output/` 不重生成＝静默退回旧行为。
     ⚠️ 已作废别重走：环境层这条线已被 **§117 第四轮整体撤销**（见 §6.35）；「家族级整族全灭就退上一好值」第二层实测撤销；真台账规模是「管显隐的参数 99/532、真绑定 1,061 对」（原先 504 / 22,028 灌了 95% 的水）。

37. ⚠️ **手部虚影：v2 定点修复 + A/B 已过（2026-10-14）**；以下保留取证边界与独立待办。交接过程见 §123 追加-XXV~XXXII。
    - ⛔ **判死前提「那 34 片＝手」（本轮，新臂 ㉒ `--handdark`）**：两条独立阳性对照——① 只留这 34 片渲染，`home` 第 4 秒画布**零不透明像素**（压根不在取景里），第 7 秒也只占屏 0.6%；② 逐组 hide（A 与 g01…g06 各一张）画面上举着的手**一次都没变**。⇒ 臂 ⑤ 台账与 ⑲「锁存律」分出的家族名单**从未被验过对应哪块美术**，建在其上的判据（含补丁 ⑦ 的「互斥手部美术开关」前提）一律降级为未证。
      ⚠️ 留痕（本节前几版的原句，别照它修）：「**该画手的那组美术（`ArtMesh325-335 / 355-360`）在 `home` 实态里整段是灭的**」——已被上面 ① 推翻：那批片压根不在取景里，画面上举着的手另有其片；「预路过能把锁存的美术带亮」同批作废。
    - ✅ **游戏录屏钉死一条「别修」**：home 第 1~3 秒贴脸特写并甩出画面、15~16 秒人整个不在画面 ⇒ 源动作本来的镜头，不是我方取景 bug（对照图见追加-XX）。
    - ⚠️ **十几轮探针的结构性盲区（本轮发现）**：探针一律直接调 `motionManager.startMotion` ⇒ 绕过页面 `play()`；而 `play()` 里 `played.add(g)` 是「残留复位层 restTick」唯一的装填条件，UI 路径下 home 播满 18.25s 会**回落 idle**（直接调则永远停在 home）⇒ 旧「关/开复位层」A/B 等于两台都关着做，回落那 700ms 参数渐变从未被量到。
    - ✅ **复现样本已到手（第二十一~二十二轮）**：用户指认第 4/7 秒两手没、9/11 各少一只、13 秒两手没；我方走 UI 入口在第 11.03 秒独立拍到「举臂无手」（逐字过程与两次假阳性见 §123 追加-XXI/XXII）。
    - 别再重跑：~~按 ⑯ 重生成台账~~（不存在可复现的函数表）、~~「阶梯键被导出成插值」~~（四条阴性对照判死）、~~环境层盖 pose~~（§117 撤销）、~~「我们只有 1.5 秒站立」~~（抓帧时钟假象）、~~补丁 ⑧「预路过」~~（实测无效、从未入库，追加-XX）、~~手的形变参数导出丢了~~（逐键 0 偏差、moc3 里没有手指参数，`l2d_hand_param_diff.py`）、~~㉙ 面积猎帧抓到的骤降~~（两个事件回帧手都在，追加-XXIV）、**新增：任何只读 `drawables.opacities` 的「手在不在」判据**（对顶点坍缩与画外取景全盲）。
    - **待拍板**（未变，原文见本节上方 §6.36 那条）：snapswitch 表只有 gezi_2 一份、且在 gitignore 的 `Output/` 里。
    - ✅ **交接通道补成"图 + 数"两样（第二十六~二十七夕）**：「暂停」（空格同效）冻帧后同时交参数向量、各片包围盒**和画布 PNG**（服务端把图剥出来另存同名 `.png`；判据 ⑫ 已进 `l2d_pause_e2e.py`，12/12 过）。回放器加 `--gateab`（同一帧四种摆法）与 `--buftrace`（走产品自己的 `#l2Motion`+`#l2Replay` 做直播扫描）。
    - ⚠️ **旧冻帧回放结论仍只作仪器史**：冷启动回放不能揭示不可见片；这一盲点后由直播细扫与 v2 A/B 接替，判据见 §123 追加-XXVII 与 §141 追加。
    - ✅ 导出侧本轮独立判死：源 clip 逐键对账三道断言（名字↔moc3 索引 / 绑定数求和 203+0+300=503 / 逐键取值）全过，`home` 502 条曲线 **0 条异常**。
    - ✅ **v2 已落地并收窄（两轮）**：页面按当前 clip 的 `File` fetch motion3（502 曲线 / 33 开关 / 58 键）。**收窄**：clip 内只钉 `snapMidGate=['Param27']`（虚影唯一的门），其余 18 个开关参数恢复平滑插值——GL 系是 0→18.25s 单段长坡，最近键法会在 ~9.1s 整体翻转，＝用户报的手势/高光切换不对。370 样本：修复态影带 0/370、`--snap-off` 反向 140/370、无逃逸；暂停回归 12 PASS+1 SKIP。判据 §141；交接 `docs/HANDOFF_6.37_手不见了_2026-10-12.md`。
    - ⚠️ 本轮离线新事实（假设，未验）：`home`/`touch_head` 的曲线**全是 `Target=Parameter`，一条 `ModelOpacity`/`PartOpacity` 都没有**；而 `idle` 150 条 / `effect` 51 条 `PartOpacity`。环境层只搬 Parameter（`if(c.Target!=='Parameter') continue`）⇒ **部件级显隐在网页侧整层缺失**（这条独立缺口由此接上），若手的显隐走部件级通道，home 期间没人写它。
- ⚠️ **第十二轮（2026-10-11，§123 追加-XVI…XIX）更正 + 判据 A 定案**：录屏就是 `home`（起点约在 clip 3.3s 处）。
       游戏"站立举手"≈10.5s 与数据里 `ParamHandLChange`/`ParamForearmLChange2` 等 **6.33~16.83s 恒定 10.5s** 对上
       ⇒ **导出没问题**；我先前说的"我们只有 1.5s"是 `l2d_gallery_capture.py` 的**时钟 bug**（拿 `performance.now()`
       当 dt，每帧截图耗 0.7~1.2s ⇒ 帧号与模型时间脱钩 7~34×）。工具已加逐帧墙钟 `timeline.json` + 时间轴自证，
       但**自证仍 FAIL**（期望 5.83s vs 真实轴 9.31s；合成 `__tnow` 那条路已证不管用）⇒ **修到 PASS 前无头抓帧
       不许用于时序判据**；像素 time-warp 亦自判死（正放代价 ≈ 倒放）。⚠️ §6.35 那组"125.8‰ vs 45.5‰"能量对照
       出自同一把尺子，**重测前不许再当结论引用**。主问题剩下的分支不变：显隐锁存（追加-XV）+ `effect` 层 51 条
       PartOpacity 未搬；修法候选 (a) 预路过补齐键 (b) 每帧显式写不透明度。
     - **别再重跑的四条**（`§123 追加-XII` 全是否证）：部件(Part)门关着 / 导出丢了曲线 /
       「`home` 不驱动的那 30 个参数」/ 两套 drawable 名字数组错位。
       ⚠️ 其中"部件门关着"这条**当时的仪器是坏的**（读的是不存在的键 `D.partMatch`/`parts.defaultValues`），
       第十轮用正确读法重测后**结论不变**（部件 195 片全程为 1），但依据已换——别再引用旧那条取证过程。
       **别再投的方向**（`追加-XIII`）：家族级「整族全灭就退回上一好值」——33 个家族常态就有 18 个全灭，
       该信号不区分"该灭"与"闪灭"，兜住一帧没救回来、反而多钉 0.4 秒，已撤销。
     - **两条独立小缺口**（与主问题无关，随时可做）：表漏 5 条 clip（`touch_body`/`touch_idle1`/
       `touch_idle2`/`touch_idle15`/`touch_drag1`，开头 0.6s 内 `Param25` 非常量 ⇒ 放宽恒定窗口即可）；
       全库 260 皮肤都没有表（每模型要跑臂 ⑤+⑨ 各一次无头，约 2~4 分钟，批量 9~17 小时，需拍板）。
     - **账目与坑**：① ~~`PROJECT_STATUS.md` 已 540+ 行超红线，§6.36 里那些 ✅ 过程段该整段逐字归档~~
       （**已于 2026-10-10 第十九轮做完**：535→450 行，§6.36/37 与待办 5/8 的过程段逐字外迁 **A28 段**，
       四条核对全过；段号→文件的查找表新建在 `docs/archive/README.md`）；② `gallery_src/index.html` 曾有未提交的「3D 宿舍」入口导致硬链 7/8，
       **2026-10-14 收尾复查已是 10/10 同 inode、漂移 0**；③ 无头探针已加 cache-buster（固定 user-data-dir 会端出缓存里的旧 `index.html`，
       症状是"补丁改了但行为逐帧相同"）；④ 「暂停」按钮已做完（2026-10-11，§6.37 末段）。
     - **取证与工具**：判据脚本 `scripts/diag/l2d_snap_criterion_scan.py`（`--emit` 落表）；
       探针 `scripts/diag/l2d_part_flicker_probe.py` 臂 ⑤ `--mapall` / ⑨ `--deform` / ⑩ `--snapab` /
       ⑪ `--partcheck` / ⑫ `--gatefind`；台账 `.diag/l2d_opacity_map_gezi_2.json`；
       时间轴 `.diag/l2d_snapab_gezi_2_{off,on}.txt`。
38. ⏳ **gezi touch_idle 抽搐/做不完**：`5e9e859` 修常量回绕仍复现；数据/叠加层已排除，留待后续，见 §199。

---

## 7. 新会话对接指南

新会话发送：
```
我在做碧蓝航线 AssetBundles 解包项目。
进度: D:\Azur Lane Assets\PROJECT_STATUS.md
规则: D:\Azur Lane Assets\AGENTS.md（含文档写入路由表）
当前主线: v2 数据驱动管线（§9）+ gallery_v2（§10）
下一步: [具体任务]
```
要点：**画廊视觉（Q 轮）的待用户拍板项与待办在 §6 顶部 ★ 块，接手先读它**。静态立绘 / Spine 已由 v2 全量收官，Live2D 动作层已于 2026-09-21 按权威映射重建完毕，**2026-09-23 网页交互层三个根因（命中包含判定 / idle 循环 / V-P 坐标系）已修并回归**。接手前先读 §9 理解「游戏数据自洽、不要猜坐标/不要按位置猜参数名」这一核心结论。**验动效一律看内容**（曲线条数、Id 是否命中参数表、值是否随时间变化），不要只看 `currentGroup`/组名标签——空壳也能"启动"，这个坑已踩过一次（`docs/TROUBLESHOOTING.md` §17、`docs/WORKFLOWS.md` WF-7）。**验交互一律用独立锚点**——合成点击若与被测映射同源会自洽闭环、全绿也说明不了对齐（§20、WF-16）。历史 v1 调试见 `docs/archive/`，一般无需再读。**背景库那条线（2026-10-07 交接，全文在 §115/§116 + WF-30）**：① **未决两件**——`*_tip` 同批 OCR 读到的奖励舰名 6 条里 3 条在 `ship_meta.json` 的 `cn` 查不到（读错 vs 译名口径不明 ⇒ 该字段故意不发布），以及 `exact > baked` 优先级**当前是空规则**（没有一张图同时有两种源，所以只打印不报绿，真出现冲突样本再升级为闸门）；② **别再走的路**——"把 OCR 铺到其余 1,190 张无名图"已抽样否证（48 张可用收益 **0/48**，那 4 条"像标题"全是奖励句子与机型名牌；工具 `scripts/diag/bg_ocr_yield_sample.py`），`helpbg` 那 364 张在 773 张表里**零引用**、连表 join 也没有；**词根中文名的两条自动路本轮都跑到天花板**——
      拼音整值（`lazy_pinyin` 比 773 张表的中文短名）✅ 已发布 `inputs/gamecfg/bg_root_labels.json`：
      213 根里唯一命中 **18 组 / 150 张**，多义（`yujin` = 余烬/浴巾）一律不发；
      把词根当字段整值反查同行中文名 ❌ 已否证（命中 12 组多为错配：`night`→「休息或其它」、`commander`→「装扮」），别再跑；
      ⇒ 2026-10-19 补了**两条拼音桥**（`activity_sp_story.story` → `memory_group.title`；`child2_ending.performance` → 养成计划名）+ `category` 类目档：英文根 **70→9 个**（`bsmre`/`fujinwan`/`storymap_*` 等零引用根保留英文）；③ **换机器/清过盘之后要按序重跑**：`tools/sharecfg_re/41_export_lua_tables.py`（产 `.diag/sharecfg_re/lua_json/`）→ `49_publish_bg_scene.py` → `50_publish_bg_roots.py`（词根中文词典）→ `scripts/ocr_bg_tip_titles.py`（需 `rapidocr_onnxruntime`）→ `scripts/build_bg_meta.py` → `scripts/make_bg_thumbs.py`，然后 `deploy_gallery.py`；两份 `inputs/gamecfg/bg_*.json` 是 gitignore 的产物、**台账在 `MANIFEST.json`**，跑前先 `scripts/diag/check_inputs.py`；④ 页面依赖 `Output/Raw/`（已进 WF-15 承重白名单），个别包补导用 `export_assets.py --target <类目> --only <包名>`，别整类目重导覆写已验证产物；⑤ **探针瞬时红要重跑再判**：本机同时压着多个后台标注代理、或别的会话正在写 `gallery_src/index.html` 时，
     `原图真的解出像素`（等 2.5s 解码）与 `index.html 入口按钮` 会各红一次——实测三连跑 红/红/绿，
     **别把瞬时红当回归**，更不要在它红着的时候去改判据。
⑥ **背景库改造 P0~P4 全部收官（P2 于 2026-10-07 落地）**：四期现状见 **§2.3**；导出层取证 **§118** /
     流程 **WF-33**；P2 的口径与实现流水（1,305 格标注、17 格裁定、发布件、标注正本入库、schema 3、探针三组判据、两条别再走的路）**已逐字外迁 A26 段**。结论一句话：有角色 535 / 无角色 770，从没标注过的 604 张用「缺字段」表达（绝不补 0）。
⑦ **背景库 P5「AI 超分」已否决并彻底清除（2026-10-08）**：原资产糊在源包 ASTC，超分产物与脚本已全部删除；过程与孪生扫描教训见 **§121 / WF-35**，原文逐字见 **A31 段**。

---

## 8. 技术备忘

**立绘命名**：`{舰名}`默认皮 / `_2`第2套 / `_tex`纹理 / `_n`夜战 / `_hx`换色 / `_rw`人物 / `_bj`背景 / `_front`前景 / `_jz`舰装 / `_alter`改造 / `_hei`黑化。多数脸烤进 `_rw`（仅 ~4% 有独立 face 部件）。
> **⚠️ 语义纠正（用户 2026-09-20 实测确认，别再按字面理解）**：**`_hx`「换色」实为和谐版**（内容被和谐处理后的立绘，不是调色变体）；**`_n`「夜战」实为不显示背景的立绘**（同一皮肤的无背景版，不是夜间场景）。二者都不是"另一套皮肤"。
> **⚠️ 又一处字面陷阱（用户 2026-10-03 纠正，见 **§88**）**：**`_hei`「黑化」实为剧情演出里的黑脸剪影**——不是另一套皮肤、**不是单独角色**、**本来就没有配音**（这 16 个键 `category` 全是 `story`、表内皮肤名是 `？？？`）。语音/台词层对它"不回退、归零算预期"是**对的**，但代码注释里"独立发声实体（用户裁定）"那句是错误转述，别当授权往下推。
> **✅ 画廊标签已改准（2026-09-20）**：`build_gallery_index.VARMAP` 由 `{'hx':'换色','n':'夜战'}` 改为 `{'hx':'和谐版','n':'无背景版'}`，重建 index 后 **1746 条皮肤 label 更新**，逐字段 diff 确认**非 label 字段变化 0**、船集合与皮肤集合完全不变、无「夜战/换色」残留。组合态形如 `皮肤2·无背景版·和谐版`。

**Live2D 结构**：`Output/Live2D/{name}/` = `{name}.model3.json` + `.moc3` + `.physics3.json` + `texture_*.png` + `motion/*.motion3.json`。

**PPtr 解析**：`m_Sprite=(FileID,PathID)`；FileID=0 本包，FileID=N → `SerializedFile.externals[N-1]` 的 CAB 名（≠ manifest deps 字母序）。

---

## 9. 当前主线：v2 数据驱动管线 ✅（2026-09-15，取代 v1 攻关路线）

### 9.1 匹配机制（游戏本体权威答案）★核心突破
- `AssetBundles/dependencies`(6.4MB 单包) 内 MonoBehaviour 携带 **86,398 条官方依赖表** → `Output/dependency_manifest.json`。
- 部件→纹理包 = deps + externals；对象定位 = PathID 精确匹配（一包多 mesh 不再错拿）；放置 = 统一 Unity UI 数学（anchor/pivot/sizeDelta/anchoredPosition/localScale 全递归；有 mesh 部件按画框 `mRawSpriteSize` 非等比映射 rect，无 mesh 部件 textureRect 直接拉伸铺满 rect）。
- 逆向关键：新版 bundle header `unity_version` 伪装成 `5.x.x`，真实 `2022.3.62f3` → 需 `UnityPy.config.FALLBACK_UNITY_VERSION="2022.3.62f3"`。静态立绘 = **纯 UI 结构**（RectTransform/CanvasRenderer，无 MeshRenderer），游戏把每个部件位置/大小/anchor/pivot 全写死，合成不需猜坐标。

### 9.2 静态立绘 v2（`scripts/compose_paintings_v2.py`）⚠️
零猜测、零手调。疑难样本 7/7 目视正确；v1 需手调的 feiteliekaer_3 / xili_alter / hailunna_4 现无参数自动正确。表情差分 `--faces all` 输出 `{name}_face{k}.png`。
> ✅ **嵌套容器错位已修（2026-09-18）**：带中间容器（`layers`/`Touch`）的皮肤子层曾被 `layout_all` 仿射多减 `p_local[0]` 甩偏（非 sortingOrder 问题），修复提交 `52782a7`，扫描 85/4486 受影响已全部换入。
> ✅ **i404 型背景缝隙已修（2026-09-19）**：无 mesh 部件误用 `mRawSpriteSize` 当画框致视差背景带压窄，改按 textureRect 拉伸铺满 RectTransform，10 张受影响已换入（见 §6 第 2 条）。注意 painting 本身即半景特写，完整 CG 走 Spine 线。
**全量收官**：4300 → **4486**（补合成 190，成功 186 / 失败 4 为非主皮肤杂项包，已加过滤）。输出 `Output/Paintings_v2/`。
> ✅ **2026-09-27 只画"游戏里开着的层"**（§9.3 第 7 条 / `TROUBLESHOOTING.md` §55）：`parse_painting`
> 现在把「自身 + 全祖先 `m_IsActive`」算进部件的 `active` 字段，`compose` 据此过滤。
> 全库 4488 张里 125 张有关闭层、48 张画面会变（26 张黑头 `shadow` + 14 张贴了 "NOT ABLE TO DISPLAY"
> 遮挡条 + 8 张赤城·改叠了四份画法），已备份换入并重建缩略图；12 张对照组逐字节零回退。
> 审计出口：`C.INACTIVE_SKIPPED`（跳过了哪些层）/ `C.INACTIVE_ALL`（4 张全层关闭、未过滤）。

### 9.3 九个系统性根因修复 ★教训（全部代码级、零逐角色参数）
1. 无 mesh 整图部件**双重 Y 翻转** → root 背景层颠倒。修：`arr = A[rect.y : rect.y+h]`。
2. Spine atlas 页纹理需 **`flip=True`**（运行时按行0=顶采样）。
3. Windows 分离进程 stdout 默认 GBK，`print('✓')` 抛错致全量**假失败** → `sys.stdout.reconfigure('utf-8')` + 子进程 `PYTHONIOENCODING=utf-8`。
4. `layout_all` **root scale 只乘子层未乘 root 自身** → 层间比例错。修：局部空间纯 anchor 数学 + 仿射映射世界 + 自身 scale 绕 pivot（负=镜像）+ root 屏幕适配 scale 归一为 1。
5. 无 mesh 部件**误用 `mRawSpriteSize` 当画框** → i404 型视差背景带（记录切分前原图尺寸）被压窄留黑洞。修：按 UI Image 语义 textureRect 拉伸铺满 RectTransform；mesh 部件才用 frame。
6. `rasterize_mesh` **把内容钳死在画框内** → mesh 顶点合法越框的皮肤（kuersike_rw 头部伸出框顶 713px）被裁头、纹理矩形露缝。修：按内容实际 AABB 输出（±2~3 倍框安全钳），越框部分由 render() 仿射照常映射。
7. **不读 `GameObject.m_IsActive`** → 游戏里**关着**的层被一律画上去：`shadow` 纯黑剪影压在头上（用户报的「头黑」）、`shop_hx`/`*_shophx` 的「NOT ABLE TO DISPLAY」遮挡条贴在身上、`chicheng_alter_rw1..4` 四份备用画法叠成四个身子。修：`parse_painting` 把「自身 + 全祖先激活」算进部件的 `active` 字段、`compose` 只画开着的层；**`face` 槽豁免**（恒关、运行时才激活，是 §48 叠层的输入）、**过滤后一层不剩则原样保留**（4 张全层关闭的皮肤清空＝静默失败）。全库 4488 张命中 125、画面真会变 48、逐字节不变 73。见 **§55**。
8. **`canvas.paste(img, box, img)` 把 alpha 通道缩放两次**（Pillow 对 RGBA 蒙版的行为，文档原话 "scaling the alpha channel twice"）→ 铺在空画布上时 `a → a²/255`，**全部 4500 张的柔边系统性偏淡**（在盘成品 99.81% 半透明像素命中 a²/255）；连带打出 1px 透明缝（用户报的「白雪皮肤2 脖子一条细空线」）、把叠脸门控的 `alpha>=250` 读数压低 ⇒ `gezi_2` **正式产物一直在发被误叠的错表情**。修：`over()` = `Image.alpha_composite`（标准 source-over）。见 **§114 / WF-29**。
9. **画布只取 `max(x+w)`/`max(y+h)`、从不减 min** → 世界框落在负侧的部件被 paste 静默裁掉（`beier_rw` 丢该层 15%、`jinluhao_2` **整张画下半截没了**、`i404` 只剩偏在一角的残片）。修：`canvas_frame()` = **所有节点框 ∪ 各层落笔框**的并集，min 钳在 0。⚠ 两个反例都进了判据：为省内存把容器 rect 从 max 侧剔掉 ⇒ `baixue` 画布**变窄**反而新裁 2,771 像素；只按「负侧框」筛候选 ⇒ 影响面低估为 19 张（抽样实测 **2.0% ≈ 90 张**）。见 **§114**。
> 结论再次印证：游戏数据自洽，所有错位都是解析姿势不对。第 8/9 条补一句：**"姿势"也包括
> 用什么库函数落笔、画布边界取在哪**——数据读对了，落盘算子错一样全库错，且**不报任何错**。
> （完整明细含文件行号与验证样本，见 `docs/archive/PROJECT_STATUS_历史归档.md` 末尾「完整明细存档」。）

### 9.4 Spine v2（`scripts/extract_spine_v2.py`）✅
双结构兼容（内联型 + 分离 `_res` 型）+ 外部页纹理按 deps 补齐 → `Output/Spine_v2/`。全量 **232 主包**完成。skel 3.8.99，皮肤为多部件骨骼（B/M/T）需分层合成。

**失败语义已收口（2026-10-07）**：`main()` 现在 `失败 N>0 → exit 1`（以前掉出函数尾 ⇒ `sys.exit(None)` ⇒ 0），且整批路径下「提取成功但 `parts.json` 落不下」不再伪装成行首 `✓`（原 `parts.json ✗ 原因` 塞在行尾，而两个调用方 judge 都按行首匹配 ⇒ `run_v2_full` 连 `ERRORS.log` 都不写）。核实过两个程序化调用方（`run_v2_full.py:100` / `update_pipeline.py` `st_spine`）本来就不看退出码，故非零退出对它们是纯增益、无需放行。闸门 `py -3 scripts/diag/test_spine_exit_code.py`（桩驱动真实 `main()`，6 例含备份闸 exit 2 不退化）。取证 **§111 第 4 节** / 原则 **WF-15 第 1 条**（其余 8 个脚本仍未修，退出码依旧不作通过证据）。

### 9.5 Live2D 核查 ✅（2026-09-21 结论已更正）
266 个 live2d 包本地零缺失、自包含。**旧结论「剩余仅 motion 质量（§2.5 B 类 12 模型）」是错的**：
motion 大面积失效源于我们自己的解析器（帧 0 护栏 + 曲线名按位置猜），不是资产缺口；
已按 `genericBindings`/`crc32` 权威映射全量重建（见 §2.5 与 `docs/TROUBLESHOOTING.md` §17）。
资产层真为空的只有 7 条 clip（`effect` / `idle11` 一类占位动画）。

---

## 10. 本地资产浏览平台 `Output/gallery_v2` ✅（2026-09-15）

- **形态**：本地网页（源 28GB / Paintings 15GB，上线不现实），参照 l2d.su，中文名展示 静态立绘 + Spine + Live2D + 语音。**另有两张独立子页**：`bgm.html`「音乐库」（§112/§113）与 `backgrounds.html`「背景库」（§115/§116 / WF-30），主页顶部「页面」组两个按钮进；子页与主页共用 `theme.css`，各自有 CDP 探针（`bgm_page_probe.py` / `bg_page_probe.py`）。
- **数据**：`build_gallery_index.py`（合并四类 + `ship_name_map` 拼音→中文 812 条 → `index.json/js`；Spine 皮肤附 `cg` 字段指向 `CG_v2/`）+ `make_thumbs.py`（Paintings_v2 + CG_v2 → 380px WebP，CG 缩略图 `<stem>_cg.webp`）。结果 954 船 / 4489 皮肤 / spine 231 / CG 231 / live2d 256 / 语音 268。
- **前端** `index.html`：网格懒加载 + 搜索/阵营/舰种/稀有度筛选 + **类别分段（全部/舰船/剧情角色/剧情剪影 四档，主网格按 `category` 分区渲染各带小标题计数；「剧情剪影」是 2026-10-03 加的第 4 档，`_hei` 已不进皮肤区也不进主网格，见 §90）**；详情四标签。「静态立绘」对 Spine 皮肤默认展示全屏 CG（可切换回 painting 原件），支持**滚轮缩放(光标锚点)/拖拽平移/双击100%/全屏浏览/复位**；Spine 标签 `vendor/spine/spine-all.js`(3.8) 分层 WebGL 播放（相机视口/动画过滤已修，**支持全屏**）。服务器统一响应 `Cache-Control: no-cache`，改版后浏览器不再吃旧缓存。
- **前端取景与视角记忆 ✅（2026-09-27，§59 / WF-16 追加）**：弹窗上限放大、内容框取景、双击 1:1、视角记忆与 `refit(preserve)` 的**全部过程与 A/B 实测已逐字外迁 A30 段**（`docs/archive/PROJECT_STATUS_S10取景记忆_逐字外迁_2026-10-12.md`）。
- **视觉语言：定稿 = 水面背景 + 玻璃拟态 + iOS 丝滑（2026-09-29 刷进正本）**。
  前四版背景与两次"整体换风格"全被否，**共同败因是"背景自己在动"**——定稿版把"动"交还给用户：
  静止逐像素不动、划过才起浪；卡片/导航栏是透玻璃（alpha .05 + 常驻斜反光）不是磨砂白卡；
  控件选中走材质态不整块填色；交互只改亮度、全表零过冲。
  视觉回归 `gallery_motion_probe.py`（§62/WF-16）；三页局部玻璃见 **§142/WF-41**；高频控件每次进入展开（§215）。
- **「滑鼠标卡顿」已归因：不是水面**（2026-10-14，**§143 / §143 补 / WF-42**）。新探针 `hover_frame_cost_probe.py`（CDP 可信鼠标事件，含 `:hover`）跑 2×2：**水面 +0.8ms/帧**（CPU 0.44：模拟 .23/上传 .13/绘制 .06）、**卡片悬停 +27ms**；水面占可见像素 **73%**。真根因 = `main` 里 1021 张卡各带一个 3D transform（property tree 节点）；**已落地：transform 挪到 `:hover` + `isolation:isolate`** ⇒ 真实划鼠标 **23.3→6.8ms（fps 43→147）**、零观感损失；另有 `dpr` 上限 1.5→1（HiDPI 像素 −56%）。`texSubImage2D` 配对量出 0.000ms/帧、原 −34% 已作废。
- **2026-10-11 定案：卡片盒内零 `backdrop-filter`，真折射只留导航栏**。CSS 模糊推不动像素 ⇒
  前几轮"还是毛玻璃"与参数无关；真折射要按元素实测尺寸现算法线图喂 `feImage`+`feDisplacementMap`。
  卡面那圈磨砂边墙（`::before` 挂 mask 只留 12px 环）**已整条删除**：祖先 `rotateX/rotateY` 一非 0，
  Chrome 就丢掉子元素那层 mask ⇒ `blur(17px)` 铺满整张卡（六态对照与两条被证伪的旧根因见 **§136**）。
  ⇒ 划水中位 16.7 → **3.3ms**；成本单位是**盒子个数**（§134：70 张卡各注回一盒 = 6.8ms）。
  踩坑 **§133~§136**、做法 **WF-40**、工具 `glass_perf_probe.py`（`--hover` 六态判据 + 架构闸门：
  卡片挂任一滤镜盒即 `exit 1`）。⚠️ 遗留：`motion_probe` 5c 回落**先前就红**，未处理未放宽。
- **液态玻璃＝音乐库三盒（播放器/搜索框/播放行）**：折射抽在 `gallery_src/liquid_glass.js`；换曲时旧播放行走 `unmount` 摘盒，普通行仍零盒。**页头那条 18px 边墙
  三页全撤**（用户实机：首页/背景库也报"横幅下有条杠"；照片暗部实测抬亮 47/255 级 ⇒ 读作杠，§138 补）。
  进度条改为**底部实线墨轨 + 淡墨洇**（SVG 只负责气质，LINE 负责准头；缓冲层来自 `A.buffered`）。闸门反向：两份 glass 探针各加**禁挂/零盒**档。
- **收藏与网站背景 ✅**：`favorites.js` 四页共用稳定键收藏，卡片/曲目/背景/弹窗均有星标与「只看收藏」。`gallery.sitebg` 画在 body 背景（首页设背景停水面 canvas）；立绘 contain、壁纸 cover。站用背景只给实际控件局部加烟熏玻璃，空白 header/工具容器透明，选中态昼夜对比度 ≥4.5:1，背景图本身不变；验收 `favorites_probe.py`，细节见 **WF-41 / §142**。
- **⏪ 2026-10-20 第一轮（播放器/两页交互/动态背景）：已整体回滚**（用户判定**视觉不合格**）。踩坑结论保留（§161~§163），**这套视觉方向不要原样重做**。
- **✅ 动态背景（Spine/Live2D 设为网站背景）已接回入口**：`site_bg_live.js` 从 `4f3ea18` 取回，三页各引一行；首页 `renderActs` 恢复 `bgTarget`（Live2D→Spine→静态）与静态次级键，`favorites.js` 按 `kind+key` 判等（动态无 `url`），动态分支不再写 `url("")`。**限帧 24fps**、后台暂停、DPR≤1.5；真 GPU 实测每帧主线程 0.24ms / 零长任务，内存 Live2D +0.01GB、Spine +0.18GB（**WF-52 / §173**）。验收 `livebg_ui_probe.py`（真 UI 路径）+ `site_live_bg_probe.py` 12/12。
- **✅ 音乐库（2026-12-25，§276 / §278 / §279）**：全页重构为「澄澈冰海琉璃」双主题（掀开旧灰幕、换现代极简深海星夜默认壁纸 `bgm_chart_bg.webp`、分层冰海玻璃、6 列对齐表头、滑移胶囊、一键「纯净听歌」模式 `Z`）；仅播放器 `#bar` 1 盒挂 `LiquidGlass` 真边缘折射（591 普通行零 `backdrop-filter`）；**§278** 移除假水滴、`bgm_liquid.js` 重写为 WebGL2 光学冰海棱镜光液槽（11.5px→19.5px 舒展+1.18x 弹性微透镜滑块+双层焦散+RGB 微色散+安全 Web Audio `energy`/`bass` 联动+2D 兜底）；**§279** 播放键 `#pp` 升级为**随鼠标 3D 旋转的透明空心卫星轨道球体**（`OrbitalPlayButton`，4 条交错轨道+卫星尾迹+惯性阻尼+无地球实体）；更新台挑选页同步扩容（1440×850 下 `#liveList` 438px/11 条完整可见）、拆分 `core`（核心配置与依赖，含普通新增混合纳入已变更核心包+自动备份与回滚+0 项常驻灰显）与可选 `dorm`（3D 宿舍，默认不勾选）并默认勾选 5 个必拉核心分类；更新台运行进度卡 `.gauge` 重绘为「碧蓝航线 · 精致星海破浪」（纯星海蓝金磨砂外框、58px 双层视差 SVG 波浪、现代驱逐舰剪影与尾迹、真实百分比微标、6px 四态分段胶囊总条，保留全部既有 DOM ID 与 `calm` 零动画降级，`panel_live_probe` 全绿）。
- **✅ 2026-10-21 新接线**：三页 `loading.js`；「背景标注」复核台；音乐活动回忆 86/569；控制台「新一轮」（**WF-55~57、§171~176**）。10-22 修首屏遮罩/卡点/主按钮重复；10-23 修控制台状态与 CG 前置（§177/WF-59）；更新已完（03 9/9·04 1/1·05 4/4），bg_* 反向指纹/完成态/海图/队列/水波/引导/航行条/续跑/终端推进/标注选中态已修（§186~206）。✅ **2026-12-24 第 4 批探针全面对齐（§271）**：`gemini_fx.js` 移除唯一残留过冲曲线 `cubic-bezier(.2,1.5,.4,1)`、`theme.css` 夜间 `--w-foam` 换档 `#669DF6`、弹窗新增 `[ / ]` 切舰船快捷键与双交互速查；四页 `390px`/`2560px` 零横向溢出；`gallery_cat3_probe`（21/21 全绿）、`gallery_motion_probe --page index.html`（全绿，修复 `_alpha()` 正则并对齐 Gemini 极简规范）、`bgm_page_probe`（全绿）。
- **源码治理**：画廊前端源码在**仓库内 `gallery_src/`**（唯一权威版本），`Output/gallery_v2/` 是运行目录（gitignore）。**2026-09-26 起两边改成硬链接**（同一份磁盘数据两个路径名），**2026-10-07 起两边清单以 `scripts/deploy_gallery.py` 的 `FILES` 为准（个数与名单都别在文档里抄，这里曾长期写"4/4 已全部换链"、又写过"现 7 项"，加页面之后早就对不上了）**：改正本即刻生效、不需再部署。`deploy_gallery.py` 三态——默认 copy 修复（断链后的回退手段）/ `--check` **要求 `FILES` 全部同 inode，断链或漂移都 `exit 1`** / `--relink` 换链（要求两边逐字节相同，且正本有未提交改动者自动跳过，防打断并行会话）。⚠️ 断链由整文件写回的原子保存造成；结构性 `--check` 与 AGENTS.md 收尾顺序已钉住。断链后按 AGENTS.md 收尾顺序部署、提交、`--relink`；见 §43 与 WF-16。CG 导出页 `cg_export.html` 同样入 `gallery_src/`；服务器 `_gallery_server.py` 提供 `POST /save_cg` 落盘接口，`--export` 参数直开导出页。⚠️ 服务器自动识别根（`gallery_v2`→上一级，`gallery_src`→`../Output`），两份 bat 都可用（2026-10-23 修）。
- **运行**：`启动资产浏览器.bat`（→ `_gallery_server.py`：8777 端口 + `allow_reuse_address` + 端口占用即复用 + 结尾 `pause`，杜绝闪退）。file:// 下立绘/语音可看，Spine `fetch` 被 CORS 拦需走 .bat。
- **运行时库台账**（2026-12-20 核销）：`vendor/` 19 个第三方 JS 的版本/来源/sha256 记进 **`gallery_src/vendor/MANIFEST.json`**，换机器跑 `py -3 scripts/fetch_gallery_vendor.py` 补齐（哈希+字节数双对上才落盘，`--check` 只校验）。~~`vendor/spine/spine-all.js` 3.8.75 无可校验源（未拍板）~~ **已结案**：2026-12-16 已升级为 Spine `4.3.13` 原样入库 `gallery_src/vendor/spine/spine-all.js` 并带 unpkg sha256 校验源（`fetch_gallery_vendor.py --check` 19/19 全绿、`check_vendor_closure.py` PASS）。
- **限制**：~~Live2D 暂只显示贴图~~ **已接动作播放**（2026-09-20，`vendor/live2d/` 三脚本本地就位，见 §6.7）；Live2D/Spine 标签均需走本地服务器（file:// 下 fetch 被 CORS 拦）。

---

> **历史归档**：v1 时代攻关路线、多部件合成已知问题清单（Bug#1-#4）、7-30/7-31 修复记录、bj 背景层专项、调参工具 v3-v6 会话流水、旧 Spine Viewer 调试史 → 全部见 `docs/archive/PROJECT_STATUS_历史归档.md`。
