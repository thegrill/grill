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
_PRIM = "/root/shelf01/chemistry_bottle01_0004"
# Images of a widget share its framing, so they overlay: the image is centered on a node (matched by one of its
# text lines) moved by an offset in graphviz points, and drawn at a scale in pixels per graphviz point.
_FRAMING = {  # widget: (node text, offset, scale, image size)
    "connections": ("full_normal_texture", (72, 0), 1.12, (1000, 720)),
    "layerstack": ("chemistry_bottle01.usda", (29, -40), 1.3, (1000, 720)),  # legend and display_high mesh run off the sides
    "prim": ("</root> (5)", (0, 0), 1.0, (1000, 720)),
}
_SHOTS = {  # image stem: (widget, environment variable, value)
    "connections_viewer_interactive": ("connections", "GRILL_GRAPH_VIEW_VIA_SVG", "0"),
    "connections_viewer_svg": ("connections", "GRILL_GRAPH_VIEW_VIA_SVG", "1"),
    "layerstack_composition_interactive": ("layerstack", "GRILL_GRAPH_VIEW_VIA_SVG", "0"),
    "layerstack_composition_svg": ("layerstack", "GRILL_GRAPH_VIEW_VIA_SVG", "1"),
    "prim_composition_svg": ("prim", "GRILL_SVG_VIEW_AS_PIXMAP", "0"),
    "prim_composition_pixmap": ("prim", "GRILL_SVG_VIEW_AS_PIXMAP", "1"),
}


def _svg_node(svg_path, text):
    """ID of the graphviz node with a ``text`` line, its offset (graphviz translates all nodes) and the document width."""
    root = ElementTree.parse(svg_path).getroot()
    graph = root.find("{http://www.w3.org/2000/svg}g")  # transform="scale(1 1) rotate(0) translate(x y)"
    offset = map(float, graph.get("transform").split("translate(")[1].rstrip(")").split())
    node = next(g for g in graph.iter() if g.get("class") == "node" and any(t.text == text for t in g.iter("{http://www.w3.org/2000/svg}text")))
    return node.get("id"), tuple(offset), float(root.get("viewBox").split()[2])


def _capture(stage_path, widget, out):
    focus, (dx, dy), scale, size = _FRAMING[widget]
    from pxr import Usd
    from grill.views import description, _graph
    from grill.views._qt import QtCore, QtGui, QtSvg, QtWidgets

    app = QtWidgets.QApplication([])
    app.setStyleSheet("QGraphicsView { background: rgb(56, 56, 56); }")  # USDView's, where these were first taken
    font = app.font()
    font.setPixelSize(13)  # close to the 14pt text graphviz sizes nodes for, so interactive nodes match the SVG ones
    app.setFont(font)
    stage = Usd.Stage.Open(str(stage_path))
    if widget == "connections":
        dialog = description._ConnectableAPIViewer()
        target = dialog._graph_view
    elif widget == "layerstack":
        dialog = description.LayerStackComposition()
        dialog._graph_precise_source_ports.setChecked(True)
        prims = Usd.PrimRange(stage.GetPrimAtPath(_PRIM), Usd.TraverseInstanceProxies())
        dialog.setPrimPaths(prim.GetPath() for prim in prims)  # descendants bring the mesh payloads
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
            if isinstance(view, _graph.GraphView):  # scene units are graphviz points
                node = next(n for n in view._nodes_map.values() if focus in n.toPlainText().splitlines())
                point, view_scale = node.sceneBoundingRect().center() + QtCore.QPointF(dx, dy), scale
            else:  # pixmap of the SVG, rendered larger than its size in points
                node_id, (tx, ty), width = _svg_node(svg_paths[-1], focus)
                pixels_per_point = view._svg_item.boundingRect().width() / width
                center = QtSvg.QSvgRenderer(svg_paths[-1]).boundsOnElement(node_id).center()
                point = (center + QtCore.QPointF(tx + dx, ty + dy)) * pixels_per_point
                view_scale = scale / pixels_per_point
                view.setBackgroundBrush(QtCore.Qt.white)
            view.resetTransform()
            view.scale(view_scale, view_scale)
            margin = max(size) / view_scale  # room to center on nodes near the edges
            view.setSceneRect(view.scene().itemsBoundingRect().adjusted(-margin, -margin, margin, margin))
            view.centerOn(point)
            QtCore.QTimer.singleShot(1000, lambda: grab(view.mapFromScene(point)))
        else:  # QWebEngineView: pad and size the SVG in pixels, then scroll the node to the center
            view.page().runJavaScript(
                "(() => {"
                f"const svg = document.documentElement, margin = {max(size) / scale}, dx = {dx * scale}, dy = {dy * scale};"
                "const [x, y, w, h] = svg.getAttribute('viewBox').split(' ').map(Number);"
                "svg.setAttribute('viewBox', `${x - margin} ${y - margin} ${w + 2 * margin} ${h + 2 * margin}`);"
                f"svg.setAttribute('width', `${{(w + 2 * margin) * {scale}}}px`);"
                f"svg.setAttribute('height', `${{(h + 2 * margin) * {scale}}}px`);"
                "const node = [...document.querySelectorAll('g.node')].find("
                f"g => [...g.querySelectorAll('text')].some(t => t.textContent === {json.dumps(focus)}));"
                "let r = node.getBoundingClientRect();"
                "window.scrollBy(r.x + r.width / 2 + dx - innerWidth / 2, r.y + r.height / 2 + dy - innerHeight / 2);"
                "r = node.getBoundingClientRect(); return JSON.stringify([r.x + r.width / 2 + dx, r.y + r.height / 2 + dy]);})()",
                0,
                lambda xy: QtCore.QTimer.singleShot(1000, lambda: grab(QtCore.QPoint(*map(round, json.loads(xy))))),
            )

    def grab(focus_point):
        # grab the screen, since QWebEngineView renders out of process
        screen = QtGui.QGuiApplication.primaryScreen().grabWindow(0)
        rect = QtCore.QRect(0, 0, *size)
        rect.moveCenter(viewport.mapToGlobal(focus_point))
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
    parser.add_argument("--_capture", nargs=2, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    stage_path = args.alab / "entity" / "lab_workbench01" / "lab_workbench01.usda"

    if args._capture:
        widget, out = args._capture
        return _capture(stage_path, widget, out)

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
        widget, variable, value = _SHOTS[stem]
        out = args.out / f"{stem}.jpg"
        cmd = [*command, "--alab", str(args.alab), "--_capture", widget, str(out)]
        if subprocess.run(cmd, env={**env, variable: value}).returncode:
            failed.append(stem)
    if failed:
        sys.exit(f"failed: {', '.join(failed)}")


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
