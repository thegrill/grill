import os
import importlib
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
if hasattr(os, "geteuid") and os.geteuid() == 0:
    os.environ.setdefault("QTWEBENGINE_DISABLE_SANDBOX", "1")  # Chromium aborts when run as root otherwise

from grill.views._qt import QtWidgets

try:  # QtWebEngine must be imported before a QApplication exists
    importlib.import_module(f"{QtWidgets.__package__}.QtWebEngineWidgets")
except ImportError:
    os.environ.setdefault("GRILL_SVG_VIEW_AS_PIXMAP", "1")

# Editable installs skip grill.pth, which registers the USDView plugin.
_plug_info = Path(__file__).parent.parent / "grill" / "resources" / "usd" / "plugInfo.json"
os.environ["PXR_PLUGINPATH_NAME"] = f"{_plug_info}{os.pathsep}{os.environ.get('PXR_PLUGINPATH_NAME', '')}"
