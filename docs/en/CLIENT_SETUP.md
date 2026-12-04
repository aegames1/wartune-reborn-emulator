# Client setup and compatibility

The emulator targets the newer English S134 Wartune Reborn Flash client. Turkish and web-client layouts were used as reconstruction evidence, but the English Flash client is the runtime target. A random historical client or different build is not interchangeable.

The complete client and CDN are external prerequisites. This documentation does not supply proprietary files or grant redistribution rights. The existing private client repository is not required to be public.

## Separate components

- PHP portal: account registration, server list, play ticket, generated client configuration.
- Game website: TEMPLATE_PATH (XML files including exported tempinfos.xml, ranking XML), site images and other site resources.
- CDN: ResourcePath, SWF modules, image assets, maps, language and resource indexes.
- Python server: REQUEST_PATH and game sockets.

See [installation](INSTALL.md) and [original HTTP docs](../http.md). The private client patch repository is a patching/development tree; it is not itself a full CDN or portal.

## If a compatible prepatched asset tree is available

Use the exact supplied directory layout with Apache. Export the server templates to the game XML directory. No patch rebuild is needed merely to use an already matching client. Do not apply binary patches to an already patched baseline.

## If you have the separate patch set and authorized baseline

The client repository contains client_patchset/README.md, build.py, numbered patch definitions, original module inputs and reports. At the audited snapshot there are numbered patches 01–18. The patch set is build-specific: it checks exact hashes and modifies AVM2 bytecode/SWF tags and text resources. It is not a general compiler.

From the client repository's client_patchset directory:

```powershell
python build.py
```

The default builds an overlay from the checked-in ../originals/ to ../built/. To deploy directly into a matching live CDN (close Flash first):

```powershell
python build.py "C:\xampp\htdocs\wartune-reborn\cdn"
```

According to the patch-set README, this backs up existing destination files to a sibling client-backup-* directory, regenerates resource sizes, verifies the overlay, and does not modify unrelated files. Use python build.py --help for advanced options. Replay mode reproduces the captured baseline and excludes subsequent patches; rebuild mode is the current numbered patch sequence. Do not edit the frozen build infrastructure or overwrite the pristine baseline.

The overlay does **not** recreate the entire CDN, standalone art, newly acquired assets, Loading.swf, or the server-generated template export. Successful binary build verification is not proof of runtime compatibility. The separate patch set's own README is the authoritative build reference.

## Asset tooling

Server tools include fetch_missing.py, fetch_localized.py, build_asset_manifest.py, fetch_asset_manifest.py, audit_map_assets.py, audit_map_tiles.py, normalize_avatar_assets.py and layout reconstruction utilities. These were development/recovery tools, not a guarantee of complete asset acquisition. Use their --help and the original [tools documentation](../ferramentas.md) before running them against a backup of a compatible tree. Only retrieve assets you are authorized to access. The original mirrors may be retired or return missing/forbidden responses. Missing assets may cause invisible units, maps, icons or failed loading.

## Runtime caveats

Use the Flash projector only in an isolated local environment; it is unsupported legacy software. Ruffle may report parser errors or behave differently from the projector when assets are missing. Check that version/size indexes match deployed modules, the client receives the local config.xml, and the served template is the latest export. Clear stale client cache after updating. Do not assume an error in a Flash panel is automatically a server-side bug.
