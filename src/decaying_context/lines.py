"""The edit language: every op names a line by number and by hash, so a stale edit is caught instead of landing on the wrong line."""
import hashlib
import re

DIGEST = re.compile(r"[0-9a-f]{4}|-")


def same(one, other):
    plain = lambda text: " ".join(text.split()).rstrip(".").casefold()
    return plain(one) == plain(other)


def digest(text):
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:4]


def numbered(content):
    return "\n".join(f"{n} {digest(t)} {t}" for n, t in enumerate(content.split("\n"), 1)) if content else ""


def parse(source):
    """One op as (op, line number, hash, text), or None when it cannot be read."""
    op, _, rest = source.partition(" ")
    rest = rest.strip()
    if op in ("a", "t"):
        return (op, 0, "-", rest) if rest else None
    want = {"r": 3, "i": 3, "d": 2, "up": 2, "down": 2}.get(op)
    fields = rest.split(None, 2) if want == 3 else rest.split()
    if want is None or len(fields) != want:
        return None
    number, mark = fields[0], fields[1]
    if not (number.isascii() and number.isdigit() and len(number) < 10 and DIGEST.fullmatch(mark)) or (int(number) == 0 and op != "i"):
        return None
    return op, int(number), mark, fields[2] if want == 3 else ""


def find(lines, number, mark):
    """Index of the line an op means. A line that moved is followed only when its hash is unique."""
    if number == 0:
        return -1 if mark == "-" else None
    if number <= len(lines) and mark in ("-", digest(lines[number - 1])):
        return number - 1
    same = [i for i, t in enumerate(lines) if digest(t) == mark]
    return same[0] if len(same) == 1 else None


def merge(lines, ops):
    """Apply (source, op) pairs to lines. Returns new lines, ops applied, rejections, votes. A bad op never blocks a good one."""
    changed, inserted, tail, votes, refused, done = {}, {}, [], [], [], 0
    for source, (op, number, mark, text) in ops:
        if op == "a":
            tail.append(text)
            done += 1
            continue
        at = find(lines, number, mark)
        if at is None:
            now = f"now {number} {digest(lines[number - 1])} {lines[number - 1]}" if 1 <= number <= len(lines) else f"line gone, pack has {len(lines)} lines"
            refused.append(f"rejected {source} | {now}")
            continue
        if op == "i":
            inserted.setdefault(at, []).append(text)
        elif op in ("up", "down"):
            votes.append((op, digest(lines[at])))
        elif at in changed:
            refused.append(f"rejected {source} | line already edited in this batch")
            continue
        else:
            changed[at] = [text] if op == "r" else []
        done += 1
    stay = [changed.get(i, [line]) for i, line in enumerate(lines)]
    have, out = [t for part in stay for t in part], []

    def new(texts):
        """A fact that stands there already is not added a second time."""
        for text in texts:
            known = next((t for t in have if same(t, text)), None)
            if known is None:
                have.append(text)
                yield text
            else:
                refused.append(f"known already: {digest(known)} {known}")
    out += new(inserted.get(-1, []))
    for i, part in enumerate(stay):
        out += [*part, *new(inserted.get(i, []))]
    out += new(tail)
    return out, done - sum(r.startswith("known already: ") for r in refused), refused, votes
