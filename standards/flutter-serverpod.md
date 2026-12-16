# Flutter + Serverpod defaults
- `dart analyze` and `flutter test` run in `just verify`.
- Serverpod: regenerate with `serverpod generate` and commit the generated code.
- Golden tests for screens; they feed the `visual-review` UI atlas (ui-atlas.json).
- `flutter pub get` runs at the start of a thread (the cloud setup script only installs the Flutter SDK).
