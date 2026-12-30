# tmux-session-sync

Get all your tmux sessions back after a reboot or crash, including the
[Claude Code](https://claude.com/claude-code) conversation that was open in each pane.

[tmux-resurrect](https://github.com/tmux-plugins/tmux-resurrect) and
[tmux-continuum](https://github.com/tmux-plugins/tmux-continuum) save and restore the sessions.
This plugin adds the part they don't cover: Claude Code panes normally come back as plain shells.

| Restored | By |
|---|---|
| Every named session, with its windows, panes, layout and folders | tmux-resurrect |
| Automatic save every 15 minutes, automatic restore when tmux starts | tmux-continuum |
| The right Claude Code conversation in each pane | this plugin |

It works on one machine. It does not copy sessions between computers.

## Install

You need tmux, git, Python 3.8+ and [TPM](https://github.com/tmux-plugins/tpm), the tmux plugin manager.
If you don't have TPM yet:

```bash
git clone https://github.com/tmux-plugins/tpm ~/.tmux/plugins/tpm
```

Add this to `~/.tmux.conf`:

```tmux
set -g @plugin 'tmux-plugins/tpm'
set -g @plugin 'tmux-plugins/tmux-resurrect'
set -g @plugin 'suyogrk/tmux-session-sync'
set -g @plugin 'tmux-plugins/tmux-continuum'

set -g @continuum-restore 'on'
set -g @continuum-save-interval '15'

# Keep this as the last line
run '~/.tmux/plugins/tpm/tpm'
```

Reload with `tmux source-file ~/.tmux.conf`, then press `prefix` + `I` to install all three plugins.

## Use

Work as usual. After a reboot, run `tmux` and everything comes back.

| Action | Keys |
|---|---|
| Save now | `prefix` + `Ctrl-s` |
| Restore now | `prefix` + `Ctrl-r` |

### Resume Claude by hand

Resuming many conversations at once uses a lot of memory. To restore only the panes and
start Claude yourself when you are ready, add:

```tmux
set -g @session-sync-resume-claude 'off'
```

Restart tmux for this to take effect. Then, after a restore, run:

```bash
~/.tmux/plugins/tmux-session-sync/scripts/claude_panes.py restore
```

It skips panes that are running a program, in copy mode or using `synchronize-panes`. In the others it
cancels anything half typed at the prompt first.

## Good to know

- Anything opened since the last save is not restored.
- Dev servers and most other programs are not restarted. tmux-resurrect reopens a few, such as `vim` and `less`.
- Claude is resumed with `claude --resume <id>`. Other flags you started it with are not kept.
- If you quit Claude in a pane, the next save forgets that conversation. If tmux crashes before then,
  it is resumed.
- After a reboot, a conversation stays on the list until a save sees it, or another conversation in its
  pane, running. If you quit it before the next save, it can come back later. To forget them all, delete the files in
  `~/.local/share/tmux-session-sync/`.
- Don't add `claude` to `@resurrect-processes`. tmux-resurrect would start Claude too, and the two would clash.
- Folders with control characters or backslashes in their name are not saved, because typing such a name into a shell
  could run a command hidden in it.
- tmux-continuum may turn off automatic save and restore while a second tmux server is running.
- The plugin finds conversations through `~/.claude/sessions`, an internal Claude Code folder.
  A future Claude Code release could change it.
- Tested on Linux (WSL2) with tmux 3.4. macOS is untested.

Everything stays on your machine. The pane list, which holds folder paths and conversation IDs, is in
`~/.local/share/tmux-session-sync/` and only your user can read it.

## Test

```bash
./test.sh
```

This builds three named sessions with nine panes on a separate tmux server, kills it, restores it and
compares the result. Your own sessions are not touched. It needs Linux and tmux-resurrect.

## License

MIT
