# Development

Python 3.12 or newer.

```sh
pip install -r requirements-dev.txt
python -m playwright install chromium
SOUNDPOST_DATA=./data python -m soundpost      # http://127.0.0.1:8440
python -m pytest tests -q
```

## Layout

| Path | |
|---|---|
| `soundpost/engine/` | The geometry. Knows nothing about HTTP or disk |
| `soundpost/engine/pipeline.py` | `prepare()` then `analyze()`: the whole job |
| `soundpost/engine/placement.py` | Where the pockets go, and what size would fit |
| `soundpost/engine/measure.py` | Exact walls |
| `soundpost/engine/field.py` | The thickness field |
| `soundpost/engine/repair.py`, `solid.py` | From triangle soup to one solid |
| `soundpost/worker.py` | The engine's own process, with a queue and a watchdog |
| `soundpost/app.py`, `store.py` | The server and what it keeps in `/data` |
| `soundpost/static/` | The web app. Plain JavaScript, no build step |
| `soundpost/demo.py` | The two made-up demo figures |
| `tests/` | Engine, loaders, repair, API, and the real UI in a browser at desktop and phone sizes |

## Tests

Every test model is built from primitives in `tests/conftest.py`; there are no fixture files.
The engine tests state the spec: if a rule in [how-it-works.md](how-it-works.md) changes, a test
there changes with it.

## Screenshots

With the server running:

```sh
python scripts/screenshots.py http://127.0.0.1:8440
```

It loads the two demo figures and writes `docs/screenshots/desktop-*.jpg` and `mobile-*.jpg`.
Retake them after any visible change.

## Icons

`icon.svg` is the source. `python scripts/make_icons.py` renders `icon.png` and the web app's
icons from it.

## Vendored code

`soundpost/static/vendor/` holds three.js r170 and its OrbitControls, with one line changed in
OrbitControls (it imports `./three.module.min.js` instead of the bare name `three`, so no import
map is needed and the content security policy can stay strict).

## Releases

Bump `VERSION`, add the `## vX.Y.Z` section to `CHANGELOG.md`, push to `main`. CI tests, builds
and publishes the image, then makes the tag and the GitHub release. Nothing runs on an ordinary
push.
