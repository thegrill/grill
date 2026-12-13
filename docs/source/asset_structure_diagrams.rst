Asset Structure Diagrams
------------------------

From a given :ref:`glossary:layer`, draw how an asset is structured: every node is a :ref:`glossary:layer` with its contents, and edges are the sublayers, references and payloads between them.

Open it from the ``Layer Stack`` / ``Composition`` context menu in USDView (``Inspect Asset Structure``) or from the Grill menu in Maya (``Asset Structure Viewer``).

Facilities can provide their own diagram style (grouping of layers, colors and level of detail). The examples below are two such styles inspecting ``chemistry_bottle01`` from `Animal Logic's USD ALab`_:

.. tab:: NAS

    .. image:: images/asset_structure_nas.gif

.. tab:: NVidia

    .. image:: images/asset_structure_nvidia.gif

- ``Expand Next Dependencies`` (or ``X``) adds the layers the selected ones depend on. ``Expand All Dependencies`` does it recursively.
- ``1`` / ``2`` / ``3`` (or the buttons on the top left) switch the selected layers between low (layers only), mid (plus prims with composition arcs) and high (all contents) detail.
- ``F`` frames the selection, ``Ctrl`` + mouse wheel zooms and ``Alt`` + drag moves layers.

.. _Animal Logic's USD ALab: https://animallogic.com/usd-alab
