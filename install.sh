#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SRC="$ROOT/skills/dorami-report-fmt"
MARKER_NAME=".dorami-report-fmt-installed"
MANIFEST_NAME=".dorami-report-fmt-manifest"
MARKER_CONTENT="dorami-report-fmt installer v2"
FORCE=0
TARGET=""
STAGE=""

usage() {
  echo "Usage: $0 [--force] (--codex | --claude | --all)"
  echo "  --force  Replace an existing file, directory, or symlink at the install path."
}

cleanup() {
  if [ -n "$STAGE" ] && [ -e "$STAGE" ]; then
    rm -rf "$STAGE"
  fi
}
trap cleanup EXIT

write_manifest() {
  local root="$1"
  local output="$2"
  (
    cd "$root"
    find . -mindepth 1 -print | LC_ALL=C sort | while IFS= read -r entry; do
      case "$entry" in
        "./$MARKER_NAME"|"./$MANIFEST_NAME") continue ;;
      esac
      if [ -L "$entry" ]; then
        echo "Refusing payload symlink: $entry" >&2
        exit 1
      elif [ -d "$entry" ]; then
        printf 'D %s\n' "$entry"
      elif [ -f "$entry" ]; then
        set -- $(cksum < "$entry")
        printf 'F %s %s %s\n' "$1" "$2" "$entry"
      else
        echo "Refusing unsupported payload entry: $entry" >&2
        exit 1
      fi
    done
  ) > "$output"
}

copy_skill() {
  local dest="$1"
  local parent

  preflight_destination "$dest"

  parent="$(dirname "$dest")"
  mkdir -p "$parent"
  STAGE="$(mktemp -d "$parent/.dorami-report-fmt.tmp.XXXXXX")"
  tar -C "$SRC" \
    --exclude='private' --exclude='__pycache__' --exclude='.pytest_cache' \
    --exclude='.mypy_cache' --exclude='.ruff_cache' --exclude='.DS_Store' \
    --exclude='*.pyc' -cf - . | tar -C "$STAGE" -xf -
  write_manifest "$STAGE" "$STAGE/$MANIFEST_NAME"
  printf '%s\n' "$MARKER_CONTENT" > "$STAGE/$MARKER_NAME"

  if [ -e "$dest" ] || [ -L "$dest" ]; then
    rm -rf "$dest"
  fi
  mv "$STAGE" "$dest"
  STAGE=""
  echo "installed: $dest"
}

preflight_destination() {
  local dest="$1"
  local path="$dest"

  if [ "$FORCE" -ne 1 ]; then
    while [ "$path" != "$HOME" ] && [ "$path" != "/" ] && [ "$path" != "." ]; do
      if [ -L "$path" ]; then
        echo "Refusing symlinked installation path: $dest" >&2
        echo "Re-run with --force to replace it explicitly." >&2
        return 1
      fi
      path="$(dirname "$path")"
    done
  fi
  if { [ -e "$dest" ] || [ -L "$dest" ]; } && [ "$FORCE" -ne 1 ]; then
    echo "Refusing to replace existing installation: $dest" >&2
    echo "Re-run with --force to replace it explicitly." >&2
    return 1
  fi
}

[ -d "$SRC" ] || { echo "Skill payload not found: $SRC" >&2; exit 1; }

while [ $# -gt 0 ]; do
  case "$1" in
    --force) FORCE=1 ;;
    --codex|--claude|--all)
      [ -z "$TARGET" ] || { usage >&2; exit 2; }
      TARGET="$1"
      ;;
    -h|--help) usage; exit 0 ;;
    *) usage >&2; exit 2 ;;
  esac
  shift
done
[ -n "$TARGET" ] || { usage >&2; exit 2; }

case "$TARGET" in
  --codex) copy_skill "$HOME/.agents/skills/dorami-report-fmt" ;;
  --claude) copy_skill "$HOME/.claude/skills/dorami-report-fmt" ;;
  --all)
    preflight_destination "$HOME/.agents/skills/dorami-report-fmt"
    preflight_destination "$HOME/.claude/skills/dorami-report-fmt"
    copy_skill "$HOME/.agents/skills/dorami-report-fmt"
    copy_skill "$HOME/.claude/skills/dorami-report-fmt"
    ;;
esac

cat <<'MSG'

사용 예시:
- 이 초안을 dorami-report-fmt 스킬로 다듬어줘.
- 도라미 보고서체로 보고서 문체를 정리해줘.

주의: private/ 폴더와 개인 보고서 자료는 설치 대상이 아닙니다.
MSG
