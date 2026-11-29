import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ("install.sh", "update.sh", "uninstall.sh")


class InstallScriptTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.root = Path(self.tempdir.name)
        self.home = self.root / "home"
        self.repo = self.root / "repo"
        self.payload = self.repo / "skills" / "dorami-report-fmt"
        self.home.mkdir()
        self.payload.mkdir(parents=True)
        (self.payload / "SKILL.md").write_text("version one\n", encoding="utf-8")
        (self.payload / "nested").mkdir()
        (self.payload / "nested" / "guide.md").write_text("guide one\n", encoding="utf-8")
        (self.payload / "private").mkdir()
        (self.payload / "private" / "secret.txt").write_text("secret\n", encoding="utf-8")
        (self.payload / "__pycache__").mkdir()
        (self.payload / "__pycache__" / "cached.pyc").write_bytes(b"cache")
        (self.payload / ".DS_Store").write_bytes(b"metadata")
        for name in SCRIPTS:
            shutil.copy2(REPO_ROOT / name, self.repo / name)

    def tearDown(self):
        self.tempdir.cleanup()

    @property
    def codex_dest(self):
        return self.home / ".agents" / "skills" / "dorami-report-fmt"

    @property
    def claude_dest(self):
        return self.home / ".claude" / "skills" / "dorami-report-fmt"

    def run_script(self, name, *args):
        env = os.environ.copy()
        env["HOME"] = str(self.home)
        return subprocess.run(
            [str(self.repo / name), *args],
            cwd=self.repo,
            env=env,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
        )

    def install(self):
        result = self.run_script("install.sh", "--codex")
        self.assertEqual(result.returncode, 0, result.stderr)

    def install_all(self):
        result = self.run_script("install.sh", "--all")
        self.assertEqual(result.returncode, 0, result.stderr)

    @staticmethod
    def snapshot_tree(path):
        return {
            entry.relative_to(path): (
                "symlink",
                os.readlink(entry),
            )
            if entry.is_symlink()
            else ("dir", None)
            if entry.is_dir()
            else ("file", entry.read_bytes())
            for entry in sorted(path.rglob("*"))
        }

    def test_install_creates_owned_copy_and_excludes_private(self):
        self.install()
        self.assertEqual((self.codex_dest / "SKILL.md").read_text(), "version one\n")
        self.assertTrue((self.codex_dest / ".dorami-report-fmt-installed").is_file())
        self.assertTrue((self.codex_dest / ".dorami-report-fmt-manifest").is_file())
        self.assertFalse((self.codex_dest / "private").exists())
        self.assertFalse((self.codex_dest / "__pycache__").exists())
        self.assertFalse((self.codex_dest / ".DS_Store").exists())

    def test_install_refuses_existing_path_without_force(self):
        self.codex_dest.mkdir(parents=True)
        sentinel = self.codex_dest / "user-file.txt"
        sentinel.write_text("keep me\n", encoding="utf-8")
        result = self.run_script("install.sh", "--codex")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("--force", result.stderr)
        self.assertEqual(sentinel.read_text(), "keep me\n")

    def test_install_force_replaces_existing_path(self):
        self.codex_dest.mkdir(parents=True)
        (self.codex_dest / "user-file.txt").write_text("replace me\n", encoding="utf-8")
        result = self.run_script("install.sh", "--force", "--codex")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((self.codex_dest / "user-file.txt").exists())
        self.assertEqual((self.codex_dest / "SKILL.md").read_text(), "version one\n")

    def test_install_all_preflights_both_destinations(self):
        self.claude_dest.mkdir(parents=True)
        sentinel = self.claude_dest / "user-file.txt"
        sentinel.write_text("keep me\n", encoding="utf-8")
        result = self.run_script("install.sh", "--all")
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.codex_dest.exists())
        self.assertEqual(sentinel.read_text(), "keep me\n")

    def test_install_all_refuses_symlinked_second_path_before_installing_first(self):
        external_claude = self.root / "external-claude"
        external_claude.mkdir()
        (self.home / ".claude").symlink_to(external_claude, target_is_directory=True)

        result = self.run_script("install.sh", "--all")

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("symlinked", result.stderr)
        self.assertFalse(self.codex_dest.exists())
        self.assertFalse((external_claude / "skills").exists())

    def test_update_updates_clean_owned_installation(self):
        self.install()
        (self.payload / "SKILL.md").write_text("version two\n", encoding="utf-8")
        result = self.run_script("update.sh")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.codex_dest / "SKILL.md").read_text(), "version two\n")

    def test_update_refuses_modified_or_added_files_without_force(self):
        for modification in ("changed", "added"):
            with self.subTest(modification=modification):
                if self.codex_dest.exists():
                    shutil.rmtree(self.codex_dest)
                (self.payload / "SKILL.md").write_text("version one\n", encoding="utf-8")
                self.install()
                if modification == "changed":
                    (self.codex_dest / "SKILL.md").write_text("user edit\n", encoding="utf-8")
                else:
                    (self.codex_dest / "notes.txt").write_text("user addition\n", encoding="utf-8")
                (self.payload / "SKILL.md").write_text("version two\n", encoding="utf-8")
                result = self.run_script("update.sh")
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("locally modified", result.stderr)
                expected = "user edit\n" if modification == "changed" else "version one\n"
                self.assertEqual((self.codex_dest / "SKILL.md").read_text(), expected)

    def test_update_force_discards_local_modifications(self):
        self.install()
        (self.codex_dest / "SKILL.md").write_text("user edit\n", encoding="utf-8")
        (self.payload / "SKILL.md").write_text("version two\n", encoding="utf-8")
        result = self.run_script("update.sh", "--force")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.codex_dest / "SKILL.md").read_text(), "version two\n")

    def test_update_preflights_all_installations_before_changing_any(self):
        self.install_all()
        (self.claude_dest / "SKILL.md").write_text("user edit\n", encoding="utf-8")
        codex_before = self.snapshot_tree(self.codex_dest)
        claude_before = self.snapshot_tree(self.claude_dest)
        (self.payload / "SKILL.md").write_text("version two\n", encoding="utf-8")

        result = self.run_script("update.sh")

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("locally modified", result.stderr)
        self.assertEqual(self.snapshot_tree(self.codex_dest), codex_before)
        self.assertEqual(self.snapshot_tree(self.claude_dest), claude_before)

    def test_update_preflights_symlinked_second_path_before_changing_first(self):
        self.install_all()
        external_claude = self.root / "external-claude"
        (self.home / ".claude").rename(external_claude)
        (self.home / ".claude").symlink_to(external_claude, target_is_directory=True)
        codex_before = self.snapshot_tree(self.codex_dest)
        claude_before = self.snapshot_tree(
            external_claude / "skills" / "dorami-report-fmt"
        )
        (self.payload / "SKILL.md").write_text("version two\n", encoding="utf-8")

        result = self.run_script("update.sh")

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("symlinked", result.stderr)
        self.assertEqual(self.snapshot_tree(self.codex_dest), codex_before)
        self.assertEqual(
            self.snapshot_tree(external_claude / "skills" / "dorami-report-fmt"),
            claude_before,
        )

    def test_uninstall_refuses_unowned_replacement(self):
        self.codex_dest.mkdir(parents=True)
        sentinel = self.codex_dest / "important.txt"
        sentinel.write_text("keep me\n", encoding="utf-8")
        result = self.run_script("uninstall.sh", "--codex")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("unrecognized", result.stderr)
        self.assertEqual(sentinel.read_text(), "keep me\n")

    def test_uninstall_refuses_destination_symlink_without_touching_target(self):
        target = self.root / "important-directory"
        target.mkdir()
        sentinel = target / "important.txt"
        sentinel.write_text("keep me\n", encoding="utf-8")
        self.codex_dest.parent.mkdir(parents=True)
        self.codex_dest.symlink_to(target, target_is_directory=True)
        result = self.run_script("uninstall.sh", "--codex")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("symlinked", result.stderr)
        self.assertTrue(self.codex_dest.is_symlink())
        self.assertEqual(sentinel.read_text(), "keep me\n")

    def test_uninstall_refuses_symlinked_parent_without_touching_target(self):
        self.install()
        external_agents = self.root / "external-agents"
        (self.home / ".agents").rename(external_agents)
        (self.home / ".agents").symlink_to(external_agents, target_is_directory=True)
        installed_file = external_agents / "skills" / "dorami-report-fmt" / "SKILL.md"

        result = self.run_script("uninstall.sh", "--codex")

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("symlinked", result.stderr)
        self.assertEqual(installed_file.read_text(), "version one\n")

    def test_uninstall_removes_owned_installation(self):
        self.install()
        result = self.run_script("uninstall.sh", "--codex")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(self.codex_dest.exists())

    def test_uninstall_refuses_modified_or_added_files(self):
        for modification in ("changed", "added"):
            with self.subTest(modification=modification):
                if self.codex_dest.exists():
                    shutil.rmtree(self.codex_dest)
                self.install()
                changed_path = self.codex_dest / (
                    "SKILL.md" if modification == "changed" else "user-notes.txt"
                )
                changed_path.write_text("user content\n", encoding="utf-8")
                result = self.run_script("uninstall.sh", "--codex")
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("locally modified", result.stderr)
                self.assertEqual(changed_path.read_text(), "user content\n")

    def test_uninstall_all_preflights_before_removing_any_installation(self):
        self.install_all()
        (self.claude_dest / "SKILL.md").write_text("user edit\n", encoding="utf-8")
        codex_before = self.snapshot_tree(self.codex_dest)
        claude_before = self.snapshot_tree(self.claude_dest)

        result = self.run_script("uninstall.sh", "--all")

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("locally modified", result.stderr)
        self.assertEqual(self.snapshot_tree(self.codex_dest), codex_before)
        self.assertEqual(self.snapshot_tree(self.claude_dest), claude_before)


if __name__ == "__main__":
    unittest.main()
