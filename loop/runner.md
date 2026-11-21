# The loop's runner on the Mac

**Retired 2026-11-13: no GitHub Actions, so no runner.** Merges reach `loop/scripts/on_github.py`, which runs the loop, from the ship merge paths, and a merge made elsewhere reaches the PR's Pane as the `pr.merged` event of its watch (`runpane pr watch`, sf#343), which `loop/scripts/merge_event.py follow` (launchd `dev.dartdesk.merge-follow`) turns into the merge event. Our own GitHub pollers are retired. The runner setup below is kept for history only; unregister the runner. The loop starts the next unblocked tickets by itself within loop.yaml's `autostart` room, and the owner's `start <n>` starts one at once, each as an AO worker session (`ao spawn --project <p> --issue <n>`). AO owns the session and its worktree; the owner merges from the review page's local Merge link.

```mermaid
flowchart LR
  A[PR merged through AO] --> G[GitHub]
  B[CI finished] --> G
  C[issue labelled or closed] --> G
  G -- pushes the job --> R[runner on the Mac, label ticket-loop]
  R --> O[on_github.py: fast-forward software-factory main, log event]
  O --> L[run_loop.py: housekeep, sweep, list, dispatch]
  L --> N[needs-review.md: what can start, nothing posted on GitHub]
  N -- owner: start n --> S[run_loop.py --start n]
  S --> AO[launch.py: ao session ls, then ao spawn --project p --issue n]
  AO --> W[AO worker: build, review page, ao review trigger]
  W -- owner: ship --> M[ao pr merge --expected-head-sha] --> A
```

A runner serves one repository, so each repository whose merges reach the loop has its own, in `~/actions-runner/<repo>`: hackathon, software-factory, nestle-vn and paino (installed 2026-11-09). Each of those repositories carries a `ticket-loop.yml` that runs the loop from the Mac's main software-factory checkout (`LOOP_CHECKOUT`, default `~/Workspace/software-factory`). Set one up under the owner's own `gh` login:

```bash
REPO=ThangVuNguyenViet/software-factory   # or ThangVuNguyenViet/hackathon, Braise-Lab/nestle-vn, Braise-Lab/paino
DIR=~/actions-runner/${REPO#*/}
mkdir -p "$DIR" && cd "$DIR"
curl -sL -o runner.tgz "$(gh api repos/actions/runner/releases/latest --jq '.assets[] | select(.name | test("osx-arm64.*tar.gz$")) | .browser_download_url')"
tar xzf runner.tgz && rm runner.tgz
./config.sh --unattended --url "https://github.com/$REPO" --labels ticket-loop --name "$(hostname -s)-loop" \
  --token "$(gh api -X POST "repos/$REPO/actions/runners/registration-token" --jq .token)"
./svc.sh install
# svc.sh writes SessionCreate into the LaunchAgent, which runs jobs in a fresh security session without the
# login keychain, so gh has no token and GitHub answers with its anonymous limit. Remove it before starting.
plutil -remove SessionCreate ~/Library/LaunchAgents/actions.runner.${REPO/\//-}.$(hostname -s)-loop.plist
./svc.sh start
```

The runner's PATH may lack `ao`; the loop then uses the app's copy (`/Applications/Agent Orchestrator.app/Contents/Resources/daemon/ao`), or `LOOP_AO`. Stop one with `./svc.sh stop` in its folder. Remove it with `./svc.sh uninstall && ./config.sh remove --token "$(gh api -X POST "repos/$REPO/actions/runners/remove-token" --jq .token)"`. `autostart.launch: false` in loop.yaml keeps the loop from starting anything by itself.

The repositories are private, so only their members' merges and changes reach these runners, and the job checks out no PR code.
