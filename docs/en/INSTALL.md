# Installation (Windows, local development)

The original installation architecture is unchanged. This guide makes the prerequisites and paths explicit. It is based on the server README, CLI, configuration, and [HTTP/portal documentation](../http.md); a fresh end-to-end installation has not yet been independently verified for this snapshot.

## 1. Prerequisites

- Windows with PowerShell, Git (or an extracted server source tree), and [uv](https://docs.astral.sh/uv/).
- Python 3.12 (the repository pins this version; uv can manage it).
- Apache and PHP with PDO support for the chosen database, e.g. XAMPP. The recommended local database is SQLite.
- A separately obtained compatible PHP portal, game website, English S134 client and CDN. Neither this repository nor the private client patch repository contains the complete PHP portal. Obtain authorized copies before proceeding.
- A compatible Flash projector in an isolated local environment. Ruffle is an alternative offered by the portal, but compatibility is incomplete.

Do not expose this historical client or development server to the public internet. Flash is obsolete and unsupported; use a dedicated local environment and trusted files.

## 2. Directory layout

Example only (choose your own drive and paths):

```text
C:\wartune\wartune-reborn-emulator\    # this repository
C:\xampp\htdocs\wartune-reborn\
    portal\                           # external PHP portal, config.php
    game\                             # external S134 game website, xml/, images/
    cdn\                              # external English client asset tree
```

The original documentation assumes Apache port 8090 and a site under /wartune-reborn/. Configure Apache accordingly, or change the URLs to match your actual setup. The original environment used a mirror/link for the CDN. Normal directories also work if the same relative asset paths are served. The site root must provide the actual portal entry point, or use /wartune-reborn/portal/ directly.

The game website and CDN are distinct: the client's TEMPLATE_PATH points to the game site's XML directory, ResourcePath points to the CDN, and REQUEST_PATH points to the Python HTTP server. Keep the relative paths supplied with your compatible client; do not flatten the archives. See [client setup](CLIENT_SETUP.md).

## 3. Install the Python server

Open PowerShell in the server repository root. All relative paths in these commands are relative to that directory.

```powershell
uv sync
Copy-Item .env.example .env
```

Do not overwrite an existing .env when upgrading. Edit it for your environment; for local-only use these are example values:

```dotenv
WARTUNE_DATABASE_URL=sqlite+aiosqlite:///data/wartune.db
WARTUNE_BIND_HOST=127.0.0.1
WARTUNE_PUBLIC_HOST=127.0.0.1
WARTUNE_SITE_URL=http://127.0.0.1:8090/wartune-reborn/game/
WARTUNE_GAME_TIMEZONE=UTC
WARTUNE_RANKING_XML_DIR=C:/xampp/htdocs/wartune-reborn/game/xml
WARTUNE_RANKING_SECONDS=60
```

See [configuration](CONFIGURATION.md) for defaults and port settings. Keep the ranking directory writable by the Python server. Leave GM access disabled unless you need it and configure a shared secret. The server and PHP must use the same database file, not two SQLite files with similar relative paths.

## 4. Import game templates

Use the compatible original English template file. It may contain zlib-compressed XML despite its .xml extension. Make a separate pristine backup; do not use a repeatedly exported modified file as your original.

For a local file:

```powershell
uv run wartune-server templates import "C:\path\to\original\tempinfos.xml"
```

Alternatively, if you have a working authorized template URL, set WARTUNE_TEMPLATES_URL in .env and run:

```powershell
uv run wartune-server templates update
```

The update command requires a URL (configuration or explicit argument), downloads to WARTUNE_TEMPLATES_FILE, and imports into the database. The import command applies migrations automatically. It replaces the entire template catalog, so back up an existing database before reimporting. Original CDN URLs may no longer work. Do not depend on a live official service for a local installation.

The separate `uv run wartune-server db init` command initializes or migrates the database and can import WARTUNE_TEMPLATES_FILE if no catalog exists. It expects a usable catalog or local file. The direct import route above is preferable for a new setup.

## 5. Export the fork's client templates

This is important: the fork's CLI export adds client-facing title, quest label, fashion, composition, guild shop and marriage ring corrections. The client and server must use compatible template IDs and data. Back up any existing served file, then export to the game website's XML directory (the location served by TEMPLATE_PATH):

```powershell
uv run wartune-server templates export "C:\xampp\htdocs\wartune-reborn\game\xml\tempinfos.xml"
```

The export is zlib-compressed in the format expected by Flash. Do not open and resave it as plain text. Repeat this step after template updates or upgrades that change the export. The database retains the imported catalog; export overlays are intentional, not a bit-for-bit round trip. Restart the server after changing its imported templates.

## 6. Configure the PHP portal and start Apache

The portal is an external component; its source/configuration is not tracked in this server repository. The original portal uses `portal/config.php` for the DSN, portal/CDN/game website URLs, ticket lifetime and optional GM secret. Use the supplied portal's own config format; the exact external configuration has not been reviewed in this release audit.

- Point PDO at the same database used by Python, e.g. SQLite DSN `sqlite:C:/wartune/wartune-reborn-emulator/data/wartune.db`.
- Configure the CDN URL as the path serving the client assets, and the game URL as the separate game site.
- Ensure PHP has access to the database and its parent directory (including SQLite journal files).
- Start Apache/PHP on the configured web port. Verify the portal, game XML and CDN resources are reachable with the expected URLs.

If your supplied package does not contain a working portal and game site, this is a real installation blocker. The Python server's HTTP login endpoints are not a replacement for the PHP account/ticket portal.

## 7. Start the server

```powershell
uv run wartune-server run
```

The server applies outstanding migrations, loads templates, creates its RSA key if necessary, registers the game server in game_servers, and starts the HTTP, socket, WebSocket and optional Flash policy listeners. Default ports are 8080, 5000, 5001 and 843 respectively. Apache is a separate process (8090 in this example). Use Ctrl+C to stop the server before database or client changes.

The expected portal-generated config.xml advertises the actual Python HTTP and socket addresses, RSA public key, site identifier, game XML and CDN paths. Do not reuse a stale config.xml pointing at the official service.

## 8. First login

Open the portal, e.g. http://127.0.0.1:8090/wartune-reborn/portal/ (or the package's site root). Register an account, select the online local server, and open the play page. The original portal provides a Loading.swf URL for the Flash projector (File > Open), plus a Ruffle option.

Create a character. By default the tutorial is enabled. For local testing you may set WARTUNE_SKIP_TUTORIAL=true before restarting; this is not a repair for other broken quests.

Verify castle entry, one basic battle, reward collection and a logout/login cycle. If using the client patch set, follow [client setup](CLIENT_SETUP.md) before testing and clear stale client cache if necessary.

## Upgrading an existing installation

Stop the server and client, back up the database and template/asset files, update the server source, run uv sync, then restart to apply migrations. Export the client templates again. Deploy only a compatible client overlay when needed. Do not distribute or reuse somebody else's database, .env, private RSA key, account data or logs as an installation shortcut. No downgrade of a populated database is promised.

For failures, see [known issues](KNOWN_ISSUES.md) and [configuration](CONFIGURATION.md).
