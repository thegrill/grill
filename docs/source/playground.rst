Playground
==========

Try ``grill`` and USD APIs on the interactive console below. USD Python bindings come from the experimental `grill-usd-core <https://pypi.org/project/grill-usd-core/>`_ WASM build.

.. py-repl::
   :packages: :project:,grill-usd-core==26.11,grill-names>=2.6.0
   :repl-title: Grill Playground
   :no-banner:

   >>> from grill import cook, names
   >>> import tempfile
   >>> from pathlib import Path
   >>> cook.Repository.set(Path(tempfile.mkdtemp()))
   >>> stage = cook.fetch_stage(cook.UsdAsset.get_anonymous())
   >>> character = cook.define_taxon(stage, "Character")
   >>> character
   >>> hero = cook.create_unit(character, "Hero01", label="Hero 01")
