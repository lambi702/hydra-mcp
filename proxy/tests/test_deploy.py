"""The VPS deployment (deploy/vps): Caddy's path filter matches the proxy's own, and the two doors
of a VPS (Caddy on the internet, `tailscale serve` on the tailnet) reach what they should."""

from __future__ import annotations

import re
from pathlib import Path

import httpx
import pytest

from hydra_mcp.app import PUBLIC_PATHS, PUBLIC_PREFIXES, create_app
from hydra_mcp.settings import Settings
from hydra_mcp.store import Store

DEPLOY = Path(__file__).resolve().parents[2] / "deploy" / "vps"
needs_checkout = pytest.mark.skipif(not DEPLOY.is_dir(), reason="deploy/ is not in this tree")

ADMIN = "test-admin-token"
H = {"Authorization": f"Bearer {ADMIN}"}
TAILNET = "https://vps.tail1234.ts.net:8443"  # HYDRA_MCP_PUBLIC_URL: the admin page
DOMAIN = "https://hydra.example.com"  # HYDRA_MCP_EXTERNAL_URL: Caddy
# What Caddy's reverse_proxy adds to every request it forwards.
CADDY = {"X-Forwarded-For": "203.0.113.9", "X-Forwarded-Proto": "https"}


@needs_checkout
def test_caddy_forwards_exactly_the_public_paths():
    caddyfile = (DEPLOY / "Caddyfile").read_text()
    line = re.search(r"^\s*@public path (.+)$", caddyfile, re.M)
    assert line, "the Caddyfile must define @public"
    caddy = set(line.group(1).split())
    expected = set(PUBLIC_PATHS) | {f"{p}*" for p in PUBLIC_PREFIXES}
    assert caddy == expected


@needs_checkout
def test_compose_publishes_the_proxy_on_loopback_only():
    compose = (DEPLOY / "compose.yaml").read_text()
    published = re.findall(r'^\s*- "([^"]*:8765)"', compose, re.M)
    assert published == ["127.0.0.1:8765:8765"]


@pytest.fixture
async def vps(tmp_path):
    settings = Settings(
        public_url=TAILNET,
        external_url=DOMAIN,
        data_dir=tmp_path,
        admin_token=ADMIN,
        admin_dist=None,
        stdio_enabled=False,
    )
    store = Store(":memory:")
    await store.open()
    app = create_app(settings, store=store, http=httpx.AsyncClient())
    transport = httpx.ASGITransport(app=app)
    # tailscale serve --tls-terminated-tcp forwards raw bytes: no header is added.
    tailnet = httpx.AsyncClient(transport=transport, base_url=TAILNET)
    internet = httpx.AsyncClient(transport=transport, base_url=DOMAIN, headers=CADDY)
    yield tailnet, internet
    await tailnet.aclose()
    await internet.aclose()
    await store.close()


async def test_tailnet_reaches_the_admin_page(vps):
    tailnet, _ = vps
    assert (await tailnet.get("/admin/api/status", headers=H)).status_code == 200
    assert (await tailnet.get("/admin/api/status")).status_code == 401
    # Provider logins come back here, in the browser on the tailnet.
    r = await tailnet.get("/oauth/callback?code=x&state=unknown")
    assert r.status_code == 400  # reached the handler (unknown state), not hidden


async def test_internet_reaches_only_public_paths(vps):
    _, internet = vps
    assert (await internet.get("/admin/api/status", headers=H)).status_code == 404
    assert (await internet.get("/oauth/callback?code=x&state=y")).status_code == 404
    assert (await internet.get("/a/anything/mcp")).status_code == 404
    assert (await internet.get("/healthz")).status_code == 200
    r = await internet.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "initialize"})
    assert r.status_code == 401
    meta = (await internet.get("/.well-known/oauth-authorization-server")).json()
    assert meta["issuer"].rstrip("/") == DOMAIN


async def test_forged_host_through_caddy_stays_external(vps):
    # Someone on the internet sends the tailnet name as Host: Caddy's headers still give it away.
    _, internet = vps
    forged = {**H, "Host": "vps.tail1234.ts.net:8443"}
    assert (await internet.get("/admin/api/status", headers=forged)).status_code == 404
