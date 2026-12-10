# Keeping the clipboard alive after the app exits: a Wayland clipboard manager in Rust

**Project:** [CornerClip](https://github.com/wise-dream/CornerClip), a Win+V style clipboard
manager for Wayland. It runs a background daemon and a hotkey panel in a fixed screen
corner.<br>
**Code at:** [`9644a4a`](https://github.com/wise-dream/CornerClip/tree/9644a4ad8a71e188b47ed7efc2b3a26e22b301d8).<br>
**Dated design record:** the spec and plan of 2026-11-04 in `docs/superpowers/` (Russian). The
repository's commit timestamps were generated and are not a timeline.<br>
**How it was built:** with an AI coding agent (Claude Code), from that spec and plan. Tested on
the COSMIC desktop.

## The problem

On Wayland the clipboard is not a buffer: it is a live object owned by the app that copied.
When you paste, the compositor asks that app for the bytes. Close the app, and the clipboard is
empty. A clipboard manager has to notice that, take ownership, and serve the bytes itself.

Doing that on the `data-control` protocol raises three problems:

1. **Its own offer comes straight back.** When the manager takes ownership, the compositor
   announces a new selection, which is its own. Reading it back would add a duplicate entry, or
   start a loop.
2. **Reading it back would deadlock.** The thread that reads offers is the same thread that must
   *serve* the manager's own offer. Asking itself for bytes means waiting on itself.
3. **Stale data must not come back.** Suppose a password manager copies a password (which the
   manager deliberately does not store) and then clears the clipboard. Restoring the previous
   entry at that moment would paste something the user never expected.

## Constraints

- **One thread owns the Wayland connection** for clipboard events, separate from the UI toolkit's
  connection.
- **`data-control` gives no length and no completion signal,** only a pipe that the source app
  writes into.
- **The selection can change again while a read is in progress.**

## The design

### Recognise yourself without reading

Every offer CornerClip makes carries one extra private MIME type. Recognising its own selection
is then a lookup in the list of offered types, with no read and no deadlock:

```rust
/// Added to every offer cornerclip makes, so its own selections can be recognised without
/// reading them back (which would deadlock our own event loop).
pub const OWN_MARKER_MIME: &str = "application/x-cornerclip-owned";

pub fn is_own(offered: &[String]) -> bool {
    offered.iter().any(|m| m == OWN_MARKER_MIME)
}
```

### Re-own at most once, and only what was stored

The decision is a two-bit state machine, kept apart from the Wayland code so it can be unit
tested:

```rust
pub struct Policy { reowned: bool, last_stored: bool }

impl Policy {
    pub fn on_foreign(&mut self) { self.reowned = false; self.last_stored = false; }
    pub fn on_stored(&mut self)  { self.last_stored = true; }
    pub fn on_cleared(&mut self) -> Reown {
        if self.reowned || !self.last_stored { Reown::Nothing }
        else { self.reowned = true; Reown::Latest }
    }
}
```

- **A foreign copy resets the state.**
- **A clear re-offers the newest entry only if that copy was actually stored.** A skipped password
  or an oversized item stores nothing, so nothing older is resurrected.
- **A second clear in a row does nothing,** so two clipboard managers cannot ping-pong.

### Never let an app stall the daemon

Reads are bounded in time and size. The size limit is enforced while reading, so a 2 GB copy
never reaches memory:

```rust
/// Read one MIME type of an offer. `None` on timeout or when it exceeds `max_bytes`.
fn read(&self, offer: &Offer, mime: &str) -> anyhow::Result<Option<Vec<u8>>> {
    let (rd, wr) = pipe_with(PipeFlags::CLOEXEC)?;
    offer.receive(mime, wr.as_fd());
    self.conn.flush()?;
    drop(wr);                                   // only the source app holds the write end now
    let deadline = Instant::now() + READ_TIMEOUT;
    // ... poll() with the time left; append 64 KiB chunks;
    //     return None past the deadline or past max_bytes; Some(bytes) on EOF
}
```

Serving the daemon's own offer happens the other way round. Each paste request is written on a
short-lived thread, so a slow or stuck reader never blocks the event loop. Offers that are no
longer the current selection are destroyed on every change, so file descriptors and protocol
objects do not pile up.

### Ordering without locks

"A copy was stored" and "the clipboard was cleared" travel through the same channel to the UI
thread, which owns the database. So "store the copy" always happens before "re-offer the
latest". When the source app exits right after copying, the entry that comes back is the one
just copied.

## How the design changed from the plan

The 2026-11-04 plan specified a different mechanism: recognise the daemon's own selection by
**comparing content hashes**, and re-own on the first clear after a foreign copy. The shipped code
differs in two ways, and the reasons are recorded only in code comments:

- **A MIME marker instead of a hash.** Hashing the own selection requires reading it, which
  deadlocks.
- **The `last_stored` gate.** Without it, clearing a password that was never stored would bring
  back an older entry.

## Verification

- **Unit tests** cover the policy:
  - `own_selection_is_ignored`
  - `selection_cleared_reowns_latest`
  - `repeated_cleared_does_not_loop`
  - `skipped_copy_then_cleared_does_not_reown`
  - `cleared_before_any_copy_does_nothing`
- **The whole crate:** 103 tests pass (one, which needs `/dev/uinput`, is ignored), and Clippy
  reports no warnings. CI runs both on every push, since 2026-12-10.
- **On a real desktop:** used on COSMIC. No other compositor has been tested.

## Trade-offs (my reading now)

- **The marker MIME is a visible fingerprint.** Every app that pastes can see it; it is harmless.
  Any other client offering the same type would be ignored.
- **Reads are synchronous on the clipboard thread,** up to 2 s per type. While a slow app is
  being read, other clipboard events wait.
- **The re-offered entry is held in memory** (up to the 20 MiB item limit) for as long as the
  daemon owns the clipboard.

## What is still missing

- **Truncated entries are possible.** If the source app exits *during* a read, end-of-file
  arrives early and the partial data is stored as if complete. Nothing validates completeness.
- **No compositor in the tests.** No automated test drives a real compositor; the Wayland glue is
  verified by hand.
- **Only the first seat is used,** and the primary selection (middle-click paste) is ignored.
