"""
TODO:
 - Internal edges
 - Button for autolayout
"""
import enum
import logging
import pathlib
import collections
import dataclasses
from pprint import pformat
import itertools
from itertools import count, chain
from functools import partial, cache

import networkx as nx

from pxr import Pcp, Sdf, Ar, Tf, Kind

from ._qt import QtWidgets, QtCore
from . import _graph, description, _core

_logger = logging.getLogger(__name__)

_TOTAL_SPAN = _graph._TOTAL_SPAN
_BORDER_COLOR = _graph._BORDER_COLOR
_BG_SPACE_COLOR = _graph._BG_SPACE_COLOR
_BG_CELL_COLOR = _graph._BG_CELL_COLOR

_EDGE_COLORS = {
    "subLayers": description._color_attrs("gray"),
    Sdf.ReferenceListOp: description._ARCS_LEGEND[Pcp.ArcTypeReference],
    Sdf.PayloadListOp: description._ARCS_LEGEND[Pcp.ArcTypePayload],
    "specializes": description._ARCS_LEGEND[Pcp.ArcTypeSpecialize],
    "inheritPaths": description._ARCS_LEGEND[Pcp.ArcTypeInherit],
    "variantSetNames": description._ARCS_LEGEND[Pcp.ArcTypeVariant],
    "variantSelection": description._ARCS_LEGEND[Pcp.ArcTypeVariant],
}


def _find_layer(path, anchor, resolver_context):
    with Ar.ResolverContextBinder(resolver_context):
        try:
            # anchored like composition does, so layers get the same identifiers as on a stage (search paths included)
            layer = Sdf.Layer.FindOrOpen(Sdf.ComputeAssetPathRelativeToLayer(anchor, path))
        except Tf.ErrorException as exc:
            _logger.warning(f"Error opening {path} from {anchor=}: {exc}")
        else:
            return layer


class _DependencyStatus(enum.Flag):
    RESOLVED = enum.auto()
    UNRESOLVED = enum.auto()


_REPORTED_INFO_KEYS = set()


@cache
def _columns_for_edge(rankdir, src_node, tgt_node):
    if src_node == tgt_node:
        headport_col_index = '0'
        tailport_col_index = '1'
    elif rankdir == 'RL':
        headport_col_index = '1'
        tailport_col_index = '0'
    else:
        headport_col_index = '0'
        tailport_col_index = '1'

    return headport_col_index, tailport_col_index


class _AssetStructureGraph(nx.MultiDiGraph):
    BG_CELL_ATTRS = {}
    _NODE_BORDER_COLOR = _BORDER_COLOR  # outline of nodes
    _MERGE_REPEATED_PRIMS = False  # OpenUSD collapses matching siblings; other styles keep every prim
    _styles = {}  # {name: subclass} offered by the browser, in definition order (the first one is the default)

    def __init_subclass__(cls, *, style="", **kwargs):
        """Subclasses given a ``style`` name are offered by the browser: ``class _MyGraph(_AssetStructureGraph, style="Mine")``."""
        super().__init_subclass__(**kwargs)
        if style:
            _AssetStructureGraph._styles[style] = cls

    def node_attr_dict_factory(self):
        return _graph.DynamicLODAttributes()

    def edge_attr_dict_factory(self):
        source_plug = _graph.DynamicLODAttributes()
        target_plug = _graph.DynamicLODAttributes()
        raw_data = dict()
        data = collections.ChainMap(source_plug, target_plug, raw_data)
        data._source_plug_attrs = source_plug
        data._target_plug_attrs = target_plug
        data._data = raw_data
        return data

    def __init__(self, *args, resolver_context=Ar.GetResolver().CreateDefaultContext(), **kwargs):
        super().__init__(*args, **kwargs)
        self.graph['graph'] = {'rankdir': 'LR'}
        self.graph['node'] = {
            'shape': 'none',
            'color': self._NODE_BORDER_COLOR,  # color and fillcolor used for HTML view
            'fillcolor': self._NODE_BORDER_COLOR,
        }
        self._resolver_context = resolver_context
        self._node_by_root_layer = {}  # SdfLayer: node_index

    def _find_nodeid_for_dependency(self, anchor_layer, source_node_key, source_port_key, layer, dependency_info):
        try:
            return self._node_by_root_layer[layer]
        except KeyError:
            return None

    def _arc_port(self, spec, info_key, arc_port, spec_port):
        """Port of the row that edges of a composition arc start from at high level of detail: the arc's own row.

        ``spec_port`` is the row of the prim spec authoring the arc, or of its layer for sublayers.
        """
        return arc_port

    def _mid_source_port(self, node_id, anchor_layer, dependency_type):
        """Port of the row that edges of a dependency start from at mid level of detail: the row of its layer."""
        return self.nodes[node_id]._data['visited_layer_spec_path_ports'][anchor_layer][anchor_layer.pseudoRoot.path]

    def _expand_dependencies(self, keys, *, recursive=False):
        resolver_context = self._resolver_context
        def _handle_upstream_dependency(anchor_layer, dependency_info, source_node_key, source_port_key, lod):
            asset_path, spec_path, edge_attrs, dependency_type, dependency_lod = dependency_info
            updated_nodes = set()
            if not (dependency_layer := _find_layer(asset_path, anchor_layer, resolver_context)):
                _logger.warning(f"Could not find dependency {asset_path} to traverse from {anchor_layer}")
                return updated_nodes

            target_node_key = self._find_nodeid_for_dependency(anchor_layer, source_node_key, source_port_key, dependency_layer, dependency_info)

            def prepare_edge():
                edge_key = (source_port_key, target_port_key)
                edge_data = self.edges[source_node_key, target_node_key, edge_key]
                rankdir = self.graph['graph']['rankdir']
                headport_col_index, tailport_col_index = _columns_for_edge(rankdir, source_node_key, target_node_key)
                edge_data._source_plug_attrs._lods[_graph._LOD.HIGH].update(
                    source_port_key=source_port_key,
                    tailport=f"C{tailport_col_index}R{source_port_key}",
                    label='',
                    style='',
                )
                source_anchor_port = self._mid_source_port(source_node_key, anchor_layer, dependency_type)
                edge_data._source_plug_attrs._lods[_graph._LOD.MID].update(
                    source_port_key=source_anchor_port,
                    tailport=f"C{tailport_col_index}R{source_anchor_port}",
                    label='',
                    style='' if source_node_key != target_node_key else 'invis',
                )
                source_anchor_port = 0
                edge_data._source_plug_attrs._lods[_graph._LOD.LOW].update(
                    source_port_key=source_anchor_port,
                    tailport=f"C{tailport_col_index}R{source_anchor_port}",
                    label='',
                    style='' if source_node_key != target_node_key else 'invis',
                )
                assert edge_data._source_plug_attrs.lod
                edge_data._source_plug_attrs.lod = self.nodes[source_node_key].lod

                edge_data._target_plug_attrs._lods[_graph._LOD.HIGH].update(
                    target_port_key=target_port_key,
                    headport=f"C{headport_col_index}R{target_port_key}",
                    label='',
                    style='',
                )
                target_anchor_port = self.nodes[target_node_key]._data['visited_layer_spec_path_ports'][dependency_layer][dependency_layer.pseudoRoot.path]
                target_data = self.nodes[target_node_key]._data

                edge_data._target_plug_attrs._lods[_graph._LOD.MID].update(
                    target_port_key=target_anchor_port,
                    headport=lambda: "center" if len(target_data['ports'][_graph._LOD.MID]) < 2 else f"C{headport_col_index}R{target_anchor_port}",
                    label='',
                    style='' if source_node_key != target_node_key else 'invis',
                )
                edge_data._target_plug_attrs._lods[_graph._LOD.LOW].update(
                    target_port_key=target_anchor_port,
                    headport="center",  # TODO: should this happen also on other LODs depending on size of target?
                    label='',
                    style='' if source_node_key != target_node_key else 'invis',
                )
                assert edge_data._target_plug_attrs.lod
                edge_data._target_plug_attrs.lod = self.nodes[target_node_key].lod

            if target_node_key is None:  # new node needs to be created
                target_node_key = self._add_node_from_layer(dependency_layer)
                assert self.nodes[target_node_key].lod
                self.nodes[target_node_key].lod = lod
                updated_nodes.add(target_node_key)
                target_port_key = self.nodes[target_node_key]._data['visited_layer_spec_path_ports'][dependency_layer].get(spec_path or dependency_layer.defaultPrim)
                if target_port_key is not None:
                    # TODO: confirm we are never not None? it'd be a composition error but probably we don't want to fail and add an edge regardless
                    self._add_edge(source_node_key, source_port_key, target_node_key, target_port_key, edge_attrs)
                    updated_nodes.add(source_node_key)
                    prepare_edge()
                else:
                    raise RuntimeError(locals())

            else:  # an upstream node for this dependency already exists, update it directly
                current_items = self.nodes[target_node_key]._data['items']
                current_items_size = len(current_items)
                self._update_node_from_layer(target_node_key, dependency_layer, anchor=anchor_layer)
                if current_items_size < len(current_items):
                    updated_nodes.add(target_node_key)
                target_port_key = self.nodes[target_node_key]._data['visited_layer_spec_path_ports'][dependency_layer].get(spec_path or dependency_layer.defaultPrim)
                if not self.has_edge(source_node_key, target_node_key, key=(source_port_key, target_port_key)):
                    self._add_edge(source_node_key, source_port_key, target_node_key, target_port_key, edge_attrs)
                    updated_nodes.update((source_node_key, target_node_key))
                    prepare_edge()

                if target_port_key is None:
                    raise RuntimeError(locals())

            return updated_nodes

        nodes_to_process = set(keys)
        visited_nodes = set()
        updated_nodes = set()
        while nodes_to_process:
            key = nodes_to_process.pop()
            if key in visited_nodes:
                continue

            source_node_lod = self.nodes[key].lod
            dependencies = self.nodes[key]._data['dependencies']
            unresolved = dependencies[_DependencyStatus.UNRESOLVED]
            resolved = dependencies[_DependencyStatus.RESOLVED]

            while unresolved:
                port, port_dependencies = unresolved.popitem()
                for upstream_layer, dependencies in port_dependencies.items():
                    for dependency in reversed(dependencies):
                        updated_nodes.update(_handle_upstream_dependency(upstream_layer, dependency, key, port, source_node_lod))
                resolved.setdefault(port, {}).update(port_dependencies)

            visited_nodes.add(key)
            if recursive:  # continue with every dependency, including the ones expanded previously
                nodes_to_process.update(self.successors(key))

        for node in updated_nodes:  # Prepare all nodes modified, clients must report modified nodes
            self._prepare_for_display(node)

        return updated_nodes

    def _add_node_from_layer(self, layer):
        # the provided layer will be the "root" layer of the node
        if layer in (loaded_layers := self._node_by_root_layer):
            return loaded_layers[layer]
        loaded_layers[layer] = node_id = len(loaded_layers)
        self.add_node(node_id)
        items = collections.ChainMap()
        items._maps_by_layer = {}
        self.nodes[node_id]._data.update(
            items=items,
            dependencies={
                _DependencyStatus.RESOLVED: dict(),
                _DependencyStatus.UNRESOLVED: dict(),
            },
            visited_layer_spec_path_ports=dict(),  # dict[layer, dict[path, port]]
        )
        self._update_node_from_layer(node_id, layer, anchor=layer)
        return node_id

    def _attributes(self, obj):
        if isinstance(obj, Sdf.Layer):
            return {'bgcolor': _BG_SPACE_COLOR, 'fontcolor': "#6C6C6C"}
        return {}

    def _lod_for_item(self, obj, info, anchor):
        """Lowest level of detail showing the row of a layer, prim or prim info (None to never show it)."""
        if isinstance(obj, Sdf.Layer):
            return _graph._LOD.LOW
        elif isinstance(obj, Sdf.PrimSpec):
            if not info or info in {"references", "payload", "subLayers"}:
                return _graph._LOD.MID
        return _graph._LOD.HIGH

    @cache
    def _update_node_from_layer(self, node_id, layer, anchor):
        current_items = self.nodes[node_id]._data['items']  # NodePort: TableItem
        if layer in current_items._maps_by_layer:
            return
        port_by_spec_path = self.nodes[node_id]._data['visited_layer_spec_path_ports'].setdefault(layer, {})
        new_items = dict()
        dependencies = self.nodes[node_id]._data['dependencies']

        item_counter = count(start=max(current_items, default=-1) + 1)
        layer_spec_index = next(item_counter)
        BG_CELL_ATTRS = self.BG_CELL_ATTRS
        FONT_COLOR_GRAY = "#8F8F8F"
        def _add_item(lod, prefix, key, value, attrs=BG_CELL_ATTRS):
            idx = next(item_counter)
            new_items[idx] = _graph._TableItem(lod, prefix, key, value, attrs)
            return idx

        internal_dependencies = dict()
        info_ports_by_path = dict()  # {prim path: ports of its info rows}

        def _add_dependency(source_port_index, source_dependant_layer, target_asset_path, target_prim_path, color, dependency_type, dependency_lod):
            dependencies[_DependencyStatus.UNRESOLVED].setdefault(source_port_index, {}).setdefault(source_dependant_layer, []).append(
                (target_asset_path, target_prim_path, color, dependency_type, dependency_lod)
            )

        def _traverse(path):
            if path.IsTargetPath():
                return

            spec = layer.GetObjectAtPath(path)
            spec_attrs = self._attributes(spec)
            depth = len(path.GetPrefixes())
            typeName = ''
            if path.IsPrimPath():
                property_depth = depth+1
                # Store the spec index first
                port_by_spec_path[path] = this_spec_index = next(item_counter)
                attrs = {}
                info_keys = spec.ListInfoKeys()
                for info_key in info_keys:
                    if info_key in {"documentation"}:
                        continue
                    info = spec.GetInfo(info_key)
                    if info_key in {"references", "payload"}:
                        port_item_lod = self._lod_for_item(spec, info_key, anchor)
                        port_index = _add_item(port_item_lod, property_depth, info_key, "@...@", collections.ChainMap(_EDGE_COLORS[type(info)], attrs))
                        arc_port = self._arc_port(spec, info_key, port_index, this_spec_index)
                        for dependency_arc in info.GetAddedOrExplicitItems():
                            dependency_path = dependency_arc.assetPath
                            color = _EDGE_COLORS[type(info)]
                            if dependency_path:
                                _add_dependency(arc_port, layer, dependency_path, dependency_arc.primPath, color, type(info), port_item_lod)
                            else:
                                internal_dependencies.setdefault(port_index, []).append((dependency_arc.primPath, color))

                    elif isinstance(info, Sdf.PathListOp):
                        if items := info.GetAddedOrExplicitItems():
                            color = _EDGE_COLORS.get(info_key, {"fontcolor": "gray"})
                            port_index = _add_item(self._lod_for_item(spec, info_key, anchor), property_depth, info_key, "\n".join(map(str, items)), collections.ChainMap(color, attrs))
                            for each_item in items:
                                internal_dependencies.setdefault(port_index, []).append((each_item, color))
                    elif isinstance(info, (Sdf.TokenListOp, Sdf.StringListOp)):
                        if items := info.GetAddedOrExplicitItems():
                            info_attrs = collections.ChainMap(
                                dict(fontcolor=_EDGE_COLORS.get(info_key, {}).get('color', FONT_COLOR_GRAY)), attrs)
                            _add_item(self._lod_for_item(spec, info_key, anchor), property_depth, info_key, ", ".join(items), info_attrs)
                    elif isinstance(info, dict):
                        info_attrs = collections.ChainMap(
                            dict(fontcolor=_EDGE_COLORS.get(info_key, {}).get('color', FONT_COLOR_GRAY)), attrs)
                        display_overrides = {}
                        display_dict = collections.ChainMap(display_overrides, info)
                        if "identifier" in info:
                            display_overrides['identifier'] = "..."
                        _add_item(self._lod_for_item(spec, info_key, anchor), property_depth, info_key, pformat(dict(display_dict)), info_attrs)
                    elif info_key == "typeName":
                        typeName = info
                    elif info_key == "specifier":
                        if info == Sdf.SpecifierOver:
                            spec_attrs.setdefault('__text_handlers__', []).append(lambda text: f"<i>{text}</i>")
                        elif info == Sdf.SpecifierClass:
                            spec_attrs.setdefault('__text_handlers__', []).append(lambda text: f"<b>{text}</b>")
                    else:
                        _add_item(self._lod_for_item(spec, info_key, anchor), property_depth, info_key, (str(info)), attrs)

                last_port = next(reversed(new_items), this_spec_index)  # ports grow, so the last one added is the highest
                info_ports_by_path[path] = range(this_spec_index + 1, max(last_port, this_spec_index) + 1)
                spec_item_lod = self._lod_for_item(spec, "", anchor)
                new_items[this_spec_index] = _graph._TableItem(spec_item_lod, depth, spec.name, str(typeName), spec_attrs)

            elif path.IsAbsoluteRootPath():
                spec = layer.pseudoRoot
                info_keys = spec.ListInfoKeys()
                for info_key in info_keys:
                    try:
                        info = spec.GetInfo(info_key)
                    except TypeError as exc:
                        if info_key not in _REPORTED_INFO_KEYS:
                            _logger.warning(f'Could not get info "{info_key}" from {path}: {exc}')
                            _REPORTED_INFO_KEYS.add(info_key)
                        continue
                    if info_key == "subLayers":
                        edge_color = _EDGE_COLORS[info_key]
                        sublayers_item_lod = self._lod_for_item(spec, info_key, anchor)
                        this_index = _add_item(sublayers_item_lod, depth, info_key, "@...@", collections.ChainMap(edge_color, {'bgcolor': _BG_CELL_COLOR}))
                        arc_port = self._arc_port(spec, info_key, this_index, layer_spec_index)
                        for dependency_path in info:
                            _add_dependency(arc_port, layer, dependency_path, path, _EDGE_COLORS[info_key], info_key, sublayers_item_lod)
                    if info_key == "defaultPrim":
                        this_index = _add_item(self._lod_for_item(spec, info_key, anchor), depth, info_key, info, BG_CELL_ATTRS)
                        port_by_spec_path[layer.defaultPrim] = this_index

        layer.Traverse(layer.pseudoRoot.path, _traverse)
        layer_attrs = self._attributes(layer)
        layer_item_lod = self._lod_for_item(layer, "", anchor)
        new_items[layer_spec_index] = _graph._TableItem(layer_item_lod, 0, layer.GetDisplayName(), _TOTAL_SPAN, layer_attrs)
        port_by_spec_path[layer.pseudoRoot.path] = layer_spec_index
        if self._MERGE_REPEATED_PRIMS:
            self._merge_repeated_prims(layer, anchor, new_items, port_by_spec_path, info_ports_by_path, dependencies[_DependencyStatus.UNRESOLVED])

        # for source_port, dependencies in internal_dependencies.items():
        #     for spec_path, color in dependencies:
        #         if spec_path not in port_by_spec_path:
        #             continue
        #         target_port = port_by_spec_path[spec_path]
        #         self._add_edge(node_id, source_port, node_id, target_port, color)

        layer_items = dict(reversed(new_items.items()))
        current_items._maps_by_layer[layer] = layer_items
        if layer == anchor:
            current_items.maps.append(layer_items)
        else:  # insert layer_items underneath corresponding anchor items
            anchor_items = current_items._maps_by_layer[anchor]
            anchor_items_index = current_items.maps.index(anchor_items)
            current_items.maps.insert(anchor_items_index, layer_items)

    def _merge_repeated_prims(self, layer, anchor, items, port_by_spec_path, info_ports_by_path, unresolved):
        """Merge sibling prims that look the same into the row of the first one authored, which counts them: ``Name ×N``.

        Prims look the same when they have the same specifier, type, kind, instanceable flag, composition arcs, level of
        detail and children that look the same (names are ignored, child counts are kept). An empty reference or payload
        prim path means the target layer's default prim. Rows of merged prims are removed: their ports and dependencies
        move to the matching rows of the prim they were merged into, so their edges start from (and land on) those rows.
        """
        prim_paths = [path for path in port_by_spec_path if isinstance(path, Sdf.Path) and path.IsPrimPath()]
        looks = {}  # {prim path: id of how it looks}
        look_ids = {}  # {look: id}
        for path in sorted(prim_paths, key=lambda path: -path.pathElementCount):  # children first
            spec = layer.GetPrimAtPath(path)
            arcs = (
                *(tuple(self._arc_signature(arc, layer) for arc in list_op.GetAddedOrExplicitItems()) for list_op in (spec.referenceList, spec.payloadList)),
                *(tuple(list_op.GetAddedOrExplicitItems()) for list_op in (spec.inheritPathList, spec.specializesList)),
            )
            children = tuple(sorted(collections.Counter(looks[child.path] for child in _child_prims(spec)).items()))
            look = (spec.specifier, spec.typeName, spec.kind, spec.instanceable, arcs, self._lod_for_item(spec, "", anchor), children)
            looks[path] = look_ids.setdefault(look, len(look_ids))

        def owner_prim(path):  # closest prim path at or above a path (skipping variant selections), or the root
            while path != Sdf.Path.absoluteRootPath and path not in looks:
                path = path.GetParentPath()
            return path

        merged_into = {}  # {prim path: path of the prim whose row shows it}
        counts = collections.Counter()  # {shown prim path: siblings it shows}
        for depth, paths in itertools.groupby(sorted(prim_paths, key=lambda path: path.pathElementCount), key=lambda path: path.pathElementCount):
            groups = {}
            for path in paths:  # children of merged prims join the groups of the children of the prim shown instead
                parent = path.GetParentPath()
                parent_prim = owner_prim(parent)
                shown_parent = parent.ReplacePrefix(parent_prim, merged_into.get(parent_prim, parent_prim))
                groups.setdefault((shown_parent, looks[path]), []).append(path)
            for members in groups.values():
                shown = min(members, key=port_by_spec_path.get)  # traversal gives earlier siblings lower ports
                counts[shown] = len(members)
                for member in members:
                    if member != shown:
                        merged_into[member] = shown

        port_map = {}  # {port of a merged row: port of the row showing it}
        for path, shown in merged_into.items():
            shown_info_ports = {items[port].key: port for port in info_ports_by_path[shown]}
            shown_port = port_by_spec_path[shown]
            port_map[port_by_spec_path[path]] = shown_port
            for port in info_ports_by_path[path]:
                port_map[port] = shown_info_ports.get(items[port].key, shown_port)
        for port, shown_port in port_map.items():
            del items[port]
            if port in unresolved:
                for dependency_layer, dependencies in unresolved.pop(port).items():
                    unresolved.setdefault(shown_port, {}).setdefault(dependency_layer, []).extend(dependencies)
        for key, port in port_by_spec_path.items():
            port_by_spec_path[key] = port_map.get(port, port)
        for path, count in counts.items():
            if count > 1:
                port = port_by_spec_path[path]
                items[port] = dataclasses.replace(items[port], key=f"{items[port].key} ×{count}")

    def _add_edge(self, source_node_key, source_port_key, target_node_key, target_port_key, attrs):
        edge_key = (source_port_key, target_port_key)
        self.add_edge(source_node_key, target_node_key, key=edge_key)
        edge_data = self.edges[source_node_key, target_node_key, edge_key]
        edge_data._data.update(
            attrs,
            source_node_key=source_node_key,
            source_port_key=source_port_key,
            target_node_key=target_node_key,
            target_port_key=target_port_key,
        )

    def _prepare_for_display(self, node_id):
        if node_id not in self.nodes:
            raise RuntimeError(locals())

        # all dependencies are visible
        node_data = self.nodes[node_id]._data
        all_items = node_data['items']  # dict[NodePort, Item]

        def _to_table(items, filter_fun=None):
            ports = dict()  # {port_key: row_index}
            label = f'<<table BORDER="4" COLOR="{self._NODE_BORDER_COLOR}" bgcolor="{_BG_SPACE_COLOR}" CELLSPACING="0">'
            if filter_fun:
                items = {item_key: item_value for item_key, item_value in items.items() if filter_fun((item_key, item_value))}
            for row_index, (port_key, row) in enumerate(_graph._to_table(items)):
                ports[port_key] = row_index
                label += row
            label += '</table>>'
            return label, ports

        def lod_filter(lod):  # items are shown from their lod up, never when their lod is None
            return lambda item_entry: (item := item_entry[1]).lod is not None and item.lod.value <= lod.value

        high_lod_label, high_ports = _to_table(all_items, lod_filter(_graph._LOD.HIGH))
        mid_lod_label, mid_ports = _to_table(all_items, lod_filter(_graph._LOD.MID))
        low_lod_label, low_ports = _to_table(all_items, lod_filter(_graph._LOD.LOW))

        self.nodes[node_id]._data.update(
            ports={
                _graph._LOD.HIGH: high_ports,
                _graph._LOD.MID: mid_ports,
                _graph._LOD.LOW: low_ports,
            }
        )
        # high: full asset structure
        self.nodes[node_id]._lods[_graph._LOD.HIGH].update(
            label=high_lod_label,
            ports='',
            items='',
            dependencies='',
            visited_layer_spec_path_ports='',
        )
        # mid: only items with plugs
        self.nodes[node_id]._lods[_graph._LOD.MID].update(
            label=mid_lod_label,
            ports='',
            items='',
            dependencies='',
            visited_layer_spec_path_ports='',
        )
        # low: only layer label
        self.nodes[node_id]._lods[_graph._LOD.LOW].update(
            label=low_lod_label,
            ports='',
            items='',
            dependencies='',
            visited_layer_spec_path_ports='',
        )


def _rewrite_cell(label, marker, rewrite, close=">"):
    start = label.rfind("<TD", 0, label.find(marker))
    end = label.find(close, start) + len(close)
    return label[:start] + rewrite(label[start:end]) + label[end:]


def _title_border(cell):
    return cell.replace('BORDER="0"', 'BORDER="1"', 1).replace(f'COLOR="{_BORDER_COLOR}"', 'COLOR="#333333" SIDES="B"', 1)


def _hide_value_box(cell):
    cell = cell.replace('BORDER="1"', 'BORDER="0"', 1)
    if ' BGCOLOR="' in cell:
        start = cell.index(' BGCOLOR="')
        end = cell.index('"', start + len(' BGCOLOR="')) + 1
        cell = cell[:start] + cell[end:]
    return cell


def _freeze(value):
    if isinstance(value, dict):
        return tuple(sorted((key, _freeze(item)) for key, item in value.items()))
    if isinstance(value, (list, tuple)):
        return tuple(_freeze(item) for item in value)
    return value


class _AssetStructureGraphOpenUSD(_AssetStructureGraph, style="OpenUSD"):
    """Group layers by model hierarchy, like the asset diagrams of the OpenUSD documentation.

    Every node is an asset: a reference or payload starts a new node when its target prim (the arc's prim path, else
    the target layer's ``defaultPrim``) is a model in the target layer stack: its strongest authored ``kind`` is a model
    kind (component, group, assembly or a registered kind deriving from them) or it has an asset identity (``assetInfo``
    with ``identifier`` or ``name``). Any other layer (sublayers, ``subcomponent`` or unregistered kinds, layers with no
    kind) is merged into the node of the layer that brought it in. Layers that are already the root of a node are reused.

    Levels of detail:
      - low: the asset.
      - mid: the asset and one row per arc type to other files (sublayers, references, payloads) of all its layers,
        with their total count.
      - high: the model hierarchy of every layer in the asset: prims with a model kind (or asset identity), prims
        without kind whose reference or payload targets a model prim, and their ancestors. Every other run of prims
        collapses into a ``<...>`` row. Other prim metadata is not shown. Arcs start from the row of the prim authoring
        them (or of the ``<...>`` hiding it), sublayers from their layer's name.

    Each layer's name is shown below its rows, starting with the asset's own layer.
    """
    _MERGE_REPEATED_PRIMS = True
    BG_CELL_ATTRS = _PRIM_ATTRS = {"bgcolor": "#EEEEEE", "fontcolor": "black"}
    _LAYER_ATTRS = {
        "bgcolor": "white", "fontcolor": "black", "__text_handlers__": [lambda text: f"<b>{text}</b>"],
    }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.graph['graph'] = {'rankdir': 'RL'}
        self.graph['node'].update(color="black", fillcolor="white")
        self._models = {}  # {(layer, prim path): bool | None}
        self._layer_stacks = {}  # {layer: [layer, *sublayers]}
        self._model_hierarchy = {}  # {(layer, prim path): bool}
        self._arc_rows = {}  # {node_id: ({dependency type: port}, {port: item})}

    def _find_nodeid_for_dependency(self, anchor_layer, source_node_key, source_port_key, layer, dependency_info):
        asset_path, prim_path, edge_attrs, dependency_type, dependency_lod = dependency_info
        if dependency_type == "subLayers":  # same layer stack, so same asset
            return source_node_key
        if layer in self._node_by_root_layer:
            return self._node_by_root_layer[layer]
        return None if self._is_model(layer, prim_path) else source_node_key

    def _arc_signature(self, arc, layer):
        """Comparable reference or payload: empty prim path resolved to the target default prim."""
        prim_path = arc.primPath
        if not prim_path and arc.assetPath:
            if (target := _find_layer(arc.assetPath, layer, self._resolver_context)) and target.defaultPrim:
                prim_path = Sdf.Path(target.defaultPrim).MakeAbsolutePath(Sdf.Path.absoluteRootPath)
        offset = getattr(arc, "layerOffset", None) or Sdf.LayerOffset()
        return (arc.assetPath, prim_path, offset.offset, offset.scale, _freeze(getattr(arc, "customData", {})))

    def _is_model(self, layer, prim_path):
        """Whether the prim is a model: authored kind or asset identity, else a model brought in by reference or payload."""
        if not prim_path:
            if not layer.defaultPrim:
                return False
            prim_path = Sdf.Path(layer.defaultPrim).MakeAbsolutePath(Sdf.Path.absoluteRootPath)
        key = (layer, prim_path)
        if key not in self._models:
            self._models[key] = False  # a cycle of arcs with no authored kind is not a model
            if (is_model := self._model_info(layer, prim_path)) is None:
                is_model = self._model_from_arcs(layer, prim_path)
            self._models[key] = bool(is_model)
        return self._models[key]

    def _model_info(self, layer, prim_path):
        """True or False when the layer stack authors a model kind or asset identity on the prim, None if nothing."""
        kind = ""
        for stack_layer in self._layer_stack(layer):  # strongest first
            if spec := stack_layer.GetPrimAtPath(prim_path):
                if _has_asset_identity(spec):
                    return True
                kind = kind or spec.kind
        return Kind.Registry.IsA(kind, Kind.Tokens.model) if kind else None

    def _model_from_arcs(self, layer, prim_path):
        for stack_layer in self._layer_stack(layer):
            if spec := stack_layer.GetPrimAtPath(prim_path):
                for arc in chain(spec.referenceList.GetAddedOrExplicitItems(), spec.payloadList.GetAddedOrExplicitItems()):
                    target = _find_layer(arc.assetPath, stack_layer, self._resolver_context) if arc.assetPath else layer
                    if target and self._is_model(target, arc.primPath):
                        return True
        return False

    def _layer_stack(self, layer):
        if (stack := self._layer_stacks.get(layer)) is None:
            stack = self._layer_stacks[layer] = []
            to_visit = [layer]
            while to_visit:
                stack_layer = to_visit.pop(0)
                if stack_layer in stack:
                    continue
                stack.append(stack_layer)
                sublayers = (_find_layer(path, stack_layer, self._resolver_context) for path in stack_layer.subLayerPaths)
                to_visit[:0] = filter(None, sublayers)
        return stack

    def _attributes(self, obj):
        if isinstance(obj, Sdf.Layer):
            return dict(self._LAYER_ATTRS)
        elif isinstance(obj, Sdf.PrimSpec):
            attrs = dict(self._PRIM_ATTRS)
            if obj.instanceable:
                attrs['__text_handlers__'] = [lambda text: f"<b><i>{text}</i></b>"]
            return attrs
        return {}

    def _in_model_hierarchy(self, spec):
        """Whether a prim spec is a model, or an ancestor of one, as far as its own layer and its arcs tell."""
        key = (spec.layer, spec.path)
        if (in_hierarchy := self._model_hierarchy.get(key)) is None:
            in_hierarchy = self._model_hierarchy[key] = (
                self._is_model_prim(spec) or any(self._in_model_hierarchy(child) for child in _child_prims(spec))
            )
        return in_hierarchy

    def _is_model_prim(self, spec):
        return self._is_model(spec.layer, spec.path)

    def _lod_for_item(self, obj, info, anchor):
        LOD = _graph._LOD
        if isinstance(obj, Sdf.Layer):  # the asset, and the layers merged into it
            return LOD.LOW if obj == anchor else LOD.HIGH
        if not info and obj.path != Sdf.Path.absoluteRootPath and self._in_model_hierarchy(obj):
            return LOD.HIGH
        return None  # arcs are drawn from their prim (or layer) row, see _arc_port

    def _arc_port(self, spec, info_key, arc_port, spec_port):
        return spec_port

    def _arc_ports(self, node_id):
        """{dependency type: port} of the mid detail rows counting the arcs to other files of a node's layers."""
        if node_id not in self._arc_rows:
            items = self.nodes[node_id]._data['items']
            ports = {dependency_type: port for port, dependency_type in enumerate(_ARC_KEYS, start=max(items) + 1)}
            rows = {port: _graph._TableItem(None, 1, "", "", {}) for port in ports.values()}  # counted when displayed
            items.maps.insert(0, rows)  # the last rows of the node
            self._arc_rows[node_id] = ports, rows
        return self._arc_rows[node_id][0]

    def _mid_source_port(self, node_id, anchor_layer, dependency_type):
        return self._arc_ports(node_id)[dependency_type]

    def _prepare_for_display(self, node_id):
        ports = self._arc_ports(node_id)
        rows = self._arc_rows[node_id][1]
        counts = collections.Counter(
            dependency[3]  # dependency type
            for dependencies in self.nodes[node_id]._data['dependencies'].values()
            for layers_dependencies in dependencies.values()
            for layer_dependencies in layers_dependencies.values()
            for dependency in layer_dependencies
        )
        for dependency_type, port in ports.items():
            total = counts[dependency_type]
            attrs = collections.ChainMap(_EDGE_COLORS[dependency_type], {'bgcolor': _BG_CELL_COLOR})
            lod = _graph._LOD.MID if total else None
            rows[port] = _graph._TableItem(lod, 1, _ARC_KEYS[dependency_type], str(total), attrs)
        super()._prepare_for_display(node_id)
        # Count rows are mid detail only. Rebuild the high label without them.
        items = self.nodes[node_id]._data['items']
        count_ports = set(ports.values())
        high_items = {
            port: item for port, item in items.items()
            if port not in count_ports and item.lod is not None and item.lod.value <= _graph._LOD.HIGH.value
        }
        label = f'<<table BORDER="4" COLOR="{self._NODE_BORDER_COLOR}" bgcolor="{_BG_SPACE_COLOR}" CELLSPACING="0">'
        high_ports = {}
        for row_index, (port_key, row) in enumerate(_graph._to_table(high_items)):
            high_ports[port_key] = row_index
            label += row
        label += '</table>>'
        self.nodes[node_id]._data['ports'][_graph._LOD.HIGH] = high_ports
        self.nodes[node_id]._lods[_graph._LOD.HIGH]['label'] = label
        self._style_labels(node_id)

    def _style_labels(self, node_id):
        """Hide empty value boxes, and draw a line under each layer name that is not the last row."""
        items = self.nodes[node_id]._data['items']
        for lod, port_rows in self.nodes[node_id]._data['ports'].items():
            shown = sorted(port_rows, key=port_rows.get)
            label = self.nodes[node_id]._lods[lod]['label']
            for index, port in enumerate(shown):
                item = items[port]
                if item.value is _TOTAL_SPAN:
                    bgcolor = item.display_attributes.get("bgcolor") or _BG_SPACE_COLOR
                    label = label.replace(
                        f'<td BORDER="0" BGCOLOR="{bgcolor}" PORT="C1R{port}"></td>',
                        f'<td BORDER="0" PORT="C1R{port}"></td>',
                    )
                    if index != len(shown) - 1:
                        label = _rewrite_cell(label, f'PORT="C0R{port}"', _title_border)
                elif not item.value:
                    label = _rewrite_cell(label, f'PORT="C1R{port}"', _hide_value_box, close="</TD>")
            self.nodes[node_id]._lods[lod]['label'] = label

    def _update_node_from_layer(self, node_id, layer, anchor):
        items = self.nodes[node_id]._data['items']
        if layer in items._maps_by_layer:
            return
        super()._update_node_from_layer(node_id, layer, anchor)
        layer_items = items._maps_by_layer[layer]
        ports = self.nodes[node_id]._data['visited_layer_spec_path_ports'][layer]
        layer_port = ports[Sdf.Path.absoluteRootPath]
        prim_ports = {path: port for path, port in ports.items() if isinstance(path, Sdf.Path) and path.IsPrimPath()}
        is_shown = lambda port: layer_items[port].lod is not None

        def parent_prim(path):  # closest ancestor prim path (skipping variant selections), or the root path
            ancestor = path.GetParentPath()
            while ancestor != Sdf.Path.absoluteRootPath and ancestor not in prim_ports:
                ancestor = ancestor.GetParentPath()
            return ancestor

        # Prims outside the model hierarchy collapse into a "<...>" row, the last one under their closest shown
        # ancestor (or layer), like the end of a list: "Car_1, Car_2, ...".
        collapsed_into = {}  # {hidden prim port: port of its closest shown ancestor or layer}
        for path, port in prim_ports.items():
            ancestor_port = prim_ports.get(parent_prim(path), layer_port)
            if not is_shown(port) and is_shown(ancestor_port):
                collapsed_into[port] = ancestor_port
        dots = {}  # {shown ancestor or layer port: port of its "<...>" row}
        if collapsed_into:
            new_port = count(max(items) + 1)
            dots_items = {}  # {shown ancestor or layer port: its "<...>" row}
            for port, ancestor_port in sorted(collapsed_into.items()):
                if ancestor_port not in dots:
                    dots[ancestor_port] = next(new_port)
                    dots_items[ancestor_port] = _graph._TableItem(_graph._LOD.HIGH, layer_items[port].depth, "<...>", "", self._PRIM_ATTRS)

            def close(ancestor_port):  # the "<...>" row of an ancestor goes right after the rows under it
                if ancestor_port in dots:
                    result[dots[ancestor_port]] = dots_items[ancestor_port]

            result, open_ancestors, prim_rows = {}, [], set(prim_ports.values())  # [(port, depth)] of the prims above
            for port, item in layer_items.items():
                while open_ancestors and item.depth <= open_ancestors[-1][1]:
                    close(open_ancestors.pop()[0])
                result[port] = item
                if port in prim_rows:
                    open_ancestors.append((port, item.depth))
            for ancestor_port, _ in reversed(open_ancestors):
                close(ancestor_port)
            close(layer_port)  # the layer's own "<...>" ends its rows
            layer_items.clear()  # update in place: the node's items chain this same mapping
            layer_items.update(result)

        # Arcs of collapsed prims start from the "<...>" row hiding them.
        unresolved = self.nodes[node_id]._data['dependencies'][_DependencyStatus.UNRESOLVED]
        for path, port in prim_ports.items():
            if port in unresolved and not is_shown(port):
                top = path  # the hidden prim whose parent is shown
                while (top_port := prim_ports[top]) not in collapsed_into:
                    top = parent_prim(top)
                dots_port = dots[collapsed_into[top_port]]
                for dependency_layer, dependencies in unresolved.pop(port).items():
                    unresolved.setdefault(dots_port, {}).setdefault(dependency_layer, []).extend(dependencies)

        layer_items[layer_port] = layer_items.pop(layer_port)  # the layer's name goes below its rows

        # Edges to the default prim land on its row, edges to rows that are never shown land on the layer row.
        if layer.defaultPrim in ports:
            ports[layer.defaultPrim] = prim_ports.get(Sdf.Path(layer.defaultPrim).MakeAbsolutePath(Sdf.Path.absoluteRootPath), layer_port)
        for key, port in ports.items():
            if not is_shown(port):
                ports[key] = layer_port


class _AssetStructureGraphNAS(_AssetStructureGraph, style="NAS"):
    _NODE_BORDER_COLOR = "transparent"  # no outline: the colored rows stand out

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.graph['graph'] = {'rankdir': 'RL'}

    def _find_nodeid_for_dependency(self, anchor_layer, source_node_key, source_port_key, layer, dependency_info):
        asset_path, spec_path, edge_attrs, dependency_type, dependency_lod = dependency_info
        if dependency_type == "subLayers":
            return source_node_key
        if "fragment" in anchor_layer.identifier and "entity" not in asset_path:
            return source_node_key
        try:
            return self._node_by_root_layer[layer]
        except KeyError:
            return None

    def _attributes(self, obj):
        if isinstance(obj, Sdf.Layer):
            if "entity" in obj.identifier:
                id_parts = pathlib.Path(obj.identifier.split("entity/")[-1]).parts
                if len(id_parts) > 2:
                    # domain layer
                    return {'bgcolor': "#FCDFD6"}
                else:
                    return {'bgcolor': "#F04F19", 'fontcolor': "#FFFFFF"}
            elif "fragment" in obj.identifier:
                id_parts = pathlib.Path(obj.identifier.split("fragment/")[-1]).parts
                if len(id_parts)<5:
                    return {'bgcolor': "#41A4C5", 'fontcolor': "#FFFFFF"}
                else:
                    return {'bgcolor': "#DDEFF5"}
            else:
                return {}

        return {}

    def _lod_for_item(self, spec, info, anchor):
        if isinstance(spec, Sdf.Layer):
            return _graph._LOD.LOW if spec == anchor else _graph._LOD.MID
        return _graph._LOD.HIGH


class _AssetStructureGraphNVidia(_AssetStructureGraph, style="NVidia"):
    BG_CELL_ATTRS = {"bgcolor": _BG_CELL_COLOR, "fontcolor": "#8F8F8F"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._prims_with_arcs = {}  # {(layer, prim path): bool}

    def _attributes(self, spec):
        NVIDIA_GREEN = "#76B900"
        WHITE_BG = _BG_CELL_COLOR
        if isinstance(spec, Sdf.PrimSpec):
            return {'bgcolor': NVIDIA_GREEN, 'fontcolor': WHITE_BG}
        return {}

    def _lod_for_item(self, obj, info, anchor):
        """At mid detail, show only the prims with references or payloads and their ancestors."""
        lod = super()._lod_for_item(obj, info, anchor)
        if lod == _graph._LOD.MID and isinstance(obj, Sdf.PrimSpec) and obj != obj.layer.pseudoRoot and not self._has_arcs(obj):
            return _graph._LOD.HIGH
        return lod

    def _has_arcs(self, spec):
        """Whether a prim spec or any of its descendants (variants included) has references or payloads."""
        key = (spec.layer, spec.path)
        if (has_arcs := self._prims_with_arcs.get(key)) is None:
            has_arcs = self._prims_with_arcs[key] = (
                spec.hasReferences or spec.hasPayloads or any(map(self._has_arcs, _child_prims(spec)))
            )
        return has_arcs


_ARC_KEYS = {"subLayers": "subLayers", Sdf.ReferenceListOp: "references", Sdf.PayloadListOp: "payload"}  # display order


def _has_asset_identity(spec):
    return bool({"identifier", "name"}.intersection(spec.assetInfo))  # Usd.ModelAPI asset info


def _child_prims(spec):
    yield from spec.nameChildren
    for variant_set in spec.variantSets.values():
        for variant in variant_set.variants.values():
            yield from variant.primSpec.nameChildren


def _launch_asset_structure_browser(root_layer, parent, resolver_context, recursive=False, style=""):
    widget = _AssetStructureBrowser(root_layer, resolver_context, recursive=recursive, style=style, parent=parent)
    widget.show()
    return widget


class _AssetStructureGraphView(_graph.GraphView):
    def keyPressEvent(self, event):
        if event.key() == QtCore.Qt.Key_X:
            self._expand_dependencies(False)
            event.accept()
        else:
            super().keyPressEvent(event)

    def _expand_dependencies(self, recursive):
        with _core.wait():
            selection = set(self.scene().selectedItems())
            selection_keys = set(k for k, v in self._nodes_map.items() if v in selection)
            if selection_keys:
                updated_nodes = self._graph._expand_dependencies(selection_keys, recursive=recursive)
                if recursive:
                    selection_keys.update(updated_nodes)
                if not updated_nodes:
                    _logger.info("Nothing new to view")
                    return
                next_to_view = set(self._viewing) | selection_keys | updated_nodes
                self.view(next_to_view)

    def _set_lod(self, lod):
        selection = set(self.scene().selectedItems())
        selection_keys = set(k for k, v in self._nodes_map.items() if v in selection)
        if selection_keys:
            self.setLOD(selection_keys, lod)
            for node_id in selection_keys:
                self._nodes_map[node_id].setSelected(True)

    def _export_svg(self):
        _graph._GraphSVGViewer._subgraph_dot_path.cache_clear()
        error, dot_path = _graph._GraphSVGViewer._subgraph_dot_path(self, self._viewing)
        if error:
            raise RuntimeError(error)
        error, svg_fp = _graph._dot_2_svg(dot_path)
        if error:
            raise RuntimeError(error)
        _logger.info(f"Exported to {svg_fp}")


class _AssetStructureBrowser(QtWidgets.QDialog):
    def __init__(self, root_layer, resolver_context, recursive=False, style="", parent=None):
        """``style`` is the name a graph class registered with (see ``_AssetStructureGraph.__init_subclass__``),
        the first registered one when empty."""
        super().__init__(parent)
        self.setWindowTitle("Asset Structure Diagram")
        self._root_layer, self._resolver_context = root_layer, resolver_context

        self._view = view = _AssetStructureGraphView(parent=self)
        view.setMinimumWidth(150)
        self.setFocusProxy(view)

        controls = QtWidgets.QHBoxLayout()
        self._styles = styles = QtWidgets.QComboBox()
        styles.addItems(_AssetStructureGraph._styles)
        styles.setCurrentText(style := style or styles.itemText(0))
        controls.addWidget(styles)
        for text, lod in ("─", _graph._LOD.LOW), ("═", _graph._LOD.MID), ("⩩", _graph._LOD.HIGH):
            button = QtWidgets.QPushButton(text)
            button.clicked.connect(partial(view._set_lod, lod))
            controls.addWidget(button)
        controls.addStretch()
        for text, expand_recursively in ("Expand Next Dependencies", False), ("Expand All Dependencies", True):
            button = QtWidgets.QPushButton(text)
            button.clicked.connect(partial(view._expand_dependencies, recursive=expand_recursively))
            controls.addWidget(button)
        controls.addStretch()
        export_svg_btn = QtWidgets.QPushButton("Export SVG")
        export_svg_btn.clicked.connect(view._export_svg)
        controls.addWidget(export_svg_btn)

        layout = QtWidgets.QVBoxLayout()
        layout.addLayout(controls)
        layout.addWidget(view)
        self.setLayout(layout)
        self._show_style(style, recursive=recursive)  # unknown styles raise a KeyError
        styles.currentTextChanged.connect(self._switch_style)

    @property
    def _graph(self):
        return self._view._graph

    def _show_style(self, style, *, recursive=False, layers=frozenset()):
        """View the root layer with a style. Nodes holding any of ``layers`` are expanded and viewed as well."""
        graph = _AssetStructureGraph._styles[style](resolver_context=self._resolver_context)
        root_node = graph._add_node_from_layer(self._root_layer)
        graph._prepare_for_display(root_node)
        to_view = {root_node}
        if recursive:
            to_view.update(graph._expand_dependencies([root_node], recursive=True))
        node_layers = lambda node: graph.nodes[node]._data['items']._maps_by_layer
        holds_layers = lambda node: not layers.isdisjoint(node_layers(node))
        all_shown = lambda: layers <= set(chain.from_iterable(map(node_layers, to_view)))
        to_expand = {root_node}
        # expand until every layer is shown, not further: an expanded node can hold more layers (e.g. its sublayers)
        while (to_expand := set(filter(holds_layers, to_expand))) and not all_shown():
            to_expand = set(graph._expand_dependencies(to_expand)) - to_view
            to_view.update(filter(holds_layers, to_expand))
        self._view._graph = graph
        self._view.view(to_view)

    def _switch_style(self, style):
        """Keep showing the same layers: each style groups them into nodes in its own way."""
        graph = self._graph
        lod_by_layer = {
            layer: graph.nodes[node].lod
            for node in self._view._viewing
            for layer in graph.nodes[node]._data['items']._maps_by_layer
        }
        with _core.wait():
            self._show_style(style, layers=frozenset(lod_by_layer))
            nodes_by_lod = {}
            root_by_node = {node: layer for layer, node in self._graph._node_by_root_layer.items()}
            for node in self._view._viewing:
                layers = self._graph.nodes[node]._data['items']._maps_by_layer
                lod = lod_by_layer.get(root_by_node[node])
                if lod is None:
                    lod = next((lod_by_layer[layer] for layer in layers if layer in lod_by_layer), None)
                if lod is not None:
                    nodes_by_lod.setdefault(lod, []).append(node)
            for lod, nodes in nodes_by_lod.items():
                self._view.setLOD(nodes, lod)


if __name__ == "__main__":
    # python -X utf8 -m grill.views._diagrams path/to/layer.usda (utf8 for unicode characters in diagrams)
    import sys
    app = QtWidgets.QApplication([])
    path = sys.argv[1]
    _launch_asset_structure_browser(Sdf.Layer.FindOrOpen(path), None, Ar.GetResolver().CreateDefaultContextForAsset(path))
    app.exec()
