"""Generate `openapi/openapi.yaml` from the FastAPI app.

The spec doc names the in-repo OpenAPI file the single source of truth and
requires it to match the implementation, CI-checked. Hand-maintaining it
alongside the code guarantees the opposite, so the file is generated instead:
the app is the source, the YAML is the published artifact.

    python backend/scripts/export_openapi.py            # write
    python backend/scripts/export_openapi.py --check     # fail if stale (CI)
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
OUTPUT = REPO_ROOT / "openapi" / "openapi.yaml"

# Running a script by path puts *its own* directory on sys.path, not the working
# directory, so `import backend` would fail however the script is invoked. Resolve
# the root from __file__ rather than the cwd, so this works from any directory.
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

HEADER = """# GENERATED FILE — do not edit by hand.
#
# Source of truth: the FastAPI app in backend/app/main.py and the feature routers
# under features/*/backend/api/v1/. Regenerate with:
#
#     python backend/scripts/export_openapi.py
#
# CI runs `--check`, which fails if this file and the app disagree.
"""


def build_spec() -> dict:
    # Imported lazily so `--help` works without the app's dependencies loaded.
    from backend.app.main import app

    return app.openapi()


def render(spec: dict) -> str:
    return HEADER + yaml.safe_dump(spec, sort_keys=False, allow_unicode=True, width=100)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check",
        action="store_true",
        help="Exit non-zero if the committed file differs from the app",
    )
    args = parser.parse_args()

    rendered = render(build_spec())

    if args.check:
        current = OUTPUT.read_text() if OUTPUT.exists() else ""
        if current != rendered:
            print(
                f"{OUTPUT.relative_to(REPO_ROOT)} is out of date.\n"
                "Run: python backend/scripts/export_openapi.py",
                file=sys.stderr,
            )
            return 1
        print(f"{OUTPUT.relative_to(REPO_ROOT)} is up to date.")
        return 0

    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(rendered)
    paths = len(yaml.safe_load(rendered)["paths"])
    print(f"Wrote {OUTPUT.relative_to(REPO_ROOT)} ({paths} paths).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
