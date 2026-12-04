# Configuration and administration

Settings are loaded from environment variables prefixed WARTUNE_ or from .env in the server root. See [config.py](../../src/wartune_server/config.py) for authoritative defaults and [Portuguese configuration reference](../configuracao.md) for advanced gameplay settings.

| Variable | Default | Purpose |
|---|---|---|
| WARTUNE_DATABASE_URL | sqlite+aiosqlite:///data/wartune.db | Database; MySQL+asyncmy and PostgreSQL+asyncpg also configured, but this release guide targets SQLite |
| WARTUNE_DATABASE_ECHO | false | SQL debug output |
| WARTUNE_SERVER_ID | 1 | Game server ID |
| WARTUNE_SERVER_NAME | S1 - Local | Display name |
| WARTUNE_SITE | local_0001 | Client site identifier |
| WARTUNE_BIND_HOST | 0.0.0.0 | Listener address; use 127.0.0.1 for local-only play |
| WARTUNE_PUBLIC_HOST | 127.0.0.1 | Client-advertised host |
| WARTUNE_HTTP_PORT | 8080 | Dynamic game HTTP |
| WARTUNE_SOCKET_PORT | 5000 | Game socket |
| WARTUNE_WEBSOCKET_PORT | 5001 | Ruffle bridge |
| WARTUNE_POLICY_PORT | 843 | Optional dedicated Flash policy listener |
| WARTUNE_SITE_URL | http://127.0.0.1:8090/wartune-reborn/game/ | Game site, image redirects |
| WARTUNE_TEMPLATES_FILE | data/templates/tempinfos.xml | Local source template |
| WARTUNE_TEMPLATES_URL | unset | Template update URL |
| WARTUNE_RSA_KEY_FILE | data/rsa_private.pem | Generated private key; keep secret |
| WARTUNE_EVENTS_FILE | data/events.json | Event catalog |
| WARTUNE_GAME_TIMEZONE | UTC | Event schedules and daily reset at 05:00 game time |
| WARTUNE_SKIP_TUTORIAL | false | Skip tutorial on login |
| WARTUNE_GM_SECRET | unset | Enables authenticated GM routes |
| WARTUNE_SOCKET_SESSION_TTL_SECONDS | 1800 | Unused/disconnected HTTP session lifetime |
| WARTUNE_IDLE_TIMEOUT_SECONDS | 300 | Idle socket timeout |
| WARTUNE_RANKING_XML_DIR | unset | Local directory served as TEMPLATE_PATH |
| WARTUNE_RANKING_SECONDS | 3600 | Ranking refresh interval in seconds |
| WARTUNE_LOG_DIR | logs | Log directory |
| WARTUNE_LOG_LEVEL | INFO | Logging level |
| WARTUNE_LOG_PACKETS | true | Decoded packet logging |

The portal has its own PHP configuration. It must use the same DB, site and server URLs. The game server registers its address and public RSA key in game_servers. Multiple instances are supported by configuration with different IDs/sites/ports, but multi-instance interoperability is not release-verified.

## Optional dungeon companions (off by default)

Companions are temporary server-controlled PvE room participants. They do not create real player accounts or persistent characters, and are not a complete simulated MMO population. Later fork changes give them independent class-aware builds, movement and concurrent battle participation. Their power and behavior are experimental; do not assume they reproduce human teammates.

The room handler enables companions only when the parsed game_settings value is JSON true. Absent a setting, they are disabled. To opt in on SQLite, stop the server, back up the DB, and run:

```sql
INSERT INTO game_settings (key, value) VALUES ('dungeon_companions', 'true')
ON CONFLICT(key) DO UPDATE SET value = excluded.value;
```

To return to default:

```sql
DELETE FROM game_settings WHERE key = 'dungeon_companions';
```

Restart after either change. This is independent of arena behavior. No new arena population or PvP companions are promised by the release.

## Rankings

Set WARTUNE_RANKING_XML_DIR to the actual local XML folder served by TEMPLATE_PATH, not a URL or unrelated CDN directory. If unset, the website may still serve stale rankings from the original mirror. A 60-second interval is reasonable for a local game. Only one server process should write a given ranking directory. Historical weekly/daily gains cannot be reconstructed; they are measured from installation onward.

## Events and game rules

The server loads game_settings and scheduled_announcements on startup. Back up the database, stop the server, edit JSON settings, then restart. The original [configuration guide](../configuracao.md) lists event dates, loot weights, battle coefficients, catacomb entry rules, farm and other settings. Event dates from old captures may be expired; a closed event is not necessarily an implementation bug. The game day resets at 05:00 in the configured timezone.

## GM tools

The external PHP admin panel is not included in the server repository. Set a strong WARTUNE_GM_SECRET and the same portal gm_secret only if needed; do not publish it or expose the routes. The documented authenticated kick and ban routes use X-GM-Secret. Fork commits add GM mail item grants and level setting; the external panel UI may not expose them unless updated separately. See [original administration documentation](../administracao.md).

Stop the server before direct character DB changes or use authenticated tools that coordinate the session. Otherwise the session can overwrite your edits. Never distribute a populated database or real login/packet logs.

## CLI and troubleshooting

```powershell
uv run wartune-server --help
uv run wartune-server db init
uv run wartune-server templates import "C:\path\to\tempinfos.xml"
uv run wartune-server templates export "C:\path\to\game\xml\tempinfos.xml"
uv run wartune-server run
```

Logs: logs/server.log for server events and exceptions; logs/packets.log for decoded packet traces. They can contain sensitive data. Disable packet logging for routine use if not needed. Back up the database before migration, template imports or GM edits.
