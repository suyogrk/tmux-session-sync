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

You need tmux, Python 3.8+ and [TPM](https://github.com/tmux-plugins/tpm). Add this to `~/.tmux.conf`:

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

Reload with `tmux source-file ~/.tmux.conf`, then press `prefix` + `I` to install the plugins.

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

It only types into panes that are sitting at a shell prompt, and clears anything half typed there first.

## Good to know

- Anything opened since the last save is not restored.
- Other running programs, such as dev servers, are not restarted.
- Claude is resumed with `claude --resume <id>`. Other flags you started it with are not kept.
- If you quit Claude in a pane, restore leaves that pane alone, and the next save forgets the conversation.
- The plugin finds conversations through `~/.claude/sessions`, an internal Claude Code folder.
  A future Claude Code release could change it.
- Tested on Linux (WSL2) with tmux 3.4. macOS is untested.

Everything stays on your machine. The pane list, which holds folder paths and conversation IDs, is in
`~/.local/share/tmux-session-sync/`.

## Test

```bash
./test.sh
```

This builds three named sessions with nine panes on a separate tmux server, kills it, restores it and
compares the result. Your own sessions are not touched. It needs Linux and tmux-resurrect.

## License

MIT
