# Releasing a fork of a large Rust game: builds and deploys that check themselves

**Project:** [Veldria](https://github.com/wise-dream/Veloren), an unofficial fork of
[Veloren](https://gitlab.com/veloren/veloren) (GPL-3.0). The game, engine, assets and network
protocol are Veloren's. This note covers only the release and operations layer the fork adds.<br>
**Period:** 2026-12-03 to 2026-12-09.<br>
**Code at:** [`8a3e723`](https://github.com/wise-dream/Veloren/tree/8a3e7232a969de2590450d53be0d6a750dd99ec0).<br>
**How it was built:** I developed it with Claude Code. I set the requirements, made the release
decisions, accepted each release on the test world, and operate the servers.

## The problem

A Veloren client refuses to play quietly with a server built from a different commit. It
compares the git hash and commit time the server reports, and it warns on any mismatch. So a
fork that wants its own players needs three things:

1. client builds for Windows and Linux that players can download;
2. a game server that always runs exactly the commit of the client players have;
3. a way to change both without losing anyone's characters.

All of this had to run on one rented host that also serves other projects.

## Constraints

- **No inbound access to the host from CI.** No server keys in GitHub, no uploads to the server.
- **No heavy builds on CI's behalf on the host.** The client build takes 15–40 minutes per
  platform. The host serves other production services.
- **Native Windows binaries.** MSVC, without asking players to install a VC++ runtime.
- **GPL corresponding source** must be available for every binary that is distributed.
- **The official launcher cannot help.** Airshipper only downloads official builds.

## Options considered at the time

The fork's operations handbook
([`distribution/README.md`](https://github.com/wise-dream/Veloren/blob/8a3e7232a969de2590450d53be0d6a750dd99ec0/distribution/README.md),
added in `c274e11` on 2026-12-07, written in Russian) records why each choice was made. The
reasons below are translated from it.

- **Build clients in GitHub Actions** rather than build on the game host. Native MSVC without cross-compiling, clean environments, no load on the host.
- **Serve downloads from the game host** rather than link players to GitHub Releases. Anyone who can reach the game server can reach the site; nginx serves large files with resume. GitHub Releases stay as staging and archive.
- **The host pulls releases** rather than cI pushes to the host. No server credentials stored in GitHub; the server accepts no inbound uploads.
- **Deploy the server from the latest **stable release**** rather than deploy every push to `master` (the first version did this). Client and server must be built from the same commit.
- **No custom launcher** rather than fork Airshipper. Players get a plain archive: unpack and play.

## What was built

```mermaid
flowchart TD
    tag["tag wd-vX.Y.Z"] --> ci["GitHub Actions: build Linux and Windows,<br/>check binaries and licences"]
    ci --> rel["GitHub Release: draft, verify uploads, publish"]
    rel -- "polled every 2 min" --> vdist["vdist on the host:<br/>verify again, atomic publish"]
    vdist --> site["Download site"]
    vdist -- "stable releases only" --> cd["deploy.sh: backup, swap,<br/>protocol check, rollback"]
    cd --> server["Game server"]
    server -- "reports its commit" --> vdist
```

The design rests on one idea: **every stage checks the output of the stage before it, and
nothing is announced until the stage after it confirms it.**

### 1. CI publishes only what it verified

The release is created as a draft. The workflow then lists the uploaded assets with their sizes
and diffs that list against the local files. The release becomes public only if the two match.

```bash
# .github/workflows/client-release.yml
gh release view "$TAG" -R "$GITHUB_REPOSITORY" --json assets \
  --jq '.assets[] | "\(.name) \(.size)"' | sort > uploaded.txt
for f in ./*.zip SHA256SUMS release.json; do echo "$(basename "$f") $(stat -c %s "$f")"; done | sort > local.txt
diff -u local.txt uploaded.txt
gh release edit "$TAG" -R "$GITHUB_REPOSITORY" --draft=false --latest="$latest"
```

Earlier stages are gates too:

- The tag format is validated, and a stable tag must be on `master` with a changelog section.
- Each binary is executed once, and its embedded version string is checked.
- `check-binary.sh` checks dynamic dependencies, the glibc ceiling and the Windows subsystem.
- A licence generator fails on any compiled crate without licence metadata.

([workflow](https://github.com/wise-dream/Veloren/blob/8a3e7232a969de2590450d53be0d6a750dd99ec0/.github/workflows/client-release.yml))

### 2. The host verifies the release again, then publishes it atomically

A systemd timer runs `vdist sync` every 2 minutes. For each release it does the following:

1. Downloads the files to a staging directory.
2. Checks size and SHA-256 against `release.json` and `SHA256SUMS`.
3. Tests the CRC of every file inside every zip.
4. Checks that `BUILD_INFO` names the same commit as the tag.
5. Moves the directory into the public tree with a single `rename`.

A half-downloaded release is never visible.

### 3. The deploy is accepted over the game protocol, not by a port check

`deploy.sh` runs as a long-lived service. When the target commit changes, it does the following:

1. Builds (or reuses) an image for that commit.
2. Stops the server gracefully.
3. Archives player data and checks that the archive actually contains the character database.
4. Starts the new image.

A container health check only proves that a port is open. So the deploy is accepted only when
the server, asked over the real game protocol, reports the commit it was meant to run:

```bash
# distribution/server/game/deploy.sh
# The healthcheck only proves the port is open. This speaks the game protocol and compares the
# git hash the server reports with the commit we meant to run (what a client compares, too).
version_ok() { # sha
    local i
    for i in 1 2 3 4 5 6; do
        if python3 "$PROBE" 127.0.0.1 "$GAME_PORT" --expect-hash "${1:0:8}" --timeout 10 >/dev/null 2>"$STATE/probe.err"; then
            log "game protocol check: server runs ${1:0:8}"
            return 0
        fi
        sleep 10
    done
    log "game protocol check failed: $(tail -1 "$STATE/probe.err")"
    return 1
}
```

If any step after the stop fails, `rollback` takes over. It restores player data from the
verified archive and keeps the failed version's data aside for inspection. Then it starts the
previous image and **checks the previous version over the protocol as well**, because a
rollback that is not verified is just a second unverified deploy. The rollback runs with
`set +e` and checks every step by hand, so it never stops half-way.
([full function](https://github.com/wise-dream/Veloren/blob/8a3e7232a969de2590450d53be0d6a750dd99ec0/distribution/server/game/deploy.sh#L167-L194))

### 4. The site announces a release only after the server runs it

A stable release enters the site's state as `pending_server`. It becomes `live` only when the
deploy script has recorded that same commit as deployed. Players never see a download that the
server cannot accept.

## The check that paid for itself

On 2026-12-07 the first deploy of `wd-v0.1.0-rc.3` was rolled back automatically. The new
server answered on its port but reported the *previous* commit over the protocol. The cause:
`common/build.rs` has no `rerun-if` directives, so an incremental build in which `common/` did
not change kept the old version hash. A port-level health check would have passed, and every
player would have been warned of a version mismatch. The fix makes the version explicit:

```bash
# common/build.rs has no rerun-if directives, so on an incremental build in which common/
# did not change it would keep the previous commit's hash. rustc tracks this variable.
tag=$(git describe --exact-match --tags HEAD 2>/dev/null || true)
export VELOREN_GIT_VERSION="$tag/${SHA:0:8}/$(git log -1 --format=%ct HEAD)"
```

The release gates caught two more defects before anything was published:

- A Windows build linked as a console application
  ([run](https://github.com/wise-dream/Veloren/actions/runs/47776686674)).
- A vendored crate without licence metadata
  ([run](https://github.com/wise-dream/Veloren/actions/runs/48151109649), fixed in `a2f4217`).
  As the fix commit notes, dev builds do not run that step, so only the release candidate
  caught it.

## Verification

- **Fault injection: the new server corrupts its database and exits.** Rolled back; configs byte-identical, row counts equal, SQLite `integrity_check` ok; 33 s. <sub>Source: `rollback-test.sh`, test world, 2026-12-07, recorded in the handbook.</sub>
- **Fault injection: healthy server reporting the wrong version.** Rolled back; 108 s (longer: the protocol check retries before it gives up). <sub>Source: same.</sub>
- **All assertions in both scenarios.** 27 / 27 passed. <sub>Source: same.</sub>
- **Production swap for 0.1.1.** ~40 s from "Building server…" to "Deployed" (image reused from the test world). <sub>Source: public [commit statuses](https://github.com/wise-dream/Veloren/commit/8e53ca62d25e).</sub>
- **Login server unit tests.** 23 / 23, rerun 2026-12-10 in a clean container. <sub>Source: `test_authd.py`.</sub>

## Trade-offs (my reading now, not recorded at the time)

- **Polling instead of webhooks.** It is simple and needs no inbound access or secrets. The cost
  is up to about 2.5 minutes of extra latency between a release and the deploy, which does not
  matter at the current pace (two stable releases in the first week).
- **Server builds run on the production host** at the lowest CPU priority, 6–9 minutes per
  commit. That is acceptable at this release rate. A busier host would need the server image to
  be built in CI and pulled.
- **One host, no redundancy.** Rollback protects against bad releases, not against losing the
  machine.

## What is still missing

- The protocol probe, the main compose file and the CD service unit exist only on the host, so
  the system cannot yet be rebuilt from the repository alone.
- Checksums come from the same GitHub release they verify. That proves integrity, not
  authenticity; signing (for example with minisign) is the next step.
- Rolling a release back does not undo database migrations made by the newer version. This is
  not documented or tested yet.
- `deploy.sh` and `vdist.py` have no automated tests outside the live host; the fault-injection
  drill runs on the test world.
- The fork is behind upstream, and the rewritten login UI will make merges conflict-prone.
