def test_ui_pages_are_not_served_by_flask(client):
    # The pages, app.js, and styles.css are served from S3, not by Flask.
    for path in ("/", "/01-overview.html", "/app.js", "/styles.css"):
        assert client.get(path).status_code == 404, path


def test_api_sends_cors_header(client):
    response = client.get("/inventory", headers={"Origin": "http://example.com"})
    assert response.headers["Access-Control-Allow-Origin"] == "*"


def test_health(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.get_json() == {"status": "ok"}


def test_inventory_lists_everything(client):
    body = client.get("/inventory").get_json()
    assert [space["space_id"] for space in body["spaces"]] == [1, 2, 3, 4, 5, 6]
    assert len(body["computers"]) == 6
    assert len(body["equipment"]) == 5


def test_inventory_shapes_match_the_spec(client):
    body = client.get("/inventory").get_json()
    assert body["spaces"][0] == {
        "space_id": 1,
        "space_name": "Station 01 - Cyberhound Rig",
        "description": "PC gaming desk with a 240Hz monitor.",
        "is_active": True,
    }
    assert body["spaces"][5]["is_active"] is False
    assert set(body["computers"][0]) == {"computer_id", "space_id", "hostname", "specs", "status"}
    assert set(body["equipment"][0]) == {"equipment_id", "item_name", "category", "serial_number", "status"}


def test_list_endpoints(client):
    assert len(client.get("/spaces").get_json()) == 6
    assert len(client.get("/computers").get_json()) == 6
    assert len(client.get("/equipment").get_json()) == 5
