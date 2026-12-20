Asset Structure
---------------

From a given :ref:`glossary:layer`, draw how an asset is structured: nodes hold the contents of one or more layers, and edges are the sublayers, references and payloads between them.

Open it from the ``Layer Stack`` / ``Composition`` context menu in USDView or from the Grill menu in Maya.

A diagram style can decide which layers belong to what node based on their identifier and contents, as well as what each level of detail should display.

The examples below are styles inspecting ``lab_inspiration01`` from `Animal Logic's USD ALab`_:

.. tab:: OpenUSD

    .. image:: images/asset_structure_openusd.gif

.. tab:: NAS

    .. image:: images/asset_structure_nas.gif

.. tab:: NVidia

    .. image:: images/asset_structure_nvidia.gif

- Style drop-down (top left): switch styles. The same layers stay in view.
- ``1`` / ``2`` / ``3`` or ``─`` / ``═`` / ``⩩``: show the selected nodes at low, mid or high detail.
- ``X`` or ``Expand Next Dependencies``: add the layers the selected nodes depend on. ``Expand All Dependencies``: add them recursively.
- ``F``: frame the selection, or everything if nothing is selected.
- ``Ctrl`` + wheel: zoom. Wheel, ``Alt`` + wheel or middle-drag: pan. ``Alt`` + drag: move a node.
- ``Export SVG``: save the nodes in view as an SVG file.

Sibling prims with the same type, kind, composition arcs and children share one row that counts them, whatever their names, e.g. ``Barrel_0 ×2``.

.. _Animal Logic's USD ALab: https://animallogic.com/usd-alab
