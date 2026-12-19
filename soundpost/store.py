"""Everything Soundpost keeps on disk lives under one folder (/data in the
container): settings.json and one folder per uploaded model."""
from __future__ import annotations

import json
import os
import re
import secrets
import shutil
import threading
import time
from pathlib import Path

from .engine.spec import LABELS, LIMITS, Spec, spec_from_dict

ID_RE = re.compile(r"^[A-Za-z0-9_-]{6,32}$")
_SAFE = re.compile(r"[^A-Za-z0-9 ._()\[\]+-]")

DEFAULT_APP = {"retention_days": 14, "max_upload_mb": 200, "max_triangles": 6_000_000}
APP_LIMITS = {"retention_days": (0, 3650), "max_upload_mb": (1, 2000), "max_triangles": (10_000, 20_000_000)}
APP_LABELS = {
    "retention_days": "Keep uploaded models for (days, 0 = forever)",
    "max_upload_mb": "Largest upload (MB)",
    "max_triangles": "Most triangles to read",
}


def safe_name(name: str) -> str:
    name = os.path.basename(name.replace("\\", "/")).strip() or "model"
    name = _SAFE.sub("_", name)[:120]
    return name or "model"


class Store:
    def __init__(self, root: str | os.PathLike):
        self.root = Path(root)
        self.models = self.root / "models"
        self.models.mkdir(parents=True, exist_ok=True)
        self._settings_file = self.root / "settings.json"
        self._lock = threading.Lock()

    # ---- settings ---------------------------------------------------------
    def _read(self) -> dict:
        try:
            return json.loads(self._settings_file.read_text())
        except (OSError, ValueError):
            return {}

    def spec(self) -> Spec:
        try:
            return spec_from_dict(self._read().get("spec"))
        except ValueError:
            return Spec()

    def app_settings(self) -> dict:
        saved = self._read().get("app", {})
        out = dict(DEFAULT_APP)
        for k, (lo, hi) in APP_LIMITS.items():
            try:
                v = int(saved.get(k, out[k]))
            except (TypeError, ValueError):
                continue
            if lo <= v <= hi:
                out[k] = v
        return out

    def settings_payload(self) -> dict:
        return {
            "spec": self.spec().to_dict(),
            "defaults": Spec().to_dict(),
            "limits": {k: list(v) for k, v in LIMITS.items()},
            "labels": LABELS,
            "app": self.app_settings(),
            "app_defaults": DEFAULT_APP,
            "app_limits": {k: list(v) for k, v in APP_LIMITS.items()},
            "app_labels": APP_LABELS,
        }

    def save_settings(self, body: dict) -> dict:
        """Raises SpecError (from spec_from_dict) or ValueError with problems."""
        spec = spec_from_dict(body.get("spec"), self.spec()) if "spec" in body else self.spec()
        app = self.app_settings()
        problems = {}
        for k, raw in (body.get("app") or {}).items():
            if k not in APP_LIMITS:
                continue
            lo, hi = APP_LIMITS[k]
            try:
                v = int(raw)
            except (TypeError, ValueError):
                problems[k] = f"{APP_LABELS[k]} must be a whole number."
                continue
            if not lo <= v <= hi:
                problems[k] = f"{APP_LABELS[k]} must be between {lo} and {hi}."
                continue
            app[k] = v
        if problems:
            err = ValueError("; ".join(problems.values()))
            err.problems = problems  # type: ignore[attr-defined]
            raise err
        with self._lock:
            tmp = self._settings_file.with_suffix(".tmp")
            tmp.write_text(json.dumps({"spec": spec.to_dict(), "app": app}, indent=2))
            tmp.replace(self._settings_file)
        return self.settings_payload()

    # ---- models -----------------------------------------------------------
    def new_model(self, filename: str) -> tuple[str, Path, Path]:
        mid = secrets.token_urlsafe(8)
        d = self.models / mid
        d.mkdir(parents=True)
        name = safe_name(filename)
        ext = "." + name.rsplit(".", 1)[-1].lower() if "." in name else ""
        source = d / f"source{ext}"
        (d / "meta.json").write_text(json.dumps({"id": mid, "name": name, "source": source.name, "created": time.time()}))
        return mid, d, source

    def dir(self, mid: str) -> Path | None:
        if not ID_RE.match(mid or ""):
            return None
        d = self.models / mid
        return d if (d / "meta.json").is_file() else None

    def meta(self, mid: str) -> dict | None:
        d = self.dir(mid)
        if not d:
            return None
        try:
            return json.loads((d / "meta.json").read_text())
        except (OSError, ValueError):
            return None

    def result(self, mid: str) -> dict | None:
        d = self.dir(mid)
        if not d:
            return None
        try:
            return json.loads((d / "result.json").read_text())
        except (OSError, ValueError):
            return None

    def delete(self, mid: str) -> bool:
        d = self.dir(mid)
        if not d:
            return False
        shutil.rmtree(d, ignore_errors=True)
        return True

    def recent(self, limit: int = 30) -> list[dict]:
        out = []
        for d in self.models.iterdir():
            try:
                meta = json.loads((d / "meta.json").read_text())
            except (OSError, ValueError):
                continue
            item = {"id": meta["id"], "name": meta["name"], "created": meta.get("created", 0)}
            try:
                r = json.loads((d / "result.json").read_text())
                item.update(status=r.get("status"), headline=r.get("headline"),
                            height=(r.get("model") or {}).get("height"))
            except (OSError, ValueError):
                item.update(status=None, headline=None, height=None)
            out.append(item)
        out.sort(key=lambda m: -m["created"])
        return out[:limit]

    def purge_old(self) -> int:
        days = self.app_settings()["retention_days"]
        if days <= 0:
            return 0
        cutoff = time.time() - days * 86400
        n = 0
        for d in self.models.iterdir():
            try:
                created = json.loads((d / "meta.json").read_text()).get("created", 0)
            except (OSError, ValueError):
                created = d.stat().st_mtime
            if created < cutoff:
                shutil.rmtree(d, ignore_errors=True)
                n += 1
        return n
