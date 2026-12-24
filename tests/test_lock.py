"""No fact is lost and none stands twice, whatever happens to a writer."""
import multiprocessing
import os
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from decaying_context.store import Busy, Store
from test_packs import SRC, packs  # noqa: F401, the fixture

HOLD = """
import sys, time
from decaying_context.store import Store
store = Store(sys.argv[1])
with store.lock(store.path("tests")):
    print("held", flush=True)
    time.sleep(60)
"""


@pytest.fixture
def holder(packs, tmp_path):
    root = str(tmp_path / "store")
    process = subprocess.Popen([sys.executable, "-c", HOLD, root], env={**os.environ, "PYTHONPATH": SRC}, stdout=subprocess.PIPE, text=True)
    assert process.stdout.readline() == "held\n"
    yield process, root
    process.kill()
    process.wait()


def test_twenty_write_behind_a_killed_writer_and_nothing_is_lost(packs, holder):
    process, _ = holder
    with ThreadPoolExecutor(20) as pool:
        said = [pool.submit(packs, "apply", "tests", "-", stdin=f"a port {5000 + n} is taken") for n in range(20)]
        time.sleep(0.5)
        assert "is taken" not in packs("directory") and not any(s.done() for s in said)
        process.kill()
        assert {s.result() for s in said} == {"applied 1, rejected 0\n"}
    assert packs("load", "tests").count("is taken") == 20


def write(root, n, start, said):
    store = Store(root)
    start.wait()
    said.put(store.apply("tests", f"a port {5000 + n} is taken")[0])


def test_twenty_at_the_same_instant_behind_a_leftover_lock(packs, tmp_path):
    """An older version left write.lock behind when it was killed, and all who waited then went on without a lock."""
    store, begin = Store(tmp_path / "store"), multiprocessing.get_context("spawn")
    (store.path("tests") / "write.lock").touch()
    start, said = begin.Barrier(20), begin.Queue()
    writers = [begin.Process(target=write, args=(tmp_path / "store", n, start, said)) for n in range(20)]
    [w.start() for w in writers], [w.join() for w in writers]
    assert [said.get() for _ in writers] == [1] * 20
    assert packs("load", "tests").count("is taken") == 20


def test_who_cannot_get_the_lock_says_so_and_writes_nothing(holder):
    _, root = holder
    store = Store(root, patience=0.2)
    before = store.read(store.path("tests"))
    with pytest.raises(Busy):
        store.apply("tests", "a port 5001 is taken")
    assert store.read(store.path("tests")) == before and store.load("tests") == before


def test_the_same_fact_twenty_times_stands_once(packs):
    said = []
    writers = [threading.Thread(target=lambda: said.append(packs("apply", "tests", "-", stdin="a port 5001 is taken\na Port 5001 is taken."))) for _ in range(20)]
    [w.start() for w in writers], [w.join() for w in writers]
    assert packs("load", "tests").lower().count("port 5001") == 1
    assert sum("applied 1, rejected 1\nknown already: " in s for s in said) == 1 and sum("applied 0, rejected 2\n" in s for s in said) == 19


def test_a_line_may_move_in_one_batch(packs):
    number, mark, text = packs("load", "tests").splitlines()[1].split(" ", 2)
    assert packs("apply", "tests", "-", stdin=f"d {number} {mark}\na {text}") == "applied 2, rejected 0\n"
    assert packs("load", "tests").count(text) == 1
