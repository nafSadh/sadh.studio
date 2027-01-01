#!/usr/bin/env python3
"""Static-site generator for sadh.studio (still movements).

Reads:  home.yaml (the wall, in order), feed.yaml (the gallery/feed), photos/meta.json (+ local photos/<id>.jpg), CNAME
Writes: _site/**  (the wall at /photos/, the gallery/feed at /gallery/, /feed/, /photos/all/ and /photo/,
        and one page per photo at /photo/<id>/)

Images load from Cloudflare R2 when photos/IMG_BASE holds a URL (e.g. https://img.sadh.studio/photos/):
  fulls  -> https://img.sadh.studio/photos/<id>.jpg   (3200px)
  thumbs -> https://img.sadh.studio/thumbs/<id>.jpg   (760px)
and _site/ deploys zero photo JPEGs to GitHub Pages (on localhost, _site/_local/ symlinks local files).
"""
import re, os, json, base64, html as _html, urllib.parse, shutil
from PIL import Image, ImageOps
from datetime import datetime, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))        # _build/
REPO = os.path.dirname(HERE)
OUT  = os.path.join(REPO, "_site")
DEPLOY = OUT
FULL_EDGE, FULL_Q = 3200, 88


def photos_base():
    f = os.path.join(REPO, "photos", "IMG_BASE")
    v = open(f).read().strip() if os.path.exists(f) else ""
    return (v.rstrip("/") + "/") if v else ""


PBASE = photos_base()                                    # e.g. "https://img.sadh.studio/photos/"
TBASE = re.sub(r"/photos/$", "/thumbs/", PBASE) if PBASE else ""
PMETA_FILE = os.path.join(REPO, "photos", "meta.json")
PMETA = json.load(open(PMETA_FILE, encoding="utf-8")) if os.path.isfile(PMETA_FILE) else {}

# ── output: _site/ is rebuilt from scratch every run ──────────────────────────
os.makedirs(os.path.join(OUT, "photo"), exist_ok=True)
for _n in os.listdir(OUT):
    if _n != "photo" or PBASE:
        p = os.path.join(OUT, _n)
        if os.path.islink(p) or os.path.isfile(p): os.remove(p)
        else: shutil.rmtree(p, ignore_errors=True)
os.makedirs(os.path.join(OUT, "photo"), exist_ok=True)
if not PBASE:
    for _n in os.listdir(os.path.join(OUT, "photo")):
        if os.path.isdir(os.path.join(OUT, "photo", _n)):
            shutil.rmtree(os.path.join(OUT, "photo", _n), ignore_errors=True)

# ── manifest: feed.yaml (every photo, with stacks) + home.yaml (the wall, in order) ──
__import__("sys").path.insert(0, HERE)
import entries, check
for _w in check.run(): print("  ! " + _w)          # same warnings as ./run.sh check
DOMAIN = open(os.path.join(REPO, "CNAME")).read().strip() if os.path.exists(os.path.join(REPO, "CNAME")) else "sadh.studio"


def _when(v):
    if isinstance(v, datetime): return v
    try: return datetime.strptime(str(v).strip()[:16], "%Y-%m-%d %H:%M")
    except Exception: return None


def _entry(it, shared=None):
    shared = shared or {}
    pid = str(it.get("photo") or ""); f = os.path.join("photos", pid + ".jpg")
    has_local = os.path.isfile(os.path.join(REPO, f))
    if not pid or not (has_local or (PBASE and pid in PMETA)): return None
    rd = []
    for r in it.get("reddit") or []:
        if not isinstance(r, dict) or not r.get("post") or not r.get("sub"): continue
        sub = str(r["sub"]); sub = sub if sub.startswith("r/") else "r/" + sub
        rd.append({"sub": sub, "ups": None, "views": None, "display": sub, "url": f"https://www.reddit.com/{sub}/comments/{r['post']}/"})
    ig = it.get("ig")
    return {"id": pid, "file": f, "filename": os.path.basename(str(it.get("origin") or f)),
            "title": str(it.get("caption") or shared.get("caption") or ""), "place": str(it.get("location") or shared.get("location") or ""),
            "reddit": rd, "instagram": f"https://www.instagram.com/p/{ig}/" if ig else None, "fivehundredpx": None,
            "dt": _when(it.get("date") or shared.get("date")), "wall": False}


_, HOME_ = entries.load(os.path.join(REPO, "home.yaml"))
_, FEED_ = entries.load(os.path.join(REPO, "feed.yaml"))
WALL = {}                                           # the wall: home.yaml order; its details win for photos in both files
for n, it in enumerate(HOME_):
    e = _entry(it)
    if e and e["id"] not in WALL: e["wall"], e["order"] = True, n; WALL[e["id"]] = e
manifest, byid = [], {}


def _take(it, shared=None):
    pid = str(it.get("photo") or "")
    if pid in byid: return byid[pid]
    e = WALL.get(pid) or _entry(it, shared)
    if e: manifest.append(e); byid[pid] = e
    return e


for it in FEED_:
    if "photos" not in it: _take(it); continue
    cover = str(it["photos"]); shared = {k: it.get(k) for k in ("location", "date", "caption")}; ids = []
    for m in it.get("stack") or []:
        pid = str(m.get("photo") or "")
        e = _take(m, {**shared, "date": shared["date"] if pid == cover else None})
        if e and pid not in ids: ids.append(pid)
    if cover in ids and len(ids) > 1:
        for pid in ids: byid[pid]["group"] = cover
for pid, e in WALL.items():                          # on the wall but missing from feed.yaml: still in the feed
    if pid not in byid: manifest.append(e); byid[pid] = e
print(f"loaded {len(manifest)} photos, {len(WALL)} on the wall")

PHOTOSROOT = REPO
TCACHE = os.path.join(REPO, ".cache", "r2_thumbs"); os.makedirs(TCACHE, exist_ok=True)
new_pmeta = {}
has_any_local = False


def exif_only_dt(srcp):
    try:
        ex = Image.open(srcp).getexif(); v = None
        try:
            sub = ex.get_ifd(0x8769); v = sub.get(36867) or sub.get(36868)
        except Exception: pass
        v = v or ex.get(306)
        if v: return datetime.strptime(str(v)[:19], "%Y:%m:%d %H:%M:%S")
    except Exception: pass
    return None


def capture_dt(file, hint=""):
    """Capture instant for chrono ordering: EXIF DateTimeOriginal, else photos/meta.json, else folder date."""
    pid = os.path.splitext(os.path.basename(file))[0]
    srcp = os.path.join(PHOTOSROOT, file)
    if os.path.isfile(srcp):
        d = exif_only_dt(srcp)
        if d: return d
    elif pid in PMETA and len(PMETA[pid]) >= 5 and PMETA[pid][4]:
        try: return datetime.strptime(str(PMETA[pid][4])[:19], "%Y-%m-%d %H:%M:%S")
        except Exception: pass
    m = re.match(r"^(\d{2})\.(\d{2})(?:[.\-](\d{2}))?", hint or file.split("/")[0])
    if m:
        yy, mm, dd = int(m.group(1)), int(m.group(2)), int(m.group(3) or 1)
        try: return datetime(2000 + yy, mm, dd)
        except Exception: pass
    return datetime.fromtimestamp(os.path.getmtime(srcp)) if os.path.isfile(srcp) else datetime(2026, 1, 1)


def _dt(e):
    """date: from the yaml; the file's EXIF time breaks ties inside the same minute."""
    ex = capture_dt(e["file"]); d = e.get("dt")
    return ex if (d is None or ex.strftime("%Y-%m-%d %H:%M") == d.strftime("%Y-%m-%d %H:%M")) else d


def make_thumb(file):
    global has_any_local
    pid = os.path.splitext(os.path.basename(file))[0]
    srcp = os.path.join(PHOTOSROOT, file)
    cb = os.path.join(TCACHE, f"{pid}.jpg")
    if os.path.isfile(srcp):
        has_any_local = True
        im_raw = Image.open(srcp)
        w0, h0 = im_raw.size
        orient = im_raw.getexif().get(0x0112, 1)
        fw, fh = (h0, w0) if orient in (5, 6, 7, 8) else (w0, h0)
        if not (os.path.exists(cb) and os.path.getmtime(cb) >= os.path.getmtime(srcp)):
            im = ImageOps.exif_transpose(im_raw).convert("RGB")
            im.thumbnail((760, 760), Image.LANCZOS)
            im.save(cb, "JPEG", quality=66, optimize=True)
        w, h = Image.open(cb).size
        ex_d = exif_only_dt(srcp)
        dt_s = ex_d.strftime("%Y-%m-%d %H:%M:%S") if ex_d else ""
        new_pmeta[pid] = [fw, fh, w, h, dt_s]
    elif pid in PMETA:
        ent = PMETA[pid]
        w, h = (ent[2], ent[3]) if len(ent) >= 4 else (ent[0], ent[1])
        new_pmeta[pid] = ent
    else:
        raise FileNotFoundError(f"missing {file} and not in photos/meta.json")

    if PBASE:
        return f"{TBASE}{pid}.jpg", w, h
    if DEPLOY:
        tp = os.path.join(DEPLOY, "photo", pid + ".thumb.jpg")
        fp = os.path.join(DEPLOY, "photo", pid + ".jpg")
        if not (os.path.exists(tp) and os.path.getmtime(tp) >= os.path.getmtime(cb)):
            open(tp, "wb").write(open(cb, "rb").read())
        if not (os.path.exists(fp) and os.path.getmtime(fp) >= os.path.getmtime(srcp)):
            im = Image.open(srcp)
            if max(im.size) <= FULL_EDGE and im.getexif().get(0x0112, 1) == 1: shutil.copyfile(srcp, fp)
            else:
                im = ImageOps.exif_transpose(im).convert("RGB"); im.thumbnail((FULL_EDGE, FULL_EDGE), Image.LANCZOS)
                im.save(fp, "JPEG", quality=FULL_Q, optimize=True, progressive=True)
        return "/photo/" + pid + ".thumb.jpg", w, h
    return "data:image/jpeg;base64," + base64.b64encode(open(cb, "rb").read()).decode(), w, h


photos = []
for e in manifest:
    try:
        src, w, h = make_thumb(e["file"])
    except Exception as ex:
        print("  ! thumb fail", e["file"], ex); continue
    photos.append({**e, "src": src, "ar": round(w / h, 4), "dt": _dt(e)})

if has_any_local and new_pmeta != PMETA:
    with open(PMETA_FILE, "w", encoding="utf-8") as _mf:
        json.dump(new_pmeta, _mf, separators=(",", ":"), sort_keys=True)

# On local dev machines with R2 PBASE enabled, expose zero-byte symlinks under _site/_local/
# so localhost:8768 previews unsynced local edits immediately before `./run.sh sync`.
if PBASE and not os.environ.get("GITHUB_ACTIONS"):
    _loc = os.path.join(DEPLOY, "_local"); os.makedirs(_loc, exist_ok=True)
    for _name, _target in (("photos", os.path.join(REPO, "photos")), ("thumbs", TCACHE)):
        _dst = os.path.join(_loc, _name)
        if not os.path.lexists(_dst) and os.path.isdir(_target):
            os.symlink(_target, _dst)

print(f"rendering {len(photos)} published photos")


def esc(s): return _html.escape(s or "", quote=True)


def q(f):
    pid = os.path.splitext(os.path.basename(f))[0]
    if PBASE: return f"{PBASE}{pid}.jpg"
    if DEPLOY: return "/photo/" + pid + ".jpg"
    return "../" + urllib.parse.quote(f)


# variation groups (feed only): the stacks in feed.yaml; the cover leads, the rest sit behind it.
GROUPS = {}
for _i, _p in enumerate(photos):
    if _p.get("group"): GROUPS.setdefault(_p["group"], []).append(_i)
for _g, _mem in list(GROUPS.items()):
    _lead = next((i for i in _mem if photos[i]["id"] == _g), _mem[0])
    _mem.sort(key=lambda i: (i != _lead, photos[i]["dt"]))
    if len(_mem) < 2: del GROUPS[_g]
GROUP_LEAD = {mem[0]: mem for mem in GROUPS.values()}             # lead index -> member indices (lead first)
GROUP_OF   = {i: mem[0] for mem in GROUPS.values() for i in mem}  # any member -> lead index
DR_STACK = False                                                   # set while rendering the feed

import albums
ALBUMS = albums.load()
PHOTO_ALBUM = {}
for _a in ALBUMS:
    if _a.get("hidden"): continue
    _one = len(_a.get("posts") or []) == 1
    for _post in _a.get("posts") or []:
        _href = f"/albums/{_a['slug']}/" + ("" if _one else f"#p-{_post.get('id')}")
        for _fid in _post.get("frames") or []:
            _fid = str(_fid)
            if _fid not in PHOTO_ALBUM or PHOTO_ALBUM[_fid][2]:
                PHOTO_ALBUM[_fid] = (_a.get("name") or _a["slug"], _href, _a["slug"].startswith("2600-"))

# JS metadata (no base64 here)
meta_js = [{
    "id": p["id"], "t": p["title"], "pl": p["place"], "dt": p["dt"].strftime("%Y %b") if p.get("dt") else "",
    "fn": p["filename"], "full": q(p["file"]), "ar": p["ar"],
    "r": [{"s": s["sub"], "d": s["display"], "url": s["url"]} for s in p["reddit"]],
    "ig": p["instagram"], "px": p["fivehundredpx"],
    "al": {"n": PHOTO_ALBUM[p["id"]][0], "u": PHOTO_ALBUM[p["id"]][1]} if p["id"] in PHOTO_ALBUM else None,
    "th": p["src"], "v": GROUP_LEAD.get(i),
} for i, p in enumerate(photos)]
PHOTOS_JSON = json.dumps(meta_js, ensure_ascii=False)

# Layout: equal pixel AREA per photo, native aspect ratio (NO crop).
ORDER = sorted(range(len(photos)), key=lambda i: photos[i]["dt"], reverse=True)  # newest first
LAND = [i for i in ORDER if photos[i]["ar"] >= 1.0]   # landscape + square, reverse-chrono
PORT = [i for i in ORDER if photos[i]["ar"] < 1.0]    # portrait, reverse-chrono (independent stream)

# album cards ride the row layout as portrait-sized tiles: item ids >= CARD0 index CARDS
CARD0, CARDS = 100000, []                     # CARDS: [(render(style) -> html, datetime)]
def _ar(i):  return 0.75 if i >= CARD0 else photos[i]["ar"]
def _dti(i): return CARDS[i - CARD0][1] if i >= CARD0 else photos[i]["dt"]


def _pack(items, area, target_w, gap, extra=0):
    """Greedily pack indices into rows whose summed display widths (+gaps) fit target_w."""
    rows, cur, cw = [], [], 0.0
    for i in items:
        w = (area * _ar(i)) ** 0.5 + extra
        add = w + (gap if cur else 0)
        if cur and cw + add > target_w:
            rows.append(cur); cur, cw = [i], w
        else:
            cur.append(i); cw += add
    if cur: rows.append(cur)
    if len(rows) > 1 and len(rows[-1]) == 1 and len(rows[-2]) > 1:
        rows[-1].insert(0, rows[-2].pop())
    return rows


CHRONO_ROWS = False


def alt_rows(area, target_w, gap, extra=0):
    """Interleave landscape-rows and portrait-rows (start with whichever has more rows)."""
    lr = _pack(LAND, area, target_w, gap, extra)
    pr = _pack(PORT, area, target_w, gap, extra)
    out, a, b, take_land = [], 0, 0, len(lr) >= len(pr)
    if CHRONO_ROWS:   # feed: newest row first, whichever orientation it is
        while a < len(lr) or b < len(pr):
            if b >= len(pr) or (a < len(lr) and _dti(lr[a][0]) >= _dti(pr[b][0])): out.append(lr[a]); a += 1
            else: out.append(pr[b]); b += 1
        return out
    while a < len(lr) or b < len(pr):
        if take_land and a < len(lr): out.append(lr[a]); a += 1
        elif not take_land and b < len(pr): out.append(pr[b]); b += 1
        elif a < len(lr): out.append(lr[a]); a += 1
        else: out.append(pr[b]); b += 1
        take_land = not take_land
    return out


def render_rows(rows, tile, numbered=False):
    """Wrap each packed row in a .grow flex row; number tiles in display order if asked."""
    html, n = [], 0
    for row in rows:
        html.append('<div class="grow">')
        for i in row:
            n += 1
            if i >= CARD0:
                w = round((DR_AREA * 0.75) ** 0.5)
                html.append(CARDS[i - CARD0][0](f"width:{w}px;height:{round(w / 0.75)}px")); continue
            html.append(tile(i, photos[i], n) if numbered else tile(i, photos[i]))
        html.append('</div>')
    return "".join(html)


# ── DARKROOM markup: exhibition wall (scroll-revealed) ───────────────────────
DR_AREA = 230 * 230
def dr_tile(i, p):
    w = round((DR_AREA * p["ar"]) ** 0.5)
    stack = DR_STACK and i in GROUP_LEAD
    return (f'<figure class="frame dr-reveal{" stack" if stack else ""}" data-i="{i}" style="width:{w}px">'
            f'<img loading="lazy" src="{p["src"]}" alt="{esc(p["title"])}">'
            + (f'<span class="vers">+{len(GROUP_LEAD[i]) - 1}</span>' if stack else '') +
            f'<span class="cap"><b>{esc(p["title"])}</b><i>{esc(p["place"])}</i></span></figure>')


TEMPLATES = os.path.join(HERE, "templates")
def _load_tmpl(name):
    return open(os.path.join(TEMPLATES, name), encoding="utf-8").read()


def _subst(tmpl, mapping):
    for k, v in mapping.items():
        tmpl = tmpl.replace("{{" + k + "}}", v)
    return tmpl


STYLES_CSS     = _load_tmpl("styles.css")
APP_JS_TMPL    = _load_tmpl("app.js")
DARKROOM_TMPL  = _load_tmpl("darkroom.html")
PHOTO_TMPL     = _load_tmpl("photo.html")
NOT_FOUND_HTML = _load_tmpl("404.html")
REDIRECT_TMPL  = _load_tmpl("redirect.html")


def _darkroom_for(idx, kicker, order=None, feed=False, after=""):
    global LAND, PORT, DR_STACK, CHRONO_ROWS
    DR_STACK = CHRONO_ROWS = feed
    order = order or ORDER
    LAND = [i for i in order if i in idx and photos[i]["ar"] >= 1.0]
    PORT = [i for i in order if i in idx and photos[i]["ar"] < 1.0]
    CARDS[:] = []
    if feed:
        idx_by_id = {p["id"]: i for i, p in enumerate(photos)}
        for a in ALBUMS:
            if a.get("hidden") or (a["until"] - a["date"]).days > 45: continue
            a_fids = {str(f) for p in (a.get("posts") or []) for f in (p.get("frames") or [])}
            a_dts = [photos[GROUP_OF.get(idx_by_id[f], idx_by_id[f])]["dt"] for f in a_fids if f in idx_by_id and photos[GROUP_OF.get(idx_by_id[f], idx_by_id[f])].get("dt")]
            if not a_dts: continue
            card_dt = max(a_dts) + timedelta(seconds=1)
            CARDS.append(((lambda a: lambda st: albums.card(a, " tile", st))(a), card_dt))
            k = CARD0 + len(CARDS) - 1
            PORT.insert(next((n for n, i in enumerate(PORT) if _dti(i) < card_dt), len(PORT)), k)
    rows = alt_rows(DR_AREA, 1276, 22)
    wall_order = sorted((i for i in range(len(photos)) if photos[i]["wall"]), key=lambda i: photos[i]["order"])
    thumbs = [photos[i]["src"] for i in wall_order][:3]
    ends = (albums.feed_end_cards(ALBUMS, len(wall_order), thumbs) if feed
            else albums.wall_cards(ALBUMS, len(photos), thumbs))
    first = len(CARDS)
    for fn in ends: CARDS.append((fn, datetime.min))
    rows.append([CARD0 + n for n in range(first, len(CARDS))])
    wall_html = render_rows(rows, dr_tile)
    app_js = _subst(APP_JS_TMPL, {"PHOTOS_JSON": PHOTOS_JSON})
    return _subst(DARKROOM_TMPL, {
        "HTML_ATTRS": 'data-groups="1" ' if feed else "",
        "STYLES_CSS": STYLES_CSS,
        "KICKER": kicker,
        "DR_WALL": wall_html,
        "APP_JS": app_js,
        "AFTER_WALL": after,
    })


_t = APP_JS_TMPL.find("const root=document.documentElement"); _e = APP_JS_TMPL.find("// local file:// support")
THEME_JS = APP_JS_TMPL[_t:_e]

ORDER_WALL = sorted((i for i in range(len(photos)) if photos[i]["wall"]), key=lambda i: photos[i]["order"])
wall_idx = set(ORDER_WALL)
all_idx  = {i for i in range(len(photos)) if GROUP_OF.get(i, i) == i}
html_wall = _darkroom_for(wall_idx, 'studio.sadh', ORDER_WALL)
html_all  = _darkroom_for(all_idx,  f'<span>studio.sadh &middot; gallery &middot; {len(photos)} frames &middot; <a href="/photos/">&larr; home</a> &middot; <a href="/albums/">albums &rarr;</a></span>', feed=True)
for sub, html in (("photos", html_wall), ("gallery", html_all), ("feed", html_all), (os.path.join("photos", "all"), html_all), ("photo", html_all)):
    os.makedirs(os.path.join(DEPLOY, sub), exist_ok=True)
    open(os.path.join(DEPLOY, sub, "index.html"), "w", encoding="utf-8").write(html)

# /photo/<id>/ — one tiny real page per frame: 200 + og:image for link previews, then on to /photo#<id>
for p in photos:
    d = os.path.join(DEPLOY, "photo", p["id"]); os.makedirs(d, exist_ok=True)
    t = esc(p["title"] or p["id"]); pl = esc(p["place"])
    og_img = q(p["file"]) if PBASE else f"https://{DOMAIN}/photo/{p['id']}.jpg"
    th_img = p["src"] if PBASE else f"../{p['id']}.thumb.jpg"
    open(os.path.join(d, "index.html"), "w", encoding="utf-8").write(_subst(PHOTO_TMPL, {
        "TITLE": t,
        "PLACE": pl,
        "DOMAIN": DOMAIN,
        "ID": p["id"],
        "OG_IMAGE": og_img,
        "THUMB_URL": th_img,
    }))

open(os.path.join(DEPLOY, "404.html"), "w", encoding="utf-8").write(NOT_FOUND_HTML)
open(os.path.join(DEPLOY, "index.html"), "w", encoding="utf-8").write(_subst(REDIRECT_TMPL, {"DOMAIN": DOMAIN}))

if not PBASE:
    _keep = {p["id"] + ".jpg" for p in photos} | {p["id"] + ".thumb.jpg" for p in photos}
    for _n in os.listdir(os.path.join(DEPLOY, "photo")):
        if _n.endswith(".jpg") and _n not in _keep: os.remove(os.path.join(DEPLOY, "photo", _n))

# /albums/<slug>/ from albums/<slug>/album.yaml (hand-built pages copied as they are) + the /albums/ index
_feed_info = {p["id"]: {"hi": q(p["file"]), "t": p["title"], "r": [{"s": s["sub"], "url": s["url"]} for s in p["reddit"]], "ig": p["instagram"]} for p in photos}
albums.deploy(DEPLOY, DARKROOM_TMPL, STYLES_CSS, THEME_JS, _feed_info, PBASE)
open(os.path.join(DEPLOY, "CNAME"), "w").write(DOMAIN + "\n")
open(os.path.join(DEPLOY, ".nojekyll"), "w").close()
src_label = f"R2 ({PBASE})" if PBASE else f"{len([f for f in os.listdir(os.path.join(DEPLOY, 'photo')) if f.endswith('.jpg') and not f.endswith('.thumb.jpg')])} local fulls"
print(f"built _site/ -> /photos/ ({len(wall_idx)} on the wall), /gallery/ + /photos/all/ + /photo/ ({len(photos)}), images: {src_label}, /albums/ ({len(ALBUMS)}); / redirects to /photos/")
