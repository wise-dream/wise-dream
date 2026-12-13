# Crash-safe background jobs on PostgreSQL alone

**Project:** [LinguaStack](https://github.com/wise-dream/LinguaStack). It translates whole books
with language models, and that work runs in background workers.<br>
**Period:** 2026-10-16 to 2026-10-22.<br>
**Code at:** [`722f5d2`](https://github.com/wise-dream/LinguaStack/tree/722f5d207ed1a06d283b4cc523a427a3fc747de3).<br>
**How it was built:** with an AI coding agent (Claude Code), working from a written specification
and dated task plans. The decision notes quoted below were written at the time, in Russian, and
are translated here.

## The problem

Translating a book is a long run of slow model calls that may cost money. A 6000-character batch
on an 8B model running on a CPU took about 12 minutes; a full novel is hundreds of batches. The
work has to:

- **survive a worker crash or a redeploy** without losing results that were already paid for,
  and without translating (and paying for) anything twice;
- **run on several workers at once,** with each task owned by exactly one worker;
- **share capacity fairly:** one user's big book must not block everyone else's;
- **protect the single local model:** the server's Ollama runs on the CPU, so it must never get
  two books at once.

## Constraints

- **PostgreSQL only.** The specification rules out a message broker. The database is already
  there, and a task can be created in the same transaction as the translation project it
  belongs to.
- **Several queues, one pattern.** Translation tasks, export jobs and the Telegram outbox all
  need the same at-least-once semantics.
- **Time comes from the database.** Application and database clocks can disagree. This was
  learned the hard way (see below).

## The design

### Claiming a task

A worker claims the next task with one statement. The subquery picks an eligible row and locks it
with `FOR UPDATE SKIP LOCKED`; the outer `UPDATE` takes the lease:

```sql
UPDATE translation_tasks
   SET status = 'running', locked_by = $worker, locked_until = now() + $lease,
       attempts = attempts + 1, started_at = COALESCE(started_at, now())
 WHERE id = (
   SELECT t.id FROM translation_tasks t
    WHERE ((t.status = 'pending' AND t.available_at <= now())
        OR (t.status = 'running' AND t.locked_until < now()           -- expired lease = crashed worker
            AND t.attempts < t.max_attempts))                             -- ...unless it crashed too often
      AND (SELECT count(*) FROM translation_tasks r                       -- per-user limit
            WHERE r.owner_id = t.owner_id AND r.status = 'running'
              AND r.locked_until > now() AND r.id <> t.id)
          < COALESCE((SELECT u.max_concurrent_tasks FROM users u WHERE u.id = t.owner_id), $default)
      AND NOT (<this task uses the server's Ollama>                       -- one Ollama job at a time
               AND <another live task uses the server's Ollama>)
    ORDER BY t.priority DESC, t.created_at, t.id
    FOR UPDATE SKIP LOCKED
    LIMIT 1)
RETURNING *
```

([full query](https://github.com/wise-dream/LinguaStack/blob/e2ba4f3cf1bbb20fd45cad9e866ffcd366c36215/backend/internal/queue/repository.go#L34-L57))

The statement runs inside a transaction that first takes `pg_advisory_xact_lock`. `SKIP LOCKED`
alone is not enough here. The per-user limit and the one-Ollama rule are checks across *other*
rows, so two workers could each see "one slot left" and both take it. Serialising claims makes
those checks exact. This is cheap, because a claim is a single short statement.

### The lease lifecycle

Every statement after the claim is fenced by `locked_by = <me> AND status = 'running'`. A worker
that has lost its lease cannot change the task.

1. **Enqueue.** The task is inserted in the same transaction as the project. A partial unique
   index (`ON (project_id) WHERE status IN ('pending','running')`) makes a double-click
   idempotent.
2. **Claim.** As above. `attempts + 1`, lease of 2 minutes by default.
3. **Heartbeat.** Every lease/3 the worker extends `locked_until`. If the update touches 0 rows,
   the lease is gone and all of this worker's work on the task is cancelled.
4. **Progress.** After a batch that produced results, `attempts` resets to 1.
5. **Retryable error.** The task goes back to `pending` with exponential backoff (30 s doubling to
   10 min, never less than the provider's `Retry-After`). It becomes `failed` once `attempts`
   reaches the limit.
6. **Shutdown or provider change.** The task goes back to `pending` with the attempt refunded.
7. **Crash loop.** A task whose lease expired with no attempts left is not claimed again. Before
   each claim the worker marks it and its project `failed` in one statement and notifies the
   owner.

```go
// MarkProgress: attempts count consecutive failures *without progress*. A book that translates
// for hours must not fail because of rare errors along the way; one stuck in one place must.
UPDATE translation_tasks SET attempts = 1
 WHERE id = ? AND locked_by = ? AND status = 'running' AND attempts > 1

// Release: stopping the service is not a failure, so the attempt is not spent.
UPDATE translation_tasks
   SET status = 'pending', attempts = GREATEST(attempts - 1, 0), available_at = now(),
       locked_by = NULL, locked_until = NULL
 WHERE id = ? AND locked_by = ? AND status = 'running'
```

([repository.go](https://github.com/wise-dream/LinguaStack/blob/722f5d207ed1a06d283b4cc523a427a3fc747de3/backend/internal/queue/repository.go))

### Making the work itself idempotent

The queue gives at-least-once execution, so the work inside a task must tolerate being redone:

- Segments are created with `ON CONFLICT DO NOTHING`.
- Each batch is saved with `WHERE … AND status <> 'completed'`: the first writer wins, and a
  re-run skips finished segments.
- Results that were already paid for are saved even when the rest of the batch fails.
- Progress counters are recomputed from segment rows, not incremented.

A worker uses three contexts:

- `stop`: SIGTERM, checked between batches.
- `work`: cancelled only when the lease is lost.
- `calls`: the model calls, cut 25 s after SIGTERM.

A redeploy therefore finishes the current batch, saves it, and hands the task back.

The same lease pattern runs the export queue (its completion is fenced on the exact
`locked_until` value) and the Telegram outbox.

## How the design evolved

These notes are from the dated decision log (`docs/spec/SPEC-ADDENDUM.md` §7) and commits written
during development:

- **2026-10-16, a lost-task bug.** "Fixed 2026-10-16: the first version selected only `pending`
  tasks and lost a crashed worker's task forever: it stayed `running` with an expired lease."
  Expired `running` rows became claimable.
- **2026-10-16, LS-34.** `available_at` moved from the application clock to the database's
  `now()`: "a difference between the application and database clocks would postpone tasks into
  the future".
- **2026-10-16, LS-38.** A smoke run found that "SIGTERM waited 580 s for a hung model call". The
  fix: a shutdown grace period that cancels only the model calls, and a hand-back that does not
  spend an attempt.
- **2026-10-17, LS-45.** A test run on *Alice in Wonderland* "translated 477 segments in three
  hours and then failed after three errors on one batch". Attempts became "consecutive failures
  without progress" (`MarkProgress`).
- **2026-10-19, LS-75.** A review found that an export worker with an expired lease "overwrote the
  state and file of the worker that took the job over". Export completion is now fenced on the
  lease value.
- **2026-10-22, LS-125.** Four workers per process. Before this, the specification said the
  per-user limit "can be exceeded by at most the number of workers minus one". The advisory lock
  and the one-Ollama rule closed that gap.
- **2026-12-13, LS-145.** An audit found that crash loops were not bounded. The specification
  says a reclaimed lease counts as an attempt "so that a task that crashes its worker every time
  does not loop forever", but the claim query never compared `attempts` with `max_attempts`; only
  an explicit failure did. In a probe, a task with `max_attempts = 3` was reclaimed six times. The
  claim now skips such a task, and step 7 above fails it. Shipped in
  [0.1.0](https://github.com/wise-dream/LinguaStack/releases/tag/v0.1.0).

## Verification

- **Real-database tests.** The queue tests run on PostgreSQL with committed transactions, so
  `SKIP LOCKED` and leases behave as in production. They include:
  - `TestConcurrentClaimsNeverDuplicate`: 20 goroutines and 10 tasks, each claimed exactly once.
  - `TestExpiredLeaseReclaimable`
  - `TestHeartbeatOnlyForHolder`
  - `TestFinishByNonHolderIsLeaseLost`
  - `TestReleaseReturnsTaskWithoutSpendingAttempt`
  - `TestPerUserLimit`
  - `TestServerOllamaOneTaskAtATime`
  - `TestProgressSurvivesWorkerCrash`
- **Whole suite.** 843 Go tests pass with `-race` (0 data races); statement coverage is 80.7 %
  overall and 82 % in the queue package. Audit run, 2026-12-10.
- **A real `kill -9`.** Three runs, using the project's own binaries, the built-in fake model and
  the default 2-minute lease. A second worker took the task over 105–116 s after the kill, which
  is the lease time left plus at most 1.2 s. Every time, the 401-segment book finished with every
  segment saved exactly once. In the run killed late, the heartbeat had already extended the
  lease to 160 s.
  ([script](https://github.com/wise-dream/LinguaStack/blob/main/scripts/bench-recovery.sh))

## Trade-offs (my reading now)

- **One advisory lock for all claims.** It makes the cross-row rules exact and the code simple. It
  also makes `SKIP LOCKED` matter only against other writers. That is fine for a handful of
  workers, but it has not been measured with many workers.
- **Recovery waits for the lease.** A shorter lease reclaims sooner but needs more heartbeat
  writes, and it risks taking a task from a worker that is merely slow. Two minutes favours
  never doing work twice over fast takeover.
- **Pause, cancel and model changes apply between batches.** That keeps the worker simple, but
  on a CPU-only model a pause can take minutes to take effect.

## What is still missing

- **Export jobs have no attempt limit.** An export that crashes its worker every time is retried
  after each lease. Translation tasks are bounded since LS-145.
- **The heartbeat and lease-loss branches are not covered by tests,** because tests run far
  shorter than a heartbeat interval. Only the `kill -9` run above exercises them.
- **Translation writes are not fenced by the lease.** A worker that lost its lease can still save
  the batch it was working on. The text stays correct, because the first write wins, but token
  and cost counters can count that batch twice. Export completion is fenced; translation should
  be fenced the same way.
- **There is no dead-letter view** and no alert for tasks with many attempts.
