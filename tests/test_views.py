import io
import csv
import importlib
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from pxr import Usd, UsdGeom, Sdf, UsdShade, Ar

from grill import usd

try:
    from grill import cook, names
    _COOK_AVAILABLE = True
except ImportError as exc:
    _COOK_AVAILABLE = False
    print(f"'grill.cook' module failed to import. Unable to test: {exc.msg}")

from grill.views import description, sheets, create, _attributes, stats, _core, _graph, _qt, _diagrams
from grill.views._qt import QtWidgets, QtCore, QtGui

try:
    importlib.import_module(f"{QtWidgets.__package__}.QtWebEngineWidgets")
    _HAS_WEB_ENGINE = True
except ImportError:
    _HAS_WEB_ENGINE = False

# 2024-02-03 - Python-3.12 & USD-23.11
# leaving the PySide6 import below freezes windows in Python-3.12. Importing it first when running tests "fixes" the freeze.
# from PySide6 import QtWebEngineWidgets
# alternatively, the following can be called to ensure shared contexts are set, which also prevent the freeze of the application:
QtCore.QCoreApplication.setAttribute(QtCore.Qt.AA_ShareOpenGLContexts)
# but don't want to use that since that needs to be set prior to an application initialization (which grill can't control as in USDView, Maya, Houdini...)
# https://stackoverflow.com/questions/56159475/qt-webengine-seems-to-be-initialized

# There's about ~0.4s overhead from creating a QApplication for the tests.

# 2024-11-09 - Python-3.13 & USD-24.11
# python -m unittest --durations 0 test_views
# Slowest test durations
# ----------------------------------------------------------------------
# 0.354s     test_spreadsheet_editor (tests.test_views.TestViews.test_spreadsheet_editor)
# 0.288s     test_connection_view (tests.test_views.TestViews.test_connection_view)
# 0.237s     test_taxonomy_editor (tests.test_views.TestViews.test_taxonomy_editor)
# 0.236s     test_content_browser (tests.test_views.TestViews.test_content_browser)
# 0.217s     test_scenegraph_composition (tests.test_views.TestViews.test_scenegraph_composition)
# 0.180s     test_dot_call (tests.test_views.TestViews.test_dot_call)
# 0.051s     test_prim_filter_data (tests.test_views.TestViews.test_prim_filter_data)
# 0.050s     test_create_assets (tests.test_views.TestViews.test_create_assets)
# 0.038s     test_stats (tests.test_views.TestViews.test_stats)
# 0.037s     test_graph_views (tests.test_views.TestViews.test_graph_views)
# 0.032s     test_prim_composition (tests.test_views.TestViews.test_prim_composition)
# 0.029s     test_display_color_editor (tests.test_views.TestViews.test_display_color_editor)
# 0.004s     test_pan (tests.test_views.TestViews.test_pan)
# 0.001s     test_horizontal_scroll (tests.test_views.TestViews.test_horizontal_scroll)
#
# (durations < 0.001s were hidden; use -v to show these durations)
# ----------------------------------------------------------------------
# Ran 18 tests in 2.141s


class TestPrivate(unittest.TestCase):
    def test_common_paths(self):
        input_paths = [
            Sdf.Path("/world/hi"),
            Sdf.Path.absoluteRootPath,
            Sdf.Path("/hola/hello/new1"),
            Sdf.Path("/world/child/nested"),
            Sdf.Path("/invalid/1"),
            Sdf.Path("/hola/hello/new2"),
            Sdf.Path("/hola/hello/new2/twochild"),
            Sdf.Path("/hola/hello/new2/twochild/more"),
            Sdf.Path("/hola/hello/new2/a"),
            Sdf.Path("/hola/hello/new2/zzzzzzzzzzzzzzzzzzz"),
            Sdf.Path("/hola/hello/new3"),
            Sdf.Path("/hola/hello/n9/nested/one"),
            Sdf.Path("/hola/hello/new01/nested/deep"),
            Sdf.Path("/hola/hello/n9/nested/two"),
            Sdf.Path("/hola/bye/child"),
            Sdf.Path("/deep/nested/unique/path"),
            Sdf.Path("/alone"),
        ]
        actual = usd.common_paths(input_paths)
        expected = [
            Sdf.Path('/alone'),
            Sdf.Path('/deep/nested/unique/path'),
            Sdf.Path('/hola/bye/child'),
            Sdf.Path('/hola/hello/n9/nested/one'),
            Sdf.Path('/hola/hello/n9/nested/two'),
            Sdf.Path('/hola/hello/new01/nested/deep'),
            Sdf.Path('/hola/hello/new1'),
            Sdf.Path('/hola/hello/new2'),
            Sdf.Path('/hola/hello/new3'),
            Sdf.Path('/world/child/nested'),
            Sdf.Path('/world/hi'),
        ]
        self.assertEqual(actual, expected)


_test_bed = Path(__file__).parent / "mini_test_bed" / "main-world-test.1.usda"
_diagrams_nv_scenario = Path(__file__).parent / "diagrams_test_bed" / "scenario.usda"
_diagrams_parking_lot = Path(__file__).parent / "diagrams_test_bed" / "parking_lot" / "ParkingLot.usda"


def _diagram_layers_by_node(graph):
    """{root layer name: [layer names in node]}"""
    return {
        root.GetDisplayName(): sorted(layer.GetDisplayName() for layer in graph.nodes[node]._data['items']._maps_by_layer)
        for root, node in graph._node_by_root_layer.items()
    }


def _diagram_edges(graph):
    """Edges as (source node, source prim (or layer), source row, target node, target row, target row value)."""
    def owner(items, port):  # closest previous layer row, or row less indented than the given one (or itself)
        depth = items[port].depth
        is_owner = lambda item: item.value is _graph._TOTAL_SPAN or item.depth < depth
        return items[max((p for p, item in items.items() if p < port and is_owner(item)), default=port)].key

    roots = {node: root.GetDisplayName() for root, node in graph._node_by_root_layer.items()}
    result = []
    for source, target, (source_port, target_port) in graph.edges:
        source_items, target_items = graph.nodes[source]._data['items'], graph.nodes[target]._data['items']
        target_item = target_items[target_port]
        result.append((
            roots[source], owner(source_items, source_port), source_items[source_port].key,
            roots[target], target_item.key, target_item.value if isinstance(target_item.value, str) else "",
        ))
    return sorted(result)


def _openusd_edges(graph):
    """Edges as (source node, source row, target node, target row): OpenUSD edges start from the row authoring them."""
    return sorted((source, row, target, target_row) for source, _, row, target, target_row, _ in _diagram_edges(graph))


class TestViews(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls._app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    @classmethod
    def tearDownClass(cls):
        cls._app.quit()

    def test_connection_view(self):
        # https://openusd.org/release/tut_simple_shading.html
        stage = Usd.Stage.CreateInMemory()
        material = UsdShade.Material.Define(stage, '/TexModel/boardMat')
        pbrShader = UsdShade.Shader.Define(stage, '/TexModel/boardMat/PBRShader')
        roughness_name = "roughness"
        pbrShader.CreateInput(roughness_name, Sdf.ValueTypeNames.Float).Set(0.4)
        surface_name = "surface"
        material.CreateSurfaceOutput().ConnectToSource(pbrShader.ConnectableAPI(), surface_name)
        # Ensure cycles don't cause recursion
        cycle_input = pbrShader.CreateInput("cycle_in", Sdf.ValueTypeNames.Float)
        cycle_output = pbrShader.CreateOutput("cycle_out", Sdf.ValueTypeNames.Float)
        cycle_input.ConnectToSource(cycle_output)
        viewer = description._ConnectableAPIViewer()
        # Coverage: _ConnectableAPIViewer.setPrim() only calls `_graph_view.view()` for
        # GraphSVGViewer; our CI no longer selects the SVG viewer by default.
        viewer._graph_view = _graph._GraphSVGViewer(parent=viewer)
        # Avoid executing the external dot tool / web rendering, but still execute
        # the GraphSVGViewer.view() implementation so Codecov coverage doesn't regress.
        with (
            mock.patch(
                "grill.views._graph.nx.nx_pydot.write_dot",
                new=lambda subgraph, fobj: fobj.write("digraph G {}"),
            ),
            mock.patch("grill.views._graph._DotViewer.setDotPath", new=lambda *_args, **_kwargs: None),
        ):
            viewer.setPrim(material)
        graph = viewer._graph_view._graph
        self.assertEqual(graph.nodes[str(material.GetPrim().GetPath())]['ports'], ['', surface_name])
        self.assertEqual(graph.nodes[str(pbrShader.GetPrim().GetPath())]['ports'], ['', cycle_input.GetBaseName(), roughness_name, cycle_output.GetBaseName(), surface_name])
        viewer.setPrim(None)

    def test_scenegraph_composition(self):
        """Confirm that bidirectionality between layer stacks completes.

        Bidirectionality in the composition graph is achieved by:
            - parent_stage -> child_stage via a reference, payload arcs
            - child_stage -> parent_stage via a inherits, specializes arcs
        """
        stage = Usd.Stage.Open(str(_test_bed))

        widget = description.LayerStackComposition()
        # GraphView capabilities are tested elsewhere, so mock 'view' here.
        widget._graph_view.view = lambda indices: None
        widget.setStage(stage)

        widget._layers.table.selectAll()
        expectedAffectedPrims = 306
        actualListedPrims = widget._prims.model.rowCount()
        self.assertEqual(expectedAffectedPrims, actualListedPrims)

        widget._graph_precise_source_ports.setChecked(True)
        widget._update_graph_from_graph_info(widget._computed_graph_info)

        widget._has_specs.setChecked(True)
        widget._graph_edge_include[description.Pcp.ArcTypeReference].setChecked(False)
        widget.setPrimPaths({"/Catalogue/Model/Elements/Apartment"})
        widget.setStage(stage)

        widget._layers.table.selectAll()
        self.assertEqual(5, widget._layers.model.rowCount())
        self.assertEqual(1, widget._prims.model.rowCount())

        _core._which.cache_clear()
        with mock.patch("grill.views.description._which") as patch:  # simulate dot is not in the environment
            patch.return_value = None
            widget._graph_view.view([0,1])

        _core._which.cache_clear()
        with mock.patch("grill.views.description.nx.nx_agraph.write_dot") as patch:  # simulate pydot not installed
            patch.side_effect = ImportError
            widget._graph_view.view([0])

        widget.deleteLater()

    def test_prim_composition(self):
        stage = Usd.Stage.Open(str(_test_bed))
        prim = stage.GetPrimAtPath("/Catalogue/Model/Buildings/Multi_Story_Building/Windows/Apartment/Geom/Floor")
        widget = description.PrimComposition()
        widget._include_inert_nodes.setChecked(False)
        widget._compute_expanded_index.setChecked(False)
        widget._complete_target_layerstack.setChecked(True)

        # DotView capabilities are tested elsewhere, so mock 'setDotPath' here.
        widget._dot_view.setDotPath = lambda fp: None
        widget.setPrim(prim)

        # cheap. prim is affected by 2 layers
        # single child for this prim.
        self.assertTrue(widget.composition_tree._model.invisibleRootItem().hasChildren())
        widget._compute_expanded_index.setChecked(True)
        widget._complete_target_layerstack.setChecked(True)
        widget.setPrim(prim)
        self.assertTrue(widget.composition_tree._model.invisibleRootItem().hasChildren())

        with mock.patch("grill.views.description.QtWidgets.QApplication.keyboardModifiers") as patch:
            patch.return_value = QtCore.Qt.ShiftModifier
            root_idx = widget.composition_tree._model.index(0, 0)
            widget.composition_tree.expanded.emit(root_idx)
            widget.composition_tree.collapsed.emit(root_idx)

        widget.setPrim(None)
        self.assertFalse(widget.composition_tree._model.invisibleRootItem().hasChildren())

        widget.clear()

    def test_spreadsheet_editor(self):
        widget = sheets.SpreadsheetEditor()
        widget._model_hierarchy.setChecked(False)  # default is True
        stage = Usd.Stage.Open(str(_test_bed))
        stage.SetEditTarget(stage.GetSessionLayer())
        with Sdf.ChangeBlock():
            stage.OverridePrim("/child_orphaned")
            stage.GetPrimAtPath("/Catalogue/Model/Blocks").SetActive(False)
        widget._orphaned.setChecked(True)
        widget.setStage(stage)
        self.assertEqual(stage, widget.stage)
        widget.table.scrollContentsBy(10, 10)

        widget.table.selectAll()

        widget.table.clearSelection()
        widget._column_options[0]._line_filter.setText("hade")
        widget._column_options[0]._updateMask()
        widget.table.resizeColumnToContents(0)

        widget.table.selectAll()
        expected_rows = {0, 1, 2}  # 1 prim from filtered name: /Catalogue/Shade /Catalogue/Shade/Color /Catalogue/Shade/Color/ModelDefault
        visible_rows = ({i.row() for i in widget.table.selectedIndexes()})
        self.assertEqual(visible_rows, expected_rows)

        widget._copySelection()
        clip = QtWidgets.QApplication.instance().clipboard().text()
        data = tuple(csv.reader(io.StringIO(clip), delimiter=csv.excel_tab.delimiter))
        expected_data = (
            ['/Catalogue/Shade', 'Shade', '', '', '', 'False', '', 'False'],
            ['/Catalogue/Shade/Color', 'Color', '', '', '', 'False', '', 'False'],
            ['/Catalogue/Shade/Color/ModelDefault', 'ModelDefault', 'ModelDefault', '', '', 'False', '', 'False'],
        )
        self.assertEqual(data, expected_data)

        widget.table.clearSelection()

        widget._model_hierarchy.click()  # enables model hierarchy, which we don't have any
        widget.table.selectAll()
        expected_rows = {0, 1}
        visible_rows = ({i.row() for i in widget.table.selectedIndexes()})
        self.assertEqual(expected_rows, visible_rows)

        widget.table.clearSelection()

        widget._lock_all.click()
        widget._conformLockSwitch()
        widget._vis_all.click()
        widget._conformVisibilitySwitch()

        widget._column_options[0]._line_filter.setText("")
        widget._model_hierarchy.click()  # disables model hierarchy, which we don't have any
        widget.table.selectAll()
        with mock.patch(f"{QtWidgets.__name__}.QMessageBox.warning", new=lambda *args: print(args)):
            widget._pasteClipboard()

        widget.model._prune_children = {Sdf.Path("/pruned")}

        widget._column_options[0]._line_filter.setText("")
        widget.table.clearSelection()
        widget._active.setChecked(False)
        widget._classes.setChecked(True)
        widget._filters_logical_op.setCurrentIndex(1)
        widget.stage = stage
        widget.table.selectAll()
        expected_colors = {str(each.value): each for each in sheets._PrimTextColor}  # colors are not hashable
        expected_fonts = {each.weight() for each in (  # font not hashable in PySide2
            sheets._prim_font(),
            sheets._prim_font(abstract=True),
            sheets._prim_font(abstract=True, orphaned=True),
            sheets._prim_font(orphaned=True),
        )}
        self.assertEqual(len(expected_fonts), 3)  # three weights: Light, ExtraLight, Normal
        collected_fonts = set()
        for each in widget.table.selectionModel().selectedIndexes():
            color_key = str(each.data(role=QtCore.Qt.ForegroundRole))
            font = each.data(role=QtCore.Qt.FontRole)
            font_key = font.weight()
            expected_colors.pop(color_key, None)
            collected_fonts.add(font_key)

        self.assertEqual(expected_fonts, collected_fonts)

    def test_prim_filter_data(self):
        stage = Usd.Stage.Open(str(_test_bed))
        stage.SetEditTarget(stage.GetSessionLayer())
        instance = stage.GetPrimAtPath('/Catalogue/Model/Blocks/Block_With_Inherited_Windows/Building1/Windows/Apartment')
        instance.SetActive(False)
        instance.Unload()
        over = stage.OverridePrim("/Orphaned")
        widget = sheets.SpreadsheetEditor()
        for stage_value in (stage, None):
            widget.setStage(stage_value)
            for each in range(2):
                widget._filters_logical_op.setCurrentIndex(each)
                widget._model_hierarchy.click()  # default is True
                widget._orphaned.click()
                widget._classes.click()
                widget._defined.click()
                widget._active.click()
                widget._inactive.click()
        widget.model._root_paths = {over.GetPath(), over.GetPath()}
        widget.model._prune_children = {over.GetPath()}
        widget.setStage(stage)

    def test_dot_call(self):
        """Test execution of function by mocking dot with python call"""
        with mock.patch("grill.views.description._which") as patch:
            patch.return_value = 'python'
            error, targetpath = _graph._dot_2_svg('nonexisting_path')
            # an error would be reported back
            self.assertIsNotNone(error)

    def test_content_browser(self):
        stage = Usd.Stage.Open(str(_test_bed))

        path_with_variant = Sdf.Path("/Origin{color=blue}Geom/Floor.primvars:displayColor")
        spawned_path = Sdf.Path("/Catalogue/Model/Buildings/Multi_Story_Building/Windows/Apartment")
        apartments_layer = Sdf.Layer.FindOrOpen(str(_test_bed.parent / "Model-Elements-Apartment.1.usda"))
        layers = stage.GetLayerStack() + [apartments_layer]
        args = layers, None, stage.GetPathResolverContext(), (Sdf.Path("/"), spawned_path, path_with_variant)
        anchor = layers[0]

        _core_run = _core._run

        def _fake_run(run_args: list):
            return "", Sdf.Layer.FindOrOpen(run_args[-1]).ExportToString()

        # sdffilter still not coming via pypi, so patch for now
        with mock.patch("grill.views.description._core._run", new=_fake_run):
            dialog = description._start_content_browser(*args)
            browser: description._PseudoUSDBrowser = dialog.findChild(description._PseudoUSDBrowser)
            assert browser._browsers_by_layer.values()
            first_browser_widget, = browser._browsers_by_layer.values()
            first_browser_widget._format_options.setCurrentIndex(0)  # pseudoLayer (through sdffilter)
            first_browser_widget._format_options.setCurrentIndex(1)  # outline (through sdffilter)
            first_browser_widget._format_options.setCurrentIndex(2)  # usdtree (through usdtree)
            first_browser_widget._format_options.setCurrentIndex(0)

            browser_tab: description._PseudoUSDTabBrowser = first_browser_widget.findChild(description._PseudoUSDTabBrowser)
            browser._on_identifier_requested(anchor, layers[1].identifier)
            with mock.patch(f"{QtWidgets.__name__}.QMessageBox.warning", new=lambda *args: print(args)):
                browser._on_identifier_requested(anchor, "/missing/file.usd")
                _, empty_png = tempfile.mkstemp(suffix=".png")
                browser._on_identifier_requested(anchor, empty_png)
                _, empty_usd = tempfile.mkstemp(suffix=".usda")
                browser._on_identifier_requested(anchor, empty_usd)

            menu = browser._menu_for_tab(0)
            self.assertTrue(bool(menu.actions()))

            position = QtCore.QPoint(10, 10)
            pixelDelta = QtCore.QPoint(0, 0)
            angleDelta_zoomIn = QtCore.QPoint(0, 120)
            buttons = QtCore.Qt.NoButton
            modifiers = QtCore.Qt.ControlModifier
            phase = QtCore.Qt.NoScrollPhase
            inverted = False

            # ZOOM IN
            event = QtGui.QWheelEvent(position, position, pixelDelta, angleDelta_zoomIn, buttons, modifiers, phase, inverted)
            browser_tab.wheelEvent(event)

            # Assert that the scale has changed according to the zoom logic
            angleDelta_zoomOut = QtCore.QPoint(-120, 0)

            # ZOOM OUT
            event = QtGui.QWheelEvent(position, position, pixelDelta, angleDelta_zoomOut, buttons, modifiers, phase, inverted)
            browser_tab.wheelEvent(event)

            browser._close_many(range(len(browser._tab_layer_by_idx)))
            for child in dialog.findChildren(description._PseudoUSDBrowser):
                child._resolved_layers.clear()

            # create a temporary file loadable by our image tab
            image = QtGui.QImage(QtCore.QSize(1, 1), QtGui.QImage.Format_RGB888)
            image.fill(QtGui.QColor(255, 0, 0))
            targetpath = str(Path(tempfile.mkdtemp()) / "image.jpg")
            image.save(targetpath, "JPG")
            browser._on_identifier_requested(anchor, targetpath)

            invalid_crate_layer = Sdf.Layer.CreateAnonymous()
            invalid_crate_layer.ImportFromString(
                # Not valid in USD-24.05: https://github.com/PixarAnimationStudios/OpenUSD/blob/59992d2178afcebd89273759f2bddfe730e59aa8/pxr/usd/sdf/testenv/testSdfParsing.testenv/baseline/127_varyingRelationship.sdf#L9
                """#sdf 1.4.32
                def GprimSphere "Sphere"
                {
                    delete varying rel constraintTarget = </Pivot3>
                    add varying rel constraintTarget = [
                        </Pivot3>,
                        </Pivot2>,
                    ]
                    reorder varying rel constraintTarget = [
                        </Pivot2>,
                        </Pivot>,
                    ]
                    varying rel constraintTarget.default = </Pivot>    
                }
                """
            )
            description._start_content_browser([invalid_crate_layer], None, stage.GetPathResolverContext(), ())

        with mock.patch("grill.views.description._which") as patch:
            patch.return_value = None
            with self.assertRaisesRegex(ValueError, "Expected arguments to contain an executable value on the first index"):
                description._start_content_browser(*args)

        error, result = _core._run(["python", 42])
        self.assertTrue(error.startswith('expected str'))
        self.assertEqual(result, "")

    def test_display_color_editor(self):
        stage = Usd.Stage.Open(str(_test_bed))
        stage.SetEditTarget(stage.GetSessionLayer())
        sphere = UsdGeom.Sphere(stage.GetPrimAtPath('/Catalogue/Model/Elements/Apartment/Geom/Volume'))
        color_var = sphere.GetDisplayColorPrimvar()
        editor = _attributes._DisplayColorEditor(color_var)

        with mock.patch("grill.views._attributes.QtWidgets.QColorDialog.getColor", new=lambda *_, **__: QtGui.QColor(255, 255, 0)):
            editor._color_launchers["Color"][0].click()

        color_var.SetInterpolation(UsdGeom.Tokens.vertex)
        editor = _attributes._DisplayColorEditor(color_var)
        editor._update_value()
        editor._random.click()

        xform = stage.DefinePrim("/x")
        primvar = UsdGeom.Gprim(xform.GetPrim()).CreateDisplayColorPrimvar()
        editor = _attributes._DisplayColorEditor(primvar)
        with self.assertRaises(TypeError):  # atm some gprim types are not supported
            editor._update_value()

        editor = _attributes._DisplayColorEditor(UsdGeom.Primvar())
        self.assertEqual(len(editor._value), 1)

    def test_stats(self):
        empty = stats.StageStats()
        self.assertEqual(empty._usd_tree.topLevelItemCount(), 0)

        stage = Usd.Stage.Open(str(_test_bed))
        widget = stats.StageStats(stage=stage)
        self.assertGreater(widget._usd_tree.topLevelItemCount(), 1)
        with mock.patch.dict(_qt.__dict__):
            _qt.__dict__.pop("QtCharts", None)
            stats.StageStats(stage=stage)

    def test_graph_views(self):
        viewer = _graph.GraphView()

        with (
            mock.patch(f"grill.views._graph.drawing.nx_pydot.graphviz_layout", new=lambda graph, **__: dict.fromkeys(graph.nodes, (0,0))),
        ):
            for invalid_node_data, error_message in (
                    (dict(shape='record'), "'label' must be supplied"),
                    (dict(shape='record', label='no record'), "a record 'label' in the form of"),
                    (dict(shape='record', label='{1}'), "a record 'label' in the form of"),
                    (dict(shape='record', label='{<0>1}', ports=('first', 'second')), "record 'shape' and 'ports' are mutually exclusive"),
                    (dict(shape='none'), "A label must be provided"),
            ):
                invalid_graph = _graph.nx.MultiDiGraph()
                invalid_graph.add_nodes_from([(1, invalid_node_data)])
                with self.assertRaisesRegex(ValueError, error_message):
                    viewer.graph = invalid_graph

        viewer = _graph.GraphView()
        viewer.view(tuple())

        nodes_info = {
            1: dict(
                label="{<one>x:y:z|<two>z}",
                style="rounded",  # these can be set at the graph level
                shape="record",
            ),
            2: dict(
                label="{<three>a|<four>b}",
                style='rounded',
                shape="record",
            ),
            3: dict(
                label="{<five>c|<six>d}",
                style='rounded',
                shape="record",
            ),
            "parent": dict(
                shape="box", fillcolor="#afd7ff", color="#1E90FF", style="filled,rounded"
            ),
            "child1": dict(
                shape="box", fillcolor="#afd7ff", color="#1E90FF", style="filled,rounded"
            ),
            "child2": dict(
                shape="box", fillcolor="#afd7ff", color="#1E90FF", style="invis"
            ),
        }
        edges_info = (
            (1, 1, dict(color='sienna:crimson:orange')),
            (1, 2, dict(color='crimson')),
            (2, 1, dict(color='seagreen')),
            (3, 2, dict(color='steelblue', tailport='five')),
            (3, 1, dict(color='hotpink', tailport='five')),
            ("parent", "child1"),
            ("parent", "child2", dict(label='invis')),
        )

        graph = _graph.nx.MultiDiGraph()
        graph.add_nodes_from(nodes_info.items())
        graph.add_edges_from(edges_info)
        graph.graph['graph'] = {'rankdir': 'LR'}
        graph.graph['edge'] = {"color": 'crimson'}
        outline_color = "#4682B4"  # 'steelblue'
        background_color = "#F0FFFF"  # 'azure'
        table_row = '<tr><td port="{port}" border="0" bgcolor="{color}" style="ROUNDED">{text}</td></tr>'

        connection_nodes = dict(
            ancestor=dict(
                ports=('', 'cycle_in', 'roughness', 'cycle_out', 'surface'),
                shape='none',
                connections=dict(
                    surface=[('successor', 'surface')],
                    cycle_out=[('ancestor', 'cycle_in')],
                ),
            ),
            successor=dict(
                ports=('', 'surface'),
                shape='none',
                connections=dict(),
            )
        )
        connection_edges = []

        def _add_edges(src_node, src_name, tgt_node, tgt_name):
            tooltip = f"{src_node}.{src_name} -> {tgt_node}.{tgt_name}"
            connection_edges.append((src_node, tgt_node, {"tailport": src_name, "headport": tgt_name, "tooltip": tooltip}))

        for node, data in connection_nodes.items():
            label = f'<<table border="1" cellspacing="2" style="ROUNDED" bgcolor="{background_color}" color="{outline_color}">'
            label += table_row.format(port="", color="white",
                                      text=f'<font color="{outline_color}"><b>{node}</b></font>')
            for port in data['ports']:
                if not port:
                    continue
                sources = data['connections'].get(port, [])  # (valid, invalid): we care only about valid sources (index 0)
                color = r"#F08080" if sources else background_color
                label += table_row.format(port=port, color=color, text=f'<font color="#242828">{port}</font>')
                for source_node, source_port in sources:
                    # node_id='ancestor', port_name='cycle_out', ancestor, source.sourceName='cycle_in'
                    # tooltip='/TexModel/boardMat/PBRShader.cycle_in -> /TexModel/boardMat/PBRShader.cycle_out'
                    _add_edges(node, port, source_node, source_port)

            label += '</table>>'
            data['label'] = label
            data.pop('connections', None)

        graph.add_nodes_from(connection_nodes.items())
        graph.add_edges_from(connection_edges)

        widget = QtWidgets.QFrame()
        splitter = QtWidgets.QSplitter(QtCore.Qt.Horizontal)

        def _use_test_dot(subgraph, fp):
            source_path = Path(__file__).parent / "test_data/_mini_graph.dot"
            fp.write(source_path.read_text(encoding="utf-8"))

        def _use_test_svg(self, filepath):
            return self._on_dot_result(str(Path(__file__).parent / "test_data/_mini_graph.svg"))

        def _test_positions(graph, prog):
            return {
                1: (218.75, 90.1),
                2: (322.75, 90.1),
                3: (76.125, 61.1),
                'parent': (76.125, 190.1),
                'child1': (218.75, 217.1),
                'child2': (218.75, 163.1),
                'ancestor': (76.125, 316.1),
                'successor': (218.75, 282.1),
            }

        with (
            mock.patch(f"grill.views._graph.nx.nx_pydot.write_dot", new=_use_test_dot),
            mock.patch(f"grill.views._graph.nx.nx_agraph.write_dot", new=_use_test_dot),
            mock.patch(f"grill.views._graph._DotViewer.setDotPath", new=_use_test_svg),
            mock.patch(f"grill.views._graph.drawing.nx_pydot.graphviz_layout", new=_test_positions),
        ):
            self.addCleanup(setattr, _graph, "_USE_SVG_VIEWPORT", _graph._USE_SVG_VIEWPORT)
            svg_viewer_modes = (True, False) if _HAS_WEB_ENGINE else (True,)
            for cls in _graph.GraphView, _graph._GraphSVGViewer:
                for pixmap_enabled in (svg_viewer_modes if cls == _graph._GraphSVGViewer else (False,)):
                    _graph._USE_SVG_VIEWPORT = pixmap_enabled

                    child = cls(parent=widget)

                    if isinstance(child, _graph.GraphView):
                        with self.assertRaisesRegex(LookupError, "Could not find sender"):
                            invalid_uril = QtCore.QUrl(f"{child.url_id_prefix}not_a_digit")
                            child._graph_url_changed(invalid_uril)
                    else:
                        with self.assertRaisesRegex(RuntimeError, "'graph' attribute not set yet"):
                            invalid_uril = QtCore.QUrl(f"{child.url_id_prefix}not_a_digit")
                            child._graph_url_changed(invalid_uril)
                        child._on_dot_error("nothing set yet")

                    if cls == _graph._GraphSVGViewer and not pixmap_enabled:
                        # QWebEngineView in use, no need to test its 'load' method
                        child._graph_view.load = lambda fp: None
                    child._graph = graph
                    child.view(graph.nodes)
                    child.setMinimumWidth(150)
                    splitter.addWidget(child)

                    if isinstance(child, _graph.GraphView):
                        for item in child.scene().items():
                            item.boundingRect()  # trigger bounding rect logic
                            if isinstance(item, _graph._Edge):
                                cycle_collected = True
                            if isinstance(item, _graph._Node):
                                nodes_hovered_checked = True

                                # Test hover with no modifiers
                                event = QtWidgets.QGraphicsSceneHoverEvent(QtCore.QEvent.GraphicsSceneHoverMove)
                                center = item.sceneBoundingRect().center()
                                event.setScenePos(center)
                                item.hoverEnterEvent(event)
                                self.assertEqual(item.cursor().shape(), QtGui.Qt.ArrowCursor)
                                self.assertEqual(item.textInteractionFlags(), item._default_text_interaction)
                                item.hoverLeaveEvent(event)

                                # Test hover with Ctrl modifier
                                event = QtWidgets.QGraphicsSceneHoverEvent(QtCore.QEvent.GraphicsSceneHoverMove)
                                event.setScenePos(center)
                                event.setModifiers(QtCore.Qt.ControlModifier)
                                item.hoverEnterEvent(event)
                                self.assertEqual(item.cursor().shape(), QtGui.Qt.PointingHandCursor)
                                item.hoverLeaveEvent(event)

                                # Test hover with Alt modifier
                                event = QtWidgets.QGraphicsSceneHoverEvent(QtCore.QEvent.GraphicsSceneHoverMove)
                                event.setScenePos(item.sceneBoundingRect().center())
                                event.setModifiers(QtCore.Qt.AltModifier)
                                item.hoverEnterEvent(event)
                                self.assertEqual(item.cursor().shape(), QtGui.Qt.ClosedHandCursor)
                                self.assertEqual(item.textInteractionFlags(), QtCore.Qt.NoTextInteraction)
                                item.hoverLeaveEvent(event)

                                item.itemChange(QtWidgets.QGraphicsItem.ItemPositionHasChanged, (1,1))

                        self.assertTrue(cycle_collected)
                        self.assertTrue(nodes_hovered_checked)

                    child.filter_edges = lambda src, tgt, port: src not in graph.nodes
                    child.view(graph.nodes)

    def test_asset_structure_browser(self):
        stage = Usd.Stage.Open(str(_test_bed))
        root_layer = stage.GetRootLayer()
        resolver_context = stage.GetPathResolverContext()
        parent = None

        graph = _diagrams._AssetStructureGraph(resolver_context=resolver_context)
        root_node = graph._add_node_from_layer(root_layer)
        graph._prepare_for_display(root_node)
        root_nodes = [root_node]

        widget = _diagrams._AssetStructureGraphView(parent=parent)
        widget._graph = graph
        widget.view(root_nodes)

        widget.setLOD(root_nodes, _graph._LOD.LOW)

        # ensure that expanding first level of dependencies does not prevent further recursive expansion
        # from connecting edges on existing nodes
        nodes_added = graph._expand_dependencies(root_nodes, recursive=False)
        new_nodes_to_view = set(root_nodes).union(nodes_added)
        widget.view(new_nodes_to_view)
        widget._export_svg()

        nodes_added = graph._expand_dependencies(nodes_added, recursive=True)
        new_nodes_to_view = set(new_nodes_to_view).union(nodes_added)
        widget.view(new_nodes_to_view)
        widget._export_svg()

        # confirm there's no issue when swapping back and forth between high, mid and low LODs
        widget.setLOD(new_nodes_to_view, _graph._LOD.HIGH)
        widget._export_svg()

        widget.setLOD(new_nodes_to_view, _graph._LOD.LOW)
        widget._export_svg()

        widget.setLOD(new_nodes_to_view, _graph._LOD.MID)
        widget._export_svg()

    def test_asset_structure_expand_all_after_expand_next(self):
        """Expanding all dependencies reaches the full structure also when the first level was expanded already."""
        layer = Sdf.Layer.FindOrOpen(str(_diagrams_nv_scenario))
        expected = _diagrams._AssetStructureGraph()
        expected._expand_dependencies([expected._add_node_from_layer(layer)], recursive=True)
        self.assertEqual(len(expected.nodes), 4)  # scenario, factory, loading_dock and barrel

        graph = _diagrams._AssetStructureGraph()
        root = graph._add_node_from_layer(layer)
        graph._expand_dependencies([root], recursive=False)
        self.assertEqual(len(graph.nodes), 3)  # barrel is a dependency of the second level
        updated = graph._expand_dependencies([root], recursive=True)
        self.assertEqual(set(graph._node_by_root_layer), set(expected._node_by_root_layer))
        self.assertEqual(len(graph.edges), len(expected.edges))
        self.assertTrue(updated)

    def test_asset_structure_conversion(self):
        layer = Sdf.Layer.FindOrOpen(str(_diagrams_nv_scenario))
        graph = _diagrams._AssetStructureGraph()
        root_node = graph._add_node_from_layer(layer)
        graph._prepare_for_display(root_node)
        self.assertEqual(list(graph.nodes[root_node]._data['items']), [0, 9, 10, 7, 8, 5, 6, 4, 3, 2, 1])
        from grill.views._graph import _TableItem, _LOD, _TOTAL_SPAN
        expected_items = {
            0: _TableItem(lod=_LOD.LOW,
                          depth=0,
                          key='scenario.usda',
                          value=_TOTAL_SPAN,
                          display_attributes=...),
            1: _TableItem(lod=_LOD.MID,
                          depth=5,
                          key='barrel',
                          value='',
                          display_attributes=...),
            2: _TableItem(lod=_LOD.MID,
                          depth=4,
                          key='Geometry',
                          value='',
                          display_attributes=...),
            3: _TableItem(lod=_LOD.MID,
                          depth=3,
                          key='Barrel',
                          value='',
                          display_attributes=...),
            4: _TableItem(lod=_LOD.MID,
                          depth=2,
                          key='prototypes',
                          value='',
                          display_attributes=...),
            5: _TableItem(lod=_LOD.MID,
                          depth=1,
                          key='Factory_0',
                          value='',
                          display_attributes=...),
            6: _TableItem(lod=_LOD.MID,
                          depth=2,
                          key='references',
                          value='@...@',
                          display_attributes=...),
            7: _TableItem(lod=_LOD.MID,
                          depth=1,
                          key='LoadingDock_1',
                          value='Xform',
                          display_attributes=...),
            8: _TableItem(lod=_LOD.MID,
                          depth=2,
                          key='references',
                          value='@...@',
                          display_attributes=...),
            9: _TableItem(lod=_LOD.MID,
                          depth=1,
                          key='Factory_1',
                          value='Xform',
                          display_attributes=...),
            10: _TableItem(lod=_LOD.MID,
                           depth=2,
                           key='references',
                           value='@...@',
                           display_attributes=...)
            }
        real_items = graph.nodes[root_node]._data['items']
        for index, expected_item in expected_items.items():
            real_item = real_items[index]
            self.assertEqual(expected_item.lod, real_item.lod)
            self.assertEqual(expected_item.depth, real_item.depth)
            self.assertEqual(expected_item.key, real_item.key)
            self.assertEqual(expected_item.value, real_item.value)
        expected_table_rows = [
            (0, '<TR><TD BORDER="0" COLOR="#E0E0E0" COLSPAN="15" PORT="C0R0" WIDTH="50" BGCOLOR="#FAFAFA"><FONT COLOR="#6C6C6C">scenario.usda</FONT></TD><td BORDER="0" BGCOLOR="#FAFAFA" PORT="C1R0"></td></TR>'),
            (9, '<TR><TD BORDER="0" BGCOLOR="#FAFAFA"></TD><TD BORDER="1" COLOR="#E0E0E0" COLSPAN="5" PORT="C0R9" WIDTH="50">Factory_1</TD><TD BORDER="1" COLOR="#E0E0E0" COLSPAN="5" PORT="C1R9" WIDTH="50">Xform</TD><TD BORDER="0" BGCOLOR="#FAFAFA"></TD><TD BORDER="0" BGCOLOR="#FAFAFA"></TD><TD BORDER="0" BGCOLOR="#FAFAFA"></TD><TD BORDER="0" BGCOLOR="#FAFAFA"></TD><TD BORDER="0" BGCOLOR="#FAFAFA"></TD></TR>'),
            (10, '<TR><TD BORDER="0" BGCOLOR="#FAFAFA"></TD><TD BORDER="0" BGCOLOR="#FAFAFA"></TD><TD BORDER="1" COLOR="#E0E0E0" COLSPAN="5" PORT="C0R10" WIDTH="50"><FONT COLOR="crimson">references</FONT></TD><TD BORDER="1" COLOR="#E0E0E0" COLSPAN="5" PORT="C1R10" WIDTH="50"><FONT COLOR="crimson">@...@</FONT></TD><TD BORDER="0" BGCOLOR="#FAFAFA"></TD><TD BORDER="0" BGCOLOR="#FAFAFA"></TD><TD BORDER="0" BGCOLOR="#FAFAFA"></TD><TD BORDER="0" BGCOLOR="#FAFAFA"></TD></TR>'),
            (7, '<TR><TD BORDER="0" BGCOLOR="#FAFAFA"></TD><TD BORDER="1" COLOR="#E0E0E0" COLSPAN="5" PORT="C0R7" WIDTH="50">LoadingDock_1</TD><TD BORDER="1" COLOR="#E0E0E0" COLSPAN="5" PORT="C1R7" WIDTH="50">Xform</TD><TD BORDER="0" BGCOLOR="#FAFAFA"></TD><TD BORDER="0" BGCOLOR="#FAFAFA"></TD><TD BORDER="0" BGCOLOR="#FAFAFA"></TD><TD BORDER="0" BGCOLOR="#FAFAFA"></TD><TD BORDER="0" BGCOLOR="#FAFAFA"></TD></TR>'),
            (8, '<TR><TD BORDER="0" BGCOLOR="#FAFAFA"></TD><TD BORDER="0" BGCOLOR="#FAFAFA"></TD><TD BORDER="1" COLOR="#E0E0E0" COLSPAN="5" PORT="C0R8" WIDTH="50"><FONT COLOR="crimson">references</FONT></TD><TD BORDER="1" COLOR="#E0E0E0" COLSPAN="5" PORT="C1R8" WIDTH="50"><FONT COLOR="crimson">@...@</FONT></TD><TD BORDER="0" BGCOLOR="#FAFAFA"></TD><TD BORDER="0" BGCOLOR="#FAFAFA"></TD><TD BORDER="0" BGCOLOR="#FAFAFA"></TD><TD BORDER="0" BGCOLOR="#FAFAFA"></TD></TR>'),
            (5, '<TR><TD BORDER="0" BGCOLOR="#FAFAFA"></TD><TD BORDER="1" COLOR="#E0E0E0" COLSPAN="5" PORT="C0R5" WIDTH="50">Factory_0</TD><TD BORDER="1" COLOR="#E0E0E0" COLSPAN="5" PORT="C1R5" WIDTH="50"> </TD><TD BORDER="0" BGCOLOR="#FAFAFA"></TD><TD BORDER="0" BGCOLOR="#FAFAFA"></TD><TD BORDER="0" BGCOLOR="#FAFAFA"></TD><TD BORDER="0" BGCOLOR="#FAFAFA"></TD><TD BORDER="0" BGCOLOR="#FAFAFA"></TD></TR>'),
            (6, '<TR><TD BORDER="0" BGCOLOR="#FAFAFA"></TD><TD BORDER="0" BGCOLOR="#FAFAFA"></TD><TD BORDER="1" COLOR="#E0E0E0" COLSPAN="5" PORT="C0R6" WIDTH="50"><FONT COLOR="crimson">references</FONT></TD><TD BORDER="1" COLOR="#E0E0E0" COLSPAN="5" PORT="C1R6" WIDTH="50"><FONT COLOR="crimson">@...@</FONT></TD><TD BORDER="0" BGCOLOR="#FAFAFA"></TD><TD BORDER="0" BGCOLOR="#FAFAFA"></TD><TD BORDER="0" BGCOLOR="#FAFAFA"></TD><TD BORDER="0" BGCOLOR="#FAFAFA"></TD></TR>'),
            (4, '<TR><TD BORDER="0" BGCOLOR="#FAFAFA"></TD><TD BORDER="0" BGCOLOR="#FAFAFA"></TD><TD BORDER="1" COLOR="#E0E0E0" COLSPAN="5" PORT="C0R4" WIDTH="50"><i>prototypes</i></TD><TD BORDER="1" COLOR="#E0E0E0" COLSPAN="5" PORT="C1R4" WIDTH="50"><i> </i></TD><TD BORDER="0" BGCOLOR="#FAFAFA"></TD><TD BORDER="0" BGCOLOR="#FAFAFA"></TD><TD BORDER="0" BGCOLOR="#FAFAFA"></TD><TD BORDER="0" BGCOLOR="#FAFAFA"></TD></TR>'),
            (3, '<TR><TD BORDER="0" BGCOLOR="#FAFAFA"></TD><TD BORDER="0" BGCOLOR="#FAFAFA"></TD><TD BORDER="0" BGCOLOR="#FAFAFA"></TD><TD BORDER="1" COLOR="#E0E0E0" COLSPAN="5" PORT="C0R3" WIDTH="50"><i>Barrel</i></TD><TD BORDER="1" COLOR="#E0E0E0" COLSPAN="5" PORT="C1R3" WIDTH="50"><i> </i></TD><TD BORDER="0" BGCOLOR="#FAFAFA"></TD><TD BORDER="0" BGCOLOR="#FAFAFA"></TD><TD BORDER="0" BGCOLOR="#FAFAFA"></TD></TR>'),
            (2, '<TR><TD BORDER="0" BGCOLOR="#FAFAFA"></TD><TD BORDER="0" BGCOLOR="#FAFAFA"></TD><TD BORDER="0" BGCOLOR="#FAFAFA"></TD><TD BORDER="0" BGCOLOR="#FAFAFA"></TD><TD BORDER="1" COLOR="#E0E0E0" COLSPAN="5" PORT="C0R2" WIDTH="50"><i>Geometry</i></TD><TD BORDER="1" COLOR="#E0E0E0" COLSPAN="5" PORT="C1R2" WIDTH="50"><i> </i></TD><TD BORDER="0" BGCOLOR="#FAFAFA"></TD><TD BORDER="0" BGCOLOR="#FAFAFA"></TD></TR>'),
            (1, '<TR><TD BORDER="0" BGCOLOR="#FAFAFA"></TD><TD BORDER="0" BGCOLOR="#FAFAFA"></TD><TD BORDER="0" BGCOLOR="#FAFAFA"></TD><TD BORDER="0" BGCOLOR="#FAFAFA"></TD><TD BORDER="0" BGCOLOR="#FAFAFA"></TD><TD BORDER="1" COLOR="#E0E0E0" COLSPAN="5" PORT="C0R1" WIDTH="50"><i>barrel</i></TD><TD BORDER="1" COLOR="#E0E0E0" COLSPAN="5" PORT="C1R1" WIDTH="50"><i> </i></TD><TD BORDER="0" BGCOLOR="#FAFAFA"></TD></TR>'),
        ]
        self.assertEqual(list(_graph._to_table(graph.nodes[root_node]._data['items'])), expected_table_rows)
        nodes_added = graph._expand_dependencies({root_node}, recursive=False)
        new_nodes_to_view = {root_node}.union(nodes_added)
        widget = _diagrams._AssetStructureGraphView()
        widget._graph = graph
        widget.view(new_nodes_to_view)

        nodes_added = graph._expand_dependencies({root_node}, recursive=True)
        new_nodes_to_view = new_nodes_to_view.union(nodes_added)
        widget.view(new_nodes_to_view)

        def _use_test_dot(subgraph, fp):
            source_path = _diagrams_nv_scenario.parent / "nv_scenario.dot"
            fp.write(source_path.read_text(encoding="utf-8"))

        def _use_test_svg(self, filepath):
            return self._on_dot_result(str(_diagrams_nv_scenario.parent / "nv_scenario.svg"))

        # def _test_positions(graph, prog):
        #     return {
        #         1: (218.75, 90.1),
        #         2: (322.75, 90.1),
        #         3: (76.125, 61.1),
        #         'parent': (76.125, 190.1),
        #         'child1': (218.75, 217.1),
        #         'child2': (218.75, 163.1),
        #         'ancestor': (76.125, 316.1),
        #         'successor': (218.75, 282.1),
        #     }
        return
        widget = _graph._GraphSVGViewer()
        widget._graph = graph
        error, fp = widget._subgraph_dot_path(tuple(new_nodes_to_view))
        self.assertEqual(error, "")
        print(f"Reading {fp}")
        actual_text = Path(fp).read_text().strip()
        expected_text = (_diagrams_nv_scenario.parent / "nv_scenario.dot").read_text().strip()
        self.maxDiff = None
        self.assertEqual(actual_text, expected_text)
        # breakpoint()
        # with (
        #     mock.patch(f"grill.views._graph.nx.nx_pydot.write_dot", new=_use_test_dot),
        #     mock.patch(f"grill.views._graph.nx.nx_agraph.write_dot", new=_use_test_dot),
        #     # mock.patch(f"grill.views._graph._DotViewer.setDotPath", new=_use_test_svg),
        #     # mock.patch(f"grill.views._graph.drawing.nx_pydot.graphviz_layout", new=_test_positions),
        # ):

    def test_asset_structure_item_lod_range(self):
        """Items are shown from their lod up to their max_lod."""
        graph = _diagrams._AssetStructureGraph()
        node = graph._add_node_from_layer(Sdf.Layer.FindOrOpen(str(_diagrams_nv_scenario)))
        items = graph.nodes[node]._data['items']
        LOD = _graph._LOD
        new_items = {100: _graph._TableItem(LOD.MID, 1, "mid only", "", {}, max_lod=LOD.MID),
                     101: _graph._TableItem(LOD.LOW, 1, "up to mid", "", {}, max_lod=LOD.MID),
                     102: _graph._TableItem(LOD.HIGH, 1, "high", "", {})}
        items.maps.append(new_items)
        graph._prepare_for_display(node)
        ports = graph.nodes[node]._data['ports']
        self.assertEqual({lod: sorted(set(ports[lod]) & set(new_items)) for lod in ports}, {
            LOD.LOW: [101], LOD.MID: [100, 101], LOD.HIGH: [102],
        })
        self.assertEqual(len(ports[LOD.HIGH]), len(items) - 2)  # every other item is shown at high

    def test_asset_structure_lod_for_every_item(self):
        """Every row asks _lod_for_item for its level of detail, None never shows it."""
        barrel = Sdf.Layer.FindOrOpen(str(_diagrams_nv_scenario.parent / "barrel.usda"))

        class Graph(_diagrams._AssetStructureGraph):
            def _lod_for_item(self, obj, info, anchor):
                if info in {"kind", "defaultPrim"} or getattr(obj, "name", "") == "Geometry":
                    return None
                return super()._lod_for_item(obj, info, anchor)

        def rows(graph):
            node = graph._add_node_from_layer(barrel)
            graph._prepare_for_display(node)
            items = graph.nodes[node]._data['items']
            return {lod: [items[port].key for port in ports] for lod, ports in graph.nodes[node]._data['ports'].items()}, len(items)

        default_rows, default_count = rows(_diagrams._AssetStructureGraph())
        self.assertEqual(sorted(default_rows[_graph._LOD.HIGH]), ["Barrel", "Geometry", "barrel", "barrel.usda", "defaultPrim", "kind"])
        custom_rows, custom_count = rows(Graph())
        self.assertEqual(custom_count, default_count)  # the items are there, just never shown
        for lod in _graph._LOD.LOW, _graph._LOD.MID, _graph._LOD.HIGH:
            self.assertEqual(custom_rows[lod], [key for key in default_rows[lod] if key not in {"kind", "defaultPrim", "Geometry"}])

    def test_asset_structure_nvidia_mid_shows_prims_with_arcs(self):
        """NVidia mid detail shows prims with references or payloads and their ancestors, high detail shows all."""
        layer = Sdf.Layer.FindOrOpen(str(_diagrams_parking_lot.parent / "Car_geom.usda"))
        graph = _diagrams._AssetStructureGraphNVidia()
        node = graph._add_node_from_layer(layer)
        graph._prepare_for_display(node)
        items = graph.nodes[node]._data['items']
        rows = {lod: [items[port].key for port in ports] for lod, ports in graph.nodes[node]._data['ports'].items()}
        self.assertEqual(rows[_graph._LOD.MID], ["Car_geom.usda", "Car", "Wheel", "references"])
        self.assertEqual(sorted(rows[_graph._LOD.HIGH]), ["Body", "Car", "Car_geom.usda", "Wheel", "defaultPrim", "references"])

    def test_asset_structure_merge_repeated_prims(self):
        """Sibling prims that look the same (type, kind, arcs and children, not names) merge into one row: Name ×N."""
        with tempfile.TemporaryDirectory() as tmpdir:
            for name in "Asset", "Other":
                (Path(tmpdir) / f"{name}.usda").write_text(f'#usda 1.0\n(defaultPrim = "{name}")\ndef Xform "{name}" {{}}\n')
            layer = Sdf.Layer.CreateNew(str(Path(tmpdir) / "Set.usda"))
            layer.ImportFromString("""#usda 1.0
(defaultPrim = "Set")
def Xform "Set" {
    def "A_1" (references = @./Asset.usda@) {}
    def "A_2" (references = @./Asset.usda@) {}
    def "A_3" (references = @./Asset.usda@) {}
    def "B_1" (references = @./Other.usda@) {}
    def Xform "Wheel_1" {
        def Mesh "Hub" {}
        def Mesh "Tyre" {}
        def Mesh "Bolt" {}
    }
    def Xform "Wheel_2" {
        def Mesh "Hub" {}
        def Mesh "Tyre" {}
    }
    def Xform "Frame" {
        def Mesh "Bar" {}
        def "Seat" (references = @./Other.usda@) {}
    }
}
""")

            def rows(graph_cls, lod):
                graph = graph_cls()
                node = graph._add_node_from_layer(layer)
                graph._prepare_for_display(node)
                items = graph.nodes[node]._data['items']
                return graph, node, sorted(items[port].key for port in graph.nodes[node]._data['ports'][lod])

            graph, node, high_rows = rows(_diagrams._AssetStructureGraph, _graph._LOD.HIGH)
            self.assertEqual(high_rows, sorted([
                "Set.usda", "defaultPrim", "Set",
                "A_1 ×3", "references",  # same arc target
                "B_1", "references",  # different arc target
                "Wheel_1 ×2", "Hub ×3",  # children counted per shown parent
                "Frame", "Bar", "Seat", "references",  # different children
            ]))
            ports = graph.nodes[node]._data['visited_layer_spec_path_ports'][layer]
            self.assertEqual(ports[Sdf.Path("/Set/A_3")], ports[Sdf.Path("/Set/A_1")])
            self.assertEqual(ports[Sdf.Path("/Set/Wheel_2/Tyre")], ports[Sdf.Path("/Set/Wheel_1/Hub")])
            dependencies = graph.nodes[node]._data['dependencies'][_diagrams._DependencyStatus.UNRESOLVED]
            self.assertEqual(sum(len(each) for by_layer in dependencies.values() for each in by_layer.values()), 5)  # all arcs kept

            graph._expand_dependencies([node])
            self.assertEqual(_diagram_edges(graph), [  # one edge per shown row and target
                ("Set.usda", "A_1 ×3", "references", "Asset.usda", "defaultPrim", "Asset"),
                ("Set.usda", "B_1", "references", "Other.usda", "defaultPrim", "Other"),
                ("Set.usda", "Seat", "references", "Other.usda", "defaultPrim", "Other"),
            ])

            _, _, mid_rows = rows(_diagrams._AssetStructureGraphNVidia, _graph._LOD.MID)
            self.assertEqual(mid_rows, sorted([
                "Set.usda", "Set", "A_1 ×3", "references", "B_1", "references", "Frame", "Seat", "references",
            ]))

    def test_asset_structure_mid_source_port(self):
        """Edges start from the row of their layer at mid detail, unless _mid_source_port says otherwise."""
        layer = Sdf.Layer.FindOrOpen(str(_diagrams_nv_scenario))

        def mid_source_ports(graph):
            graph._expand_dependencies([graph._add_node_from_layer(layer)])
            return {graph.edges[edge]._source_plug_attrs._lods[_graph._LOD.MID]['source_port_key'] for edge in graph.edges}

        self.assertEqual(mid_source_ports(_diagrams._AssetStructureGraph()), {0})  # scenario.usda row

        class Graph(_diagrams._AssetStructureGraph):
            def _mid_source_port(self, node_id, anchor_layer, dependency_type):
                return 42

        self.assertEqual(mid_source_ports(Graph()), {42})

    def test_table_title_line_and_hidden_empty_values(self):
        """Titles draw a bottom line when asked, except on the last row; empty values can show no box."""
        T, LOD, title = _graph._TableItem, _graph._LOD, _graph._TOTAL_SPAN
        plain = {"bgcolor": "white"}
        styled = {**plain, "__border_bottom__": "#333333", "__hide_empty_value__": True}
        for attrs in plain, styled:
            items = {0: T(LOD.HIGH, 1, "Prim", "", attrs), 1: T(LOD.HIGH, 1, "a.usda", title, attrs), 2: T(LOD.HIGH, 1, "b.usda", title, attrs)}
            rows = dict(_graph._to_table(items))
            self.assertEqual('SIDES="B"' in rows[1], attrs is styled)
            self.assertNotIn('SIDES="B"', rows[2])  # nothing below the last row
            self.assertEqual('BORDER="0" COLOR="#E0E0E0" COLSPAN="1" PORT="C1R0" WIDTH="50">' in rows[0], attrs is styled)
            self.assertEqual('<td BORDER="0" PORT="C1R1"></td>' in rows[1], attrs is styled)  # no background either
        label = _graph._adjust_graphviz_html_table_label(f'<<table BORDER="4">{rows[1]}</table>>')
        self.assertIn('style="border-bottom: 1px solid #333333"', label)  # Qt ignores SIDES
        self.assertNotIn("SIDES", label)

    def test_asset_structure_arc_port(self):
        """Arcs start from their own row at high detail, unless _arc_port says otherwise."""
        layer = Sdf.Layer.FindOrOpen(str(_diagrams_parking_lot))

        def edges(graph):
            graph._expand_dependencies([graph._add_node_from_layer(layer)])
            return _openusd_edges(graph)

        class Graph(_diagrams._AssetStructureGraph):
            def _arc_port(self, spec, info_key, arc_port, spec_port):
                return spec_port

        self.assertEqual({row for _, row, *_ in edges(_diagrams._AssetStructureGraph())}, {"references", "subLayers"})
        self.assertEqual({row for _, row, *_ in edges(Graph())}, {"ParkingLot.usda", "Car_1", "Car_2", "Van_1", "Ground"})

    def test_asset_structure_styles(self):
        """Styles register by name, the browser offers them and keeps showing the same layers when switching."""
        self.assertEqual(list(_diagrams._AssetStructureGraph._styles), ["OpenUSD", "NAS", "NVidia"])
        layer = Sdf.Layer.FindOrOpen(str(_diagrams_parking_lot))
        context = Ar.GetResolver().CreateDefaultContextForAsset(str(_diagrams_parking_lot))

        def viewed_layers(browser):
            graph = browser._graph
            return {each.GetDisplayName() for node in browser._view._viewing for each in graph.nodes[node]._data['items']._maps_by_layer}

        browser = _diagrams._AssetStructureBrowser(layer, context)
        self.assertIsInstance(browser._graph, _diagrams._AssetStructureGraphOpenUSD)  # first registered
        self.assertEqual([browser._styles.itemText(i) for i in range(browser._styles.count())], ["OpenUSD", "NAS", "NVidia"])
        browser._styles.setCurrentText("NAS")
        self.assertIsInstance(browser._graph, _diagrams._AssetStructureGraphNAS)
        self.assertEqual(viewed_layers(browser), {"ParkingLot.usda"})  # nothing expanded, nothing more to show

        browser = _diagrams._AssetStructureBrowser(layer, context, recursive=True, style="NVidia")
        self.assertEqual(browser._styles.currentText(), "NVidia")
        with self.assertRaises(KeyError):
            _diagrams._AssetStructureBrowser(layer, context, style="Unknown")
        everything = viewed_layers(browser)
        self.assertEqual(len(everything), 8)
        for style in "OpenUSD", "NAS", "NVidia":
            with self.subTest(style=style):
                browser._styles.setCurrentText(style)
                self.assertIs(type(browser._graph), _diagrams._AssetStructureGraph._styles[style])
                self.assertEqual(viewed_layers(browser), everything)
                # each style groups layers its own way, as if opened with everything expanded
                opened = _diagrams._AssetStructureBrowser(layer, context, recursive=True, style=style)
                self.assertEqual(len(browser._view._viewing), len(opened._view._viewing))

    def test_asset_structure_openusd_parking_lot(self):
        """Layers are grouped by the model hierarchy: assets bring in their own node, everything else is merged."""
        layer = Sdf.Layer.FindOrOpen(str(_diagrams_parking_lot))
        browser = _diagrams._AssetStructureBrowser(layer, Ar.GetResolver().CreateDefaultContextForAsset(str(_diagrams_parking_lot)), style="OpenUSD")
        graph = browser._graph
        root = graph._node_by_root_layer[layer]
        graph._expand_dependencies([root], recursive=False)
        self.assertEqual(_diagram_layers_by_node(graph), {
            # sublayers and layers whose target prim has no kind are merged into the node that brought them in
            "ParkingLot.usda": ["Ground.usda", "ParkingLot.usda", "ParkingLot_lights.usda"],
            "Car.usda": ["Car.usda"],  # component
            "Van.usda": ["Van.usda"],  # component kind authored on a sublayer of the referenced layer
        })
        graph._expand_dependencies([root], recursive=True)
        self.assertEqual(_diagram_layers_by_node(graph), {
            "ParkingLot.usda": ["Ground.usda", "ParkingLot.usda", "ParkingLot_lights.usda"],
            "Car.usda": ["Car.usda", "Car_geom.usda", "Wheel.usda"],  # payload with no kind, subcomponent reference
            "Van.usda": ["Van.usda", "Van_model.usda"],
        })
        self.assertEqual(_openusd_edges(graph), [
            # arcs start from the row of the prim authoring them, or from the <...> hiding it
            ("Car.usda", "<...>", "Car.usda", "Wheel.usda"),  # Body (no kind) references Wheel
            ("Car.usda", "Car", "Car.usda", "Car_geom.usda"),  # payload
            ("ParkingLot.usda", "<...>", "ParkingLot.usda", "Ground.usda"),  # Ground has no kind
            ("ParkingLot.usda", "Car_1", "Car.usda", "Car"),  # default prim
            ("ParkingLot.usda", "Car_2", "Car.usda", "Car"),  # explicit prim path
            ("ParkingLot.usda", "ParkingLot.usda", "ParkingLot.usda", "ParkingLot_lights.usda"),  # sublayers start from their layer
            ("ParkingLot.usda", "Van_1", "Van.usda", "Van"),
            ("Van.usda", "Van.usda", "Van.usda", "Van_model.usda"),
        ])  # Car_3 internal reference has no layer dependency
        view = browser.findChild(_diagrams._AssetStructureGraphView)
        view.view(graph.nodes)
        self.assertEqual(len(view._nodes_map), 3)

    def test_asset_structure_openusd_levels_of_detail(self):
        """Low: the asset. Mid: plus its arcs to other files by type. High: the model hierarchy of its layers."""
        layer = Sdf.Layer.FindOrOpen(str(_diagrams_parking_lot))
        graph = _diagrams._AssetStructureGraphOpenUSD()
        graph._expand_dependencies([graph._add_node_from_layer(layer)], recursive=True)
        nodes = {root.GetDisplayName(): node for root, node in graph._node_by_root_layer.items()}

        def rows(root_name, lod):
            items, ports = graph.nodes[nodes[root_name]]._data['items'], graph.nodes[nodes[root_name]]._data['ports'][lod]
            return [(items[port].key, items[port].value) if lod == _graph._LOD.MID else items[port].key
                    for port in sorted(ports, key=ports.get)]

        for root_name in nodes:
            self.assertEqual(rows(root_name, _graph._LOD.LOW), [root_name])

        mid = _graph._LOD.MID
        title = _graph._TOTAL_SPAN  # value of layer rows
        # arcs of every layer in the asset, internal references (Car_3) have no file
        self.assertEqual(rows("ParkingLot.usda", mid), [("ParkingLot.usda", title), ("subLayers", "1"), ("references", "4")])
        self.assertEqual(rows("Car.usda", mid), [("Car.usda", title), ("references", "1"), ("payload", "1")])  # Wheel, Car_geom
        self.assertEqual(rows("Van.usda", mid), [("Van.usda", title), ("subLayers", "1")])

        high = _graph._LOD.HIGH
        # each layer's name is shown below its rows, the asset's own layer first; arcs have no rows of their own
        self.assertEqual(rows("ParkingLot.usda", high), [
            "ParkingLot",  # assembly
            "Van_1", "Car_2", "Car_1",  # no kind, but they reference models
            "<...>",  # last of its level: Ground (no kind) and Car_3 (internal reference to a prim without kind)
            "ParkingLot.usda",
            "<...>", "ParkingLot_lights.usda",
            "<...>", "Ground.usda",
        ])
        self.assertEqual(rows("Car.usda", high), [
            "Car", "Car.usda",  # component
            "<...>", "Car_geom.usda",
            "<...>", "Wheel.usda",  # subcomponent
        ])
        self.assertEqual(rows("Van.usda", high), [
            "Van", "Van.usda",  # component kind authored on its sublayer
            "Van", "<...>", "Van_model.usda",
        ])

    def test_asset_structure_openusd_scenario(self):
        layer = Sdf.Layer.FindOrOpen(str(_diagrams_nv_scenario))
        graph = _diagrams._AssetStructureGraphOpenUSD()
        node = graph._add_node_from_layer(layer)
        graph._expand_dependencies([node], recursive=True)
        items, ports = graph.nodes[node]._data['items'], graph.nodes[node]._data['ports'][_graph._LOD.HIGH]
        self.assertEqual([(items[port].depth, items[port].key) for port in sorted(ports, key=ports.get)][:5], [
            (1, "Factory_1"), (1, "Factory_0"),
            (2, "<...>"),  # Factory_0's prototypes overrides, last under it
            (1, "<...>"),  # LoadingDock_1 (no kind), last of the layer's prims
            (0, "scenario.usda"),
        ])
        self.assertEqual(_diagram_layers_by_node(graph), {
            "scenario.usda": ["loading_dock.usda", "scenario.usda"],  # LoadingDock has no kind
            "factory.usda": ["factory.usda"],  # assembly
            "barrel.usda": ["barrel.usda"],  # component
        })
        self.assertEqual(_openusd_edges(graph), [
            ("factory.usda", "Barrel_0 ×2", "barrel.usda", "Barrel"),  # same look, merged
            ("scenario.usda", "<...>", "scenario.usda", "LoadingDock"),  # LoadingDock_1 has no kind
            ("scenario.usda", "Barrel_0 ×2", "barrel.usda", "Barrel"),
            ("scenario.usda", "Factory_0", "factory.usda", "Factory"),
            ("scenario.usda", "Factory_1", "factory.usda", "Factory"),
        ])

    def test_asset_structure_openusd_is_model(self):
        layer = Sdf.Layer.CreateAnonymous()
        for name, kind, asset_info in (
                ("component", "component", {}),
                ("group", "group", {}),
                ("subcomponent", "subcomponent", {}),
                ("unregistered", "lights", {}),
                ("named", "", {"name": "asset"}),
                ("identified", "subcomponent", {"identifier": Sdf.AssetPath("asset.usda")}),
                ("versioned", "", {"version": "1"}),
                ("plain", "", {}),
        ):
            spec = Sdf.CreatePrimInLayer(layer, f"/{name}")
            spec.specifier = Sdf.SpecifierDef
            if kind:
                spec.kind = kind
            for key, value in asset_info.items():
                spec.SetInfo("assetInfo", {**spec.assetInfo, key: value})
        graph = _diagrams._AssetStructureGraphOpenUSD()
        is_model = {spec.name: graph._is_model(layer, spec.path) for spec in layer.rootPrims}
        self.assertEqual(is_model, {
            "component": True, "group": True, "subcomponent": False, "unregistered": False,
            "named": True, "identified": True, "versioned": False, "plain": False,
        })
        self.assertFalse(graph._is_model(layer, Sdf.Path.emptyPath))  # no prim path and no default prim
        layer.defaultPrim = "group"
        self.assertTrue(graph._is_model(layer, Sdf.Path.emptyPath))

    def test_asset_structure_openusd_kind_from_arcs(self):
        """A prim with no authored kind is a model when its reference or payload brings in a model."""
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            (root / "geom.usda").write_text(
                '#usda 1.0\n(defaultPrim = "Asset")\ndef Xform "Asset" (kind = "component") {}\n'
            )
            (root / "Asset.usda").write_text(
                '#usda 1.0\n(defaultPrim = "Asset")\ndef Xform "Asset" (\n    payload = @./geom.usda@\n) {}\n'
            )
            (root / "Wrapper.usda").write_text(
                '#usda 1.0\n(defaultPrim = "Wrapper")\ndef Xform "Wrapper" (\n    references = @./Asset.usda@\n) {}\n'
            )
            (root / "Shot.usda").write_text(
                '#usda 1.0\ndef "Shot" {\n    def "A" (\n        references = @./Wrapper.usda@\n    ) {}\n}\n'
            )
            shot = Sdf.Layer.FindOrOpen(str(root / "Shot.usda"))
            graph = _diagrams._AssetStructureGraphOpenUSD()
            graph._expand_dependencies([graph._add_node_from_layer(shot)], recursive=True)
            self.assertTrue(graph._is_model(Sdf.Layer.FindOrOpen(str(root / "Asset.usda")), Sdf.Path.emptyPath))
            self.assertTrue(graph._is_model(Sdf.Layer.FindOrOpen(str(root / "Wrapper.usda")), Sdf.Path.emptyPath))
            self.assertEqual(_diagram_layers_by_node(graph), {
                "Shot.usda": ["Shot.usda"],
                "Wrapper.usda": ["Wrapper.usda"],
                "Asset.usda": ["Asset.usda"],
                "geom.usda": ["geom.usda"],
            })

    def test_asset_structure_merge_repeated_prims(self):
        """OpenUSD merges sibling prims that match, including equivalent default-prim references: Name ×N."""
        with tempfile.TemporaryDirectory() as tmpdir:
            for name in "Asset", "Other":
                (Path(tmpdir) / f"{name}.usda").write_text(
                    f'#usda 1.0\n(defaultPrim = "{name}")\ndef Xform "{name}" (kind = "component") {{}}\n'
                )
            layer = Sdf.Layer.CreateNew(str(Path(tmpdir) / "Set.usda"))
            layer.ImportFromString("""#usda 1.0
(defaultPrim = "Set")
def Xform "Set" {
    def "A_1" (
        references = @./Asset.usda@
    ) {}
    def "A_2" (
        references = @./Asset.usda@</Asset>
    ) {}
    def "A_3" (
        references = @./Asset.usda@
    ) {}
    def "B_1" (
        references = @./Other.usda@
    ) {}
    def "Offset" (
        references = @./Asset.usda@ (offset = 1)
    ) {}
    def "Instanced" (
        instanceable = true
        references = @./Asset.usda@
    ) {}
    over "Over" (
        references = @./Asset.usda@
    ) {}
    def Xform "Wheel_1" (
        kind = "component"
    ) {
        def Mesh "Hub" {}
        def Mesh "Tyre" {}
        def Mesh "Bolt" {}
    }
    def Xform "Wheel_2" (
        kind = "component"
    ) {
        def Mesh "Hub" {}
        def Mesh "Tyre" {}
    }
    def Xform "Wheel_3" (
        kind = "component"
    ) {
        def Mesh "Hub" {}
        def Mesh "Tyre" {}
        def Mesh "Bolt" {}
    }
    def Xform "Frame" {
        def Mesh "Bar" {}
        def "Seat" (
            references = @./Other.usda@
        ) {}
    }
}
""")

            def rows(graph_cls, lod):
                graph = graph_cls()
                node = graph._add_node_from_layer(layer)
                graph._prepare_for_display(node)
                items = graph.nodes[node]._data['items']
                return graph, node, sorted(items[port].key for port in graph.nodes[node]._data['ports'][lod])

            graph, node, high_rows = rows(_diagrams._AssetStructureGraphOpenUSD, _graph._LOD.HIGH)
            self.assertEqual(high_rows, sorted([
                "Set",
                "A_1 ×3",  # empty prim path and defaultPrim path are the same target
                "Instanced", "Offset", "B_1", "Over",  # instanceable, offset, target and specifier stay distinct
                "Wheel_1 ×2", "<...>",  # matching wheels; collapsed meshes count both wheels
                "Wheel_2", "<...>",
                "Frame", "Seat", "<...>",  # Bar and Seat differ, so Frame is not merged with the wheels
                "Set.usda",
            ]))
            items = graph.nodes[node]._data['items']
            self.assertIn("Hub ×6", [item.key for item in items.values()])
            self.assertIn("Hub ×2", [item.key for item in items.values()])
            ports = graph.nodes[node]._data['visited_layer_spec_path_ports'][layer]
            self.assertEqual(ports[Sdf.Path("/Set/A_2")], ports[Sdf.Path("/Set/A_1")])
            self.assertEqual(ports[Sdf.Path("/Set/Wheel_3/Bolt")], ports[Sdf.Path("/Set/Wheel_1/Hub")])
            self.assertNotEqual(ports[Sdf.Path("/Set/Wheel_2")], ports[Sdf.Path("/Set/Wheel_1")])
            dependencies = graph.nodes[node]._data['dependencies'][_diagrams._DependencyStatus.UNRESOLVED]
            self.assertEqual(sum(len(each) for by_layer in dependencies.values() for each in by_layer.values()), 7)

            graph._expand_dependencies([node])
            self.assertEqual(_openusd_edges(graph), [
                ("Set.usda", "A_1 ×3", "Asset.usda", "Asset"),
                ("Set.usda", "B_1", "Other.usda", "Other"),
                ("Set.usda", "Instanced", "Asset.usda", "Asset"),
                ("Set.usda", "Offset", "Asset.usda", "Asset"),
                ("Set.usda", "Over", "Asset.usda", "Asset"),
                ("Set.usda", "<...>", "Other.usda", "Other"),  # Seat is outside the model hierarchy
            ])

            _, _, base_rows = rows(_diagrams._AssetStructureGraph, _graph._LOD.HIGH)
            self.assertIn("A_1", base_rows)
            self.assertIn("A_2", base_rows)
            self.assertNotIn("A_1 ×3", base_rows)

            _, _, mid_rows = rows(_diagrams._AssetStructureGraphNVidia, _graph._LOD.MID)
            self.assertEqual(mid_rows, sorted([
                "Set.usda", "Set", "A_1", "references", "A_2", "references", "A_3", "references",
                "B_1", "references", "Offset", "references", "Instanced", "references", "Over", "references",
                "Frame", "Seat", "references",
            ]))

    def test_asset_structure_switch_style_keeps_lod(self):
        """Switching style keeps the detail level of the layers already in view."""
        layer = Sdf.Layer.FindOrOpen(str(_diagrams_parking_lot))
        context = Ar.GetResolver().CreateDefaultContextForAsset(str(_diagrams_parking_lot))
        browser = _diagrams._AssetStructureBrowser(layer, context, style="NAS")
        view = browser._view
        view._nodes_map[0].setSelected(True)
        view._expand_dependencies(False)
        view.setLOD(list(view._viewing), _graph._LOD.LOW)
        browser._styles.setCurrentText("OpenUSD")
        self.assertEqual({browser._graph.nodes[node].lod for node in browser._view._viewing}, {_graph._LOD.LOW})

    def test_asset_structure_nas_conversion(self):
        from grill.views._graph import _TableItem, _LOD, _TOTAL_SPAN
        from collections import ChainMap
        expected_items = {
            0: _TableItem(
                lod=_LOD.MID,
                depth=6,
                key='barrel',
                value=' - ',
                display_attributes={
                    'bgcolor': '#76B900',
                    'fontcolor': '#FFFFFF'
                }),
            1: _TableItem(
                lod=_LOD.MID,
                depth=5,
                key='Geometry',
                value=' - ',
                display_attributes={
                    'bgcolor': '#76B900',
                    'fontcolor': '#FFFFFF'
                }),
            2: _TableItem(
                lod=_LOD.MID,
                depth=4,
                key='Barrel',
                value=' - ',
                display_attributes={
                    'bgcolor': '#76B900',
                    'fontcolor': '#FFFFFF'
                }),
        }



    def test_plug_position_with_rows_of_different_heights(self):
        """Plugs are placed at the center of their table row, also when rows above have different heights."""
        tall_value = "<br/>".join(map(str, range(15)))
        rows = [("title", "title"), ("tall", tall_value), ("target", "target")]
        label = '<<table border="1" cellspacing="2" style="ROUNDED">'
        label += "".join(f'<tr><td port="{port}">{text}</td></tr>' for port, text in rows)
        label += '</table>>'
        graph = _graph.nx.MultiDiGraph()
        graph.add_node("source", label="source")
        graph.add_node("table", shape="none", label=label, ports=[port for port, __ in rows])
        graph.add_edge("source", "table", headport="target")

        viewer = _graph.GraphView()
        viewer._graph = graph
        viewer.view(graph.nodes)
        edge = next(item for item in viewer.scene().items() if isinstance(item, _graph._Edge))
        node = viewer._nodes_map["table"]
        plug_y = (edge._line.p2() - node.pos()).y()
        height = node.boundingRect().height()
        # A single text line is much shorter than the tall row, so the target row center is close to the bottom.
        # Splitting the node height evenly between the 3 rows would place it at 5/6 of the height instead.
        self.assertGreater(plug_y / height, 0.9)
        self.assertLess(plug_y, height)

    def test_zoom(self):
        """Zoom is triggered by ctrl + mouse wheel"""
        view = _graph._GraphicsViewport()

        initial_scale = view.transform().m11()

        position = QtCore.QPoint(10, 10)
        pixelDelta = QtCore.QPoint(0, 0)
        angleDelta_zoomIn = QtCore.QPoint(0, 120)
        buttons = QtCore.Qt.NoButton
        modifiers = QtCore.Qt.ControlModifier
        phase = QtCore.Qt.NoScrollPhase
        inverted = False

        # ZOOM IN
        event = QtGui.QWheelEvent(position, position, pixelDelta, angleDelta_zoomIn, buttons, modifiers, phase, inverted)
        view.wheelEvent(event)

        zoomed_in_scale = view.transform().m11()

        # Assert that the scale has changed according to the zoom logic
        self.assertGreater(zoomed_in_scale, initial_scale)

        angleDelta_zoomOut = QtCore.QPoint(-120, 0)

        # ZOOM OUT
        event = QtGui.QWheelEvent(position, position, pixelDelta, angleDelta_zoomOut, buttons, modifiers, phase, inverted)
        view.wheelEvent(event)
        self.assertGreater(zoomed_in_scale, view.transform().m11())

    def test_horizontal_scroll(self):
        """Horizontal scrolling with alt + mouse wheel"""
        view = _graph._GraphicsViewport()
        scroll_bar = view.horizontalScrollBar()
        initial_value = scroll_bar.value()
        scroll_bar.setMaximum(200)
        position = QtCore.QPoint(10, 10)
        pixelDelta = QtCore.QPoint(0, 0)
        angleDelta= QtCore.QPoint(-120, 0)
        buttons = QtCore.Qt.NoButton
        modifiers = QtCore.Qt.AltModifier
        phase = QtCore.Qt.NoScrollPhase
        inverted = False
        event = QtGui.QWheelEvent(position, position, pixelDelta, angleDelta, buttons, modifiers, phase, inverted)
        view.wheelEvent(event)
        final_value = scroll_bar.value()
        # Assert that the horizontal scroll has changed according to your pan logic
        self.assertGreater(final_value, initial_value)

    def test_vertical_scroll(self):
        """Vertical scroll with only mouse wheel"""
        view = _graph._GraphicsViewport()
        scroll_bar = view.verticalScrollBar()
        initial_value = scroll_bar.value()
        scroll_bar.setMaximum(200)
        position = QtCore.QPoint(10, 10)
        pixelDelta = QtCore.QPoint(0, 0)
        angleDelta = QtCore.QPoint(0, -120)
        buttons = QtCore.Qt.NoButton
        modifiers = QtCore.Qt.NoModifier
        phase = QtCore.Qt.NoScrollPhase
        inverted = False
        event = QtGui.QWheelEvent(position, position, pixelDelta, angleDelta, buttons, modifiers, phase, inverted)
        view.wheelEvent(event)
        final_value = scroll_bar.value()
        # Assert that the horizontal scroll has changed according to your pan logic
        self.assertGreater(final_value, initial_value)

    def test_pan(self):
        """Horizontal and vertical pan with mouse middle button"""
        view = _graph._GraphicsViewport()
        vertical_scroll_bar = view.verticalScrollBar()
        vertical_scroll_bar.setMaximum(200)
        horizontal_scroll_bar = view.horizontalScrollBar()
        horizontal_scroll_bar.setMaximum(200)
        start_position = QtCore.QPoint(50, 50)
        end_position = QtCore.QPoint(-5, -5)

        # 1. Mouse press
        middle_button_event = QtGui.QMouseEvent(
            QtCore.QEvent.MouseButtonPress,
            start_position,
            start_position,
            QtCore.Qt.MiddleButton,
            QtCore.Qt.MiddleButton,
            QtCore.Qt.NoModifier,
        )
        vertical_value = vertical_scroll_bar.value()
        horizontal_value = horizontal_scroll_bar.value()
        view.mousePressEvent(middle_button_event)
        self.assertEqual(self._app.overrideCursor().shape(), QtGui.Qt.ClosedHandCursor)
        self.assertTrue(view._dragging)

        # 2. Mouse move
        view._last_pan_pos = _graph._EVENT_POSITION_FUNC(middle_button_event) + QtCore.QPoint(10,10)
        move_event = QtGui.QMouseEvent(
            QtCore.QEvent.MouseButtonPress,
            end_position,
            end_position,
            QtCore.Qt.MiddleButton,
            QtCore.Qt.MiddleButton,
            QtCore.Qt.NoModifier,
        )
        view.mouseMoveEvent(move_event)
        last_vertical_scroll_bar = vertical_scroll_bar.value()
        last_horizontal_scroll_bar = horizontal_scroll_bar.value()
        self.assertGreater(last_vertical_scroll_bar, vertical_value)
        self.assertGreater(last_horizontal_scroll_bar, horizontal_value)

        # 3. Release
        view.mouseReleaseEvent(middle_button_event)
        view._last_pan_pos = _graph._EVENT_POSITION_FUNC(middle_button_event) + QtCore.QPoint(20, 20)
        view.mouseMoveEvent(move_event)
        # Confirm no further move is performed
        self.assertEqual(last_vertical_scroll_bar, vertical_scroll_bar.value())
        self.assertEqual(last_horizontal_scroll_bar, horizontal_scroll_bar.value())


@unittest.skipUnless(_COOK_AVAILABLE, "Unable to test without 'grill.cook' module")
class TestCreationViews(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls._app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

    def setUp(self):
        self._tmpf = tempfile.mkdtemp()
        self._token = cook.Repository.set(cook.Path(self._tmpf) / "repo")

    def tearDown(self) -> None:
        cook.Repository.reset(self._token)
        shutil.rmtree(self._tmpf)

    def test_taxonomy_editor(self):
        class MiniAsset(names.UsdAsset):
            drop = ('code', 'media', 'area', 'stream', 'step', 'variant', 'part')
            DEFAULT_SUFFIX = "usda"

        cook.UsdAsset = MiniAsset
        stage = Usd.Stage.Open(str(_test_bed))
        existing = list(cook.itaxa(stage))
        widget = create.TaxonomyEditor()
        # GraphView capabilities are tested elsewhere, so mock 'view' here.
        widget._graph_view.view = lambda indices: None

        widget.setStage(stage)

        widget._amount.setValue(3)  # TODO: create 10 assets, clear tmp directory

        valid_data = (
            ['NewType1', existing[0].GetName(), 'Id1', ],
            ['NewType2', '', 'Id2', ],
        )
        data = valid_data + (
            ['',         existing[0].GetName(), 'Id3', ],
        )

        QtWidgets.QApplication.instance().clipboard().setText('')
        widget.sheet._pasteClipboard()

        stream = io.StringIO()
        csv.writer(stream, delimiter=csv.excel_tab.delimiter).writerows(data)
        QtWidgets.QApplication.instance().clipboard().setText(stream.getvalue())

        widget.sheet.table.selectAll()
        widget.sheet._pasteClipboard()
        widget._create()

        for name, __, __ in valid_data:
            created = stage.GetPrimAtPath(cook._TAXONOMY_ROOT_PATH).GetPrimAtPath(name)
            self.assertTrue(created.IsValid())

        sheet_model = widget.sheet.model
        index = sheet_model.index(0, 1)
        editor = widget.sheet._columns[1].editor(None, None, index)
        self.assertIsInstance(editor, QtWidgets.QDialog)
        widget.sheet._columns[1].setter(editor, sheet_model, index)
        editor._options.selectAll()
        menu = editor._create_context_menu()
        menu.actions()[0].trigger()

        # after creation, set stage again to test existing column
        widget._apply()
        widget._existing.table.selectAll()
        selected_items = widget._existing.table.selectedIndexes()
        self.assertEqual(len(selected_items), len(valid_data) + len(existing))
        stage.Reload()  # We modified the taxonomy of the testbed. Reload to discard changes.

    def test_create_assets(self):
        stage = cook.fetch_stage(cook.UsdAsset.get_anonymous())
        for each in range(1, 6):
            cook.define_taxon(stage, f"Option{each}")

        widget = create.CreateAssets()
        widget.setStage(stage)

        widget._amount.setValue(3)  # TODO: create 10 assets, clear tmp directory

        data = (
            ['Option1', 'asset01', 'Asset 01', 'Description 01'],
            ['Option2', 'asset02', 'Asset 02', 'Description 02'],
            ['Option2', '',        'Asset 03', 'Description 03'],
        )

        QtWidgets.QApplication.instance().clipboard().setText('')
        widget.sheet._pasteClipboard()

        stream = io.StringIO()
        csv.writer(stream, delimiter=csv.excel_tab.delimiter).writerows(data)
        QtWidgets.QApplication.instance().clipboard().setText(stream.getvalue())

        widget.sheet.table.selectAll()
        widget.sheet._pasteClipboard()
        widget._create()
        taxon_editor = widget.sheet._columns[0].editor(widget, None, None)
        self.assertIsInstance(taxon_editor, QtWidgets.QComboBox)
        widget._apply()
