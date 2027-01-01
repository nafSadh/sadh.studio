#!/usr/bin/env bash
# Push all site images (photos/, thumbs/, albums/*/img/, albums/*/covers/) to Cloudflare R2
# (bucket served at https://img.sadh.studio/).
#   ./run.sh sync              sync photos + thumbs + all albums & covers
#   ./run.sh sync photos       sync photos + thumbs only
#   ./run.sh sync <slug>...    sync specific album(s) & covers (plus photos + thumbs)
#
# Uses short-TTL revalidating Cache-Control (max-age=300, stale-while-revalidate=86400) on bare
# <ID>.jpg keys so replacing an exported JPEG and running `./run.sh sync` updates live sadh.studio
# everywhere within minutes with zero git commits or GitHub Pages rebuilds needed.
set -euo pipefail
cd "$(dirname "$0")/.."
BUCKET="${R2_BUCKET:-sadh-studio}"
ACCOUNT=b404bedb1195032ed85340a9cfa87d11
CC="Cache-Control: public, max-age=300, stale-while-revalidate=86400"
RFLAGS=(--transfers 16 --checkers 32 --header-upload "$CC" --progress)

# first run: install rclone and set up the "r2" remote (asks for the token's two keys once)
if ! command -v rclone >/dev/null; then
  command -v brew >/dev/null || { echo "install rclone first: https://rclone.org/install/"; exit 1; }
  brew install rclone
fi
if [ -z "${RCLONE_CONFIG:-}" ] && ! rclone listremotes 2>/dev/null | grep -qx "r2:"; then
  export RCLONE_CONFIG="$(cd .. && pwd)/.config/rclone/rclone.conf"
  mkdir -p "$(dirname "$RCLONE_CONFIG")"
fi
if ! rclone listremotes | grep -qx "r2:"; then
  : "${RCLONE_CONFIG:=$(cd .. && pwd)/.config/rclone/rclone.conf}"
  export RCLONE_CONFIG
  mkdir -p "$(dirname "$RCLONE_CONFIG")"
  echo "R2 > Manage API tokens > Create Account API token (Object Read & Write, bucket $BUCKET)"
  read -rp "Access Key ID: " KEY_ID
  read -rsp "Secret Access Key (hidden): " KEY_SECRET; echo
  rclone config create r2 s3 provider=Cloudflare access_key_id="$KEY_ID" secret_access_key="$KEY_SECRET" \
    endpoint="https://$ACCOUNT.r2.cloudflarestorage.com" acl=private no_check_bucket=true >/dev/null
  unset KEY_SECRET
  chmod 600 "$RCLONE_CONFIG"
  echo "saved remote r2 in $RCLONE_CONFIG"
fi

# Refresh local 760px thumbs (.cache/r2_thumbs/) & 640px album covers (albums/*/covers/) for any
# modified source JPEGs before syncing, so `./run.sh sync` works standalone without `./run.sh build`.
python3 - <<'PY'
import os
from PIL import Image, ImageOps
import sys; sys.path.insert(0, "_build")
import albums

REPO = os.getcwd()
pdir = os.path.join(REPO, "photos")
tdir = os.path.join(REPO, ".cache", "r2_thumbs")
if os.path.isdir(pdir):
    os.makedirs(tdir, exist_ok=True)
    have = set()
    for fn in sorted(os.listdir(pdir)):
        if not fn.lower().endswith(".jpg"): continue
        pid = fn[:-4]; have.add(f"{pid}.jpg")
        src = os.path.join(pdir, fn)
        dst = os.path.join(tdir, f"{pid}.jpg")
        if not (os.path.exists(dst) and os.path.getmtime(dst) >= os.path.getmtime(src)):
            im = ImageOps.exif_transpose(Image.open(src)).convert("RGB")
            im.thumbnail((760, 760), Image.LANCZOS)
            im.save(dst, "JPEG", quality=66, optimize=True)
    for fn in os.listdir(tdir):
        if fn.endswith(".jpg") and fn not in have:
            os.remove(os.path.join(tdir, fn))

# Refresh covers via albums.load() if any album img/ exists locally
albums.load()
PY

sync_photos() {
  if [ -d photos ] && compgen -G "photos/*.jpg" >/dev/null; then
    echo "→ syncing photos/ (3200px fulls) -> r2:$BUCKET/photos"
    rclone sync photos "r2:$BUCKET/photos" --include "*.jpg" "${RFLAGS[@]}"
  fi
  if [ -d .cache/r2_thumbs ] && compgen -G ".cache/r2_thumbs/*.jpg" >/dev/null; then
    echo "→ syncing .cache/r2_thumbs/ (760px thumbs) -> r2:$BUCKET/thumbs"
    rclone sync .cache/r2_thumbs "r2:$BUCKET/thumbs" --include "*.jpg" "${RFLAGS[@]}"
  fi
}

sync_album() {
  local slug="$1"
  slug="${slug#albums/}"; slug="${slug%/}"
  if [ -d "albums/$slug/img" ]; then
    echo "→ syncing albums/$slug/img -> r2:$BUCKET/albums/$slug"
    rclone sync "albums/$slug/img" "r2:$BUCKET/albums/$slug" --include "*.jpg" "${RFLAGS[@]}"
  fi
  if [ -d "albums/$slug/covers" ]; then
    echo "→ syncing albums/$slug/covers -> r2:$BUCKET/covers/$slug"
    rclone sync "albums/$slug/covers" "r2:$BUCKET/covers/$slug" --include "*.jpg" "${RFLAGS[@]}"
  fi
}

if [ $# -eq 0 ]; then
  sync_photos
  for d in albums/*/; do
    [ -d "$d" ] || continue
    sync_album "$(basename "$d")"
  done
elif [ $# -eq 1 ] && [ "$1" = "photos" ]; then
  sync_photos
else
  sync_photos
  for s in "$@"; do
    [ "$s" = "photos" ] && continue
    sync_album "$s"
  done
fi
