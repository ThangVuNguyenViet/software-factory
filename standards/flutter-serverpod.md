# Flutter + Serverpod defaults
- `dart analyze` and `flutter test` run in `just verify`.
- Serverpod: regenerate with `serverpod generate` and commit the generated code.
- Golden tests for screens; ui-diff reads them for before and after screens.
- `flutter pub get` runs at the start of a thread (the cloud setup script only installs the Flutter SDK).
