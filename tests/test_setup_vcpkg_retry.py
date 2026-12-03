"""setup-vcpkg's retry around vcpkg's bootstrap (#192).

Run: python3 -m unittest discover tests

Runs the action's retry.sh around a stub command that fails a given number of
times, with `sleep` replaced by a stub that records each wait, and checks how
action.yml wires it into both bootstrap steps.
"""
import os
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
ACTION_DIR = ROOT / ".github" / "actions" / "setup-vcpkg"
SCRIPT = ACTION_DIR / "retry.sh"

# Fails with $FAIL_STATUS until it has been called more than $FAIL_TIMES times,
# and records each call's arguments, one line per call.
STUB_COMMAND = r'''#!/usr/bin/env bash
n=$(( $(wc -l < "$CALLS" 2>/dev/null || echo 0) + 1 ))
printf '%s\n' "$*" >> "$CALLS"
(( n > FAIL_TIMES )) && exit 0
exit "$FAIL_STATUS"
'''

STUB_SLEEP = r'''#!/usr/bin/env bash
printf '%s\n' "$1" >> "$SLEEPS"
'''


def executable(path, text):
    path.write_text(text)
    path.chmod(path.stat().st_mode | stat.S_IXUSR)


class RetryTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        bin_dir = self.tmp / "bin"
        bin_dir.mkdir()
        executable(bin_dir / "sleep", STUB_SLEEP)
        self.command = self.tmp / "bootstrap-vcpkg.sh"
        executable(self.command, STUB_COMMAND)
        self.calls = self.tmp / "calls"
        self.sleeps = self.tmp / "sleeps"
        self.env = {
            "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            "CALLS": str(self.calls),
            "SLEEPS": str(self.sleeps),
            "FAIL_STATUS": "22",
        }

    def tearDown(self):
        self._tmp.cleanup()

    def run_retry(self, fail_times, *args, delays=None):
        env = dict(self.env, FAIL_TIMES=str(fail_times))
        if delays is not None:
            env["RETRY_DELAYS"] = delays
        return subprocess.run(["bash", str(SCRIPT), str(self.command), *args],
                              env=env, capture_output=True, text=True)

    def lines(self, path):
        return path.read_text().splitlines() if path.exists() else []

    def test_success_on_the_first_attempt_runs_once_and_waits_for_nothing(self):
        result = self.run_retry(0, "-disableMetrics")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertEqual(self.lines(self.calls), ["-disableMetrics"])
        self.assertEqual(self.lines(self.sleeps), [])
        self.assertNotIn("::warning::", result.stdout)

    def test_a_failed_attempt_is_retried_until_one_succeeds(self):
        result = self.run_retry(2, "-disableMetrics")
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertEqual(len(self.lines(self.calls)), 3)
        self.assertEqual(result.stdout.count("::warning::"), 2, result.stdout)
        self.assertIn("exit status 22), attempt 1 of 4; retrying in 5s", result.stdout)
        self.assertNotIn("::error::", result.stdout)

    def test_default_is_four_attempts_waiting_5_15_and_45_seconds(self):
        result = self.run_retry(99)
        self.assertEqual(len(self.lines(self.calls)), 4)
        self.assertEqual(self.lines(self.sleeps), ["5", "15", "45"])

    def test_every_attempt_failing_exits_with_the_last_status(self):
        result = self.run_retry(99, delays="0 0")
        self.assertEqual(result.returncode, 22)
        self.assertEqual(len(self.lines(self.calls)), 3)
        self.assertIn("failed on all 3 attempts (last exit status 22)", result.stdout)

    def test_arguments_reach_the_command_unchanged_on_every_attempt(self):
        self.run_retry(1, "-disableMetrics", "a b", delays="0")
        self.assertEqual(self.lines(self.calls), ["-disableMetrics a b"] * 2)


class ActionWiringTest(unittest.TestCase):
    def setUp(self):
        action = yaml.safe_load((ACTION_DIR / "action.yml").read_text())
        self.steps = {s.get("name"): s for s in action["runs"]["steps"]}

    def test_linux_bootstrap_runs_through_retry_sh(self):
        run = self.steps["Bootstrap vcpkg (Linux/macOS)"]["run"]
        self.assertIn('bash "${{ github.action_path }}/retry.sh"', run)
        self.assertIn("/vcpkg/bootstrap-vcpkg.sh\" -disableMetrics", run)

    def test_windows_bootstrap_retries_with_the_same_waits(self):
        run = self.steps["Bootstrap vcpkg (Windows)"]["run"]
        self.assertIn("$delays = @(5, 15, 45)", run)
        self.assertIn("bootstrap-vcpkg.bat", run)
        self.assertIn("exit $status", run)


if __name__ == "__main__":
    unittest.main()
