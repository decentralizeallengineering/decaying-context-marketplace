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

READERS = re.compile(r"(?:^|[|;&(]\s*|\bxargs\s+)(?:cat|head|tail|nl|less|sed\s+-n|grep|rg|awk|wc)\b([^|;&<>]*)")
WRITERS = re.compile(r"(?:>>?|\btee(?:\s+-a)?|\bsed\s+-i\S*|\b(?:mv|cp|git\s+checkout|git\s+restore|patch)\b)([^|;&<>]*)")
FILE = re.compile(r"(?<![\w$*{])(?:~?/|\.{1,2}/)?(?:[\w.@+-]+/)*[\w@+-][\w.@+-]*\.[A-Za-z][A-Za-z0-9]{0,5}(?![\w/*])")
EDITS = {"Edit", "Write", "NotebookEdit", "MultiEdit"}


def touched(tool, data, cwd):
    """(files read, files written) by one tool call. Shell commands are read by pattern: odd quoting or a script can hide a file."""
    path = data.get("file_path") or data.get("notebook_path")
    if tool == "Read" or tool in EDITS:
        one = {os.path.normpath(path)} if path else set()
        return (one, set()) if tool == "Read" else (set(), one)
    if tool != "Bash":
        return set(), set()
    plain = re.sub(r"'[^']*'|\"[^\"]*\"", " ", data.get("command", ""))
    return tuple({os.path.normpath(os.path.join(cwd, os.path.expanduser(name))) for part in pattern.findall(plain) for name in FILE.findall(part)} for pattern in (READERS, WRITERS))


def walk(path):
    """Yield (time, files read, files written, is an edit) for each tool call of one transcript."""
    with open(path, encoding="utf-8", errors="replace") as handle:
        for raw in handle:
            if '"tool_use"' not in raw:
                continue
            try:
                record = json.loads(raw)
                parts = record["message"]["content"]
            except (ValueError, KeyError, TypeError):
                continue
            for part in parts if isinstance(parts, list) else []:
                if isinstance(part, dict) and part.get("type") == "tool_use":
                    yield record.get("timestamp", ""), *touched(part["name"], part.get("input") or {}, record.get("cwd") or "/"), part["name"] in EDITS


def measure(root, days=None):
    projects, oldest = defaultdict(list), time.time() - days * 86400 if days else 0
    agents, before = 0, []
    for number, path in enumerate(Path(root).glob("*/**/*.jsonl")):
        if path.stat().st_mtime < oldest:
            continue
        spawned, first_edit, mine = "subagents" in path.parts, None, projects[path.relative_to(root).parts[0]]
        for calls, (at, read, written, edit) in enumerate(walk(path)):
            mine.append((at, number, spawned, read, written))
            first_edit = calls if edit and first_edit is None else first_edit
        agents += spawned
        before += [first_edit] if spawned and first_edit is not None else []
    count, hot = Counter(), Counter()
    for calls in projects.values():
        readers, fresh = defaultdict(set), {}  # who opened a file; whether it was written since anyone last did
        for _, agent, spawned, read, written in sorted(calls, key=lambda call: call[:2]):
            for name in read:
                if agent not in readers[name] and spawned:
                    count["opened"] += 1
                    hot[name] += 1
                    if readers[name]:
                        count["changed" if fresh.get(name) else "unchanged"] += 1
                readers[name].add(agent)
                fresh[name] = False
            for name in written:
                fresh[name] = True
    return {"subagents": agents, "opened": count["opened"], "again_unchanged": count["unchanged"], "again_changed": count["changed"],
            "calls_before_first_edit": statistics.median(before) if before else None, "editing_subagents": len(before), "hot": hot}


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
