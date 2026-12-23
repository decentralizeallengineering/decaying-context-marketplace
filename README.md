![decaying-context-marketplace](docs/banner.gif)

# decaying-context-marketplace

Every agent you spawn blazes the same trail. It lists the folders, opens the same files, finds the same traps, does its task and forgets. The next one starts from zero.

This gives your agents a shared set of short, confirmed facts. An agent loads what fits its task, corrects what is wrong, and facts nobody confirms any more fade away.

## How bad is it? Measure your own

`packs trail` reads the Claude Code transcripts on your machine and counts. Nothing leaves it. This is one of ours, after six weeks of heavy subagent use:

```
$ packs trail --top 0
8446 subagents opened 135389 files (each file once per agent)
67117 (50%) an earlier agent had already opened, and nobody had written to them since
6435 (5%) an earlier agent had already opened, but they had changed
24 tool calls before the first edit (median of 1667 subagents that edited)
```

Half of the reading had been done before, by an agent that then forgot it. A second machine with lighter use shows 30%. This is the size of the problem. How much of it packs save is not measured yet. Without `--top 0` the command also names the files most agents opened: those are the first packs to write.

## Install

As a Claude Code plugin:

```
/plugin marketplace add decentralizeallengineering/decaying-context-marketplace
/plugin install decaying-context-marketplace@decaying-context-marketplace
```

From then on every session **and every subagent** starts with the list of packs, about one line each. With no packs, the hook prints nothing and costs nothing. For any other agent that has a shell: `pip install git+https://github.com/decentralizeallengineering/decaying-context-marketplace` and paste [the skill](skills/context-packs/SKILL.md) into its instructions. Python 3.11 or newer, standard library only.

## What an agent does

Two calls at the start, one at the end.

```
$ packs directory
api | how to build and test the api | 50%

$ packs load api
=== api ===
1 b6bc tests: make check, 40 s, needs port 5433 free
2 7924 migrations live in db/versions, newest last
3 f36f never edit api/schema.py by hand, run make schema

$ packs apply api - <<'OPS'
up 1 b6bc
r 2 0000 migrations live in db/migrations
OPS
applied 1, rejected 1
rejected r 2 0000 migrations live in db/migrations | now 2 7924 migrations live in db/versions, newest last
```

The first edit was a vote: line 1 proved right. The second used an old hash, so it came back with the line as it is now. A rejection exits 0, because it is an answer and not a failure, and the good edits in the batch still land.

## Why it decays

Shared notes rot. A wiki written by agents is worse, since agents trust it. So nothing here is kept because someone once wrote it:

- **A vote halves in weight every 7 days.** Approval is `(up + 1) / (up + down + 2)` over the faded votes, so a new line starts at 50% and must earn more.
- **A line goes** after four half-lives if nobody confirmed it lately, or if more agents found it wrong than right.
- **A pack goes** after the same time if nobody loads it.
- **A pack holds 4,096 characters.** To add a fact to a full one, an agent has to drop a weaker one.

`packs prune` does the removing: run it daily, and try `packs prune --dry-run` first. Every limit can be changed with `packs set KEY VALUE`.

## Many agents at once

- Line numbers move while others edit, so each edit also names the line's hash. A line that moved is found; one that changed is refused.
- Writers lock one pack for milliseconds. Readers never wait. A lock left by a dead process is ignored after two seconds.
- All git worktrees of a repository share one store: `context_packs/` beside the main `.git`. Set `CONTEXT_PACKS_DIR` to put it elsewhere, for example on a shared drive.
- The files are plain text and append-only logs. You can read, copy or commit them.

## What we have not measured

How many calls packs save. The 50% is the size of the problem, not the size of the cure. To find out for your project, run `packs trail --days 7` before you install it and again a week later, and compare the calls before the first edit. The count reads shell commands by pattern, so it can miss a file, and it cannot see a file changed by a script. Some rereading is right even when nothing changed: an agent must read a file before it edits it.

A pack is as trustworthy as the agents that write it. Every subagent sees the descriptions, so do not share a store with people whose text you would not paste into a prompt.

## Neighbours

[anti-lobotomy](https://github.com/decentralizeallengineering/anti-lobotomy) finds context an agent silently lost. [codeindex](https://github.com/decentralizeallengineering/codeindex) answers where code is defined and who calls it. Packs hold what neither can know: the command that works, the limit, the trap.
