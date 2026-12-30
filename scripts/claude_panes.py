#!/usr/bin/env python3
"""Remember which Claude Code conversation runs in each tmux pane.

save     record pane -> conversation (tmux-resurrect runs this after every save)
restore  type `claude --resume <id>` into each recorded pane that is an idle shell
"""
import json
import os
import shlex
import subprocess
import sys
import time
from pathlib import Path

DATA = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
CLAUDE = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
SHELLS = {"bash", "zsh", "fish", "sh", "dash", "ksh"}
SHELL_WAIT = 15  # seconds to let shells finish their startup files after a restore


def run(*args):
    return subprocess.run(args, capture_output=True, text=True, check=True).stdout


def processes():
    """pid -> (parent pid, command name)"""
    table = {}
    for line in run("ps", "-axo", "pid=,ppid=,comm=").splitlines():
        pid, ppid, comm = line.split(None, 2)
        table[int(pid)] = (int(ppid), os.path.basename(comm))
    return table


def owning_pane(pid, procs, panes):
    """(pane pid, address) of the pane this Claude runs in; None if it is dead, nested or outside this server."""
    if procs.get(pid, (0, ""))[1] != "claude":
        return None  # Claude leaves session files behind, and pids get reused
    while pid in procs:
        if pid in panes:
            return pid, panes[pid]
        pid, _ = procs[pid]
        if procs.get(pid, (0, ""))[1] == "claude":
            return None  # started by another Claude, not by the user
    return None


def server_id():
    return run("tmux", "display-message", "-p", "#{pid}-#{start_time}").strip()


def map_path():
    """One map per tmux socket, so `tmux -L other` does not mix with the default server."""
    socket = run("tmux", "display-message", "-p", "#{socket_path}").strip()
    return DATA / "tmux-session-sync" / (socket.strip("/").replace("/", "-") + ".json")


def load():
    try:
        return json.loads(map_path().read_text())
    except FileNotFoundError:
        return {}


def save():
    server = server_id()
    panes = {}
    for line in run("tmux", "list-panes", "-a", "-F", "#{pane_pid} #S:#I.#P").splitlines():
        pid, address = line.split(" ", 1)
        panes[int(pid)] = address
    procs = processes()

    live = {}
    for path in (CLAUDE / "sessions").glob("*.json"):
        try:
            session = json.loads(path.read_text())
            owner = owning_pane(session["pid"], procs, panes)
            if owner:
                pane_pid, address = owner
                live[address] = {
                    "sessionId": session["sessionId"],
                    "cwd": session["cwd"],
                    "server": server,
                    "panePid": pane_pid,
                }
        except (OSError, ValueError, KeyError):
            continue  # file vanished, is half written, or has another format

    # Entries from this tmux server are rebuilt on every save, so closed panes are forgotten.
    # Entries from an earlier server are kept: right after a reboot every pane is a plain shell,
    # and an auto-save at that moment must not wipe what is still waiting to be restored.
    running = {entry["sessionId"] for entry in live.values()}
    kept = {
        address: entry
        for address, entry in load().items()
        if entry["server"] != server and entry["sessionId"] not in running
    }

    target = map_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(".tmp")
    tmp.write_text(json.dumps({**kept, **live}, indent=1))
    tmp.replace(target)


def pane_state(address):
    """(pane pid, command, is the shell itself waiting for input) or None if there is no such pane"""
    window, _, index = address.rpartition(".")
    result = subprocess.run(
        # "=" matches the exact session name, not a prefix
        ["tmux", "list-panes", "-t", "=" + window, "-F", "#P #{pane_pid} #{pane_current_command}"],
        capture_output=True, text=True,
    )
    for line in result.stdout.splitlines():
        number, pid, command = line.split(" ", 2)
        if number == index:
            # A script run by the shell also shows up as "bash", but then the script owns the terminal.
            foreground = run("ps", "-o", "tpgid=", "-p", pid).strip()
            return int(pid), command, command in SHELLS and foreground == pid
    return None


def restore():
    server = server_id()
    deadline = time.monotonic() + SHELL_WAIT
    for address, entry in sorted(load().items()):
        state = pane_state(address)
        while state and not state[2] and state[1] != "claude" and time.monotonic() < deadline:
            time.sleep(0.2)
            state = pane_state(address)
        resume = f"claude --resume {shlex.quote(entry['sessionId'])}"
        if not state:
            print(f"skipped {address}: no such pane")
        elif not state[2]:
            print(f"skipped {address}: busy running {state[1]}")
        elif (entry["server"], entry["panePid"]) == (server, state[0]):
            print(f"skipped {address}: Claude was closed in this pane. To reopen it: {resume}")
        else:
            # C-e C-u clears anything half typed, so it is not run together with our command.
            line = f"cd {shlex.quote(entry['cwd'])} && {resume}"
            run("tmux", "send-keys", "-t", "=" + address, "C-e", "C-u", line, "Enter")
            print(f"resumed {address}: {entry['cwd']}")


if __name__ == "__main__":
    commands = {"save": save, "restore": restore}
    if len(sys.argv) != 2 or sys.argv[1] not in commands:
        sys.exit(f"usage: {sys.argv[0]} save|restore")
    commands[sys.argv[1]]()
