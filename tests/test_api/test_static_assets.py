from pathlib import Path

from fastapi.testclient import TestClient

from opentrainer.api.app import create_app


def test_spa_assets_have_safe_cache_headers_and_api_is_not_captured(
    tmp_path: Path,
) -> None:
    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text("<html><body>app</body></html>")
    (tmp_path / "assets" / "index-abc.js").write_text("console.log('ok')")
    client = TestClient(create_app(web_root=tmp_path), base_url="http://localhost")

    root = client.get("/")
    assert root.status_code == 200
    assert root.headers["cache-control"] == "no-cache"
    csp = root.headers["content-security-policy"]
    assert "default-src 'self'" in csp
    assert "connect-src 'self'" in csp
    assert "img-src 'self' data: https://tile.openstreetmap.org" in csp
    assert "tile.openstreetmap.org" not in csp.split("connect-src", 1)[1].split(";", 1)[0]
    assert root.headers["referrer-policy"] == "no-referrer"
    assert root.headers["x-content-type-options"] == "nosniff"

    asset = client.get("/assets/index-abc.js")
    assert asset.status_code == 200
    assert asset.headers["cache-control"] == "public, max-age=31536000, immutable"

    deep_link = client.get("/activities/42")
    assert deep_link.status_code == 200
    assert deep_link.text == "<html><body>app</body></html>"
    assert deep_link.headers["referrer-policy"] == "no-referrer"

    api_miss = client.get("/api/v1/does-not-exist")
    assert api_miss.status_code == 404
    assert api_miss.json()["error"]["code"] == "not_found"


def test_spa_rejects_traversal_symlink_and_explicit_external_file_requests(
    tmp_path: Path,
) -> None:
    web_dist = tmp_path / "web_dist"
    web_dist.mkdir()
    (web_dist / "index.html").write_text("<html>spa</html>")

    (tmp_path / "config.py").write_text("SECRET_CONFIG_PY")
    (tmp_path / "config.toml").write_text("SECRET_CONFIG_TOML")
    (tmp_path / "api").mkdir()
    (tmp_path / "api" / "app.py").write_text("SECRET_API_SOURCE")
    (tmp_path / "upper-secret.txt").write_text("SECRET_UPPER")
    (web_dist / "symlink.py").symlink_to(tmp_path / "config.py")

    client = TestClient(create_app(web_root=web_dist), base_url="http://localhost")

    for url in (
        "/%2e%2e/config.py",
        "/%2e%2e/config.toml",
        "/%2e%2e/api/app.py",
        "/%2e%2e//config.py",
        "/%2e%2e/%2e%2e/upper-secret.txt",
        "/symlink.py",
        "/missing.js",
    ):
        response = client.get(url)
        assert response.status_code == 404, url
        assert "SECRET_" not in response.text, url
