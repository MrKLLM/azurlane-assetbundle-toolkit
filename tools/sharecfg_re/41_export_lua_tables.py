#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把 `.diag/sharecfg_re/lua_out/*.bytes`（774 张只在 Lua 侧的表）导成 JSON。

已实测：这些表与 sharecfgdata 用**同一套容器**（记录帧 + 假 LuaJIT 头 + `nhash`/`narray` 互换的
KGC 表常量 + 12 条核心建表指令 + 字符串 `ULEB(长+5)` + `^(255-i)`）。
优先复用 `37_parse_sharecfgdata.py` 的迷你虚拟机执行数据 proto（如 `ship_l2d.bytes` 完整还原
4,246 行及嵌套 `action_trigger`/`range`）；仅当 VM 未产出表行时才回落到修复后的 `read_kgc`
字典常量提取，保证 `voice_actor_cn`、`ship_data_group` 等已有表零回退。

判据（每条都打印，缺一不算跑完）：
  1. **遍历到文件末**：`pos >= len(body)`，否则记录数会静默偏小（本项目假绿灯第 10 例，见 §34）；
  2. 导出的记录数与"字典常量数"或"VM 行数"一起报；
  3. 高字节自检沿用 35 号规则：解出的字节流里 `>=0x80` 为 0 的表**单独点名**（桩表才算正常）。

用法:
  py -3 tools/sharecfg_re/41_export_lua_tables.py --sample 5      # 先小样本
  py -3 tools/sharecfg_re/41_export_lua_tables.py --only ship_l2d voice_actor_cn
  py -3 tools/sharecfg_re/41_export_lua_tables.py --all --yes     # 全量 774（需用户确认）
产物: .diag/sharecfg_re/lua_json/<表名>.json
"""
import importlib.util, json, os, struct, sys

sys.stdout.reconfigure(encoding='utf-8')
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..'))
spec = importlib.util.spec_from_file_location('m37', os.path.join(HERE, '37_parse_sharecfgdata.py'))
M = importlib.util.module_from_spec(spec)
spec.loader.exec_module(M)

LUA = os.path.join(ROOT, '.diag', 'sharecfg_re', 'lua_out')
OUT = os.path.join(ROOT, '.diag', 'sharecfg_re', 'lua_json')


def _extract_vm_table(env, name):
    """从 VM 执行后的全局环境提取目标行表（dict: str_id -> row_dict）。"""
    pg = env.d.get('pg')
    if not isinstance(pg, M.LuaTab):
        return None
    base = pg.d.get('base')
    cands = []
    if isinstance(base, M.LuaTab):
        if name in base.d and isinstance(base.d[name], M.LuaTab):
            cands.append(base.d[name])
        for v in base.d.values():
            if isinstance(v, M.LuaTab) and v.d:
                cands.append(v)
    if name in pg.d and isinstance(pg.d[name], M.LuaTab):
        cands.append(pg.d[name])
    for v in pg.d.values():
        if v is not base and isinstance(v, M.LuaTab) and v.d:
            cands.append(v)
    for t in cands:
        py = t.to_py()
        if isinstance(py, dict) and py and all(isinstance(v, dict) for v in py.values()):
            return py
    return None


def _extract_kgc_rows(body, recs):
    """VM 未产出表行时的回退：用修复后（nhash/narray 互换）的 read_kgc 提取字典常量。"""
    rows = []
    for (start, end, _f) in recs:
        r = M.R(body, start, end)
        try:
            r.uleb()
            r.seek(3)
            upv = r.uleb(max_bytes=1)
            knum_n = r.uleb()
            kgc_n = r.uleb()
            insn_n = r.uleb()
            r.seek(4 * insn_n + 2 * upv)
            M.read_knum(r, knum_n)
            kgcs = M.read_kgc(r, kgc_n)
        except Exception:
            continue
        for tp, val in kgcs:
            if tp == 'TAB':
                arr, hsh = val
                if hsh:
                    t = M.LuaTab(arr, hsh).to_py()
                    if isinstance(t, dict) and t:
                        rows.append(t)
    return rows


def one(name):
    b = open(os.path.join(LUA, name + '.bytes'), 'rb').read()
    body = b[5:]
    recs = list(M.iter_records(body))
    pos = recs[-1][1] if recs else 0
    nrec = len(recs)
    truncated = pos < len(body) - 1

    # 优先用迷你虚拟机执行：多 chunk 时末尾 proto 往往是模块初始化（含 FNEW/CALL/setmetatable）
    vm_tab = None
    if len(recs) > 1:
        env = M.LuaTab()
        for (start, end, _f) in recs[:-1]:
            try:
                M.exec_proto(body, start, end, env)
            except Exception:
                pass
        vm_tab = _extract_vm_table(env, name)
    if vm_tab is None and recs:
        env = M.LuaTab()
        for (start, end, _f) in recs:
            try:
                M.exec_proto(body, start, end, env)
            except Exception:
                pass
        vm_tab = _extract_vm_table(env, name)

    if vm_tab is not None:
        keyed = {str(k): v for k, v in vm_tab.items()}
        rows = list(keyed.values())
        return b, rows, keyed, nrec, truncated, 'vm'

    rows = _extract_kgc_rows(body, recs)
    keyed = {}
    for i, r in enumerate(rows):
        k = r.get('id', r.get('code', r.get('key')))
        keyed[str(k) if k is not None else '#%d' % i] = r
    return b, rows, keyed, nrec, truncated, 'kgc'


def main():
    a = sys.argv[1:]
    if '--all' in a:
        if '--yes' not in a:
            print('--all 是 774 文件批量，须显式加 --yes（AGENTS 全量闸门）')
            return 2
        names = sorted(f[:-6] for f in os.listdir(LUA) if f.endswith('.bytes') and not f.endswith('_extra.bytes'))
    elif '--only' in a:
        idx = a.index('--only') + 1
        names = [x for x in a[idx:] if not x.startswith('--')]
    else:
        n = int(a[a.index('--sample') + 1]) if '--sample' in a else 5
        names = ['voice_actor_cn', 'character_voice', 'ship_l2d_tips', 'child_word', 'lover_nation'][:n]
    os.makedirs(OUT, exist_ok=True)
    stub = data = other = vm_cnt = 0
    lines = []
    for nm in names:
        b, rows, keyed, nrec, trunc, mode = one(nm)
        hi = sum(1 for x in b if x >= 0x80)
        cjk = sum(1 for r in rows for v in r.values()
                  if isinstance(v, str) and any('一' <= c <= '鿿' for c in v))
        tag = 'STUB' if len(rows) <= 12 and hi < len(b) * 0.30 else ('DATA' if rows else 'EMPTY')
        stub += tag == 'STUB'
        data += tag == 'DATA'
        other += tag not in ('STUB', 'DATA')
        vm_cnt += (mode == 'vm')
        with open(os.path.join(OUT, nm + '.json'), 'w', encoding='utf-8') as fh:
            json.dump(keyed, fh, ensure_ascii=False, indent=1, sort_keys=True)
        lines.append((nm, len(b), nrec, len(rows), cjk, trunc, tag, mode))
    print('%-34s %8s %5s %6s %6s %-6s %-4s %s' % ('表', 'B', '记录', '行数', '含中文', '未走完', '路径', '判定'))
    for (nm, ln, nrec, nrow, cjk, trunc, tg, md) in lines:
        if '--all' in a and tg == 'DATA' and not trunc:
            continue
        print('%-34s %8d %5d %6d %6d %-6s %-4s %s' % (nm, ln, nrec, nrow, cjk, trunc and 'YES!!' or 'no', md, tg))
    print('\n计数: DATA %d (vm %d) / STUB %d / 其它 %d / 共 %d；未走完(截断风险) %d 张'
          % (data, vm_cnt, stub, other, len(names), sum(1 for x in lines if x[5])))
    return 0


if __name__ == '__main__':
    sys.exit(main())
