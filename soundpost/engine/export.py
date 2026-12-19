"""Write meshes: binary STL, 3MF, and the compact preview the viewer loads."""
from __future__ import annotations

import io
import struct
import zipfile

import numpy as np

_CONTENT_TYPES = (
    '<?xml version="1.0" encoding="UTF-8"?>\n'
    '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
    '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
    '<Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/>'
    "</Types>"
)
_RELS = (
    '<?xml version="1.0" encoding="UTF-8"?>\n'
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    '<Relationship Target="/3D/3dmodel.model" Id="rel0" '
    'Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/>'
    "</Relationships>"
)


def _xml_escape(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def stl_bytes(V: np.ndarray, F: np.ndarray, title: str = "Soundpost") -> bytes:
    tri = V[F].astype(np.float32)
    n = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    length = np.linalg.norm(n, axis=1, keepdims=True)
    n = np.divide(n, length, out=np.zeros_like(n), where=length > 0)
    rec = np.zeros(len(F), dtype=[("n", "<f4", (3,)), ("v", "<f4", (3, 3)), ("a", "<u2")])
    rec["n"] = n
    rec["v"] = tri
    # A binary STL header must not begin with "solid".
    header = f"Binary STL written by {title}".encode("ascii", "replace")[:80].ljust(80, b" ")
    return header + struct.pack("<I", len(F)) + rec.tobytes()


def threemf_bytes(V: np.ndarray, F: np.ndarray, title: str, application: str) -> bytes:
    parts = [
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<model unit="millimeter" xml:lang="en-US" '
        'xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02">\n'
        f'<metadata name="Title">{_xml_escape(title)}</metadata>\n'
        f'<metadata name="Application">{_xml_escape(application)}</metadata>\n'
        '<resources>\n<object id="1" type="model">\n<mesh>\n<vertices>\n'
    ]
    buf = io.StringIO()
    np.savetxt(buf, V, fmt='<vertex x="%.6f" y="%.6f" z="%.6f"/>')
    parts.append(buf.getvalue())
    parts.append("</vertices>\n<triangles>\n")
    buf = io.StringIO()
    np.savetxt(buf, F, fmt='<triangle v1="%d" v2="%d" v3="%d"/>')
    parts.append(buf.getvalue())
    parts.append('</triangles>\n</mesh>\n</object>\n</resources>\n<build>\n<item objectid="1"/>\n</build>\n</model>\n')
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=4) as z:
        z.writestr("[Content_Types].xml", _CONTENT_TYPES)
        z.writestr("_rels/.rels", _RELS)
        z.writestr("3D/3dmodel.model", "".join(parts))
    return out.getvalue()


def preview_bytes(V: np.ndarray, F: np.ndarray, segments: np.ndarray | None = None) -> bytes:
    """SPV1: magic, vertex count, triangle count, segment count, then
    float32 positions, uint32 indices, float32 segment endpoints."""
    seg = np.zeros((0, 2, 3), dtype=np.float32) if segments is None else np.asarray(segments, dtype=np.float32)
    return b"".join([
        b"SPV1",
        struct.pack("<III", len(V), len(F), len(seg)),
        np.ascontiguousarray(V, dtype="<f4").tobytes(),
        np.ascontiguousarray(F, dtype="<u4").tobytes(),
        np.ascontiguousarray(seg, dtype="<f4").tobytes(),
    ])
