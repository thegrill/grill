Asset Structure
---------------

From a given :ref:`glossary:layer`, draw how an asset is structured: nodes hold the contents of one or more layers, and edges are the sublayers, references and payloads between them.

Open it from the ``Layer Stack`` / ``Composition`` context menu in USDView or from the Grill menu in Maya.

A diagram style can decide which layers belong to what node based on their identifier and contents, as well as what each level of detail should display. Switch between styles from the drop-down on the top left.

The examples below are styles inspecting ``lab_inspiration01`` from `Animal Logic's USD ALab`_:

.. tab:: OpenUSD

    .. image:: images/asset_structure_openusd.gif

.. tab:: NAS

    .. image:: images/asset_structure_nas.gif

.. tab:: NVidia

    .. image:: images/asset_structure_nvidia.gif

- ``Expand Next Dependencies`` (or ``X``) adds the layers the selected ones depend on. ``Expand All Dependencies`` does it recursively.
- ``1`` / ``2`` / ``3`` (or the buttons on the top left) switch the selected nodes between low, mid and high detail. Sibling prims that look the same (same type, kind, composition arcs and children, whatever their names) share one row that counts them, e.g. ``Barrel_0 ×2``.
- ``F`` frames the selection, ``Ctrl`` + mouse wheel zooms and ``Alt`` + drag moves nodes.

.. _Animal Logic's USD ALab: https://animallogic.com/usd-alab
