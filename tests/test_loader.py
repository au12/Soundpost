import numpy as np
import pytest
from manifold3d import Manifold

from conftest import mesh_xml, model_xml, stl_of, threemf
from soundpost.engine.export import threemf_bytes
from soundpost.engine.loader import LoadError, load_mesh
from soundpost.engine.solid import mesh_arrays

CUBE = Manifold.cube([10, 20, 30])


def extent(mesh):
    return (mesh.vertices.max(axis=0) - mesh.vertices.min(axis=0)).round(4).tolist()


def test_binary_stl_round_trip():
    m = load_mesh(stl_of(CUBE), "cube.STL")
    assert m.fmt == "stl" and len(m.faces) == 12 and extent(m) == [10, 20, 30]


def test_binary_stl_whose_header_says_solid():
    data = bytearray(stl_of(CUBE))
    data[:5] = b"solid"
    assert len(load_mesh(bytes(data), "cube.stl").faces) == 12


def test_cut_off_stl_says_so():
    data = stl_of(CUBE)[:-120]
    with pytest.raises(LoadError) as e:
        load_mesh(data, "cube.stl")
    assert "cut off" in e.value.message and "12 triangles" in e.value.message


def test_ascii_stl():
    V, F = mesh_arrays(CUBE)
    lines = ["solid cube"]
    for f in F:
        lines.append("facet normal 0 0 0\n outer loop")
        lines += [f"  vertex {V[i][0]:e} {V[i][1]:e} {V[i][2]:e}" for i in f]
        lines.append(" endloop\nendfacet")
    lines.append("endsolid cube")
    m = load_mesh("\n".join(lines).encode(), "cube.stl")
    assert len(m.faces) == 12 and extent(m) == [10, 20, 30]


def test_obj_quads_and_negative_indices():
    obj = b"""o box
v 0 0 0
v 1 0 0
v 1 1 0
v 0 1 0
f 1/1/1 2/2/1 3/3/1 4/4/1
v 0 0 1
f -1 -5 -4
"""
    m = load_mesh(obj, "a.obj")
    assert m.fmt == "obj" and m.faces.tolist() == [[0, 1, 2], [0, 2, 3], [4, 0, 1]]


def test_3mf_own_writer_round_trip():
    V, F = mesh_arrays(CUBE)
    m = load_mesh(threemf_bytes(V, F, "cube", "test"), "cube.3mf")
    assert m.fmt == "3mf" and len(m.faces) == 12 and extent(m) == [10, 20, 30] and m.units == "mm"


def test_3mf_units_are_converted():
    data = threemf({"3D/3dmodel.model": model_xml(
        f'<object id="1" type="model">{mesh_xml(CUBE)}</object>', '<item objectid="1"/>', unit="inch")})
    m = load_mesh(data, "inch.3mf")
    assert extent(m) == [254.0, 508.0, 762.0] and "inch" in m.units


def test_3mf_components_transforms_and_separate_part_files():
    # Object 2 in the root is built from a component that lives in another
    # file (the way Bambu Studio and OrcaSlicer save), moved by +100 in X,
    # and the build item moves it another +5 in Z.
    part = model_xml(f'<object id="7" type="model">{mesh_xml(CUBE)}</object>', "")
    root = model_xml(
        '<object id="2" type="model"><components>'
        '<component p:path="/3D/Objects/part_1.model" objectid="7" transform="1 0 0 0 1 0 0 0 1 100 0 0"/>'
        "</components></object>",
        '<item objectid="2" transform="1 0 0 0 1 0 0 0 1 0 0 5"/>',
    )
    m = load_mesh(threemf({"3D/3dmodel.model": root, "3D/Objects/part_1.model": part}), "bambu.3mf")
    assert m.vertices.min(axis=0).round(4).tolist() == [100, 0, 5]
    assert m.vertices.max(axis=0).round(4).tolist() == [110, 20, 35]


def test_3mf_bambu_negative_part_is_left_out():
    part = model_xml(
        f'<object id="1" type="model">{mesh_xml(CUBE)}</object>'
        f'<object id="2" type="model">{mesh_xml(Manifold.cube([1, 1, 1]).translate([50, 50, 50]))}</object>', "")
    root = model_xml(
        '<object id="3" type="model"><components>'
        '<component p:path="/3D/Objects/o.model" objectid="1"/><component p:path="/3D/Objects/o.model" objectid="2"/>'
        "</components></object>", '<item objectid="3"/>')
    cfg = ('<config><object id="3"><part id="1" subtype="normal_part"></part>'
           '<part id="2" subtype="negative_part"></part></object></config>')
    m = load_mesh(threemf({"3D/3dmodel.model": root, "3D/Objects/o.model": part,
                           "Metadata/model_settings.config": cfg}), "neg.3mf")
    assert len(m.faces) == 12 and extent(m) == [10, 20, 30]
    assert any("slicer-only" in n for n in m.notes)


def test_3mf_prusa_modifier_volume_is_left_out():
    both = CUBE + Manifold.cube([1, 1, 1]).translate([50, 50, 50])
    V, F = mesh_arrays(both)
    # Put the big cube's triangles first so the ranges are easy to state.
    big = (V[F].max(axis=(1, 2)) < 40)
    F = np.vstack([F[big], F[~big]])
    v = "".join(f'<vertex x="{a}" y="{b}" z="{c}"/>' for a, b, c in V)
    t = "".join(f'<triangle v1="{a}" v2="{b}" v3="{c}"/>' for a, b, c in F)
    root = model_xml(f'<object id="1" type="model"><mesh><vertices>{v}</vertices><triangles>{t}</triangles></mesh></object>',
                     '<item objectid="1"/>')
    cfg = ('<config><object id="1" instances_count="1">'
           '<volume firstid="0" lastid="11"><metadata type="volume" key="volume_type" value="ModelPart"/></volume>'
           '<volume firstid="12" lastid="23"><metadata type="volume" key="volume_type" value="ParameterModifier"/></volume>'
           "</object></config>")
    m = load_mesh(threemf({"3D/3dmodel.model": root, "Metadata/Slic3r_PE_model.config": cfg}), "prusa.3mf")
    assert len(m.faces) == 12


@pytest.mark.parametrize("name,data,code", [
    ("model.step", b"ISO-10303-21;", "unsupported_format"),
    ("model.stl", b"", "file_empty"),
    ("model.stl", b"not an stl at all, just some text" * 4, "file_unreadable"),
    ("model.3mf", b"PK\x03\x04 truncated", "file_unreadable"),
    ("model.obj", b"# nothing here\n", "file_empty"),
])
def test_unreadable_files_say_why(name, data, code):
    with pytest.raises(LoadError) as e:
        load_mesh(data, name)
    assert e.value.code == code and e.value.message and e.value.fix
