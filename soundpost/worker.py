"""The engine runs in its own process.

One long-lived worker takes jobs from a queue, so a model that is too big,
too slow or that crashes the geometry kernel can never take the web server
down with it: the server kills the worker, reports the job as failed in
plain words, and starts a fresh one.
"""
from __future__ import annotations

import json
import multiprocessing as mp
import os
import threading
import time
import traceback
import uuid
from collections import OrderedDict
from pathlib import Path

JOB_TIMEOUT = float(os.environ.get("SOUNDPOST_JOB_TIMEOUT", "900"))
CACHE_MODELS = 2
EXPORTS = ("figure.stl", "figure.3mf", "pockets.stl", "report.txt")


# ---------------------------------------------------------------------------
# Inside the worker process
# ---------------------------------------------------------------------------
def _failed_result(prep, version: str) -> dict:
    errors = [i for i in prep.issues if i["severity"] == "error"]
    return {
        "status": "fail",
        "headline": errors[0]["title"] if errors else "The model couldn't be used",
        "issues": prep.issues,
        "setup": None,
        "mesh_failed": True,
        "model": {
            "name": prep.name, "format": prep.fmt, "units": prep.units,
            "size": [round(v, 2) for v in prep.file_size], "height": round(prep.file_size[2], 2),
            "triangles": prep.source_triangles, "source_triangles": prep.source_triangles,
            "volume_cm3": 0.0, "flat_areas": {}, "contact_area": 0.0,
        },
        "pockets": [], "gap": None, "chip_tier": "none", "pauses": [], "sections": [], "footprint": [],
        "matrix": [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1],
        "moved": [0, 0, 0], "export_offset": [0, 0, 0], "keep_position": False,
        "wall_cap": 5.0, "proof": None, "engine": version, "seconds": 0, "measurements": 0,
    }


def _run(task: dict, cache: "OrderedDict", progress) -> None:
    from . import __version__
    from .engine.export import stl_bytes, threemf_bytes
    from .engine.pipeline import analyze, prepare
    from .engine.spec import spec_from_dict
    from .report import text_report

    d = Path(task["dir"])
    mid = task["model"]
    prep = cache.get(mid)
    if prep is None:
        data = (d / task["source"]).read_bytes()
        prep = prepare(data, task["name"], progress, max_triangles=task["max_triangles"])
        del data
        (d / "preview.bin").write_bytes(prep.preview)
        cache[mid] = prep
        while len(cache) > CACHE_MODELS:
            cache.popitem(last=False)
    else:
        cache.move_to_end(mid)

    for name in EXPORTS:
        (d / name).unlink(missing_ok=True)

    if not prep.ok:
        result, artifacts = _failed_result(prep, __version__), {}
    else:
        result, artifacts = analyze(prep, task.get("setup"), spec_from_dict(task["spec"]), progress)

    files = []
    if "figure" in artifacts:
        progress("Writing the files", 0.97)
        V, F = artifacts["figure"]
        title = Path(task["name"]).stem
        (d / "figure.stl").write_bytes(stl_bytes(V, F, f"Soundpost {__version__}"))
        (d / "figure.3mf").write_bytes(threemf_bytes(V, F, f"{title} (Tonie pockets)", f"Soundpost {__version__}"))
        Vp, Fp = artifacts["pockets"]
        (d / "pockets.stl").write_bytes(stl_bytes(Vp, Fp, f"Soundpost {__version__} pockets"))
        files += ["stl", "3mf", "pockets"]
    (d / "report.txt").write_text(text_report(result, __version__))
    files.append("report")
    result["files"] = files
    result["id"] = mid
    result["finished"] = time.time()
    tmp = d / "result.json.tmp"
    tmp.write_text(json.dumps(result))
    tmp.replace(d / "result.json")


def worker_main(tasks, events) -> None:
    cache: OrderedDict = OrderedDict()
    while True:
        task = tasks.get()
        if task is None:
            return
        job = task["job"]

        def progress(stage: str, fraction: float, _job=job) -> None:
            events.put(("progress", _job, stage, float(fraction)))

        try:
            _run(task, cache, progress)
            events.put(("done", job, None, 1.0))
        except MemoryError:
            cache.clear()
            events.put(("error", job, "The model needs more memory than this container has. "
                                      "Simplify the mesh, or give the container more memory.", 0.0))
        except Exception as e:  # noqa: BLE001 - report anything, keep the worker alive
            traceback.print_exc()
            events.put(("error", job, f"Soundpost hit an internal error on this model ({type(e).__name__}: {e}). "
                                      "Please report it with the file.", 0.0))


# ---------------------------------------------------------------------------
# In the server process
# ---------------------------------------------------------------------------
class Jobs:
    def __init__(self) -> None:
        self._ctx = mp.get_context("spawn")
        self._lock = threading.Lock()
        self.jobs: dict[str, dict] = {}
        self._order: list[str] = []
        self._proc = None
        self._tasks = None
        self._events = None
        self._current: str | None = None
        self._stop = False
        self._start()
        threading.Thread(target=self._watch, daemon=True, name="soundpost-jobs").start()

    def _start(self) -> None:
        self._tasks = self._ctx.Queue()
        self._events = self._ctx.Queue()
        self._proc = self._ctx.Process(target=worker_main, args=(self._tasks, self._events), daemon=True)
        self._proc.start()

    def submit(self, task: dict) -> dict:
        job = uuid.uuid4().hex[:16]
        task = dict(task, job=job)
        with self._lock:
            # A newer request for the same model replaces one that hasn't started.
            for other in self.jobs.values():
                if other["model"] == task["model"] and other["state"] == "queued":
                    other.update(state="error", error="Replaced by a newer request.", superseded=True)
            self.jobs[job] = {
                "id": job, "model": task["model"], "state": "queued", "stage": "Waiting to start",
                "fraction": 0.0, "error": None, "created": time.time(), "started": None, "task": task,
            }
            self._order.append(job)
            if len(self._order) > 200:
                for old in self._order[:-200]:
                    self.jobs.pop(old, None)
                self._order = self._order[-200:]
        self._tasks.put(task)
        return self.public(job)

    def public(self, job: str) -> dict | None:
        j = self.jobs.get(job)
        if not j:
            return None
        return {k: j[k] for k in ("id", "model", "state", "stage", "fraction", "error")}

    def busy(self) -> bool:
        return any(j["state"] in ("queued", "running") for j in self.jobs.values())

    def _fail_running(self, message: str) -> list[dict]:
        """Mark the running job failed; return the queued tasks to re-send."""
        requeue = []
        with self._lock:
            for j in self.jobs.values():
                if j["state"] == "running":
                    j.update(state="error", error=message)
                elif j["state"] == "queued" and not j.get("superseded"):
                    requeue.append(j["task"])
        return requeue

    def _restart(self, message: str) -> None:
        try:
            self._proc.kill()
            self._proc.join(5)
        except Exception:  # noqa: BLE001
            pass
        requeue = self._fail_running(message)
        self._start()
        for task in requeue:
            self._tasks.put(task)

    def _watch(self) -> None:
        import queue as _q

        while not self._stop:
            try:
                kind, job, payload, fraction = self._events.get(timeout=0.5)
            except _q.Empty:
                kind = None
            except (EOFError, OSError):
                kind = None
            if kind:
                j = self.jobs.get(job)
                if j and j["state"] != "error":
                    if kind == "progress":
                        if j["state"] == "queued":
                            j["started"] = time.time()
                        j.update(state="running", stage=payload, fraction=fraction)
                    elif kind == "done":
                        j.update(state="done", stage="Done", fraction=1.0)
                    elif kind == "error":
                        j.update(state="error", error=payload)
                continue
            # Nothing arrived: check on the worker.
            running = [j for j in self.jobs.values() if j["state"] == "running"]
            if not self._proc.is_alive():
                self._restart(
                    "The engine stopped while working on this model, most likely out of memory. "
                    "Simplify the mesh, or give the container more memory."
                )
            elif running and running[0]["started"] and time.time() - running[0]["started"] > JOB_TIMEOUT:
                self._restart(
                    f"This model took longer than {JOB_TIMEOUT / 60:.0f} minutes and was stopped. "
                    "Simplify the mesh and try again."
                )

    def close(self) -> None:
        self._stop = True
        try:
            self._tasks.put(None)
            self._proc.join(2)
            if self._proc.is_alive():
                self._proc.kill()
        except Exception:  # noqa: BLE001
            pass
