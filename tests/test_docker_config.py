from pathlib import Path
from types import SimpleNamespace

import yaml
from fastapi.testclient import TestClient
from starlette.datastructures import Headers

from app.main import app, ip

ROOT = Path(__file__).resolve().parent.parent


def test_docker_compose_config():
    data = yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    services = data["services"]
    assert {"ogk-server", "caddy"}.issubset(services.keys())

    srv = services["ogk-server"]
    env = srv["environment"]
    assert str(env["OGK_SECURE"]) == "1"
    assert str(env["OGK_TRUST_PROXY"]) == "1"
    assert env["OGK_DB"] == "sqlite:////data/ogk.db"
    assert env["OGK_KEY"] == "/data/ogk_ed25519.pem"
    assert "ogk_data:/data" in srv["volumes"]
    assert srv["restart"] == "unless-stopped"

    hc = srv["healthcheck"]
    hc_cmd = " ".join(hc["test"]) if isinstance(hc["test"], list) else str(hc["test"])
    assert "/healthz" in hc_cmd

    caddy = services["caddy"]
    assert caddy["image"] == "caddy:2-alpine"
    assert caddy["restart"] == "unless-stopped"
    ports = [str(p) for p in caddy["ports"]]
    assert any(p.startswith("80:") or p == "80" for p in ports)
    assert any(p.startswith("443:") or p == "443" for p in ports)
    assert "OGK_SITE_ADDRESS" in caddy["environment"]
    assert "./Caddyfile:/etc/caddy/Caddyfile:ro" in caddy["volumes"]
    assert "caddy_data:/data" in caddy["volumes"]
    assert "caddy_config:/config" in caddy["volumes"]
    assert caddy["depends_on"]["ogk-server"]["condition"] == "service_healthy"

    volumes = data["volumes"]
    assert {"ogk_data", "caddy_data", "caddy_config"}.issubset(volumes.keys())


def test_caddyfile_content():
    text = (ROOT / "Caddyfile").read_text(encoding="utf-8")
    assert "OGK_SITE_ADDRESS" in text
    assert "reverse_proxy ogk-server:8000" in text
    assert "X-Forwarded-Proto" in text
    assert "X-Forwarded-For" in text
    assert "X-Real-IP" in text
    assert text.count("{") > 0
    assert text.count("{") == text.count("}")


def test_dockerfile_and_dockerignore():
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "FROM python:3.12-slim" in dockerfile
    assert "requirements.txt" in dockerfile
    assert "--no-cache-dir" in dockerfile
    assert "/data" in dockerfile
    assert "--proxy-headers" in dockerfile
    assert "--forwarded-allow-ips" in dockerfile

    dockerignore = (ROOT / ".dockerignore").read_text(encoding="utf-8")
    for entry in (".git", ".venv", "__pycache__", ".pytest_cache", "ogk.db*", "ogk_ed25519.pem", "agent_data"):
        assert entry in dockerignore


def test_healthz_endpoint():
    client = TestClient(app)
    r = client.get("/healthz")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}


def _fake_request(client_host="10.0.0.2", xff=None):
    hdrs = {"X-Forwarded-For": xff} if xff is not None else {}
    client = SimpleNamespace(host=client_host) if client_host is not None else None
    return SimpleNamespace(headers=Headers(hdrs), client=client)


def test_ip_reads_xff_when_proxy_trusted(monkeypatch):
    monkeypatch.delenv("OGK_SECURE", raising=False)
    monkeypatch.setenv("OGK_TRUST_PROXY", "1")
    assert ip(_fake_request("10.0.0.2", "203.0.113.5, 10.0.0.1")) == "203.0.113.5"
    assert ip(_fake_request("10.0.0.2", "  198.51.100.9 ")) == "198.51.100.9"
    assert ip(_fake_request("10.0.0.2", None)) == "10.0.0.2"
    assert ip(_fake_request(None, None)) == "?"


def test_ip_reads_xff_when_secure(monkeypatch):
    monkeypatch.setenv("OGK_SECURE", "1")
    monkeypatch.delenv("OGK_TRUST_PROXY", raising=False)
    assert ip(_fake_request("10.0.0.2", "203.0.113.7, 172.18.0.1")) == "203.0.113.7"


def test_ip_ignores_xff_when_disabled(monkeypatch):
    monkeypatch.delenv("OGK_SECURE", raising=False)
    monkeypatch.delenv("OGK_TRUST_PROXY", raising=False)
    assert ip(_fake_request("127.0.0.1", "203.0.113.5")) == "127.0.0.1"
    assert ip(_fake_request(None, "203.0.113.5")) == "?"
