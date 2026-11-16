"""Exercise the Apple Silicon trap that stopped the real simulator."""
from pathlib import Path
import platform
import shutil
import signal
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(sys.platform == "darwin" and platform.machine() == "arm64" and shutil.which("xcrun"),
                     "Requires the affected Apple Silicon toolchain")
class NativeFloatingPointTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory(prefix="sitl-fp-test-")
        cls.addClassCleanup(cls.temporary.cleanup)
        cls.binary = Path(cls.temporary.name) / "throttle-mix"
        subprocess.run(["xcrun", "clang++", "-O3", "-fno-slp-vectorize", "-DSITL_FP_STRICT",
            "-I" + str(ROOT / "vendor/ardupilot/libraries/AP_Common/missing"),
            str(ROOT / "tests/native/throttle_mix.cpp"), "-o", str(cls.binary)], check=True, capture_output=True)

    def execute(self, output, input_value, hover):
        return subprocess.run([str(self.binary), str(output), str(input_value), str(hover)],
                              capture_output=True, text=True)

    def test_unused_zero_divide_cannot_crash_at_hover_boundary(self):
        for output, expected in ((0.5, 1.0), (1.0, 2.0)):
            with self.subTest(output=output):
                result = self.execute(output, 0.5, 0.5)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertAlmostEqual(float(result.stdout), expected, places=6)

    def test_regular_selected_branch_keeps_its_value(self):
        result = self.execute(0.25, 0.125, 0.5)
        self.assertEqual(result.returncode, 0)
        self.assertAlmostEqual(float(result.stdout), 1 / 3, places=6)

    def test_real_selected_zero_divide_still_traps(self):
        result = self.execute(0.5, 0.5, 0)
        self.assertIn(result.returncode, (-signal.SIGILL, -signal.SIGFPE))
