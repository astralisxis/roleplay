import json

from conftest import admin, login

from app import gateway


def published(env):
    client, config, _ = env
    user = login(env)
    owner, _ = admin(env)
    profile = dict(
        name="Mira",
        description="A writer",
        opening="Hello",
        genres=["Drama"],
        language="ru",
        visibility="public",
    )
    client.post("/api/v1/characters", headers=user, json=profile)
    client.patch(
        "/api/v1/admin/characters/1",
        headers=owner,
        json={"version": 1, "status": "published", "reason": "Reviewed"},
    )
    return client, user, owner


def test_author_social_comments_reports_and_moderation(env):
    client, a, staff = published(env)
    b = login(env, 456)
    aid = client.get("/api/v1/users/me", headers=a).json()["id"]
    bid = client.get("/api/v1/users/me", headers=b).json()["id"]
    assert client.get(f"/api/v1/authors/{aid}", headers=b).json()["followers"] == 0
    assert client.put(
        f"/api/v1/authors/{aid}/follow", headers=b, json={"following": True}
    ).json()["following"]
    assert (
        client.get("/api/v1/catalog/characters?view=following", headers=b).json()[0][
            "id"
        ]
        == 1
    )
    assert (
        client.put(
            f"/api/v1/authors/{bid}/follow", headers=b, json={"following": True}
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/v1/characters/1/comments",
            headers=b,
            json={"content": "I enjoyed this scene"},
        ).status_code
        == 202
    )
    own_comments = client.get("/api/v1/characters/1/comments", headers=b)
    assert own_comments.status_code == 200, own_comments.text
    assert own_comments.json()[0]["status"] == "review"
    assert client.get("/api/v1/characters/1/comments", headers=a).json() == []
    assert (
        client.post(
            "/api/v1/characters/1/report",
            headers=b,
            json={"category": "safety", "reason": "Needs moderator review"},
        ).status_code
        == 202
    )
    queue = client.get("/api/v1/admin/moderation", headers=staff).json()
    assert {row["kind"] for row in queue} == {"comment", "report"}
    comment = next(row for row in queue if row["kind"] == "comment")
    assert (
        client.patch(
            f"/api/v1/admin/moderation/comment/{comment['id']}",
            headers=staff,
            json={"status": "published", "reason": "Reviewed"},
        ).status_code
        == 200
    )
    assert (
        client.get("/api/v1/characters/1/comments", headers=b).json()[0]["content"]
        == "I enjoyed this scene"
    )
    report = next(row for row in queue if row["kind"] == "report")
    assert (
        client.patch(
            f"/api/v1/admin/moderation/report/{report['id']}",
            headers=staff,
            json={"status": "resolved", "reason": "Checked"},
        ).status_code
        == 200
    )


def test_builder_returns_private_reviewable_draft(env, monkeypatch):
    client, config, _ = env
    user = login(env)
    client.app.state.config.character_builder_model = "writer-test"
    client.app.state.config.ai_url = "https://test.invalid/v1"
    client.app.state.config.ai_key = "test-key"
    expected = dict(
        name="Mira",
        description="Quiet traveller",
        opening="The train slowed.",
        visibility="private",
    )
    monkeypatch.setattr(gateway, "complete", lambda *_: (json.dumps(expected), {}))
    response = client.post(
        "/api/v1/characters/draft",
        headers=user,
        json={"idea": "A quiet adult traveller meets the user."},
    )
    assert response.status_code == 200, response.text
    assert response.json()["visibility"] == "private"
    assert response.json()["name"] == "Mira"
    assert client.get("/api/v1/catalog/characters?view=mine", headers=user).json() == []


def test_catalog_combined_filters_recent_and_featured(env):
    client, user, owner = published(env)
    for query in [
        "genre=drama&gender=&language=ru&sort=rating",
        "view=recent",
        "view=recommended",
        "view=featured&published_after=2020-01-01T00:00:00",
    ]:
        response = client.get("/api/v1/catalog/characters?" + query, headers=user)
        assert response.status_code == 200, response.text
    with client.app.state.pool.connection() as db, db.transaction():
        db.execute("UPDATE characters SET featured=true WHERE id=1")
        db.execute(
            "INSERT INTO editorial_collections(name,description,enabled) VALUES('New voices','Editor picks',true)"
        )
        db.execute(
            "INSERT INTO editorial_collection_characters(collection_id,character_id) VALUES(1,1)"
        )
    collections = client.get("/api/v1/catalog/collections", headers=user).json()
    assert collections[0]["characters"][0]["id"] == 1


def test_admin_conversation_search_audit_and_star_prices(env):
    client, user, staff = published(env)
    uid = client.get("/api/v1/users/me", headers=user).json()["id"]
    with client.app.state.pool.connection() as db, db.transaction():
        model_id = db.execute(
            "INSERT INTO ai_models(name,remote_id,adapter,enabled) VALUES('Test','model','chat_completions',true) RETURNING id"
        ).fetchone()["id"]
        chat_id = db.execute(
            "INSERT INTO chats(user_id,character_id,title) VALUES(%s,1,'Searchable story') RETURNING id",
            (uid,),
        ).fetchone()["id"]
        branch_id = db.execute(
            "INSERT INTO story_branches(chat_id,character_id,version,model_id,title) VALUES(%s,1,1,%s,'Searchable story') RETURNING id",
            (chat_id, model_id),
        ).fetchone()["id"]
        db.execute(
            "INSERT INTO messages(branch_id,role,content) VALUES(%s,'user','A silver lighthouse on the coast')",
            (branch_id,),
        )
    results = client.post(
        "/api/v1/admin/conversations",
        headers=staff,
        json={"query": "silver lighthouse", "reason": "User safety investigation"},
    )
    assert results.status_code == 200, results.text
    assert results.json()[0]["branch_id"] == branch_id
    audit_rows = client.get("/api/v1/admin/audit", headers=staff).json()
    assert any(row["action"] == "conversation.view" for row in audit_rows)
    prices = client.get("/api/v1/admin/payments/packages", headers=staff)
    assert prices.status_code == 200, prices.text
    assert len(prices.json()) == 5
    changed = client.put(
        "/api/v1/admin/payments/packages/100",
        headers=staff,
        json={"stars": 99},
    )
    assert changed.status_code == 200, changed.text
