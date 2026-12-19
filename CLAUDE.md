# CLAUDE.md

Project overview, install and user docs: `README.md` and `docs/source/`.

## Rules

- `grill` is a namespace package shared with `grill-names` (`grill.names`, `grill.tokens`): never add `grill/__init__.py`.
- Module namespace hierarchy is `grill.usd` → `grill.cook` → `grill.views`; lower modules never import higher ones.
- `grill.cook` and the creation widgets need the optional `[create]` extra; everything else must work without it.
- Support Python 3.10+, usd-core 23.2+ and PySide2/PySide6 (see the CI matrix).
- Import Qt only via `grill/views/_qt.py`; missing `QtCharts` and `QtWebEngine` must be handled gracefully.

## Environments and commands

PyPI's `usd-core` has no USDView, so there are two environments (cloud sessions have both ready):

- `.venv`: matches CI (`pip install -e ".[full,create,docs]" pytest pytest-cov`). Use it for tests and docs.
- `/opt/grill-usd`: full OpenUSD from conda-forge (`environment.yml`), with usdview, sdffilter and usdrecord.
  Its PySide6 lacks QtWebEngine and QtCharts.

When a session also has `chrizzFTD/OpenUSD`, `/opt/usd-dev` (`environment-usd-dev.yml`, Python 3.15) holds OpenUSD's
build dependencies but no OpenUSD: build it from `../OpenUSD` into that prefix on request (about 45 min; steps in
OpenUSD's `CLAUDE.md`), then `pip install --no-deps -e .` there to test grill against it.

Cloud sessions also have test assets in `/opt/grill-assets`: `Kitchen_set/Kitchen_set.usd` and
`ALab/ALab/entry.usda` (no `.exr` textures). ALab's bounds include a sky dome, so view it through
`/root/camera01/GEO/renderCam_hrc/renderCam_buffer/renderCam_srt/renderCam`.

```bash
.venv/bin/python -m pytest                    # usdview tests skip here
/opt/grill-usd/bin/python -m pytest           # includes tests/test_usdview.py
.venv/bin/python -m sphinx -b html -j auto docs/source docs/build
```

## Visual QC

For UI or docs changes, capture before and after screenshots and inspect them.

```bash
.venv/bin/python docs/graph_views_snapshot.py  # see its docstring for options
```

`graph_views_snapshot.py` writes the graph view images in `docs/source/images/` from ALab. After changing those views,
re-run it and commit the updated images so the docs show the current GUI.

To check built docs pages (tabs, image comparisons), script Playwright from `.venv`.

## Gotchas

- On free-threaded Python (3.15t, OpenUSD's CLAUDE.md has the build), importing `pxr` re-enables the GIL
  with a `RuntimeWarning`, which `filterwarnings = error` turns into a collection error. Run the Qt-free tests
  with `PYTHON_GIL=1` (or `PYTHON_GIL=0` to stress the bindings) and `--noconftest`, since `tests/conftest.py`
  imports Qt: `PYTHON_GIL=1 python -m pytest --noconftest tests/test_usd.py tests/test_cook.py`.
  OpenUSD built with `-DPXR_ENABLE_PYTHON_FREE_THREADING=ON` (fork branch `claude/python-3.15t-nogil`) keeps
  the GIL off and needs no `PYTHON_GIL`.
- Free-threaded with usdview and Qt: OpenUSD's `claude/python-3.15t-imaging` builds imaging and usdview into
  `/opt/usd-ft-img` (steps in OpenUSD's `CLAUDE.md`), with PySide6 from the free-threaded preview wheels
  (`ctismer/pyside6-freethreading`, 6.12.1a4). All 33 tests pass, `tests/test_usdview.py` included, with no
  `PYTHON_GIL` and the GIL still off afterwards:
  `QTWEBENGINE_DISABLE_SANDBOX=1 xvfb-run -a /opt/usd-ft-img/bin/python -m pytest`.
  That preview has QtCharts but no QtWebEngine (its WebEngine wheel holds only translations), so the graph
  views use the `GRILL_SVG_VIEW_AS_PIXMAP` fallback from `tests/conftest.py`.
- Don't run the tests with `python -W error`: pyparsing enables its diagnostics whenever `sys.warnoptions`
  is set, and pydot's grammar then raises `PyparsingDiagnosticWarning` inside Qt slots, so the usdview tests
  fail. `filterwarnings = error` already makes warnings errors.
- When run as root, QtWebEngine kills the process without a traceback unless `QTWEBENGINE_DISABLE_SANDBOX=1`
  is set. `tests/conftest.py` and `graph_views_snapshot.py` set it; ad-hoc scripts must too.
- Editable installs skip `grill.pth`, so usdview won't find the Grill plugin unless `PXR_PLUGINPATH_NAME`
  includes `grill/resources/usd/plugInfo.json`.
- The docs build has about 170 baseline warnings (doxylink can't parse USD's C++ tag file): compare the count
  before and after a change.
