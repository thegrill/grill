# CLAUDE.md

Project overview, install and user docs: `README.md` and `docs/source/`. This file covers only what
isn't written down elsewhere.

## Rules

- `grill` is a namespace package shared with `grill-names` (`grill.names`, `grill.tokens`): never add `grill/__init__.py`.
- Layering is `grill.usd` → `grill.cook` → `grill.views`; lower layers never import higher ones.
- `grill.cook` and the creation widgets need the optional `[create]` extra; everything else must work without it.
- Support Python 3.10+, usd-core 23.2+ and PySide2/PySide6 (see the CI matrix). Import Qt only via
  `grill/views/_qt.py`; `QtCharts` and `QtWebEngine` may be missing, so degrade gracefully.
- Tests are `unittest.TestCase` classes run by pytest. Never write into `tests/mini_test_bed/`, and restore any
  module-level state a test changes.

## Environments and commands

PyPI's `usd-core` has no USDView, so there are two environments (cloud sessions have both ready):

- `.venv`: matches CI (`pip install -e ".[full,create,docs,test]"`). Use it for tests and docs.
- `/opt/grill-usd`: full OpenUSD from conda-forge (`environment.yml`), with usdview, sdffilter and usdrecord.
  Its PySide6 lacks QtWebEngine and QtCharts.

Cloud sessions also have test assets in `/opt/grill-assets`: `Kitchen_set/Kitchen_set.usd` and
`ALab/ALab/entry.usda` (no `.exr` textures). ALab's bounds include a sky dome, so view it through
`/root/camera01/GEO/renderCam_hrc/renderCam_buffer/renderCam_srt/renderCam`.

```bash
.venv/bin/python -m pytest                    # usdview tests skip here
/opt/grill-usd/bin/python -m pytest           # includes tests/test_usdview.py
.venv/bin/python -m sphinx -b html -j auto docs/source docs/build
```

## Visual QC

For UI or docs changes, capture before and after and inspect the PNGs (written to `qc_snapshots/`).
See each tool's docstring for options.

```bash
/opt/grill-usd/bin/python docs/usdview_snapshot.py <stage.usda> --select <prim> --menu "Prim Composition"
.venv/bin/python docs/docs_snapshot.py --build api.html
.venv/bin/python docs/graph_views_snapshot.py
```

`graph_views_snapshot.py` writes the graph view images in `docs/source/images/` from ALab. After changing those views,
re-run it and commit the updated images so the docs show the current GUI.

## Gotchas

- When run as root, QtWebEngine kills the process without a traceback unless `QTWEBENGINE_DISABLE_SANDBOX=1`
  is set. `tests/conftest.py` and the tools set it; ad-hoc scripts must too.
- Editable installs skip `grill.pth`, so usdview won't find the Grill plugin unless `PXR_PLUGINPATH_NAME`
  includes `grill/resources/usd/plugInfo.json`.
- The docs build has about 170 baseline warnings (doxylink can't parse USD's C++ tag file): compare the count
  before and after a change.
