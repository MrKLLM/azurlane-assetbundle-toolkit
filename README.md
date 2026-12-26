# 碧蓝航线 AssetBundles 解包与资产还原

> 从《碧蓝航线》(Azur Lane) Unity AssetBundle 中解包、还原**静态立绘 / Spine 动态立绘 / Live2D / 语音 / 背景**等资产的数据驱动工具链与研究记录。

## ⚠️ 关于本仓库

- 本仓库**只包含脚本与文档，不含任何游戏资产**。
- 游戏源包 `files/`、导出产物 `Output/`、第三方工具 `tools/` 均已被 `.gitignore` 排除（体积数十 GB + 版权原因）。
- Clone 后需自备游戏 AssetBundle 放到 `files/AssetBundles/`，脚本按此路径读取。
- 仅供个人学习研究，请遵守游戏服务条款与相关版权。

## 成果概览

| 资产 | 数量 | 说明 |
|---|---|---|
| 静态立绘 | 4,486 张 | v2 数据驱动合成，零手调 |
| Spine 动态立绘 | 232 主包 | 多部件骨骼分层 |
| 全屏 CG | 231 张 | Spine setup pose 浏览器端批量导出（长边 2400，`Output/CG_v2`） |
| Live2D | 256 模型 | 纹理/物理/motion |
| 语音 | 4,370 WAV | BGM/CV/Other/SE |
| 背景族 | ~1,900 张 | bg/helpbg/commonbg/loadingbg 等 |

另有一个本地资产浏览平台 `Output/gallery_v2`（由脚本生成，产物不入库）。完整进度见 [`PROJECT_STATUS.md`](PROJECT_STATUS.md)。

## 核心方法（一句话）

游戏把每个部件的位置 / 大小 / anchor / pivot / 依赖**全写死在资产里**：用 `dependencies` 官方依赖表 + `PPtr→SerializedFile.externals` 解析定位纹理包，再用统一的 Unity UI 布局数学放置 → **无需猜坐标**。

关键坑：新版 bundle header 的 `unity_version` 被伪装成 `5.x.x`，真实为 `2022.3.62f3`，需设 `UnityPy.config.FALLBACK_UNITY_VERSION = "2022.3.62f3"`，否则 UnityPy/ALPA 全部解析失败。

## 仓库结构

```
AGENTS.md            # agent 协作规则（含文档写入路由表）
PROJECT_STATUS.md    # 当前进度快照（跨会话对接入口）
IDEA.md              # 想法备忘
scripts/             # 数据驱动还原管线与工具脚本
gallery_src/         # 本地浏览平台前端源码（唯一权威版本，deploy_gallery.py 同步到 Output/gallery_v2）
docs/                # 操作手册 / 工作流 / 踩坑 / 工具说明 / 归档
```

## 主要脚本（`scripts/`）

| 脚本 | 作用 |
|---|---|
| `scan_assets.py` | 扫描 AssetBundles 生成清单 |
| `export_assets.py` | UnityPy 批量导出纹理/网格（背景族等） |
| `export_cue_audio.py` | CRIWARE `.b` → WAV 音频导出 |
| `export_dependency_manifest.py` | 导出 86k 条官方依赖表 |
| `compose_paintings_v2.py` | ★ 静态立绘 v2 合成（数据驱动） |
| `extract_spine_v2.py` | ★ Spine 动态立绘 v2 提取 |
| `run_v2_full.py` | v2 全量批跑编排 |
| `reconstruct_live2d.py` / `fix_model3.py` / `extract_motions.py` / `apply_live2d_motions.py` | Live2D 还原与动作重建（流程见 `docs/WORKFLOWS.md` WF-7） |
| `build_gallery_index.py` / `make_thumbs.py` | 生成本地浏览平台数据与缩略图（含 CG_v2） |
| `deploy_gallery.py` | `gallery_src/` 前端源码 → `Output/gallery_v2/` 部署同步（Live2D 网页交互改动流程与回归见 `docs/WORKFLOWS.md` WF-16） |
| `gallery_src/cg_export.html` | Spine setup pose 全屏 CG 批量导出页（配 `_gallery_server.py --export` / 无头 Chrome） |
| `scrape_wiki_fast.py` / `generate_ship_database.py` / `ship_name_map.py` | 舰船 wiki 数据与中文名映射 |
| `mumu_sync.py` / `mumu_adb.py` | 与模拟器增量同步资产 |

## 快速上手

```bash
pip install -r requirements.txt     # 核心依赖（UnityPy 1.25.x 等）
python scripts/scan_assets.py       # 生成资产清单
python scripts/export_dependency_manifest.py
python scripts/compose_paintings_v2.py <皮肤名>   # 合成单张样本
```

> 环境为 Windows + Python 3.11/3.13。批量脚本遵循「先样本确认后全量」原则。

## 游戏版本更新后，怎么导出新资产（五步）

双击 **`启动资产更新控制台.bat`**（自动起本地服务并开浏览器），面板五步从上往下走：

1. **接模拟器** —— 先开 MuMu 并进游戏，再点「看设备上多了什么」；确认后「⚑ 拉进本地」要签字（旧版本源包一旦被模拟器覆盖就没了，这是唯一副本）。
2. **同步配置表** —— 新皮肤的名字 / 语音档位全靠这步（约 7~12 分钟；发布 `inputs/gamecfg` 要签字）。
3. **重新导出** —— 只重导新增/变更的部分；`deps / meta / audio / cg` 写正式区要签字。
4. **看图对比** —— 改前 | 改后对照表，纯读。
5. **签字换入** —— 换入前整批备份到 `Output/_OLD_bak/`；换入要过索引零回退与部署同 inode 两道闸。

> 新皮肤的**名字和配音不用手工处理**——第 2 步发布表、第 3 步重导 `meta` + `audio` 时自动带上（2026-10-17 起，见 `docs/TROUBLESHOOTING.md` §155/§157）。哪步红了点「看细节」看原因；可删 / 不可删的目录见 `docs/WORKFLOWS.md` WF-15「承重文件白名单」。

## 换电脑 / 别人接手（从 clone 到能跑）

**能重新拉的**
- 代码与文档：`git clone`（GitHub / Gitee 同一份提交）
- 画廊第三方运行时：`py -3 scripts/fetch_gallery_vendor.py`（19 份，含已入库的 Spine 3.8 补丁版）

**拉不到、必须从旧机器拷的**

| 路径 | 怎么办 |
|---|---|
| `files/AssetBundles/` | **当前版本**不用拷：开 MuMu、启动游戏，用控制台第 1 步直接拉（`mumu_sync` 走 `/sdcard/Android/data/...`，无需 root）。只有**旧版本**必须靠此前拷贝——设备上已被覆盖，无法重取。 |
| `inputs/azdata/` | **随仓库提供**，clone 即得；本地误删可 `git checkout -- inputs/azdata` 恢复。仓库里是快照，社区更新后需手动换 |
| `inputs/gamecfg/` | 不用拷：有源包时第 2 步会重建 |
| `tools/` | 第三方工具；只有 `sharecfg_re` 脚本入库 |
| `Output/`（可选） | 可再生（数小时）；赶时间就直接拷 |

**步骤**
1. `git clone`；装 Python 3.11 / 3.13；`py -3 -m pip install -r requirements.txt`（OCR 背景标注另需 `rapidocr-onnxruntime`）
2. 仓库不在默认路径时设 `AL_ASSETS_ROOT`；外部工具可用 `AL_CHROME / AL_ADB / AL_FFMPEG / AL_VGMSTREAM` 指定
3. 拷上表里需要的数据
4. 装 hooks：`cp scripts/git-hooks/* .git/hooks/`（Git Bash）
5. 打开控制台点顶栏 **自检**，缺什么、怎么补会逐条列出（也可单独跑 `check_inputs.py` / `fetch_gallery_vendor.py --check` / `check_paths.py`）
6. 从第 1 步开始

> GitHub / Gitee 上只有代码、文档和 `inputs/azdata/` 快照，**没有游戏源包和导出产物**；clone 后仍需自备 `files/AssetBundles/`（当前版本可用第 1 步从模拟器拉取，历史版本需从旧机器拷）。

**外部工具安装参考**（日常主链路只需 `Chrome/Edge`、`ffmpeg`、`vgmstream-cli`、`adb` 四项；`tools/` 下其余历史逆向工具非必需）
- **Windows**：`winget install Gyan.FFmpeg`；`adb` 可直接复用 MuMu 自带或 `winget install Google.PlatformTools`；`vgmstream-cli` 从 [vgmstream Releases](https://github.com/vgmstream/vgmstream/releases) 下载并加入 `PATH` 或设 `AL_VGMSTREAM`。
- **macOS / Linux**：
  - 安装外部工具：macOS 可用 `brew install ffmpeg vgmstream android-platform-tools`；Debian/Ubuntu 可用 `sudo apt install ffmpeg android-tools-adb chromium`（`vgmstream-cli` 需从 Release 获取或自行编译）。
  - 命令替换：将 `py -3` 换为 `python3`；无 `.bat` 时直接运行 `python3 scripts/pipeline_panel.py` 或 `python3 gallery_src/_gallery_server.py`。
  - 源包获取：第 1 步模拟器同步强依赖 Windows 版 MuMu，非 Windows 环境请用安卓真机 `adb pull` 或从他机拷贝 `files/AssetBundles/`，随后从第 2 步起跑。

## 文档导航（`docs/`）

| 文档 | 内容 |
|---|---|
| [`docs/DEV_LOG.md`](docs/DEV_LOG.md) | 完整操作手册（技术选型、步骤、故障排除） |
| [`docs/WORKFLOWS.md`](docs/WORKFLOWS.md) | 可复用工作流 |
| [`docs/TROUBLESHOOTING.md`](docs/TROUBLESHOOTING.md) | 踩坑记录（问题 → 原因 → 解决） |
| [`docs/tools/`](docs/tools/) | ALPA、AssetStudio 工具使用说明 |
| [`docs/archive/`](docs/archive/) | 历史归档（旧审计报告、旧 Spine 交接、PROJECT_STATUS 历史全文） |

> 新增长尾内容前，先看 [`AGENTS.md`](AGENTS.md) 的「文档写入路由表」确认归属文件，避免往状态文档堆流水。
