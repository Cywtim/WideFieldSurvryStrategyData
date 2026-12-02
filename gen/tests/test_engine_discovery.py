"""Exercise engine lookup from a relocated telescope archive."""

import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


DATA_ROOT = Path(__file__).resolve().parents[2]
# The distributed archive includes one WFST wrapper; its telescope directory can be renamed.
WRAPPER = next(DATA_ROOT.glob("*/tools/build_plan_map.py"), None)


@unittest.skipIf(WRAPPER is None, "requires the WFST reference-builder wrapper")
class EngineDiscoveryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.site = self.root / "archive" / "renamed data" / "telescope"
        self.script = self.site / "tools" / "build_plan_map.py"
        self.script.parent.mkdir(parents=True)
        shutil.copyfile(WRAPPER, self.script)
        self.external = self.root / "software" / "engine checkout"
        self.adjacent = self.site.parent.parent / "WideFieldSurvryStrategy"

    def engine(self, checkout, code=None):
        package = checkout / "wfst_strategy"
        package.mkdir(parents=True)
        (package / "__init__.py").touch()
        (package / "build_plan_map.py").write_text(code or (
            "from pathlib import Path\n"
            "def build(data, output):\n"
            "    Path(output).write_text(str(Path(__file__).parents[1]) + '\\n' + str(data))\n"
        ))

    def invoke(self, *args):
        env = dict(os.environ, PYTHONPATH=str(self.external))
        # Ignore site-packages to control exactly which candidate packages are importable.
        return subprocess.run([sys.executable, "-S", "-B", str(self.script), *args],
                              cwd=self.root, env=env, capture_output=True, text=True)

    def test_explicit_engine_wins_with_and_without_neighbor(self):
        self.engine(self.external)
        out = self.root / "preview.npz"
        for neighbor in (False, True):
            with self.subTest(neighbor=neighbor):
                if neighbor:
                    self.engine(self.adjacent, "raise RuntimeError('unexpected adjacent engine')\n")
                result = self.invoke("--output", str(out))
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(out.read_text().splitlines(), [str(self.external), str(self.site)])
                out.unlink()

    def test_conventional_neighbor_is_still_a_fallback(self):
        self.engine(self.adjacent)
        (self.site / "reference/sky").mkdir(parents=True)
        result = self.invoke()
        self.assertEqual(result.returncode, 0, result.stderr)
        output = self.site / "reference/sky/plan_map.npz"
        self.assertEqual(output.read_text().splitlines(), [str(self.adjacent), str(self.site)])

    def test_broken_selected_engine_is_reported(self):
        self.engine(self.external, "import missing_test_plot_dependency\n")
        self.engine(self.adjacent)
        result = self.invoke("--output", "preview.npz")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("missing_test_plot_dependency", result.stderr)
        self.assertFalse((self.root / "preview.npz").exists())
