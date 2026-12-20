Asset Structure
---------------

From a given root :ref:`glossary:layer`, explore its asset structure as a dependency graph: nodes display the contents of one or more layers, and edges are the :ref:`glossary:composition arcs` between them.

Three asset structure styles are provided: one loosely inspired by `OpenUSD's <https://openusd.org/dev/api/_usd__page__scenegraph_instancing.html>`__ instancing diagrams, `NAS's <https://digitalproductionexamplelibrary.github.io/ALab/documentation/>`__ "entities and fragments", and `NVidia's <https://docs.omniverse.nvidia.com/usd/latest/learn-openusd/independent/modularity-guide/practical-examples.html>`__ practical examples of scalable asset structures. It's also possible to register custom styles.

Open it from the ``Layer Stack`` / ``Composition`` context menu in ``USDView`` or from the ``Grill`` menu in ``Maya``.
The example below inspects ``lab_inspiration01`` from `NAS's USD ALab`_:

.. tab:: OpenUSD

    .. image:: images/asset_structure_openusd.gif

.. tab:: NAS

    .. image:: images/asset_structure_nas.gif

.. tab:: NVidia

    .. image:: images/asset_structure_nvidia.gif

- Switch between registered styles in the top left drop down. Active layers stay in view.
- ``1`` / ``2`` / ``3`` or ``─`` / ``═`` / ``⩩``: show the selected nodes at low, mid or high detail.
- ``X`` or ``Expand Next Dependencies``: add the layers the selected nodes depend on. ``Expand All Dependencies``: add them recursively.
- ``F``: frame the selection, or everything if nothing is selected.
- ``Ctrl`` + wheel: zoom. Wheel, ``Alt`` + wheel or middle-drag: pan. ``Alt`` + drag: move a node.
- ``Export SVG``: save the nodes in view as an SVG file.

An asset structure style decides which layers belong to what node based on their identifier and contents, as well as what each level of detail should display.

.. _NAS's USD ALab: https://animallogic.com/usd-alab
