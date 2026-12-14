Asset Structure Diagrams
------------------------

From a given :ref:`glossary:layer`, draw how an asset is structured: every node is a :ref:`glossary:layer` with its contents, and edges are the sublayers, references and payloads between them.

Open it from the ``Layer Stack`` / ``Composition`` context menu in USDView (``Inspect Asset Structure``) or from the Grill menu in Maya (``Asset Structure Viewer``).

Facilities can provide their own diagram style (grouping of layers, colors and level of detail). The examples below are styles inspecting ``chemistry_bottle01`` from `Animal Logic's USD ALab`_ and a parking lot like the one in `OpenUSD's instancing docs`_:

.. tab:: NAS

    .. image:: images/asset_structure_nas.gif

.. tab:: NVidia

    .. image:: images/asset_structure_nvidia.gif

.. tab:: OpenUSD

    Every node is an asset: a layer starts a new node when the prim it brings in is a model (by its ``kind`` or asset info), other layers merge into the node that brought them in. Mid detail counts each asset's arcs by type, high detail shows the model hierarchy and collapses other prims into ``<...>``.

    .. image:: images/asset_structure_openusd.gif

- ``Expand Next Dependencies`` (or ``X``) adds the layers the selected ones depend on. ``Expand All Dependencies`` does it recursively.
- ``1`` / ``2`` / ``3`` (or the buttons on the top left) switch the selected layers between low (layers only), mid (plus prims with composition arcs) and high (all contents) detail.
- ``F`` frames the selection, ``Ctrl`` + mouse wheel zooms and ``Alt`` + drag moves layers.

.. _Animal Logic's USD ALab: https://animallogic.com/usd-alab
.. _OpenUSD's instancing docs: https://openusd.org/release/api/_usd__page__scenegraph_instancing.html
