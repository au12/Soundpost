"""Read STL, OBJ and 3MF files into plain triangle arrays, in millimetres.

No third-party mesh library: the three formats are simple, and reading them
here means every failure can be reported in plain words.
"""
from __future__ import annotations

import io
import re
import struct
import zipfile
from dataclasses import dataclass, field

import numpy as np

SUPPORTED = (".stl", ".3mf", ".obj")

# Uncompressed XML a 3MF may expand to before we refuse it (zip-bomb guard).
MAX_3MF_XML_BYTES = 1_500_000_000


class LoadError(Exception):
    """The file could not be read. `message` is written for the user."""

    def __init__(self, code: str, message: str, fix: str = ""):
        super().__init__(message)
        self.code = code
        self.message = message
        self.fix = fix


@dataclass
class RawMesh:
    vertices: np.ndarray            # (n, 3) float64, millimetres
    faces: np.ndarray               # (m, 3) int64
    fmt: str                        # "stl" | "obj" | "3mf"
    units: str = "mm (assumed)"
    notes: list[str] = field(default_factory=list)
    objects: int = 1


def load_mesh(data: bytes, filename: str) -> RawMesh:
    ext = "." + filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if ext not in SUPPORTED:
        raise LoadError(
            "unsupported_format",
            f"Soundpost reads STL, 3MF and OBJ files; this one is '{ext or 'unknown'}'.",
            "Export the model as STL or 3MF and upload that.",
        )
    if not data:
        raise LoadError("file_empty", "The file is empty.", "Export it again and re-upload.")
    try:
        if ext == ".stl":
            mesh = _load_stl(data)
        elif ext == ".obj":
            mesh = _load_obj(data)
        else:
            mesh = _load_3mf(data)
    except LoadError:
        raise
    except (zipfile.BadZipFile, struct.error, ValueError, IndexError, KeyError, UnicodeDecodeError) as e:
        raise LoadError(
            "file_unreadable",
            f"The file couldn't be read as {ext[1:].upper()}: {e}.",
            "It may be damaged or mis-named. Export it again, or try STL.",
        ) from e
    if len(mesh.faces) == 0:
        raise LoadError(
            "file_empty",
            "The file contains no triangles.",
            "Check that the export included the model and not just an empty scene.",
        )
    return mesh


# ---------------------------------------------------------------------------
# STL
# ---------------------------------------------------------------------------
_STL_REC = np.dtype([("n", "<f4", (3,)), ("v", "<f4", (3, 3)), ("a", "<u2")])
_STL_VERTEX = re.compile(rb"vertex\s+(\S+)\s+(\S+)\s+(\S+)", re.I)


def _load_stl(data: bytes) -> RawMesh:
    notes: list[str] = []
    binary_count = struct.unpack_from("<I", data, 80)[0] if len(data) >= 84 else 0
    expected = 84 + 50 * binary_count
    looks_ascii = data[:512].lstrip().lower().startswith(b"solid") and b"facet" in data[:4096].lower()

    if binary_count > 0 and len(data) == expected:
        kind = "binary"
    elif looks_ascii:
        kind = "ascii"
    elif binary_count > 0 and len(data) > expected:
        kind = "binary"
        notes.append("The STL has extra bytes after its triangles; they were ignored.")
    elif 0 < binary_count <= 50_000_000 and len(data) >= 84 + 50 and len(data) > 0.5 * expected:
        raise LoadError(
            "file_unreadable",
            f"The STL is cut off: its header promises {binary_count:,} triangles but the file only holds "
            f"{(len(data) - 84) // 50:,}.",
            "The download or export didn't finish. Get the file again.",
        )
    else:
        raise LoadError(
            "file_unreadable",
            "This doesn't look like an STL file.",
            "Export it again as binary STL.",
        )

    if kind == "binary":
        rec = np.frombuffer(data, dtype=_STL_REC, count=binary_count, offset=84)
        v = rec["v"].reshape(-1, 3).astype(np.float64)
    else:
        found = _STL_VERTEX.findall(data)
        if not found or len(found) % 3:
            raise LoadError(
                "file_unreadable",
                "The text STL is cut off or malformed.",
                "Export it again as binary STL.",
            )
        v = np.array(found, dtype="S40").astype(np.float64)
    f = np.arange(len(v), dtype=np.int64).reshape(-1, 3)
    return RawMesh(v, f, "stl", notes=notes)


# ---------------------------------------------------------------------------
# OBJ
# ---------------------------------------------------------------------------
def _load_obj(data: bytes) -> RawMesh:
    verts: list[tuple[float, float, float]] = []
    tris: list[tuple[int, int, int]] = []
    objects = 0
    for line in data.splitlines():
        if line.startswith(b"v "):
            p = line.split()
            verts.append((float(p[1]), float(p[2]), float(p[3])))
        elif line.startswith(b"f "):
            n = len(verts)
            idx = []
            for tok in line.split()[1:]:
                i = int(tok.split(b"/", 1)[0])
                idx.append(n + i if i < 0 else i - 1)
            for k in range(1, len(idx) - 1):
                tris.append((idx[0], idx[k], idx[k + 1]))
        elif line.startswith((b"o ", b"g ")):
            objects += 1
    v = np.array(verts, dtype=np.float64).reshape(-1, 3)
    f = np.array(tris, dtype=np.int64).reshape(-1, 3)
    if len(f) and (f.min() < 0 or f.max() >= len(v)):
        raise LoadError(
            "file_unreadable",
            "The OBJ refers to vertices that aren't in the file.",
            "Export it again; the file is cut off or damaged.",
        )
    return RawMesh(v, f, "obj", objects=max(objects, 1))


# ---------------------------------------------------------------------------
# 3MF
# ---------------------------------------------------------------------------
_UNITS = {
    "micron": 0.001, "millimeter": 1.0, "centimeter": 10.0,
    "inch": 25.4, "foot": 304.8, "meter": 1000.0,
}
_ATTR = re.compile(rb'([\w:.\-]+)\s*=\s*"([^"]*)"')
_MODEL_TAG = re.compile(rb"<(?:\w+:)?model\b([^>]*)>")
_OBJECT = re.compile(rb"<(?:\w+:)?object\b([^>]*?)(?:/>|>(.*?)</(?:\w+:)?object\s*>)", re.S)
_VERT_FAST = re.compile(rb'<(?:\w+:)?vertex\s+x="([^"]*)"\s+y="([^"]*)"\s+z="([^"]*)"')
_VERT_ANY = re.compile(rb"<(?:\w+:)?vertex\b([^>]*)>")
_TRI_FAST = re.compile(rb'<(?:\w+:)?triangle\s+v1="(\d+)"\s+v2="(\d+)"\s+v3="(\d+)"')
_TRI_ANY = re.compile(rb"<(?:\w+:)?triangle\b([^>]*)>")
_COMPONENT = re.compile(rb"<(?:\w+:)?component\b([^>]*)>")
_BUILD = re.compile(rb"<(?:\w+:)?build\b[^>]*>(.*?)</(?:\w+:)?build\s*>", re.S)
_ITEM = re.compile(rb"<(?:\w+:)?item\b([^>]*)>")
_REL = re.compile(rb"<Relationship\b([^>]*)>", re.I)

_IDENTITY = (np.eye(3), np.zeros(3))


def _attrs(blob: bytes) -> dict[str, str]:
    # Keep only the local name, so p:path and path read the same.
    return {k.rsplit(b":", 1)[-1].decode().lower(): v.decode() for k, v in _ATTR.findall(blob)}


def _transform(text: str | None):
    if not text:
        return _IDENTITY
    m = np.array(text.split(), dtype=np.float64)
    if m.size != 12:
        return _IDENTITY
    m = m.reshape(4, 3)          # rows 0-2 linear part, row 3 translation; row vectors
    return m[:3], m[3]


def _compose(inner, outer):
    """Apply `inner` first, then `outer` (3MF row-vector convention)."""
    a1, t1 = inner
    a2, t2 = outer
    return a1 @ a2, t1 @ a2 + t2


def _parse_model_part(xml: bytes) -> dict:
    head = _MODEL_TAG.search(xml)
    unit = _attrs(head.group(1)).get("unit", "millimeter") if head else "millimeter"
    objects: dict[str, dict] = {}
    for om in _OBJECT.finditer(xml):
        a = _attrs(om.group(1))
        body = om.group(2) or b""
        obj = {"type": a.get("type", "model"), "mesh": None, "components": []}
        if b"<mesh" in body or b":mesh" in body:
            fast = _VERT_FAST.findall(body)
            # Trust the fast path only if it saw every vertex tag.
            if fast and len(fast) != body.count(b"<vertex") + body.count(b":vertex "):
                fast = []
            if fast:
                v = np.array(fast, dtype="S40").astype(np.float64)
            else:
                rows = []
                for blob in _VERT_ANY.findall(body):
                    va = _attrs(blob)
                    rows.append((float(va["x"]), float(va["y"]), float(va["z"])))
                v = np.array(rows, dtype=np.float64).reshape(-1, 3)
            tfast = _TRI_FAST.findall(body)
            if tfast and len(tfast) == body.count(b"<triangle ") + body.count(b":triangle "):
                f = np.array(tfast, dtype="S12").astype(np.int64)
            else:
                rows = []
                for blob in _TRI_ANY.findall(body):
                    ta = _attrs(blob)
                    rows.append((int(ta["v1"]), int(ta["v2"]), int(ta["v3"])))
                f = np.array(rows, dtype=np.int64).reshape(-1, 3)
            obj["mesh"] = (v, f)
        for cm in _COMPONENT.finditer(body):
            ca = _attrs(cm.group(1))
            obj["components"].append(
                {"objectid": ca.get("objectid"), "path": ca.get("path"), "transform": _transform(ca.get("transform"))}
            )
        if "id" in a:
            objects[a["id"]] = obj
    items = []
    bm = _BUILD.search(xml)
    if bm:
        for im in _ITEM.finditer(bm.group(1)):
            ia = _attrs(im.group(1))
            if ia.get("printable", "1") == "0":
                continue
            items.append({"objectid": ia.get("objectid"), "path": ia.get("path"), "transform": _transform(ia.get("transform"))})
    return {"unit": unit, "objects": objects, "items": items}


def _slicer_part_types(z: zipfile.ZipFile, names: dict[str, str]):
    """Which parts of a slicer project are real model parts.

    Returns (bambu, prusa): bambu maps (object id, part id) -> subtype;
    prusa maps object id -> list of (first triangle, last triangle, is_model).
    Both are best-effort: a project file we can't read is treated as plain 3MF.
    """
    bambu: dict[tuple[str, str], str] = {}
    prusa: dict[str, list[tuple[int, int, bool]]] = {}
    try:
        key = names.get("metadata/model_settings.config")
        if key:
            cfg = z.read(key)
            for om in re.finditer(rb'<object\b[^>]*\bid="(\d+)"[^>]*>(.*?)</object>', cfg, re.S):
                for pm in re.finditer(rb'<part\b([^>]*)>', om.group(2)):
                    pa = _attrs(pm.group(1))
                    if "id" in pa:
                        bambu[(om.group(1).decode(), pa["id"])] = pa.get("subtype", "normal_part")
        key = names.get("metadata/slic3r_pe_model.config")
        if key:
            cfg = z.read(key)
            for om in re.finditer(rb'<object\b[^>]*\bid="(\d+)"[^>]*>(.*?)</object>', cfg, re.S):
                vols = []
                for vm in re.finditer(rb'<volume\b([^>]*)>(.*?)</volume>', om.group(2), re.S):
                    va = _attrs(vm.group(1))
                    body = vm.group(2)
                    vt = re.search(rb'key="volume_type"\s+value="([^"]*)"', body)
                    modifier = re.search(rb'key="modifier"\s+value="1"', body)
                    is_model = (vt.group(1) == b"ModelPart") if vt else not modifier
                    if "firstid" in va and "lastid" in va:
                        vols.append((int(va["firstid"]), int(va["lastid"]), is_model))
                if vols:
                    prusa[om.group(1).decode()] = vols
    except Exception:  # noqa: BLE001 - optional metadata, never fatal
        return {}, {}
    return bambu, prusa


def _load_3mf(data: bytes) -> RawMesh:
    z = zipfile.ZipFile(io.BytesIO(data))
    names = {n.lower().lstrip("/"): n for n in z.namelist()}
    total = sum(i.file_size for i in z.infolist() if i.filename.lower().endswith(".model"))
    if total > MAX_3MF_XML_BYTES:
        raise LoadError(
            "too_large",
            "The 3MF unpacks to more data than Soundpost will read.",
            "Simplify the mesh in your slicer or modelling tool first.",
        )

    root = None
    rels = names.get("_rels/.rels")
    if rels:
        for rm in _REL.finditer(z.read(rels)):
            ra = _attrs(rm.group(1))
            if ra.get("type", "").endswith("/3dmodel"):
                root = ra.get("target", "").lstrip("/")
                break
    if not root or root.lower() not in names:
        root = next((n for n in names if n == "3d/3dmodel.model"), None) or next(
            (n for n in names if n.endswith(".model")), None
        )
    if not root:
        raise LoadError("file_unreadable", "The 3MF has no model inside.", "Export it again from your slicer or CAD.")

    parts: dict[str, dict] = {}

    def part(path: str) -> dict:
        key = path.lower().lstrip("/")
        if key not in parts:
            if key not in names:
                raise LoadError("file_unreadable", f"The 3MF refers to a missing part ({path}).", "Export it again.")
            parts[key] = _parse_model_part(z.read(names[key]))
        return parts[key]

    bambu, prusa = _slicer_part_types(z, names)
    notes: list[str] = []
    skipped = 0
    out_v: list[np.ndarray] = []
    out_f: list[np.ndarray] = []
    offset = 0
    solids = 0

    def emit(path: str, object_id: str, xf, owner: str | None, depth: int = 0):
        nonlocal offset, skipped, solids
        if depth > 16:
            return
        obj = part(path)["objects"].get(object_id)
        if obj is None:
            return
        if obj["type"] not in ("model", "solidsupport"):
            skipped += 1
            return
        if obj["mesh"] is not None:
            v, f = obj["mesh"]
            if object_id in prusa and path.lower().lstrip("/") == root.lower():
                keep = np.zeros(len(f), dtype=bool)
                for first, last, is_model in prusa[object_id]:
                    if is_model:
                        keep[first:last + 1] = True
                    else:
                        skipped += 1
                f = f[keep]
            if len(f):
                a, t = xf
                out_v.append(v @ a + t)
                out_f.append(f + offset)
                offset += len(v)
                solids += 1
        for c in obj["components"]:
            if owner is None and bambu.get((object_id, c["objectid"]), "normal_part") != "normal_part":
                skipped += 1
                continue
            emit(c["path"] or path, c["objectid"], _compose(c["transform"], xf), object_id, depth + 1)

    rp = part(root)
    items = rp["items"] or [{"objectid": k, "path": None, "transform": _IDENTITY} for k in rp["objects"]]
    for it in items:
        emit(it["path"] or root, it["objectid"], it["transform"], None)

    if skipped:
        notes.append(
            f"Left out {skipped} slicer-only part{'s' if skipped != 1 else ''} "
            "(modifiers, negative volumes or supports) from the project file."
        )
    if not out_v:
        raise LoadError("file_empty", "The 3MF contains no printable mesh.", "Export the model itself, not an empty plate.")
    unit = rp["unit"].lower()
    scale = _UNITS.get(unit, 1.0)
    v = np.vstack(out_v) * scale
    f = np.vstack(out_f)
    if len(f) and (f.min() < 0 or f.max() >= len(v)):
        raise LoadError("file_unreadable", "The 3MF's triangles refer to vertices that aren't there.", "Export it again.")
    label = "mm" if unit == "millimeter" else f"{unit} (converted to mm)"
    return RawMesh(v, f, "3mf", units=label, notes=notes, objects=solids)
