"""Open a stage in USDView, optionally open Grill widgets, and save PNG screenshots of each window.

Needs ``pxr.Usdviewq`` (see environment.yml). Without a DISPLAY it re-launches itself under xvfb-run.

    python tools/usdview_snapshot.py stage.usda --select /prim --menu "Prim Composition"
    python tools/usdview_snapshot.py stage.usda --all -- --camera /cam   # args after -- go to usdview
"""
import os
import re
import sys
import shutil
import argparse
from pathlib import Path

_PLUG_INFO = Path(__file__).resolve().parent.parent / "grill" / "resources" / "usd" / "plugInfo.json"
_SKIP_ON_ALL = {"Save Changes", "Preferences|Repository Path"}  # dialogs, not widgets
_SETTLE_MS = 2000


def _settle(QtCore):
    loop = QtCore.QEventLoop()
    QtCore.QTimer.singleShot(_SETTLE_MS, loop.quit)
    loop.exec()


def _menu_actions(menu, prefix=""):
    for action in menu.actions():
        label = f"{prefix}{action.text()}"
        if action.menu():
            yield from _menu_actions(action.menu(), f"{label}|")
        elif not action.isSeparator():
            yield label, action


def main(argv):
    if not os.environ.get("DISPLAY") and sys.platform == "linux":
        if not (xvfb := shutil.which("xvfb-run")):
            sys.exit("No DISPLAY and no xvfb-run available.")
        os.execv(xvfb, [xvfb, "-a", "-s", "-screen 0 2000x1400x24", sys.executable, __file__, *argv])

    split = argv.index("--") if "--" in argv else len(argv)
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("stage")
    parser.add_argument("--select", action="append", default=[], metavar="PRIM_PATH")
    parser.add_argument("--menu", action="append", default=[], help='Grill menu item, e.g. "LayerStack Composition|From Current Stage".')
    parser.add_argument("--all", action="store_true", help="Open every Grill menu item that shows a widget.")
    parser.add_argument("--out", type=Path, default=Path("qc_snapshots"))
    args = parser.parse_args(argv[:split])
    args.out.mkdir(parents=True, exist_ok=True)

    if _PLUG_INFO.name not in (paths := os.environ.get("PXR_PLUGINPATH_NAME", "")):  # editable installs skip grill.pth
        os.environ["PXR_PLUGINPATH_NAME"] = os.pathsep.join(filter(None, [str(_PLUG_INFO), paths]))
    os.environ.pop("QT_QPA_PLATFORM", None)  # offscreen has no OpenGL
    os.environ.setdefault("GRILL_SVG_VIEW_AS_PIXMAP", "1")  # QWebEngineView can't be grabbed
    if getattr(os, "geteuid", lambda: 1)() == 0:
        os.environ.setdefault("QTWEBENGINE_DISABLE_SANDBOX", "1")

    from pxr import Usdviewq
    from PySide6 import QtCore, QtWidgets

    errors = []

    def save(widget, name):
        path = args.out / f"{name}.png"
        if widget.grab().save(str(path)):
            print(f"wrote {path}")
        else:
            errors.append(f"could not capture {name}")

    def capture(app, controller):
        try:
            window = controller._mainWindow
            window.resize(1600, 1000)
            stage, selection = controller._dataModel.stage, controller._dataModel.selection
            for index, path in enumerate(args.select):
                if not stage.GetPrimAtPath(path):
                    errors.append(f"prim not found: {path}")
                else:  # setPrimPath replaces the default pseudo-root selection
                    (selection.addPrimPath if index else selection.setPrimPath)(path)
            _settle(QtCore)
            save(window, "usdview")

            grill_menu = next(a.menu() for a in window.menuBar().actions() if "Grill" in a.text())
            actions = dict(_menu_actions(grill_menu))
            for item in [i for i in actions if i not in _SKIP_ON_ALL] if args.all else args.menu:
                if item not in actions:
                    errors.append(f"menu item {item!r} not found in {sorted(actions)}")
                    continue
                before = set(QtWidgets.QApplication.topLevelWidgets())
                actions[item].trigger()
                opened = [w for w in QtWidgets.QApplication.topLevelWidgets() if w.isVisible() and w not in before]
                if not opened:
                    errors.append(f"menu item {item!r} did not show a window")
                for widget in opened:
                    widget.resize(1200, 800)
                _settle(QtCore)
                for index, widget in enumerate(opened):
                    save(widget, "grill_" + re.sub(r"\W+", "_", item).strip("_").lower() + (f"_{index}" if index else ""))
                    widget.close()
        except Exception as exc:
            errors.append(repr(exc))
        finally:
            app.closeAllWindows()

    class Launcher(Usdviewq.Launcher):
        def LaunchProcess(self, arg_parse_result, app, appController):
            QtCore.QTimer.singleShot(0, lambda: capture(app, appController))
            super().LaunchProcess(arg_parse_result, app, appController)

    sys.argv = ["usdview", args.stage, *argv[split + 1:]]
    Launcher().Run()
    for error in errors:
        print(f"ERROR: {error}", file=sys.stderr)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
