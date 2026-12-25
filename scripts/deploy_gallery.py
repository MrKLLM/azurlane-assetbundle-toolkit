#!/usr/bin/env python3
"""gallery_src/ ↔ Output/gallery_v2/ 部署同步与漂移检查。

gallery_src/ 是画廊前端源码的唯一权威版本（纳入 Git）；
Output/gallery_v2/ 是运行目录（gitignore，含 index.json/index.js/thumbs/vendor 等生成物）。
两边同名文件默认是两个独立副本，本脚本负责让它们一致；--relink 后可变成硬链接（同一份数据）。
"""
"""三种模式：
  （默认）    逐文件比对，正本与运行目录副本不一致时用正本覆盖（修复用）
  --check     只比对不写盘；**要求 FILES 里每个文件都与运行目录同一份数据（硬链）**，断链或内容漂移都非零退出
              （提交前/回归前自查）
  --relink    把运行目录副本换成指向正本的硬链接 —— 同一份磁盘数据挂两个路径名，
              此后改正本即刻生效、不再有"忘部署"这类静默失败。
              换链前要求两边内容逐字节相同；正本有未提交改动（其它会话在写）的文件自动跳过。

⚠️ 改 gallery_src/ 里的正本请**原地编辑**（Edit 这类改法）。整文件写回 / 原子保存
   （写临时文件再改名顶上去）会把硬链断掉，`--check` 会报红，补一次 `--relink` 即可。
"""
import sys, os, shutil, hashlib, subprocess
sys.stdout.reconfigure(encoding='utf-8')

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
SRC = os.path.join(ROOT, 'gallery_src')
DST = os.path.join(ROOT, 'Output', 'gallery_v2')
FILES = ['index.html', 'cg_export.html', 'bgm.html', 'bgm_chart.css', 'bgm_chart_bg.webp',
         'backgrounds.html', 'room3d.html', 'theme.css', 'liquid_glass.js', 'water_bg.js',
         'bgm_liquid.js', 'site_bg_live.js', 'loading.js', 'favorites.js', 'gemini_fx.js',
         'helena_pet.js', '_gallery_server.py', '启动资产浏览器.bat']
MODE = next((a for a in sys.argv[1:] if a.startswith('--')), '')

def md5(p):
    return hashlib.md5(open(p, 'rb').read()).hexdigest()

def same_inode(a, b):
    try:
        x, y = os.stat(a), os.stat(b)
    except OSError:
        return False
    return (x.st_dev, x.st_ino) == (y.st_dev, y.st_ino)

def git_dirty(rel):
    return subprocess.run(['git', 'diff', '--quiet', 'HEAD', '--', rel],
                          cwd=ROOT, capture_output=True).returncode != 0

changed = drift = linked = skipped = unlinked = 0
for f in FILES:
    s, d = os.path.join(SRC, f), os.path.join(DST, f)
    if not os.path.isfile(s):
        print(f'! 源文件缺失 {f}')
        drift += 1
        continue
    twin = same_inode(s, d)
    same = twin or (os.path.isfile(d) and md5(s) == md5(d))

    if MODE == '--check':
        if twin:
            print(f'= {f} 同一份数据（硬链）')
            continue
        # 没链上就是失败——哪怕两边内容还一样。断链的唯一现实成因是编辑器「写临时文件+改名」
        # 的原子保存，它当场不丢数据，只把结构退回"两份独立副本 + 改了忘部署"这个老失效模式；
        # 若此处按内容判定给绿灯，护栏对唯一会真实发生的失效就是瞎的。
        unlinked += 1
        dirty = git_dirty(os.path.join('gallery_src', f))
        if same:
            print(f'! {f} 已断链（内容仍一致）—— 跑 --relink 补链'
                  + ('；但正本有未提交改动，需等写它的人先提交' if dirty else ''))
        else:
            drift += 1
            print(f'! {f} 既断链又漂移（运行目录副本 != 正本）—— 先默认部署刷平，再 --relink'
                  + ('；正本有未提交改动，先弄清是谁的' if dirty else ''))
        continue

    if MODE == '--relink':
        if not os.path.isfile(d):
            print(f'! {f} 运行目录缺件，先跑默认部署')
            drift += 1
        elif twin:
            print(f'= {f} 已是硬链')
        elif git_dirty(os.path.join('gallery_src', f)):
            print(f'~ {f} 正本有未提交改动（疑似其它会话在写），跳过换链')
            skipped += 1
        elif md5(s) != md5(d):
            print(f'! {f} 两边内容不同，拒绝换链（先跑默认部署把正本刷过去）')
            drift += 1
        else:
            os.remove(d)
            os.link(s, d)
            print(f'⇄ {f} 已换成硬链（nlink={os.stat(s).st_nlink}）')
            linked += 1
        continue

    if not same:
        shutil.copy2(s, d)
        print(f'→ 已同步 {f}')
        changed += 1
    else:
        print(f'= {f} 已一致' + ('（硬链）' if twin else ''))

if MODE == '--check':
    n = len(FILES)
    print(f'检查完成：同 inode {n - unlinked}/{n}，内容漂移 {drift} 个'
          + ('' if (unlinked == 0 and drift == 0)
             else ' —— 补链跑 deploy_gallery.py --relink，漂移先用默认模式刷平'))
    sys.exit(1 if (unlinked or drift) else 0)
if MODE == '--relink':
    print(f'换链 {linked} 个，跳过 {skipped} 个，异常 {drift} 个，未处理（已是硬链或内容一致）若干')
    sys.exit(1 if drift else 0)
print(f'完成，同步 {changed} 个文件')
