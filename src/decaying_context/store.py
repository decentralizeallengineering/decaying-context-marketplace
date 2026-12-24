"""Packs on disk. Text files are replaced whole, logs only grow, and readers never wait for writers."""
import json
import math
import os
import random
import re
import shutil
import subprocess
import time
from collections import defaultdict
from contextlib import contextmanager
from pathlib import Path

from .lines import digest, merge, parse

NAME = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")
DAY = 86400
FILLER = set("the a an is are was were be been very just really actually basically simply please that which would should could".split())
DEFAULTS = {"half_life_days": 7.0, "delete_after_half_lives": 4.0, "delete_below_approval": 0.5, "delete_below_demand": 0.1,
            "delete_below_confirmation": 0.1, "max_characters": 4096, "description_max_words": 10}


class PackError(Exception):
    """A request the caller can correct."""


class Busy(PackError):
    """Another writer has held a pack for longer than we wait."""


try:
    from fcntl import LOCK_EX, LOCK_NB, flock

    def hold(file):
        flock(file, LOCK_EX | LOCK_NB)
except ImportError:  # Windows
    from msvcrt import LK_NBLCK, locking

    def hold(file):
        file.seek(0)
        locking(file.fileno(), LK_NBLCK, 1)


def default_root():
    """CONTEXT_PACKS_DIR, or context_packs beside the repository's shared .git folder, so every worktree and subfolder uses one store."""
    if os.environ.get("CONTEXT_PACKS_DIR"):
        return Path(os.environ["CONTEXT_PACKS_DIR"])
    try:
        shared = subprocess.run(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"], capture_output=True, text=True, timeout=5)
        if shared.returncode == 0 and Path(shared.stdout.strip()).name == ".git":
            return Path(shared.stdout.strip()).parent / "context_packs"
    except (OSError, subprocess.TimeoutExpired):
        pass
    return Path("context_packs")


def replace_file(path, text):
    draft = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    draft.write_bytes(text.encode("utf-8"))
    os.replace(draft, path)


def percent(share):
    return int(share * 100 + 0.5)


def approval(up, down):
    return (up + 1) / (up + down + 2)


class Store:
    def __init__(self, root, clock=lambda: int(time.time()), patience=20.0):
        self.root, self.clock, self.patience = Path(root), clock, patience
        self.packs = self.root / "packs"

    # settings
    def settings(self):
        path = self.root / "settings.json"
        return {**DEFAULTS, **(json.loads(path.read_text("utf-8")) if path.exists() else {})}

    def set(self, key, value):
        if key not in DEFAULTS:
            raise PackError("unknown setting: " + key)
        try:
            new = type(DEFAULTS[key])(value)
        except ValueError:
            raise PackError("bad value: " + value)
        if not (math.isfinite(new) and new >= 0) or (new == 0 and key == "half_life_days") or (isinstance(new, int) and new < 1):
            raise PackError("bad value: " + value)
        self.root.mkdir(parents=True, exist_ok=True)
        replace_file(self.root / "settings.json", json.dumps({**self.settings(), key: new}, indent=2) + "\n")
        return new

    # reading
    def path(self, name, must_exist=True):
        if not NAME.fullmatch(name):
            raise PackError("bad name: " + name)
        if must_exist and not (self.packs / name).is_dir():
            raise PackError("no pack: " + name)
        return self.packs / name

    def names(self):
        return sorted(p.name for p in self.packs.iterdir() if p.is_dir() and NAME.fullmatch(p.name)) if self.packs.is_dir() else []

    def read(self, path):
        return (path / "pack.txt").read_bytes().decode("utf-8").rstrip("\n")

    def load(self, name):
        path = self.path(name)
        content = self.read(path)
        self.log(path, "events.log", ["use"])
        return content

    def directory(self):
        rows = []
        for name in self.names():
            try:
                about = (self.packs / name / "description.txt").read_text("utf-8").strip()
                rows.append(f"{name} | {about} | {percent(self.weigh(self.packs / name)['approval'])}%")
            except OSError:  # pruned while we looked
                continue
        return rows

    # writing
    @contextmanager
    def lock(self, path):
        """One writer a pack. The system holds the lock and lets it go when its process ends, however it ends. Without it nothing is written."""
        with open(self.packs / f".{path.name}.lock", "ab") as mark:  # beside the pack, and never removed: all must wait at the same file
            deadline = time.monotonic() + self.patience
            while True:
                try:
                    hold(mark)
                    break
                except (BlockingIOError, PermissionError):
                    if time.monotonic() >= deadline:
                        raise Busy(f"{path.name} is busy, nothing was written: try again")
                    time.sleep(random.uniform(0.005, 0.03))
            if not path.is_dir():
                raise FileNotFoundError(path)
            yield

    def log(self, path, name, entries):
        if entries:
            handle = os.open(path / name, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
            try:
                os.write(handle, "".join(f"{self.clock()}\t{e}\n" for e in entries).encode("utf-8"))
            finally:
                os.close(handle)

    def entries(self, path, name, fields):
        try:
            rows = [r.split("\t") for r in (path / name).read_text("utf-8").splitlines()]
        except FileNotFoundError:
            return []
        return [(int(r[0]), *(c.strip() for c in r[1:])) for r in rows if len(r) == fields and r[0].isdigit()]

    def check(self, lines):
        content, limit = "\n".join(lines).strip(), self.settings()["max_characters"]
        if not content:
            raise PackError("content empty")
        if len(content) > limit:
            raise PackError(f"content {len(content)} chars, limit {limit}")
        filler = sorted(FILLER & set(re.findall(r"[a-z']+", content.lower())))
        return content, ["filler words: " + " ".join(filler)] if filler else []

    def plan(self, lines, text):
        ops, refused, about = [], [], None
        for source in filter(None, (raw.strip() for raw in text.splitlines())):
            op = parse(source)
            if op:
                ops.append((source, op))
            else:
                refused.append(f"rejected {source} | unreadable")
        new, done, more, votes = merge(lines, [o for o in ops if o[1][0] != "t"])
        refused += more
        limit = self.settings()["description_max_words"]
        for source, (op, _, _, words) in ops:
            if op == "t":
                count = len(words.split())
                if count > limit:
                    refused.append(f"rejected {source} | description {count} words, limit {limit}")
                else:
                    about, done = " ".join(words.split()), done + 1
        return new, done, refused, votes, about

    def apply(self, name, text):
        """Run a batch of ops. Returns (applied, rejections, warnings); a rejection is an answer, not a failure."""
        path = self.path(name, must_exist=False)
        if not path.is_dir():
            made = self.create(name, path, text)
            if made:
                return made
        with self.lock(path):
            current = self.read(path)
            lines, warnings, content = current.split("\n") if current else [], [], None
            new, done, refused, votes, about = self.plan(lines, text)
            self.log(path, "events.log", ["conflict"] * len(refused))
            if done and new != lines:
                try:
                    content, warnings = self.check(new)
                except PackError as error:
                    return 0, refused + [f"rejected all | {error}"], []
            if done:
                if content is not None:
                    replace_file(path / "pack.txt", content + "\n")
                    known = {digest(t) for t in lines}
                    self.log(path, "lines.log", [f"born\t{d}" for d in dict.fromkeys(map(digest, content.split("\n"))) if d not in known])
                if about:
                    replace_file(path / "description.txt", about + "\n")
                self.log(path, "lines.log", [f"{vote}\t{d}" for vote, d in votes])
                self.log(path, "events.log", ["edit"])
        return done, refused, warnings

    def create(self, name, path, text):
        new, done, refused, _, about = self.plan([], text)
        if not about:
            return 0, refused + ["rejected all | new pack needs t DESCRIPTION"], []
        try:
            content, warnings = self.check(new)
        except PackError as error:
            return 0, refused + [f"rejected all | {error}"], []
        draft = self.packs / f".new-{name}-{os.getpid()}"
        draft.mkdir(parents=True, exist_ok=True)
        replace_file(draft / "pack.txt", content + "\n")
        replace_file(draft / "description.txt", about + "\n")
        self.log(draft, "events.log", ["create"])
        self.log(draft, "lines.log", [f"born\t{digest(t)}" for t in content.split("\n")])
        try:
            os.rename(draft, path)
        except OSError:
            shutil.rmtree(draft, ignore_errors=True)
            if path.is_dir():
                return None  # another agent made it first: edit theirs
            raise
        return done, refused, warnings

    # decay
    def weigh(self, path, without=()):
        """What a pack and its lines are worth now. Every vote and every load halves in weight each half-life."""
        now, half = self.clock(), self.settings()["half_life_days"] * DAY
        events = self.entries(path, "events.log", 2)
        made = min((t for t, kind in events if kind == "create"), default=now)
        seen = defaultdict(list)
        for t, kind, mark in self.entries(path, "lines.log", 3):
            seen[kind, mark].append(t)
        weight = lambda times: sum(0.5 ** ((now - t) / half) for t in times)
        lines = {}
        for mark in dict.fromkeys(digest(t) for t in self.read(path).split("\n")):
            if mark not in without:
                up, down = weight(seen["up", mark]), weight(seen["down", mark])
                lines[mark] = {"up": up, "down": down, "age": now - min(seen["born", mark], default=made), "approval": approval(up, down)}
        up, down = sum(v["up"] for v in lines.values()), sum(v["down"] for v in lines.values())
        return {"lines": lines, "age": now - made, "approval": approval(up, down), "demand": weight([t for t, kind in events if kind == "use"])}

    def prune(self, dry_run=False):
        """Remove lines nobody confirms any more, then packs nobody loads."""
        rules = self.settings()
        old, report = rules["delete_after_half_lives"] * rules["half_life_days"] * DAY, []
        for name in self.names():
            path = self.packs / name
            with self.lock(path):
                doomed = {}
                for mark, line in self.weigh(path)["lines"].items():
                    if line["age"] >= old and line["approval"] < rules["delete_below_approval"]:
                        doomed[mark] = f"approval {percent(line['approval'])}%"
                    elif line["age"] >= old and line["up"] < rules["delete_below_confirmation"]:
                        doomed[mark] = f"confirmation {line['up']:.3f}"
                report += [f"{name} line {mark} {why}" for mark, why in doomed.items()]
                pack = self.weigh(path, without=doomed)
                if doomed and not dry_run:
                    kept = [t for t in self.read(path).split("\n") if digest(t) not in doomed]
                    replace_file(path / "pack.txt", "".join(t + "\n" for t in kept))
                    if (path / "lines.log").exists():
                        log = (path / "lines.log").read_text("utf-8").splitlines()
                        replace_file(path / "lines.log", "".join(r + "\n" for r in log if r.split("\t")[-1] not in doomed))
                if pack["age"] < old:
                    continue
                if not pack["lines"]:
                    report.append(f"{name} no lines left")
                elif pack["approval"] < rules["delete_below_approval"]:
                    report.append(f"{name} approval {percent(pack['approval'])}%")
                elif pack["demand"] < rules["delete_below_demand"]:
                    report.append(f"{name} demand {pack['demand']:.3f}")
                else:
                    continue
                if not dry_run:
                    shutil.rmtree(path)
        return report
