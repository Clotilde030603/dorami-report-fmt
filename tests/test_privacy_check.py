from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "skills" / "dorami-report-fmt" / "scripts" / "privacy_check.py"


def run_privacy(path: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, str(SCRIPT), str(path), *args], text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)


def test_privacy_check_fails_on_email(tmp_path: Path):
    (tmp_path / "README.md").write_text("담당자: " + "user" + "@" + "example.com" + "\n", encoding="utf-8")
    cp = run_privacy(tmp_path)
    assert cp.returncode != 0
    assert "email" in cp.stderr
    assert "user" + "@" + "example.com" not in cp.stderr


def test_privacy_check_passes_safe_file(tmp_path: Path):
    (tmp_path / "README.md").write_text("공개 가능한 문체 가이드입니다.\n", encoding="utf-8")
    cp = run_privacy(tmp_path)
    assert cp.returncode == 0, cp.stderr


def test_privacy_check_scans_single_file(tmp_path: Path):
    file = tmp_path / "draft.md"
    file.write_text("담당자: " + "user" + "@" + "example.com", encoding="utf-8")
    cp = run_privacy(file)
    assert cp.returncode != 0
    assert "email" in cp.stderr


def test_privacy_check_fails_on_public_hwp(tmp_path: Path):
    (tmp_path / "sample.hwp").write_bytes(b"fake")
    cp = run_privacy(tmp_path)
    assert cp.returncode != 0
    assert "FORBIDDEN_HWP_PUBLIC" in cp.stderr


def test_privacy_check_excludes_private_by_default(tmp_path: Path):
    p = tmp_path / "private"
    p.mkdir()
    (p / "secret.md").write_text("user" + "@" + "example.com" + "\n", encoding="utf-8")
    cp = run_privacy(tmp_path)
    assert cp.returncode == 0, cp.stderr
    cp2 = run_privacy(tmp_path, "--include-private")
    assert cp2.returncode != 0


def test_tracked_private_file_is_rejected_without_echoing_content(tmp_path: Path):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    p = tmp_path / "private"
    p.mkdir()
    (p / "secret.md").write_text("user" + "@" + "example.com", encoding="utf-8")
    subprocess.run(["git", "-C", str(tmp_path), "add", "-f", "private/secret.md"], check=True)
    cp = run_privacy(tmp_path, "--tracked")
    assert cp.returncode != 0
    assert "FORBIDDEN_TRACKED_DIRECTORY" in cp.stderr
    assert "secret.md" not in cp.stderr
    assert "user" + "@" + "example.com" not in cp.stderr


def test_public_example_under_prompts_is_detected(tmp_path: Path):
    p = tmp_path / "prompts"
    p.mkdir()
    (p / "actual-report-example.md").write_text("가상의 보고서", encoding="utf-8")
    cp = run_privacy(tmp_path)
    assert cp.returncode != 0
    assert "POSSIBLE_REPORT_EXAMPLE" in cp.stderr
