# One story, three implementations, no drift: a story engine checked against an executable spec

**Project:** [VNovels](https://vnovels.space), a web platform for interactive "chat novels".
Readers play branching stories as a message thread, with choices, text input, dice and skill
checks, an inventory and saves. Authors build the stories in a browser studio.<br>
**Repository:** private. This note shows architecture and two short excerpts; no source,
configuration or infrastructure details.<br>
**Period:** story format 3.1, built 2026-10-09 to 2026-10-13. It has been in production since then.<br>
**How it was built:** with AI coding agents (Claude Code) under my direction. The decision log
quoted below was written at the time.

## The problem

A story is a single JSON document: a graph of typed nodes (messages, choices, inputs, branches,
chance and skill checks, scene calls, endings) with variables, conditions and effects. That one
document is interpreted in three places:

1. **The reader**, in the browser, which runs the story for the player.
2. **The studio preview**, which must show authors exactly what readers will see.
3. **The publish gate**, on the server, which must refuse a broken story or a new version that
   would break existing players' saves.

If these disagree, even rarely, the failures are bad. A story passes validation and then
dead-ends for a reader. A dice roll differs between preview and play. A save stops loading after
the author fixes a typo. The rare cases are the ones nobody tests by hand: one branch in the
real test data was only reached on one specific random seed.

## Constraints

- **The server cannot trust the client,** so publishing has to be validated on the server, in Go.
- **Gameplay runs in the browser,** in TypeScript, so every choice responds instantly.
- **Behaviour must be replayable.** Real time and randomness must not make two runs of the same
  history diverge.
- **Old saves must keep loading** after authors edit and republish the story.

## The design

### An executable specification as the referee

The decision log for the format (2026-10-09) fixes the roles:

- **D3.** "Go is the validator by law, TypeScript is the engine by law … both must match the
  oracle bit for bit."
- **D4.** The oracle runs in CI.

The format is defined by a written specification with numbered error and warning codes (E01–E22,
Wxx). The **oracle** is a reference implementation in Python, and both production implementations
are checked against it on every change:

```mermaid
flowchart LR
    spec["Format spec<br/>numbered error and warning codes"] --> oracle["Python reference<br/>(the oracle)"]
    oracle -- "same error codes on<br/>120 broken documents<br/>+ 19 publish pairs" --> go["Go validator<br/>(publish gate)"]
    oracle -- "30 recorded traces,<br/>420 steps, full state<br/>compared at every step" --> ts["TypeScript engine<br/>(reader + studio preview)"]
    oracle -- "regenerated fixtures<br/>must equal committed ones" --> fx["Test fixtures"]
```

The engine check is strict. For each of the 30 oracle traces, the test:

1. starts the engine with the trace's document and random seed;
2. replays the recorded player actions one by one;
3. after every step, compares the point where the engine waits **and the whole engine snapshot**
   with the oracle's: variables, inventory, visit counts, the call stack and the **random
   generator state**;
4. finally checks that the story ended and that the full history matches.

A single divergence anywhere, even in a value the player cannot see yet, fails the build.

### Determinism by construction

- **One random generator, three languages.** The engine uses Mulberry32, a small public 32-bit
  generator. Ranges are drawn with rejection sampling, which avoids modulo bias and also covers
  the edge case of a range of exactly 2^32 values. It is implemented bit-identically in
  TypeScript, Go and Python, and the control values from the specification's appendix are tested
  in each language.
- **Time is an input.** Real time reaches the engine only as `elapsed_ms` inside player actions,
  so a recorded history replays exactly.
- **Dice roll when the player throws, not when the node is entered.** Loading a save therefore
  cannot reroll a result.
- **The engine is a pure module.** It runs nodes until it reaches a point where it waits for the
  player, then stops. A step limit guards against loops with no wait point, and an invalid action
  is rejected before any state changes.

### Saves that survive new versions

- **A save is an engine snapshot taken at a wait point.** Loading it skips the node's on-enter
  effects, so nothing is applied twice.
- **Each document carries a migration chain.** When an author republishes, old saves are walked
  forward through it.
- **The publish gate enforces this.** Inside one locked database transaction it validates the new
  document, then compares it with the previous released version. The content version must grow
  and the story id must not change. Nothing with a stable id, such as a node a player's save may
  point to, can disappear unless a migration covers it (error E21). Player progress is then migrated in the
  same transaction.

## What the cross-checks caught

These are from commit messages written at the time:

- **2026-10-09.** The verdict comparison was wired into CI and "immediately found a divergence":
  the two validators disagreed on a document that should produce both E05 and W02.
- **2026-10-12.** Step-by-step trace comparison was added for the engine. A rare branch at the end
  of a silence timer "is only caught on seed 3". A hand-written test would almost certainly have
  missed it.

## Verification (audit run, 2026-12-10)

- **Go validator and Python oracle:** the same error codes on all 120 generated broken documents
  and 19 publish pairs.
- **TypeScript engine:** 30 oracle traces (420 steps) replay exactly; regenerated fixtures match
  the committed ones.
- **Engine line coverage:** 99.1 %.
- **The rest of the codebase:**
  - 2,513 frontend unit tests;
  - 1,388 Go tests plus 797 subtests, including PostgreSQL integration tests;
  - all of the above run in CI before every deploy.

## Trade-offs (my reading now)

- **The server validates but does not run stories.** Saves, achievements and endings are
  produced in the browser, so they are not protected against cheating. For single-player fiction
  that is an acceptable trade for instant interaction.
- **One validator instead of two.** The decision log originally planned a TypeScript validator in
  the studio for instant hints. The studio now asks the server instead, which trades some latency
  for a single source of truth.
- **The oracle is a third implementation to maintain.** It costs effort on every format change.
  In return, the specification is executable rather than prose.

## What is still missing

- **Concurrent draft edits.** Two browser tabs editing the same draft can overwrite each other;
  there is no optimistic concurrency on draft saves yet.
- **Raw publish errors.** A refused publish shows the validator's raw message, not a guided fix.
- **No browser end-to-end tests in CI.** The UI components are not covered by unit tests; only
  the engine and logic modules are.
