# iOS store screenshots

Takes App Store screenshots of an iOS app in the iOS simulator on a GitHub-hosted macOS runner, with
[Maestro](https://maestro.mobile.dev) driving the app by deep links. Only the capture tool lives here - no app
code and no data.

- `.github/workflows/screenshots.yml` - boots the simulator (iPhone 17 Pro, 1206 x 2622 - the size App Store Connect asks for), installs the simulator
  build, starts the run (manually: *Actions → iOS store screenshots → Run workflow*).
- `capture.py` - per UI language: writes the app's local storage from the seed, starts the app, runs the flow.
- `flows/` - the Maestro flows (`capture.yaml` takes the screens, `dismiss.yaml` answers system questions).

Secrets: `APP_URL` (download link of the simulator build, a `.tar.gz` with the `.app`) and `SEED_1`, `SEED_2`, ...
(the app's storage, gzip + base64, split into parts below GitHub's 48 KB limit). The screenshots are a workflow
artifact for three days; they still show the status bar, which is removed afterwards.
