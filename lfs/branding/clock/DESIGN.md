# The clock through Tor

PrivOS never uses NTP: it is a plain UDP protocol that would leave the machine outside Tor (the kill switch drops it) and would tell
the whole path that this computer exists. `systemd-timesyncd` and `systemd-resolved` are masked on purpose. This directory holds
everything that sets the clock:

| File | What |
|---|---|
| `handler.py` | root helper behind `/run/privos/clock.sock` (group `power`): set the time, time zone, hardware clock mode; and since the automatic clock: `sync`, `auto`, and the `sync` part of `status` |
| `client.py` | `privos-clock` (`status`, `set`, `zone`, `rtc`, `sync [--wait]`, `auto on\|off\|default\|status`, `raw`) |
| `timesync.py` | the automatic clock: `privos-timesync.service` (the daemon), `privos-timesync-floor.service` (at boot), `timesync policy` |
| `timeshift.c` | a small `LD_PRELOAD` library that gives one throw-away Tor process an earlier clock (see "The probe") |
| `timesync-sources.conf` | the starter list of onion time sources (installed to `/usr/share/privos/`, a copy in `/etc/privos/` replaces it) |

Recipe: `stage2/95-timesync.sh`. Tests: `tools/timesynctest.py` (host, simulated world) and `tools/timesyncvmtest.py` (in the VM).
Shell: `shell/ClockSync.qml` (the card in *Settings > Language and time*).

## Where it runs

Only where Tor runs on this computer (`/run/privos/mode` = `standalone`). Behind the Tor gateway (`gateway` mode, the tor-vm-kit VM)
the gateway holds the clock and this one stays off; `privos-clock auto on` is refused there. The Private session uses the same
system service; it cannot switch it, and nothing is written to disk while it is active.

`/etc/privos/timesync.conf`: `AUTO=auto` (default: on in standalone mode), `AUTO=on` (the same, written down), `AUTO=off` (nothing touches
the clock by itself, not even at boot). `privos-clock auto off` writes it. The setting survives a reboot on an installed system; the
live image has no persistent state, so there it is back to `auto` after a reboot.

## The problem

Tor needs a clock that is right to within hours. The directory documents carry validity times, relays' TLS certificates have start and
end dates, and a client whose clock is too far off cannot even finish a handshake. On top of that, the clock a machine starts with is
unreliable: an empty hardware clock (1970), a dead battery, a computer that was off for months, hardware clocks that keep local time
(Windows on the same machine), virtual machines that were paused or restored, laptops that slept. Whatever fixes the clock must not
use the network outside Tor, and must not let one party set the clock to anything.

## What is trusted

Honestly, in this order:

1. **The image's build date** (`/usr/share/privos/build-epoch`, build time minus one hour): the clock is never set before it.
   That trusts whoever built the image, which you already do.
2. **The Tor directory authorities.** A consensus is signed by a majority of them; what it says (`valid-after`) is a lower bound on the
   real time. They are trusted already, for everything Tor does.
3. **The operators of the onion time sources**, but only two or more of *independent organisations* together (see "Fine"). An onion
   address is the service's public key, so nobody on the path can forge an answer; only the operator can lie.
4. **Your own clock**, within the limits below, when it already looks plausible: a clock that was right a minute ago is a better
   witness than anything on the network.

Not trusted: the network between you and Tor, DNS, any certificate authority, any NTP or HTTPS time source outside Tor.

## The floor

A time the real time is certainly not before: the largest of

- the build date,
- the largest floor saved on the disk (`/var/lib/privos/timesync/floor`, only ever grows, written at most every ten minutes and
  only when it grew by a minute, never while a Private session is active),
- `2024-01-01`,
- the lower bound of any consensus Tor holds: `valid-after − 360 s` (a consensus cannot be signed before `valid-after` minus the voting
  delay of 300 s; one more minute of slack). Between observations it grows with the monotonic clock (at most 0.1 % fast).

`privos-timesync-floor.service` runs before Tor at boot: a clock before the floor is stepped forward to it (not written to the hardware
clock). The floor is never raised by a manual set (you may be right and the floor wrong; that is the way out of a bad state).

## The stages

### Rough: the consensus (no third party)

- **Forward**: whenever the clock is behind the lower bound of a consensus Tor holds (cached or fresh), it is set to
  `max(bound + 60 s, floor)`. A machine that was off for a week reaches this the moment Tor reads its cache. If Tor was not ready,
  `tor.service` is restarted (no block) so it connects with the right clock.
- **Backward (clock far ahead of reality)**: Tor cannot bootstrap and the cached consensus cannot tell, because nothing in it is
  *newer* than a clock that is wrong in the future. This needs the **probe**.

#### The probe

When Tor is reachable but has not become ready for `T_STUCK` (120 s) (backoff: 10 minutes, doubling up to one hour; 30 minutes after
a success), or when the fine stage finds the sources saying a time later than the consensus window allows, the daemon starts a second
Tor of its own (user `tor`, a data directory on tmpfs under `/run/privos/timesync/probe`, `SocksPort 0`, the bridge lines of the
normal Tor when there are any) with `LD_PRELOAD=timeshift.so PRIVOS_FAKE_TIME=<floor>`. That process sees a clock that starts at the
floor and runs at real speed, which is certainly not ahead of reality. It fetches the consensus, the daemon reads `valid-after`,
`fresh-until` and `valid-until` over the control socket (`GETINFO consensus/valid-after` etc., which Tor answers for a signed consensus even
if it is not live), and kills it:

| The probe's consensus says | The clock is set to | Outcome |
|---|---|---|
| older than the one the main Tor holds, or more than 75 minutes older than the floor (the newest consensus is never older) | nothing | `probe-stale` |
| the clock is before the consensus's lower bound, or more than 300 s after `valid-until` | `max(floor, valid-after + 2400 s)` | `rough-set` |
| the clock lies inside | nothing | `ok-unchanged` (only recorded when the probe was started because Tor was stuck) |

The result is right to about **±1 hour**, which is enough for Tor, and the fine stage corrects the rest. The shim touches only that one
process: `clock_gettime(CLOCK_REALTIME/_COARSE)`, `gettimeofday`, `time`; nothing else on the machine sees the fake clock.

Limits of the probe, stated plainly:
- It works when the floor is **at most about a year behind reality** (relays choose the start of their certificates up to about a year
  before they restart; a client that is further behind sees certificates "from the future"). A machine that was off for more than a year
  with an old image has to be set by hand.
- With **obfs4 bridges** (or any bridge whose protocol checks the clock) the handshake needs the clock to within about an hour, so the
  probe cannot help; set the clock by hand once.
- A network attacker who controls *all* of the machine's traffic can replay an old signed consensus. That makes the rough stage
  believe it is earlier than it is, but never earlier than the floor (an older one is `probe-stale`). The fine stage cannot be fooled
  that way (onion services cannot be forged), but it refuses answers outside the consensus window, so the machine ends up with a wrong
  clock and a message, not with an attacker-chosen one beyond the floor.

### Fine: onion services (seconds)

`timesync-sources.conf`: one line per source, `POOL GROUP http://<v3 onion>[:port][/path]`. A pool is a set of sources that
fail together unlikely; services of one organisation share a GROUP (so one organisation counts once). Clear-web addresses are
refused by the parser, and the time of day is never taken from a certificate.

One run (`FINE_DEADLINE` 240 s in all):
1. For each pool, pick one random group, then a random member (up to three tries per pool), one after the other.
2. Each request is its own Tor circuit (random SOCKS user name and password, which the SOCKS port isolates on), a bare
   `GET` (no `User-Agent`, no cookies), and only the headers are read. `theta = Date + Age + 0.5 − (send time + round trip / 2)`.
   A round trip over `MAX_RTT` (30 s) is discarded. (The `Date` header has whole seconds; an onion round trip is about a second or
   two, so the result is good to a few seconds, not milliseconds.)
3. The **cluster** is the largest set of answers within `SPREAD` (15 s) of each other, with at least two members from at least two
   pools. The median of the cluster is the answer. Fewer than that: `too-few` or `disagree`, nothing moves.
4. `decide_step` (pure function, tested for the bounds below):

| The new time | Result |
|---|---|
| before the floor | `before-floor`, refused |
| outside the consensus window `[valid-after − 360 s, valid-until + 8 h]` (when Tor holds a consensus) | `out-of-window`, refused |
| differs from the clock by less than 3 s | `ok-unchanged` |
| differs by more than 36 h | `step-too-large`, refused (set it by hand) |
| clock *verified* and differs by more than 600 s | `ok-pending`: has to be seen again within 15 minutes with an answer that agrees to `SPREAD`; the check is repeated after a minute |
| anything else | `ok-set`: the clock is stepped (also written to the hardware clock) |

A "verified" clock is one a fine sync agreed with since boot, the last jump or the last manual set. An unverified clock (just booted,
manually set, or jumped) may move up to 36 h in one go because it is all there is to go on; a verified one moves at most 10 minutes
at once and needs a second look for more. If the clock was changed while a run was in flight, the run's result is discarded
(`clock-changed`).

**Schedule**: the first run 10 s after Tor is ready, then every 1 to 3 hours (random). A failed run is retried after 5 minutes, doubling
up to one hour (with 0–20 % jitter); no sources at all: the long backoff.

### Jumps

The daemon compares `now − CLOCK_BOOTTIME` (steady across everything except a set of the clock) and `now − hardware clock` once per
tick. A change of more than 5 s resp. 10 s means the clock was set from outside, the VM was paused or restored, or the machine was
suspended on a host that changed its clock: the clock counts as unverified again and a fine sync follows within 5–60 s.
(A paused VM with `-rtc clock=vm`, or a machine without a hardware clock, shows nothing; the next regular fine sync finds the
difference, and a big one needs the second look.)

### Hardware clock in local time (Windows next to PrivOS)

A clock that is off by *a whole number of quarter hours*, between 30 minutes and 14 hours, with *Hardware clock in local time* off,
looks like a hardware clock that keeps local time. The state then says `hint: "rtc-local"`, and the card and `privos-clock status`
suggest the switch. It is a hint only; nothing switches by itself, and it clears when the clock is within 60 s again. The
clock itself is corrected either way.

## What it reveals, and to whom

- **Rough, forward**: nothing leaves the machine; it only reads Tor's cache.
- **Probe**: a second Tor bootstrap for about a minute or two, with fresh guard choices: a network observer sees this machine talk to a
  few more relays than usual, exactly like a Tor start. It happens only when Tor is stuck or the sources disagree with the consensus.
- **Fine**: every 1–3 hours a burst of two to six short onion-service requests, each on its own circuit. Each source sees one request for
  `/` from a Tor circuit at the time it holds anyway; no address, no user agent, no cookie. Different sources do not learn that they
  were asked by the same client (separate circuits). A guard relay or a network observer of your first hop sees the *pattern*, regular
  bursts of onion-service circuits, which is a fingerprint of "a PrivOS" (or Whonix or Tails; they do similar). It sees no content.
  `privos-clock auto off` stops it; so does the Tor gateway.
- **The time zone** never leaves: the machine is on UTC and only the system clock's seconds are compared.

## Bounds, in one place

| Who | What they can do |
|---|---|
| one source, one organisation, one pool | nothing alone: two pools have to agree to 15 s |
| two or more colluding pools (a majority of the three) | move the clock inside the consensus window `[valid-after − 6 min, valid-until + 8 h]` and never before the floor, at most 36 h per step when unverified, 10 minutes per step when verified (a bigger one only after two agreeing runs 1–15 minutes apart). Roughly: up to about 11 hours ahead of the newest consensus, and the floor stops them going back |
| a source that stalls, or answers with a huge header | `HTTP_TIMEOUT` 75 s, `FINE_DEADLINE` 240 s, reading stops after about 32 KiB of headers |
| a source that lies about *everything* (date, `Age`) | the same as one source |
| the directory authorities (a majority) | whatever they can do to Tor anyway |
| a network attacker over all your traffic | block; or replay an old consensus: the rough stage goes back, but not before the floor |
| someone with root on the machine | set the clock anyway |

Accuracy: fine ±~2–5 s (an onion round trip), rough ±~1 hour. This is for hiding a *time zone* and for letting Tor work, not for
anything that needs milliseconds.

## What stays manual

- A clock more than 36 h off *and* no consensus to learn from (first boot of a new image on a machine with an empty hardware clock that
  cannot reach Tor, or an old image). `privos-clock set` or the card.
- A machine whose floor is more than about a year behind reality (see "The probe").
- Bridges that need a good clock to connect at all (obfs4): the probe cannot start; the clock has to be right to within about an hour
  before Tor can connect.
- A hardware clock in local time: the hint says so, you switch it.
- A deliberate wrong clock (testing): `privos-clock auto off`, then `set`.

## Facts about Tor this relies on

Read in the source of Tor 0.4.9.18 on the build host, **not** tested against the live network:

- Directory documents are fetched over the ORPort (`BEGIN_DIR`), after the TLS and link handshake, so certificate times apply.
- Ed25519 certificates are checked for expiry only, the RSA identity certificate with a slop of 2 days into the past and 30 days into
  the future. Relays pick the start of their signing certificate up to about a year before they restart, so a client whose clock is far
  *ahead* fails fast and one that is behind by less than about a year mostly works.
- A consensus counts as "reasonably live" when `valid-after − 24 h ≤ now ≤ valid-until + 24 h`; a consensus whose signatures check is stored even
  when it is not live, and the control port shows it (`GETINFO consensus/valid-after`, `fresh-until`, `valid-until`; error 551 when there is
  none). `status/circuit-established` and `status/bootstrap-phase` say whether Tor is ready.
- Tails (htpdate through Tor with three pools and a median) and Whonix (`sdwdate`: onion sources only, three pools, one random per pool, the
  median, a minimum time and the consensus window as bounds, step then slew) solve the same problem; this design takes the pool idea
  from them. The source list is not copied from either: see the header of `timesync-sources.conf`.

## Files and numbers

| Path | What |
|---|---|
| `/run/privos/timesync/state.json` | world-readable, written atomically: `{v, updated, enabled, why, mode, phase, tor, verified, last{at, kind, outcome, offset, n}, next, floor, hint}`; the card reads it, in the Private session too |
| `/run/privos/timesync/ctl.sock` | root only: `{"cmd": "sync" \| "manual" \| "reload"}` |
| `/var/lib/privos/timesync/floor` | the saved floor |
| `/etc/privos/timesync.conf` | `AUTO=` and expert overrides of every path and number in `timesync.py` (`PATHS`, `NUM`) |
| `/etc/privos/timesync-sources.conf` | your own source list (replaces the starter list) |

Outcomes (`last.outcome`): `ok-set`, `ok-unchanged`, `ok-pending`, `rough-set`, `floor-set`, `no-tor`, `tor-not-ready`, `no-sources`,
`too-few`, `disagree`, `out-of-window`, `before-floor`, `step-too-large`, `clock-changed`, `probe-failed`, `probe-unavailable`,
`probe-stale`, `off`, `error`. `privos-clock sync --wait` prints what the last one was in words.

## The starter list

29 addresses in three pools. The first pool is projects that run onion mirrors of their sites (the Tor Project, Debian, Riseup,
Systemli, a press-freedom hosting service), the second SecureDrop landing pages of newsrooms, the third other well-known onion sites. The addresses
come from the public list `onion.torproject.org` and from the default pools of Whonix's `sdwdate` (addresses are facts; the grouping is
ours). Checked offline: every address is a valid v3 onion address (checksum). **Not checked**: whether they are online right now,
answer plain HTTP on port 80, or keep an accurate clock. A dead source costs a retry, a source with a wrong clock is outvoted. The
list is meant to be edited: replace it with `/etc/privos/timesync-sources.conf`.

## Tests

`tools/timesynctest.py` runs the daemon's `Engine` against a simulated world (clock, hardware clock, Tor with the tolerances above,
onion services that are slow, down, wrong, or all liars): skews of hours, days and years in both directions, unreachable sources,
one liar among several, all liars, the bounds, hardware clock modes, jumps, reboots with and without a floor, the Private session,
`AUTO=off`, the probe cases, and 250 random worlds checked against invariants (never before the floor, never outside the window,
never a bigger step than allowed). The same file also runs the real network code (`fetch_date`, the control-port client) against
fake servers on loopback, and the root helper's `sync` and `auto` operations. `tools/timesyncvmtest.py` boots an image in a hermetic VM (no real
network) and checks the installed files and units, that the Private session can read the state but not switch it, the shim and the
start of the probe with the real Tor binary (it logs the fake date; with nothing to reach it gives up cleanly and leaves nothing
behind), and then the whole daemon against a stand-in for Tor's control and SOCKS ports and for the onion services: the first sync
after a hardware clock ten minutes behind, 3 hours ahead and 5 minutes behind, 3 days ahead (refused), the probe against a fake Tor
that sees a consensus, one liar among three pools, pools that disagree, fresh SOCKS credentials per request, `privos-clock auto
off|on|default`, the floor file and a reboot with an emptied hardware clock, `AUTO=off` at boot, and the gateway mode (the mode file says `gateway`: the service is skipped and `privos-clock` says why).
With `--ui` the real shell shows
the card. None of this shows that real onion services answer, or that a real Tor on the live network behaves as read in its source.

On 2026-12-26 `tools/tornettest.py` ran on the live network, in a VM that reads its own hardware clock. Five days ahead: rough step
-432394 s, fine step +396 s, right after 104 s. Reset to 2020 with an image of sixty days ago: rough step +5181043 s, fine step +3903 s,
about a minute after the start. Reset to 2020 with a fresh image (52 minutes behind): rough step +1378 s, then four sources timed out in the
first round, and the second one, five minutes later, made it right (+3136 s): 615 s in all. All 29 sources were asked once: 28 answered,
`economist` did not (three tries on that day; it is not in the list any more), `metager` was 4.1 s ahead, all others within half a second.
