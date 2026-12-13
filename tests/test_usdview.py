"""USDView integration tests.

These need a full OpenUSD build that ships ``pxr.Usdviewq`` (e.g. conda-forge ``openusd``,
see ``environment.yml``). ``usd-core`` from PyPI does not include USDView, so they are skipped there.
"""
import argparse
import warnings
import tempfile
import unittest
from pathlib import Path

from pxr import Usd, UsdGeom, Sdf

try:
    from pxr import Usdviewq
    from pxr.Usdviewq import primContextMenuItems, attributeViewContextMenu
    from pxr.Usdviewq.appController import AppController
    from pxr.Usdviewq.common import PropertyViewIndex, PropertyViewDataRoles
except ImportError:
    Usdviewq = None

from grill.views._qt import QtWidgets, QtCore

_test_bed = Path(__file__).parent / "mini_test_bed" / "main-world-test.1.usda"
_GRILL_MENU = "👨‍🍳 Grill"


def _app_controller(usd_file):
    parser = argparse.ArgumentParser()
    launcher = Usdviewq.Launcher()
    launcher.RegisterPositionals(parser)
    launcher.RegisterOptions(parser)
    arg_parse_result = parser.parse_args([str(usd_file), "--norender"])
    launcher.ValidateOptions(arg_parse_result)
    return AppController(arg_parse_result, launcher.GetResolverContext)


def _menu_actions(menu, prefix=""):
    for action in menu.actions():
        if action.isSeparator():
            continue
        label = f"{prefix}{action.text()}"
        if action.menu():
            yield from _menu_actions(action.menu(), f"{label}|")
        else:
            yield label, action


@unittest.skipUnless(Usdviewq, "pxr.Usdviewq is not available (usd-core from PyPI does not ship USDView)")
class TestUSDView(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        from grill.views import usdview  # noqa: F401 (registers the plugin type and context menu patches)
        cls._app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        cls._tempdir = Path(tempfile.mkdtemp())

    def _controller(self, usd_file=_test_bed):
        controller = _app_controller(usd_file)
        self.addCleanup(self._close, controller)
        return controller

    @staticmethod
    def _close(controller):
        with warnings.catch_warnings():
            # USDView's own shutdown disconnects signals that PySide reports as never connected.
            warnings.filterwarnings("ignore", message=".*Failed to disconnect.*", category=RuntimeWarning)
            controller._cleanAndClose()

    def _new_top_levels(self, before):
        return [w for w in QtWidgets.QApplication.topLevelWidgets() if w.isVisible() and w not in before]

    def test_grill_menu(self):
        controller = self._controller()
        menu_bar = controller._mainWindow.menuBar()
        grill_menu = next((a.menu() for a in menu_bar.actions() if a.text() == _GRILL_MENU), None)
        self.assertIsNotNone(grill_menu, f"{_GRILL_MENU} menu not registered. Menus: {[a.text() for a in menu_bar.actions()]}")

        actions = dict(_menu_actions(grill_menu))
        widget_items = {
            "Spreadsheet Editor",
            "Prim Composition",
            "Connection Viewer",
            "LayerStack Composition|From Current Stage",
            "LayerStack Composition|From Selected Prims",
            "Stage Stats",
        }
        self.assertTrue(widget_items.issubset(actions), f"Missing menu items: {widget_items - set(actions)}")

        controller._dataModel.selection.setPrimPath("/Catalogue/Model/Blocks/Block_With_Inherited_Windows")
        for item in sorted(widget_items):
            with self.subTest(item=item):
                before = set(QtWidgets.QApplication.topLevelWidgets())
                actions[item].trigger()
                QtWidgets.QApplication.processEvents()
                opened = self._new_top_levels(before)
                self.assertTrue(opened, f"'{item}' did not show a widget")
                for widget in opened:
                    widget.close()

    def test_prim_context_menu(self):
        controller = self._controller()
        selection = controller._dataModel.selection
        selection.setPrimPath("/Catalogue/Model/Blocks/Block_With_Inherited_Windows")
        items = primContextMenuItems._GetContextMenuItems(controller, None)
        grill_items = {i.GetText(): i for i in items if type(i).__module__ == "grill.views.usdview"}
        expected = {
            "Inspect|Prim Composition",
            "Inspect|LayerStack Composition",
            "Inspect|Connections",
            "Copy Hierarchy|All Descendants",
            "Copy Hierarchy|Model Hierarchy",
            "Copy Hierarchy|Selection Only",
        }
        self.assertTrue(expected.issubset(grill_items), f"Missing context menu items: {expected - set(grill_items)}")

        for text in sorted(expected):
            with self.subTest(item=text):
                before = set(QtWidgets.QApplication.topLevelWidgets())
                grill_items[text].RunCommand()
                QtWidgets.QApplication.processEvents()
                for widget in self._new_top_levels(before):
                    widget.close()

        grill_items["Copy Hierarchy|Selection Only"].RunCommand()
        self.assertIn("Block_With_Inherited_Windows", QtWidgets.QApplication.clipboard().text())

    def test_attribute_context_menu(self):
        stage = Usd.Stage.CreateNew(str(self._tempdir / "attributes.usda"))
        sphere = UsdGeom.Sphere.Define(stage, "/sphere")
        sphere.CreateDisplayColorAttr([(1, 0, 0)])
        sphere.CreateRadiusAttr(2.0)
        sphere.CreatePurposeAttr(UsdGeom.Tokens.render)
        sphere.CreateDoubleSidedAttr(True)
        stage.Save()

        controller = self._controller(stage.GetRootLayer().realPath)
        live_stage = controller._dataModel.stage
        data_model = controller._dataModel
        data_model.selection.setPrimPath("/sphere")

        tree_item = QtWidgets.QTreeWidgetItem()
        tree_item.setData(PropertyViewIndex.TYPE, QtCore.Qt.ItemDataRole.WhatsThisRole, PropertyViewDataRoles.ATTRIBUTE)

        def grill_items():
            items = attributeViewContextMenu._GetContextMenuItems(tree_item, data_model)
            return {i.GetText(): i for i in items if type(i).__module__ == "grill.views.usdview" and i.ShouldDisplay()}

        prim = live_stage.GetPrimAtPath("/sphere")
        # single bool / token attributes offer quick "Set Value" sub-commands
        for name, expected_values in (("doubleSided", {"True", "False"}), ("purpose", set(UsdGeom.Imageable(prim).GetPurposeAttr().GetMetadata("allowedTokens")))):
            with self.subTest(attribute=name):
                data_model.selection.setProp(prim.GetAttribute(name))
                editor = grill_items()["Set Value|..."]
                self.assertTrue(editor.IsEnabled())
                sub_commands = dict(editor._GetSubCommands())
                self.assertEqual(set(sub_commands), expected_values)

        data_model.selection.setProp(prim.GetAttribute("purpose"))
        dict(grill_items()["Set Value|..."]._GetSubCommands())["proxy"]()
        self.assertEqual(prim.GetAttribute("purpose").Get(), UsdGeom.Tokens.proxy)

        # several attributes open the experimental value editor
        data_model.selection.clearProps()
        for name in ("primvars:displayColor", "radius", "purpose", "doubleSided"):
            data_model.selection.addProp(prim.GetAttribute(name))
        items = grill_items()
        before = set(QtWidgets.QApplication.topLevelWidgets())
        items["Edit Values"].RunCommand()
        QtWidgets.QApplication.processEvents()
        editors = self._new_top_levels(before)
        self.assertTrue(editors)
        for widget in editors:
            widget.close()

        # authored values can be blocked and cleared
        radius = prim.GetAttribute("radius")
        data_model.selection.setProp(radius)
        items = grill_items()
        self.assertTrue(items["Block Value"].IsEnabled())
        items["Block Value"].RunCommand()
        self.assertIsNone(radius.Get())
        self.assertTrue(items["Clear Value"].IsEnabled())
        items["Clear Value"].RunCommand()
        # Clear only removes the opinion at the current edit target; weaker opinions (the saved 2.0) remain.
        edit_layer = live_stage.GetEditTarget().GetLayer()
        spec = edit_layer.GetAttributeAtPath(radius.GetPath())
        self.assertFalse(spec and spec.HasDefaultValue())
        self.assertFalse(grill_items()["Clear Value"].IsEnabled())
