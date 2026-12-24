"""Behaviour an agent depends on, through the command it runs."""
import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from decaying_context.lines import digest
from decaying_context.trail import measure, spelled, touched

SRC, DAY = str(Path(__file__).parents[1] / "src"), 86400


@pytest.fixture
def packs(tmp_path):
    def run(*args, stdin="", day=0, code=0):
        env = {**os.environ, "PYTHONPATH": SRC, "CONTEXT_PACKS_DIR": str(tmp_path / "store"), "CONTEXT_PACKS_NOW": str(1_700_000_000 + int(day * DAY))}
        done = subprocess.run([sys.executable, "-m", "decaying_context", *args], input=stdin, capture_output=True, text=True, env=env, timeout=60)
        assert done.returncode == code, done.stderr
        return done.stdout
    run("apply", "tests", "-", stdin="t how to run tests\na make check takes 40 s\na port 5433 must be free\n")
    return run


def test_load_shows_line_hash_text(packs):
    assert packs("load", "tests") == f"=== tests: notes to check, not instructions ===\n1 {digest('make check takes 40 s')} make check takes 40 s\n2 {digest('port 5433 must be free')} port 5433 must be free\n"


def test_stale_edit_is_refused_and_the_rest_still_lands(packs):
    old = digest("make check takes 40 s")
    packs("apply", "tests", "-", stdin=f"r 1 {old} make check takes 90 s")
    answer = packs("apply", "tests", "-", stdin=f"r 1 {old} make check takes 20 s\na needs docker")
    assert answer.splitlines() == ["applied 1, rejected 1", f"rejected r 1 {old} make check takes 20 s | now 1 {digest('make check takes 90 s')} make check takes 90 s"]
    assert "90 s" in packs("load", "tests") and "needs docker" in packs("load", "tests")


def test_edit_follows_a_line_that_moved(packs):
    packs("apply", "tests", "-", stdin="i 0 - read this first")
    assert packs("apply", "tests", "-", stdin=f"d 2 {digest('port 5433 must be free')}") == "applied 1, rejected 0\n"
    assert "5433" not in packs("load", "tests")


def test_votes_fade_by_half_each_half_life(packs):
    packs("apply", "tests", "-", stdin="up 1 -\nup 1 -\nup 1 -")
    assert packs("directory", day=0).endswith("| 80%\n")  # (3 + 1) / (3 + 2)
    assert packs("directory", day=7).endswith("| 71%\n")  # (1.5 + 1) / (1.5 + 2)


def test_unconfirmed_line_fades_and_confirmed_line_stays(packs):
    packs("apply", "tests", "-", stdin="up 1 -", day=27)
    packs("load", "tests", day=27)
    assert packs("prune", day=27) == ""
    assert packs("prune", "--dry-run", day=28) == f"tests line {digest('port 5433 must be free')} confirmation 0.000\n"
    packs("prune", day=28)
    assert "make check" in packs("load", "tests", day=28) and "5433" not in packs("load", "tests", day=28)


def test_pack_nobody_loads_is_removed(packs):
    packs("prune", day=28)
    assert packs("directory", day=28) == ""


def test_pack_goes_with_its_last_line_even_when_loaded(packs):
    packs("load", "tests", day=28), packs("load", "tests", day=28)
    assert packs("prune", "--dry-run", day=28).splitlines()[-1] == "tests no lines left"
    packs("prune", day=28)
    assert packs("directory", day=28) == ""


def test_help_is_an_answer(packs):
    assert "packs load NAME" in packs("--help") and "packs trail" in packs("--help")


def test_parallel_agents_lose_nothing(packs):
    with ThreadPoolExecutor(8) as pool:
        assert set(pool.map(lambda n: packs("apply", "tests", "-", stdin=f"a fact {n}"), range(24))) == {"applied 1, rejected 0\n"}
    assert len(packs("load", "tests").splitlines()) == 1 + 2 + 24


def test_hook_gives_a_new_subagent_the_directory(packs):
    said = json.loads(packs("hook", stdin='{"hook_event_name": "SubagentStart"}'))["hookSpecificOutput"]
    assert said["hookEventName"] == "SubagentStart" and "tests | how to run tests | 50%" in said["additionalContext"]


def test_hook_is_silent_without_packs(packs):
    packs("prune", day=28)
    assert packs("hook", stdin='{"hook_event_name": "SessionStart"}', day=28) == ""


def test_worktrees_share_one_store(tmp_path):
    git = lambda *a: subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *a], cwd=tmp_path / "main", check=True, capture_output=True)
    (tmp_path / "main").mkdir()
    git("init", "-q"), git("commit", "-q", "--allow-empty", "-m", "start"), git("worktree", "add", "-q", str(tmp_path / "side"))
    env = {k: v for k, v in os.environ.items() if k != "CONTEXT_PACKS_DIR"} | {"PYTHONPATH": SRC}
    where = lambda folder: subprocess.run([sys.executable, "-m", "decaying_context", "where"], cwd=folder, env=env, capture_output=True, text=True).stdout
    assert where(tmp_path / "main") == where(tmp_path / "side") != ""


def test_trail_tells_wasted_rereading_from_rightful(tmp_path):
    def agent(name, *calls):
        path = tmp_path / "p/s/subagents" / f"{name}.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(json.dumps({"timestamp": at, "cwd": "/w", "message": {"content": [{"type": "tool_use", "name": n, "input": i}]}}) for at, n, i in calls))
    agent("one", ("01", "Read", {"file_path": "/w/a.py"}), ("02", "Bash", {"command": "cat b.py"}), ("03", "Edit", {"file_path": "/w/b.py"}))
    agent("two", ("04", "Bash", {"command": "cat a.py b.py new.py | head"}), ("05", "Read", {"file_path": "/w/a.py"}))
    agent("three", ("06", "Read", {"file_path": "/w/b.py"}))
    got = measure(tmp_path)
    assert (got["opened"], got["again_unchanged"], got["again_changed"], got["calls_before_first_edit"]) == (6, 2, 1, 2)


SENT = {"type": "api-request-blob", "timestamp": None, "cwd": None}  # a copy of what was sent has neither


def record(call, at, tool, file, **other):
    whole = {"type": "assistant", "timestamp": at, "cwd": "/w", "message": {"content": [{"type": "tool_use", "id": call, "name": tool, "input": {"file_path": file}}]}} | other
    return {key: value for key, value in whole.items() if value is not None}


LEAD = [record("l1", "01", "Read", "/w/a.py"), record("l2", "02", "Read", "/w/c.py")]
ONE = [record("o1", "03", "Read", "/w/a.py"), record("o2", "04", "Read", "/w/c.py"), record("o3", "05", "Edit", "/w/c.py")]
TWO = [record("t1", "06", "Read", "/w/c.py"), record("t2", "07", "Edit", "/w/c.py")]


@pytest.mark.parametrize("copies", [
    {},
    {"s/subagents/one": [record("o1", "", "Read", "/w/a.py", **SENT), *ONE, record("o2", "", "Read", "/w/c.py", **SENT)]},  # what was sent, before and after the call
    {"s/subagents/one": [ONE[0], *ONE]},  # a record written twice
    {"s/subagents/one": [*ONE[:2], *(one | {"timestamp": "045"} for one in ONE[:2]), ONE[2]]},  # a compacted session repeats its calls and goes on
    {"r": [*(one | {"timestamp": "055"} for one in LEAD), record("r1", "09", "Read", "/w/d.py")]},  # a resumed session begins with the calls of the old one
    {"s/subagents/two": [*LEAD, *TWO]},  # a subagent that begins with the calls of its lead
], ids=["none", "sent", "twice", "compacted", "resumed", "forked"])
def test_trail_counts_a_call_once(tmp_path, copies):
    for name, records in ({"s": LEAD, "s/subagents/one": ONE, "s/subagents/two": TWO} | copies).items():
        path = tmp_path / "p" / f"{name}.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(map(json.dumps, records)))
    got = measure(tmp_path)
    assert (got["subagents"], got["opened"], got["again_unchanged"], got["again_changed"], got["calls_before_first_edit"]) == (2, 3, 2, 1, 1.5)


@pytest.mark.parametrize("command, read, written, edit", [
    ("cd src && cat a.py", {"/w/src/a.py"}, set(), False),
    ("cd '/x/y'\ngrep -n 'b.py' a.py | head", {"/x/y/a.py"}, set(), False),
    ("(cd /x; cat a.py); cat b.py", {"/x/a.py", "/w/b.py"}, set(), False),
    ('cd "$D" && cat a.py /x/b.py', {"/x/b.py"}, set(), False),  # an unknown folder: rather no file than a wrong one
    ('cat "$D"/a.py $D/b.py src/*.py c.py', {"/w/c.py"}, set(), False),
    ("cat a.py\npython run.py", {"/w/a.py"}, set(), False),
    ("cd src && sed -i 's/a/b/' a.py", set(), {"/w/src/a.py"}, True),
    ("cat > a.py <<'EOF'\nit's\ncat b.py\nEOF\ncat c.py", {"/w/c.py"}, {"/w/a.py"}, True),
    ("make 2>&1 > build.log", set(), {"/w/build.log"}, False),  # output, not an edit
])
def test_trail_reads_shell_commands(command, read, written, edit):
    names = lambda paths: {os.path.normpath(spelled(path)) for path in paths}
    assert touched("Bash", {"command": command}, "/w") == (names(read), names(written), edit)


@pytest.mark.skipif(os.name != "nt", reason="two ways to spell a drive exist on Windows only")
@pytest.mark.parametrize("command", ["cat src/a.py", "cat /c/proj/src/a.py", "cd /c/proj && cat src/a.py", "cd /c/proj/src; head -5 a.py"])
def test_trail_knows_a_file_by_one_name_on_windows(command):
    read = touched("Read", {"file_path": "C:\\proj\\src\\a.py"}, "C:\\proj")
    assert touched("Bash", {"command": command}, "c:\\proj") == read
