"""python3 table.py 48-pairs.csv: the numbers of the README's table, from one row for each try.

Compared are pairs: the same task and the same try number, with packs and without. The saving is the typical share per task (the mean of the
logarithms), so that one huge task does not decide. The 95% range counts tasks and learning series as what varies by itself, not tries: the tries
of one task are alike, and so are all tries that stand on one learning series (two-way clustered, Student's t)."""
import csv
import math
import statistics
import sys
from collections import defaultdict


def interval(values):
    """{(project, task, try): number} -> the mean and its 95% range."""
    middle, groups = statistics.fmean(values.values()), []
    for key in (lambda k: k[:2], lambda k: (k[0], k[2]), lambda k: k):  # tasks, learning series, tries
        sums = defaultdict(float)
        for k, value in values.items():
            sums[key(k)] += value - middle
        g = len(sums)
        groups.append((g, sum(x * x for x in sums.values()) / len(values) ** 2 * g / (g - 1)))
    (tasks, by_task), (series, by_series), (_, by_try) = groups
    free, z = min(tasks, series) - 1, 1.96
    student = z + (z ** 3 + z) / (4 * free) + (5 * z ** 5 + 16 * z ** 3 + 3 * z) / (96 * free ** 2)
    spread = student * math.sqrt(max(by_task, by_series, by_task + by_series - by_try))
    return middle, middle - spread, middle + spread


with open(sys.argv[1], newline="") as file:
    rows = [{k: v if k in ("project", "task", "arm") else float(v) for k, v in row.items()} for row in csv.DictReader(file)]
for row in rows:  # what the server had to read anew, not from its cache
    row.update(new=row["read"] - row["cached"], learn_new=row["learn_read"] - row["learn_cached"])
arms = {arm: {(r["project"], r["task"], r["try"]): r for r in rows if r["arm"] == arm} for arm in ("with", "without")}
pairs = sorted(arms["with"].keys() & arms["without"].keys())
print(f"{len(pairs)} pairs, {len({k[:2] for k in pairs})} tasks, {len({(k[0], k[2]) for k in pairs})} learning series")
print("passed: " + ", ".join(f"{sum(tries[k]['passed'] for k in pairs):.0f} {arm}" for arm, tries in arms.items()))
for name, fields in (("model calls", ["calls"]), ("tokens, learning included", ["read", "written", "learn_read", "learn_written"]), ("tokens newly read and written", ["new", "written", "learn_new", "learn_written"]), ("seconds", ["seconds"])):
    value = {arm: {k: sum(tries[k][f] for f in fields) for k in pairs} for arm, tries in arms.items()}
    saved, low, high = (100 * (1 - math.exp(-x)) for x in interval({k: math.log(value["without"][k] / value["with"][k]) for k in pairs}))
    means = " and ".join(f"{statistics.fmean(v.values()):,.1f} {arm}" for arm, v in value.items())
    print(f"{name}: {means}; {saved:.1f}% fewer with packs, range {low:.1f} to {high:.1f}")
