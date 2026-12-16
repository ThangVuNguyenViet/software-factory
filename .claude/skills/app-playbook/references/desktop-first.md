# Desktop first

Order of surfaces: desktop, then tablet, then phone. The desktop app is where the heavy work and the private data live; smaller
screens stay usable and catch up.

## Free-first distribution

Pay for signing and stores only once the app earns money.

| Platform | Free route now | Paid route later |
|---|---|---|
| Windows | Unsigned per-user NSIS installer from electron-builder + electron-updater (generic feed), a one-page "More info, Run anyway" guide; or a free Microsoft Store listing of an MSIX package, which the Store signs | Code-signing certificate for the direct download |
| macOS | Ad-hoc signed zip/dmg download, in-app "new version" prompt, guide for "Open anyway" | Apple Developer Program ($99/year), notarisation, Sparkle or electron-updater |
| iPad, phone | Web app; keep the layout usable at tablet and phone width | App Store and Play listings once there is revenue |

- Build each installer on its own OS; never cross-build signed artifacts.
- The update feed URL is set at build time; unset means no updates, never a silent default.
- The installer refuses to build when a native dependency for that OS is missing.

## Electron (`electron-best-practices`)

- Context isolation, sandbox and no node integration in the renderer; everything through a typed preload bridge.
- Per-site persistent partitions when the app embeds third-party sites (seller centres, consoles); cookies never leave the
  machine.
- Package with electron-builder (NSIS, dmg/zip, electron-updater); do not mix in Electron Forge's Squirrel makers.
- A local engine in a child process (`utilityProcess.fork()`, which keeps working with the RunAsNode fuse off) bound to loopback with a per-launch secret; refuse to start if
  it would send data out or point at a non-local database.
- Embedded Postgres per platform as optional dependencies when the server code already targets Postgres; migrations run on
  start of the local engine.
- Bundle the engine with esbuild into one file plus its assets; keep the web build served from the engine.

## Flutter

- Breakpoints as named tokens (desktop from 1200 px), `flutter-build-responsive-layout` for adaptive layouts.
- User flows as integration tests (`flutter-add-integration-test`) against a contract server with fixed fixtures.
- Platform-only code (native recognition, FFI) behind a service so the rest tests on Linux in the cloud.
