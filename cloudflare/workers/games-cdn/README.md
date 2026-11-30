# Hummingbird games CDN Worker

Deployment notes for the `hummingbird-games-cdn` Cloudflare Worker.

## Routing

- `/GTA-San-Andreas/*` is served from the root of `hummingbird-9/GTA-San-Andreas` on `main`.
  - `/GTA-San-Andreas/` maps to that repository's `index.html`.
  - `/GTA-San-Andreas/game/game-index.json` maps to `game/game-index.json`.
  - Split data paths under `game/.parts/` are passed through unchanged after the prefix is removed.
- Most other top-level game folders are routed through a bundled `CONFIG.games` map to one of four Cloudflare Pages Direct Upload projects: `games-assets-01` through `games-assets-04`.
- Large files listed in `CONFIG.largeFiles` are reassembled from `*.cfpages-part-*` fragments hosted by those Pages projects. The Worker supports byte-range requests for these files.
- Paths not present in the Pages maps fall back to the raw-content origin for `hummingbird-9/games` on `main`.
- The top-level folder `PolyTrack  0.6.3 Ranked` (two spaces before `0.6.3`) is deliberately blocked by the Worker and returns 404.

The Worker preserves the existing MIME overrides, GET/HEAD/OPTIONS support, CORS, range forwarding, and cache policy.

## Production endpoint

`https://hummingbird-games-cdn.humming6ird-9.workers.dev/`

Example San Andreas entry:

`https://hummingbird-games-cdn.humming6ird-9.workers.dev/GTA-San-Andreas/index.html`

## Sync model and maintenance

The four `games-assets-*` Pages projects are Direct Upload snapshots. Their latest deployments were uploaded on 2026-11-27 with no Git commit hash attached, so pushing a change to `hummingbird-9/games` does **not** automatically refresh a folder that is still in `CONFIG.games`.

To reflect an edit to a mapped game, refresh that game's Pages asset snapshot and keep its mapping current. For a small changed folder that should always use the latest repository content, remove its entry from `CONFIG.games`; the Worker will then fall back to `hummingbird-9/games/main`. Keep large-file fragment entries in sync with their Pages uploads.

### Reconciliation on 2026-11-30

- Removed 82 duplicate game-folder routes from the Pages map to match the duplicate cleanup in `hummingbird-9/games`. This includes exact folder-name variants, identical imported trees, `Legacy` copies, and five additional title-confirmed alternate builds.
- The map now contains 595 top-level game routes. `20 Minutes Till Dawn` is intentionally not mapped, so its latest `index.html` is served from GitHub `main`.
- The 55 large-file fragment entries were left unchanged.
- `Undertale` is intentionally not mapped to a Pages snapshot; the CDN now serves it from the latest `hummingbird-9/games` `main` branch so loader fixes publish without rebuilding the other game assets.
- Additional alternate-name folders removed from the repo and map: `Cheese Chompers`, `Sandtrix`, `Lobotomy Dash Funkin`, `Crazy Cattle`, and `World's Hardest Game`. The earlier titles/builds remain.
- The GTA San Andreas origin and the ranked PolyTrack exclusion were left unchanged.

Removing a route from the Worker map prevents the primary CDN endpoint from reaching that old Pages copy; it does not physically delete the file from the underlying Pages deployment.
