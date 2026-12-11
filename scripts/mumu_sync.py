"""
增量同步 MuMu 模拟器内碧蓝航线资源到本地。

与 mumu_adb.py 的整目录拉取不同，本工具只拉「本地没有」的文件，
避免每次更新都重传几十 GB。

用法:
  python mumu_sync.py diff                 旧口径只读对比（仅路径+大小，不下载）
  python mumu_sync.py sync                 旧口径 dry-run，不代表完整更新范围
  python mumu_sync.py sync --apply         安全闸：暂时禁止无备份覆盖

旧 diff 的 --list-out 同样暂停：它遗漏同大小内容变化，不能作为正式增量范围。

前置条件：MuMu 模拟器已启动。
"""
import argparse
import json
import os
import re
import subprocess
import sys
import time
from collections import defaultdict
from pathlib import Path
import sys as _p_sys, os as _p_os
_p_sys.path.insert(0, _p_os.path.dirname(_p_os.path.abspath(__file__)))
import paths as P  # 仓库根与外部工具位置：见 scripts/paths.py（AL_ASSETS_ROOT 可覆盖）

# 分离进程 / GBK 控制台下 print('⚠️') 会抛 UnicodeEncodeError 把整条 diff 打断在报告中间
# （§9.3 根因 3 那一类：不是跑挂了，是**报不出**）。
try:
    sys.stdout.reconfigure(encoding='utf-8')
    sys.stderr.reconfigure(encoding='utf-8')
except Exception:
    pass

# 中国版 MuMu 12 装在 Netease\MuMu，旧版 / 国际版装在 Netease\MuMuPlayer。
# 两个都列出来，谁存在就用谁，避免升级后路径失效。
# 路径出口在 paths.py：AL_ADB 优先 → PATH → 两个已知安装位置。
ADB_CANDIDATES = [x for x in [P.MUMU_ADB] + P.MUMU_ADB_CANDIDATES if x]
ADB = P.MUMU_ADB or next((p for p in ADB_CANDIDATES if os.path.exists(p)),
                         ADB_CANDIDATES[0] if ADB_CANDIDATES else "")

MUMU_MANAGER_CANDIDATES = [p.replace("adb.exe", "MuMuManager.exe") for p in ADB_CANDIDATES]
MUMU_MANAGER = P.MUMU_MANAGER or next(
    (p for p in MUMU_MANAGER_CANDIDATES if os.path.exists(p)), None)

# MuMu 12 的 adb 端口是动态分配的：同一个模拟器重启后会变（实测 index 0
# 在 16384 / 16385 之间跳），多开时还按 16384 + index * 32 排布
# （index 1 是 16416），扫小范围会漏掉多开实例。
# 所以优先从 MuMuManager 读真实端口，读不到再兜底扫描。
ADB_PORT_RANGE = range(16384, 16500)
HOST = None
REMOTE_ROOT = "/sdcard/Android/data/com.bilibili.azurlane/files"
LOCAL_ROOT = P.FILES

# 只同步这些顶层子目录；留空表示全部
ONLY_TOP = ["AssetBundles", "hashes", "version"]


def run(args, timeout=300):
    # 多设备并存时必须用 -s 指定目标，否则 adb 报 "more than one device"。
    # devices/connect/disconnect 本身不需要（也不能）带 -s。
    cmd = [ADB]
    if HOST and args and args[0] not in ("devices", "connect", "disconnect"):
        cmd += ["-s", HOST]
    try:
        proc = subprocess.run(
            cmd + args,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
        return proc.returncode, proc.stdout, proc.stderr
    except subprocess.TimeoutExpired:
        return -1, "", f"超时(>{timeout}s)"
    except FileNotFoundError:
        return -2, "", f"找不到 adb: {ADB}"


def human(n):
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if abs(n) < 1024:
            return f"{n:.1f}{unit}" if unit != "B" else f"{int(n)}B"
        n /= 1024
    return f"{n:.1f}PB"


def _candidate_ports():
    """优先从 MuMuManager 读各实例真实的 adb 端口，读不到再退回扫描段。

    MuMu 多开时端口按 16384 + index * 32 排布（index 1 是 16416），
    盲扫一小段会漏掉多开实例，所以先问 MuMuManager 要准确答案。
    """
    if MUMU_MANAGER:
        try:
            proc = subprocess.run(
                [MUMU_MANAGER, "info", "-v", "all"],
                capture_output=True, text=True,
                encoding="utf-8", errors="replace", timeout=30,
            )
            data = json.loads(proc.stdout)
            ports = {int(v["adb_port"])
                     for v in data.values()
                     if isinstance(v, dict) and "adb_port" in v}
            if ports:
                return sorted(ports)
        except Exception:
            pass
    return list(ADB_PORT_RANGE)


def connect():
    """自动探测并连接 MuMu 模拟器，成功后把地址回填到全局 HOST。

    MuMu 12 每次启动分配的 adb 端口都可能变，写死必然踩坑。
    策略：先看有没有现成的已连接设备，没有就按候选端口逐个试。
    """
    global HOST

    # 1. 已经有连上的设备就直接用
    rc, out, _ = run(["devices"], timeout=30)
    if rc == 0:
        for line in out.splitlines():
            parts = line.split("\t")
            if len(parts) >= 2 and parts[1].strip() == "device" \
                    and parts[0].startswith("127.0.0.1:"):
                HOST = parts[0].strip()
                return True

    # 2. 逐个端口试探，取第一个真正可用的
    for port in _candidate_ports():
        host = f"127.0.0.1:{port}"
        rc, out, _ = run(["connect", host], timeout=15)
        if rc != 0 or "connected" not in out.lower():
            continue
        # connect 成功也可能是 unauthorized / offline，再确认一次状态
        rc2, out2, _ = run(["devices"], timeout=15)
        if rc2 == 0 and re.search(
                r"^" + re.escape(host) + r"\s+device\s*$", out2, re.M):
            HOST = host
            return True
        run(["disconnect", host], timeout=10)

    return False


def remote_files(root):
    """获取模拟器内全部文件的 {相对路径: 大小} 字典。

    adb shell stdout 会被 buffer 截断（实测 ~20KB），所以不能一次 ls -lR。
    策略：ls -1 拿顶层 + for 循环 stat 顶层（类型+大小），再对每个子目录单独
    find -exec stat -c "%s %n" {} + 一次拿。
    """
    sizes = {}

    # 1. ls -1 拿顶层名
    rc, out, err = run(["shell", f"ls -1 '{root}' 2>/dev/null"], timeout=60)
    if rc != 0:
        raise RuntimeError(f"ls 顶层失败: {err.strip()}")
    top_names = [n.strip() for n in out.split() if n.strip()]

    # 2. 一次 adb 调用：用 for 循环 stat 顶层（避免 ARG_MAX）
    if top_names:
        rc, out, _ = run(
            ["shell",
             f"cd '{root}' && for f in *; do stat -c '%F|%s' \"$f\"; done 2>/dev/null"],
            timeout=120,
        )
        if rc == 0:
            lines = out.splitlines()
            for name, line in zip(top_names, lines):
                line = line.strip()
                if '|' not in line:
                    continue
                ftype, sz = line.split('|', 1)
                # 目录本身不记录，它下面的文件由第 3 步 find 收集
                if 'directory' in ftype:
                    continue
                if sz.isdigit():
                    sizes[name] = int(sz)

    # 3. 对每个顶层目录递归拿所有文件
    #    adb shell stdout 会被 buffer 截断，所以子项过多时分块拉取
    for name in top_names:
        sub_root = f"{root}/{name}"
        rc, _, _ = run(["shell", f"[ -d '{sub_root}' ] && echo Y"], timeout=10)
        if rc != 0:
            continue
        rc, out, _ = run(["shell", f"ls -1 '{sub_root}' 2>/dev/null"], timeout=30)
        if rc != 0:
            continue
        sub_names = [s.strip() for s in out.split() if s.strip()]
        if not sub_names:
            continue
        # 超过 30 个子项就分块，避免单次输出过大被截断
        blocks = ([sub_names] if len(sub_names) <= 30
                  else [sub_names[i:i + 30] for i in range(0, len(sub_names), 30)])
        for block in blocks:
            for ss in block:
                rc, out, _ = run(
                    ["shell",
                     f"find '{sub_root}/{ss}' -type f -exec stat -c '%s %n' {{}} + 2>/dev/null"],
                    timeout=120,
                )
                if rc != 0:
                    continue
                for line in out.splitlines():
                    line = line.strip()
                    if not line:
                        continue
                    # 输出格式是 "<size> <path>"，必须先切开再比对路径前缀
                    sp = line.split(None, 1)
                    if len(sp) != 2 or not sp[0].isdigit():
                        continue
                    path = sp[1].replace("\\", "/")
                    if not path.startswith(root + "/"):
                        continue
                    sizes[path[len(root) + 1:]] = int(sp[0])

    return sizes


def local_files(root):
    """获取本地全部文件的 {相对路径: 大小} 字典。"""
    sizes = {}
    root_p = Path(root)
    if not root_p.exists():
        return sizes
    for dirpath, _, filenames in os.walk(root):
        dp = Path(dirpath)
        for fn in filenames:
            fp = dp / fn
            try:
                size = fp.stat().st_size
            except OSError:
                continue
            rel = fp.relative_to(root_p).as_posix()
            sizes[rel] = size
    return sizes


ONLY_SUB = []           # --only 归一化后的前缀，如 ['AssetBundles/painting/', ...]


def load_pruned():
    """`ledger/pruned.json` → {相对路径: 删除时的大小}。没有台账就返回空。

    这是"删了源包还能不能识别 diff"的答案：被本工具**有意归档**的包不该再报成"新增"
    （否则清一次 28.9GB，下次 diff 就把它们全列出来、白下一遍）；
    但**设备上大小又变了**的那些不算归档 —— 那是真的新版本，必须重拉。
    """
    p = os.path.join(P.ROOT, 'ledger', 'pruned.json')
    try:
        d = json.load(open(p, encoding='utf-8'))
        return {k: v[0] for k, v in (d.get('pruned') or {}).items()} if d.get('schema') == 1 else {}
    except (OSError, ValueError, IndexError):
        return {}


def split_archived(cands, r_files, pruned):
    """→ (要拉的, 已归档不算新增的)"""
    if not pruned:
        return cands, []
    arch = [x for x in cands if pruned.get(x) == r_files.get(x)]
    keep = [x for x in cands if pruned.get(x) != r_files.get(x)]
    return keep, arch


def wanted(rel, only_top):
    """判断该文件是否在关注范围内。"""
    if not only_top:
        return True
    top = rel.split("/")[0]
    if not any(top.startswith(t) for t in only_top):
        return False
    if ONLY_SUB:
        return any(rel.startswith(p) for p in ONLY_SUB)
    return True


def set_only(spec):
    """`--only painting,cue,AssetBundles/live2d` → 前缀表。空串=不过滤。"""
    global ONLY_SUB
    out = []
    for it in (spec or '').replace(' ', '').split(','):
        if not it:
            continue
        p = it if it.startswith('AssetBundles/') else 'AssetBundles/' + it.strip('/')
        out.append(p if p.endswith('/') else p + '/')
    ONLY_SUB = sorted(set(out))
    if ONLY_SUB:
        print('只处理这些类型: ' + ', '.join(x.split('/')[1] for x in ONLY_SUB))
    return ONLY_SUB


def stat_remote(rel):
    """获取单个模拟器文件大小。"""
    rc, out, _ = run(["shell", f"stat -c %s '{REMOTE_ROOT}/{rel}' 2>/dev/null"], timeout=30)
    if rc == 0 and out.strip().isdigit():
        return int(out.strip())
    return 0


def cmd_diff(args):
    # 旧路径只比大小，既漏同尺寸变更，又会把已清理包当作新增。
    # 在可靠扫描与签字计划接入前，不允许把它发布为下游增量范围。
    if getattr(args, 'list_out', ''):
        print('E_UNSAFE_DETECT: 旧版大小比对不完整，暂不允许生成更新范围；'
              '请等待安全检测接入。未读取设备、未更改清单。')
        return 2
    if not connect():
        print(f"✗ 连不上模拟器（已扫端口 {ADB_PORT_RANGE.start}-{ADB_PORT_RANGE.stop - 1}），"
              f"请先启动 MuMu 再试")
        return 1

    print("读取模拟器文件列表...")
    r_files = remote_files(REMOTE_ROOT)
    print(f"  模拟器: {len(r_files)} 个文件")

    print("扫描本地文件...")
    l_files = local_files(LOCAL_ROOT)
    print(f"  本地  : {len(l_files)} 个文件")

    # 三类差异：新增 / 大小不一致（同名但本地旧）/ 本地独有
    added = sorted(x for x in r_files.keys() - l_files.keys() if wanted(x, ONLY_TOP))
    size_diff = sorted(
        x for x in r_files.keys() & l_files.keys()
        if wanted(x, ONLY_TOP) and r_files[x] != l_files[x]
    )
    missing = sorted(x for x in l_files.keys() - r_files.keys() if wanted(x, ONLY_TOP))
    # 台账里"有意归档"的包不算新增（设备上大小又变了的那些照旧算）
    added, archived = split_archived(added, r_files, load_pruned())
    if archived:
        print(f"\n== 已归档（台账记录，故意不在本地）: {len(archived)} 个，"
              f"合计 {sum(r_files[x] for x in archived)/2**30:.2f} GB —— 不重拉 ==")

    lo = getattr(args, "list_out", "")
    if lo:
        if os.path.dirname(lo):
            os.makedirs(os.path.dirname(lo), exist_ok=True)
        with open(lo, "w", encoding="utf-8", newline="\n") as f:
            f.write("\n".join(added + size_diff) + ("\n" if added or size_diff else ""))
        print(f"差异路径已写出: {lo}（新增 {len(added)} + 变更 {len(size_diff)}）")

    by_top = defaultdict(int)
    for f in added:
        by_top[f.split("/")[0]] += 1
    by_top_diff = defaultdict(int)
    for f in size_diff:
        by_top_diff[f.split("/")[0]] += 1

    print(f"\n== 新增（模拟器有，本地没有）: {len(added)} 个 ==")
    if ONLY_SUB:
        print("  ⚠️ 这是**带类型过滤**的部分比对：没列出的类型本次没看，不代表它们没变。")
    for top, n in sorted(by_top.items(), key=lambda x: -x[1]):
        print(f"  {top:<20} {n}")

    if size_diff:
        print(f"\n== 大小不一致（同名同路径但本地旧版本）: {len(size_diff)} 个 ==")
        for top, n in sorted(by_top_diff.items(), key=lambda x: -x[1]):
            print(f"  {top:<20} {n}")
        # 列出大小差异最大的前 10 个（最值得关注）
        size_diff_with_delta = sorted(
            size_diff, key=lambda x: -abs(r_files[x] - l_files[x])
        )[:10]
        print("\n差异最大的 10 个（建议优先同步）:")
        for f in size_diff_with_delta:
            print(f"  本地 {l_files[f]:>12,} B  →  模拟器 {r_files[f]:>12,} B  "
                  f"  Δ {r_files[f] - l_files[f]:>+,} B  {f}")

    if missing:
        print(f"\n== 本地独有（模拟器已删除）: {len(missing)} 个 ==")
        for f in missing[:10]:
            print(f"  {f}")
        if len(missing) > 10:
            print(f"  ... 还有 {len(missing) - 10} 个")
    else:
        print("\n== 本地独有: 0 个 ==")

    if added or size_diff:
        print('\n[警告] 本报告只按路径和大小比较，会漏掉同大小变化；'
              '旧版 sync --apply 因缺少备份已暂停。')
    return 0


def cmd_sync(args):
    # 旧入口会直接覆盖旧包且没有校验备份；在安全计划绑定并验收前禁止写入。
    # 必须在连接设备和创建目录之前拦截，CLI / 面板均不可绕过。
    if args.apply:
        print('E_UNSAFE_SYNC: 旧版直接覆盖无备份，暂时禁止 sync --apply；'
              '安全同步尚在建设，未连接设备、未修改资产。')
        return 2
    if not connect():
        print(f"✗ 连不上模拟器（已扫端口 {ADB_PORT_RANGE.start}-{ADB_PORT_RANGE.stop - 1}），"
              f"请先启动 MuMu 再试")
        return 1

    r_files = remote_files(REMOTE_ROOT)
    l_files = local_files(LOCAL_ROOT)

    # 同步 = 新增 ∪ 大小不一致
    added = sorted(x for x in r_files.keys() - l_files.keys() if wanted(x, ONLY_TOP))
    size_diff = sorted(
        x for x in r_files.keys() & l_files.keys()
        if wanted(x, ONLY_TOP) and r_files[x] != l_files[x]
    )
    targets = sorted(set(split_archived(added, r_files, load_pruned())[0]) | set(size_diff))


    if not targets:
        print("✓ 本地已是最新（路径+大小全部一致）")
        return 0

    if args.limit > 0:
        targets = targets[: args.limit]

    if not args.apply:
        total = sum(r_files[x] for x in targets)
        print(f"[旧口径 dry-run] {len(targets)} 个文件，总计 {human(total)}；"
              '仅按大小计算且包含部分已清理包，不是安全同步计划。')
        # 按大小降序列出最大的几个
        largest = sorted(targets, key=lambda x: -r_files[x])[:10]
        for f in largest:
            print(f"  {human(r_files[f]):>10}  {f}")
        print("[dry-run] 加 --apply 才会真正下载")
        return 0

    print(f"开始下载 {len(targets)} 个文件 → {LOCAL_ROOT}")
    ok, fail = 0, 0
    t0 = time.time()
    for i, rel in enumerate(targets, 1):
        local_path = Path(LOCAL_ROOT) / rel
        # 本地若误建了同名空目录（旧版同步的 bug），尝试清掉；
        # 沙箱环境下删除可能被安全策略拒绝，失败就跳过，不影响 pull 覆盖文件
        if local_path.is_dir():
            try:
                import shutil
                shutil.rmtree(local_path)
            except Exception:
                pass
        local_path.parent.mkdir(parents=True, exist_ok=True)
        # 不预先删除本地旧文件：adb pull 会直接覆盖，删除反而可能被安全策略拦截
        rc, out, err = run(["pull", "-a", f"{REMOTE_ROOT}/{rel}", str(local_path)], timeout=900)
        if rc == 0:
            ok += 1
        else:
            fail += 1
            print(f"  ✗ {rel}: {err.strip()[:100]}")
        if i % 50 == 0 or i == len(targets):
            elapsed = time.time() - t0
            speed = i / elapsed if elapsed > 0 else 0
            print(f"  进度 {i}/{len(targets)}  成功={ok} 失败={fail}  "
                  f"({speed:.1f} 文件/秒)")

    print(f"\n✓ 完成: 成功 {ok}，失败 {fail}，耗时 {time.time() - t0:.1f}s")
    return 0 if fail == 0 else 1


def main():
    global REMOTE_ROOT, LOCAL_ROOT
    p = argparse.ArgumentParser(description="增量同步模拟器碧蓝航线资源到本地")
    p.add_argument("--remote", default=REMOTE_ROOT, help="模拟器源目录")
    p.add_argument("--local", default=LOCAL_ROOT, help="本地目标目录")
    sub = p.add_subparsers(dest="cmd", required=True)

    dp = sub.add_parser("diff", help="只读对比")
    # 让 diff 把差异**路径**落盘：下游要按"哪些包变了"定重跑范围，而屏幕输出
    # 只给按目录聚合的计数，名字拿不到。
    dp.add_argument("--list-out", default="", dest="list_out",
                    help="暂时禁用：旧大小检测不能生成可靠的增量范围")
    dp.add_argument("--only", default="",
                    help="只比对这些类型（逗号分隔，如 painting,cue,spinepainting；"
                         "不带 = 全部）。**与 --list-out 互斥**：带过滤的比对不能当重跑范围")
    dp.set_defaults(func=cmd_diff)

    sp = sub.add_parser("sync", help="同步新增文件")
    sp.add_argument("--apply", action="store_true", help="暂时禁用：旧入口无备份，不允许覆盖")
    sp.add_argument("--limit", type=int, default=0, help="只处理前 N 个，0=全部")
    sp.add_argument("--only", default="",
                    help="只拉这些类型（逗号分隔，如 painting,cue）；不带 = 全部")
    sp.set_defaults(func=cmd_sync)

    args = p.parse_args()
    REMOTE_ROOT = args.remote
    LOCAL_ROOT = args.local
    if getattr(args, "only", ""):
        set_only(args.only)
    # 带类型过滤的 diff 是**部分**比对，拿它当范围清单会让流水线以为"别处都没变"
    # ⇒ 直接拒绝，而不是加个警告让人忽略（这条判据在 gating 里也有对应断言）。
    if args.func is cmd_diff and getattr(args, "only", "") and getattr(args, "list_out", ""):
        print("✗ --only 与 --list-out 不能同时用：范围清单必须来自一次**完整**比对。")
        print("  要按类型只拉一部分：去掉 --list-out（清单交给 update_pipeline 的 pull 阶段写）；")
        print("  要生成范围清单：去掉 --only 做一次全量比对。")
        sys.exit(2)

    sys.exit(args.func(args) or 0)



if __name__ == "__main__":
    main()
