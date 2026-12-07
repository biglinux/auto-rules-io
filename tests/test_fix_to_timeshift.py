"""big-btrfs-fix-to-timeshift changes the default subvolume only for a boot that names it."""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = (
    Path(__file__).resolve().parents[1]
    / "auto-rules-io/usr/bin/big-btrfs-fix-to-timeshift"
)

# btrfs subvolume list: @ is ID 256 under the top level (ID 5).
SUBVOLUMES = "ID 256 gen 10 top level 5 path @\nID 257 gen 10 top level 5 path @home\n"


class FixToTimeshiftTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.bin = base / "bin"
        self.bin.mkdir()
        self.cmdline = base / "cmdline"
        self.calls = base / "set-default"
        self.stub("findmnt", "echo btrfs")
        self.stub(
            "btrfs",
            f'case "$2" in list) printf "{SUBVOLUMES}" ;; get-default) echo "ID 256 gen 10 top level 5 path @" ;; '
            f'set-default) echo "$3" >> "{self.calls}" ;; esac',
        )

    def tearDown(self):
        self.tmp.cleanup()

    def stub(self, name, body):
        path = self.bin / name
        path.write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
        path.chmod(0o755)

    def run_with(self, cmdline):
        self.cmdline.write_text(cmdline + "\n", encoding="utf-8")
        env = {
            **os.environ,
            "PATH": f"{self.bin}:{os.environ['PATH']}",
            "AUTO_RULES_IO_PROC_CMDLINE": str(self.cmdline),
        }
        subprocess.run(["bash", str(SCRIPT)], env=env, check=True, timeout=10)
        return (
            self.calls.read_text(encoding="utf-8").split()
            if self.calls.exists()
            else []
        )

    def test_named_root_subvolume(self):
        """Ordinary command lines: the default moves to the top level only when the last rootflags names subvol."""
        cases = {
            "BOOT_IMAGE=/@/boot/vmlinuz rw rootflags=subvol=@ quiet": ["5"],
            "rootflags=compress=zstd,subvol=@ quiet": ["5"],
            "rootflags=subvol=@ rootflags=compress=zstd": [],
            "quiet splash": [],
            "quiet -- rootflags=subvol=@": [],
        }
        for cmdline, expected in cases.items():
            with self.subTest(cmdline=cmdline):
                self.calls.unlink(missing_ok=True)
                self.assertEqual(self.run_with(cmdline), expected)


if __name__ == "__main__":
    unittest.main()
