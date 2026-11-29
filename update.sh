#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SRC="$ROOT/skills/dorami-report-fmt"
MARKER_NAME=".dorami-report-fmt-installed"
MANIFEST_NAME=".dorami-report-fmt-manifest"
MARKER_CONTENT="dorami-report-fmt installer v2"
FORCE=0
STAGE=""
CHECK_MANIFEST=""

usage() {
  echo "Usage: $0 [--force]"
  echo "  --force  Overwrite installed files even if they were modified locally."
}

cleanup() {
  [ -z "$STAGE" ] || rm -rf "$STAGE"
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

is_owned_installation() {
  local dest="$1"
  [ -d "$dest" ] && [ ! -L "$dest" ] &&
    [ -f "$dest/$MARKER_NAME" ] && [ ! -L "$dest/$MARKER_NAME" ] &&
    [ "$(cat "$dest/$MARKER_NAME")" = "$MARKER_CONTENT" ] &&
    [ -f "$dest/$MANIFEST_NAME" ] && [ ! -L "$dest/$MANIFEST_NAME" ]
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

preflight_update() {
  local dest="$1"

  if [ ! -e "$dest" ] && [ ! -L "$dest" ]; then
    return 0
  fi
  if [ "$FORCE" -ne 1 ]; then
    if has_symlink_component "$dest"; then
      echo "Refusing to update symlinked installation path: $dest" >&2
      echo "Use --force only if replacing it is intentional." >&2
      return 1
    fi
    if ! is_owned_installation "$dest"; then
      echo "Refusing to update unrecognized or symlinked installation: $dest" >&2
      echo "Use --force only if replacing it is intentional." >&2
      return 1
    fi
    if ! is_unmodified "$dest"; then
      echo "Refusing to overwrite locally modified files: $dest" >&2
      echo "Use --force to discard local changes." >&2
      return 1
    fi
  fi
}

copy_if_exists() {
  local dest="$1"
  local parent

  if [ ! -e "$dest" ] && [ ! -L "$dest" ]; then
    echo "not installed: $dest"
    return 0
  fi

  parent="$(dirname "$dest")"
  mkdir -p "$parent"
  STAGE="$(mktemp -d "$parent/.dorami-report-fmt.tmp.XXXXXX")"
  tar -C "$SRC" \
    --exclude='private' --exclude='__pycache__' --exclude='.pytest_cache' \
    --exclude='.mypy_cache' --exclude='.ruff_cache' --exclude='.DS_Store' \
    --exclude='*.pyc' -cf - . | tar -C "$STAGE" -xf -
  write_manifest "$STAGE" "$STAGE/$MANIFEST_NAME"
  printf '%s\n' "$MARKER_CONTENT" > "$STAGE/$MARKER_NAME"
  rm -rf "$dest"
  mv "$STAGE" "$dest"
  STAGE=""
  echo "updated: $dest"
}

while [ $# -gt 0 ]; do
  case "$1" in
    --force) FORCE=1 ;;
    -h|--help) usage; exit 0 ;;
    *) usage >&2; exit 2 ;;
  esac
  shift
done
[ -d "$SRC" ] || { echo "Skill payload not found: $SRC" >&2; exit 1; }

preflight_update "$HOME/.agents/skills/dorami-report-fmt"
preflight_update "$HOME/.claude/skills/dorami-report-fmt"
copy_if_exists "$HOME/.agents/skills/dorami-report-fmt"
copy_if_exists "$HOME/.claude/skills/dorami-report-fmt"
echo "update complete. private/ was not copied."
