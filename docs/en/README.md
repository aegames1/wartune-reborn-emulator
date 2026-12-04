# Wartune Reborn emulator — English documentation

This is an experimental, non-commercial preservation fork of [Erycson's Wartune Reborn emulator](https://github.com/erycson/wartune-reborn-emulator). The original project implements the Legend Online / Wartune (7Road) Flash game server in Python with asyncio and a database-backed game world. This fork improves compatibility, campaign reconstruction, combat and progression. It is **not** a complete or official Wartune server.

The project is being concluded as an archival release. No public service, continued maintenance, complete progression, or faithful replication of every official mechanic is promised.

## Start here

| Document | Contents |
|---|---|
| [Installation](INSTALL.md) | Windows local setup, prerequisites, templates, portal and first login |
| [Configuration](CONFIGURATION.md) | Environment variables, optional companions, rankings, logs and administration |
| [Client setup](CLIENT_SETUP.md) | Compatible client, patch overlay and asset requirements |
| [Feature status](FEATURES.md) | Playtested, partial, missing and unverified systems |
| [Known issues](KNOWN_ISSUES.md) | Limitations, troubleshooting and release validation |
| [Changelog](CHANGELOG.md) | Major fork changes grouped by system |

For developer-level protocol and architecture information, see the [original Portuguese documentation](../README.md), particularly [protocol packets](../packets.md), [architecture](../arquitetura.md), and [implementation progress](../progresso.md). Those documents are preserved; their historical implementation statuses may predate the fork's latest fixes.

## Required components

- This Python server repository (Python 3.12, uv, database).
- A separately supplied PHP portal and game website.
- A compatible English S134 Flash client and CDN assets, including the game website's XML files.
- Optional client patch tools for the fork's display and compatibility corrections.

The server repository does not contain the full portal, client or CDN. Access to compatible files is a prerequisite, not something this repository can guarantee. Only use files you are authorized to use. Client and game assets remain subject to their respective rights. No license grant for proprietary material is implied; the upstream repository had no root license file at the time of this documentation review. Confirm permission before redistribution.

## Evidence and scope

The English documentation describes server revision `da74f28dd5a8aceeefdfae2e2df0d43d1b4734f7` (December 4, 2026), migration 0182, and the developer's late-November/early-December local gameplay. The separate client patch set was reviewed at revision `6796e5db4427d12b1050c1f8df55aa6777f044d5`. These are documentation audit references, not a declaration that a clean installation or a full test suite has passed. See [known issues](KNOWN_ISSUES.md) before starting.
