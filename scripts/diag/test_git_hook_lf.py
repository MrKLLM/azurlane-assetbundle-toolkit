# -*- coding: utf-8 -*-
"""Static regression checks for Windows Git hook line-ending policy."""
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


class HookLfTests(unittest.TestCase):
    def test_gitattributes_forces_lf_for_tracked_hook_sources(self):
        result = subprocess.run(
            ['git', 'check-attr', 'text', 'eol', '--',
             'scripts/git-hooks/pre-commit', 'scripts/git-hooks/commit-msg'],
            cwd=ROOT, capture_output=True, text=True, encoding='utf-8', check=True)
        rows = [line.split(': ') for line in result.stdout.splitlines()]
        self.assertEqual(len(rows), 4)
        by_path = {}
        for path, attr, value in rows:
            by_path.setdefault(path, {})[attr] = value
        self.assertEqual(set(by_path), {'scripts/git-hooks/pre-commit', 'scripts/git-hooks/commit-msg'})
        self.assertTrue(all(attrs == {'text': 'set', 'eol': 'lf'} for attrs in by_path.values()), result.stdout)

    def test_hook_sources_have_unix_lf_bytes(self):
        for name in ('pre-commit', 'commit-msg'):
            raw = (ROOT / 'scripts' / 'git-hooks' / name).read_bytes()
            with self.subTest(name=name):
                self.assertTrue(raw.startswith(b'#!/bin/sh\n'))
                self.assertNotIn(b'\r\n', raw)
                self.assertIn(b'\n', raw)


if __name__ == '__main__':
    unittest.main()
