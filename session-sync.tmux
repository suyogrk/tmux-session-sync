#!/usr/bin/env bash
# TPM entry point: hook claude_panes.py into tmux-resurrect's save and restore.

DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
printf -v SCRIPT '%q' "$DIR/scripts/claude_panes.py"

# Keep any hook the user already has, and add ours only once (config reloads re-run this file).
add_hook() {
	local option="@resurrect-hook-$1" ours="python3 $SCRIPT $2" current
	current="$(tmux show-option -gqv "$option")"
	case "$current" in
	*"$ours"*) ;;
	*) tmux set-option -g "$option" "${current:+$current$'\n'}$ours" ;;
	esac
}

add_hook post-save-all save
if [ "$(tmux show-option -gqv @session-sync-resume-claude)" != off ]; then
	add_hook post-restore-all restore
fi
