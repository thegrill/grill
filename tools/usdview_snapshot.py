"""Open a stage in USDView with The Grill plugin, trigger Grill menu items and save screenshots.

Visual QC for humans and agents alike: every capture is written as a PNG so results can be
inspected without an interactive display.

Requires a full OpenUSD build (``pxr.Usdviewq``), which ``usd-core`` from PyPI does not provide.
See ``CLAUDE.md`` for the conda-forge environment used for this.

Examples::

    # viewport + main window only
    python tools/usdview_snapshot.py tests/mini_test_bed/main-world-test.1.usda

    # select a prim and open Grill widgets (use "Menu|Submenu" for nested entries)
    python tools/usdview_snapshot.py tests/mini_test_bed/main-world-test.1.usda \\
        --select /Catalogue/Model/Blocks/Block_With_Inherited_Windows \\
        --menu "Prim Composition" --menu "LayerStack Composition|From Current Stage"

    # extra arguments after "--" go to usdview untouched
    python tools/usdview_snapshot.py stage.usda -- --camera /cameras/main --complexity high

When no ``DISPLAY`` is available (cloud sessions, CI), the script re-launches itself under
``xvfb-run`` so Storm renders through Mesa's software OpenGL.
"""
from __future__ import annotations

import os
import re
import sys
import shutil
import argparse
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
_PLUGINFO = _REPO_ROOT / "grill" / "resources" / "usd" / "plugInfo.json"
_XVFB_GUARD = "_GRILL_SNAPSHOT_UNDER_XVFB"


def _parse_args(argv):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("stage", help="USD file to open")
    parser.add_argument("--select", action="append", default=[], metavar="PRIM_PATH", help="Prim path(s) to select before opening widgets.")
    parser.add_argument("--menu", action="append", default=[], metavar="ITEM", help="'👨‍🍳 Grill' menu item to open, e.g. 'Spreadsheet Editor' or 'LayerStack Composition|From Current Stage'. Repeatable.")
    parser.add_argument("--all", action="store_true", help="Open every Grill menu item that shows a widget.")
    parser.add_argument("--out", default="qc_snapshots", help="Output directory for PNG files (default: %(default)s).")
    parser.add_argument("--size", default="1600x1000", help="Main window size WxH (default: %(default)s).")
    parser.add_argument("--widget-size", default="1200x800", help="Size WxH applied to Grill widgets before capture (default: %(default)s).")
    parser.add_argument("--settle", type=int, default=2000, help="Milliseconds to let USDView render / widgets populate before each capture (default: %(default)s).")
    own, usdview_args = argv, []
    if "--" in argv:
        split = argv.index("--")
        own, usdview_args = argv[:split], argv[split + 1:]
    return parser.parse_args(own), usdview_args


# Menu items that open dialogs or have side effects instead of showing an inspectable widget.
_NON_WIDGET_ITEMS = {"Save Changes", "Preferences", "Repository Path"}


def _ensure_display(argv):
    if os.environ.get("DISPLAY") or sys.platform != "linux" or os.environ.get(_XVFB_GUARD):
        return
    if not (xvfb := shutil.which("xvfb-run")):
        sys.exit("No DISPLAY available and 'xvfb-run' was not found. Install xvfb (apt-get install -y xvfb) or set DISPLAY.")
    env = dict(os.environ, **{_XVFB_GUARD: "1"})
    width, height = (argv[argv.index("--size") + 1] if "--size" in argv else "1600x1000").split("x")
    screen = f"{int(width) + 400}x{int(height) + 400}x24"
    cmd = [xvfb, "-a", "-s", f"-screen 0 {screen}", sys.executable, __file__, *argv]
    os.execvpe(cmd[0], cmd, env)


def _prepare_environment():
    # Editable installs (PEP 660) skip grill.pth, so register the USDView plugin explicitly.
    current = os.environ.get("PXR_PLUGINPATH_NAME", "")
    if str(_PLUGINFO) not in current.split(os.pathsep):
        os.environ["PXR_PLUGINPATH_NAME"] = os.pathsep.join(filter(None, [str(_PLUGINFO), current]))
    if os.environ.get("QT_QPA_PLATFORM") == "offscreen":
        # offscreen has no OpenGL, so the viewport would stay black.
        del os.environ["QT_QPA_PLATFORM"]
    # QWebEngineView can't be grabbed into an image; let graph widgets render as pixmaps.
    os.environ.setdefault("GRILL_SVG_VIEW_AS_PIXMAP", "1")
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        os.environ.setdefault("QTWEBENGINE_DISABLE_SANDBOX", "1")  # Chromium refuses to run as root otherwise


def _slug(text):
    return re.sub(r"[^0-9a-zA-Z]+", "_", text).strip("_").lower()


def main(argv):
    _ensure_display(argv)
    args, usdview_args = _parse_args(argv)
    _prepare_environment()
    out_dir = Path(args.out).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    width, height = map(int, args.size.split("x"))
    widget_size = tuple(map(int, args.widget_size.split("x")))

    from pxr import Usdviewq
    from PySide6 import QtCore, QtWidgets

    written = []
    errors = []

    def settle(ms=args.settle):
        loop = QtCore.QEventLoop()
        QtCore.QTimer.singleShot(ms, loop.quit)
        loop.exec()

    def save(widget, name):
        target = out_dir / f"{name}.png"
        pixmap = widget.grab()
        if pixmap.isNull() or not pixmap.save(str(target)):
            errors.append(f"could not capture {name}")
        else:
            written.append(target)

    def grill_actions(menu_bar):
        grill_menu = next((a.menu() for a in menu_bar.actions() if "Grill" in a.text()), None)
        if grill_menu is None:
            raise RuntimeError(f"'👨‍🍳 Grill' menu not found. Is {_PLUGINFO} on PXR_PLUGINPATH_NAME?")

        def walk(menu, prefix=""):
            for action in menu.actions():
                if action.isSeparator():
                    continue
                label = f"{prefix}{action.text()}"
                if action.menu():
                    yield from walk(action.menu(), f"{label}|")
                else:
                    yield label, action
        return dict(walk(grill_menu))

    def capture(app, controller):
        try:
            window = controller._mainWindow
            window.resize(width, height)
            window.show()
            selection = controller._dataModel.selection
            stage = controller._dataModel.stage
            for path in (valid := [p for p in args.select if stage.GetPrimAtPath(p)]):
                # setPrimPath replaces the default (pseudo-root) selection, addPrimPath extends it.
                (selection.addPrimPath if path != valid[0] else selection.setPrimPath)(path)
            errors.extend(f"prim not found: {p}" for p in args.select if p not in valid)
            settle()
            save(window, "usdview")

            actions = grill_actions(window.menuBar())
            requested = [k for k in actions if k not in _NON_WIDGET_ITEMS and k.split("|")[0] not in _NON_WIDGET_ITEMS] if args.all else args.menu
            for item in requested:
                if item not in actions:
                    errors.append(f"menu item {item!r} not found. Available: {sorted(actions)}")
                    continue
                before = set(QtWidgets.QApplication.topLevelWidgets())
                actions[item].trigger()
                QtWidgets.QApplication.processEvents()
                opened = [w for w in QtWidgets.QApplication.topLevelWidgets() if w.isVisible() and w not in before]
                if not opened:  # cached launchers (lru_cache) re-show an existing widget
                    opened = [w for w in QtWidgets.QApplication.topLevelWidgets() if w.isVisible() and w is not window and w.isActiveWindow()]
                for widget in opened:
                    widget.resize(*widget_size)
                settle()
                if not opened:
                    errors.append(f"menu item {item!r} did not show a window")
                for index, widget in enumerate(opened):
                    save(widget, f"grill_{_slug(item)}{f'_{index}' if index else ''}")
                    widget.close()
        except Exception as exc:  # report and still shut down cleanly
            import traceback
            errors.append("".join(traceback.format_exception(exc)))
        finally:
            app.closeAllWindows()

    class _SnapshotLauncher(Usdviewq.Launcher):
        def LaunchProcess(self, arg_parse_result, app, appController):
            QtCore.QTimer.singleShot(0, lambda: capture(app, appController))
            super().LaunchProcess(arg_parse_result, app, appController)

    sys.argv = ["usdview", args.stage, *usdview_args]
    _SnapshotLauncher().Run()

    for path in written:
        print(f"wrote {path}")
    for error in errors:
        print(f"ERROR: {error}", file=sys.stderr)
    return 1 if errors or not written else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
