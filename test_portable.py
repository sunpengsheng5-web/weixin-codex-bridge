"""Portable entry checks without creating real windows, shortcuts or mutexes."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

import frozen_entry
import resident


class PortableTests(unittest.TestCase):
    def test_one_version_for_handshake_desktop_and_installer(self):
        from app_version import VERSION
        import build_portable as build
        import codex_session
        import desktop
        rev="5"*40
        self.assertEqual({VERSION,build.VERSION,desktop.VERSION,codex_session.VERSION,frozen_entry.VERSION},{VERSION})
        info=build.resource({"commit":rev})
        self.assertIn(VERSION,info)
        self.assertIn(rev,info)
        installer=build.pin_installer((build.ROOT/"install.ps1").read_text("utf-8-sig"),
            dict(tag="v"+VERSION,commit=rev,bytes=123456,sha256="1"*64,treeSha256="2"*64))
        for entry in ["v"+VERSION,rev,"123456","1"*64,"2"*64]:
            self.assertIn(entry,installer)
        self.assertIn("v"+VERSION,(build.ROOT/"docs/release-checks.md").read_text("utf-8"))

    def test_bundled_guide_is_pinned_to_the_build_without_a_stale_zip_digest(self):
        import build_portable as build
        rev="4"*40
        guide=build.portable_guide({"commit":rev,"repository":"https://example.org/project"})
        self.assertIn("https://example.org/project/releases/tag/"+build.TAG,guide)
        self.assertIn("/commit/"+rev,guide)
        self.assertIn("## 手机操作",guide)
        self.assertNotIn("blob/main",guide)
        self.assertNotRegex(guide,r"[0-9a-fA-F]{64}")

    def test_self_test_cannot_launch(self):
        with tempfile.TemporaryDirectory() as temp:
            report = Path(temp) / "report.json"
            with patch.object(sys, "argv", ["test", "--self-test", str(report)]), \
                    patch.object(resident, "launch") as launch, \
                    patch.object(frozen_entry, "_check", side_effect=ValueError("offline")):
                self.assertEqual(frozen_entry.main(), 1)
                self.assertFalse(json.loads(report.read_text("utf-8"))["ok"])
                launch.assert_not_called()

    def test_worker_command_and_dispatch(self):
        fake = Mock()
        with patch.object(resident, "FROZEN", True), patch.dict(sys.modules, weixin=fake), \
                patch.object(resident, "launch") as launch:
            self.assertEqual(resident.worker_command(), [sys.executable, "--worker"])
            with patch.object(sys, "argv", resident.worker_command()):
                self.assertEqual(frozen_entry.main(), 0)
                fake.main.assert_called_once()
                launch.assert_not_called()
            with patch.object(sys, "argv", [sys.executable, "--unexpected"]):
                self.assertEqual(frozen_entry.main(), 2)
                launch.assert_not_called()

    def test_portable_shortcut_opt_in(self):
        with tempfile.TemporaryDirectory() as temp:
            shortcut, target = Path(temp) / "app.lnk", Path(temp) / "startup.lnk"
            def create(*args, **kw):
                self.assertEqual(kw["env"]["WQ_APP"], sys.executable)
                self.assertEqual(kw["env"]["WQ_LINK"], str(shortcut))
                shortcut.write_bytes(b"portable")
            with patch.object(resident, "FROZEN", True), patch.object(resident, "LINK", shortcut), \
                    patch.object(resident, "startup_link", return_value=target), \
                    patch.object(resident.subprocess, "run", side_effect=create) as run:
                self.assertFalse(resident.autostart_enabled())
                run.assert_not_called()
                self.assertTrue(resident.toggle_autostart())
                self.assertFalse(resident.toggle_autostart())
                self.assertFalse(target.exists())
                target.write_bytes(b"other")
                with self.assertRaises(FileExistsError):
                    resident.toggle_autostart()
                self.assertEqual(target.read_bytes(), b"other")
