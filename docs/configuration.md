# Configuration

## Settings (in the app)

Saved in `/data/settings.json`. Changing them re-checks the open model.

| Setting | Default | |
|---|---|---|
| Magnet pocket diameter | 6.25 mm | For 6 mm magnets, 0.25 mm clearance |
| Magnet pocket height | 6.25 mm | |
| Floor under the magnets | 1.2 mm | Pocket bottom above the bed |
| Magnet spacing | 10 mm | Centre to centre, across the width |
| Chip pocket diameter | 4.5 mm | |
| Chip pocket height | 12 mm | |
| Smallest chip-to-magnet gap | 12 mm | Magnet tops to chip bottom |
| Largest chip-to-magnet gap | 15 mm | |
| Farthest the chip may move sideways | 15 mm | From the midpoint of the magnets |
| Wall to aim for | 1.2 mm | |
| Thinnest wall to accept | 0.8 mm | Accepted with a warning |
| Layer height | 0.2 mm | For the pause list |
| First layer height | 0.2 mm | |
| Keep the file's own coordinates | off | Otherwise the figure is set on the bed, centred |
| Keep uploaded models for | 14 days | 0 keeps them forever |
| Largest upload | 200 MB | |
| Most triangles to read | 6,000,000 | |

## Container variables

Only what the container needs before the app can start.

| Variable | Default | |
|---|---|---|
| `PORT` | `8440` | Port the server listens on |
| `PUID` / `PGID` | `99` / `100` | Owner of `/data`. The container starts as root only to fix that folder's ownership, then drops to this user |
| `TZ` | `America/New_York` | |
| `UMASK` | `022` | |
| `SOUNDPOST_DATA` | `/data` | Where everything is kept |
| `SOUNDPOST_JOB_TIMEOUT` | `900` | Seconds before a stuck model is stopped |

## Data

`/data/settings.json` and one folder per uploaded model under `/data/models/` (the upload, the
result and the exports). Delete any of it freely; nothing else depends on it.

## Memory and time

A figure of 100,000 to 300,000 triangles takes a few seconds and a few hundred megabytes. A
million triangles takes about ten seconds and under 2 GB. The work runs in its own process: a
model that is too big or too slow is stopped and reported, and the server carries on.
