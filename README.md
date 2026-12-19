<p align="center"><img src="icon.png" width="112" alt=""></p>
<h1 align="center">Soundpost</h1>

<p align="center">
Turns a 3D figure into a printable custom Tonie: it adds the two magnet pockets and the chip pocket,<br>
checks every wall, and tells you exactly what to change when a model can't take them.
</p>

![A figure in x-ray view with its three pockets, marked ready to print](docs/screenshots/desktop-ready.jpg)

A soundpost is the small dowel that stands upright, hidden, inside a violin and gives it its voice.
The chip pocket is the same thing for a figure.

## What it does

**Makes the pockets**
- Reads STL, 3MF (including Bambu Studio, OrcaSlicer and PrusaSlicer project files) and OBJ.
- Adds three sealed pockets, closed on every side, for parts you drop in during a print pause:
  two for 6 × 6 mm magnets in the base and one for the chip above them.
- Finds the best spot for the chip by measuring the whole figure, not by guessing: over the magnets
  if the walls allow it, sideways if not, higher if it must. [How it decides](docs/how-it-works.md).

**Checks the work**
- Measures the real wall around every pocket, in every direction, on the mesh you will print.
- Proves the result on the finished mesh: watertight, exactly three new sealed cavities, and the
  volume removed equals the three pockets. A pocket that touched a surface can't pass.

**Says what's wrong, and what to do**
- Broken meshes: holes, shared edges, inside-out faces, with the place marked on the model.
  It repairs what can be repaired without changing the shape, and says what it did.
- Models that can't work as they are: no flat base, standing on feet, hollow, lying on their side,
  drawn in inches.
- Pockets that don't fit, with the numbers: *"the figure is only 5.9 mm thick front to back; the
  pocket needs 6.1 mm for 0.8 mm walls, or 6.9 mm for 1.2 mm"*, and the smallest size that would
  fit, as a button. [Every check and its fix](docs/checks.md).

**Hands you what you need to print**
- The figure as STL and 3MF, the pockets on their own, and a plain-text report: the centre of each
  pocket, the chip-to-magnet gap, the thinnest wall around each, and which layers to pause at.
  [Printing with pauses](docs/printing.md).

## Screenshots

| Pockets, pause layers and sections | A figure that's too thin |
|---|---|
| ![Cutaway view with the pocket table](docs/screenshots/desktop-pockets.jpg) | ![The chip doesn't fit, with the reason and two sizes that would](docs/screenshots/desktop-problem.jpg) |

| Start | Ready | Problem | Setup |
|---|---|---|---|
| ![Start screen on a phone](docs/screenshots/mobile-start.jpg) | ![Ready to print on a phone](docs/screenshots/mobile-ready.jpg) | ![A problem explained on a phone](docs/screenshots/mobile-problem.jpg) | ![Turning and sizing on a phone](docs/screenshots/mobile-setup.jpg) |

## Install on Unraid

1. In the Docker tab choose **Add Container**, and in **Template** paste
   `https://raw.githubusercontent.com/au12/Soundpost/main/unraid/soundpost.xml`
   (or copy [`unraid/soundpost.xml`](unraid/soundpost.xml) to
   `/boot/config/plugins/dockerMan/templates-user/`).
2. Apply. The web page is at `http://<server>:8440/`.

The template works untouched: port 8440, data in `/mnt/user/appdata/soundpost`.

## Docker

```sh
docker run -d --name soundpost -p 8440:8440 -v ./data:/data \
  -e PUID=1000 -e PGID=1000 --security-opt no-new-privileges:true \
  ghcr.io/au12/soundpost:latest
```

Or use [`docker-compose.yml`](docker-compose.yml). Images are built for `linux/amd64` and
`linux/arm64`.

## Settings

Everything about the pockets is a setting in the app (**Settings**, top right), saved in `/data`:
pocket sizes, the floor under the magnets, the gap range, the wall to aim for and the thinnest wall
to accept, and your layer height for the pause list. The defaults are the spec the app was built
for. [All settings and the container's variables](docs/configuration.md).

## Reverse proxy and security

Soundpost has no sign-in. It is meant for your home network. If you publish it through Nginx
Proxy Manager, put an **Access List** on the proxy host. It needs no WebSockets and works under
its own subdomain. [More](docs/security.md).

## Limits

- **Meshes only, for now.** STEP in and out is next on the [roadmap](ROADMAP.md).
- **It reports problems with the model; it doesn't fix the model's shape.** Flattening a base,
  adding a base disc and rebuilding badly broken meshes are planned, not built.
- **Paint and colour data in slicer projects isn't carried over.** The export is plain geometry.
- **Uniform layer height is assumed** for the pause list.
- **Not tried on a real printer or a real Toniebox yet.** The geometry is checked hard; whether a
  given chip position reads well on the box is something only a print can show.

## Credits

Built on [Manifold](https://github.com/elalish/manifold) for solid geometry,
[NumPy](https://numpy.org) and [SciPy](https://scipy.org) for the thickness field,
[FastAPI](https://fastapi.tiangolo.com) for the server and [three.js](https://threejs.org) for the
3D view. Their licences are in [docs/credits.md](docs/credits.md).

Soundpost is not affiliated with or endorsed by tonies GmbH. "Tonie" and "Toniebox" are their
trademarks, used here only to say what the pockets are for.

## More

- [How it works](docs/how-it-works.md): the placement rules and how walls are measured
- [Checks](docs/checks.md): every finding, what it means and what to do
- [Printing](docs/printing.md): pauses, parts and slicer notes
- [Configuration](docs/configuration.md): settings and container variables
- [Security](docs/security.md)
- [Troubleshooting](docs/troubleshooting.md)
- [Development](docs/development.md): running, testing, retaking screenshots
- [Changelog](CHANGELOG.md) and [Roadmap](ROADMAP.md)

MIT licensed. See [LICENSE](LICENSE).
