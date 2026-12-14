"""Re-create the asset structure diagram GIFs of the docs from the ALab ``chemistry_bottle01`` entity.

The OpenUSD style groups layers by model kind, so the single component ``chemistry_bottle01`` would be one node:
it uses the Car / ParkingLot test bed (from the OpenUSD instancing docs) instead.

Drives the real dialog with Qt events (clicks, rubber band selection, keys, ctrl + wheel zoom, alt + drag),
draws a cursor and a caption on each frame, then encodes them with ffmpeg (needs ``ffmpeg`` on PATH).

    python docs/asset_structure_gifs.py --alab /opt/grill-assets/ALab/ALab
"""
import os
import shutil
import argparse
import subprocess
import tempfile
from pathlib import Path

os.environ.setdefault("QTWEBENGINE_DISABLE_SANDBOX", "1")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from pxr import Sdf, Ar
from grill.views._qt import QtWidgets, QtCore, QtGui
from grill.views import _diagrams

_IMAGES = Path(__file__).resolve().parent / "source" / "images"
_ASSET = "entity/chemistry_bottle01/chemistry_bottle01.usda"
_PARKING_LOT = Path(__file__).resolve().parents[1] / "tests" / "diagrams_test_bed" / "parking_lot" / "ParkingLot.usda"
_ASSETS = {"OpenUSD": _PARKING_LOT}  # style: asset to record, when not the ALab one
_MID_CAPTIONS = {"OpenUSD": "Mid detail counts the arcs of each asset by type"}  # style: caption, when not the default
_STYLES = {"NAS": "asset_structure_nas.gif", "NVidia": "asset_structure_nvidia.gif", "OpenUSD": "asset_structure_openusd.gif"}  # style: image name
SIZE = QtCore.QSize(1280, 720)
FPS = 10


class Recorder:
    def __init__(self, browser, view, frames_dir):
        self.browser, self.view, self.dir = browser, view, Path(frames_dir)
        self.cursor = QtCore.QPointF(SIZE.width() / 2, SIZE.height() / 2)
        self.caption = ""
        self.pressed = False
        self.count = 0

    # --- frames ---
    def frame(self, repeat=1):
        QtWidgets.QApplication.processEvents()
        image = self.browser.grab().toImage().convertToFormat(QtGui.QImage.Format_RGB32)
        painter = QtGui.QPainter(image)
        painter.setRenderHint(QtGui.QPainter.Antialiasing)
        if self.caption:
            font = painter.font()
            font.setPointSize(15)
            painter.setFont(font)
            metrics = QtGui.QFontMetrics(font)
            width = metrics.horizontalAdvance(self.caption) + 40
            rect = QtCore.QRectF((image.width() - width) / 2, image.height() - 70, width, 44)
            painter.setPen(QtCore.Qt.NoPen)
            painter.setBrush(QtGui.QColor(30, 30, 30, 215))
            painter.drawRoundedRect(rect, 8, 8)
            painter.setPen(QtGui.QColor("white"))
            painter.drawText(rect, QtCore.Qt.AlignCenter, self.caption)
        # arrow cursor
        x, y = self.cursor.x(), self.cursor.y()
        arrow = QtGui.QPolygonF([QtCore.QPointF(x + dx, y + dy) for dx, dy in ((0, 0), (0, 21), (5, 16), (9, 25), (12, 24), (8, 15), (15, 15))])
        if self.pressed:
            painter.setPen(QtCore.Qt.NoPen)
            painter.setBrush(QtGui.QColor(255, 170, 0, 120))
            painter.drawEllipse(QtCore.QPointF(x, y), 14, 14)
        painter.setPen(QtGui.QPen(QtGui.QColor("white"), 1.5))
        painter.setBrush(QtGui.QColor("black"))
        painter.drawPolygon(arrow)
        painter.end()
        for _ in range(repeat):
            image.save(str(self.dir / f"{self.count:05d}.png"))
            self.count += 1

    def hold(self, seconds):
        self.frame(repeat=max(1, int(seconds * FPS)))

    def move_to(self, point, seconds=0.6, on_step=None):
        start, end = QtCore.QPointF(self.cursor), QtCore.QPointF(point)
        steps = max(1, int(seconds * FPS))
        for step in range(1, steps + 1):
            t = step / steps
            t = t * t * (3 - 2 * t)  # ease in / out
            self.cursor = start + (end - start) * t
            if on_step:
                on_step(self.cursor)
            self.frame()

    # --- coordinates ---
    def to_browser(self, widget, point):
        return QtCore.QPointF(widget.mapTo(self.browser, point.toPoint()))

    def viewport_point(self, browser_point):
        return self.view.viewport().mapFrom(self.browser, browser_point.toPoint())

    def node_point(self, node_id, x_fraction=0.5, y_offset=12):
        node = self.view._nodes_map[node_id]
        rect = node.sceneBoundingRect()
        scene_point = QtCore.QPointF(rect.left() + rect.width() * x_fraction, rect.top() + y_offset)
        return self.to_browser(self.view.viewport(), QtCore.QPointF(self.view.mapFromScene(scene_point)))

    # --- input ---
    def mouse(self, kind, browser_point, buttons, modifiers=QtCore.Qt.NoModifier):
        viewport = self.view.viewport()
        local = QtCore.QPointF(self.viewport_point(browser_point))
        button = QtCore.Qt.LeftButton if kind != QtCore.QEvent.MouseMove else QtCore.Qt.NoButton
        event = QtGui.QMouseEvent(kind, local, QtCore.QPointF(viewport.mapToGlobal(local.toPoint())), button, buttons, modifiers)
        QtWidgets.QApplication.sendEvent(viewport, event)

    def click_view(self, browser_point, seconds=0.6):
        self.move_to(browser_point, seconds)
        self.pressed = True
        self.mouse(QtCore.QEvent.MouseButtonPress, browser_point, QtCore.Qt.LeftButton)
        self.frame(2)
        self.mouse(QtCore.QEvent.MouseButtonRelease, browser_point, QtCore.Qt.NoButton)
        self.pressed = False
        self.frame(2)

    def drag_view(self, start, end, seconds=1.0, modifiers=QtCore.Qt.NoModifier):
        """Rubber band selection on empty space, or moving a node with Alt held."""
        self.move_to(start, 0.6, on_step=lambda p: self.mouse(QtCore.QEvent.MouseMove, p, QtCore.Qt.NoButton, modifiers))
        self.pressed = True
        self.mouse(QtCore.QEvent.MouseButtonPress, start, QtCore.Qt.LeftButton, modifiers)
        self.move_to(end, seconds, on_step=lambda p: self.mouse(QtCore.QEvent.MouseMove, p, QtCore.Qt.LeftButton, modifiers))
        self.mouse(QtCore.QEvent.MouseButtonRelease, end, QtCore.Qt.NoButton, modifiers)
        self.pressed = False
        self.frame(2)

    def click_button(self, text):
        button = next(b for b in self.browser.findChildren(QtWidgets.QPushButton) if b.text() == text)
        self.move_to(self.to_browser(button, QtCore.QPointF(button.rect().center())), 0.8)
        self.pressed = True
        button.setDown(True)
        self.frame(2)
        button.setDown(False)
        button.click()
        self.pressed = False
        self.frame(2)

    def key(self, key, text=None):
        event = QtGui.QKeyEvent(QtCore.QEvent.KeyPress, key, QtCore.Qt.NoModifier, text or "")
        QtWidgets.QApplication.sendEvent(self.view, event)
        self.frame(2)

    def zoom(self, ticks):
        local = QtCore.QPointF(self.viewport_point(self.cursor))
        for _ in range(abs(ticks)):
            event = QtGui.QWheelEvent(local, QtCore.QPointF(self.view.viewport().mapToGlobal(local.toPoint())), QtCore.QPoint(),
                                      QtCore.QPoint(0, 120 if ticks > 0 else -120), QtCore.Qt.NoButton, QtCore.Qt.ControlModifier,
                                      QtCore.Qt.NoScrollPhase, False)
            QtWidgets.QApplication.sendEvent(self.view.viewport(), event)
            self.frame(2)

    def empty_corner(self, top_left=True):
        viewport = self.view.viewport()
        point = QtCore.QPointF(12, 12) if top_left else QtCore.QPointF(viewport.width() - 12, viewport.height() - 12)
        return self.to_browser(viewport, point)


def _record(asset, style, out):
    layer = Sdf.Layer.FindOrOpen(str(asset))
    browser = getattr(_diagrams, f"_AssetStructureBrowser{style}")(layer, Ar.GetResolver().CreateDefaultContextForAsset(str(asset)))
    browser.setWindowTitle(f"Asset Structure Diagram ({style})")
    browser.resize(SIZE)
    browser.show()
    view = browser.findChild(_diagrams._AssetStructureGraphView)
    frames = Path(tempfile.mkdtemp())
    rec = Recorder(browser, view, frames)
    graph = view._graph
    frame_all = lambda: (view.scene().clearSelection(), rec.key(QtCore.Qt.Key_F, "f"))

    rec.caption = "Opening an asset shows its root layer"
    frame_all()
    rec.hold(1.5)

    rec.caption = "Select a layer, then expand its dependencies"
    rec.click_view(rec.node_point(0))
    rec.hold(0.5)
    rec.click_button("Expand Next Dependencies")
    rec.caption = "F frames the selection (or everything)"
    frame_all()
    rec.hold(1.5)

    rec.caption = "Drag to select, then 1 / 2 / 3 switch to low / mid / high detail"
    rec.drag_view(rec.empty_corner(True), rec.empty_corner(False))
    rec.key(QtCore.Qt.Key_1, "1")
    rec.hold(1.2)
    rec.key(QtCore.Qt.Key_2, "2")
    rec.caption = _MID_CAPTIONS.get(style, "Mid detail keeps prims with composition arcs")
    frame_all()
    rec.hold(1.5)

    rec.caption = "Expand all dependencies of the selected layers"
    rec.click_view(rec.node_point(0))
    rec.click_button("Expand All Dependencies")
    frame_all()
    rec.hold(2.5)

    # the bottom most layer without dependencies has room to grow when showing all of its content
    leaves = [i for i in view._viewing if not set(graph.successors(i)) - {i}]
    leaf = max(leaves, key=lambda i: view._nodes_map[i].sceneBoundingRect().bottom())
    rec.caption = "High detail shows the full content of a layer"
    rec.click_view(rec.node_point(leaf))
    rec.key(QtCore.Qt.Key_3, "3")
    rec.hold(1.5)
    rec.caption = "Ctrl + mouse wheel zooms"
    rec.move_to(rec.node_point(leaf, 0.5, 30), 0.5)
    rec.zoom(2)
    rec.hold(1.5)
    rec.zoom(-2)
    rec.hold(0.5)

    rec.caption = "Alt + drag moves layers: connections follow"
    start = rec.node_point(leaf, 0.5, 6)
    rec.drag_view(start, start + QtCore.QPointF(90, 110), seconds=1.2, modifiers=QtCore.Qt.AltModifier)
    rec.hold(1.5)

    rec.caption = ""
    frame_all()
    rec.move_to(QtCore.QPointF(SIZE.width() - 60, SIZE.height() - 60), 0.6)
    rec.hold(2)

    palette = frames / "palette.png"
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-framerate", str(FPS), "-i", str(frames / "%05d.png"),
                    "-vf", "palettegen=stats_mode=diff", str(palette)], check=True)
    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-framerate", str(FPS), "-i", str(frames / "%05d.png"), "-i", str(palette),
                    "-lavfi", "paletteuse=dither=bayer:bayer_scale=5:diff_mode=rectangle", str(out)], check=True)
    print(f"wrote {out}: {rec.count} frames, {out.stat().st_size / 1e6:.1f} MB")
    shutil.rmtree(frames)
    browser.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--alab", type=Path, default=Path("/opt/grill-assets/ALab/ALab"), help="ALab folder containing entry.usda.")
    parser.add_argument("--out", type=Path, default=_IMAGES)
    parser.add_argument("--only", choices=_STYLES, action="append", help="Style to record (default: all).")
    args = parser.parse_args()
    app = QtWidgets.QApplication([])
    for style in args.only or _STYLES:
        _record(_ASSETS.get(style, args.alab / _ASSET), style, args.out / _STYLES[style])


if __name__ == "__main__":
    main()
