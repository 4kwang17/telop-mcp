"""download the free OFL display fonts (ko, ja or all) into the telop font cache

    telop-mcp fonts [ko|ja|all]

Fetches Black Han Sans and Do Hyeon (ko), Dela Gothic One, Rounded Mplus 1c ExtraBold and Mochiy Pop One (ja)
with their OFL.txt from github.com/google/fonts at a pinned commit, checks each sha256, and stores them in the
user font cache. Files already there are not downloaded again. Rendering finds them by itself.
"""

from __future__ import annotations

import argparse
import sys


def main(argv: list[str]) -> int:
    from . import fonts

    ap = argparse.ArgumentParser(prog="telop-mcp fonts", description=__doc__.splitlines()[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter,
                                 epilog=f"cache: {fonts.cache_dir()} (set TELOP_FONT_CACHE to move it)")
    ap.add_argument("language", nargs="?", default="all", choices=["ko", "ja", "all"])
    a = ap.parse_args(argv)
    try:
        r = fonts.fetch(a.language)
    except (fonts.FontFetchError, OSError) as e:
        print(f"telop-mcp fonts: {e}", file=sys.stderr)
        return 1
    for f in r["fonts"]:
        print(f"  {f['status']:<10} {f['family']:<28} {f['bytes'] / 1e6:5.2f} MB  {f['file']}")
    print(f"{len(r['fonts'])} fonts in {r['cache_dir']}: {r['downloaded_bytes'] / 1e6:.2f} MB downloaded in "
          f"{r['seconds']} s, sha256 verified, OFL.txt next to each font ({r['source']}).")
    print("render_telop and list_styles use them from there; no fonts_dir needed.")
    return 0
