"""Re-create the images of ``environment_variables.rst`` from the ALab ``lab_workbench01`` asset.

Needs QtWebEngine (use ``.venv``, not ``/opt/grill-usd``) and ALab. Without a DISPLAY it re-launches itself under xvfb-run.

    python docs/graph_views_snapshot.py --alab /opt/grill-assets/ALab/ALab
"""
import os
import sys
import json
import shutil
import argparse
import subprocess
from pathlib import Path
from xml.etree import ElementTree

_IMAGES = Path(__file__).resolve().parent / "source" / "images"
_SIZE = (1000, 720)
_PRIM = "/root/shelf01/chemistry_bottle01_0004"
# image stem: (widget, environment variable, value, text of the node to center on)
_SHOTS = {
    "connections_viewer_interactive": ("connections", "GRILL_GRAPH_VIEW_VIA_SVG", "0", "full_normal_texture"),
    "connections_viewer_svg": ("connections", "GRILL_GRAPH_VIEW_VIA_SVG", "1", "full_normal_texture"),
    "layerstack_composition_interactive": ("layerstack", "GRILL_GRAPH_VIEW_VIA_SVG", "0", "chemistry_bottle01.usda"),
    "layerstack_composition_svg": ("layerstack", "GRILL_GRAPH_VIEW_VIA_SVG", "1", "chemistry_bottle01.usda"),
    "prim_composition_svg": ("prim", "GRILL_SVG_VIEW_AS_PIXMAP", "0", "</root> (5)"),
    "prim_composition_pixmap": ("prim", "GRILL_SVG_VIEW_AS_PIXMAP", "1", "</root> (5)"),
}


def _svg_point(svg_path, text):
    """Center of the first SVG <text> matching ``text``, as a fraction of the document size."""  # graphviz: scale(1 1) rotate(0) translate(x y)
    root = ElementTree.parse(svg_path).getroot()
    ns = {"svg": "http://www.w3.org/2000/svg"}
    *_, width, height = map(float, root.get("viewBox").split())
    tx, ty = map(float, root.find("svg:g", ns).get("transform").split("translate(")[1].rstrip(")").split())
    node = next(t for t in root.iter("{http://www.w3.org/2000/svg}text") if t.text == text)
    return (float(node.get("x")) + tx) / width, (float(node.get("y")) + ty) / height


def _capture(stage_path, widget, focus, out):
    from pxr import Usd
    from grill.views import description, _graph
    from grill.views._qt import QtCore, QtGui, QtWidgets

    app = QtWidgets.QApplication([])
    app.setStyleSheet("QGraphicsView { background: rgb(56, 56, 56); }")  # USDView's, where these were first taken
    stage = Usd.Stage.Open(str(stage_path))
    if widget == "connections":
        dialog = description._ConnectableAPIViewer()
        target = dialog._graph_view
    elif widget == "layerstack":
        dialog = description.LayerStackComposition()
        dialog.setPrimPaths([_PRIM])
        target = dialog._graph_view
        splitter = target.parent()
        splitter.setSizes([200, splitter.sizes()[1], 1400])  # make room for the graph
    else:
        dialog = description.PrimComposition()
        target = dialog._dot_view

    svg_paths = []
    if isinstance(target, _graph._DotViewer):  # remember the SVG that dot writes
        load = target._graph_view.load
        target._graph_view.load = lambda path: (svg_paths.append(path.toLocalFile() if isinstance(path, QtCore.QUrl) else path), load(path))

    dialog.resize(2400, 1600)
    dialog.show()
    if widget == "connections":
        dialog.setPrim(stage.GetPrimAtPath(f"{_PRIM}/MATERIAL/usd_full"))
    elif widget == "layerstack":
        dialog.setStage(stage)
        dialog._layers.table.selectAll()
    else:
        dialog.setPrim(stage.GetPrimAtPath(_PRIM))

    view = target._graph_view if isinstance(target, _graph._DotViewer) else target
    viewport = view.viewport() if isinstance(view, QtWidgets.QAbstractScrollArea) else view

    def center():
        if isinstance(view, QtWidgets.QGraphicsView):
            if isinstance(view, _graph.GraphView):
                point = next(n for n in view._nodes_map.values() if focus in n.toPlainText()).sceneBoundingRect().center()
            else:
                x, y = _svg_point(svg_paths[-1], focus)
                rect = view._svg_item.boundingRect()
                point = QtCore.QPointF(rect.width() * x, rect.height() * y)
            view.centerOn(point)
            QtCore.QTimer.singleShot(1000, lambda: grab(view.mapFromScene(point)))
        else:  # QWebEngineView: scroll in the page, then report where the focus ended up
            view.page().runJavaScript(
                f"(() => {{const t = [...document.querySelectorAll('text')].find(t => t.textContent === {json.dumps(focus)});"
                "let r = t.getBoundingClientRect();"
                "window.scrollBy(r.x + r.width / 2 - innerWidth / 2, r.y + r.height / 2 - innerHeight / 2);"
                "r = t.getBoundingClientRect(); return JSON.stringify([r.x + r.width / 2, r.y + r.height / 2]);})()",
                0,
                lambda xy: QtCore.QTimer.singleShot(1000, lambda: grab(QtCore.QPoint(*map(round, json.loads(xy))))),
            )

    def grab(focus_point):
        # grab the screen, since QWebEngineView renders out of process
        screen = QtGui.QGuiApplication.primaryScreen().grabWindow(0)
        rect = QtCore.QRect(0, 0, *_SIZE)
        rect.moveCenter(viewport.mapToGlobal(focus_point))
        bounds = QtCore.QRect(viewport.mapToGlobal(QtCore.QPoint(0, 0)), viewport.size())  # stay within the view
        rect.moveLeft(max(bounds.left(), min(rect.left(), bounds.right() - rect.width())))
        rect.moveTop(max(bounds.top(), min(rect.top(), bounds.bottom() - rect.height())))
        ok = screen.copy(rect).save(str(out), quality=90)
        print(f"wrote {out}" if ok else f"could not write {out}")
        app.exit(0 if ok else 1)

    QtCore.QTimer.singleShot(8000, center)  # let dot and QtWebEngine finish
    QtCore.QTimer.singleShot(60000, lambda: app.exit(1))  # an exception in a Qt callback would otherwise hang
    return app.exec()


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--alab", type=Path, default=Path("/opt/grill-assets/ALab/ALab"), help="ALab folder containing entry.usda.")
    parser.add_argument("--out", type=Path, default=_IMAGES)
    parser.add_argument("--only", choices=_SHOTS, action="append", help="Image to re-create (default: all).")
    parser.add_argument("--_capture", nargs=3, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    stage_path = args.alab / "entity" / "lab_workbench01" / "lab_workbench01.usda"

    if args._capture:
        widget, focus, out = args._capture
        return _capture(stage_path, widget, focus, out)

    if not stage_path.exists():
        sys.exit(f"ALab not found: {stage_path}")
    command = [sys.executable, __file__]
    if not os.environ.get("DISPLAY") and sys.platform == "linux":
        if not (xvfb := shutil.which("xvfb-run")):
            sys.exit("No DISPLAY and no xvfb-run available.")
        command = [xvfb, "-a", "-s", "-screen 0 2600x1800x24", *command]
    env = {k: v for k, v in os.environ.items() if k not in {"QT_QPA_PLATFORM", "GRILL_GRAPH_VIEW_VIA_SVG", "GRILL_SVG_VIEW_AS_PIXMAP"}}
    if getattr(os, "geteuid", lambda: 1)() == 0:
        env.setdefault("QTWEBENGINE_DISABLE_SANDBOX", "1")
    args.out.mkdir(parents=True, exist_ok=True)
    failed = []
    for stem in args.only or _SHOTS:
        widget, variable, value, focus = _SHOTS[stem]
        out = args.out / f"{stem}.jpg"
        cmd = [*command, "--alab", str(args.alab), "--_capture", widget, focus, str(out)]
        if subprocess.run(cmd, env={**env, variable: value}).returncode:
            failed.append(stem)
    if failed:
        sys.exit(f"failed: {', '.join(failed)}")


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
