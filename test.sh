#!/usr/bin/env bash
# End-to-end test: save three named sessions, kill the tmux server, restore, compare.
# Runs on its own tmux server and HOME, so your sessions are not touched. Linux only.
# Needs tmux-resurrect; set RESURRECT if it is not in ~/.tmux/plugins.
set -euo pipefail

REPO="$(cd "$(dirname "$0")" && pwd)"
RESURRECT="${RESURRECT:-$HOME/.tmux/plugins/tmux-resurrect}"
[ -x "$RESURRECT/scripts/save.sh" ] || { echo "tmux-resurrect not found at $RESURRECT"; exit 1; }

T="$(mktemp -d)"
unset TMUX TMUX_PANE CLAUDE_CONFIG_DIR XDG_DATA_HOME XDG_CONFIG_HOME
export HOME="$T/home" TMUX_TMPDIR="$T/sock" SHELL=/bin/bash PATH="$T/bin:$PATH"
mkdir -p "$HOME/.claude/sessions" "$TMUX_TMPDIR" "$T/bin" "$HOME/api" "$HOME/web app" "$HOME/notes"
trap 'tmux kill-server 2>/dev/null || true; rm -rf "$T"' EXIT

# Stand-in for Claude Code: registers itself the way the real one does, then waits.
# The wrapper makes both ps and tmux see the process as "claude", not "bash".
printf '#!/bin/bash\nexec -a claude bash "%s" "$@"\n' "$T/fake-claude" >"$T/bin/claude"
cat >"$T/fake-claude" <<'EOF'
echo -n claude >/proc/$$/comm
[ "$1" = --resume ] && shift
printf '{"pid":%d,"sessionId":"%s","cwd":"%s"}' $$ "$1" "$PWD" >"$HOME/.claude/sessions/$$.json"
sleep infinity  # one child, not a loop: bash can miss a Ctrl-C between two sleeps
EOF
chmod +x "$T/bin/claude"

cat >"$HOME/.tmux.conf" <<EOF
set -g base-index 1
setw -g pane-base-index 1
set -g default-command "bash --norc"
set -g @resurrect-hook-post-save-all 'touch $T/user-hook-ran &'
run-shell '$REPO/session-sync.tmux'
run-shell '$REPO/session-sync.tmux'
EOF

fail() { echo "FAIL: $1"; exit 1; }
wait_for() { for _ in $(seq 100); do eval "$1" && return; sleep 0.1; done; fail "timed out: $1"; }
layout() {
	tmux list-panes -a -F '#S:#I.#P #{pane_current_path}' | sort
	tmux list-windows -a -F '#S:#I #W #{window_layout}' | sed -E 's/ [0-9a-f]{4},/ /; s/,[0-9]+([],}[]|$)/\1/g' | sort
}
claudes() { tmux list-panes -a -F '#{pane_current_command}' | grep -c '^claude$' || true; }
saved() { python3 -c 'import json,sys; [print(k, v["sessionId"]) for k, v in sorted(json.load(open(sys.argv[1])).items())]' "$HOME"/.local/share/tmux-session-sync/*.json; }
restore_claude() { tmux run-shell "python3 '$REPO/scripts/claude_panes.py' restore >'$T/out'"; cat "$T/out"; }
# tmux-resurrect names snapshots by the second, and two saves in one second delete the snapshot.
save() { sleep 1; tmux run-shell "$RESURRECT/scripts/save.sh quiet"; }

# --- three named sessions: 4 panes + a second window, 3 panes, 1 pane
tmux new-session -d -s work -n code -c "$HOME/api"
tmux split-window -h -t work:1 -c "$HOME/web app"
tmux split-window -v -t work:1.1 -c "$HOME/api"
tmux split-window -v -t work:1.3 -c "$HOME/notes"
tmux new-window -d -t work:2 -n logs -c "$HOME/api"
tmux new-session -d -s personal -n main -c "$HOME/notes"
tmux split-window -h -t personal:1 -c "$HOME/web app"
tmux split-window -v -t personal:1.2 -c "$HOME/api"
tmux new-session -d -s 3 -n shell -c "$HOME"
sleep 1

tmux send-keys -t work:1.1 'claude id-api' Enter
tmux send-keys -t work:1.3 'claude id-web' Enter
tmux send-keys -t personal:1.1 'claude id-notes' Enter
tmux send-keys -t personal:1.3 'claude id-closed' Enter
wait_for '[ "$(ls "$HOME/.claude/sessions" | wc -l)" = 4 ]'
save
[ -e "$T/user-hook-ran" ] || fail "existing user hook was lost"
[ "$(tmux show -gv @resurrect-hook-post-save-all | grep -o claude_panes.py | wc -l)" = 1 ] || fail "hook added twice"
[ "$(saved | wc -l)" = 4 ] || fail "expected 4 conversations: $(saved)"

# --- quitting Claude: restore does not reopen it, and the next save forgets it
tmux send-keys -t personal:1.3 C-c
wait_for '[ "$(claudes)" = 3 ]'
restore_claude | grep -q 'personal:1.3 skipped: Claude was closed' || fail "reopened a closed conversation"
save
WANT=$'personal:1.1 id-notes\nwork:1.1 id-api\nwork:1.3 id-web'
[ "$(saved)" = "$WANT" ] || fail "wrong map: $(saved)"

# --- crash, then an auto-save before the restore
BEFORE="$(layout)"
tmux kill-server
wait_for '! tmux ls 2>/dev/null'
tmux new-session -d
tmux run-shell "python3 '$REPO/scripts/claude_panes.py' save"
[ "$(saved)" = "$WANT" ] || fail "save after reboot lost conversations"

tmux run-shell "$RESURRECT/scripts/restore.sh"
wait_for '[ "$(claudes)" = 3 ]'
AFTER="$(layout)"
[ "$BEFORE" = "$AFTER" ] || { diff <(echo "$BEFORE") <(echo "$AFTER") || true; fail "sessions differ after restore"; }
save
[ "$(saved)" = "$WANT" ] || fail "conversations in the wrong panes: $(saved)"

# --- the saved list is private, and a damaged one does not block saving
MAP="$(ls "$HOME"/.local/share/tmux-session-sync/*.json)"
[ "$(stat -c %a "$MAP")" = 600 ] || fail "saved list is readable by others"
echo '{"cut off' >"$MAP"
echo '[1]' >"$HOME/.claude/sessions/odd.json"
save
[ "$(saved)" = "$WANT" ] || fail "damaged file blocked saving"

# --- restore must only type into an idle shell, in exactly the right pane
tmux kill-server
wait_for '! tmux ls 2>/dev/null'
printf 'read -r x; echo "$x" >"%s/answer"\n' "$T" >"$T/ask.sh"
tmux new-session -d -s work -c "$HOME"
tmux split-window -t work:1
tmux split-window -t work:1
tmux new-window -d -t work:3 -n 2fa-server   # must not stand in for the missing window 2
tmux new-window -d -t work:4
tmux new-window -d -t work:5
tmux split-window -d -t work:5
tmux set-option -w -t work:5 synchronize-panes on
tmux new-window -d -t work:6
tmux new-window -d -t work:7
tmux new-window -d -t work:8
sleep 0.5
tmux copy-mode -t work:4
tmux send-keys -t work:1.1 "bash $T/ask.sh" Enter
tmux send-keys -t work:1.3 "touch $T/half-typed "
tmux send-keys -t work:7.1 "touch $T/multi-line \\" Enter
tmux send-keys -t work:8.1 'claude id-moved' Enter   # already resumed by hand in another pane
python3 - "$MAP" "$HOME" "$T" <<'EOF'
import json, sys
path, home, tmp = sys.argv[1:]
entries = json.load(open(path))
def add(address, cwd=home, session="id-x"):
    entries[address] = {"sessionId": session, "cwd": cwd, "server": "old", "panePid": 1}
for address in ("work:2.1", "work:4.1", "work:5.1"):
    add(address)
add("work:3.1", session="--option")
add("work:6.1", cwd=f"{tmp}/x\x15touch {tmp}/injected #")
add("work:7.1", session="id-seven")
add("work:1.2", session="id-moved")
entries["work:9.1"] = {}
add("work:9.2", session=5)
add("work:9.3", cwd="/a\\b")
json.dump(entries, open(path, "w"))
EOF
sleep 10   # restore treats shells older than this as past their startup files
restore_claude >/dev/null
for want in 'work:1.1 skipped: busy' 'work:1.3 resumed' 'work:7.1 resumed' 'work:2.1 skipped: no such pane' \
	'work:4.1 skipped: pane is in copy mode' 'work:5.1 skipped: pane is synchronized'; do
	grep -q "^$want" "$T/out" || fail "expected '$want' in: $(cat "$T/out")"
done
grep -q 'work:9' "$T/out" && fail "accepted an invalid entry"
wait_for '[ "$(claudes)" = 3 ]'
sleep 0.5
[ "$(claudes)" = 3 ] || fail "opened a conversation twice"
for file in answer half-typed multi-line injected; do
	[ ! -e "$T/$file" ] || fail "restore ran something it should not: $file"
done

echo "$AFTER"
echo "PASS: 3 named sessions, 9 panes and 3 conversations restored"
