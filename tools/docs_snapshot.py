"""Optionally build the docs, then save PNG screenshots of the given pages.

Needs the docs extra and playwright (``python -m playwright install chromium`` outside cloud sessions).

    python tools/docs_snapshot.py --build api.html views.html
"""
import sys
import argparse
import subprocess
from pathlib import Path

_DOCS = Path(__file__).resolve().parent.parent / "docs"
_CLOUD_CHROMIUM = Path("/opt/pw-browsers/chromium")


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("pages", nargs="*", default=["index.html"])
    parser.add_argument("--build", action="store_true")
    parser.add_argument("--full-page", action="store_true")
    parser.add_argument("--out", type=Path, default=Path("qc_snapshots"))
    args = parser.parse_args(argv)
    args.out.mkdir(parents=True, exist_ok=True)

    if args.build:
        warnings = args.out / "sphinx_warnings.txt"
        cmd = [sys.executable, "-m", "sphinx", "-b", "html", "-j", "auto", "-w", str(warnings), str(_DOCS / "source"), str(_DOCS / "build")]
        if code := subprocess.run(cmd).returncode:
            return code
        print(f"wrote {warnings}")

    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch()
        except Exception:
            if not _CLOUD_CHROMIUM.exists():
                raise
            browser = playwright.chromium.launch(executable_path=str(_CLOUD_CHROMIUM))
        page = browser.new_page(viewport={"width": 1400, "height": 900})
        for name in args.pages:
            page.goto((_DOCS / "build" / name).as_uri())
            page.wait_for_load_state("networkidle")
            path = args.out / f"docs_{Path(name).stem}.png"
            page.screenshot(path=str(path), full_page=args.full_page)
            print(f"wrote {path}")
        browser.close()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
