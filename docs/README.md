# hydra-mcp documentation

- [Getting started](getting-started.md): install, connect accounts, set up your AI apps
- [Claude Desktop](clients/claude-desktop.md): local bridge, no tunnel
- [claude.ai and mobile](clients/claude-ai.md): tunnel, OAuth login, managing access
- [Connector guides](connectors.md): per-service requirements, multi-account notes, pitfalls (generated from the connector library)
- [Local servers (stdio)](local-servers.md): run `npx`/`uvx` MCP servers once per account
- [How it works](architecture.md): broker and router modes, OAuth flows, storage, code map
- [Security model](security.md): what is stored and encrypted, threat model, hardening
- [Running on a VPS](deploy-vps.md): always on, HTTPS with Caddy, admin page on your tailnet only
- [Configuration](configuration.md): settings, data directory, running in the background
- [Troubleshooting](troubleshooting.md): common errors and fixes
- [Maintainers](maintainers.md): releases, repository settings
