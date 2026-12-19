#!/bin/sh
set -eu
cd "$(dirname "$0")"
dest="$HOME/.agents/skills/antigravity-bridge"
check() {
  if [ -e "$1" ] || [ -L "$1" ]; then
    printf 'Already exists, leaving it untouched: %s\n' "$1" >&2
    exit 1
  fi
}
case "${1:-}" in
  "") ;;
  --all)
    check "$HOME/.claude/skills/antigravity-bridge"
    check "$HOME/.gemini/config/skills/antigravity-bridge" ;;
  *) echo "Usage: sh install.sh [--all]" >&2; exit 2 ;;
esac
check "$dest"
mkdir -p "$(dirname "$dest")"
mkdir "$dest"
cp -R LICENSE SKILL.md .python-version agents scripts "$dest/"
if [ "${1:-}" = "--all" ]; then
  for dir in "$HOME/.claude/skills" "$HOME/.gemini/config/skills"; do
    mkdir -p "$dir"
    ln -s "$dest" "$dir/antigravity-bridge"
  done
fi
printf 'Installed %s\n' "$dest"
