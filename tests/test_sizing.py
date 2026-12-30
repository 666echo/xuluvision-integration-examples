import json
from pathlib import Path
import shutil
import subprocess
import sys
import unittest

from sizing import TIERS, size_site

ROOT = Path(__file__).resolve().parents[1]


class TestSizing(unittest.TestCase):
    def test_sizing_and_push_boundaries(self):
        for inputs, expected in [
            ((1, 0), (1, 4)), ((4, 4), (1, 4)), ((5, 0), (1, 8)),
            ((16, 4), (1, 16)), ((16, 12), (1, 16)), ((16, 13), (2, 8)),
            ((16, 16), (2, 8)), ((24, 12), (1, 24)), ((24, 13), (2, 16)),
            ((25, 1), (2, 16)), ((72, 0), (3, 24)), ((9999, 9999), (834, 16)),
        ]:
            with self.subTest(inputs=inputs):
                p = size_site(*inputs)
                self.assertEqual((p.count, p.tier.channels), expected)
        self.assertEqual(size_site(72).server_channels, 128)
        self.assertEqual(size_site(512).server_channels, 512)
        self.assertIsNone(size_site(513).server_channels)

    def test_invalid(self):
        for args in [(0,), (10000,), (3.1,), (True,), (8, 9), (1, -1), (4, False), (4, None)]:
            with self.subTest(args=args), self.assertRaises(ValueError):
                size_site(*args)

    def test_minimal_feasible_fleet(self):
        for n in range(1, 81):
            for m in range(n + 1):
                p = size_site(n, m)
                self.assertLessEqual(p.per_box, p.tier.channels)
                self.assertLessEqual(p.per_push, min(p.tier.push_channels, p.per_box))
                self.assertGreaterEqual(p.count * p.per_box, n)
                self.assertGreaterEqual(p.count * p.per_push, m)
                for tier in TIERS:
                    k = p.count if tier.channels < p.tier.channels else p.count - 1
                    self.assertTrue(k * tier.channels < n or k * tier.push_channels < m)

    def test_cli_json(self):
        output = subprocess.check_output(
            [sys.executable, str(ROOT / "sizing.py"), "16", "16", "--json"]
        )
        plan = json.loads(output)
        self.assertEqual(plan["count"], 2)
        self.assertEqual(plan["tier"]["channels"], 8)

    @unittest.skipUnless(shutil.which("node"), "Node.js is optional for HTML parity testing")
    def test_html_parity(self):
        html = (ROOT / "sizing.html").read_text(encoding="utf-8")
        core = html.split('<script id="sizing-core">')[1].split('</script>')[0]
        script = core + """
        const results = JSON.parse(process.argv[1]).map(([a, p]) => {
          const r = sizeSite(a, p)
          if (r.error) return null
          return [r.best.count, r.best.tier.channels, r.perBox, r.perPush, r.server]
        })
        console.log(JSON.stringify(results))
        """
        cases = [(n, m) for n in [1, 4, 8, 9, 16, 24, 25, 65, 257, 513, 9999]
                 for m in [0, 4, 8, 12, 13, n, n + 1]] + [(0, 0), (16, -1), (16, 1.5), (10000, 0)]
        output = subprocess.check_output(
            ["node", "-e", script, json.dumps(cases)], encoding="utf-8"
        )
        results = json.loads(output)
        self.assertEqual(len(results), len(cases))
        for inputs, result in zip(cases, results):
            with self.subTest(inputs=inputs):
                try:
                    plan = size_site(*inputs)
                except ValueError:
                    self.assertIsNone(result)
                else:
                    self.assertEqual(result, [
                        plan.count, plan.tier.channels, plan.per_box, plan.per_push, plan.server_channels
                    ])
