"""zephyr-katex-pane 不依赖第三方库的单测（纯文本、生命周期，node:test），接进 CI；本机没有 node 就跳过。"""

import shutil
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import common  # noqa: E402

TEST_FILES = sorted((common.SKILLS_DIR / "general" / "zephyr-katex-pane" / "scripts").glob("*.test.js"))


@unittest.skipUnless(shutil.which("node"), "本机没有 node")
class KatexPaneTextTest(unittest.TestCase):
    def test_node_unit_tests_pass(self):
        self.assertTrue(TEST_FILES, "没找到 *.test.js")
        r = subprocess.run(["node", "--test", *map(str, TEST_FILES)], capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stdout[-3000:] + r.stderr[-3000:])


if __name__ == "__main__":
    unittest.main()
