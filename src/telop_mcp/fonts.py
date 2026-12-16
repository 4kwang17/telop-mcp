"""Find caption fonts without relying on fontconfig, and fetch the free display fonts the presets name.

A family is looked up in this order: the caller's ``fonts_dir``, the telop font cache (:func:`cache_dir`),
fontconfig through ``fc-list``, and, only when fontconfig reports nothing (macOS and Windows usually have no
fc-list), the OS font folders (:func:`os_font_dirs`). Font files are matched by the names stored inside them (the
sfnt ``name`` table, family and full names, the same ones libass matches), so a file works whether or not
fontconfig knows about it. Files that render needs are copied next to the output and reach libass through a
relative ``fontsdir``.

Network access happens only in :func:`fetch`, which the ``fetch_fonts`` tool and ``telop-mcp fonts`` call: it
downloads five SIL OFL fonts with their OFL.txt from google/fonts, pinned to one commit and sha256-checked.
Rendering never downloads.
"""

from __future__ import annotations

import bisect
import functools
import hashlib
import os
import shutil
import struct
import subprocess
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

from . import __version__
from .toolchain import run

FONT_EXT = {".ttf", ".otf", ".ttc", ".otc"}
STAGE_DIR = "telop_fonts"  # relative fontsdir inside the output folder: no drive colon, backslash or quote

GOOGLE_FONTS_COMMIT = "99c71a05dd6b9e1224bd42d3ecef52ad91f72f65"
_GF = f"https://raw.githubusercontent.com/google/fonts/{GOOGLE_FONTS_COMMIT}/ofl"
# google/fonts has no OFL.txt for M PLUS Rounded 1c at that commit; its METADATA.pb names this upstream repo
_MPLUS_OFL = ("https://raw.githubusercontent.com/coz-m/MPLUS_FONTS/eb604901d6f04b6f7f2a84b0378c58df84a9dba6/"
              "OFL.txt")

# family (as the font file names itself, which is what libass and fontconfig match) -> where to get it
CATALOG: dict[str, dict] = {
    "Black Han Sans": {
        "lang": "ko", "dir": "blackhansans", "file": "BlackHanSans-Regular.ttf", "bytes": 998424,
        "sha256": "31960809284026681774a8e52dc19ebcad26cf69b0ad9d560f288296fbb52739",
        "license_url": f"{_GF}/blackhansans/OFL.txt",
        "license_sha256": "c324192c8b3a988bae45a9a7e4ac1258b684739003bda114e0523423440457c9"},
    "Do Hyeon": {
        "lang": "ko", "dir": "dohyeon", "file": "DoHyeon-Regular.ttf", "bytes": 879764,
        "sha256": "35644be7f28e0a68a447b1f7af351dcde5674b870f24f7b5f43e26d00b4ab653",
        "license_url": f"{_GF}/dohyeon/OFL.txt",
        "license_sha256": "de5ff32211a4340b01477af39ee339d639438955e409f79b666d4b9207f3c92c"},
    "Dela Gothic One": {
        "lang": "ja", "dir": "delagothicone", "file": "DelaGothicOne-Regular.ttf", "bytes": 2508848,
        "sha256": "4ff87a0965f1b0505e5a2c58424bc6ad3cff27e56a82f21c2fc9d6b0e3857ee2",
        "license_url": f"{_GF}/delagothicone/OFL.txt",
        "license_sha256": "c0014792d4f4abc0508c295b277f2b17ae44465c8dc88d12af9cea48279b5fda"},
    "Rounded Mplus 1c ExtraBold": {
        "lang": "ja", "dir": "mplusrounded1c", "file": "MPLUSRounded1c-ExtraBold.ttf", "bytes": 3628252,
        "sha256": "990f04475a93ef0c7a3fadbaa3307d449172c75ca7c0f9bd754c614b93190e15",
        "license_url": _MPLUS_OFL,
        "license_sha256": "04971e3fcee60b247395150d93b3616f6a0b092572332c96187b472976553abc"},
    "Mochiy Pop One": {
        "lang": "ja", "dir": "mochiypopone", "file": "MochiyPopOne-Regular.ttf", "bytes": 5163948,
        "sha256": "9e009430e1316c271a5f34759c6b65fc343c4e806f193042528887e7235a92c6",
        "license_url": f"{_GF}/mochiypopone/OFL.txt",
        "license_sha256": "76be26178f13ef82866cf6a5c54272191bb583c203ad7035021c7681c9043558"},
}
for _fam, _e in CATALOG.items():
    _e["url"] = f"{_GF}/{_e['dir']}/{_e['file']}"

# names people use (Google Fonts' display names) for families whose files call themselves something else
ALIASES = {"m plus rounded 1c extrabold": "Rounded Mplus 1c ExtraBold"}


class FontFetchError(RuntimeError):
    pass


# ----------------------------------------------------------------------------- sfnt reading (stdlib only)


def _faces(f) -> list[int]:
    """Offsets of the table directories in a .ttf/.otf (one) or .ttc/.otc collection (several)."""
    f.seek(0)
    head = f.read(12)
    if head[:4] == b"ttcf":
        n = struct.unpack(">I", head[8:12])[0]
        return list(struct.unpack(f">{n}I", f.read(4 * n)))
    if head[:4] in (b"\x00\x01\x00\x00", b"OTTO", b"true"):
        return [0]
    raise ValueError("not a TrueType/OpenType font")


def _table(f, face_off: int, tag: bytes) -> bytes | None:
    f.seek(face_off + 4)
    n = struct.unpack(">H", f.read(2))[0]
    f.seek(face_off + 12)
    recs = f.read(16 * n)
    for i in range(n):
        t, _, off, length = struct.unpack_from(">4sIII", recs, 16 * i)
        if t == tag:
            f.seek(off)
            return f.read(length)
    return None


def parse_name_table(data: bytes) -> dict[int, list[str]]:
    """name ID -> strings. Windows/Unicode records (UTF-16BE) first; Mac Roman records only if no others."""
    count, str_off = struct.unpack_from(">HH", data, 2)
    uni: dict[int, list[str]] = {}
    mac: dict[int, list[str]] = {}
    for i in range(count):
        pid, eid, _lid, nid, length, off = struct.unpack_from(">6H", data, 6 + 12 * i)
        raw = data[str_off + off: str_off + off + length]
        if pid in (0, 3):
            s, bucket = raw.decode("utf-16-be", "replace"), uni
        elif pid == 1 and eid == 0:
            s, bucket = raw.decode("mac_roman", "replace"), mac
        else:
            continue
        s = s.strip("\x00").strip()
        if s and s not in bucket.setdefault(nid, []):
            bucket[nid].append(s)
    for nid, vals in mac.items():
        if nid not in uni:
            uni[nid] = vals
    return uni


def _cmap_ranges(data: bytes) -> list[tuple[int, int]]:
    """Sorted (first, last) code point ranges of the best Unicode cmap subtable (format 12, else 4)."""
    n = struct.unpack_from(">H", data, 2)[0]
    best = None
    for i in range(n):
        pid, eid, off = struct.unpack_from(">HHI", data, 4 + 8 * i)
        fmt = struct.unpack_from(">H", data, off)[0]
        if (pid, fmt) in ((3, 12), (0, 12)) and (best is None or best[0] != 12):
            best = (12, off)
        elif (pid, fmt) in ((3, 4), (0, 4)) and best is None:
            best = (4, off)
    if best is None:
        return []
    fmt, off = best
    ranges = []
    if fmt == 12:
        ngroups = struct.unpack_from(">I", data, off + 12)[0]
        for g in range(ngroups):
            a, b, gid = struct.unpack_from(">III", data, off + 16 + 12 * g)
            ranges.append((a, b))
    else:
        segx2 = struct.unpack_from(">H", data, off + 6)[0]
        seg = segx2 // 2
        ends = struct.unpack_from(f">{seg}H", data, off + 14)
        starts = struct.unpack_from(f">{seg}H", data, off + 16 + segx2)
        for a, b in zip(starts, ends):
            if a != 0xFFFF:
                ranges.append((a, b))  # ignores glyph-id 0 mappings inside a segment: a rare, harmless overcount
    return sorted(ranges)


@dataclass(frozen=True)
class Face:
    path: str
    index: int
    families: tuple[str, ...]  # name ID 1
    full_names: tuple[str, ...]  # name ID 4

    @property
    def family(self) -> str:
        return self.families[0] if self.families else (self.full_names[0] if self.full_names else "")


def read_faces(path: str | Path) -> list[Face]:
    """Every face of a font file with its family and full names. Unreadable files give []."""
    out = []
    try:
        with open(path, "rb") as f:
            for i, off in enumerate(_faces(f)):
                data = _table(f, off, b"name")
                names = parse_name_table(data) if data else {}
                out.append(Face(str(path), i, tuple(names.get(1, [])), tuple(names.get(4, []))))
    except (OSError, ValueError, struct.error):
        return []
    return out


@functools.lru_cache(maxsize=32)
def _coverage(path: str, index: int, mtime_ns: int) -> tuple[list[int], list[int]]:
    with open(path, "rb") as f:
        data = _table(f, _faces(f)[index], b"cmap")
    rng = _cmap_ranges(data) if data else []
    return [a for a, _ in rng], [b for _, b in rng]


def missing_glyphs(path: str | Path, index: int, text: str) -> list[str]:
    """Characters of ``text`` (spaces and controls aside) the face has no glyph for, in order of appearance."""
    try:
        firsts, lasts = _coverage(str(path), index, Path(path).stat().st_mtime_ns)
    except (OSError, ValueError, IndexError, struct.error):
        return []
    miss: list[str] = []
    for ch in dict.fromkeys(text):
        if ch.isspace() or ord(ch) < 0x20:
            continue
        k = bisect.bisect_right(firsts, ord(ch)) - 1
        if k < 0 or ord(ch) > lasts[k]:
            miss.append(ch)
    return miss


# ----------------------------------------------------------------------------- where fonts live


def cache_dir() -> Path:
    """The telop font cache: $TELOP_FONT_CACHE, else the OS user cache dir + telop-mcp/fonts."""
    env = os.environ.get("TELOP_FONT_CACHE")
    if env:
        return Path(env).expanduser()
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Caches"
    else:
        base = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
    return base / "telop-mcp" / "fonts"


def _key(name: str) -> str:
    return " ".join(name.casefold().split())


@functools.lru_cache(maxsize=16)
def _index(root: str, signature: tuple) -> dict[str, tuple[str, Face]]:
    idx: dict[str, tuple[str, Face]] = {}
    for path, _size, _mtime in signature:
        for face in read_faces(path):
            for name in face.families + face.full_names:
                idx.setdefault(_key(name), (name, face))
    return idx


def index_dir(root: str | Path | None, max_files: int = 4000) -> dict[str, tuple[str, Face]]:
    """lower-cased family/full name -> (name as stored, Face) for font files under ``root`` (3 levels deep)."""
    if not root:
        return {}
    root = Path(root).expanduser()
    if not root.is_dir():
        return {}
    sig = []
    base_depth = len(root.parts)
    for dirpath, dirnames, filenames in os.walk(root):
        if len(Path(dirpath).parts) - base_depth >= 3:
            dirnames[:] = []
        for fn in sorted(filenames):
            if Path(fn).suffix.lower() in FONT_EXT:
                p = Path(dirpath) / fn
                try:
                    st = p.stat()
                except OSError:
                    continue
                sig.append((str(p), st.st_size, st.st_mtime_ns))
                if len(sig) >= max_files:
                    break
        if len(sig) >= max_files:
            break
    return _index(str(root), tuple(sorted(sig)))


def os_font_dirs() -> list[Path]:
    """The folders the OS keeps fonts in. ``$TELOP_OS_FONT_DIRS`` (paths joined by os.pathsep) replaces the list."""
    env = os.environ.get("TELOP_OS_FONT_DIRS")
    if env is not None:
        return [Path(d).expanduser() for d in env.split(os.pathsep) if d]
    home = Path.home()
    if sys.platform == "darwin":
        return [Path("/System/Library/Fonts"), Path("/Library/Fonts"), home / "Library" / "Fonts"]
    if sys.platform == "win32":
        dirs = [Path(os.environ.get("WINDIR") or r"C:\Windows") / "Fonts"]
        if os.environ.get("LOCALAPPDATA"):
            dirs.append(Path(os.environ["LOCALAPPDATA"]) / "Microsoft" / "Windows" / "Fonts")
        return dirs
    data = Path(os.environ.get("XDG_DATA_HOME") or home / ".local" / "share")
    return [Path("/usr/share/fonts"), Path("/usr/local/share/fonts"), data / "fonts", home / ".fonts"]


def os_index() -> dict[str, tuple[str, Face]]:
    """Names of the fonts in :func:`os_font_dirs`, read only when fontconfig reports no families (no fc-list):
    with fontconfig present the result is {} and nothing changes."""
    if system_families():
        return {}
    idx: dict[str, tuple[str, Face]] = {}
    for d in os_font_dirs():
        for k, v in index_dir(d).items():
            idx.setdefault(k, v)
    return idx


@functools.lru_cache(maxsize=1)
def system_families() -> frozenset[str]:
    """Family names fontconfig knows (``fc-list : family``); empty when fc-list is missing or fails."""
    try:
        p = run(["fc-list", ":", "family"], timeout=20)
    except (OSError, ValueError, subprocess.SubprocessError):
        return frozenset()
    if p.returncode != 0:
        return frozenset()
    fams = set()
    for line in p.stdout.splitlines():
        for f in line.split(","):
            fams.add(f.strip())
    return frozenset(fams)


# ----------------------------------------------------------------------------- resolution


@dataclass
class FontChoice:
    family: str  # the name to write into the ASS
    source: str | None  # 'fonts_dir', 'cache', 'system' (fontconfig), 'os_folder' or None (not found anywhere)
    face: Face | None = None  # known when the file was found by telop itself (fonts_dir, cache or os_folder)
    warnings: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)

    @property
    def installed(self) -> bool:
        return self.source is not None

    def info(self) -> dict:
        d = {"font": self.family, "font_installed": self.installed, "source": self.source,
             "file": self.face.path if self.face else None}
        if self.missing:
            d["missing_glyphs"] = "".join(self.missing)
        return d


def _lookup(idx: dict[str, tuple[str, Face]], name: str) -> tuple[str, Face] | None:
    hit = idx.get(_key(name))
    if hit is None and _key(name) in ALIASES:
        hit = idx.get(_key(ALIASES[_key(name)]))
    return hit


def _find(name: str, fdir: dict, cache: dict, sysf: frozenset[str], osidx: dict) -> FontChoice | None:
    for src, idx in (("fonts_dir", fdir), ("cache", cache)):
        hit = _lookup(idx, name)
        if hit:
            return FontChoice(hit[0], src, hit[1])
    if name in sysf:
        return FontChoice(name, "system")
    for f in sysf:
        if _key(f) == _key(name):
            return FontChoice(f, "system")
    hit = _lookup(osidx, name)
    if hit:
        return FontChoice(hit[0], "os_folder", hit[1])
    return None


def locate(name: str, fonts_dir: str | None = None) -> FontChoice | None:
    """One family by name in fonts_dir, the cache, fontconfig, then the OS font folders; None when it is nowhere."""
    fdir = index_dir(fonts_dir) if fonts_dir else {}
    return _find(name, fdir, index_dir(cache_dir()), system_families(), os_index())


def resolve(stack: list[str], requested: str | None = None, fonts_dir: str | None = None,
            text: str | None = None) -> FontChoice:
    """Choose the caption family.

    1. ``requested`` (the caller's ``font``), looked up in fonts_dir, the cache, fontconfig, then (without
       fontconfig) the OS font folders; a name found nowhere gives a warning naming it.
    2. With ``fonts_dir``: the first stack family it holds, else its first family that has glyphs for ``text``
       (an explicit folder beats fonts installed elsewhere).
    3. The first stack family found in the cache, fontconfig or the OS font folders (in that order per family).
    4. Nothing found: the first stack name, flagged not installed, with a warning and the fix.
    """
    warnings: list[str] = []
    if fonts_dir and not Path(fonts_dir).expanduser().is_dir():
        raise ValueError(f"fonts_dir {fonts_dir!r} is not a folder")
    fdir = index_dir(fonts_dir) if fonts_dir else {}
    if fonts_dir and not fdir:
        warnings.append(f"fonts_dir {fonts_dir!r} holds no readable .ttf/.otf/.ttc font files")
    cache = index_dir(cache_dir())
    sysf = system_families()
    osidx = os_index()

    def find(name: str) -> FontChoice | None:
        return _find(name, fdir, cache, sysf, osidx)

    choice = None
    if requested:
        choice = find(requested)
        if choice is None:
            warnings.append(f"font {requested!r} was not found in fonts_dir, the telop font cache ({cache_dir()}) "
                            "or the system fonts, so the preset's fonts are used. Check the family name (list_styles "
                            "shows what is installed) or pass the folder holding it as fonts_dir.")
    if choice is None and fdir:
        for fam in stack:
            hit = _lookup(fdir, fam)
            if hit:
                choice = FontChoice(hit[0], "fonts_dir", hit[1])
                break
        if choice is None:
            faces = sorted({face for _, face in fdir.values()}, key=lambda f: (f.family, f.path, f.index))
            good = [f for f in faces if not text or not missing_glyphs(f.path, f.index, text)]
            pick = (good or faces)[0]
            choice = FontChoice(pick.family, "fonts_dir", pick)
            warnings.append(f"fonts_dir holds none of the preset's fonts; using its family {pick.family!r}. "
                            "Pass font=<family> to choose another one.")
    if choice is None:
        for fam in stack:
            choice = find(fam)
            if choice:
                break
    if choice is None:
        lang = "ja" if any(CATALOG.get(f, {}).get("lang") == "ja" for f in stack) else "ko"
        choice = FontChoice(requested or stack[0], None)
        warnings.append(f"none of the fonts {stack[:4]} was found (fonts_dir, telop font cache, fontconfig, OS font "
                        "folders): libass "
                        "will substitute any font it can find, and with no fonts at all the captions stay blank. "
                        f"Fix: run `telop-mcp fonts {lang}` or call the fetch_fonts tool (downloads the free OFL "
                        "display fonts once), or pass fonts_dir.")
    choice.warnings = warnings + choice.warnings
    if choice.face is not None and text:
        choice.missing = missing_glyphs(choice.face.path, choice.face.index, text)
        if choice.missing:
            choice.warnings.append(
                f"{choice.family} has no glyph for {''.join(choice.missing[:30])!r}: libass draws those characters "
                "with a fallback font from fontconfig, or leaves them blank when there is none. Pass font= with a "
                "font that covers them (e.g. Noto Sans CJK) or edit the text.")
    return choice


def plan_text(plan: dict) -> str:
    return "".join(t.get("text", "") for c in plan.get("cards", []) for line in c.get("lines", []) for t in line)


def stage(choices: list[FontChoice], out_dir: str | Path) -> str | None:
    """Hard-link (else symlink, else copy) the font files telop found itself into <out_dir>/telop_fonts and return
    that RELATIVE path for ``subtitles=...:fontsdir=``, or None when every family comes from fontconfig."""
    files = {c.face.path for c in choices if c.face is not None}
    if not files:
        return None
    dst_dir = Path(out_dir) / STAGE_DIR
    dst_dir.mkdir(parents=True, exist_ok=True)
    for src in sorted(files):
        dst = dst_dir / Path(src).name
        if dst.is_symlink() or dst.exists():  # is_symlink: a dangling link must go too, never be written through
            try:
                if dst.samefile(src) or (not dst.is_symlink() and dst.stat().st_size == Path(src).stat().st_size):
                    continue
            except OSError:
                pass
            dst.unlink()
        try:
            os.link(src, dst)
        except OSError:
            try:  # OS fonts: another volume, or root-owned (Linux refuses hard links to those); libass follows links
                os.symlink(src, dst)
            except OSError:  # Windows without the symlink privilege
                shutil.copyfile(src, dst)
    return STAGE_DIR


# ----------------------------------------------------------------------------- fetching (network, on request)


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _download(url: str, timeout: float) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": f"telop-mcp/{__version__}"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read()
    except (urllib.error.URLError, OSError) as e:
        raise FontFetchError(f"could not download {url}: {getattr(e, 'reason', e)}") from e


def fetch(lang: str = "all", timeout: float = 60.0) -> dict:
    """Download the OFL display fonts for ``lang`` ('ko', 'ja' or 'all') plus each OFL.txt into the cache.

    Files already present with the right sha256 are left alone, so a second call does no network I/O.
    """
    if lang not in ("ko", "ja", "all"):
        raise ValueError("language must be 'ko', 'ja' or 'all'")
    root = cache_dir()
    t0 = time.time()
    fonts, downloaded = [], 0
    for fam, e in CATALOG.items():
        if lang != "all" and e["lang"] != lang:
            continue
        d = root / e["dir"]
        d.mkdir(parents=True, exist_ok=True)
        status = "cached"
        for name, url, sha in ((e["file"], e["url"], e["sha256"]), ("OFL.txt", e["license_url"], e["license_sha256"])):
            p = d / name
            if p.exists() and _sha256(p.read_bytes()) == sha:
                continue
            data = _download(url, timeout)
            if _sha256(data) != sha:
                raise FontFetchError(f"sha256 mismatch for {url}: expected {sha}, got {_sha256(data)}; nothing "
                                     "was written")
            tmp = p.with_name(p.name + ".part")
            tmp.write_bytes(data)
            os.replace(tmp, p)
            downloaded += len(data)
            status = "downloaded"
        fonts.append({"family": fam, "language": e["lang"], "file": str(d / e["file"]), "bytes": e["bytes"],
                      "sha256": e["sha256"], "license": "OFL-1.1", "license_file": str(d / "OFL.txt"),
                      "status": status})
    return {"cache_dir": str(root), "fonts": fonts, "downloaded_bytes": downloaded,
            "seconds": round(time.time() - t0, 2), "source": f"github.com/google/fonts@{GOOGLE_FONTS_COMMIT[:12]}"}
