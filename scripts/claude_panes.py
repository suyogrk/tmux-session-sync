#!/usr/bin/env python3
"""Remember which Claude Code conversation runs in each tmux pane.

save     record pane -> conversation (tmux-resurrect runs this after every save)
restore  type `claude --resume <id>` into each recorded pane that is an idle shell
"""
import json
import os
import re
import shlex
import subprocess
import sys
import time
from collections import namedtuple
from pathlib import Path

DATA = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
CLAUDE = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
SHELLS = {"bash", "zsh", "fish", "sh", "dash", "ksh"}
SHELL_WAIT = 15  # seconds to let shells finish their startup files after a restore

Pane = namedtuple("Pane", "id pid state command")
# state is why a pane must not be typed into, or "ok". With synchronize-panes on, tmux would
# copy our keys to every pane in the window; in copy mode they would be read as commands.
PANE_FORMAT = (
    "#{pane_id} #{pane_pid} "
    "#{?pane_dead,dead,#{?pane_in_mode,in copy mode,#{?pane_synchronized,synchronized,ok}}}\n"
    "#{pane_current_command}\n#S:#I.#P"
)


def run(*args):
    return subprocess.run(args, capture_output=True, text=True, check=True).stdout


def processes():
    """pid -> (parent pid, command name)"""
    table = {}
    for line in run("ps", "-axo", "pid=,ppid=,comm=").splitlines():
        pid, ppid, *comm = line.split(None, 2)  # a process can have an empty name
        table[int(pid)] = (int(ppid), os.path.basename("".join(comm)))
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


def valid(entry):
    """Entries end up typed into a shell, so refuse anything that quoting cannot make safe."""
    return (
        isinstance(entry, dict)
        and isinstance(entry.get("server"), str)
        and isinstance(entry.get("panePid"), int)
        # not an option such as --flag
        and isinstance(entry.get("sessionId"), str)
        and re.fullmatch(r"[A-Za-z0-9][\w-]*", entry["sessionId"]) is not None
        and isinstance(entry.get("cwd"), str)
        # The shell's line editor obeys control characters even inside quotes: a folder named
        # "x<Ctrl-U>command" would run that command. Backslashes break out of quotes in fish.
        and not re.search(r"[\\\x00-\x1f\x7f-\x9f]", entry["cwd"])
    )


def load():
    try:
        entries = json.loads(map_path().read_text())
    except (FileNotFoundError, ValueError):
        return {}  # a damaged file must not block every later save
    if not isinstance(entries, dict):
        return {}
    return {address: entry for address, entry in entries.items() if valid(entry)}


def list_panes():
    """address (session:window.pane) -> Pane"""
    panes = {}
    lines = iter(run("tmux", "list-panes", "-a", "-F", PANE_FORMAT).split("\n"))
    for ids, command, address in zip(lines, lines, lines):
        pane_id, pid, state = ids.split(" ", 2)
        panes[address] = Pane(pane_id, int(pid), state, command)
    return panes


def live_entries(server):
    """address -> entry for every Claude running in a pane right now"""
    panes = {pane.pid: address for address, pane in list_panes().items()}
    procs = processes()
    live = {}
    for path in (CLAUDE / "sessions").glob("*.json"):
        try:
            session = json.loads(path.read_text())
            owner = owning_pane(session["pid"], procs, panes)
            if owner:
                pane_pid, address = owner
                entry = {
                    "sessionId": session["sessionId"],
                    "cwd": session["cwd"],
                    "server": server,
                    "panePid": pane_pid,
                }
                if valid(entry):
                    live[address] = entry
        except (OSError, ValueError, KeyError, TypeError):
            continue  # file vanished, is half written, or has another format
    return live


def save():
    server = server_id()
    live = live_entries(server)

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
    tmp = target.with_suffix(f".{os.getpid()}.tmp")  # a manual save can overlap an auto-save
    tmp.write_text(json.dumps({**kept, **live}, indent=1))
    tmp.replace(target)


def shell_age(pane):
    """"new" or "old" if the pane's own shell is waiting for input, else None"""
    if pane.command not in SHELLS:
        return None
    foreground, age = run("ps", "-o", "tpgid=,etime=", "-p", str(pane.pid)).split()
    if int(foreground) != pane.pid:
        return None  # a script run by the shell also shows up as "bash", but it owns the terminal
    return "new" if age.startswith("00:0") else "old"  # under 10 seconds


def try_resume(address, entry, pane, server):
    """What happened, or None if the pane is busy and worth another look."""
    resume = f"claude --resume {shlex.quote(entry['sessionId'])}"
    if not pane:
        return "skipped: no such pane"
    if pane.state != "ok":
        return f"skipped: pane is {pane.state}"
    if pane.command == "claude":
        return "skipped: Claude is already running"
    age = shell_age(pane)
    if not age:
        if pane.id == os.environ.get("TMUX_PANE"):
            return f"skipped: you are in this pane. To resume here: {resume}"
        return None
    if (entry["server"], entry["panePid"]) == (server, pane.pid):
        return f"skipped: Claude was closed in this pane. To reopen it: {resume}"
    # Clear anything half typed, so it is not run together with our command. Only C-c also cancels
    # an unfinished multi-line command, but in a new shell it could interrupt the startup files.
    # The pane id is exact; a session:window target would also match window names.
    if age == "old":
        run("tmux", "send-keys", "-t", pane.id, "C-c")
        time.sleep(0.2)  # the terminal drops input that arrives together with C-c
    line = f"cd {shlex.quote(entry['cwd'])} && {resume}"
    run("tmux", "send-keys", "-t", pane.id, "C-e", "C-u", line, "Enter")
    return f"resumed: {entry['cwd']}"


def restore():
    server = server_id()
    running = {entry["sessionId"] for entry in live_entries(server).values()}
    pending = {address: entry for address, entry in load().items() if entry["sessionId"] not in running}
    deadline = time.monotonic() + SHELL_WAIT
    while pending:
        last_try = time.monotonic() > deadline
        panes = list_panes()
        for address, entry in sorted(pending.items()):
            try:
                result = try_resume(address, entry, panes.get(address), server)
            except (subprocess.CalledProcessError, ValueError) as error:
                result = f"skipped: {error}"  # e.g. the pane just closed; carry on with the rest
            if result is None and last_try:
                result = f"skipped: busy running {panes[address].command}"
            if result:
                print(f"{address} {result}")
                del pending[address]
        if pending:
            time.sleep(0.2)


if __name__ == "__main__":
    commands = {"save": save, "restore": restore}
    if len(sys.argv) != 2 or sys.argv[1] not in commands:
        sys.exit(f"usage: {sys.argv[0]} save|restore")
    os.umask(0o077)  # the map lists folders and conversations: keep it private to this user
    commands[sys.argv[1]]()
