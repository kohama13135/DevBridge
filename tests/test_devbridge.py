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
ONBOARD_SCRIPT = ROOT / "scripts" / "onboard_repo.py"
DOCTOR_SCRIPT = ROOT / "scripts" / "doctor.py"
REFRESH_SCRIPT = ROOT / "scripts" / "refresh_token.py"
CLI_SCRIPT = ROOT / "scripts" / "devbridge.py"
ENV_PACK_SCRIPT = ROOT / "scripts" / "export_env_pack.py"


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
        with (
            mock.patch.dict(os.environ, env, clear=False),
            mock.patch("urllib.request.urlopen", return_value=_FakeResponse(b'{"access_token":"tok123"}')),
        ):
            self.assertEqual(self.mod.get_access_token(), "tok123")

    def test_upsert_preserves_existing_id_and_creates_new(self) -> None:
        fid = "folder123456"
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "manifest.json"
            p.write_text('{"ok":true}\n', encoding="utf-8", newline="\n")
            with mock.patch(
                "urllib.request.urlopen",
                side_effect=[
                    _FakeResponse(b'{"files":[{"id":"existing-id-123","name":"manifest.json"}]}'),
                    _FakeResponse(b'{"id":"existing-id-123","name":"manifest.json"}'),
                ],
            ) as m:
                self.assertEqual(self.mod.upsert_file("tok", fid, p), "existing-id-123")
                self.assertEqual(m.call_args_list[1][0][0].method, "PATCH")

            with mock.patch(
                "urllib.request.urlopen",
                side_effect=[
                    _FakeResponse(b'{"files":[]}'),
                    _FakeResponse(b'{"id":"new-id-123456","name":"manifest.json"}'),
                ],
            ) as m:
                self.assertEqual(self.mod.upsert_file("tok", fid, p), "new-id-123456")
                self.assertEqual(m.call_args_list[1][0][0].method, "POST")

    def test_upsert_batch_and_invalid_id(self) -> None:
        fid = "folder123456"
        with self.assertRaises(ValueError):
            self.mod.find_file_in_folder("tok", "bad/id", "x")
        with tempfile.TemporaryDirectory() as td:
            p1, p2 = Path(td) / "a.txt", Path(td) / "b.txt"
            p1.write_text("a\n", encoding="utf-8")
            p2.write_text("b\n", encoding="utf-8")
            with mock.patch(
                "urllib.request.urlopen",
                side_effect=[
                    _FakeResponse(b'{"files":[{"id":"existing-a123","name":"a.txt"}]}'),
                    _FakeResponse(b'{"id":"existing-a123","name":"a.txt"}'),
                    _FakeResponse(b'{"id":"created-b1234","name":"b.txt"}'),
                ],
            ):
                ids = self.mod.upsert_batch("tok", fid, [(p1, None), (p2, None)])
                self.assertEqual(set(ids), {"existing-a123", "created-b1234"})

    def test_download_and_move(self) -> None:
        file_id, failed_id = "fileid123456", "failed123456"
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "a.patch"
            with mock.patch("urllib.request.urlopen", return_value=_FakeResponse(b"diff --git a/x b/x\n")):
                self.mod.download_file("tok", file_id, out)
            self.assertEqual(out.read_text(encoding="utf-8"), "diff --git a/x b/x\n")

            with mock.patch(
                "urllib.request.urlopen",
                side_effect=[
                    _FakeResponse(b'{"parents":["processed123"]}'),
                    _FakeResponse(b'{"id":"fileid123456","parents":["failed123456"]}'),
                ],
            ) as m:
                self.mod.move_file("tok", file_id, failed_id)
                self.assertIn(f"addParents={failed_id}", m.call_args_list[1][0][0].full_url)

    def test_req_retries_transient_http_429(self) -> None:
        import urllib.error
        from email.message import Message

        hdrs = Message()
        hdrs["Retry-After"] = "0"
        err = urllib.error.HTTPError("https://example.com", 429, "Too Many Requests", hdrs, None)
        with mock.patch("urllib.request.urlopen", side_effect=[err, _FakeResponse(b"ok")]) as m, mock.patch("time.sleep"):
            self.assertEqual(self.mod._req("https://example.com"), b"ok")
            self.assertEqual(m.call_count, 2)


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

    def test_install_check_and_uninstall(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td) / "sample-repo"
            repo.mkdir()
            self._init_repo(repo)
            subprocess.run([sys.executable, str(INSTALLER_PATH), str(repo)], check=True)
            self.assertTrue((repo / ".github/workflows/sync-drive-snapshot.yml").is_file())
            self.assertTrue((repo / ".github/workflows/apply-drive-patch.yml").is_file())
            self.assertTrue((repo / "tools/drive-bridge/drive_api.py").is_file())
            self.assertTrue((repo / "tools/drive-bridge/devbridge.json").is_file())

            chk_ok = subprocess.run([sys.executable, str(INSTALLER_PATH), str(repo), "--check"], capture_output=True, text=True, check=False)
            self.assertEqual(chk_ok.returncode, 0, chk_ok.stdout)

            (repo / "tools/drive-bridge/drive_api.py").write_text("# modified\n", encoding="utf-8")
            chk_drift = subprocess.run([sys.executable, str(INSTALLER_PATH), str(repo), "--check"], capture_output=True, text=True, check=False)
            self.assertEqual(chk_drift.returncode, 2)
            self.assertIn("outdated", chk_drift.stdout)

            subprocess.run([sys.executable, str(INSTALLER_PATH), str(repo), "--uninstall"], check=True)
            self.assertFalse((repo / ".github/workflows/sync-drive-snapshot.yml").exists())
            self.assertFalse((repo / "tools/drive-bridge").exists())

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


class OnboardRepoTests(unittest.TestCase):
    def setUp(self) -> None:
        self.mod = _load_module("onboard_repo", ONBOARD_SCRIPT)

    def test_build_repo_map_merges_existing(self) -> None:
        merged = self.mod.build_repo_map('{"DevBridge":"u/DevBridge"}', "AppA", "u/AppA")
        self.assertEqual(merged, {"DevBridge": "u/DevBridge", "AppA": "u/AppA"})

    def test_ensure_repo_folders_reuses_and_creates(self) -> None:
        ls_root = "ID  Name  Type  Size\n--  ----  ----  ----\nrepo123  AppA  folder  -\n"
        ls_sub = "ID  Name  Type  Size\n--  ----  ----  ----\nsnap1  snapshot  folder  -\n"
        side_effects = [
            ls_root,
            ls_sub,
            "Created folder: outbox (ID: out1)\n",
            "Created folder: processed (ID: proc1)\n",
            "Created folder: failed (ID: fail1)\n",
        ]
        with mock.patch.object(self.mod, "_run_cmd", side_effect=side_effects) as m:
            ids = self.mod.ensure_repo_folders("root1", "AppA")
        self.assertEqual(m.call_count, 5)
        self.assertEqual(ids, {"repo": "repo123", "snapshot": "snap1", "outbox": "out1", "processed": "proc1", "failed": "fail1"})


class DoctorTests(unittest.TestCase):
    def setUp(self) -> None:
        self.mod = _load_module("doctor", DOCTOR_SCRIPT)

    def test_check_github_secrets_detects_missing(self) -> None:
        fake = subprocess.CompletedProcess([], 0, stdout='[{"name":"GDRIVE_CLIENT_ID"}]', stderr="")
        with mock.patch.object(self.mod, "_run", return_value=fake):
            _, ok, detail = self.mod.check_github_secrets("u/repo")
        self.assertFalse(ok)
        self.assertIn("GDRIVE_REFRESH_TOKEN", detail)

    def test_check_github_secrets_all_present(self) -> None:
        payload = "[" + ",".join(f'{{"name":"{s}"}}' for s in self.mod.REQUIRED_SECRETS) + "]"
        fake = subprocess.CompletedProcess([], 0, stdout=payload, stderr="")
        with mock.patch.object(self.mod, "_run", return_value=fake):
            _, ok, detail = self.mod.check_github_secrets("u/repo")
        self.assertTrue(ok)
        self.assertIn("all 5", detail)

    def test_parse_github_repo_urls(self) -> None:
        self.assertEqual(self.mod.parse_github_repo("https://github.com/owner/repo.git"), "owner/repo")
        self.assertEqual(self.mod.parse_github_repo("git@github.com:owner/repo.git"), "owner/repo")
        self.assertIsNone(self.mod.parse_github_repo("https://gitlab.com/owner/repo.git"))


class RefreshTokenTests(unittest.TestCase):
    def setUp(self) -> None:
        self.mod = _load_module("refresh_token", REFRESH_SCRIPT)

    def test_build_auth_url_and_exchange(self) -> None:
        url = self.mod.build_auth_url("cid1", "http://127.0.0.1:8765/callback", state="st123")
        self.assertIn("client_id=cid1", url)
        self.assertIn("state=st123", url)
        self.assertIn("access_type=offline", url)
        self.assertIn("prompt=consent", url)

        with mock.patch("urllib.request.urlopen", return_value=_FakeResponse(b'{"refresh_token":"rt_new"}')):
            data = self.mod.exchange_code("cid1", "csec1", "code1", "http://127.0.0.1:8765/callback")
        self.assertEqual(data["refresh_token"], "rt_new")


class UnifiedCliTests(unittest.TestCase):
    def setUp(self) -> None:
        self.mod = _load_module("devbridge", CLI_SCRIPT)

    def test_build_command_routes_subcommands(self) -> None:
        cmd = self.mod.build_command("check", ["."])
        self.assertTrue(cmd[1].endswith("install_to_repo.py"))
        self.assertEqual(cmd[2:], ["--check", "."])
        self.assertTrue(self.mod.build_command("env-pack", [])[1].endswith("export_env_pack.py"))
        with self.assertRaises(ValueError):
            self.mod.build_command("unknown", [])


class EnvPackTests(unittest.TestCase):
    def setUp(self) -> None:
        self.mod = _load_module("export_env_pack", ENV_PACK_SCRIPT)

    def test_sanitize_text_redacts_paths_and_secrets(self) -> None:
        home = Path("C:/Users/alice")
        raw = "path=C:\\Users\\alice\\.gemini token=ghp_123456789012345678901234 mail=alice@gmail.com"
        sanitized = self.mod.sanitize_text(raw, home)
        self.assertNotIn("alice", sanitized)
        self.assertNotIn("ghp_", sanitized)
        self.assertIn("~\\.gemini", sanitized)
        self.assertIn("<redacted-github-token>", sanitized)
        self.assertIn("<redacted-email>", sanitized)

    def test_build_and_write_env_pack(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            home = Path(td)
            gdir = home / ".gemini"
            (gdir / "config" / "rules").mkdir(parents=True)
            (gdir / "config" / "agents" / "scout").mkdir(parents=True)
            (gdir / "config" / "skills" / "demo").mkdir(parents=True)
            (home / ".local" / "bin").mkdir(parents=True)

            (gdir / "GEMINI.md").write_text("# Global\nUse rg.\n", encoding="utf-8")
            (gdir / "config" / "rules" / "r1.md").write_text("# Rule 1\n", encoding="utf-8")
            (gdir / "config" / "rules" / "windows-shell-privilege.md").write_text("# WinOnly\n", encoding="utf-8")
            (gdir / "config" / "agents" / "scout" / "agent.md").write_text("# Scout\n", encoding="utf-8")
            (gdir / "config" / "skills" / "demo" / "SKILL.md").write_text("# Demo Skill\n", encoding="utf-8")
            (home / ".local" / "bin" / "md-toc.py").write_text('"""Extract Markdown TOC."""\n', encoding="utf-8")
            (home / ".local" / "bin" / "lizard.exe").write_bytes(b"")

            core, skills, manifest = self.mod.build_env_pack(gemini_dir=gdir, local_bin=home / ".local" / "bin", home_dir=home)
            self.assertIn("Global Rules", core)
            self.assertIn("WinOnly", core)
            self.assertNotIn("WinOnly", str(manifest["linux_md"]))
            self.assertIn("Rule 1", str(manifest["linux_md"]))
            self.assertIn("`md-toc`: Extract Markdown TOC.", core)
            self.assertIn("`lizard`", core)
            self.assertIn("Demo Skill", skills)
            self.assertEqual(manifest["cli_helpers"], ["md-toc"])
            self.assertEqual(manifest["cli_binaries"], ["lizard"])

            out_dir = home / "out"
            written, changed1 = self.mod.write_env_pack(out_dir, core, skills, manifest)
            self.assertEqual(len(written), 6)
            self.assertEqual(changed1, 6)
            self.assertTrue(all(p.is_file() for p in written))
            self.assertTrue((out_dir / "prompts.md").is_file())
            self.assertTrue((out_dir / "antigravity-env-linux.md").is_file())
            self.assertTrue((out_dir / "cloud-bootstrap.sh").is_file())
            _, changed2 = self.mod.write_env_pack(out_dir, core, skills, manifest)
            self.assertEqual(changed2, 0)

    def test_build_workspace_index(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            repo = root / "DemoRepo"
            repo.mkdir()
            subprocess.run(["git", "-C", str(repo), "init", "-b", "main"], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(repo), "config", "user.email", "t@example.com"], check=True)
            subprocess.run(["git", "-C", str(repo), "config", "user.name", "T"], check=True)
            (repo / "a.txt").write_text("hi\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
            subprocess.run(["git", "-C", str(repo), "commit", "-m", "init"], check=True, capture_output=True)
            idx = self.mod.build_workspace_index(root)
            self.assertIn("**DemoRepo** (`main`)", idx)
            self.assertIn("init", idx)


if __name__ == "__main__":
    unittest.main()
