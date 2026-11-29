#!/usr/bin/env bash
set -euo pipefail

MARKER_NAME=".dorami-report-fmt-installed"
MANIFEST_NAME=".dorami-report-fmt-manifest"
MARKER_CONTENT="dorami-report-fmt installer v2"
TARGET=""
CHECK_MANIFEST=""

usage() {
  echo "Usage: $0 --codex | --claude | --all"
  echo "Only unchanged installations created by this installer are removed."
}

cleanup() {
  [ -z "$CHECK_MANIFEST" ] || rm -f "$CHECK_MANIFEST"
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
        echo "Refusing symlink in installation: $entry" >&2
        exit 1
      elif [ -d "$entry" ]; then
        printf 'D %s\n' "$entry"
      elif [ -f "$entry" ]; then
        set -- $(cksum < "$entry")
        printf 'F %s %s %s\n' "$1" "$2" "$entry"
      else
        echo "Refusing unsupported installation entry: $entry" >&2
        exit 1
      fi
    done
  ) > "$output"
}

is_unmodified() {
  local dest="$1"
  local result
  CHECK_MANIFEST="$(mktemp "${TMPDIR:-/tmp}/dorami-report-fmt-manifest.XXXXXX")"
  write_manifest "$dest" "$CHECK_MANIFEST"
  if cmp -s "$dest/$MANIFEST_NAME" "$CHECK_MANIFEST"; then
    result=0
  else
    result=1
  fi
  rm -f "$CHECK_MANIFEST"
  CHECK_MANIFEST=""
  return "$result"
}

has_symlink_component() {
  local path="$1"
  while [ "$path" != "$HOME" ] && [ "$path" != "/" ] && [ "$path" != "." ]; do
    [ -L "$path" ] && return 0
    path="$(dirname "$path")"
  done
  return 1
}

preflight_remove() {
  local dest="$1"
  local marker="$dest/$MARKER_NAME"

  if [ ! -e "$dest" ] && [ ! -L "$dest" ]; then
    return 0
  fi
  if has_symlink_component "$dest"; then
    echo "Refusing to remove symlinked installation path: $dest" >&2
    return 1
  fi
  if [ ! -d "$dest" ] || [ ! -f "$marker" ] || [ -L "$marker" ] ||
     [ "$(cat "$marker" 2>/dev/null || true)" != "$MARKER_CONTENT" ] ||
     [ ! -f "$dest/$MANIFEST_NAME" ] || [ -L "$dest/$MANIFEST_NAME" ]; then
    echo "Refusing to remove unrecognized installation: $dest" >&2
    return 1
  fi
  if ! is_unmodified "$dest"; then
    echo "Refusing to remove locally modified installation: $dest" >&2
    return 1
  fi
}

remove_skill() {
  local dest="$1"

  if [ ! -e "$dest" ] && [ ! -L "$dest" ]; then
    echo "not installed: $dest"
    return 0
  fi

  rm -rf "$dest"
  echo "removed: $dest"
}

[ $# -eq 1 ] || { usage >&2; exit 2; }
TARGET="$1"
case "$TARGET" in
  --codex)
    preflight_remove "$HOME/.agents/skills/dorami-report-fmt"
    remove_skill "$HOME/.agents/skills/dorami-report-fmt"
    ;;
  --claude)
    preflight_remove "$HOME/.claude/skills/dorami-report-fmt"
    remove_skill "$HOME/.claude/skills/dorami-report-fmt"
    ;;
  --all)
    preflight_remove "$HOME/.agents/skills/dorami-report-fmt"
    preflight_remove "$HOME/.claude/skills/dorami-report-fmt"
    remove_skill "$HOME/.agents/skills/dorami-report-fmt"
    remove_skill "$HOME/.claude/skills/dorami-report-fmt"
    ;;
  -h|--help) usage ;;
  *) usage >&2; exit 2 ;;
esac
