# Flutter Affected-Test Selection, Screen-Flow Maps, and Golden Baselines in CI

Date: 2026-12-03. Scope: primary-source survey for Flutter 3.x, Dart, `auto_route`, and `state_beacon`-style view models. Nothing was installed or executed against a live Flutter project in this workspace.
Evidence tags: **`[read-in-full]`** = entire file/doc read; **`[skimmed]`** = searched/excerpted or metadata only.

## Verdict: What to Adopt, What to Skip

- **Adopt — `alchemist` + `flutter_test_config.dart` + `@Tags(['golden'])`:** The active successor to discontinued `golden_toolkit`. Separates deterministic CI goldens (`Ahem` squares, no shadows, committed) from human-readable platform goldens, and exposes `diffThreshold` and `--tags golden` filtering.
- **Adopt — Lightweight `import`/`export`/`part` diff selector + `run-all-on` fallbacks (or `melos exec --diff` in multi-package repos):** Start from `ProjectAJ14/flutter_diff_action`'s rule set (~100 lines of Dart, or the action itself pinned to a commit SHA), **provided** widget/golden tests pump screens directly with `LiteRefScope` overrides rather than importing `AppRouter`/`router.gr.dart`.
- **Adopt — Generated route-table check against `AppRouter.routeCollection`:** Dump `AppRouter.routeCollection` in a small test/script to catch unmapped routes in a hand-authored `journeys.json`, instead of static AST route-crawling.
- **Skip — `golden_toolkit`:** Discontinued on pub.dev (last release 2023-02-21).
- **Skip — `cartographer`:** Explicitly does not support `auto_route`, typed `go_router`, or runtime `redirect:` targets, and fails `dev_dependencies` resolution on stable Flutter (`analyzer ^13.0.0`).
- **Skip — Skia Gold / Flutter Gold (`goldctl`) and `dartograph` (for now):** Skia Gold requires dedicated server infra; `dartograph` (v0.17.0, 0★) has `impact --format test-list`, but still traverses `import`/`export` edges so it inherits the `router.gr.dart` fan-out problem.

---

## 1. Affected-Test Selection from a Diff

### Facts
- **Core runners have no diff mode:** `flutter test` (`packages/flutter_tools/lib/src/commands/test.dart` `[skimmed]`, `https://github.com/flutter/flutter/blob/master/packages/flutter_tools/lib/src/commands/test.dart`) and `dart test` (`https://github.com/dart-lang/test/blob/master/pkgs/test/README.md` `[skimmed]`) support file paths, `--name`/`--plain-name`, `--tags`/`--exclude-tags`, `dart_test.yaml` presets (`https://github.com/dart-lang/test/blob/master/pkgs/test/doc/configuration.md` `[skimmed]`), and `--total-shards`/`--shard-index`, but have **no** `--affected` or `--only-changed` flag. Watch mode (`dart-lang/test#1093` `[skimmed]`, `https://github.com/dart-lang/test/issues/1093`) is closed without native runner support, and Pub Workspace root test globbing (`dart-lang/test#2279` `[skimmed]`, `https://github.com/dart-lang/test/issues/2279`) remains open.
- **Monorepo package level (`melos`):** Melos (`invertase/melos`, v8.10.2, 1,506★, Apache-2.0, `https://github.com/invertase/melos/blob/main/docs/filters.mdx` `[read-in-full]`) filters packages with `--diff=<ref>` and `--include-dependents` (e.g. `melos exec --diff=origin/main...HEAD --include-dependents --post-filter=dir-exists=test -- flutter test`). It selects **whole packages**, not individual `_test.dart` files inside an app package.
- **File/directive level (`flutter_diff_action` / `dart_diff_cli`):** MIT, v0.1.2+2, 4★ (`https://github.com/ProjectAJ14/flutter_diff_action/blob/main/README.md`, [`import_graph.dart`](https://github.com/ProjectAJ14/flutter_diff_action/blob/main/packages/dart_diff_cli/lib/src/utils/import_graph.dart), [`exec_command.dart`](https://github.com/ProjectAJ14/flutter_diff_action/blob/main/packages/dart_diff_cli/lib/src/commands/exec_command.dart), [`common_utils.dart`](https://github.com/ProjectAJ14/flutter_diff_action/blob/main/packages/dart_diff_cli/lib/src/utils/common_utils.dart) `[all read-in-full]`). It parses `import`, `export`, and non-`part of` `part` directives across `lib/`, `bin/`, `test/`, `integration_test/`, `test_driver/`, resolves local `package:` URIs via `.dart_tool/package_config.json`, walks reverse dependents from `git diff` against merge-base, and passes matching `test/**_test.dart` paths to `flutter test`. It explicitly falls back to a **full run** when `pubspec.*`, `dart_test.yaml`, `build.yaml`, `l10n.yaml`, `melos.yaml`, `analysis_options.yaml`, `flutter_test_config.dart`, any non-Dart file under `test/`/`lib/`/`assets/` (goldens, fixtures, l10n), or `run-all-on` globs change—and its README warns that reflection, generated registries, and DI/router configs are not followed automatically.
- **Analyzer symbol+library graph (`dartograph`):** MIT, v0.17.0, 0★ (`https://github.com/ictechgy/dartograph/blob/main/README.md`, [`doc/USAGE.md`](https://github.com/ictechgy/dartograph/blob/main/doc/USAGE.md), [`test/cli/impact_cli_test.dart`](https://github.com/ictechgy/dartograph/blob/main/test/cli/impact_cli_test.dart) `[skimmed]`). Uses `package:analyzer` and provides `dartograph impact --since <ref> --format test-list` (one affected test path per line) and `impact --before <checkout>`. However, `EdgeKind.impliesUsage` ([`graph_edge.dart`](https://github.com/ictechgy/dartograph/blob/main/lib/src/core/graph_edge.dart) `[skimmed]`) includes `import` and `export`, and `ImpactAnalysis.analyze` ([`impact_analyzer.dart`](https://github.com/ictechgy/dartograph/blob/main/lib/src/analysis/impact_analyzer.dart) `[skimmed]`) seeds the enclosing library vertex alongside every changed declaration, so `impact` still walks `import`/`export` edges.
- **`lakos`:** MIT, 99★ (`https://github.com/OlegAlexander/lakos/blob/master/README.md` `[read-in-full]`) builds an internal `import`/`export` graph (no `part` support) for cycles/metrics only, with no diff-to-test runner.

### Inference (`auto_route` + `state_beacon` fan-out trap)
- **The `router.gr.dart` hub:** In `auto_route` (example [`router.dart`](https://github.com/Milad-Akarie/auto_route_library/blob/master/auto_route/example/lib/mobile/router/router.dart) & [`router.gr.dart`](https://github.com/Milad-Akarie/auto_route_library/blob/master/auto_route/example/lib/mobile/router/router.gr.dart) `[read-in-full]`, [`library_builder.dart`](https://github.com/Milad-Akarie/auto_route_library/blob/master/auto_route_generator/lib/src/code_builder/library_builder.dart) `[skimmed]`), generated `router.gr.dart` imports **every** `@RoutePage()` screen in the app, and `AppRouter` imports `router.gr.dart` (or uses `part`). Under any reverse-`import` closure (`dart_diff_cli` or `dartograph`), editing one screen marks `router.gr.dart` and `AppRouter` affected—which re-triggers **every** test importing `AppRouter` or an app barrel file.
- **Global beacons vs. `LiteRefScope`:** `state_beacon` supports global `Beacon.writable(...)` singletons (`https://github.com/zupat/dart_beacon/blob/main/Readme.md` `[skimmed]`) as well as `BeaconController` + `Ref.scoped` overridden via `LiteRefScope` (counter [`main.dart`](https://github.com/zupat/dart_beacon/blob/main/examples/counter/lib/main.dart) & [`widget_test.dart`](https://github.com/zupat/dart_beacon/blob/main/examples/counter/test/widget_test.dart) `[read-in-full]`). Tests that pump an isolated screen with `LiteRefScope` overrides (never importing `AppRouter`) stay isolated in the import graph; navigation/router tests should run on router or `run-all-on` changes.

---

## 2. State of the Art: Flutter Screen-Flow Maps

### Facts
- **`auto_route` (v11.2.0, MIT, 1,761★):** Declares the screen hierarchy as a tree of `AutoRoute(page: ..., children: [...], guards: [...])` and `RedirectRoute` inside `@AutoRouterConfig() class AppRouter extends RootStackRouter` ([`auto_route_config.dart`](https://github.com/Milad-Akarie/auto_route_library/blob/master/auto_route/lib/src/route/auto_route_config.dart) `[read-in-full]`, [`routing_controller.dart`](https://github.com/Milad-Akarie/auto_route_library/blob/master/auto_route/lib/src/router/controller/routing_controller.dart) `[skimmed]`). At runtime `RouteCollection.fromList` resolves default paths, uniqueness, and `subCollectionOf` / `findPathTo`. Neither `auto_route` nor `auto_route_generator` emits a static JSON sitemap or extracts imperative transition edges (`pushRoute`, `navigate`, `redirectUntil`).
- **`cartographer` (v0.3.0, MIT, 0★):** Static analyzer CLI (`--output map.json`) for `Navigator.push*` and `go_router` (`https://github.com/imkiptoo/cartographer/blob/main/README.md` `[read-in-full]`). Its "What it doesn't (yet)" explicitly excludes **`auto_route`**, typed `go_router`, and runtime `redirect:` targets, and its `analyzer ^13.0.0` dependency conflicts with Flutter's `meta` pin in `dev_dependencies`.
- **`state_beacon` (v4.0.0, 47★):** Reactive signals with `BeaconController` + `BeaconGroup` (`B.writable`, `B.derived`, `B.future` returning `AsyncValue` states `idle`, `loading`, `data`, `error`) and `BeaconScheduler.flush()` ([`Readme.md`](https://github.com/zupat/dart_beacon/blob/main/Readme.md) `[skimmed]`, [`examples/counter`](https://github.com/zupat/dart_beacon/tree/main/examples/counter) `[read-in-full]`).

### Inference
- **No off-the-shelf tool extracts both routes and screen-to-screen edges for `auto_route`.** Keep a hand-authored `journeys.json` (routes, screens, `state_beacon` states to shoot, navigation edges, test file) and validate its route list in CI against `AppRouter.routeCollection` (`RouteCollection.routes` walked recursively) so newly added `@AutoRoute` screens cannot silently go unmapped.

---

## 3. State of the Art: Golden Baselines in CI (Flutter 3.x)

### Facts
- **`flutter_test` defaults:** `matchesGoldenFile` (`https://api.flutter.dev/flutter/flutter_test/matchesGoldenFile.html` `[skimmed]`, [`goldens.dart`](https://github.com/flutter/flutter/blob/master/packages/flutter_test/lib/src/goldens.dart) `[read-in-full]`) uses `LocalFileComparator` ([`_goldens_io.dart`](https://github.com/flutter/flutter/blob/master/packages/flutter_test/lib/src/_goldens_io.dart) `[read-in-full]`), which performs **strict pixel-for-pixel** PNG comparison (0% tolerance) and writes `masterImage`, `testImage`, `maskedDiff`, and `isolatedDiff` PNGs under `failures/` on mismatch. Subclassing `LocalFileComparator` for pixel tolerance is officially documented in `goldens.dart`.
- **Font and cross-OS drift:** By default `flutter test` uses the `FlutterTest` / `Ahem` square-glyph font (`https://github.com/flutter/flutter/blob/master/docs/contributing/testing/Flutter-Test-Fonts.md` `[read-in-full]`). Loading real fonts via `FontLoader` exposes anti-aliasing, subpixel, and shadow differences across macOS, Windows, and Linux—and `flutter/flutter#131559` (`https://github.com/flutter/flutter/issues/131559` `[skimmed]`; see also [`#36667`](https://github.com/flutter/flutter/issues/36667) `[skimmed]`) reports pixel differences even inside the same Ubuntu Docker image across different host hardware.
- **`golden_toolkit` (0.15.0):** Marked **discontinued** on pub.dev (`https://pub.dev/packages/golden_toolkit`, last published 2023-02-21 `[skimmed]`).
- **`alchemist` (0.15.0, MIT, 304★, Betterment/VGV):** Dual-mode runner configured in `flutter_test_config.dart` ([`README.md`](https://github.com/Betterment/alchemist/blob/main/README.md), [`RECOMMENDED_SETUP_GUIDE.md`](https://github.com/Betterment/alchemist/blob/main/RECOMMENDED_SETUP_GUIDE.md), [`alchemist_file_comparator.dart`](https://github.com/Betterment/alchemist/blob/main/lib/src/alchemist_file_comparator.dart), [`golden_test.dart`](https://github.com/Betterment/alchemist/blob/main/lib/src/golden_test.dart) `[all read-in-full]`):
  - **CI tests** (`goldens/ci/`, committed): `obscureText: true` (`Ahem` boxes) and `renderShadows: false`, deterministic across macOS/Linux/Windows.
  - **Platform tests** (`goldens/<os>/`, `.gitignore`d in Betterment's guide, or run on one pinned OS): readable text (`loadFonts()`), disabled in CI via `const bool.fromEnvironment('CI')` or toggled via `PlatformGoldensConfig.platforms`, with optional `diffThreshold` (`AlchemistFileComparator`).
  - Automatically tags tests with `['golden']` for `flutter test --tags golden` / `--exclude-tags golden`.
- **Flutter's own CI (`Flutter Gold`):** Uses Skia Gold (`goldctl`) + `@Tags(['reduced-test-set'])` enforced by an analyzer lint ([`Writing-a-golden-file-test-for-package-flutter.md`](https://github.com/flutter/flutter/blob/master/docs/contributing/testing/Writing-a-golden-file-test-for-package-flutter.md) `[read-in-full]`), storing multi-platform baselines off-repo.
- **Widgetbook ecosystem:** `widgetbook` (v3.25.0) + `widgetbook_golden_test` (v0.5.1, MIT, `https://github.com/lual98/widgetbook_golden_test/blob/main/README.md` `[read-in-full]`) generates Alchemist/golden tests from `@UseCase` annotations; Widgetbook Cloud offers SaaS snapshot review (not verified in depth).

### Inference
- Commit `alchemist` `goldens/ci/` PNGs for fast, zero-flake Linux PR gates; if human visual review of real typography is also required on PRs, run `platformGoldensConfig` on a single pinned OS runner (matching where baselines are generated) or capture readable review screenshots separately. Pair `@Tags(['golden'])` with diff-selected test paths so `flutter test --tags golden <affected_tests...>` updates/checks only impacted screens, while full runs remain on merge.

---

## What Could Not Be Verified

- **Empirical precision/speedup on a live Flutter + `auto_route` + `state_beacon` app:** Neither `dart_diff_cli`, `dartograph`, `alchemist`, nor an `AppRouter.routeCollection` dumper was executed here.
- **Google Doc behind `flutter.dev/go/reduce-ci-tests`:** Verified redirect (`https://docs.google.com/document/d/1-HRz-dXoIKjEgbCs9CF2-TO_3wSFK-V4ispXg-IoarY/edit?usp=sharing`), contents not fetched.
- **Closed/commercial SaaS internals:** Widgetbook Cloud pricing/diffing and Patrol MCP internals were not inspected.
- **`auto_route_generator` completeness:** Checked `library_builder.dart` and generated `router.gr.dart`, not every resolver file in `auto_route_generator`.

## Sources

| Source | Status | URL |
|---|---|---|
| `flutter_diff_action` README, `import_graph.dart`, `exec_command.dart`, `common_utils.dart` | read-in-full | https://github.com/ProjectAJ14/flutter_diff_action |
| Melos `docs/filters.mdx` | read-in-full | https://github.com/invertase/melos/blob/main/docs/filters.mdx |
| `lakos` README | read-in-full | https://github.com/OlegAlexander/lakos/blob/master/README.md |
| `dartograph` `affected_analyzer.dart` | read-in-full | https://github.com/ictechgy/dartograph/blob/main/lib/src/analysis/affected_analyzer.dart |
| `dartograph` README, `doc/USAGE.md`, `impact_analyzer.dart`, `graph_edge.dart`, `impact_cli_test.dart` | skimmed | https://github.com/ictechgy/dartograph |
| `flutter_tools` `commands/test.dart`; `dart-lang/test` README, `configuration.md`, `#1093`, `#2279` | skimmed | https://github.com/flutter/flutter/blob/master/packages/flutter_tools/lib/src/commands/test.dart |
| `auto_route` `auto_route_config.dart`, example `router.dart`, `router.gr.dart` | read-in-full | https://github.com/Milad-Akarie/auto_route_library |
| `auto_route` root `README.md`, `routing_controller.dart`, `library_builder.dart` | skimmed | https://github.com/Milad-Akarie/auto_route_library |
| `cartographer` README | read-in-full | https://github.com/imkiptoo/cartographer/blob/main/README.md |
| `state_beacon` `examples/counter/{lib/main.dart,test/widget_test.dart}` | read-in-full | https://github.com/zupat/dart_beacon/tree/main/examples/counter |
| `state_beacon` `Readme.md` | skimmed | https://github.com/zupat/dart_beacon/blob/main/Readme.md |
| `alchemist` `README.md`, `RECOMMENDED_SETUP_GUIDE.md`, `alchemist_file_comparator.dart`, `golden_test.dart` | read-in-full | https://github.com/Betterment/alchemist |
| `flutter_test` `goldens.dart`, `_goldens_io.dart`, `flutter_test.dart`; `Flutter-Test-Fonts.md`; `Writing-a-golden-file-test-for-package-flutter.md` | read-in-full | https://github.com/flutter/flutter/tree/master/packages/flutter_test/lib/src |
| `matchesGoldenFile` API doc; `flutter/flutter#131559`, `#36667`; `golden_toolkit` pub.dev | skimmed | https://api.flutter.dev/flutter/flutter_test/matchesGoldenFile.html |
| `widgetbook_golden_test` README | read-in-full | https://github.com/lual98/widgetbook_golden_test/blob/main/README.md |
