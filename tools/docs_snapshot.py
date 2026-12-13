"""Build the Sphinx docs (optionally) and save PNG screenshots of rendered pages.

Visual QC for documentation changes. Requires the docs extra and Playwright::

    python -m pip install -e ".[docs]" playwright
    python -m playwright install chromium   # not needed in cloud sessions (a Chromium is preinstalled)

Examples::

    python tools/docs_snapshot.py --build                      # build, then capture index.html
    python tools/docs_snapshot.py api.html install.html        # capture pages from an existing build
    python tools/docs_snapshot.py api.html --selector "#grill-usd-iprims"   # a single element only

The docs build fetches intersphinx / doxylink inventories from openusd.org, docs.python.org,
networkx.org and readthedocs.io, so those hosts must be reachable.
"""
from __future__ import annotations

import sys
import argparse
import subprocess
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
_SOURCE = _REPO_ROOT / "docs" / "source"
_BUILD = _REPO_ROOT / "docs" / "build"
_PREINSTALLED_CHROMIUM = Path("/opt/pw-browsers/chromium")  # cloud sessions


def _build(warnings_file: Path) -> int:
    cmd = [sys.executable, "-m", "sphinx", "-b", "html", "-j", "auto", "-w", str(warnings_file), str(_SOURCE), str(_BUILD)]
    print(" ".join(cmd))
    return subprocess.run(cmd).returncode


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("pages", nargs="*", default=["index.html"], help="HTML pages relative to the build dir (default: index.html).")
    parser.add_argument("--build", action="store_true", help=f"Run sphinx into {_BUILD.relative_to(_REPO_ROOT)} first.")
    parser.add_argument("--out", default="qc_snapshots", help="Output directory for PNG files (default: %(default)s).")
    parser.add_argument("--width", type=int, default=1400)
    parser.add_argument("--height", type=int, default=900)
    parser.add_argument("--full-page", action="store_true", help="Capture the whole scrollable page, not just the viewport.")
    parser.add_argument("--selector", help="CSS selector of a single element to capture instead of the page.")
    args = parser.parse_args(argv)

    out_dir = Path(args.out).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    if args.build:
        warnings_file = out_dir / "sphinx_warnings.txt"
        if code := _build(warnings_file):
            return code
        print(f"sphinx warnings written to {warnings_file}")

    from playwright.sync_api import sync_playwright

    failures = 0
    with sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch()
        except Exception:
            if not _PREINSTALLED_CHROMIUM.exists():
                raise
            # pip's playwright may expect a different browser build than the one preinstalled in cloud sessions
            browser = playwright.chromium.launch(executable_path=str(_PREINSTALLED_CHROMIUM))
        page = browser.new_page(viewport={"width": args.width, "height": args.height})
        for name in args.pages:
            html = _BUILD / name
            if not html.is_file():
                print(f"ERROR: {html} does not exist (build first with --build)", file=sys.stderr)
                failures += 1
                continue
            page.goto(html.as_uri())
            page.wait_for_load_state("networkidle")
            target = out_dir / f"docs_{name.replace('/', '_').removesuffix('.html')}.png"
            if args.selector:
                locator = page.locator(args.selector).first
                if not locator.count():
                    print(f"ERROR: selector {args.selector!r} not found in {name}", file=sys.stderr)
                    failures += 1
                    continue
                locator.screenshot(path=str(target))
            else:
                page.screenshot(path=str(target), full_page=args.full_page)
            print(f"wrote {target}")
        browser.close()
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
