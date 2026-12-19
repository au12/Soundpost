"""The HTTP layer, end to end through the real worker process."""
import time

import pytest
from fastapi.testclient import TestClient

from conftest import good_figure, slab_figure, stl_of
from soundpost.app import create_app


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    with TestClient(create_app(str(tmp_path_factory.mktemp("data")))) as c:
        yield c


def wait(client, job, timeout=120):
    t = time.time()
    while time.time() - t < timeout:
        j = client.get(f"/api/jobs/{job['id']}").json()
        if j["state"] in ("done", "error"):
            return j
        time.sleep(0.1)
    raise AssertionError("job did not finish")


def upload(client, data: bytes, name="figure.stl"):
    r = client.post("/api/models", files={"file": (name, data, "application/octet-stream")})
    assert r.status_code == 200, r.text
    body = r.json()
    assert wait(client, body["job"])["state"] == "done"
    return body["model"]["id"]


def test_health_and_security_headers(client):
    r = client.get("/api/health")
    assert r.json()["ok"] and "script-src 'self'" in r.headers["content-security-policy"]
    assert r.headers["x-content-type-options"] == "nosniff"


def test_upload_analyze_download(client):
    mid = upload(client, stl_of(good_figure()), "My Figure (v2).stl")
    body = client.get(f"/api/models/{mid}").json()
    res = body["result"]
    assert res["status"] == "ok" and res["gap"] == 12.0 and res["files"] == ["stl", "3mf", "pockets", "report"]
    assert client.get(f"/api/models/{mid}/preview").content[:4] == b"SPV1"
    stl = client.get(f"/api/models/{mid}/download/stl")
    from urllib.parse import unquote
    assert stl.status_code == 200 and "My Figure (v2)-tonie.stl" in unquote(stl.headers["content-disposition"])
    report = client.get(f"/api/models/{mid}/download/report").text
    assert "Chip-to-magnet gap: 12.00 mm" in report and "Magnet 1 (left)" in report
    assert client.get(f"/api/models/{mid}/download/3mf").content[:2] == b"PK"
    assert any(m["id"] == mid and m["status"] == "ok" for m in client.get("/api/models").json()["models"])


def test_reanalyze_with_new_setup_and_failed_fit_has_no_files(client):
    mid = upload(client, stl_of(slab_figure(5.9, -2.7)))
    res = client.get(f"/api/models/{mid}").json()["result"]
    assert res["status"] == "fail" and res["files"] == ["report"]
    assert client.get(f"/api/models/{mid}/download/stl").status_code == 404
    scale = next(i for i in res["issues"] if i.get("actions"))["actions"][-1]["value"]
    job = client.post(f"/api/models/{mid}/analyze", json={"scale": scale, "yaw": 0}).json()["job"]
    assert wait(client, job)["state"] == "done"
    res = client.get(f"/api/models/{mid}").json()["result"]
    assert res["status"] == "ok" and res["setup"]["scale"] == pytest.approx(scale)
    assert client.get(f"/api/models/{mid}/download/stl").status_code == 200


def test_broken_mesh_is_reported_not_crashed(client):
    data = bytearray(stl_of(good_figure()))
    del data[84 + 50 * 40: 84 + 50 * 400]                      # tear out 360 triangles
    data[80:84] = ((len(data) - 84) // 50).to_bytes(4, "little")
    mid = upload(client, bytes(data), "torn.stl")
    res = client.get(f"/api/models/{mid}").json()["result"]
    assert res["status"] == "fail" and res["mesh_failed"]
    assert any(i["code"] == "open_edges" and i["fix"] for i in res["issues"])
    assert client.get(f"/api/models/{mid}/preview").status_code == 200


def test_bad_uploads_are_refused_in_plain_words(client):
    r = client.post("/api/models", files={"file": ("model.step", b"ISO-10303-21;", "x/y")})
    assert r.status_code == 415 and "STL, 3MF and OBJ" in r.json()["error"]
    r = client.post("/api/models", files={"file": ("model.stl", b"", "x/y")})
    assert r.status_code == 400
    mid = upload(client, b"this is not a mesh " * 10, "junk.stl")
    res = client.get(f"/api/models/{mid}").json()["result"]
    assert res["status"] == "fail" and res["issues"][0]["code"] == "file_unreadable"


def test_ids_cannot_escape_the_data_folder(client):
    for bad in ("..", "../../etc", "a/b", "x" * 80):
        assert client.get(f"/api/models/{bad}").status_code in (404, 405)
        assert client.get(f"/api/models/{bad}/download/stl").status_code in (404, 405)
    assert client.get("/static/../app.py").status_code == 404
    assert client.get("/static/%2e%2e/app.py").status_code == 404


def test_settings_round_trip_and_validation(client):
    s = client.get("/api/settings").json()
    assert s["spec"]["magnet_diameter"] == 6.25 and s["defaults"]["wall_min"] == 0.8
    r = client.put("/api/settings", json={"spec": {"wall_min": 0.6}, "app": {"retention_days": 30}})
    assert r.status_code == 200 and r.json()["spec"]["wall_min"] == 0.6 and r.json()["app"]["retention_days"] == 30
    r = client.put("/api/settings", json={"spec": {"chip_diameter": 450}})
    assert r.status_code == 422 and "chip_diameter" in r.json()["problems"]
    assert client.get("/api/settings").json()["spec"]["chip_diameter"] == 4.5
    # The new minimum wall is used by the next analysis.
    mid = upload(client, stl_of(slab_figure(5.9, -2.7)))
    assert client.get(f"/api/models/{mid}").json()["result"]["status"] == "warn"
    client.put("/api/settings", json={"spec": s["defaults"], "app": s["app_defaults"]})


def test_demo_and_delete(client):
    r = client.post("/api/demo/robot").json()
    assert wait(client, r["job"])["state"] == "done"
    mid = r["model"]["id"]
    assert client.get(f"/api/models/{mid}").json()["result"]["status"] == "ok"
    assert client.delete(f"/api/models/{mid}").json() == {"ok": True}
    assert client.get(f"/api/models/{mid}").status_code == 404
    assert client.post("/api/demo/nope").status_code == 404
