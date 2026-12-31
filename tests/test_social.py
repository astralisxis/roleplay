from conftest import login
from test_community import published


def test_publish_selected_only(env):
    client, author, owner = published(env)
    reader = login(env, 678)
    base = "/api/v1/"
    assert client.get(base + "community/authors", headers=reader).json()[0]["id"] == 1
    client.put(
        base + "admin/models",
        headers=owner,
        json={"remote_id": "test", "name": "Model", "enabled": True},
    )
    for user in (author, reader):
        client.post(
            base + "chats", headers=user, json={"character_id": 1, "model_id": 1}
        )
    url = base + "branches/1/stories"
    data = {
        "title": "Selected",
        "excerpts": [{"id": 1, "content": "Hello"}],
        "confirmed": True,
    }
    assert client.post(url, headers=reader, json=data).status_code == 404
    assert (
        client.post(url, headers=author, json={**data, "confirmed": False}).status_code
        == 422
    )
    assert (
        client.post(
            url,
            headers=author,
            json={**data, "excerpts": [{"id": 2, "content": "Hello"}]},
        ).status_code
        == 409
    )
    sid = client.post(url, headers=author, json=data).json()["id"]
    path = base + "stories/" + sid
    assert client.get(path, headers=reader).status_code == 404
    assert (
        client.patch(
            base + "admin/stories/" + sid,
            headers=owner,
            json={"status": "published", "reason": "reviewed"},
        ).status_code
        == 200
    )
    r = client.get(path, headers=reader).json()
    assert r == {
        "title": "Selected",
        "character": "Mira",
        "character_id": 1,
        "excerpts": [{"role": "intro", "content": "Hello"}],
    }
    assert client.delete(path, headers=reader).status_code == 404
    assert client.patch(base + "notifications/1", headers=reader).status_code == 404
    assert client.patch(base + "notifications/1", headers=author).status_code == 200
    assert (
        client.get(base + "notifications", headers=author).json()[0]["status"] == "read"
    )
    assert client.delete(path, headers=author).status_code == 200
    assert client.get(path, headers=reader).status_code == 404
    assert (
        client.get(base + "branches/1/messages", headers=author).json()[0]["content"]
        == "Hello"
    )
    sid = client.post(url, headers=author, json=data).json()["id"]
    path = base + "stories/" + sid
    assert (
        client.patch(
            base + "admin/stories/" + sid,
            headers=owner,
            json={"status": "published", "reason": "reviewed"},
        ).status_code
        == 200
    )
    with client.app.state.pool.connection() as db:
        db.execute("DELETE FROM messages WHERE id=1")
    assert client.get(path, headers=reader).status_code == 404


def test_comment_report_moderation(env):
    client, author, owner = published(env)
    reader = login(env, 987)
    base = "/api/v1/"
    comments = base + "characters/1/comments"
    mid = client.post(
        comments, headers=author, json={"content": "Example comment"}
    ).json()["id"]
    target = f"{base}comments/{mid}/report"
    report = {"category": "spam", "reason": "Example report"}
    assert client.post(target, headers=reader, json=report).status_code == 404
    queue = base + "admin/moderation"
    assert (
        client.patch(
            f"{queue}/comment/{mid}",
            headers=owner,
            json={"status": "published", "reason": "valid"},
        ).status_code
        == 200
    )
    assert client.post(target, headers=reader, json=report).status_code == 202
    assert client.post(target, headers=reader, json=report).status_code == 409
    item = client.get(queue, headers=owner).json()[0]
    assert item["comment_text"] == "Example comment" and item["character"] == "Mira"
    url = queue + "/report/" + str(item["id"])
    decision = {
        "status": "resolved",
        "reason": "Confirmed complaint",
        "hide_comment": True,
    }
    assert client.patch(url, headers=reader, json=decision).status_code in (401, 403)
    assert client.patch(url, headers=owner, json=decision).status_code == 200
    assert not client.get(comments, headers=reader).json()
    assert not client.get(queue, headers=owner).json()
    assert any(
        x["action"] == "moderation.comment.hidden"
        for x in client.get(base + "admin/audit", headers=owner).json()
    )
