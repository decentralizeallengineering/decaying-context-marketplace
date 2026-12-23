#!/usr/bin/env bash
# Runs the README's examples as a newcomer would, and fails when the output differs from what the README shows.
# Needs bash, git, python3 and an installed `packs`. Works in a temporary project and leaves nothing behind.
set -euo pipefail
repo=$(cd "$(dirname "$0")/.." && pwd)
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
unset CONTEXT_PACKS_DIR CONTEXT_PACKS_NOW
fail() { echo "FAIL: $*" >&2; exit 1; }
command -v packs > /dev/null || fail "packs is not on the PATH: install it first"

# Runs every "$ command" in the code block of a README section and compares all output with the block.
walk() {
    awk -v title="## $1" '
        /^## / { here = ($0 == title) }
        here && /^```/ { inside = !inside; next }
        here && inside' "$repo/README.md" > "$work/shown"
    [ -s "$work/shown" ] || fail "README has no example under: $1"
    awk -v q="'" '
        function say(line) { gsub(q, q "\\" q q, line); print "printf \"%s\\n\" " q line q }
        /^\$ / { if (seen++) print "true"; n = 0; line = substr($0, 3); held[n++] = line; say($0)
                 if (line ~ /<</) { inside = 1; next } print line; next }
        inside { held[n++] = $0; say($0); if ($0 == "OPS") { inside = 0; for (i = 0; i < n; i++) print held[i] } }
    ' "$work/shown" > "$work/run"
    bash -e "$work/run" > "$work/got" 2>&1 || { cat "$work/got"; fail "a command failed under: $1"; }
    grep -v '^$' "$work/shown" > "$work/want"
    grep -v '^$' "$work/got" > "$work/have"
    diff -u "$work/want" "$work/have" || fail "output differs from the README under: $1"
    echo "== $1: as in the README"
    cat "$work/got"
}

# The hook command exactly as the plugin declares it, for one event.
hook() {
    command=$(python3 -c 'import json, sys; print(json.load(open(sys.argv[1]))["hooks"][sys.argv[2]][0]["hooks"][0]["command"])' "$repo/hooks/hooks.json" "$1")
    echo "{\"hook_event_name\": \"$1\"}" | CLAUDE_PLUGIN_ROOT="$repo" sh -c "$command"
}

for file in .claude-plugin/plugin.json .claude-plugin/marketplace.json hooks/hooks.json; do
    python3 -m json.tool "$repo/$file" > /dev/null || fail "$file is not JSON"
done
echo "== plugin files: valid JSON"

mkdir "$work/project"
cd "$work/project"
git init -q
[ -z "$(packs directory)" ] || fail "a new project should have no packs"
for event in SessionStart SubagentStart; do
    [ -z "$(hook $event)" ] || fail "$event hook should be silent without packs"
done
echo "== no packs: directory and hooks print nothing"

walk "The first pack"
[ "$(git status --short)" = "?? context_packs/" ] || fail "store is not where the README says"
walk "What an agent does"
[[ "$(packs directory)" == *"| 67%" ]] || fail "the vote did not count"

for event in SessionStart SubagentStart; do
    hook $event > "$work/said"
    python3 - "$work/said" $event <<'PY' || fail "$event hook does not hand over the directory"
import json, sys
said = json.load(open(sys.argv[1]))["hookSpecificOutput"]
assert said["hookEventName"] == sys.argv[2] and "api | how to build and test the api | 67%" in said["additionalContext"]
PY
done
echo "== hook output with a pack"
cat "$work/said"

[ -z "$(packs prune --dry-run)$(packs prune)" ] || fail "prune should leave a new pack alone"
export CONTEXT_PACKS_NOW=$(($(date +%s) + 29 * 86400))
echo "== prune, 29 days later"
packs prune --dry-run
[ -n "$(packs directory)" ] || fail "a dry run removed the pack"
packs prune > /dev/null
[ -z "$(packs directory)" ] || fail "prune kept a pack nobody used"
echo "== all steps passed"
