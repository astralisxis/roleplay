from conftest import admin, login


def test_owner_editorial_version_and_badges(env):
    client, _, _ = env
    h = login(env)
    owner, _ = admin(env)
    path = "/api/v1/admin/characters"
    data = {
        "author_id": 1,
        "profile": {
            "name": "Hero",
            "opening": "Hello",
            "description": "Test",
            "visibility": "public",
        },
        "reason": "New hero",
    }
    assert client.post(path, headers=h, json=data).status_code == 403
    assert client.post(path, headers=owner, json=data).json()["status"] == "review"
    path += "/1"
    data["version"] = 1
    data["profile"]["name"] = "Updated"
    assert client.put(path, headers=owner, json=data).json()["version"] == 2
    assert client.put(path, headers=owner, json=data).status_code == 409
    decision = {
        "version": 2,
        "status": "published",
        "featured": True,
        "popular_badge": True,
        "pinned": True,
        "reason": "Checked",
    }
    assert client.patch(path, headers=owner, json=decision).status_code == 200
    hero = client.get("/api/v1/catalog/characters?view=featured", headers=h).json()[0]
    assert hero["name"] == "Updated" and hero["popular_badge"] and hero["pinned"]
    assert len(client.get(path + "/history", headers=owner).json()) == 3
    assert (
        client.patch(
            path, headers=owner, json={**decision, "status": "deleted"}
        ).status_code
        == 200
    )
    assert client.get("/api/v1/characters/1", headers=h).status_code == 404


def test_private_version_review_and_filters(env):
    client, _, _ = env
    h = login(env)
    other = login(env, 444)
    staff, _ = admin(env)
    body = dict(
        name="Mira",
        description="Writer",
        opening="Hello",
        notes="private",
        genres=["Drama"],
        gender="F",
    )
    url = "/api/v1/characters/1"
    assert (
        client.post("/api/v1/characters", headers=h, json=body).json()["version"] == 1
    )
    assert client.get(url, headers=other).status_code == 404
    assert client.put(url, headers=other, json=body).status_code == 404
    assert (
        client.put(url, headers=h, json={**body, "visibility": "public"}).json()[
            "version"
        ]
        == 2
    )
    assert client.get(url, headers=other).status_code == 404
    assert (
        client.patch(
            "/api/v1/admin/characters/1",
            headers=staff,
            json=dict(version=2, status="published", reason="checked"),
        ).status_code
        == 200
    )
    assert "notes" not in client.get(url, headers=other).json()["profile"]
    base = "/api/v1/catalog/characters?genre=drama&gender="
    assert len(client.get(base + "f", headers=other).json()) == 1
    assert client.get(base + "m", headers=other).json() == []
    assert (
        client.post(
            url + "/reaction", headers=other, json={"favorite": True}
        ).status_code
        == 200
    )
    assert client.delete(url, headers=h).status_code == 200
    assert client.get(url, headers=other).status_code == 404
    assert (
        client.get("/api/v1/catalog/characters?view=favorites", headers=other).json()
        == []
    )
