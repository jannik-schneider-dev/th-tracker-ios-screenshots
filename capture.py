"""Takes the store screenshots of an iOS app in the booted simulator - one run per UI language.

Runs on the macOS runner of the workflow (see README.md). Per language it
  1. stops the app and writes its local storage (React Native AsyncStorage: Application Support/<bundle id>/
     RCTAsyncLocalStorage_V1/manifest.json in the app's data container) from the seed, with the UI language set,
  2. starts the app and runs the Maestro flow, which opens each screen by deep link and saves a screenshot.

The seed comes gzip + base64 from the secrets SEED_1, SEED_2, ... (it is never printed or saved as an artifact):
{"storage": {key: value}, "strings": {lang: {screen: text}}, "clan": "#TAG", "active": "#TAG"}.
"""
import argparse
import base64
import gzip
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
FLOW = HERE / "flows" / "capture.yaml"
UI_KEY = "coc-tracker/ui"


def sh(*args: str, check: bool = True) -> str:
    run = subprocess.run(args, capture_output=True, text=True)
    if check and run.returncode:
        sys.exit(f"{' '.join(args[:3])} failed: {run.stderr.strip()[-500:]}")
    return run.stdout.strip()


def load_seed() -> dict:
    parts = []
    for i in range(1, 20):
        part = os.environ.get(f"SEED_{i}", "").strip()
        if not part:
            break
        parts.append(part)
    if not parts:
        sys.exit("no seed: set the secrets SEED_1, SEED_2, ...")
    return json.loads(gzip.decompress(base64.b64decode("".join(parts))))


def write_storage(udid: str, bundle: str, storage: dict, lang: str) -> None:
    data = Path(sh("xcrun", "simctl", "get_app_container", udid, bundle, "data"))
    folder = data / "Library" / "Application Support" / bundle / "RCTAsyncLocalStorage_V1"
    if folder.exists():
        shutil.rmtree(folder)
    folder.mkdir(parents=True)
    manifest = dict(storage)
    ui = json.loads(manifest[UI_KEY])
    ui["state"]["language"] = lang
    manifest[UI_KEY] = json.dumps(ui)
    # values are kept inline: the app reads them from the manifest and moves big ones to files when it writes
    (folder / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")


def regex(text: str) -> str:
    """A Maestro text matcher for this exact text (any case, also inside a longer label)."""
    return "(?i).*" + re.escape(text).replace("\\ ", " ") + ".*"


def crash_report(since: float) -> None:
    """Prints what ended the app: exception type and the crashed thread's top frames of the newest crash report."""
    reports = sorted((p for p in (Path.home() / "Library/Logs/DiagnosticReports").glob("*.ips") if p.stat().st_mtime >= since),
                     key=lambda p: p.stat().st_mtime)
    if not reports:
        print("no crash report", flush=True)
        return
    text = reports[-1].read_text(errors="replace")
    print("crash report:", reports[-1].name, flush=True)
    try:
        body = json.loads(text.split("\n", 1)[1])
        print("exception:", body.get("exception"), flush=True)
        print("termination:", json.dumps(body.get("termination", {}))[:3000], flush=True)
        thread = next(t for t in body.get("threads", []) if t.get("triggered"))
        images = body.get("usedImages", [])
        for f in thread.get("frames", [])[:15]:
            name = images[f["imageIndex"]].get("name", "?") if f.get("imageIndex", -1) < len(images) else "?"
            print("  ", name, f.get("symbol", ""), flush=True)
        for key in ("asi", "lastExceptionBacktrace"):
            if key in body:
                print(key, str(body[key])[:1500], flush=True)
    except Exception as e:  # noqa: BLE001 - only diagnostics
        print("unreadable report:", e, text[:1500], flush=True)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--udid", required=True)
    ap.add_argument("--bundle", default="com.jnik05.coctracker")
    ap.add_argument("--langs", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    seed = load_seed()
    out = Path(args.out).resolve()
    failed = []
    for lang in [lang for lang in args.langs.split(",") if lang]:
        texts = seed["strings"][lang]
        target = out / lang
        target.mkdir(parents=True, exist_ok=True)
        sh("xcrun", "simctl", "terminate", args.udid, args.bundle, check=False)
        time.sleep(1)
        write_storage(args.udid, args.bundle, seed["storage"], lang)
        started = time.time()
        sh("xcrun", "simctl", "launch", args.udid, args.bundle)
        # data from the API and the event list (whose "Just started" window the flow closes) are in by then
        time.sleep(20)
        sh("xcrun", "simctl", "io", args.udid, "screenshot", str(target / "_launch.png"), check=False)
        alive = args.bundle in sh("xcrun", "simctl", "spawn", args.udid, "launchctl", "list", check=False)
        print(f"{lang}: app running after start: {alive}", flush=True)
        if not alive:
            crash_report(started)
        env = {f"T_{k.upper()}": regex(v) for k, v in texts.items()}
        # a button is tapped by its exact text: the loose pattern also matches the window around it (its label holds
        # every text inside), and a tap on that lands in its middle
        env["T_POPUPOK"] = "(?i)" + re.escape(texts["popupOk"]).replace("\\ ", " ")
        env.update(CLAN=seed["clan"].lstrip("#"), CLAN_RE=regex(seed["clan"]))
        cmd = ["maestro", "--device", args.udid, "test", str(FLOW), "--format", "noop",
               "--debug-output", str(out / "_debug" / lang)]
        for k, v in env.items():
            cmd += ["-e", f"{k}={v}"]
        print(f"== {lang}", flush=True)
        run = subprocess.run(cmd, text=True, capture_output=True, cwd=target)
        # the flow's output names screens and steps only - no seed content
        print(run.stdout[-3000:], flush=True)
        if run.returncode:
            print(run.stderr[-2000:], flush=True)
            sh("xcrun", "simctl", "io", args.udid, "screenshot", str(target / "_error.png"), check=False)
            failed.append(lang)
        # Maestro saves takeScreenshot files in its debug output (<run>/<flow>/takeScreenshot/), not the working dir
        for shot in (out / "_debug" / lang).rglob("takeScreenshot/*.png"):
            shutil.copy2(shot, target / shot.name)
        shots = sorted(p.name for p in target.glob("*.png"))
        print(lang, "->", ", ".join(shots), flush=True)
    sh("xcrun", "simctl", "terminate", args.udid, args.bundle, check=False)
    if failed:
        sys.exit(f"failed: {', '.join(failed)}")


if __name__ == "__main__":
    main()
