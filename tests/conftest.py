"""Test session defaults, applied before any test module imports ``pxr`` or Qt.

Everything here uses ``os.environ.setdefault`` so an explicit environment always wins.
"""
import os
import importlib
from pathlib import Path

# Headless Qt everywhere (CI, cloud sessions, local runs). Visual checks use tools/usdview_snapshot.py instead.
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

# QtWebEngine (Chromium) refuses to start as root without disabling its sandbox, which kills
# the whole test process without a traceback. Containers (cloud sessions, docker) often run as root.
if hasattr(os, "geteuid") and os.geteuid() == 0:
    os.environ.setdefault("QTWEBENGINE_DISABLE_SANDBOX", "1")


def _web_engine_available():
    # QtWebEngineWidgets must be imported before a QApplication exists, so do it here, early.
    for binding in ("PySide6", "PySide2"):
        try:
            importlib.import_module(binding)
        except ImportError:
            continue
        try:
            importlib.import_module(f"{binding}.QtWebEngineWidgets")
        except ImportError:  # e.g. conda-forge PySide6 and some DCC apps ship without it
            return False
        return True
    return False


if not _web_engine_available():
    # Same switch users have for environments without QtWebEngine (docs/source/environment_variables.rst).
    os.environ.setdefault("GRILL_SVG_VIEW_AS_PIXMAP", "1")


def _register_usd_plugin():
    # A regular install runs grill.pth (grill.__startup__) which registers our USDView plugin.
    # Editable installs (pip install -e .) skip it, so do it here for the USDView tests.
    plug_info = Path(__file__).resolve().parent.parent / "grill" / "resources" / "usd" / "plugInfo.json"
    current = os.environ.get("PXR_PLUGINPATH_NAME", "")
    if not any(Path(p).as_posix().endswith("grill/resources/usd/plugInfo.json") for p in current.split(os.pathsep) if p):
        os.environ["PXR_PLUGINPATH_NAME"] = os.pathsep.join(filter(None, [str(plug_info), current]))


_register_usd_plugin()
