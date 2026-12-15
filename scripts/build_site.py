"""Assemble the static GitHub Pages site: web/ + data/ + config/settings.json + site-config.json."""
import argparse
import json
import os
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

ap = argparse.ArgumentParser()
ap.add_argument("--out", default="_site")
args = ap.parse_args()
out = Path(args.out)
shutil.rmtree(out, ignore_errors=True)
shutil.copytree(ROOT / "web", out)
shutil.copytree(ROOT / "data", out / "data", ignore=shutil.ignore_patterns(".*", "*.lock"))
(out / "config").mkdir(exist_ok=True)

import sys  # noqa: E402
sys.path.insert(0, str(ROOT))
from radar.settings import load_settings  # noqa: E402  (merged with defaults, validated)

(out / "config" / "settings.json").write_text(json.dumps(load_settings(), indent=2))
owner, _, repo = os.environ.get("GITHUB_REPOSITORY", "/").partition("/")
(out / "site-config.json").write_text(json.dumps({"owner": owner, "repo": repo,
                                                  "branch": os.environ.get("GITHUB_REF_NAME", "main")}))
(out / ".nojekyll").write_text("")
print(f"site built in {out} ({sum(1 for _ in out.rglob('*'))} files)")
