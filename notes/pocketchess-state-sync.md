# Never lose a move, never play one twice: state sync in a small chess server

**Project:** [Pocket Chess](https://github.com/wise-dream/PocketChess), a native chess app (Rust,
egui) with an authoritative Rust server (Axum, SQLite).<br>
**Code at:** [`856c106`](https://github.com/wise-dream/PocketChess/tree/856c10679cb66ef0c13d23a96b8b045b23d2f070) (v0.3.0).<br>
**A note on dates:** the commit dates in this repository were rewritten and are not a timeline.
Only the CI runs and releases (2026-12-09 and 2026-12-10) carry real timestamps.

## The problem

Two friends play over links that drop. One is on a laptop on Wi-Fi, the other on a phone behind
a reverse proxy. Whatever happens (a socket dying mid-move, a server restart, a message delivered
twice or out of order), each move must be:

- **applied exactly once**, even if the client sends it again;
- **never rolled back** once a player has seen it;
- **ruled on by the server.** The server decides legality, the result and the clock.

The client must still feel instant: a move appears on the board when you drop the piece, not
after a round trip.

## Constraints

- **One small server process with SQLite,** and no message broker or cache.
- **No sign-up.** Identity is a long random profile key, so there are no server-side sessions to
  resume.
- **Several client platforms** (Linux, Windows, macOS, Android) share one client codebase.

## The design

The repository's architecture notes (`docs/ARCHITECTURE.md`, written during development, in
Russian) state three rules:

- "a snapshot is cheaper than deltas and rules out desynchronisation";
- "write first, then broadcast";
- "a single lock removes a whole class of races".

### 1. Every move carries a position and an identity

A client sends only `{game_id, ply, uci, cmd_id}`. `ply` says which position the move was made
in, and `cmd_id` is a UUID the client generates once per move. The server checks them in this
order:

```rust
// Idempotency: the same command again returns the current state.
if lg.cmd_ids.contains_key(cmd_id) {
    return self.snapshot_of(&lg).await;
}
if lg.row.status != GameStatus::Active {
    // A finished game may still have this cmd_id in the DB (e.g. the move that mated).
    let seen = sqlx::query("SELECT 1 FROM moves WHERE game_id = ? AND cmd_id = ?")
        .bind(game_id).bind(cmd_id).fetch_optional(&self.db).await?;
    if seen.is_some() { return self.snapshot_of(&lg).await; }
    return err(ErrorCode::GameOver, "the game is over");
}
if lg.check_flag(now) { /* commit the timeout, broadcast it, refuse the move */ }
if lg.game.side_to_move() != color { return err(ErrorCode::NotYourTurn, "not your turn"); }
if ply as usize != lg.game.ply() {
    // The client is behind: send it the current position, refuse the move.
    return err(ErrorCode::Stale, "the game has changed");
}
```

([source](https://github.com/wise-dream/PocketChess/blob/856c10679cb66ef0c13d23a96b8b045b23d2f070/crates/server/src/core.rs#L1152-L1189))

The `cmd_id` map lives in memory and is rebuilt from the `moves` table on start. The table also
carries `UNIQUE(game_id, cmd_id)`, so the database rejects a duplicate as well.

### 2. Commit, then broadcast

A move and the updated game row are written in one SQLite transaction (WAL,
`synchronous=FULL`). The in-memory game is replaced only after `commit()` returns, and only then
is the new state sent to anyone. A crash at any point either loses a move nobody has seen, or
keeps one everybody will see after the restart.

### 3. Full snapshots with a version number

Every change produces a full snapshot of the game: all moves, status, offers and the clock. It
carries a per-game `version` that only grows and is persisted with the game. The client applies
a snapshot only if it is newer than what it has:

```rust
pub fn apply(&mut self, state: GameState) -> Option<Vec<PlayedMove>> {
    if state.version <= self.state.version && state.id == self.state.id {
        return None;            // duplicate or reordered snapshot: ignored
    }
    // ... rebuild the position from the move list ...
    if let Some(p) = &self.pending
        && (game.ply() > p.ply || state.status == GameStatus::Finished)
    { self.pending = None; }    // the server confirmed our move (or the game ended)
```

Duplicates and reordering are harmless by construction. A reconnecting client does not need an
event log: the next snapshot brings it up to date.

### 4. Optimistic on the client, authoritative on the server

The client shows its move immediately as `pending`. That is purely visual: the server's snapshot
replaces it, and an error rolls it back. After a reconnect, the client re-sends any unconfirmed
move **with the same `cmd_id`**, so it is safe whether or not the first attempt reached the
server:

```rust
// Re-send unconfirmed moves (idempotent thanks to cmd_id).
for (gid, p) in pending {
    let cmd = Command::Move { game_id: gid.clone(), ply: p.ply as u32,
                              uci: p.uci.clone(), cmd_id: p.cmd_id.clone() };
    self.send_req(cmd, Purpose::Move { game: gid, cmd_id: p.cmd_id });
}
```

Reconnection uses exponential backoff with jitter (1 s to 30 s), with keepalive on both sides.

## Verification

- **Server integration tests** run a real server on a temporary database, with real WebSocket
  clients:
  - The same `cmd_id` twice plays one move.
  - A move for an old position is refused as stale.
  - Of two conflicting moves, exactly one succeeds.
  - A game survives a server restart.
  - The flag falls on the server even with nobody connected.
- **End-to-end:** two real client UIs play through clicks and drags, and the server is restarted
  mid-game. Both clients reconnect and finish the game.
- **Unit test:** a reordered or older snapshot never rolls the board back.
- **A real failure, caught by CI.** CI run
  [48362846785](https://github.com/wise-dream/PocketChess/actions/runs/48362846785) failed the
  clock test, because the flag could fall before the player reconnected. That was a test-timing
  bug, fixed in `deb4f50`.
- **A load harness, added afterwards.** On 2026-12-10, at `856c106`, it played 10 and then 100
  concurrent games against a local server, speaking the project's own protocol crate
  ([`bench/`](https://github.com/wise-dream/PocketChess/tree/master/bench)). Results:
  - all 4,400 moves were accepted, with no errors;
  - every move re-sent after a dropped connection (10 of 10, then 50 of 50) was applied exactly
    once;
  - the server used 5.1 MiB of memory idle and 40.1 MiB at its peak with 200 connections.

## A latency bug the measurement found

The harness showed the mover waiting a median of **44 ms** for the reply to a move, on loopback.
Nothing in the move path should take that long, and the number sat just above 40 ms, which is
Linux's minimum delayed-ACK time. That pointed at Nagle's algorithm meeting delayed ACKs. The
server never sets `TCP_NODELAY`, so a small reply waits for the ACK of the previous small
message.

The experiment was one line: set `TCP_NODELAY` on accepted sockets, rebuild, and run the same
10-game test.

- **Reply to the mover:** median 44.0 ms → 2.6 ms, p99 52.3 ms → 4.1 ms.
- **Move seen by the opponent:** median 19.9 ms → 2.6 ms.

The fix is not committed yet. This note records the finding, not a release.

## Trade-offs (my reading now)

- **Snapshots instead of diffs.** No divergence and trivial ordering, at the cost of messages
  that grow with the length of the game (hundreds of bytes per snapshot).
- **One lock for everything.** No races between joining, rematching, flag fall and moves. The
  cost is that every command waits for the previous one's SQLite commit, so server throughput is
  roughly one over the commit latency.
- **`synchronous=FULL`.** Durable against power loss, at the cost of an fsync per move.
- **The server's clock is the clock.** A move is charged when the server receives it. That is
  simple and fair to the server, but there is no compensation for network lag.

## What is still missing

- **Idempotency covers moves only.** Retrying "create room" or "create account" after a lost
  reply can create a duplicate.
- **One reconnect path is untested.** No test re-sends a pending move across a real disconnect;
  the load harness did, outside the test suite.
- **Two doc comments are wrong.** The protocol comment says a re-send "returns the original
  result"; it returns the *current* snapshot. The architecture notes say the losing conflicting
  move gets `Stale`; from the same player it gets `NotYourTurn`, because the turn check runs
  first.
- **The latency fix above** has not been made yet.
