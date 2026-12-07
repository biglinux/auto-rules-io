"""The pstate parameters older ISOs wrote are removed once, from their lines only."""

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = (
    Path(__file__).resolve().parents[1]
    / "auto-rules-io/usr/share/libalpm/scripts/auto-rules-io-iso-pstate-parameters"
)
MARKER = "var/lib/auto-rules-io/iso-pstate-parameters-removed"

# Kernel command lines as the ISOs wrote them (BigLinux iso-profiles 2023,
# BigCommunity minimal profile 2025), and what is left after the cleanup.
BIGLINUX_2023 = (
    "nvidia-drm.modeset=1 nouveau.modeset=0 i915.modeset=1 nowatchdog rw nosoftlockup audit=0 nomce "
    "skew_tick=1 intremap=off intel_pstate=active amd_pstate=passive cpuidle.governor=teo clearcpuid=514 quiet"
)
BIGLINUX_2023_CLEAN = (
    "nvidia-drm.modeset=1 nouveau.modeset=0 i915.modeset=1 nowatchdog rw nosoftlockup audit=0 nomce "
    "skew_tick=1 intremap=off clearcpuid=514 quiet"
)
COMMUNITY_2025 = (
    "loglevel=4 rw nosoftlockup audit=0 nomce skew_tick=1 intremap=off intel_pstate=active "
    "amd_pstate=passive cpuidle.governor=teo split_lock_detect=off loglevel=3"
)
COMMUNITY_2025_CLEAN = "loglevel=4 rw nosoftlockup audit=0 nomce skew_tick=1 intremap=off split_lock_detect=off loglevel=3"


class RemoveIsoPstateParametersTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.root = self.base / "root"
        self.bin = self.base / "bin"
        self.calls = self.base / "update-grub-calls"
        (self.root / "etc/default").mkdir(parents=True)
        self.bin.mkdir()
        update_grub = self.bin / "update-grub"
        update_grub.write_text(
            f'#!/bin/sh\necho run >> "{self.calls}"\n', encoding="utf-8"
        )
        update_grub.chmod(0o755)
        self.fake_virt("exit 1")
        self.grub = self.root / "etc/default/grub"

    def fake_virt(self, body):
        virt = self.bin / "systemd-detect-virt"
        virt.write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
        virt.chmod(0o755)

    def tearDown(self):
        self.tmp.cleanup()

    def write_grub(self, cmdline):
        self.grub.write_text(
            f'GRUB_DEFAULT=saved\nGRUB_CMDLINE_LINUX_DEFAULT="{cmdline}"\nGRUB_CMDLINE_LINUX=""\n',
            encoding="utf-8",
        )

    def cmdline(self):
        for line in self.grub.read_text(encoding="utf-8").splitlines():
            if line.startswith("GRUB_CMDLINE_LINUX_DEFAULT="):
                return line.split("=", 1)[1].strip('"')
        return None

    def run_script(self, path=None):
        env = {
            **os.environ,
            "ROOT_DIR": str(self.root),
            "PATH": path or f"{self.bin}:{os.environ['PATH']}",
        }
        subprocess.run(
            [shutil.which("bash"), str(SCRIPT)],
            env=env,
            check=True,
            capture_output=True,
            timeout=10,
        )

    def update_grub_runs(self):
        return (
            len(self.calls.read_text(encoding="utf-8").splitlines())
            if self.calls.exists()
            else 0
        )

    def test_iso_lines_cleaned(self):
        for cmdline, expected in (
            (BIGLINUX_2023, BIGLINUX_2023_CLEAN),
            (COMMUNITY_2025, COMMUNITY_2025_CLEAN),
        ):
            with self.subTest(cmdline):
                (self.root / MARKER).unlink(missing_ok=True)
                (self.root / "etc/default/grub.before-pstate-cleanup").unlink(
                    missing_ok=True
                )
                self.calls.unlink(missing_ok=True)
                self.write_grub(cmdline)
                self.run_script()
                self.assertEqual(self.cmdline(), expected)
                before = self.root / "etc/default/grub.before-pstate-cleanup"
                self.assertIn(cmdline, before.read_text(encoding="utf-8"))
                self.assertEqual(self.update_grub_runs(), 1)

    def test_cleanup_runs_once(self):
        self.write_grub(BIGLINUX_2023)
        self.run_script()
        # The administrator puts a mode back afterwards: later upgrades keep it.
        self.write_grub(BIGLINUX_2023)
        self.run_script()
        self.assertEqual(self.cmdline(), BIGLINUX_2023)
        self.assertEqual(self.update_grub_runs(), 1)

    def test_manual_parameters_kept(self):
        manual = "quiet splash intel_pstate=active amd_pstate=active"
        self.write_grub(manual)
        self.run_script()
        self.assertEqual(self.cmdline(), manual)
        self.assertEqual(self.update_grub_runs(), 0)
        self.assertTrue((self.root / MARKER).exists())

    def test_admin_mode_kept(self):
        """A mode the ISOs never wrote stays on an ISO line."""
        self.write_grub(
            BIGLINUX_2023.replace("intel_pstate=active", "intel_pstate=disable")
        )
        self.run_script()
        self.assertEqual(
            self.cmdline(),
            BIGLINUX_2023_CLEAN.replace(
                "intremap=off", "intremap=off intel_pstate=disable"
            ),
        )

    def test_failed_update_grub_retried(self):
        """A failed update-grub leaves the marker unwritten and runs again next time."""
        self.write_grub(BIGLINUX_2023)
        update_grub = self.bin / "update-grub"
        update_grub.write_text(
            f'#!/bin/sh\necho run >> "{self.calls}"\nexit 1\n', encoding="utf-8"
        )
        self.run_script()
        self.assertEqual(self.cmdline(), BIGLINUX_2023_CLEAN)
        self.assertFalse((self.root / MARKER).exists())

        update_grub.write_text(
            f'#!/bin/sh\necho run >> "{self.calls}"\n', encoding="utf-8"
        )
        self.run_script()
        self.assertEqual(self.update_grub_runs(), 2)
        self.assertTrue((self.root / MARKER).exists())

    def test_admin_options_kept(self):
        """An option list and a mode at the end of the line are told apart."""
        self.write_grub(
            "nosoftlockup audit=0 nomce skew_tick=1 intremap=off intel_pstate=passive,no_hwp quiet amd_pstate=passive"
        )
        self.run_script()
        self.assertEqual(
            self.cmdline(),
            "nosoftlockup audit=0 nomce skew_tick=1 intremap=off intel_pstate=passive,no_hwp quiet",
        )

    def test_retry_keeps_backup(self):
        """A retry after a failed update-grub regenerates without editing again."""
        self.write_grub(BIGLINUX_2023)
        update_grub = self.bin / "update-grub"
        update_grub.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
        self.run_script()
        backup = self.grub.with_name("grub.before-pstate-cleanup")
        original = backup.read_text(encoding="utf-8")

        self.write_grub(BIGLINUX_2023_CLEAN + " intel_pstate=passive")
        update_grub.write_text(
            f'#!/bin/sh\necho run >> "{self.calls}"\n', encoding="utf-8"
        )
        self.run_script()
        self.assertEqual(self.cmdline(), BIGLINUX_2023_CLEAN + " intel_pstate=passive")
        self.assertEqual(backup.read_text(encoding="utf-8"), original)
        self.assertEqual(self.update_grub_runs(), 1)
        self.assertTrue((self.root / MARKER).exists())

    def test_parameter_positions(self):
        """The ISO parameters are found anywhere on the ISO line."""
        self.write_grub(
            "intel_pstate=active quiet amd_pstate=passive nosoftlockup audit=0 nomce "
            "skew_tick=1 intremap=off\tcpuidle.governor=teo"
        )
        self.run_script()
        self.assertEqual(
            self.cmdline(), "quiet nosoftlockup audit=0 nomce skew_tick=1 intremap=off"
        )

    def test_missing_update_grub_retried(self):
        """Without update-grub the marker stays unwritten until it can run."""
        self.write_grub(BIGLINUX_2023)
        tools = self.base / "tools"
        tools.mkdir()
        for tool in ("cp", "grep", "mkdir", "mv", "rm", "sed"):
            (tools / tool).symlink_to(shutil.which(tool))
        (self.bin / "update-grub").rename(tools / "update-grub-later")
        self.run_script(path=f"{self.bin}:{tools}")
        self.assertEqual(self.cmdline(), BIGLINUX_2023_CLEAN)
        self.assertFalse((self.root / MARKER).exists())

        (tools / "update-grub-later").rename(self.bin / "update-grub")
        self.run_script()
        self.assertEqual(self.update_grub_runs(), 1)
        self.assertTrue((self.root / MARKER).exists())

    def test_stopped_before_edit(self):
        """A backup alone does not count as an edit: the edit runs."""
        self.write_grub(BIGLINUX_2023)
        backup = self.grub.with_name("grub.before-pstate-cleanup")
        shutil.copy2(self.grub, backup)
        self.run_script()
        self.assertEqual(self.cmdline(), BIGLINUX_2023_CLEAN)
        self.assertIn(BIGLINUX_2023, backup.read_text(encoding="utf-8"))
        self.assertEqual(self.update_grub_runs(), 1)
        self.assertTrue((self.root / MARKER).exists())

    def test_stopped_then_admin_edit(self):
        """A file changed after a run stopped before its edit is still edited."""
        self.write_grub(BIGLINUX_2023)
        backup = self.grub.with_name("grub.before-pstate-cleanup")
        shutil.copy2(self.grub, backup)
        self.write_grub(BIGLINUX_2023 + " splash")
        self.run_script()
        self.assertEqual(self.cmdline(), BIGLINUX_2023_CLEAN + " splash")
        self.assertIn(BIGLINUX_2023 + '"', backup.read_text(encoding="utf-8"))
        self.assertEqual(self.update_grub_runs(), 1)
        self.assertTrue((self.root / MARKER).exists())

    def test_admin_line_kept(self):
        self.grub.write_text(
            f'GRUB_CMDLINE_LINUX_DEFAULT="{BIGLINUX_2023}"\n'
            'GRUB_CMDLINE_LINUX_DEFAULT="$GRUB_CMDLINE_LINUX_DEFAULT amd_pstate=guided"\n',
            encoding="utf-8",
        )
        self.run_script()
        lines = self.grub.read_text(encoding="utf-8").splitlines()
        self.assertEqual(
            lines[0], f'GRUB_CMDLINE_LINUX_DEFAULT="{BIGLINUX_2023_CLEAN}"'
        )
        self.assertEqual(
            lines[1],
            'GRUB_CMDLINE_LINUX_DEFAULT="$GRUB_CMDLINE_LINUX_DEFAULT amd_pstate=guided"',
        )

    def test_image_build_skipped(self):
        """An ISO chroot leaves no marker, so installed systems still clean up."""
        self.fake_virt("exit 0")
        self.write_grub(BIGLINUX_2023)
        self.run_script()
        self.assertEqual(self.cmdline(), BIGLINUX_2023)
        self.assertFalse((self.root / MARKER).exists())

    def test_earlier_marker_counts(self):
        """A testing build of a compatibility package already cleaned up."""
        earlier = (
            self.root
            / "var/lib/comm-improve-compatibility/iso-pstate-parameters-removed"
        )
        earlier.parent.mkdir(parents=True)
        earlier.touch()
        self.write_grub(BIGLINUX_2023)
        self.run_script()
        self.assertEqual(self.cmdline(), BIGLINUX_2023)
        self.assertEqual(self.update_grub_runs(), 0)

    def test_stopped_after_edit(self):
        """An edit whose record was not written still gets its update-grub."""
        self.grub.with_name("grub.before-pstate-cleanup").write_text(
            f'GRUB_CMDLINE_LINUX_DEFAULT="{BIGLINUX_2023}"\n', encoding="utf-8"
        )
        self.write_grub(BIGLINUX_2023_CLEAN)
        self.run_script()
        self.assertEqual(self.update_grub_runs(), 1)
        self.assertTrue((self.root / MARKER).exists())

    def test_leftover_backup_without_grub(self):
        """A backup left from an earlier run does not hold the cleanup open."""
        self.grub.with_name("grub.before-pstate-cleanup").write_text(
            "old\n", encoding="utf-8"
        )
        self.run_script()
        self.assertTrue((self.root / MARKER).exists())
        self.assertEqual(self.update_grub_runs(), 0)

    def test_missing_grub_file_ignored(self):
        self.grub.parent.rmdir()
        self.run_script()
        self.assertTrue((self.root / MARKER).exists())
        self.assertEqual(self.update_grub_runs(), 0)


if __name__ == "__main__":
    unittest.main()
