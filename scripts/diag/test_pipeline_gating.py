# -*- coding: utf-8 -*-
"""签字门与增量范围的**闸门自测**：不跑任何真产物，只验证"未签字/缺范围时到底有没有去写盘"。

为什么单独要有这个：这三条都是"看起来在工作、其实形同虚设"的那类缺陷 ——
`st_audio`/`st_cg` 收了 `approved` 参数却从不检查它，`affected.txt` 从来没人生成
导致"增量"静默等于全量。光看代码和界面都发现不了，只有把**是否调用写产物子进程**
当成可观测状态量出来才算守住。

    py -3 scripts/diag/test_pipeline_gating.py        # 退出码即结论

判据全部落在"产品行动那一刻"（有没有 spawn 那个会覆写 Output/ 的子进程），
不落在文案上 —— 文案会改，行动不会说谎。
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(ROOT, 'scripts'))
sys.stdout.reconfigure(encoding='utf-8', errors='replace')

import update_pipeline as up  # noqa: E402

FAIL = []


def ck(name, cond, got=''):
    print(f'  {"PASS" if cond else "FAIL"}  {name}' + (f'  ← {got}' if got and not cond else ''))
    if not cond:
        FAIL.append(name)


class Rec:
    """替掉 run()：只记录被调用了什么，绝不真跑。`rc_of` 让某条命令返回指定退出码，
    用来测"某个只读判据红了，阶段结论会不会跟着红"——不设这个参数时它恒 0，等于
    所有只读半边都默认通过，那正是上一版漏掉的形状。"""

    def __init__(self, out='', rc_of=None):
        self.calls = []
        self.out = out
        self.rc_of = rc_of or {}

    def __call__(self, argv, **kw):
        line = ' '.join(str(a) for a in argv)
        self.calls.append([str(a) for a in argv])
        for key, rc in self.rc_of.items():
            if key in line:
                return rc, self.out, ''
        return 0, self.out, ''

    def hit(self, *keys):
        return [c for c in self.calls if any(k in ' '.join(c) for k in keys)]


def tmp_work(f):
    """把 WORK 挪到临时目录：这些测试会写范围清单，绝不许碰真的 .diag/pipeline/。"""
    d = tempfile.mkdtemp(prefix='gating_')
    old = up.WORK
    up.WORK = d
    try:
        return f(d)
    finally:
        up.WORK = old
        shutil.rmtree(d, ignore_errors=True)


# ------------------------------------------------------------------ 1 范围映射
def t_stems():
    print('\n[1] 范围清单 → 各阶段 stem 的映射')
    # ⚠️ 用**盘上真实存在**的包名：主皮肤与否最终由磁盘裁判（见 stems_for 的注释），
    # 编出来的名字会被正确地滤掉，那样测试就只是在测自己的假设。
    paths = ['AssetBundles/painting/2b', 'AssetBundles/painting/2b_tex',
             'AssetBundles/painting/a2_n_bj1_tex',          # 部件包：painting/ 下没有 a2_n_bj1 主包
             'AssetBundles/painting/zzz_not_a_skin_tex',    # 根本不存在
             'AssetBundles/painting/mat_ship_x', 'AssetBundles/painting/x_dark_shadow',
             'AssetBundles/spinepainting/2b_2', 'AssetBundles/spinepainting/adaerbote_4_res',
             'AssetBundles/live2d/abeikelongbi_3', 'AssetBundles/ui/icon_a',
             'AssetBundles/cue/bgm-airraidalarm.b', 'AssetBundles/painting/sub/dir/deep']
    p = up.stems_for('painting', paths, main_only=True)
    ck('painting：_tex 归并到主皮肤', p == ['2b'], str(p))
    ck('painting：带编号的部件包（_bj1）不算一张立绘', 'a2_n_bj1' not in p, str(p))
    ck('painting：磁盘上没有主包的名字一律不进来（防渲染报 ✗ 判红停线）',
       'zzz_not_a_skin' not in p, str(p))
    ck('painting：mat_*/_dark_shadow/跨目录都被滤掉',
       all('mat' not in x and 'shadow' not in x and 'deep' not in x for x in p), str(p))
    ck('spine：只吃 spinepainting/ 且 _res 归并',
       up.stems_for('spinepainting', paths) == ['2b_2', 'adaerbote_4'],
       str(up.stems_for('spinepainting', paths)))
    ck('live2d：只吃 live2d/', up.stems_for('live2d', paths) == ['abeikelongbi_3'],
       str(up.stems_for('live2d', paths)))
    ck('cue 的包不会混进立绘清单，ui 的包谁都不混',
       up.stems_for('cue', paths) == ['bgm-airraidalarm.b'] and not up.stems_for('ui', paths))



# ------------------------------------------------------------------ 2 缺清单不许兜底成全量
def t_no_scope():
    print('\n[2] 没有范围清单时：判红停下，绝不按全量兜底')
    def body(d):
        fp_real = up.fingerprint
        up.fingerprint = lambda: 'bundles=1 deps=test'
        try:
            for key, fn in (('paintings', lambda: up.st_paintings(False, set())),
                            ('spine', lambda: up.st_spine(False, set())),
                            ('live2d', lambda: up.st_live2d(False, set())),
                            ('cg', lambda: up.st_cg(False, {'cg'}))):
                r = Rec()
                old, up.run = up.run, r
                try:
                    ok = fn()
                finally:
                    up.run = old
                v = up.RESULTS[key]
                ck(f'{key}: 无清单 → 判红', ok is False and v['ok'] is False, str(v))
                ck(f'{key}: 无清单 → 说了"拒绝按全量兜底"', '拒绝按全量兜底' in v['detail'], v['detail'])
                ck(f'{key}: 无清单 → 一个子进程都没起', r.calls == [], str(r.calls))
            mode, payload = up.scope_state(False)
            ck('scope_state 报 missing 而不是静默 None', mode == 'missing', f'{mode} {payload}')
            ck('affected_stems（面板读的接口）在无清单时返回 None', up.affected_stems(False) is None)
            up.fingerprint = fp_real
        finally:
            up.fingerprint = fp_real
    tmp_work(body)


def t_stale_scope():
    print('\n[3] 清单属于另一批输入：判 stale，同样不许兜底')
    def body(d):
        open(os.path.join(d, 'affected.txt'), 'w', encoding='utf-8').write(
            'AssetBundles/painting/haitian_3\n')
        import json
        json.dump({'fingerprint': 'bundles=1 deps=OTHER', 'at': 'x'},
                  open(os.path.join(d, 'affected.meta'), 'w', encoding='utf-8'))
        mode, payload = up.scope_state(False)
        ck('判成 stale 并给出两边指纹', mode == 'stale' and '≠' in payload, f'{mode} {payload}')
    tmp_work(body)


# ------------------------------------------------------------------ 4 签字门
def t_gates():
    print('\n[4] live 档的签字门：未签字不得起写产物的子进程')
    def body(d):
        # 造一份"当前有效"的范围清单，让 stale/missing 那条路径不干扰本项
        real = up.fingerprint
        real_gallery = up.gallery_reachable
        real_promote = up.promote_staged
        up.fingerprint = lambda: 'bundles=1 deps=test'
        up.gallery_reachable = lambda *a, **k: True   # CG 正向用例不依赖真起 8777
        up.promote_staged = lambda *a, **k: (0, 0, 0, 0, [], '')  # 不碰真 Output
        try:
            up.write_scope(['AssetBundles/cue/bgm-airraidalarm.b',
                            'AssetBundles/spinepainting/2b_2'], 1, 1)
            ck('write_scope 两份文件一起落（上一版只写了 meta）',
               os.path.isfile(os.path.join(d, 'affected.txt'))
               and os.path.isfile(os.path.join(d, 'affected.meta')))

            for key, fn, writers, label in (
                    ('audio', lambda: up.st_audio(set()), ['extract_cv_voice'], '音频解码'),
                    ('cg', lambda: up.st_cg(False, set()), ['run_cg_export'], 'CG 导出')):
                r = Rec()
                old, up.run = up.run, r
                try:
                    ok = fn()
                finally:
                    up.run = old
                v = up.RESULTS[key]
                ck(f'{key}: 未签字 → 没起{label}子进程', not r.hit(*writers), str(r.calls))
                ck(f'{key}: 未签字 → 结论里保留"未签字"给前端识别', '未签字' in v['detail'], v['detail'])
                ck(f'{key}: 未签字 → 判绿（它做完了该做的只读半边）', ok is True, str(v))
                ck(f'{key}: 未签字 → 明说正式区没动', '未动' in v['detail'] or '一张都没重导' in v['detail'],
                   v['detail'])

            # 反向对照：签了字就必须真的去写，否则门是"焊死"的、也不对
            for key, fn, writers in (('audio', lambda: up.st_audio({'audio'}), ['extract_cv_voice']),
                                     ('cg', lambda: up.st_cg(True, {'cg'}), ['run_cg_export'])):
                r = Rec('完成1 跳过0 失败0')
                old, up.run = up.run, r
                try:
                    fn()
                finally:
                    up.run = old
                ck(f'{key}: 签字后 → 确实起了 {writers[0]}', len(r.hit(*writers)) == 1, str(r.calls))
            # cg 的增量范围要按 spinepainting 过滤后传给 --only
            r = Rec('完成1 跳过0 失败0')
            old, up.run = up.run, r
            try:
                up.st_cg(False, {'cg'})
            finally:
                up.run = old
            only = [c for c in r.calls if 'run_cg_export' in ' '.join(c)]
            ck('cg: 增量只导变更的皮肤（--only 收窄）',
               only and '--only' in only[0] and only[0][only[0].index('--only') + 1] == '2b_2',
               str(only))

            # 汇总行 N>0 但与本轮范围对不上 ⇒ 红（旧判据只看 ok>0，2/6 也报绿）
            r = Rec('完成2 跳过0 失败0')
            old, up.run = up.run, r
            try:
                ok = up.st_cg(False, {'cg'})
            finally:
                up.run = old
            ck('cg: 完成数与本轮范围对不上 → 判红',
               ok is False and '多 1 个' in up.RESULTS['cg']['detail'],
               up.RESULTS['cg']['detail'])

            # 8777 不可达：CG 必须当场判红、不许起子进程空等（2026-10-23 实测空转 30 分钟）
            up.gallery_reachable = lambda *a, **k: False
            r = Rec()
            old, up.run = up.run, r
            try:
                ok = up.st_cg(False, {'cg'})
            finally:
                up.run = old
            ck('cg: 8777 不可达 → 判红', ok is False and up.RESULTS['cg']['ok'] is False,
               str(up.RESULTS['cg']))
            ck('cg: 8777 不可达 → 一个子进程都没起', not r.hit('run_cg_export'), str(r.calls))
            ck('cg: 8777 不可达 → 结论直接说先起画廊服务器',
               '8777' in up.RESULTS['cg']['detail'] and '启动资产浏览器' in up.RESULTS['cg']['detail'],
               up.RESULTS['cg']['detail'])
            up.gallery_reachable = lambda *a, **k: True

            # ── 降级台账接进了 audio 档（2026-10-03）：它红了，这一档就不许报绿 ──
            # 只读判据默认全 0 的桩测不出这条：上一版所有"跑了两道审计"的结论都是无条件 True，
            # 而 audio 档真正要拦的恰恰是"游戏改了形状、我们只能猜着填"那种情况。
            r = Rec()
            old, up.run = up.run, r
            try:
                ok = up.st_audio(set())
            finally:
                up.run = old
            ck('audio: 未签字 → 降级台账这道只读判据确实跑了',
               len(r.hit('check_degradation')) == 1, str(r.calls))
            ck('audio: 未签字 → 台账结论进了给前端看的那行', '降级' in up.RESULTS['audio']['detail']
               or 'OK' in up.RESULTS['audio']['detail'], up.RESULTS['audio']['detail'])
            r = Rec(rc_of={'check_degradation': 1})
            old, up.run = up.run, r
            try:
                ok = up.st_audio(set())
            finally:
                up.run = old
            ck('audio: 台账判红 → 未签字分支也判红（不再无条件绿）', ok is False,
               str(up.RESULTS['audio']))
            ck('audio: 台账判红 → 结论里说清"先判断再签字"', '先判断' in up.RESULTS['audio']['detail'],
               up.RESULTS['audio']['detail'])
            r = Rec(rc_of={'check_degradation': 1})
            old, up.run = up.run, r
            try:
                ok = up.st_audio({'audio'})
            finally:
                up.run = old
            ck('audio: 台账判红 → 即使签了字，结论仍是红（签了字也不等于数据形状没变）',
               ok is False and len(r.hit('extract_cv_voice')) == 1, str(up.RESULTS['audio']))

            # ── 「恒 exit 0 只作参考」的辅助脚本，退出码必须被读 ──
            # voice_gap_audit 设计上不返回非 0（它的产出是分类清单，不是判据），
            # 所以 rc≠0 只有一个意思：它自己崩了。2026-10-03 换三元组时把它弄坏（ValueError），
            # 因为没人看这个 rc，audio 档照绿了一整天 ⇒ 这类"参考型"脚本的崩溃必须有色。
            r = Rec(rc_of={'voice_gap_audit': 1})
            old, up.run = up.run, r
            try:
                ok = up.st_audio(set())
            finally:
                up.run = old
            ck('audio: gap_audit 崩了（它恒 0，非 0 即故障）→ 未签字分支也判红', ok is False,
               str(up.RESULTS['audio']))
            ck('audio: 判红时结论点名是 gap_audit 崩，不是含糊的"rc 非 0"',
               'gap_audit 崩' in up.RESULTS['audio']['detail'], up.RESULTS['audio']['detail'])
        finally:
            up.fingerprint = real
            up.gallery_reachable = real_gallery
            up.promote_staged = real_promote
    tmp_work(body)


# ------------------------------------------------------------------ 5 进度透传
def t_stream():
    print('\n[5] run() 必须边跑边吐进度（面板只看得到本进程的 stdout）')
    code = ('import sys,time\n'
            'for i in range(12):\n'
            '    print(f"进度 {i+1}/12 张", flush=True)\n'
            '    time.sleep(0.12)\n'
            'print("最后一行")\n')
    t0 = time.time()
    first = {'t': None}
    real_print = up.log

    def spy(m):
        if first['t'] is None and '进度' in m:
            first['t'] = time.time() - t0
        real_print(m)
    up.log = spy
    old_env = dict(up.ENV)
    up.ENV = dict(old_env, PYTHONIOENCODING='utf-8')
    try:
        rc, so, se = up.run([sys.executable, '-c', code], timeout=60)
    finally:
        up.log = real_print
        up.ENV = old_env
    ck('退出码与全文都还在（判据照旧能数行）', rc == 0 and so.count('进度') == 12, f'rc={rc}')
    ck('收尾行进来了', '最后一行' in so)
    # 关键：**第一条进度行的到达时间早于命令结束** —— 憋到最后吐就等于界面静默
    ck('进度是流式转发而非跑完才吐', first['t'] is not None and first['t'] < 1.0,
       f'首行 {first["t"]:.2f}s')


def t_timeout_tree():
    print('\n[6] 超时走整树 taskkill 并照旧抛 TimeoutExpired（让阶段判红）')
    code = ('import subprocess,sys,time\n'
            'subprocess.Popen([sys.executable,"-c","import time;time.sleep(120)"])\n'
            'time.sleep(120)\n')
    try:
        up.run([sys.executable, '-c', code], timeout=3)
        ck('超时抛异常', False, '没抛')
    except subprocess.TimeoutExpired:
        ck('超时抛 TimeoutExpired（阶段据此判红）', True)
    time.sleep(1.0)
    n = subprocess.run(['taskkill'], capture_output=True)  # 只为拿一次 shell 句柄，不用其结果
    out = subprocess.run(['powershell', '-NoProfile', '-Command',
                          '@((Get-CimInstance Win32_Process | Where-Object '
                          '{ $_.Name -eq "python.exe" -and $_.CommandLine -match "time.sleep\\(120\\)" }).Count)'],
                         capture_output=True, text=True).stdout.strip()
    ck('超时后子进程树没留下睡 120 秒的孤儿', out in ('0', ''), f'残留={out}')


def t_clean_diff():
    print('\n[7] 实时更新换入"空批次"：是合法状态，不许判红、更不许把已有清单冲空')
    def body(d):
        real = up.fingerprint
        up.fingerprint = lambda: 'bundles=1 deps=test'
        try:
            up.write_scope(['AssetBundles/painting/2b'], 1, 0)      # 先放一份有效清单
            before = open(os.path.join(d, 'affected.txt'), encoding='utf-8').read()

            # 实时更新这批一个 AssetBundles 都没换入（只动了顶层文件）
            n = up.scope_from_live_batch([], new=0, changed=0)
            ck('空批次 → 沿用上次清单（write_scope 不让空清单覆盖非空）', n == 1, f'n={n}')
            ck('空批次 → affected.txt 内容一字未改',
               open(os.path.join(d, 'affected.txt'), encoding='utf-8').read() == before)

            os.remove(os.path.join(d, 'affected.txt'))
            os.remove(os.path.join(d, 'affected.meta'))
            n2 = up.scope_from_live_batch([], new=0, changed=0)
            ck('空批次且本来就没清单 → 落一份空清单，导出阶段会判红而不是偷偷全量',
               n2 == 0 and up.scope_state(False, fp='bundles=1 deps=test')[0] == 'ok',
               f'n2={n2}')
        finally:
            up.fingerprint = real
    tmp_work(body)


def t_deps_gate():
    print('\n[8] 依赖表超集闸门：只对本管线消费的丢失判红')
    old = {'painting/2b': {'file': '../AssetBundles/painting/2b'},
           'spinepainting/x': {'file': '../AssetBundles/spinepainting/x'},
           'iconframe/10001_skeletondata': {'file': '../AssetBundles/android/iconframe/10001_skeletondata'},
           'ui/whatever': {'file': '../AssetBundles/ui/whatever'}}
    # 丢 1 条 painting（消费）+ 1 条 ui（不消费）；iconframe 那条留着当阴性对照
    new = {k: v for k, v in old.items() if k not in ('painting/2b', 'ui/whatever')}
    fatal, benign = up.deps_classify(old, new)
    ck('消费目录（painting）丢了 → fatal', fatal == ['painting/2b'], str(fatal))
    ck('不消费的条目丢了 → benign，不判红', benign == ['ui/whatever'], str(benign))
    f0, b0 = up.deps_classify(old, {k: v for k, v in old.items()
                                    if k != 'iconframe/10001_skeletondata'})
    ck('只丢 iconframe 时既不判红也不声张成 fatal（2026-10-01 真跑撞到的那 4 条）',
       not f0 and b0 == ['iconframe/10001_skeletondata'], f'{f0} {b0}')
    f2, b2 = up.deps_classify(old, old)
    ck('一条没丢时两边都空', not f2 and not b2, f'{f2} {b2}')


def t_freshness_key():
    print('\n[9] 范围清单的新鲜度只能看源包数，不许看派生产物')
    def body(d):
        real = up.fingerprint
        up.fingerprint = lambda: 'bundles=92679 deps=OLDHASH'
        up.write_scope(['AssetBundles/painting/2b'], 1, 0)
        # 正常顺序：拉完包 → 换入依赖表（deps 哈希变）→ 跑导出。
        # 拿整条指纹判过期 = 每次正常运行都把刚写好的清单打成废纸（2026-10-01 真事故）。
        up.fingerprint = lambda: 'bundles=92679 deps=NEWHASH'
        mode, payload = up.scope_state(False)
        ck('源包没变、只换了依赖表 ⇒ 清单仍算 ok（不是 stale）', mode == 'ok', f'{mode} {payload}')
        ck('清单内容一条没丢', up.affected_stems(False) == ['2b'], str(up.affected_stems(False)))
        # 源包真的变了才算过期
        up.fingerprint = lambda: 'bundles=99999 deps=NEWHASH'
        mode2, why2 = up.scope_state(False)
        ck('源包数变了才算 stale，并说清两边 bundles=', mode2 == 'stale' and 'bundles=' in why2,
           f'{mode2} {why2}')
        # 过期 + 零变更 ⇒ 绝不允许把非空清单冲掉
        up.fingerprint = lambda: 'bundles=92679 deps=NEWHASH'
        up.write_scope([], 0, 0)
        left = [x.strip() for x in open(os.path.join(d, 'affected.txt'), encoding='utf-8') if x.strip()]
        ck('空结果不得覆盖非空清单（旧内容原样保住）', left == ['AssetBundles/painting/2b'], str(left))
        up.fingerprint = real
    tmp_work(body)


def t_device_down():
    print('\n[10] 流水线不再碰设备：任何阶段都不许调 mumu_sync / 不许写 files/')
    def body(d):
        rec = Rec()

        def trap_run(argv, **kw):
            rec.calls.append([str(a) for a in argv])
            return 1, '✗ 连不上模拟器（已扫端口 16384-16499）', ''
        old = up.run
        up.run = trap_run
        try:
            # 第 1 步现在只剩只读预检；导出阶段在范围不可用时判红停下。
            # 两者都不该去连设备 —— 拉包只走「实时更新」（独立的 mumu_live 通道）。
            up.write_scope(['AssetBundles/painting/2b'], 1, 0)
            ok, stop = up.scope_or_stop('paintings', False, 'painting', main_only=True)
            ck('范围可用时不调任何外部命令', rec.calls == [], str(rec.calls))
            ck('范围可用时给出 stem 清单', stop is None and ok == ['2b'], f'{ok} {stop}')

            os.remove(os.path.join(d, 'affected.txt'))
            os.remove(os.path.join(d, 'affected.meta'))
            _, stop2 = up.scope_or_stop('paintings', False, 'painting', main_only=True)
            d2 = up.RESULTS['paintings']['detail']
            ck('范围不可用 → 判红停下，且全程没连设备', stop2 is False and rec.calls == [],
               f'{stop2} calls={rec.calls}')
            ck('判红文案指向「实时更新」而不是已删除的第 1 步 detect',
               '实时更新' in d2, d2)
        finally:
            up.run = old
    tmp_work(body)


def t_fingerprint_covers_cfg():
    """指纹必须覆盖 `inputs/gamecfg`（§157）。

    少了这一项，`cfg.publish` 把皮肤表刷成新行之后指纹不变 ⇒ 第 3 步七个阶段的
    "同指纹已完成"缓存全部命中 ⇒ 产物按旧表算却全判绿。
    """
    print('\n[11] 输入指纹必须覆盖配置表（发布新表后旧结论作废）')
    cfg = os.path.join(up.ROOT, 'inputs', 'gamecfg')
    if not os.path.isdir(cfg):
        print('  SKIP  没有 inputs/gamecfg，跳过')
        return
    jsons = [f for f in sorted(os.listdir(cfg)) if f.endswith('.json') and f != 'MANIFEST.json']
    ck('配置表目录里有表可算指纹', bool(jsons), f'{len(jsons)} 张')

    real_stamp = up.gamecfg_stamp
    s1 = up.gamecfg_stamp()
    ck('gamecfg_stamp 返回一个非 none 的串', s1 and s1 != 'none', str(s1))
    ck('同一份盘面两次算出来一样（幂等）', s1 == up.gamecfg_stamp(), s1)

    # 模拟"发布了一张新表"：改 mtime/size 之一，指纹必须变。
    try:
        up.gamecfg_stamp = lambda: 'CFG_STAMP_A'
        up.fingerprint = up.fingerprint  # noqa: 保持引用
        fa = up.fingerprint()
        up.gamecfg_stamp = lambda: 'CFG_STAMP_B'
        fb = up.fingerprint()
        ck('配置表一变 ⇒ 整条指纹跟着变', fa != fb, f'{fa} vs {fb}')
        ck('指纹里带 cfg= 这一段', 'cfg=' in fa, fa)
        ck('bundles_of 仍只取源包那一半（不破坏 §71 的范围清单新鲜度）',
            up.bundles_of(fa) == up.bundles_of(fb), up.bundles_of(fa))
    finally:
        up.gamecfg_stamp = real_stamp

    # ⚠️ 这里以前是 `import json` 只写在 t_stale_scope 的 body 里 ⇒ 本函数拿到的是未定义名，
    # 而整段又包在 `except Exception: pass` 里 ⇒ NameError 被吞、这条判据**从来没跑过**。
    # 现在把它变成"每次都真读一遍盘上状态"的显式判据（2026-10-21）。
    path = os.path.join(up.WORK, 'pipeline_state.json')
    st_on = {}
    if os.path.isfile(path):
        try:
            st_on = json.load(open(path, encoding='utf-8'))
            ck('盘上 pipeline_state.json 可被 json 解析（防判据自己 NameError 静默跳过）',
               isinstance(st_on, dict))
        except Exception as e:                       # noqa: BLE001
            ck('盘上 pipeline_state.json 可被 json 解析（防判据自己 NameError 静默跳过）',
               False, f'{type(e).__name__}: {e}')
    else:
        ck('盘上没有 pipeline_state.json（下次运行会从空状态开始）', True, path)
    if isinstance(st_on, dict) and st_on:
        ck('盘上状态带指纹字段（rejudge/面板靠它判新旧）',
           isinstance(st_on.get('fingerprint'), str), str(st_on.get('fingerprint'))[:70])
        fp_on_disk = st_on.get('fingerprint') or ''
        print(f'       （盘上指纹 {fp_on_disk}）')


def t_gamecfg_stamp_excludes_bg():
    """`bg_*` 是 labels / 背景标注侧的产物，不得进入上游 `cfg=` 指纹（§186）。

    真实事故：`labels` 在 `swap-in`/`derive` 之后写 `bg_series_labels.json`，
    旧 `gamecfg_stamp()` 把它算进 `cfg=` ⇒ 日志 4/4、面板 2/4，前两步的结论被
    自己的下游产物反向作废。这里用临时目录锁住两头：bg_* 改动**不**动指纹，
    真正的配置表改动**必须**动指纹。
    """
    print('\n[11b] bg_* 产物不得进入 cfg= 指纹（§186）')
    real_root = up.ROOT
    d = tempfile.mkdtemp(prefix='stamp_')
    cfg = os.path.join(d, 'inputs', 'gamecfg')
    os.makedirs(cfg)

    def write(name, body):
        with open(os.path.join(cfg, name), 'w', encoding='utf-8') as f:
            f.write(body)

    write('ship_skin_template.json', 'a')
    write('bg_series_labels.json', 'b')
    write('MANIFEST.json', 'c')
    try:
        up.ROOT = d
        a = up.gamecfg_stamp()
        write('bg_series_labels.json', 'changed')
        b = up.gamecfg_stamp()
        ck('bg_* 改动不改变 cfg= 指纹', a == b, f'{a} vs {b}')
        write('ship_skin_template.json', 'changed')
        c = up.gamecfg_stamp()
        ck('真正的配置表改动仍会改变 cfg= 指纹', b != c, f'{b} vs {c}')
    finally:
        up.ROOT = real_root
        shutil.rmtree(d, ignore_errors=True)


def t_state_stamp():
    """状态盖章必须用**逐阶段**指纹（§157 的写入端，2026-10-21 抓到）。

    复现：`main()` 给 verdict 盖的是本轮开始时算的整条 `fp`，而读取端
    （`rejudge_state` / 面板 `/api/state`）按 `stage_fp_by_key(k)` 比 ——
      * `cfg.*` 期望的是"不含 cfg="那条 ⇒ 盖整条的每条都被清；
      * 本轮 `cfg.publish` / `deps` / `pull` 改过输入 ⇒ 起点指纹 ≠ 当前 ⇒ 其余也被清。
    实测完整状态（20 条 verdict + 6 条 done）下一次启动**全清**，且旧版 rejudge 要
    walk 46 次指纹（11.25 秒）。
    """
    print('\n[12] 状态盖章口径必须与读取端一致（逐阶段指纹，不许用整条 fp）')
    real = up.fingerprint
    cur = real()
    old = up.base_of(cur) + ' cfg=OLDCFG'         # 本轮开始时的指纹（cfg.publish 还没刷表）
    base = up.fingerprint(include_cfg=False)
    staged = [s for s in up.STAGES if s.tier == 'staged' and not s.check]
    want = lambda s: base if s.produces_cfg else cur      # noqa: E731  修好后的盖章值

    def build(stamp_fn):
        st = {'fingerprint': old, 'done': {}, 'verdict': {}}
        for s in up.STAGES:
            st['verdict'][s.key] = {'ok': True, 'detail': 'x', 'fingerprint': stamp_fn(s), 'scope': 'sc'}
        for s in staged:
            st['done'][s.key] = {'ok': True, 'detail': 'x', 'fingerprint': stamp_fn(s), 'scope': 'sc'}
        return st

    st_old = build(lambda s: old)                  # 旧写法：一律盖整条起点指纹
    _, keep_o, drop_o = up.rejudge_state(st_old, cur)
    ck('旧写法（verdict 盖整条起点指纹）⇒ 下一轮结论全被作废（复现缺陷）',
       len([k for k in st_old['verdict'] if k in set(drop_o)]) == len(st_old['verdict']),
       f'keep={len(keep_o)} drop={len(drop_o)}')
    st_new = build(want)                           # 修好后的写法：逐阶段
    _, keep_n, drop_n = up.rejudge_state(st_new, cur)
    ck('逐阶段盖章 ⇒ 同一批输入下一轮一条不丢',
       not drop_n and len(keep_n) == len(st_new['verdict']) + len(st_new['done']),
       f'keep={len(keep_n)} drop={len(drop_n)}')

    # 指纹调用不得随条目数放大：cur 已给 ⇒ 最多再算一次"不含 cfg="那条
    cnt = {'n': 0}

    def counted(*a, **k):
        cnt['n'] += 1
        return real(*a, **k)
    up.fingerprint = counted
    try:
        up.rejudge_state(st_new, cur)
    finally:
        up.fingerprint = real
    ck('rejudge_state 的指纹调用不随条目数放大（20 条 + 6 done 时 ≤2 次）',
       cnt['n'] <= 2, f'{cnt["n"]} 次')

    src = open(os.path.join(ROOT, 'scripts', 'update_pipeline.py'), encoding='utf-8').read()
    ck('main() 给 verdict/done 盖章用的是逐阶段指纹（源码断言，防回退）',
       'fingerprint=cur_fp' in src and 'fingerprint=fp, scope=sc' not in src,
       '找 fingerprint=cur_fp')


def t_paintings_judge():
    """paintings 的失败数只认每批「完成N，失败M」汇总行。

    旧版数 `l.startswith('✗')`：`compose_paintings_v2` 的"没有可绘制部件"打的是
    `"  ✗ …"`（两个前导空格）⇒ 这种真失败一条都数不到；再叠上临时区上一批残留的 png
    （`n > 0` 恒成立），这一档就假绿了。该脚本恒 exit 0，所以"没读到汇总行"只能按
    这一批全失败处理。
    """
    print('\n[13] paintings：失败数只认「完成N，失败M」汇总行（含缩进 ✗）')
    def body(d):
        real_fp = up.fingerprint
        up.fingerprint = lambda: 'bundles=1 deps=test'
        try:
            up.write_scope(['AssetBundles/painting/2b'], 1, 0)
            tgt = os.path.join(d, 'Paintings_v2')
            os.makedirs(tgt)
            open(os.path.join(tgt, 'old_stale.png'), 'wb').write(b'x')   # 上一批残留
            ck('“  ✗ …”（两个前导空格）确实不被 startswith("✗") 数到（这就是漏数原因）',
               not '  ✗ 2b: 没有可绘制部件'.startswith('✗'))
            r = Rec('  ✗ 2b: 没有可绘制部件\n完成 0，失败 1 -> out')
            old, up.run = up.run, r
            try:
                ok = up.st_paintings(False, set())
            finally:
                up.run = old
            ck('缩进 ✗ + 汇总行失败=1 ⇒ 判红（旧版凭残留 png 判绿）', ok is False,
               str(up.RESULTS['paintings']))
            r = Rec('Traceback (most recent call last): boom')
            old, up.run = up.run, r
            try:
                ok = up.st_paintings(False, set())
            finally:
                up.run = old
            ck('没读到汇总行 ⇒ 判红（不许默认通过）', ok is False, str(up.RESULTS['paintings']))
            r = Rec('✓ 2b: 画出 20 层\n完成 1，失败 0 -> out')
            old, up.run = up.run, r
            try:
                ok = up.st_paintings(False, set())
            finally:
                up.run = old
            ck('正向对照：汇总行 完成1失败0 ⇒ 判绿（判据别焊死）', ok is True,
               str(up.RESULTS['paintings']))
        finally:
            up.fingerprint = real_fp
    tmp_work(body)


def t_spine_judge():
    """spine 批量 rc≠0 即使没打 ✗ 也不许判绿（崩在打 ✗ 之前的那种形状）。"""
    print('\n[14] spine：批量退出码非 0 必须进判据')
    def body(d):
        real_fp = up.fingerprint
        up.fingerprint = lambda: 'bundles=1 deps=test'
        try:
            up.write_scope(['AssetBundles/spinepainting/2b_2'], 1, 0)
            r = Rec(rc_of={'extract_spine_v2': 1})          # rc=1、零输出（崩在打 ✗ 之前）
            old, up.run = up.run, r
            try:
                ok = up.st_spine(False, set())
            finally:
                up.run = old
            # 旧版判据 nparts >= len(names)-1：1 个皮肤时 0 >= 0 恒真 ⇒ 会判绿
            ck('批量 rc=1 且无 ✗ 行 ⇒ 判红（旧版 0 >= len-1 恒真会判绿）', ok is False,
               str(up.RESULTS['spine']))
            r = Rec('✓ 2b_2: 4 文件 | parts.json ✓')
            old, up.run = up.run, r
            try:
                ok = up.st_spine(False, set())
            finally:
                up.run = old
            ck('正向对照：rc=0 且无 ✗ ⇒ 判绿（判据别焊死）', ok is True, str(up.RESULTS['spine']))
        finally:
            up.fingerprint = real_fp
    tmp_work(body)


def t_audio_fatal_rc():
    """`extract_cv_voice` 的致命退出码必须进结论。

    它的 rc=2 只有三种含义：没有 cv 包、缺 vgmstream、抽查的台词磁盘缺文件（都是
    "这一轮没解成"），另外 rc=1 是崩溃。旧版只把 rc 写进文案、不进判据 ⇒ 假绿。
    """
    print('\n[15] audio：cv_voice 致命退出码必须进判据')
    r = Rec(rc_of={'extract_cv_voice': 2})
    old, up.run = up.run, r
    try:
        ok = up.st_audio({'audio'})
    finally:
        up.run = old
    ck('cv_voice rc=2 ⇒ 判红（旧版只看两道审计会判绿）', ok is False,
       str(up.RESULTS['audio']))
    r = Rec()
    old, up.run = up.run, r
    try:
        ok = up.st_audio({'audio'})
    finally:
        up.run = old
    ck('正向对照：cv_voice rc=0 + 审计绿 ⇒ 判绿（判据别焊死）', ok is True,
       str(up.RESULTS['audio']))


def t_derive_words():
    """derive 必须重建台词表（e2e「台词表重生成」判据红暴露的缺口，2026-10-21）。

    此前 `Output/gallery_v2/skin_words.json` 没有任何阶段重建：`cfg.publish` 刷表后
    audio 档更新了 `skin_voice.json`，词表却还是旧的 ⇒ e2e 处理层红、阶段机全绿。
    """
    print('\n[16] derive：台词表必须重建，失败不许继续建索引')
    def body(d):
        open(os.path.join(d, 'changed_paintings.txt'), 'w').write('')
        r = Rec('已写出 Output/gallery_v2/skin_words.json')
        r.rc_of = {'build_skin_words': 1}
        old, up.run = up.run, r
        try:
            ok = up.st_derive({'derive'})
        finally:
            up.run = old
        v = up.RESULTS['derive']
        ck('台词表重建失败 ⇒ derive 判红', ok is False and '台词表' in v['detail'], str(v))
        ck('台词表失败后不再跑 build_gallery_index（索引会用旧词表）',
           not r.hit('build_gallery_index'), str(r.calls))
        r = Rec('已写出 Output/gallery_v2/skin_words.json')
        old, up.run = up.run, r
        try:
            ok = up.st_derive({'derive'})
        finally:
            up.run = old
        ck('台词表重建成功 ⇒ 继续刷新 l2d交互表并建索引跑到部署检查',
           ok is True and r.hit('build_skin_words') and r.hit('52_publish_ship_l2d')
           and r.hit('build_gallery_index') and r.hit('deploy_gallery'), str(up.RESULTS['derive']))
        ck('52_publish_ship_l2d 已登记进 CFG_PUBLISH',
           any('52_publish_ship_l2d.py' in p for p, _ in up.CFG_PUBLISH),
           str([p for p, _ in up.CFG_PUBLISH]))
    tmp_work(body)


def t_promote_staged():
    print('\n[17] Spine/Live2D 临时区 → 正式区：新增/相同/不同三分支')
    def body(d):
        real_work, real_out = up.WORK, up.OUT
        try:
            src = os.path.join(d, 'Spine_v2')
            dst = os.path.join(d, 'out', 'Spine_v2')
            os.makedirs(os.path.join(src, 'newskin'))
            with open(os.path.join(src, 'newskin', 'newskin.skel'), 'wb') as f:
                f.write(b'abc')
            for base in (src, dst):
                os.makedirs(os.path.join(base, 'sameskin'), exist_ok=True)
                with open(os.path.join(base, 'sameskin', 'sameskin.skel'), 'wb') as f:
                    f.write(b'same')
            os.makedirs(os.path.join(src, 'diffskin'))
            with open(os.path.join(src, 'diffskin', 'diffskin.skel'), 'wb') as f:
                f.write(b'new')
            os.makedirs(os.path.join(dst, 'diffskin'))
            with open(os.path.join(dst, 'diffskin', 'diffskin.skel'), 'wb') as f:
                f.write(b'old')
            up.WORK, up.OUT = d, os.path.join(d, 'out')
            copied, replaced, skipped, failed, notes, bak = up.promote_staged(
                'Spine_v2', ['newskin', 'sameskin', 'diffskin'])
            ck('新增目录被复制', copied == 1 and os.path.isfile(
                os.path.join(dst, 'newskin', 'newskin.skel')), f'{copied} {notes}')
            ck('相同目录跳过', skipped == 1, f'skipped={skipped}')
            ck('不同目录先备份再替换', replaced == 1 and os.path.isfile(
                os.path.join(bak, 'diffskin', 'diffskin.skel')), f'replaced={replaced} bak={bak}')
            with open(os.path.join(dst, 'diffskin', 'diffskin.skel'), 'rb') as f:
                ck('替换后正式区内容是新版', f.read() == b'new')
            ck('无失败且换入后指纹复验通过', failed == 0, f'{notes}')
        finally:
            up.WORK, up.OUT = real_work, real_out
    tmp_work(body)


def t_pull_diff_failure_resume():
    """旧拉包路径已删；范围不可用时导出阶段必须判红，不许偷偷按全量兜底。

    ⚠️ `scope_or_stop` 返回 `(todo, stop)`，`stop` 是 `verdict()` 的返回值（bool），
    详情在 `up.RESULTS[key]['detail']` —— 别把 stop 当 dict 用。"""
    print('\n[19] 范围不可用：导出阶段判红停下，不冒充通过、不刷旧路径')
    def body(d):
        old_scope, old_stems = up.scope_state, up.affected_stems
        try:
            up.scope_state = lambda full, fp=None: ('ok', ['AssetBundles/a', 'AssetBundles/b', 'AssetBundles/c'])
            up.affected_stems = lambda full, fp=None: ['skin_a', 'skin_b']
            _, stop = up.scope_or_stop('paintings', False, 'painting', main_only=True)
            ck('范围 ok 时不判红', stop is None, str(stop)[:120])

            up.scope_state = lambda full, fp=None: ('stale', [])
            _, stop2 = up.scope_or_stop('paintings', False, 'painting', main_only=True)
            d2 = up.RESULTS['paintings']['detail']
            ck('清单过期 ⇒ 判红', stop2 is False, str(stop2)[:120])
            ck('红详情指向「实时更新」而不是已删的第 1 步 detect', '实时更新' in d2, d2[:120])
            ck('红详情不整段贴旧清单', "['AssetBundles/a'" not in d2, d2[:80])

            up.scope_state = lambda full, fp=None: ('missing', '没有 affected.txt')
            _, stop3 = up.scope_or_stop('paintings', False, 'painting', main_only=True)
            ck('清单缺失也判红（绝不按全量兜底）', stop3 is False, str(stop3)[:120])
        finally:
            up.scope_state, up.affected_stems = old_scope, old_stems
    tmp_work(body)


def t_panel_newround_clears_round_artifacts():
    """开新一轮归档旧产物后，缺状态文件是正常空状态，文件损坏仍必须报警。"""
    print('\n[18] 面板新一轮：归档 + 空状态 + 损坏仍报错')
    import pipeline_panel as pp
    d = tempfile.mkdtemp(prefix='panel_round_')
    work = os.path.join(d, 'work'); panel = os.path.join(d, 'panel')
    arch = os.path.join(panel, 'archive')
    os.makedirs(work); os.makedirs(panel)
    old = {k: getattr(pp, k) for k in ('ROOT', 'WORK', 'PANEL', 'ARCHIVE', 'STATE', 'RUNS')}
    old_cache = dict(pp._CACHE)
    try:
        pp.ROOT, pp.WORK, pp.PANEL, pp.ARCHIVE = d, work, panel, arch
        pp.STATE = os.path.join(work, 'pipeline_state.json')
        pp.RUNS = os.path.join(panel, 'runs.json')
        with open(pp.STATE, 'w', encoding='utf-8') as f:
            json.dump({'fingerprint': 'bundles=1 deps=x cfg=y', 'done': {}, 'verdict': {}}, f)
        with open(pp.RUNS, 'w', encoding='utf-8') as f:
            json.dump([{'id': '1', 'state': 'done'}], f)
        with open(os.path.join(work, 'new_paintings.txt'), 'w', encoding='utf-8') as f:
            f.write('old_skin\n')
        with open(os.path.join(work, 'sheet_paintings.png'), 'wb') as f:
            f.write(b'png')
        pp._CACHE['news'] = [{'rows': [{'stem': 'old_skin'}]}, 9999999999.0]
        j = pp.new_round()
        ck('新一轮返回 ok', bool(j.get('ok')), str(j))
        ck('new_paintings.txt 已归档不在 WORK', not os.path.isfile(os.path.join(work, 'new_paintings.txt')))
        ck('sheet_paintings.png 已归档不在 WORK', not os.path.isfile(os.path.join(work, 'sheet_paintings.png')))
        ck('归档目录里能找到新增清单与对照表',
           any('new_paintings_' in x for x in os.listdir(arch)) and
           any('sheet_paintings_' in x for x in os.listdir(arch)), str(os.listdir(arch)))
        ck('news 缓存被清空', pp._CACHE.get('news', [None])[0] is None)
        news = pp.newsafe()
        ck('新一轮后「这次新增了什么」为空', not (news or {}).get('rows'), str(news)[:80])
        ck('新一轮后缺状态文件读作空状态', pp.load_state_retry() == {})
        with open(pp.STATE, 'w', encoding='utf-8') as f:
            f.write('{')
        try:
            pp.load_state_retry(tries=1)
            broken = False
        except json.JSONDecodeError:
            broken = True
        ck('状态文件损坏仍抛错，不被空状态掩盖', broken)
    finally:
        for k, v in old.items():
            setattr(pp, k, v)
        pp._CACHE.clear(); pp._CACHE.update(old_cache)
        shutil.rmtree(d, ignore_errors=True)


def t_panel_gauge_progress():
    """进度台：累计阶段进度优先，跨类别单调，旧阶段值不能串台。"""
    print('\n[20] 面板进度台：累计 a/b 解析与阶段隔离')
    import pipeline_panel as pp
    d = tempfile.mkdtemp(prefix='panel_gauge_')
    log = os.path.join(d, 'run.log')
    with open(log, 'w', encoding='utf-8') as f:
        f.write('[00:00:00] == bg —— 背景图重导出 [3/9]\n')
        f.write('[00:00:10]     |     [50/1312] bg_a (成功:50 失败:0) [2.0/s] [累计 50/1922]\n')
        f.write('[00:00:20]     |     [1312/1312] bg_z (成功:1312 失败:0) [2.0/s] [累计 1312/1922]\n')
        f.write('[00:00:30]     |     [50/111] help_a (成功:1362 失败:0) [2.0/s] [累计 1362/1922]\n')
        f.write('[00:00:40]     |     批次进度 9/9 失败累计 0\n')
    try:
        got = pp._unit_progress(log, 'bg')
        ck('累计进度优先于后面的批次进度', got and got[:2] == (1362, 1922), str(got))
        ck('跨类别累计单调，不退回 50/111', got and got[0] == 1362, str(got))
        ck('换阶段后不串用 bg 的累计值', pp._unit_progress(log, 'paintings') is None,
           str(pp._unit_progress(log, 'paintings')))

        old_mem = pp._tree_mem_mb
        old_cache = dict(pp._CACHE)
        pp._tree_mem_mb = lambda pid: (12.0, 1)
        pp._CACHE['means'] = [{}, time.time() + 1000]
        pp._CACHE['units'] = [{}, time.time() + 1000]
        try:
            run = {'started': time.strftime('%Y-%m-%d %H:%M:%S'), 'argv': [],
                   'pid': 0, 'log': log}
            g = pp.gauge_safe(run, [{'key': 'bg', 'title': '背景图重导出'}])
            ck('gauge_safe 下发累计 unit_done/unit_total',
               g.get('unit_done') == 1362 and g.get('unit_total') == 1922, str(g)[:160])
            src = open(os.path.join(ROOT, 'scripts', 'export_assets.py'), encoding='utf-8').read()
            ck('导出器真的输出累计 processed/total（不是只有解析器单方面假设）',
               '[累计 {processed}/{total}]' in src, '找 [累计 {processed}/{total}]')
        finally:
            pp._tree_mem_mb = old_mem
            pp._CACHE.clear(); pp._CACHE.update(old_cache)
    finally:
        shutil.rmtree(d, ignore_errors=True)


def t_review_and_swapin_block_stale_paintings():
    """review 与 swap-in 必须双重拦截临时区陈年残留，防倒车覆盖正式区。"""
    print('\n[21] review/swap-in：增量范围过滤 + 禁旧暂存覆盖新正式区')
    def body(d):
        real_out, real_ab, real_run, real_scope = up.OUT, up.AB, up.run, up.scope_state
        real_main = up.is_main_painting
        out_dir = os.path.join(d, 'out')
        ab_dir = os.path.join(d, 'ab')
        p_new = os.path.join(d, 'Paintings_v2')
        p_live = os.path.join(out_dir, 'Paintings_v2')
        os.makedirs(p_new, exist_ok=True)
        os.makedirs(p_live, exist_ok=True)
        os.makedirs(os.path.join(ab_dir, 'painting'), exist_ok=True)
        os.makedirs(os.path.join(out_dir, 'gallery_v2'), exist_ok=True)
        for name in ('new_skin', 'stale_old_n', 'fixed_n', 'fresh_edit'):
            open(os.path.join(ab_dir, 'painting', name), 'wb').write(b'b')
        now = time.time()
        def _put(path, data, mtime):
            open(path, 'wb').write(data)
            os.utime(path, (mtime, mtime))

        # 1) 新增：只在临时区有
        _put(os.path.join(p_new, 'new_skin.png'), b'new-art', now)
        # 2) 非本轮陈年残留：与正式区不同且不在本轮 scope
        _put(os.path.join(p_new, 'stale_old_n.png'), b'old-faceless', now - 7200)
        _put(os.path.join(p_live, 'stale_old_n.png'), b'fixed-face', now - 60)
        # 3) 即使 --full，临时区比正式区更旧也必须拦
        _put(os.path.join(p_new, 'fixed_n.png'), b'older-stale', now - 3600)
        _put(os.path.join(p_live, 'fixed_n.png'), b'newer-fixed', now)
        # 4) 正向对照：临时区比正式区更新且内容不同 => 允许进清单
        _put(os.path.join(p_new, 'fresh_edit.png'), b'fresh-new', now + 10)
        _put(os.path.join(p_live, 'fresh_edit.png'), b'old-live', now - 10)

        calls = []
        def _fake_run(argv, **kw):
            calls.append(list(argv))
            return 0, '', ''

        up.OUT, up.AB, up.run = out_dir, ab_dir, _fake_run
        up.is_main_painting = lambda s: True
        try:
            # A. 增量范围过滤：scope 只含 new_skin
            up.scope_state = lambda full, fp=None: ('ok', ['AssetBundles/painting/new_skin'])
            ok_inc = up.st_review(False)
            lst = [l.strip() for l in open(os.path.join(d, 'changed_paintings.txt'), encoding='utf-8') if l.strip()]
            det_inc = up.RESULTS['review']['detail']
            ck('增量 review 只收录本轮 scope 内的 new_skin', lst == ['new_skin'], f'lst={lst}')
            ck('增量 review 说明忽略非本轮残留数', ok_inc and '已忽略临时区非本轮残留 3 张' in det_inc, det_inc)

            # B. --full 模式下 mtime 护栏仍拦下 fixed_n / stale_old_n，但放行正向对照 fresh_edit
            ok_full = up.st_review(True)
            lst_f = [l.strip() for l in open(os.path.join(d, 'changed_paintings.txt'), encoding='utf-8') if l.strip()]
            det_full = up.RESULTS['review']['detail']
            ck('--full 拦截比正式区更旧的残留，同时放行更新的 fresh_edit',
               ok_full and lst_f == ['fresh_edit', 'new_skin'] and '拦截 2 张比正式区更旧' in det_full,
               f'lst={lst_f} det={det_full}')

            # C. swap-in 纵深防御：手工塞入 fixed_n 也必须拒绝且不调用 painting_swap_in.py
            calls.clear()
            open(os.path.join(d, 'changed_paintings.txt'), 'w', encoding='utf-8').write('fixed_n\n')
            open(os.path.join(d, 'hardlinks.txt'), 'w', encoding='utf-8').write('')
            ok_sw = up.st_swapin({'swap-in'})
            det_sw = up.RESULTS['swap-in']['detail']
            ck('swap-in 拒绝换入比正式区更旧的临时区立绘且不调用子脚本',
               ok_sw is False and '拒绝换入' in det_sw and not calls,
               f'ok={ok_sw} det={det_sw} calls={calls}')
        finally:
            up.OUT, up.AB, up.run, up.scope_state = real_out, real_ab, real_run, real_scope
            up.is_main_painting = real_main
    tmp_work(body)


def main():
    t_stems()
    t_no_scope()
    t_stale_scope()
    t_gates()
    t_stream()
    t_timeout_tree()
    t_clean_diff()
    t_deps_gate()
    t_freshness_key()
    t_device_down()
    t_fingerprint_covers_cfg()
    t_gamecfg_stamp_excludes_bg()
    t_state_stamp()
    t_paintings_judge()
    t_spine_judge()
    t_audio_fatal_rc()
    t_derive_words()
    t_promote_staged()
    t_pull_diff_failure_resume()
    t_panel_newround_clears_round_artifacts()
    t_panel_gauge_progress()
    t_review_and_swapin_block_stale_paintings()
    print('\n' + ('[FAIL] ' + '；'.join(FAIL) if FAIL else '[PASS] 签字门与增量范围闸门全绿'))
    return 1 if FAIL else 0


if __name__ == '__main__':
    # 历史阶段机回归使用模拟范围；产品默认总闸由独立反向测试验证。
    up.SAFE_UPDATE_SCOPE_READY = True
    sys.exit(main())
