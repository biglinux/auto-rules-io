"""auto-rules-io-pstate picks the pstate mode each CPU answers best in."""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = (
    Path(__file__).resolve().parents[1] / "auto-rules-io/usr/bin/auto-rules-io-pstate"
)


def cpuinfo(vendor, family, model, flags):
    return (
        f"processor\t: 0\nvendor_id\t: {vendor}\ncpu family\t: {family}\n"
        f"model\t\t: {model}\nflags\t\t: fpu {flags} sse2\n"
    )


class AutoPstateTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.bin = self.base / "bin"
        self.bin.mkdir()
        self.calls = self.base / "systemctl-calls"
        # The script restarts power-profiles-daemon after a switch: never the
        # host's. The stub records the request instead.
        systemctl = self.bin / "systemctl"
        systemctl.write_text(
            f'#!/bin/sh\necho "$*" >> "{self.calls}"\n', encoding="utf-8"
        )
        logger = self.bin / "logger"
        logger.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        for stub in (systemctl, logger):
            stub.chmod(0o755)

    def tearDown(self):
        self.tmp.cleanup()

    def run_with(self, driver, status, info, cmdline="root=UUID=x quiet"):
        """Runs the script on one CPU; returns the mode it leaves and whether
        it asked for a daemon restart."""
        case = Path(tempfile.mkdtemp(dir=self.base))
        status_file = case / "cpu" / driver / "status"
        status_file.parent.mkdir(parents=True)
        status_file.write_text(f"{status}\n", encoding="utf-8")
        (case / "cpuinfo").write_text(info, encoding="utf-8")
        (case / "cmdline").write_text(f"{cmdline}\n", encoding="utf-8")
        self.calls.unlink(missing_ok=True)
        env = {
            **os.environ,
            "PATH": f"{self.bin}:{os.environ['PATH']}",
            "AUTO_RULES_IO_PROC_CMDLINE": str(case / "cmdline"),
            "AUTO_RULES_IO_PROC_CPUINFO": str(case / "cpuinfo"),
            "AUTO_RULES_IO_SYS_CPU": str(case / "cpu"),
        }
        subprocess.run([str(SCRIPT)], env=env, check=True, timeout=10)
        calls = self.calls.read_text(encoding="utf-8") if self.calls.exists() else ""
        restarted = "try-restart power-profiles-daemon.service" in calls
        return status_file.read_text(encoding="utf-8").strip(), restarted

    def test_mode_by_cpu(self):
        # Expected modes from the measured per-family decision: passive for
        # Intel without HWP and for Ice Lake and Tiger Lake, active otherwise.
        # The daemon is restarted only when the mode changes.
        ice_lake = cpuinfo("GenuineIntel", 6, 126, "hwp")
        kaby_lake = cpuinfo("GenuineIntel", 6, 142, "hwp")
        cases = [
            ("Ice Lake 126", "intel_pstate", "active", ice_lake, "passive"),
            (
                "Ice Lake 125",
                "intel_pstate",
                "active",
                cpuinfo("GenuineIntel", 6, 125, "hwp"),
                "passive",
            ),
            (
                "Tiger Lake 140",
                "intel_pstate",
                "active",
                cpuinfo("GenuineIntel", 6, 140, "hwp"),
                "passive",
            ),
            (
                "Tiger Lake 141",
                "intel_pstate",
                "active",
                cpuinfo("GenuineIntel", 6, 141, "hwp"),
                "passive",
            ),
            (
                "Sandy Bridge without HWP",
                "intel_pstate",
                "active",
                cpuinfo("GenuineIntel", 6, 42, ""),
                "passive",
            ),
            ("Kaby Lake", "intel_pstate", "passive", kaby_lake, "active"),
            (
                "Raptor Lake",
                "intel_pstate",
                "passive",
                cpuinfo("GenuineIntel", 6, 191, "hwp"),
                "active",
            ),
            (
                "Zen 3",
                "amd_pstate",
                "guided",
                cpuinfo("AuthenticAMD", 25, 80, "cppc"),
                "active",
            ),
            (
                "Ice Lake already passive",
                "intel_pstate",
                "passive",
                ice_lake,
                "passive",
            ),
            ("Kaby Lake already active", "intel_pstate", "active", kaby_lake, "active"),
        ]
        for name, driver, before, info, expected in cases:
            with self.subTest(name):
                self.assertEqual(
                    self.run_with(driver, before, info), (expected, before != expected)
                )

    def test_kernel_command_line_wins(self):
        ice_lake = cpuinfo("GenuineIntel", 6, 126, "hwp")
        for cmdline in (
            "quiet intel_pstate=active",
            "amd_pstate=guided quiet",
            "intel_pstate",
            "amd-pstate.shared_mem=1",
        ):
            with self.subTest(cmdline):
                self.assertEqual(
                    self.run_with("intel_pstate", "active", ice_lake, cmdline),
                    ("active", False),
                )

    def test_missing_status_file_ignored(self):
        """A CPU without a pstate driver (a VM, acpi-cpufreq) is left alone."""
        case = Path(tempfile.mkdtemp(dir=self.base))
        (case / "cpu").mkdir()
        (case / "cpuinfo").write_text(
            cpuinfo("GenuineIntel", 6, 126, "hwp"), encoding="utf-8"
        )
        (case / "cmdline").write_text("quiet\n", encoding="utf-8")
        env = {
            **os.environ,
            "PATH": f"{self.bin}:{os.environ['PATH']}",
            "AUTO_RULES_IO_PROC_CMDLINE": str(case / "cmdline"),
            "AUTO_RULES_IO_PROC_CPUINFO": str(case / "cpuinfo"),
            "AUTO_RULES_IO_SYS_CPU": str(case / "cpu"),
        }
        subprocess.run([str(SCRIPT)], env=env, check=True, timeout=10)
        self.assertFalse(self.calls.exists())


if __name__ == "__main__":
    unittest.main()
