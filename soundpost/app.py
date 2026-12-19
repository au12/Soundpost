"""The web server: a thin layer over the store and the job queue."""
from __future__ import annotations

import os
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response

from . import __version__
from .demo import DEMOS, demo_bytes
from .engine.frame import DOWNS, YAWS
from .engine.loader import SUPPORTED
from .engine.spec import SpecError
from .store import Store, safe_name
from .worker import Jobs

STATIC = Path(__file__).resolve().parent / "static"
DOWNLOADS = {
    "stl": ("figure.stl", "model/stl", "{stem}-tonie.stl"),
    "3mf": ("figure.3mf", "model/3mf", "{stem}-tonie.3mf"),
    "pockets": ("pockets.stl", "model/stl", "{stem}-pockets.stl"),
    "report": ("report.txt", "text/plain; charset=utf-8", "{stem}-report.txt"),
}
CSP = (
    "default-src 'self'; img-src 'self' data: blob:; style-src 'self'; script-src 'self'; "
    "connect-src 'self'; worker-src 'self'; object-src 'none'; base-uri 'self'; frame-ancestors 'self'"
)
_TYPES = {
    ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8",
    ".html": "text/html; charset=utf-8", ".svg": "image/svg+xml", ".png": "image/png",
    ".webmanifest": "application/manifest+json", ".json": "application/json", ".ico": "image/x-icon",
    ".woff2": "font/woff2",
}


def create_app(data_dir: str | None = None) -> FastAPI:
    store = Store(data_dir or os.environ.get("SOUNDPOST_DATA", "/data"))

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        store.purge_old()
        app.state.jobs = Jobs()
        try:
            yield
        finally:
            app.state.jobs.close()

    app = FastAPI(title="Soundpost", version=__version__, lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.store = store
    last_purge = {"t": time.time()}

    @app.middleware("http")
    async def headers(request: Request, call_next):
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        response.headers.setdefault("Content-Security-Policy", CSP)
        return response

    def jobs() -> Jobs:
        return app.state.jobs

    def problem(status: int, message: str, **extra) -> JSONResponse:
        return JSONResponse({"error": message, **extra}, status_code=status)

    def task_for(mid: str, setup: dict | None) -> dict:
        meta = store.meta(mid)
        d = store.dir(mid)
        return {
            "model": mid, "dir": str(d), "source": meta["source"], "name": meta["name"], "setup": setup,
            "spec": store.spec().to_dict(), "max_triangles": store.app_settings()["max_triangles"],
        }

    # ---- health and settings ---------------------------------------------
    @app.get("/api/health")
    def health():
        return {"ok": True, "version": __version__}

    @app.get("/api/settings")
    def get_settings():
        return store.settings_payload()

    @app.put("/api/settings")
    async def put_settings(request: Request):
        try:
            body = await request.json()
            if not isinstance(body, dict):
                raise ValueError("Expected an object.")
            return store.save_settings(body)
        except SpecError as e:
            return problem(422, "Some settings are out of range.", problems=e.problems)
        except ValueError as e:
            return problem(422, str(e), problems=getattr(e, "problems", {}))

    # ---- models -----------------------------------------------------------
    async def _save_upload(upload: UploadFile) -> tuple[str, int] | JSONResponse:
        name = safe_name(upload.filename or "model")
        ext = "." + name.rsplit(".", 1)[-1].lower() if "." in name else ""
        if ext not in SUPPORTED:
            return problem(
                415, f"Soundpost reads STL, 3MF and OBJ files; this one is '{ext or 'unknown'}'.",
                fix="Export the model as STL or 3MF and upload that.",
            )
        limit = store.app_settings()["max_upload_mb"] * 1024 * 1024
        mid, d, source = store.new_model(name)
        size = 0
        try:
            with source.open("wb") as f:
                while chunk := await upload.read(1 << 20):
                    size += len(chunk)
                    if size > limit:
                        raise OverflowError
                    f.write(chunk)
        except OverflowError:
            store.delete(mid)
            return problem(
                413, f"The file is larger than the {limit // (1024 * 1024)} MB upload limit.",
                fix="Simplify the mesh, or raise the limit in Settings.",
            )
        if size == 0:
            store.delete(mid)
            return problem(400, "The file is empty.", fix="Export it again and re-upload.")
        return mid, size

    @app.post("/api/models")
    async def upload_model(file: UploadFile = File(...)):
        if time.time() - last_purge["t"] > 3600:
            last_purge["t"] = time.time()
            store.purge_old()
        saved = await _save_upload(file)
        if isinstance(saved, JSONResponse):
            return saved
        mid, _ = saved
        return {"model": store.meta(mid), "job": jobs().submit(task_for(mid, None))}

    @app.post("/api/demo/{kind}")
    def demo(kind: str):
        if kind not in DEMOS:
            raise HTTPException(404)
        name, data = demo_bytes(kind)
        mid, d, source = store.new_model(name)
        source.write_bytes(data)
        return {"model": store.meta(mid), "job": jobs().submit(task_for(mid, None))}

    @app.get("/api/models")
    def list_models():
        return {"models": store.recent()}

    @app.get("/api/models/{mid}")
    def get_model(mid: str):
        meta = store.meta(mid)
        if not meta:
            raise HTTPException(404)
        return {"model": meta, "result": store.result(mid)}

    @app.post("/api/models/{mid}/analyze")
    async def analyze_model(mid: str, request: Request):
        if not store.meta(mid):
            raise HTTPException(404)
        try:
            body = await request.json()
        except ValueError:
            body = {}
        if not isinstance(body, dict):
            body = {}
        setup: dict = {}
        if body.get("down") in DOWNS:
            setup["down"] = body["down"]
        try:
            yaw = int(body.get("yaw", 0))
            setup["yaw"] = yaw if yaw in YAWS else 0
            scale = float(body.get("scale", 1.0))
        except (TypeError, ValueError):
            return problem(422, "Scale and rotation must be numbers.")
        if not (scale == scale and 0.01 <= scale <= 1000):
            return problem(422, "Scale must be between 1% and 100000%.")
        setup["scale"] = scale
        return {"job": jobs().submit(task_for(mid, setup))}

    @app.delete("/api/models/{mid}")
    def delete_model(mid: str):
        if not store.delete(mid):
            raise HTTPException(404)
        return {"ok": True}

    @app.get("/api/models/{mid}/preview")
    def preview(mid: str):
        d = store.dir(mid)
        if not d or not (d / "preview.bin").is_file():
            raise HTTPException(404)
        return FileResponse(d / "preview.bin", media_type="application/octet-stream",
                            headers={"Cache-Control": "private, max-age=3600"})

    @app.get("/api/models/{mid}/download/{kind}")
    def download(mid: str, kind: str):
        d = store.dir(mid)
        if not d or kind not in DOWNLOADS:
            raise HTTPException(404)
        fname, mime, pattern = DOWNLOADS[kind]
        if not (d / fname).is_file():
            raise HTTPException(404)
        stem = Path(store.meta(mid)["name"]).stem or "model"
        return FileResponse(d / fname, media_type=mime, filename=pattern.format(stem=stem),
                            headers={"Cache-Control": "no-store"})

    @app.get("/api/jobs/{job}")
    def job_state(job: str):
        j = jobs().public(job)
        if not j:
            raise HTTPException(404)
        return j

    # ---- the web app ------------------------------------------------------
    def static_file(rel: str, cache: str) -> Response:
        path = (STATIC / rel).resolve()
        if STATIC not in path.parents or not path.is_file():
            raise HTTPException(404)
        return FileResponse(path, media_type=_TYPES.get(path.suffix.lower()), headers={"Cache-Control": cache})

    @app.get("/")
    def index():
        return static_file("index.html", "no-cache")

    @app.get("/sw.js")
    def service_worker():
        return static_file("sw.js", "no-cache")

    @app.get("/manifest.webmanifest")
    def manifest():
        return static_file("manifest.webmanifest", "no-cache")

    @app.get("/static/{rel:path}")
    def static(rel: str):
        # Vendored libraries never change under the same name; our own files do.
        return static_file(rel, "public, max-age=31536000, immutable" if rel.startswith("vendor/") else "no-cache")

    return app
