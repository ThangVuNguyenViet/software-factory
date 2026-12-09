# Keeping a stacked PR's diff to its own change (sf#873)

Date: 2026-12-08. For the sf#873 design session.

## What happened (verified from git and GitHub)

- PR #688 (#679) had base `ThangVuNguyenViet/software-factory-652-build`, the branch of PR #663, still open.
- Of its 59 commits, 8 are "Merge pull request #N" or "Merge the #N branch". Seven (`56f4a074` #680, `224b7a16` #659, `3ba5473a` #653,
  `0513a741` #667, `95efbde2` #671, `29428024` #678, `db474c30` #684, `92ca019e` #666) are on `origin/main`: main's own merge commits,
  brought in when the implementor ran `git merge origin/main`. Only `8ecb7521` ("Merge the #652 branch (PR #663): this PR stacks on it")
  merged another task's branch, its own base.
- GitHub shows a PR's diff against its base. #663's branch had not taken main since those PRs merged, so #688's diff carried all of them:
  +4,513 / -4,593.
- #688 merged into #663's branch at 2026-12-06T16:47:06Z and #679 closed the same second; the code was not on main. The 8 Dec rescope
  rebuilt #663 from main with only the two #679 commits; #663 is still open.
- `dispatcher/prs.py#merged` reads any MERGED PR as the task's merge, whatever its base. `sdlc/WORKFLOW.md` step 8 tells every builder
  to `git merge origin/main` before worker-done; `dispatcher/stack.py#brief` tells a stacked one to merge its base. The two collide.

## How stacking tools keep each PR its own diff

- git-town: a child branch syncs from its parent, never from main directly; `git town sync` syncs the parent first, then the child.
  https://www.git-town.com/commands/sync and https://www.git-town.com/stacked-changes
- Graphite: `gt sync` pulls trunk and restacks every branch onto its updated parent bottom-up (`gt restack`), so each PR's diff against
  its parent is its own change. https://graphite.dev/docs/command-reference and https://graphite.dev/docs/restack-branches
- GitHub: when a base branch is deleted after its PR merges, open PRs on it are retargeted to the default branch.
  https://github.blog/changelog/2020-05-19-pull-request-retargeting/ ; the branch-update API updates a PR's head with its base:
  https://docs.github.com/en/rest/pulls/pulls#update-a-pull-request-branch
- ghstack and spr manage one PR per commit and rewrite bases themselves (force-push); this repo's guardrails avoid history rewrites.

Common rule: the branch on top takes trunk only through the branch below it, bottom-up.
