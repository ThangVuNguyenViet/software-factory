# Page keeper verification (#721) and the fixes it turned up

Owner, 7 Dec 2026: "why page keep dying? have we fixed & merge & sync/apply the fix?" then "PLEASE VERIFY".
Grill session: `~/.grill-with-ui/sessions/Users-vietthangvunguyen-Workspace-software-factory/20261207-030612`.

## What was verified

| Machine | HEAD | Pull | Page keeper line | Page test |
| --- | --- | --- | --- | --- |
| Mac | `ab356a7` at 03:00 (after the keeper merge `13fc72f`), `7dbf8ac` at 09:00; loop pid 82598 restarted on new code at 02:51 | `git pull --ff-only` exit 0 at 03:00 and 09:00; no pull failure in the loop log since 02:51 | 02:54:01 `page-keep` x4 (brother-vm pages, failed: ssh); 04:06 `did: tunnel, up: true` x18 (brother-vm back) and `did: serve, up: true` x3 (Mac) | Page served from an Orca terminal on :47210, terminal closed 03:05:33 (page dead), keeper served it again 03:06:56 (`did: serve, up: true`, parent pid 1) |
| brother-vm | `e5b5245`, contains `13fc72f` but 40 behind main; pulled to `7dbf8ac` at 08:58, exit 0 | ok | the keeper runs on the Mac only; it reopened all 18 brother-vm tunnels at 04:06 by itself | its pages answered through the Mac at 08:58 (all grill pages up) |

Sleep test (owner answer q4 = run it now), 7 Dec 09:01 to 09:17:
- 09:01 `pmset sleepnow` with Orca's keep-awake hold on: only the display turned off (DarkWake); 24 of 24 pages answered after.
- 09:03 hold lifted, `pmset sleepnow`: real sleep 09:03:14, DarkWake 09:03:24; Orca put its hold back by itself at 09:03:38. Pages right after wake and 4 minutes later: 24 of 24 up.

Pages dead during the check, by Needs-you item:
- 03:00 to about 04:06: the 14 brother-vm pages (items 210, 213, 215, 216, 220, 232, 235, 236, 237, 239, 241, 243, 251, 263). They came back on their own when brother-vm's tunnel came back.
- 08:58: four review pages: sf#709, sf#703, carehub#1157 (item 236), paino#173. Their page server had died but their listener lived, so the tick saw them as running and never restarted them. Re-served at 08:59 by ending the stale listeners; the next tick restarted all four (09:01, HTTP 200).

## What broke, and why

1. **brother-vm is a mini PC at the owner's brother's place, about 10 km away, on Wi-Fi, not a cloud VM** (Win element M600, `wlp3s0` 192.168.1.5 on that home's own network, both Ethernet ports down; signal -41 dBm, 550,621 missed beacons). Its cloudflared lost its connections at 20:04Z, 20:20Z and 20:23Z on 6 Dec (`lookup region1.v2.argotunnel.com: i/o timeout`, `no recent network activity`): its connection blinking. Tailscale is installed there but signed out; the Mac has none. No cloud sign-in can restart it; the owner's q1 answer (B, "I restart it myself, now and next time") becomes ticket 4.
2. **A page whose machine is unreachable leaves the waiting list.** `open_for_owner` returns no url on a `FocusError`, so the tick does not list the page; the keeper stops trying it and Needs you plans to close its item.
3. **A review page whose server died is never restarted.** `reviewsession.ensure` checks only the listener pid, not `server_pid`.
4. **"Cannot fast-forward to multiple branches"**: two `git pull` in the dispatcher checkout at the same moment. Reproduced 40 of 40 in a copy. Harmless but noisy; a later pull catches up.
5. **Git author `t <t@t>` in the shared checkout's own config** since 21 Nov (197 commits in two days), and two direct pushes to main without a PR (`ab356a7` 02:51, `8cd1312` 03:02).

## Tickets (owner answers q2, q3, q5 = A; q1 = B; 7 Dec 2026)

| # | Ticket | Verification |
| --- | --- | --- |
| 1 | Keep a page on the waiting list while its machine is unreachable (marked unreachable); the keeper keeps trying; Needs you keeps its item. | Formal: extend the page lifecycle statechart (listed, up, unreachable, re-served, answered) with /statechart; the "listed until answered" rule is checked over every path, and the paths become tests. A user flow (Needs you), so also a live check: block the tunnel, see the item stay. |
| 2 | A review page whose server process died is restarted: `ensure` treats a dead `server_pid` as dead. | Unit test with a dead server pid and a live listener; live check by killing one review page server. |
| 3 | One pull at a time in the dispatcher checkout (a lock), and `fetch` then `merge --ff-only origin/main` instead of `pull`. | Test: two concurrent updates in a temp clone, both end at the new head, no "multiple branches" error. No formal model: the lock is the whole design. |
| 4 | brother-vm reachability (owner q6 = A, 7 Dec): Tailscale as a second way in when Cloudflare fails, and a Needs-you line when brother-vm is unreachable over 5 minutes). | Live check from the Mac with the Cloudflare path blocked. |
| 5 | Restore the owner's git author in the shared checkout, find and fix the test that wrote `t <t@t>` into the real repo config, and find how `ab356a7` and `8cd1312` reached main without a PR. | Test: the test suite leaves `.git/config` unchanged (hash before and after). |

## Interfaces and seams

```python
# bin/dispatch (ticket 1): the waiting-list entry carries the page even when it could not be opened
WAITING.append({..., 'url': url_or_last_known, 'reachable': bool})
# dispatcher/reviewsession.py (ticket 2)
def _alive_session(info: dict) -> bool: ...   # listener pid and server pid both alive
# dispatcher/host.py (ticket 3)
def update_code(root: Path = None) -> bool: ...  # flock on <git-dir>/dispatch-pull.lock; fetch origin main; merge --ff-only origin/main
```

## Out of scope

- Moving the dispatcher or the pages off the Mac.
- Replacing brother-vm's hardware or network beyond what q6 decides.
