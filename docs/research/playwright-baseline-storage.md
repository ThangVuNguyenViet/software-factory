# Playwright Visual-Regression Baseline Storage & Review

**Question:** Where should a repo keep Playwright visual-regression baselines (~28 MB of PNGs per web app, growing), and what is the state of the art for storing and reviewing them?

*Evidence policy:* Primary sources only (official docs, pricing/limits pages, package READMEs, GitHub issues), marked `[read in full]` or `[skimmed]` in Sources. Verified facts are separated from `[Inference]` (arithmetic and trade-offs).

---

## 1. Playwright Snapshot Features & Gaps

**Facts.**
- `expect(page).toHaveScreenshot()` stores PNGs beside each test (`<spec>-snapshots/<name>-<project>-<platform>.png`) and docs recommend committing them to `git` ([Playwright Visual Comparisons](https://playwright.dev/docs/test-snapshots)).
- Lossless WebP (`expect.toHaveScreenshot.type = 'webp'` or `.webp` filename) is supported natively ([Playwright Visual Comparisons](https://playwright.dev/docs/test-snapshots)).
- `snapshotPathTemplate` / `expect.toHaveScreenshot.pathTemplate` customize paths using `{testDir}`, `{testFilePath}`, `{projectName}`, `{platform}`, `{arg}`, `{ext}`, etc.; `snapshotDir` is discouraged ([Playwright TestConfig](https://playwright.dev/docs/api/class-testconfig)).
- `--update-snapshots` (`-u`) supports `all`, `changed` (default for bare `-u`), `missing`, `none`, and `default` (writes missing files but fails so CI cannot silently pass); `ignoreSnapshots: !process.env.CI` skips snapshot checks locally ([Playwright CLI](https://playwright.dev/docs/test-cli), [Playwright TestConfig](https://playwright.dev/docs/api/class-testconfig)).
- Playwright warns rendering varies by host OS, hardware, settings, power source, and headless mode ([Playwright Visual Comparisons](https://playwright.dev/docs/test-snapshots)).
- On May 8, 2026, Playwright closed both native remote storage (`#29227`, S3/Azure) and `--cleanup-snapshots` (`#34775`, removing obsolete baselines) as **not planned** ([playwright#29227](https://github.com/microsoft/playwright/issues/29227), [playwright#34775](https://github.com/microsoft/playwright/issues/34775)).

**Inference.** Playwright gives strong path control and WebP compression, but delegates remote storage, orphan-PNG pruning, and team approval UIs to external tooling.

---

## 2. Storage Options Compared

| Option | Free Quota & Limits (Facts) | Cost & Overages (Facts) | Trade-offs (Facts + `[Inference]`) |
| --- | --- | --- | --- |
| **Plain Git** (GitHub) | Repo `< 1 GB` ideal, `< 5 GB` strongly recommended, `10 GB` `.git` max; file warn `50 MiB`, block `100 MiB`; PR diff max `300` files & **`25` renderable images** ([Large Files](https://docs.github.com/en/repositories/working-with-files/managing-large-files/about-large-files-on-github), [Repo Limits](https://docs.github.com/en/repositories/creating-and-managing-repositories/repository-limits)). | $0 within limits. | Zero setup, atomic branch baselines. `[Inference]` PNGs delta-compress poorly, growing `.git` by ~28 MB per full app refresh; PRs touching >25 PNGs truncate GitHub image diffs. |
| **Git LFS** (GitHub) | Free/Pro/Free Org: **10 GiB storage + 10 GiB/mo bandwidth**; Team/Enterprise: **250 GiB + 250 GiB/mo**; file max `2–5 GB` ([Git LFS Billing](https://docs.github.com/en/billing/concepts/product-billing/git-lfs), [About LFS](https://docs.github.com/en/repositories/working-with-files/managing-large-files/about-git-large-file-storage)). | Metered overages (data packs removed): **$0.07/GiB-mo storage**, **$0.0875/GiB-mo download** ([GitHub Changelog](https://github.blog/changelog/2024-06-03-new-enterprise-accounts-have-metered-billing-for-git-lfs)). | Actions downloads consume owner bandwidth ([Git LFS Billing](https://docs.github.com/en/billing/concepts/product-billing/git-lfs)). Removing LFS files from history **does not free LFS quota**—GitHub Docs require **deleting/recreating the repo** or support ([Removing LFS](https://docs.github.com/en/repositories/working-with-files/managing-large-files/removing-files-from-git-large-file-storage), [git-lfs#4115](https://github.com/git-lfs/git-lfs/issues/4115)). Unpulled pointers break Playwright ([playwright#23012](https://github.com/microsoft/playwright/issues/23012)). |
| **GitHub Releases** | **1,000 assets/release**, `< 2 GiB`/file, **no total size or bandwidth limit**; tag-based ([About Releases](https://docs.github.com/en/repositories/releasing-projects-on-github/about-releases)). | $0. | `[Inference]` Tag coupling makes per-PR baselines awkward; 1,000-asset cap forces tarballs rather than per-image fetching, with no PR visual diff UI. |
| **Object Storage + Manifest** (e.g., R2 + `manifest.json`) | **Cloudflare R2 Free:** `10 GB-mo/mo`, `1M` Class A writes, `10M` Class B reads, **$0 egress** ([R2 Pricing](https://developers.cloudflare.com/r2/pricing/)). *(Actions Artifacts: `500 MB` Free / `2 GB` Team, `$0.25/GB-mo`; [Actions Billing](https://docs.github.com/en/billing/concepts/product-billing/github-actions)).* | **R2 Standard:** `$0.015/GB-mo`, `$4.50/M` Class A, `$0.36/M` Class B, free deletes ([R2 Pricing](https://developers.cloudflare.com/r2/pricing/)). | GitHub recommends object storage for generated files ([Repo Limits](https://docs.github.com/en/repositories/creating-and-managing-repositories/repository-limits)). `[Inference]` Content-addressed (`sha256`) PNGs in R2 + small git-tracked `manifest.json` keeps clones tiny and branch-atomic, requiring custom scripts or OSS [`reg-suit`](https://github.com/reg-viz/reg-suit) (S3/GCS + HTML diff reports). |

---

## 3. Hosted Review Tools Compared

State-of-the-art teams store baselines in cloud visual-review platforms tied to git commit history and approve diffs in a PR check rather than committing PNGs.

| Tool | Free Tier (Facts) | Paid Entry (Facts) | Playwright Support & Caveats (Facts) |
| --- | --- | --- | --- |
| **Argos** | **Hobby:** $0 forever, **5,000 shots/mo** (hard stop), private/commercial OK, **1 individual dev** (no team reviews). OSS sponsoring available ([Argos Pricing](https://argos-ci.com/pricing), [Argos Plans](https://argos-ci.com/docs/learn/billing-and-subscription/pricing-plans)). | **Pro:** **$100/mo** (35k shots, team review, **$0.004/extra**) ([Argos Pricing](https://argos-ci.com/pricing)). | `@argos-ci/playwright` (50 MB/file max); git merge-base baselines (5,000 commits); Chromium font-hinting flags, sharding, agent CLI/REST API ([Playwright Ref](https://argos-ci.com/docs/reference/playwright), [Baseline Build](https://argos-ci.com/docs/learn/platform-fundamentals/baseline-build), [Migration](https://argos-ci.com/docs/learn/how-to-guides/migrate-to-argos/from-playwright-native-screenshots)). |
| **Lost Pixel** | Page lists **7,000 shots/mo**, 5 repos ([Lost Pixel Pricing](https://www.lost-pixel.com/pricing)). | Page lists **$100/mo** (40k shots, $0.006/extra) ([Lost Pixel Pricing](https://www.lost-pixel.com/pricing)). | **Sunsetting / Do Not Adopt:** OSS repo **archived Apr 22, 2026**; founders announced *"We're sunsetting Lost Pixel... joining Figma"* ([Repo](https://github.com/lost-pixel/lost-pixel), [Blog](https://www.lost-pixel.com/blog/lost-pixel-team-is-joining-figma)). |
| **Chromatic** | **Free:** $0/mo, **5,000 billed snapshots/mo**, **Chrome only**, unlimited collaborators ([Chromatic Pricing](https://www.chromatic.com/pricing)). | **Starter:** **$179/mo** (35k snapshots, $0.008/extra, adds Safari/Firefox/Edge) ([Chromatic Pricing](https://www.chromatic.com/pricing)). | `@chromatic-com/playwright` uploads DOM/CSS archives rendered via prebuilt Storybook. **Chrome mandatory**; **TurboSnap unsupported with Playwright** ([Chromatic Docs](https://www.chromatic.com/docs/playwright/)). |
| **Percy** (BrowserStack) | **Free:** $0/mo, **5,000 shots/mo**, unlimited users/projects, **30-day** history; desktop browsers ([Percy Plans](https://www.browserstack.com/docs/percy/overview/plans-and-billing), [Percy Pricing](https://www.browserstack.com/pricing?product=percy)). | **Desktop:** **$199/mo** annual (10k shots, $0.036/extra); **Desktop+Mobile:** **$599/mo** annual (25k, $0.048/extra); 12-mo history ([Percy Pricing](https://www.browserstack.com/pricing?product=percy)). | `@percy/playwright/dropin` intercepts `toHaveScreenshot()` (`@playwright/test >= 1.60`, default config, no custom `snapshotPathTemplate`). Usage counts `page × browser × width` ([Drop-in Docs](https://www.browserstack.com/docs/percy/references/playwright-tohavescreenshot), [Percy Plans](https://www.browserstack.com/docs/percy/overview/plans-and-billing)). |

---

## 4. What Could Not Be Verified

- **AWS S3 regional pricing table:** `https://aws.amazon.com/s3/pricing/` rendered dynamically in our fetch, so S3 Standard regional rates were not verified; Cloudflare R2 was used for verified object-storage rates.
- **GitHub LFS legacy copy vs. metered rollout:** `https://github.com/pricing` still displays legacy `$5/month for 50 GB` text while [Git LFS Billing](https://docs.github.com/en/billing/concepts/product-billing/git-lfs) states data packs were replaced by metered billing (`$0.07/GiB-mo` storage, `$0.0875/GiB-mo` bandwidth in [GitHub Changelog](https://github.blog/changelog/2024-06-03-new-enterprise-accounts-have-metered-billing-for-git-lfs)).
- **Lost Pixel shutdown date, Chromatic retention, & Percy Free overage behavior:** Lost Pixel's blog omitted a final SaaS turn-off date; `chromatic.com/docs/retention` returned empty; Percy's docs did not confirm whether Free hard-stops at 5,000/mo or bills overages.

---

## 5. Verdict: What to Do Now & When to Change

Thresholds below combine verified limits with arithmetic on `~28 MB`/app (`[Inference]`).

1. **Now (small repo: 1–2 apps, ~28–56 MB baselines, <500 MB `.git`):**
   - **Use plain git** with Playwright's `toHaveScreenshot()` (or **Argos Hobby** at $0 for 1 solo reviewer / OSS <= 5,000 shots/mo).
   - **Prevent bloat upfront:** standardize CI rendering in one Linux/Docker environment and omit `{platform}` in `snapshotPathTemplate` (avoids 2x `-darwin`/`-linux` duplicates); set `expect.toHaveScreenshot.type = 'webp'` for lossless compression; set `ignoreSnapshots: !process.env.CI` locally.
   - **Skip Git LFS on GitHub** (28 MB × ~350 CI clones/mo nearly hits the 10 GiB Free bandwidth cap, and deleted LFS objects stick to quota until repo recreation) and **skip GitHub Releases** (tag churn, 1,000-asset cap, no diff UI).
2. **When to Change:**
   - **At ~100 MB active baselines (3–4 apps), ~250–500 MB cumulative `.git` history, or PRs routinely changing >25 PNGs** (GitHub's PR image-diff limit):
     - **For team visual review UX (<= 35k shots/mo):** switch to **Argos Pro ($100/mo)** (lowest team entry price, Playwright sharding, agent API; pick Percy $199/mo or Chromatic $179/mo only if already standardized on BrowserStack or Storybook).
     - **For >35k shots/mo, $0 marginal cost, or agent-driven review:** move PNGs to **Cloudflare R2** (10 GB-mo & $0 egress free; `$0.015/GB-mo` after) keyed by `sha256` with a git-committed **`manifest.json`** (`screen -> sha256`), plus Playwright HTML/diff artifacts or `reg-suit`.
   - **Hard ceiling — 1 GB `.git` size** (GitHub's `"ideally less than 1 GB"` mark): migrate baselines out and prune history with `git filter-repo` well before 5 GB.

---

## Sources

- Playwright: [Visual comparisons](https://playwright.dev/docs/test-snapshots) `[read in full]` · [CLI](https://playwright.dev/docs/test-cli) `[read in full]` · [TestConfig](https://playwright.dev/docs/api/class-testconfig) `[skimmed]` · [#29227](https://github.com/microsoft/playwright/issues/29227) `[read in full]` · [#34775](https://github.com/microsoft/playwright/issues/34775) `[read in full]` · [#23012](https://github.com/microsoft/playwright/issues/23012) `[read in full]`
- GitHub & Storage: [About large files](https://docs.github.com/en/repositories/working-with-files/managing-large-files/about-large-files-on-github) `[read in full]` · [Repository limits](https://docs.github.com/en/repositories/creating-and-managing-repositories/repository-limits) `[read in full]` · [About Git LFS](https://docs.github.com/en/repositories/working-with-files/managing-large-files/about-git-large-file-storage) `[read in full]` · [Git LFS billing](https://docs.github.com/en/billing/concepts/product-billing/git-lfs) `[read in full]` · [Metered LFS changelog](https://github.blog/changelog/2024-06-03-new-enterprise-accounts-have-metered-billing-for-git-lfs) `[read in full]` · [GitHub Pricing](https://github.com/pricing) `[skimmed]` · [Removing Git LFS files](https://docs.github.com/en/repositories/working-with-files/managing-large-files/removing-files-from-git-large-file-storage) `[read in full]` · [git-lfs#4115](https://github.com/git-lfs/git-lfs/issues/4115) `[read in full]` · [About releases](https://docs.github.com/en/repositories/releasing-projects-on-github/about-releases) `[read in full]` · [Actions billing](https://docs.github.com/en/billing/concepts/product-billing/github-actions) `[read in full]` · [Cloudflare R2 pricing](https://developers.cloudflare.com/r2/pricing/) `[read in full]` · [reg-suit README](https://github.com/reg-viz/reg-suit) `[read in full]` · [reg-suit releases](https://github.com/reg-viz/reg-suit/releases) `[skimmed]`
- Hosted Tools: [Argos pricing](https://argos-ci.com/pricing) `[read in full]` · [Argos plans](https://argos-ci.com/docs/learn/billing-and-subscription/pricing-plans) `[read in full]` · [Argos Playwright](https://argos-ci.com/docs/reference/playwright) `[read in full]` · [Argos baseline build](https://argos-ci.com/docs/learn/platform-fundamentals/baseline-build) `[read in full]` · [Argos migration](https://argos-ci.com/docs/learn/how-to-guides/migrate-to-argos/from-playwright-native-screenshots) `[read in full]` · [Lost Pixel repo](https://github.com/lost-pixel/lost-pixel) `[read in full]` · [Lost Pixel sunset post](https://www.lost-pixel.com/blog/lost-pixel-team-is-joining-figma) `[read in full]` · [Lost Pixel pricing](https://www.lost-pixel.com/pricing) `[read in full]` · [Lost Pixel home](https://www.lost-pixel.com) `[read in full]` · [Chromatic pricing](https://www.chromatic.com/pricing) `[read in full]` · [Chromatic Playwright](https://www.chromatic.com/docs/playwright/) `[read in full]` · [Percy plans & billing](https://www.browserstack.com/docs/percy/overview/plans-and-billing) `[read in full]` · [Percy pricing](https://www.browserstack.com/pricing?product=percy) `[skimmed]` · [Percy toHaveScreenshot](https://www.browserstack.com/docs/percy/references/playwright-tohavescreenshot) `[read in full]`
