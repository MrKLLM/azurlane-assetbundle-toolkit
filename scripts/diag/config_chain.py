# -*- coding: utf-8 -*-
"""Run the gamecfg source chain (decrypt -> lua tables -> sharecfg parse -> publish).

This is a controlled local rebuild helper after source packages were updated by
`live_bulk_replace.py`; it calls the existing update_pipeline stage functions so the
same freshness and format judges apply. Publish is opt-in via --publish; the caller
must back up inputs/gamecfg first.
"""
import argparse
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding='utf-8', errors='replace')
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'scripts'))
import update_pipeline as up


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--publish', action='store_true')
    args = ap.parse_args()
    stages = [
        ('cfg.decrypt', lambda: up.st_cfg_decrypt(False, set())),
        ('cfg.lua', lambda: up.st_cfg_lua(False, set())),
        ('cfg.disk', lambda: up.st_cfg_disk(False, set())),
    ]
    if args.publish:
        stages.append(('cfg.publish', lambda: up.st_cfg_publish({'cfg.publish'})))
    ok = True
    for key, fn in stages:
        print(f'=== {key} ===', flush=True)
        try:
            good = bool(fn())
        except Exception as exc:
            import traceback
            traceback.print_exc()
            print(f'{key} 异常：{type(exc).__name__}: {exc}', flush=True)
            good = False
        print(f'=== {key} => {"OK" if good else "FAIL"} ===', flush=True)
        ok = ok and good
        if not good:
            print('CONFIG_CHAIN_FAIL ' + key, flush=True)
            return 1
    print('CONFIG_CHAIN_OK ' + ' '.join(k for k, _ in stages), flush=True)
    return 0


if __name__ == '__main__':
    sys.exit(main())
