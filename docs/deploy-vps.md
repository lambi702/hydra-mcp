# Running hydra-mcp on a VPS

On your laptop, hydra-mcp only works while the laptop is awake, and claude.ai needs a tunnel to
reach it. On a small server it is always on, has its own HTTPS address, and every app (claude.ai,
Claude Desktop, Claude Code, Cursor, on any machine) uses the same accounts.

This guide sets up a Linux VPS with Docker. Files are in [`deploy/vps/`](../deploy/vps/). A
variant [without Docker](#without-docker) is at the end.

## The shape of it

```
                internet                                      your tailnet (your devices only)
  claude.ai, Claude Desktop, Claude Code elsewhere          your browser, Claude Code on laptop
                    │                                                    │
       https://hydra.example.com                         https://my-vps.tail1234.ts.net:8443
                    │                                                    │
  ┌─────────────────┼──── VPS ───────────────────────────────────────────┼─────────────────┐
  │        Caddy :443 (Let's Encrypt)                        tailscale serve :8443          │
  │        forwards only /mcp, the OAuth                     TLS ends here, raw TCP          │
  │        login of apps, /.well-known/*                     forwarded, nothing added        │
  │                    │                                                 │                 │
  │                    └──────────────►  hydra-mcp  127.0.0.1:8765  ◄────┘                 │
  │                                      (Docker volume: database, vault key, admin token) │
  └────────────────────────────────────────────────────────────────────────────────────────┘
```

Two doors, two audiences:

| Door | Who | What answers | hydra-mcp setting |
| --- | --- | --- | --- |
| `https://<your domain>` through Caddy | the internet | `/mcp`, `/oauth/register|authorize|token|revoke`, `/.well-known/oauth-*`, `/healthz` | `HYDRA_MCP_EXTERNAL_URL` |
| `https://<vps>.<tailnet>.ts.net:8443` through `tailscale serve` | your Tailscale devices | everything: admin page, provider callbacks, `/mcp` | `HYDRA_MCP_PUBLIC_URL` |

### Why the admin page is safe this way

hydra-mcp already separates the two kinds of traffic on a laptop with a tunnel (see
[security](security.md#the-external-url)); the VPS setup reuses that exactly, with no special
code:

1. **The container's port is published on the VPS's loopback only** (`127.0.0.1:8765`). Docker
   writes its own firewall rules and bypasses `ufw`, so a `8765:8765` mapping would be open to the
   world whatever `ufw` says. `127.0.0.1:` prevents that.
2. **Caddy forwards only the public paths** and answers 404 for everything else (the `@public`
   matcher in the Caddyfile). A test keeps that list identical to the proxy's own.
3. **hydra-mcp itself refuses the rest anyway.** Its exposure guard treats a request as external
   when its `Host` is the external name *or* when it carries a forwarding header
   (`X-Forwarded-For`, `Forwarded`, ...). Caddy always adds `X-Forwarded-For`, so even a request
   that forged `Host: my-vps.tail1234.ts.net` through Caddy only reaches public paths.
4. **The admin door adds nothing.** `tailscale serve --tls-terminated-tcp` decrypts TLS and passes
   the raw bytes to `127.0.0.1:8765`: no forwarding header, and the `Host` is the tailnet name your
   browser typed. hydra-mcp sees a local request, like on your laptop. (The HTTP mode,
   `tailscale serve --https`, works at the HTTP level and can add forwarding headers; hydra-mcp
   would then hide the admin page from it. Use the TCP mode.)
5. **Only your tailnet can open that door.** The `ts.net` name resolves to a `100.x` address that
   only devices logged into your tailnet can route to. Its certificate is public (certificate
   transparency logs list the name), the service is not.

Provider logins (Atlassian, Linear, Google, ...) end with your browser being sent to
`<public URL>/oauth/callback`. Because the public URL is the tailnet address, that happens on the
tailnet, never on the internet. It is HTTPS, so providers that refuse non-local `http` callbacks
accept it.

## What you need

- A Linux VPS (any provider; 1 vCPU and 512 MB RAM are plenty) with SSH access and
  [Docker Engine with the compose plugin](https://docs.docker.com/engine/install/).
- A DNS name pointing to the VPS: an A record (and AAAA for IPv6) such as
  `hydra.example.com`. No domain? `203-0-113-9.sslip.io` (your IP with dashes) resolves to that IP
  and works with Let's Encrypt.
- Ports 80 and 443 open to the internet (80 is needed for the certificate challenge).
- A [Tailscale](https://tailscale.com) account, with **MagicDNS** and **HTTPS certificates**
  enabled in the admin console (DNS page). Your laptop is already on the tailnet.

## Set it up

### 1. Firewall

With `ufw` (adapt to your provider's firewall if it has one in front of the VPS):

```bash
sudo ufw allow OpenSSH
sudo ufw allow 80/tcp
sudo ufw allow 443/tcp
sudo ufw allow 443/udp           # HTTP/3, optional
sudo ufw allow in on tailscale0  # your tailnet reaches the VPS
sudo ufw enable
```

Do not open 8765 or 8443. Port 8443 is served by Tailscale on the tailnet interface only.

### 2. Tailscale and the admin door

```bash
curl -fsSL https://tailscale.com/install.sh | sh
sudo tailscale up
tailscale status --self --json | python3 -c 'import json,sys; print(json.load(sys.stdin)["Self"]["DNSName"].rstrip("."))'
# -> my-vps.tail1234.ts.net
sudo tailscale serve --bg --tls-terminated-tcp=8443 tcp://127.0.0.1:8765
```

`--bg` keeps the configuration across reboots. `tailscale serve status` shows it;
`sudo tailscale serve --tls-terminated-tcp=8443 off` removes it. The first HTTPS connection
gets the certificate, which can take a few seconds.

Why 8443 and not 443: Caddy already listens on 443 on every interface, so the tailnet door uses
another port to avoid any doubt about who answers.

### 3. hydra-mcp and Caddy

```bash
git clone https://github.com/lambi702/hydra-mcp.git
cd hydra-mcp
git checkout v0.2.0        # or stay on main for the latest changes
cd deploy/vps
cp .env.example .env
nano .env                  # HYDRA_DOMAIN and HYDRA_ADMIN_URL
```

```ini
HYDRA_DOMAIN=hydra.example.com
HYDRA_ADMIN_URL=https://my-vps.tail1234.ts.net:8443
```

```bash
docker compose up -d --build
docker compose ps                       # both "running", hydra-mcp "healthy"
docker compose logs caddy | grep -i certificate   # "certificate obtained successfully"
```

The build takes a few minutes the first time (it compiles the admin page). Compose reads
`.env` from `deploy/vps/`, so run `docker compose` commands from that folder.

### 4. Open the admin page

```bash
docker compose exec hydra-mcp hydra-mcp admin-token
```

On a device in your tailnet, open `https://my-vps.tail1234.ts.net:8443/admin/` and paste the token
(or open `https://my-vps.tail1234.ts.net:8443/admin/#token=<token>`). The token is the key to
everything: keep it in a password manager.

### 5. Connect accounts

As on a laptop ([getting started](getting-started.md)). Connectors with automatic registration
(Atlassian, Linear, Notion, ...) just work. For connectors where you create an OAuth app by hand
(Google, GitHub, Slack, Asana), the callback to register is the one the admin page shows:
`https://my-vps.tail1234.ts.net:8443/oauth/callback`.

### 6. Connect your apps

| App | URL | How it signs in |
| --- | --- | --- |
| claude.ai, Claude mobile, Claude Desktop custom connector | `https://hydra.example.com/mcp` | OAuth: a consent page asks which hydra-mcp client and the admin token. See [claude.ai](clients/claude-ai.md). |
| Claude Code, Cursor, VS Code on a device in your tailnet | `https://my-vps.tail1234.ts.net:8443/mcp` | the client key (`hmcp_…`) from the Clients page. Never leaves your tailnet. |
| The same apps on a machine outside your tailnet | `https://hydra.example.com/mcp` | the client key, over the internet (HTTPS). |

The setup snippets on the Clients page use the tailnet URL (`HYDRA_ADMIN_URL`), so on a tailnet
device you can paste them as they are; elsewhere, replace it with the public one.

### 7. Check it from the outside

From your laptop:

```bash
deploy/vps/check.sh https://hydra.example.com https://my-vps.tail1234.ts.net:8443
```

It checks that the internet gets `/mcp` and the OAuth metadata, gets 404 for the admin page, the
admin API, provider callbacks and router mode, that port 8765 is closed, and that the tailnet
reaches the admin page.

## Operating it

**Logs:** `docker compose logs -f hydra-mcp` (and `caddy` for access logs, in JSON).

**Update:**

```bash
cd hydra-mcp && git fetch --tags && git checkout v0.3.0   # or: git pull on main
cd deploy/vps && docker compose up -d --build
```

The database migrates itself on start. Back up first (below).

**Back up.** Everything is in the `hydra-mcp-vps_data` volume. Take a consistent copy of the
database without stopping, then copy the files out:

```bash
docker compose exec hydra-mcp python -c "import sqlite3; sqlite3.connect('/data/hydra-mcp.sqlite3').backup(sqlite3.connect('/data/backup.sqlite3'))"
docker compose cp hydra-mcp:/data/backup.sqlite3 ./hydra-mcp-$(date +%F).sqlite3
docker compose cp hydra-mcp:/data/vault.key ./vault.key   # once; store it apart from the backups
docker compose exec hydra-mcp rm /data/backup.sqlite3
```

A database backup without `vault.key` reveals which services and identities you use, not the
tokens. Keep `vault.key` somewhere else (a password manager): with both, anyone can use your
accounts. Losing `vault.key` means reconnecting every account.

**Restore** on a new server: start the stack once, stop it, copy both files into the volume, start
it again:

```bash
docker compose stop hydra-mcp
docker compose cp ./hydra-mcp-2026-12-08.sqlite3 hydra-mcp:/data/hydra-mcp.sqlite3
docker compose cp ./vault.key hydra-mcp:/data/vault.key
docker compose run --rm --user root --entrypoint chown hydra-mcp -R hydra:hydra /data
docker compose start hydra-mcp
```

Keep the same `HYDRA_ADMIN_URL` on the new server (same tailnet name, or rename the new machine
to it in Tailscale), otherwise see the next section.

## Moving from your laptop

The simplest path is to start fresh on the VPS and connect your accounts again: it takes a minute
per account, and the laptop keeps working until you switch your apps.

Copying `~/.hydra-mcp` from the laptop also works for the accounts already connected (their
tokens refresh as before). But connectors with automatic registration registered the laptop's
callback (`http://127.0.0.1:8765/oauth/callback`), and the VPS uses the tailnet one: connecting a
*new* account to them fails with a redirect mismatch at the provider until you remove and add the
connector again. For OAuth apps you created by hand, add the new callback URL at the provider.

## Without Docker

The VPS needs Python 3.11 or newer, Node.js 20 or newer (to build the admin page once) and
[Caddy](https://caddyserver.com/docs/install) from your distribution's packages.

```bash
sudo useradd --system --home /var/lib/hydra-mcp --shell /usr/sbin/nologin hydra
git clone https://github.com/lambi702/hydra-mcp.git && cd hydra-mcp && git checkout v0.2.0
make build                                   # admin page into the Python package
sudo python3 -m venv /opt/hydra-mcp/venv
sudo /opt/hydra-mcp/venv/bin/pip install ./proxy

sudo mkdir -p /etc/hydra-mcp
sudo tee /etc/hydra-mcp/env >/dev/null <<'EOF'
HYDRA_MCP_PUBLIC_URL=https://my-vps.tail1234.ts.net:8443
HYDRA_MCP_EXTERNAL_URL=https://hydra.example.com
HYDRA_MCP_STDIO_ENABLED=false
EOF
sudo cp deploy/vps/hydra-mcp.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now hydra-mcp

# Caddy: same Caddyfile, pointing at the loopback
sudo cp deploy/vps/Caddyfile /etc/caddy/Caddyfile
sudo systemctl edit caddy     # add the two lines below, save
#   [Service]
#   Environment=HYDRA_DOMAIN=hydra.example.com HYDRA_UPSTREAM=127.0.0.1:8765
sudo systemctl restart caddy

sudo tailscale serve --bg --tls-terminated-tcp=8443 tcp://127.0.0.1:8765
sudo -u hydra HYDRA_MCP_DATA_DIR=/var/lib/hydra-mcp /opt/hydra-mcp/venv/bin/hydra-mcp admin-token
```

The unit runs hydra-mcp as the `hydra` user, listening on `127.0.0.1` only, with its data in
`/var/lib/hydra-mcp` (mode 0700) and systemd's sandboxing on (read-only system, no home folders,
no new privileges). If you want local (stdio) servers, set `HYDRA_MCP_STDIO_ENABLED=true`, install
Node.js/uv for the `hydra` user, and loosen `ProtectHome` if they need a real home folder.

## Security: what changes on a server

Read with [the security model](security.md); this is the difference.

- **TLS ends on your VPS** (Caddy for the internet, Tailscale for the tailnet), not at a tunnel
  provider. Nobody between the app and your server sees tool calls or tokens.
- **The hosting provider is now inside the trust boundary.** It can read the VPS's disk and
  memory, so the database *and* `vault.key`. Choose a provider you would trust with your mail and
  tickets; this is the main cost of a VPS compared with your laptop.
- **The admin token crosses the internet once per app login**, typed on the consent page over
  HTTPS. Ten wrong tokens in ten minutes lock the form. Use the generated 43-character token,
  never a short one in `HYDRA_MCP_ADMIN_TOKEN`.
- **Local (stdio) servers are off** in this setup, so the admin page cannot start programs on the
  server.
- **Tailscale access rules** decide which devices and people on your tailnet reach port 8443. The
  default policy lets every member reach everything: if you share your tailnet, add a rule so only
  you reach the VPS on 8443.
- **Updates:** turn on unattended security upgrades for the OS, and update hydra-mcp with releases.

## Troubleshooting

- **Caddy: "challenge failed" / no certificate.** The DNS record does not point to this VPS yet,
  or port 80 is closed (provider firewall). `docker compose logs caddy` says which. Fix, then
  `docker compose restart caddy`.
- **`docker compose up` says `set HYDRA_DOMAIN` or `set HYDRA_ADMIN_URL`.** `.env` is missing or
  not in `deploy/vps/`.
- **The admin page answers 404 on the tailnet address.** The request was seen as external: check
  `tailscale serve status` shows a TCP forwarder (`--tls-terminated-tcp`), not an `https://`
  proxy, and that `HYDRA_ADMIN_URL` is not the same name as `HYDRA_DOMAIN`.
- **The tailnet address does not load.** HTTPS certificates are not enabled in the tailnet, or the
  device is not logged into Tailscale. `tailscale serve status` and `tailscale cert <name>` on the
  VPS help.
- **A provider says "redirect_uri mismatch".** The callback registered at the provider is not
  `HYDRA_ADMIN_URL/oauth/callback` (see [moving from your laptop](#moving-from-your-laptop)).
- **claude.ai says it cannot connect.** Run `check.sh`; `/.well-known/oauth-authorization-server`
  must answer with `issuer` = `https://<HYDRA_DOMAIN>`.
