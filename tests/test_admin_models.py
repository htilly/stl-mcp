"""The admin's Models page: every model on the server, grouped by user, collapsed by default."""
import asyncio
from types import SimpleNamespace

import pytest
from starlette.testclient import TestClient

import server
from test_admin_users import BOX, as_user, ctx


@pytest.fixture
def world(out_dir, monkeypatch):
    monkeypatch.setattr(server, "TOKEN", "secret")
    st = server.oauth.state
    admin = server._admin()
    zoe, adam, idle = (st.create_user(n, f"{n.lower()}@example.com") for n in ("Zoe", "adam", "Idle"))
    for user, name in ((zoe, "zoe-one"), (adam, "adam-box"), (zoe, "zoe-two")):
        asyncio.run(server.create_model(name, BOX, ctx=ctx(user)))
    return SimpleNamespace(admin=admin, zoe=zoe, adam=adam, idle=idle, client=as_user(admin))


def groups(c):
    r = c.get("/api/admin/models")
    assert r.status_code == 200
    return r.json()["users"]


def test_models_are_grouped_by_user_sorted_by_name(world):
    got = groups(world.client)
    # case-insensitive by name; users without models are left out
    assert [u["display_name"] for u in got] == ["adam", "Zoe"]
    assert got[1]["id"] == world.zoe["id"] and got[1]["email"] == "zoe@example.com"
    assert [m["name"] for m in got[1]["models"]] == ["zoe-two", "zoe-one"]  # latest change first


def test_rows_match_the_library(world):
    library = {m["id"]: m for m in world.client.get("/api/models").json()["models"]}
    rows = {m["id"]: m for u in groups(world.client) for m in u["models"]}
    assert len(rows) == 3 and rows == library
    assert all(m["visibility"] == "private" for m in rows.values())


def test_models_without_an_owner_come_last(world):
    server.store.create("orphan", "csg", BOX)
    last = groups(world.client)[-1]
    assert last["id"] is None and [m["name"] for m in last["models"]] == ["orphan"]


def test_members_and_visitors_cannot_reach_it(world):
    for path in ("/admin/models", "/api/admin/models"):
        assert as_user(world.zoe).get(path).status_code == 403
        assert TestClient(server.app, follow_redirects=False).get(path).status_code == 401


def test_page_is_an_admin_tab_with_collapsed_groups(world):
    page = world.client.get("/admin/models")
    assert page.status_code == 200 and 'href="/admin/models" aria-current="page"' in page.text
    assert '<details class="group owner"' in page.text and "const open = new Set();" in page.text
    for other in ("/admin", "/admin/users", "/admin/load", "/admin/feedback", "/admin/design"):
        assert 'href="/admin/models"' in world.client.get(other).text
