import argparse
import warnings
import tempfile
import unittest
from pathlib import Path

from pxr import Usd, UsdGeom

try:
    from pxr import Usdviewq
    from pxr.Usdviewq import primContextMenuItems, attributeViewContextMenu
    from pxr.Usdviewq.appController import AppController
    from pxr.Usdviewq.common import PropertyViewIndex, PropertyViewDataRoles
except ImportError:  # usd-core from PyPI does not ship USDView
    Usdviewq = None

from grill.views._qt import QtWidgets, QtCore

_test_bed = Path(__file__).parent / "mini_test_bed" / "main-world-test.1.usda"
_block = "/Catalogue/Model/Blocks/Block_With_Inherited_Windows"


def _menu_actions(menu, prefix=""):
    for action in menu.actions():
        label = f"{prefix}{action.text()}"
        if action.menu():
            yield from _menu_actions(action.menu(), f"{label}|")
        elif not action.isSeparator():
            yield label, action


def _grill_items(items):
    return {item.GetText(): item for item in items if type(item).__module__ == "grill.views.usdview"}


@unittest.skipUnless(Usdviewq, "pxr.Usdviewq is not available")
class TestUSDView(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        from grill.views import usdview  # noqa: F401 (registers the context menu items)
        cls._app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def _controller(self, usd_file=_test_bed):
        launcher = Usdviewq.Launcher()
        parser = argparse.ArgumentParser()
        launcher.RegisterPositionals(parser)
        launcher.RegisterOptions(parser)
        args = parser.parse_args([str(usd_file), "--norender"])
        launcher.ValidateOptions(args)
        controller = AppController(args, launcher.GetResolverContext)
        self.addCleanup(self._close, controller)
        return controller

    @staticmethod
    def _close(controller):
        with warnings.catch_warnings():  # USDView disconnects signals that were never connected
            warnings.filterwarnings("ignore", ".*Failed to disconnect", RuntimeWarning)
            controller._cleanAndClose()

    def _run_and_close(self, command):
        before = set(QtWidgets.QApplication.topLevelWidgets())
        command()
        opened = [w for w in QtWidgets.QApplication.topLevelWidgets() if w.isVisible() and w not in before]
        for widget in opened:
            widget.close()
        return opened

    def test_grill_menu(self):
        controller = self._controller()
        controller._dataModel.selection.setPrimPath(_block)
        grill_menu = next(a.menu() for a in controller._mainWindow.menuBar().actions() if "Grill" in a.text())
        actions = dict(_menu_actions(grill_menu))
        for item in (
            "Spreadsheet Editor",
            "Prim Composition",
            "Connection Viewer",
            "LayerStack Composition|From Current Stage",
            "LayerStack Composition|From Selected Prims",
            "Stage Stats",
        ):
            with self.subTest(item=item):
                self.assertTrue(self._run_and_close(actions[item].trigger))

    def test_prim_context_menu(self):
        controller = self._controller()
        controller._dataModel.selection.setPrimPath(_block)
        items = _grill_items(primContextMenuItems._GetContextMenuItems(controller, None))
        for text in ("Inspect|Prim Composition", "Inspect|LayerStack Composition", "Inspect|Connections"):
            with self.subTest(item=text):
                self.assertTrue(self._run_and_close(items[text].RunCommand))
        for text in ("Copy Hierarchy|All Descendants", "Copy Hierarchy|Model Hierarchy", "Copy Hierarchy|Selection Only"):
            items[text].RunCommand()
        self.assertIn("Block_With_Inherited_Windows", QtWidgets.QApplication.clipboard().text())

    def test_attribute_context_menu(self):
        stage = Usd.Stage.CreateNew(str(Path(tempfile.mkdtemp()) / "attributes.usda"))
        sphere = UsdGeom.Sphere.Define(stage, "/sphere")
        sphere.CreateDisplayColorAttr([(1, 0, 0)])
        sphere.CreateRadiusAttr(2.0)
        sphere.CreatePurposeAttr(UsdGeom.Tokens.render)
        sphere.CreateDoubleSidedAttr(True)
        stage.Save()

        data_model = self._controller(stage.GetRootLayer().realPath)._dataModel
        prim = data_model.stage.GetPrimAtPath("/sphere")
        selection = data_model.selection
        selection.setPrimPath(prim.GetPath())
        tree_item = QtWidgets.QTreeWidgetItem()
        tree_item.setData(PropertyViewIndex.TYPE, QtCore.Qt.ItemDataRole.WhatsThisRole, PropertyViewDataRoles.ATTRIBUTE)

        def items(*attribute_names):
            selection.clearProps()
            for name in attribute_names:
                selection.addProp(prim.GetAttribute(name))
            menu_items = attributeViewContextMenu._GetContextMenuItems(tree_item, data_model)
            return _grill_items(item for item in menu_items if item.ShouldDisplay())

        self.assertEqual({value for value, _ in items("doubleSided")["Set Value|..."]._GetSubCommands()}, {"True", "False"})
        dict(items("purpose")["Set Value|..."]._GetSubCommands())["proxy"]()
        self.assertEqual(prim.GetAttribute("purpose").Get(), UsdGeom.Tokens.proxy)

        self.assertTrue(self._run_and_close(items("primvars:displayColor", "radius", "purpose", "doubleSided")["Edit Values"].RunCommand))

        radius = prim.GetAttribute("radius")
        items("radius")["Block Value"].RunCommand()
        self.assertIsNone(radius.Get())
        items("radius")["Clear Value"].RunCommand()
        self.assertFalse(items("radius")["Clear Value"].IsEnabled())  # no opinion left on the edit target
