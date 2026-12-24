"""packs trail: how much of what your subagents read an earlier agent of the same project had already read, unchanged.

Reads Claude Code transcripts on this machine and prints counts. Nothing is sent anywhere and no file content is shown.
A file counts once per agent, however often that agent opened it. A file somebody wrote to since the last agent read it is counted apart,
because reading it again was right."""
import argparse
import json
import os
import re
import statistics
import time
from collections import Counter, defaultdict
from pathlib import Path

READERS = re.compile(r"(?:^\s*|\bxargs\s+)(?:cat|head|tail|nl|less|sed\s+-n|grep|rg|awk|wc)\b([^<>]*)")
WRITERS = re.compile(r"(?:>>?|\btee(?:\s+-a)?|\bsed\s+-i\S*|\b(?:mv|cp|git\s+checkout|git\s+restore|patch)\b)([^<>]*)")
BY_SHELL = re.compile(r"\s*(?:sed\s+-i|(?:cat|tee)\b.*<<)")  # changes a file in place, or writes the text that follows into one
FILE = re.compile(r"(?<!\S)(?:~?/|\.{1,2}/)?(?:[\w.@+-]+/)*[\w@+-][\w.@+-]*\.[A-Za-z][A-Za-z0-9]{0,5}(?![^\s`])")
HEREDOC = re.compile(r"(?<!<)<<-?[ \t]*(['\"]?)(\w+)\1([^\n]*)\n(?:.*?\n)??[ \t]*\2[ \t]*(?=\n|$)", re.S)
FOLDER = re.compile(r"(\bcd\s+)(['\"])([\w./@+-]+)\2")
HIDDEN = re.compile(r"'[^']*'|\"(?:\\.|[^\"\\])*\"|(?<!\S)#[^\n]*", re.S)
EDITS = {"Edit", "Write", "NotebookEdit", "MultiEdit"}


def spelled(path):
    """One name for one file: on Windows the shell says /c/proj for what the other tools call C:\\proj."""
    if os.name == "nt":
        path = re.sub(r"^/([A-Za-z])(?:/|$)", r"\1:/", path)
        path = path[0].upper() + path[1:] if path[1:2] == ":" else path
    return path


def touched(tool, data, cwd):
    """(files read, files written, is an edit) of one tool call. Shell commands are read by pattern: a name that is not plain is left out."""
    path = data.get("file_path") or data.get("notebook_path")
    if tool == "Read" or tool in EDITS:
        one = {os.path.normpath(spelled(path))} if path else set()
        return (one, set(), False) if tool == "Read" else (set(), one, True)
    files, edit, outer, cwd = (set(), set()), False, [], spelled(cwd)
    if tool != "Bash":
        return *files, edit
    plain = HIDDEN.sub("$", FOLDER.sub(r"\1\3", HEREDOC.sub(r"<<\3", data.get("command", "").replace("\\\n", " "))))
    for part in re.split(r"([()])|[|;&\n]", plain):
        if part == "(":
            outer.append(cwd)
        elif part == ")":
            cwd = outer.pop() if outer else cwd
        elif go := re.match(r"\s*cd(?:\s+(\S+)|\s*$)", part or ""):
            to = spelled(os.path.expanduser(go[1] or "~"))
            cwd = None if re.search(r"[$*?`{]|^-", to) else os.path.join(cwd or "", to) if cwd or os.path.isabs(to) else None
        elif part:
            for found, pattern in zip(files, (READERS, WRITERS)):
                names = [spelled(os.path.expanduser(name)) for text in pattern.findall(part) for name in FILE.findall(text)]
                found.update(os.path.normpath(os.path.join(cwd or "/", name)) for name in names if cwd or os.path.isabs(name))
            edit = edit or bool(names and BY_SHELL.match(part))  # names: those written, the last of the two
    return *files, edit


def walk(path):
    """Yield (time, id, files read, files written, is an edit) for each tool call of one transcript.
    Records without a time (`api-request-blob`) are copies of what was sent: the call itself has a record of its own."""
    with open(path, encoding="utf-8", errors="replace") as handle:
        for raw in handle:
            if '"tool_use"' not in raw:
                continue
            try:
                record = json.loads(raw)
                at, parts = record["timestamp"], record["message"]["content"]
            except (ValueError, KeyError, TypeError):
                continue
            for part in parts if isinstance(parts, list) else []:
                if isinstance(part, dict) and part.get("type") == "tool_use":
                    read, written, edit = touched(part["name"], part.get("input") or {}, record.get("cwd") or "/")
                    yield at, part.get("id"), tuple(sorted(read)), tuple(sorted(written)), edit


def measure(root, days=None):
    calls, oldest, agents = [], time.time() - days * 86400 if days else 0, 0
    for path in sorted(Path(root).glob("*/**/*.jsonl")):
        if path.stat().st_mtime >= oldest:
            spawned = "subagents" in path.parts
            agents += spawned
            calls += [(at, spawned, path, *call) for at, *call in walk(path)]
    count, hot, seen, done, before = Counter(), Counter(), set(), Counter(), {}
    readers, fresh = defaultdict(set), {}  # who opened a file; whether it was written since anyone last did
    # resumed, compacted and forked sessions repeat calls: the earliest record counts, and at the same time the lead's
    for _, spawned, agent, call, read, written, edit in sorted(calls, key=lambda call: call[:3]):
        if call in seen:
            continue
        seen.update({call} if call else ())
        if edit and spawned:
            before.setdefault(agent, done[agent])
        done[agent] += 1
        project = agent.relative_to(root).parts[0]
        for name in read:
            file = project, name
            if agent not in readers[file] and spawned:
                count["opened"] += 1
                hot[name] += 1
                if readers[file]:
                    count["changed" if fresh.get(file) else "unchanged"] += 1
            readers[file].add(agent)
            fresh[file] = False
        for name in written:
            fresh[project, name] = True
    return {"subagents": agents, "opened": count["opened"], "again_unchanged": count["unchanged"], "again_changed": count["changed"],
            "calls_before_first_edit": statistics.median(before.values()) if before else None, "editing_subagents": len(before), "hot": hot}


def main(argv):
    ask = argparse.ArgumentParser(prog="packs trail", description=__doc__.split("\n")[0])
    ask.add_argument("--root", default=os.path.expanduser("~/.claude/projects"))
    ask.add_argument("--days", type=float)
    ask.add_argument("--top", type=int, default=10, help="how many of the most opened files to name")
    ask = ask.parse_args(argv)
    got = measure(ask.root, ask.days)
    share = lambda n: f"{n} ({n / max(got['opened'], 1):.0%})"
    print(f"{got['subagents']} subagents opened {got['opened']} files (each file once per agent)")
    print(f"{share(got['again_unchanged'])} an earlier agent had already opened, and nobody had written to them since")
    print(f"{share(got['again_changed'])} an earlier agent had already opened, but they had changed")
    if got["editing_subagents"]:
        print(f"{got['calls_before_first_edit']:g} tool calls before the first edit (median of {got['editing_subagents']} subagents that edited)")
    for name, count in [(n, c) for n, c in got["hot"].most_common(ask.top) if c > 1]:
        print(f"{count:6} agents opened {name}")
