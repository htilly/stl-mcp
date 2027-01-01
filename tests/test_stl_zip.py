"""GET /api/models/<id>/stl.zip: every part of a version as its own STL, in one zip."""
import asyncio
import io
import zipfile
from types import SimpleNamespace

import pytest
import trimesh
from starlette.testclient import TestClient

import server


def ctx(user):
    return SimpleNamespace(request_context=SimpleNamespace(
        request=SimpleNamespace(state=SimpleNamespace(user=user))))


def run(coro):
    return asyncio.run(coro)


@pytest.fixture
def world(out_dir, monkeypatch):
    monkeypatch.setattr(server, "TOKEN", "secret")
    st = server.oauth.state
    ann, bob = st.create_user("Ann", "ann@example.com"), st.create_user("Bob", "bob@example.com")
    run(server.create_enclosure("case", 40, 30, 15, ctx=ctx(ann)))

    def client_for(user):
        c = TestClient(server.app, follow_redirects=False)
        c.cookies.set(server.SESSION_COOKIE, st.create_session(user["id"]))
        return c
    return SimpleNamespace(ann=ann, annc=client_for(ann), bobc=client_for(bob))


def test_zip_has_one_stl_per_part(world):
    r = world.annc.get("/api/models/case/stl.zip")
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "application/zip"
    assert 'filename="case_v1_stl.zip"' in r.headers["content-disposition"]
    parts = server.store.get("case")["versions"][0]["parts"]
    with zipfile.ZipFile(io.BytesIO(r.content)) as z:
        assert sorted(z.namelist()) == sorted(f"{n}.stl" for n in parts) == ["body.stl", "lid.stl"]
        for name, p in parts.items():
            data = z.read(f"{name}.stl")
            assert data == server.store.file("case", p["file"]).read_bytes()
            assert len(trimesh.load(io.BytesIO(data), file_type="stl").faces)


def test_version_picks_that_versions_files(world):
    run(server.update_model("case", {"inner_x": 60}, ctx=ctx(world.ann)))

    def body(query):
        r = world.annc.get(f"/api/models/case/stl.zip{query}")
        assert r.status_code == 200, r.text
        with zipfile.ZipFile(io.BytesIO(r.content)) as z:
            return r.headers["content-disposition"], z.read("body.stl")
    old, new, current = body("?version=1"), body("?version=2"), body("")
    assert "case_v1_stl.zip" in old[0] and "case_v2_stl.zip" in new[0]
    assert old[1] != new[1] and current == new


def test_errors(world):
    assert world.annc.get("/api/models/nope/stl.zip").status_code == 404
    assert world.annc.get("/api/models/case/stl.zip?version=x").status_code == 400
    assert world.annc.get("/api/models/case/stl.zip?version=99").status_code in (400, 404)


def test_pruned_version_says_so(world, monkeypatch):
    real = server.Store.current
    monkeypatch.setattr(server.Store, "current", staticmethod(lambda m: {**real(m), "pruned": True}))
    r = world.annc.get("/api/models/case/stl.zip")
    assert r.status_code == 400 and "pruned" in r.json()["error"]


def test_private_is_hidden_and_public_is_readable(world):
    assert world.bobc.get("/api/models/case/stl.zip").status_code == 404
    world.annc.post("/api/models/case", json={"action": "set_visibility", "visibility": "public"})
    assert world.bobc.get("/api/models/case/stl.zip").status_code == 200


def test_viewer_links_the_zip():
    html = (server.WEB / "viewer.html").read_text()
    assert 'id="stlzip"' in html and "/stl.zip?version=${ver.version}" in html
