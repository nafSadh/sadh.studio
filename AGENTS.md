# sadh.studio Curation & Build Rules

## Visual Inspection & Upstream Ground Truth
- **Prohibit `480px` thumbnails:** Never judge photo quality, sharpness, framing, or rankings from `480px` thumbs or automated score tables. Always inspect images directly at `1200–3200px` (`albums/<slug>/img/` `1400px` or `photos/` `3200px`).
- **Upstream discovery first:** Before curating any shoot, inspect `~/photos/<shoot>/` for existing `album.html`, `fri-album.html`, `posts/` (IG/Reddit groups), `edits/` (Lightroom exports), `selects/`, and `git log -p` on target YAML files.
- **User `edits/` and `posts/` outrank agent heuristics:** Always prefer `~/photos/<shoot>/edits/<ID>.jpg` over `.agy/*` derivatives. Never cut or "privacy/cliché-filter" frames the user already selected or published (`posts/`, `ig:`, `reddit:`) unless explicitly asked to remove specific IDs.

## Three Distinct Surfaces (Never Conflate Density Rules)
1. **Wall (`home.yaml` → `/photos/`):** Exhibition grid of orientation-pure alternating rows (`PORT` / `LAND`), tight row height parity, zero adjacent same-location tiles.
2. **Gallery Feed (`feed.yaml` → `/gallery/`):** Curated best-of stream grounded to historical shoot density (~`10–20` tiles/shoot; e.g., `2605-yosemite`, `2610-panther`). Collate same-scene/same-subject siblings into multi-frame `stack:` tiles (`photos: <cover>` listed first in `stack:`). When removing a non-wall photo from `feed.yaml`, delete only `photos/<ID>.jpg` — never delete `albums/*/img/` or `~/photos/` files.
3. **Albums (`albums/<slug>/album.yaml` → `/albums/<slug>/`):** Full settled shoot selection (`100%` of settled `img/*.jpg`, `tops`, `selects`, and `posts/` retained). Re-organizing an album means chaptering and sequencing, **never** re-culling or dropping settled frames. Every feed/wall photo from an album's shoot must remain in `album.yaml` so `PHOTO_ALBUM` deep-links resolve.

## Album Architecture & Sequencing
- **Prose-free & template-locked:** Follow `2610-new-york`, `2611-knoxville`, and `~/photos/<shoot>/album.html`. Never modify `_build/albums.py` or `_build/templates/album.html` to add prose paragraphs, prologues, or day/time kickers unless explicitly requested. Keep `hand=True` custom albums (`albums/2610-new-york/index.html`) untouched.
- **Collocated & motif sets, not co-timed diaries:** Group album sets by **place, architecture, or visual motif** (e.g., collocating all Capitol or Harvard Yard frames across day/night, plus clean motif sets like `Silver & stone` or `Through glass & puddles` matching `posts/`), never as a chronological hour-by-hour travel log.
- **Preserve natural walk & light progression & keep clean L/P strip parity:** Within each set, order frames in natural spatial and light progression (never mechanically tier-sort heroes out of walk/time order, which causes backward jumps across rooms or daylight/night). Choose `frames[0]` intentionally to control whether Landscapes or Portraits lead `splitFrames()`, and ensure every set is either pure orientation or has `>=2` landscapes and `>=2` portraits.

## Verification & Deploy Gate
- Run `./run.sh check && ./run.sh build` and verify `HTTP 200` on affected `localhost:8768` routes (confirming inline `.acard` gallery tiles never precede a newer album's trailing frames).
- Hold `./run.sh sync` (Cloudflare R2) and `git commit` / `git push` until explicitly requested.
