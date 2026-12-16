#!/bin/sh
set -eu

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
PROFILE_SOURCE=""
STORY_SKILLS="adaptation chapter-writing character-management discovery-drafting editorial-review feedback-triage genre-craft line-editing plot-structure premise-workshop publishing research revision-continuity scene-craft series-continuity story-init story-maintenance submission theme-craft voice-style worldbuilding"

for candidate in \
  "$HOME/.codex/plugins/cache/story-skills/story-skills"/*/skills \
  "$HOME/.claude/plugins/cache/story-skills/story-skills"/*/skills \
  "$HOME/.codex/skills" \
  "$HOME/.claude/skills"; do
  if [ -d "$candidate/chapter-writing" ] && [ -f "$candidate/chapter-writing/SKILL.md" ]; then
    PROFILE_SOURCE=$candidate
    break
  fi
done

if [ -z "$PROFILE_SOURCE" ]; then
  echo "story-skills source not found" >&2
  exit 1
fi

rm -rf "$ROOT/.agents/skills" "$ROOT/.claude/skills"
mkdir -p "$ROOT/.agents/skills" "$ROOT/.claude/skills"
for name in $STORY_SKILLS; do
  skill="$PROFILE_SOURCE/$name"
  [ -d "$skill" ] || continue
  [ -f "$skill/SKILL.md" ] || continue
  rm -rf "$ROOT/.agents/skills/$name" "$ROOT/.claude/skills/$name"
  cp -R "$skill" "$ROOT/.agents/skills/$name"
  cp -R "$skill" "$ROOT/.claude/skills/$name"
done

echo "Novel Skill Profile installed from $PROFILE_SOURCE"
find "$ROOT/.agents/skills" -mindepth 2 -maxdepth 2 -name SKILL.md | wc -l
