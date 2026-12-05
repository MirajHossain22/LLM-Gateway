from .conftest import auth


def test_dashboard_serves_built_files_without_exposing_admin_data(make_client, monkeypatch, tmp_path):
    monkeypatch.setattr("app.main.DASHBOARD_DIR", tmp_path)
    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text('<html><div id="root"></div></html>', encoding="utf-8")
    (tmp_path / "assets" / "app.js").write_text("console.log('dashboard');", encoding="utf-8")
    client = make_client()
    assert client.get("/").status_code == 200
    assert 'id="root"' in client.get("/").text
    assert client.get("/assets/app.js").status_code == 200
    assert client.get("/admin/status").status_code == 401
    assert client.get("/admin/status", headers=auth()).status_code == 401
    assert client.get("/v1/models", headers=auth()).status_code == 200


def test_dashboard_missing_build_has_actionable_error(make_client, monkeypatch, tmp_path):
    monkeypatch.setattr("app.main.DASHBOARD_DIR", tmp_path / "missing")
    client = make_client()
    response = client.get("/")
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "dashboard_not_built"
    assert client.get("/health").status_code == 200
