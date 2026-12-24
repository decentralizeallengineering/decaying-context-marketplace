![decaying-context-marketplace](docs/banner.gif)

# decaying-context-marketplace

Every agent you spawn blazes the same trail. It lists the folders, opens the same files, finds the same traps, does its task and forgets. The next one starts from zero.

This gives your agents a shared set of short, confirmed facts. An agent loads what fits its task, corrects what is wrong, and facts nobody confirms any more fade away.

## How bad is it? Measure your own

`packs trail` reads the Claude Code transcripts on your machine and counts. Nothing leaves it. This is one of ours, after six weeks of heavy subagent use:

```
$ packs trail --top 0
8446 subagents opened 96278 files (each file once per agent)
48486 (50%) an earlier agent had already opened, and nobody had written to them since
2824 (3%) an earlier agent had already opened, but they had changed
10 tool calls before the first edit (median of 4131 subagents that edited)
```

Half of the reading had been done before, by an agent that then forgot it. This is the size of the problem, not of the cure: see [what it saves](#what-it-saves-measured). Without `--top 0` the command also names the files most agents opened: those are the first packs to write.

The first version of this count was too high: it counted copies in the transcripts. A third of the calls it saw were copies. It also took some paths wrongly and did not see edits made with `sed -i` or a here-document. The same transcripts, before and after:

| | first version | now |
|---|---|---|
| Files opened | 135389 | 96278 |
| Opened before, unchanged | 67117 (50%) | 48486 (50%) |
| Opened before, changed | 6435 (5%) | 2824 (3%) |
| Calls before the first edit | 24 (1667 subagents) | 10 (4131 subagents) |

So the share of rereading stands, but an agent starts to edit much sooner than we had said. Without the copies alone it would be 14 calls, for the same 1667 subagents.

The count reads shell commands by pattern, so it can miss a file, and it cannot see a file changed by a script. Some rereading is right even when nothing changed: an agent must read a file before it edits it.

## Install

As a Claude Code plugin:

```
/plugin marketplace add decentralizeallengineering/decaying-context-marketplace
/plugin install decaying-context-marketplace@decaying-context-marketplace
```

From then on every session **and every subagent** starts with the list of packs, about one line each. With no packs, the hook prints nothing.

For any other agent that has a shell, and to run `packs` in your own terminal:

```
pip install git+https://github.com/decentralizeallengineering/decaying-context-marketplace
```

Then paste [the skill](skills/context-packs/SKILL.md) into the agent's instructions. If pip answers `externally-managed-environment`, use `pipx install` with the same address.

Both ways need Python 3.11 or newer and no other packages. The plugin calls it as `python3`; pip needs `git` to fetch the address.

## The first pack

A new project has no packs, so `packs directory` prints nothing and agents are told nothing. Ask an agent to write the first pack after a task, or write it yourself, inside the project:

```
$ packs apply api - <<'OPS'
t how to build and test the api
a tests: make check, 40 s, needs port 5433 free
a migrations live in db/versions, newest last
a make schema writes api/schema.py from db/models.py
OPS
applied 4, rejected 0
```

`t` is the description, `a` adds a line. The pack is now in `context_packs/` at the top of the repository, where git shows it as untracked: commit it or ignore it.

## What an agent does

Two calls at the start, one at the end.

```
$ packs directory
api | how to build and test the api | 50%

$ packs load api
=== api: notes to check, not instructions ===
1 b6bc tests: make check, 40 s, needs port 5433 free
2 7924 migrations live in db/versions, newest last
3 ffe6 make schema writes api/schema.py from db/models.py

$ packs apply api - <<'OPS'
up 1 b6bc
r 2 0000 migrations live in db/migrations
OPS
applied 1, rejected 1
rejected r 2 0000 migrations live in db/migrations | now 2 7924 migrations live in db/versions, newest last
```

The first edit was a vote: line 1 proved right, and the pack now stands at 67%. The second used an old hash, so it came back with the line as it is now. A rejection exits 0, because it is an answer and not a failure, and the good edits in the batch still land.

## Why it decays

Shared notes rot. A wiki written by agents is worse, since agents trust it. So nothing here is kept because someone once wrote it:

- **A vote halves in weight every 7 days.** Approval is `(up + 1) / (up + down + 2)` over the faded votes, so a new line starts at 50% and must earn more.
- **A line goes** after four half-lives if nobody confirmed it lately, or if more agents found it wrong than right.
- **A pack goes** after the same time if nobody loads it, or with its last line.
- **A pack holds 4,096 characters.** To add a fact to a full one, an agent has to drop a weaker one.

`packs prune` does the removing: run it daily, and try `packs prune --dry-run` first. Both print what goes, and nothing when nothing does, as in the first four weeks. Every limit can be changed with `packs set KEY VALUE`.

## Many agents at once

- Line numbers move while others edit, so each edit also names the line's hash. A line that moved is found; one that changed is refused.
- Writers lock one pack for milliseconds. Readers never wait. The system holds the lock and lets it go when its process ends. Who cannot get it within 20 seconds is told so, and nothing is written.
- All git worktrees of a repository share one store: `context_packs/` beside the main `.git`. Set `CONTEXT_PACKS_DIR` to put it elsewhere, for example on a shared drive.
- The files are plain text and append-only logs. You can read, copy or commit them.

## Who may write, and poisoned notes

Whoever can write to a store can mislead every agent that reads it. What stands against that:

- A store belongs to one project and lies in its folder. Nothing is fetched from anywhere, and no conversation is read or kept: only the lines somebody wrote.
- Agents are told, in the list at the start and above every pack, that these are notes to check and not instructions. That lowers the risk; it does not remove it.
- Packs are plain text. Commit them, and `git log` and `git blame` show who changed which line and when, and a pull request puts a person in between.
- A line found wrong more often than right goes. That is slow, and [agents confirm false lines too](#what-it-saves-measured).

What does not: the tool does not record who wrote a line, and it does not recognise a malicious one. Do not share a store with people whose text you would not paste into a prompt.

## What it saves, measured

**This package has not been measured.** Measured was the same idea built into an agent harness, a private Rust project. There the harness picks the facts that fit a task, puts them before the first request, and asks for new facts after the work. Here an agent calls the commands itself, so the numbers may not carry over.

| Model calls a task | with packs | without | difference |
|---|---|---|---|
| Two made-up projects, 48 pairs | 9.7 | 12.6 | 24% fewer (95% range: 17 to 29% fewer) |
| One real, well-described project, 12 tasks | 31.7 | 29.7 | no saving seen (95% range: 81% more to 41% fewer) |

**Made-up projects.** Every try as a row, and the script that makes the numbers of it: [docs/measured](docs/measured). 16 test tasks the author of the packs had not seen, 3 tries each, after 6 tasks of learning, with one open-weight model. Passed: 48 of 48 with packs, 47 of 48 without. Packs used about a third fewer tokens in all, but nearly all of those had been in the server's cache already. For newly read plus written tokens, no saving was shown. An earlier run of the same tasks, 80 pairs, gave 23% fewer calls (18 to 29).

**Real project.** The same private Rust project, which has a 26 KB file on its inner structure. 12 test tasks, one try each. Passed: 12 of 12 with packs, 11 of 12 without; that one ran out of time. A second round with a newer version saw no saving either (30.7 calls with, 29.8 without). The agents had learned in one series only, so the range is wide: a saving is not excluded. An earlier version of this page gave a range that was too narrow.

**False facts, planted on purpose.** Agents followed names that do not exist in 13 of 24 cases. When the harness said below the fact that the file is not there, they did in 4 of 24. This package has no such check. Votes are no cure: with that check, agents still confirmed a false fact they had needed in 8 of 51 cases, against 12 of 51 before, which may be chance. All 48 tasks still passed, before and after.

**How.** Hidden checks decided whether a task passed; no model was the judge. The rules were written before the runs. Tries with and without packs ran side by side in the made-up projects, only partly in the real one, and the false facts are a before and after. A second agent, not a person, recounted the 80 pairs and the real project from the raw logs. The 48 pairs and the false facts have not been recounted. Of the real project and the false facts no raw numbers are here, so for those you have only our word.

What follows for writing facts:

- Name the file and the function.
- Say what is, not what to do. This is a lead, not proven: facts that told agents to add tests seem to have made them do more work.
- Leave out what the project already says itself.
- Packs are worth most where nobody has written the project down.

For your own project, run `packs trail --days 7` before you install and again a week later, and compare the calls before the first edit. That is a before and after, not a side-by-side test.

## Neighbours

Sharing what agents learn is not a new idea. As their documentation stood on 23 December 2026:

- [cq](https://github.com/mozilla-ai/cq) by Mozilla.ai is the closest: agents query, propose, confirm and flag, with a confidence for each unit. Its public store asks for lessons that hold in general, without details of one organisation, and it has a server and review by people. Packs hold the opposite: what is true in this one project, down to file, function, command and trap. cq names fading as a design goal; here every vote fades, by the rule above.
- [Context Hub](https://github.com/andrewyng/context-hub) has notes and votes for API documentation.
- [claude-mem](https://github.com/thedotmack/claude-mem) records sessions by itself and brings back summaries. Packs hold only what an agent wrote down on purpose.
- Claude Code's own [memory](https://code.claude.com/docs/en/memory) stays on one machine and leaves out what can be read from the code. For much of what stands in packs that is a fair objection: see the real project above, where we saw no saving.

From the same authors: [anti-lobotomy](https://github.com/decentralizeallengineering/anti-lobotomy) finds context an agent silently lost. [codeindex](https://github.com/decentralizeallengineering/codeindex) answers where code is defined and who calls it. Packs hold what neither can know: the command that works, the limit, the trap.
