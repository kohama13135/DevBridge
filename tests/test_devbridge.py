#!/usr/bin/env python3
"""Unit and E2E tests for standalone DevBridge (stdlib unittest only)."""

from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
DRIVE_API_PATH = ROOT / "scripts" / "drive_api.py"
INSTALLER_PATH = ROOT / "scripts" / "install_to_repo.py"
LOCAL_PATCH_SCRIPT = ROOT / "scripts" / "apply_local_patch.py"


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class _FakeResponse:
    def __init__(self, body: bytes):
        self._body = body

    def read(self) -> bytes:
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class DriveApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.mod = _load_module("drive_api", DRIVE_API_PATH)

    def test_get_access_token(self) -> None:
        env = {"GDRIVE_CLIENT_ID": "cid", "GDRIVE_CLIENT_SECRET": "csec", "GDRIVE_REFRESH_TOKEN": "rtok"}
        with mock.patch.dict(os.environ, env, clear=False):
            with mock.patch("urllib.request.urlopen", return_value=_FakeResponse(b'{"access_token":"tok123"}')):
                self.assertEqual(self.mod.get_access_token(), "tok123")

    def test_upsert_preserves_existing_id_and_creates_new(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "manifest.json"
            p.write_text('{"ok":true}\n', encoding="utf-8", newline="\n")
            with mock.patch(
                "urllib.request.urlopen",
                side_effect=[
                    _FakeResponse(b'{"files":[{"id":"existing-id","name":"manifest.json"}]}'),
                    _FakeResponse(b'{"id":"existing-id","name":"manifest.json"}'),
                ],
            ) as m:
                self.assertEqual(self.mod.upsert_file("tok", "f1", p), "existing-id")
                self.assertEqual(m.call_args_list[1][0][0].method, "PATCH")

            with mock.patch(
                "urllib.request.urlopen",
                side_effect=[
                    _FakeResponse(b'{"files":[]}'),
                    _FakeResponse(b'{"id":"new-id","name":"manifest.json"}'),
                ],
            ) as m:
                self.assertEqual(self.mod.upsert_file("tok", "f1", p), "new-id")
                self.assertEqual(m.call_args_list[1][0][0].method, "POST")

    def test_download_and_move(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "a.patch"
            with mock.patch("urllib.request.urlopen", return_value=_FakeResponse(b"diff --git a/x b/x\n")):
                self.mod.download_file("tok", "fid1", out)
            self.assertEqual(out.read_text(encoding="utf-8"), "diff --git a/x b/x\n")

            with mock.patch(
                "urllib.request.urlopen",
                side_effect=[
                    _FakeResponse(b'{"parents":["processed"]}'),
                    _FakeResponse(b'{"id":"fid1","parents":["failed"]}'),
                ],
            ) as m:
                self.mod.move_file("tok", "fid1", "failed")
                self.assertIn("addParents=failed", m.call_args_list[1][0][0].full_url)


class InstallerAndLocalPatchTests(unittest.TestCase):
    def _git(self, cwd: Path, *args: str) -> str:
        return subprocess.run(["git", *args], cwd=cwd, text=True, capture_output=True, check=True).stdout.strip()

    def _init_repo(self, repo: Path) -> None:
        self._git(repo, "init", "-b", "main")
        self._git(repo, "config", "user.name", "Test User")
        self._git(repo, "config", "user.email", "test@example.com")
        (repo / "hello.txt").write_text("line1\n", encoding="utf-8", newline="\n")
        self._git(repo, "add", "hello.txt")
        self._git(repo, "commit", "-m", "initial")

    def test_install_to_repo(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td) / "sample-repo"
            repo.mkdir()
            self._init_repo(repo)
            subprocess.run([sys.executable, str(INSTALLER_PATH), str(repo)], check=True)
            self.assertTrue((repo / ".github/workflows/sync-drive-snapshot.yml").is_file())
            self.assertTrue((repo / ".github/workflows/apply-drive-patch.yml").is_file())
            self.assertTrue((repo / "tools/drive-bridge/drive_api.py").is_file())

    def test_apply_plain_and_mbox_patches(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td) / "repo"
            repo.mkdir()
            self._init_repo(repo)

            plain = Path(td) / "add-line.patch"
            plain.write_text(
                "diff --git a/hello.txt b/hello.txt\n--- a/hello.txt\n+++ b/hello.txt\n@@ -1 +1,2 @@\n line1\n+line2\n",
                encoding="utf-8",
                newline="\n",
            )
            subprocess.run([sys.executable, str(LOCAL_PATCH_SCRIPT), str(plain), "--repo", str(repo)], check=True)
            self.assertTrue(self._git(repo, "rev-parse", "--abbrev-ref", "HEAD").startswith("drive-patch/"))
            self.assertEqual((repo / "hello.txt").read_text(encoding="utf-8"), "line1\nline2\n")

            self._git(repo, "checkout", "main")
            self._git(repo, "checkout", "-b", "tmp-src")
            (repo / "hello.txt").write_text("line1\nmbox\n", encoding="utf-8", newline="\n")
            self._git(repo, "commit", "-am", "feat: mbox")
            pdir = Path(td) / "p"
            pdir.mkdir()
            self._git(repo, "format-patch", "-1", "-o", str(pdir))
            mbox = next(pdir.glob("*.patch"))
            self._git(repo, "checkout", "main")
            self._git(repo, "branch", "-D", "tmp-src")

            subprocess.run([sys.executable, str(LOCAL_PATCH_SCRIPT), str(mbox), "--repo", str(repo)], check=True)
            self.assertEqual((repo / "hello.txt").read_text(encoding="utf-8"), "line1\nmbox\n")
            self.assertEqual(self._git(repo, "log", "-1", "--format=%s"), "feat: mbox")


if __name__ == "__main__":
    unittest.main()
