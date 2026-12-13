<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/header-dark.svg">
  <img alt="Kamil Vinokurov" src="assets/header-light.svg" width="390">
</picture>

**Software engineer.** I build products end to end and run them: Go and TypeScript web services,
Rust desktop and network software, and the release pipelines and servers behind them.

Below are projects I can show. Each claim links to the code or to a write-up of how it was
checked. Commercial work is not in public repositories; roles, dates and resumes are on
[wise-dream.site](https://wise-dream.site/experience).

[Email](mailto:kamilvinokurov@gmail.com) · [LinkedIn](https://www.linkedin.com/in/kamil-vinokurov/) · [Telegram](https://t.me/Wise_Dream) · [wise-dream.site](https://wise-dream.site)

## Selected projects

<!-- portfolio:projects -->
### VNovels

*Product engineering*

A web platform for interactive chat novels. Readers play branching stories as a message thread; authors build them in a browser studio; moderators run the catalog. In production at [vnovels.space](https://vnovels.space); the repository is private.

- One story format, three implementations. A TypeScript engine runs stories in the reader and the studio preview, and a Go validator gates publishing. CI checks both against a Python reference implementation: the same error codes on 120 broken documents, and 30 recorded play-throughs replayed step by step. Engine line coverage is 99.1 %.
- Publishing is one locked transaction. It validates the new version, checks it against the previous one, and migrates readers' saves so they keep loading.
- Go API (Gin, PostgreSQL, MinIO) with 1,388 tests, including PostgreSQL integration tests, plus 2,513 frontend unit tests. Every push to `main` deploys to production, but only after those suites pass; the deploy is health-checked.

**Stack:** TypeScript, React Native Web (Expo), Go, PostgreSQL, MinIO, nginx, GitHub Actions<br>
[Engineering note: the story engine](notes/vnovels-story-engine.md)

### LinguaStack

*Backend and AI engineering*

Translates whole books with language models (local Ollama, OpenAI-compatible APIs or Anthropic) and shows the translation side by side with the original. Imports EPUB, PDF, DOCX, HTML, Markdown, TXT and documentation repositories.

- Background jobs on PostgreSQL alone: leases claimed with `FOR UPDATE SKIP LOCKED`, heartbeats, per-user fairness and one job at a time for the shared local model. A killed worker's book is taken over when its lease expires, and no segment is translated or billed twice; this was measured, not just claimed.
- Model output checked by machine: code and links are masked before translation, answers come back in a numbered envelope, and failed segments go down a retry ladder instead of failing the book. The masking and envelope code is fuzzed.
- 843 Go tests run against a real PostgreSQL with `-race` (80.7 % statement coverage), plus 219 frontend tests and 18 browser end-to-end tests in CI.

**Stack:** Go, PostgreSQL, Vue 3, TypeScript, PDFium (WebAssembly), Docker, Prometheus<br>
[Repository](https://github.com/wise-dream/LinguaStack) · [Engineering note: the job queue](notes/linguastack-postgres-job-queue.md)

### Pocket Chess

*Network and application engineering*

A native chess app for playing with friends, correspondence or timed. Rust and egui on Linux, Windows, macOS and Android, with no Electron or WebView, and an authoritative Rust server on Axum and SQLite.

- The server is the referee. It validates moves, keeps the clock, commits to SQLite and only then broadcasts.
- Every move carries a position number and a client-generated id. A retry after a dropped connection is applied exactly once, and a move for an outdated position is refused. Clients sync from versioned full snapshots, so duplicated or reordered messages are harmless.
- Integration tests run a real server with real WebSocket clients. End-to-end tests drive two real client UIs and restart the server mid-game. CI builds releases for Linux, Windows, macOS and Android.

**Stack:** Rust, egui, Axum, SQLite, WebSocket, GitHub Actions<br>
[Repository](https://github.com/wise-dream/PocketChess) · [Releases](https://github.com/wise-dream/PocketChess/releases) · [Engineering note: state sync](notes/pocketchess-state-sync.md)

### CornerClip

*Systems programming*

A Win+V style clipboard manager for Wayland in Rust. A background daemon keeps the history in SQLite, and a hotkey opens a panel in a fixed corner of the screen.

- Talks to the compositor directly over `ext-data-control-v1` or `zwlr-data-control-v1`. One macro generates the Wayland code for both protocols, and the panel is a layer-shell surface that exists only while it is open.
- Keeps the clipboard alive after the copying app exits. It recognises its own offers by a private MIME marker, because reading them back would deadlock its own event loop.
- Reads are bounded in time and size; the idle daemon sleeps in `poll()`. 103 unit tests cover everything that does not touch Wayland.

**Stack:** Rust, Wayland (data-control, layer-shell), iced, SQLite, Linux uinput<br>
[Repository](https://github.com/wise-dream/CornerClip) · [Engineering note: clipboard ownership](notes/cornerclip-clipboard-ownership.md)

### Veldria

*Release engineering and operations*

My fork of [Veloren](https://veloren.net), the open-source voxel RPG. The game is the Veloren team's work. I built the layer that ships and runs it: releases, servers, accounts and a new login screen.

- A tag builds native Windows and Linux clients in CI. Checks on binaries and licences gate the release, and it is published only after the uploads are verified. The game host verifies the release again and publishes it atomically.
- Pull-based deploys keep player data safe. A deploy is accepted only when the new server reports the right commit over the game protocol; otherwise data and the previous version are restored automatically. A fault-injection drill passed 27 of 27 checks.
- A login server with per-player accounts, compatible with the unmodified client protocol, and a rewritten login screen in Rust.

**Stack:** Rust, GitHub Actions, Bash, Python, Docker, nginx, systemd<br>
[Fork](https://github.com/wise-dream/Veloren) · [Engineering note: the release pipeline](notes/veldria-release-pipeline.md)
<!-- /portfolio:projects -->

## Engineering notes

Write-ups of one problem each: the constraints, the design, how it was verified, and what is
still missing. Each one separates what was recorded at the time from my reading now.

<!-- portfolio:notes -->
- [One story, three implementations, no drift](notes/vnovels-story-engine.md)  
  How a story engine in TypeScript and a validator in Go are kept identical by checking both against an executable spec in CI.
- [Crash-safe background jobs on PostgreSQL alone](notes/linguastack-postgres-job-queue.md)  
  Leases, heartbeats, fairness rules in one claim query, and a `kill -9` test of the result, including the gap it still has.
- [Never lose a move, never play one twice](notes/pocketchess-state-sync.md)  
  Idempotent commands, commit-before-broadcast and versioned snapshots in a small chess server.
- [Keeping the clipboard alive after the app exits](notes/cornerclip-clipboard-ownership.md)  
  Ownership on Wayland's data-control protocol without deadlocking or resurrecting a password.
- [Builds and deploys that check themselves](notes/veldria-release-pipeline.md)  
  A release pipeline and pull-based deploys with protocol-level acceptance and automatic rollback, for a fork of a large Rust game.
<!-- /portfolio:notes -->

## Measured

Only numbers with a method, a date and a commit. Machines and conditions are given in the linked
sources.

<!-- portfolio:measurements -->
- **LinguaStack.** A worker killed with `kill -9` mid-book: time until another worker takes the book over.<br>
  Result: 105–116 s with the default 2-minute lease; 401 of 401 segments finished, none saved twice (3 runs).<br>
  [How it was measured](https://github.com/wise-dream/LinguaStack/blob/main/scripts/bench-recovery.sh) · 2026-12-10 · `83ea0e5`
- **Pocket Chess.** Moves re-sent after a dropped connection, 100 concurrent games on a local server.<br>
  Result: 60 of 60 applied exactly once; 4,400 of 4,400 moves accepted, no errors.<br>
  [How it was measured](https://github.com/wise-dream/PocketChess/tree/master/bench) · 2026-12-10 · `856c106`
- **Pocket Chess.** Reply to a move on loopback, before and after enabling TCP_NODELAY (a one-line experiment, not released yet).<br>
  Result: median 44.0 ms → 2.6 ms; p99 52.3 ms → 4.1 ms.<br>
  [How it was measured](notes/pocketchess-state-sync.md#a-latency-bug-the-measurement-found) · 2026-12-10 · `856c106`
- **CornerClip.** Release binary, stripped, fat LTO.<br>
  Result: 14.7 MiB; links only libc, libm and libgcc_s.<br>
  [How it was measured](https://github.com/wise-dream/CornerClip/blob/main/.github/workflows/ci.yml) · 2026-12-10 · `9644a4a`
- **Veldria.** Production server swap for release 0.1.1, from “Building server…” to “Deployed”.<br>
  Result: about 40 s, reusing the image already accepted on the test world.<br>
  [How it was measured](https://github.com/wise-dream/Veloren/commit/8e53ca62d25e) · 2026-12-09 · `8e53ca6`
- **Veldria.** Rollback drill with a server that crashes and one that reports the wrong version.<br>
  Result: 27 of 27 checks passed; rolled back in 33 s and 108 s.<br>
  [How it was measured](https://github.com/wise-dream/Veloren/blob/266229404/distribution/server/test-server/rollback-test.sh) · 2026-12-07 · `2662294`
<!-- /portfolio:measurements -->

## Technologies

What the projects above are built with, not a list of everything I have touched:

- **Languages:** Go, TypeScript, Rust, Python
- **Data:** PostgreSQL, SQLite, MinIO (S3)
- **Back end:** Gin, Axum, WebSocket, Ollama and OpenAI-compatible model APIs
- **Front end and apps:** Vue 3, React Native Web (Expo), egui, iced
- **Delivery:** Docker, GitHub Actions, nginx, systemd, Linux servers

## How this work is done

Much of the code here was written with AI coding agents, mostly Claude Code, under my
direction. Commits co-written by an agent say so in their `Co-Authored-By` trailers. The
engineering notes cover what I decided and how each result was verified.

---

Open to interesting projects, freelance work and full-time roles. The profile data lives in
[`data/portfolio.json`](data/portfolio.json); [`scripts/render.py`](scripts/render.py) generates
the project, note and measurement sections from it.
