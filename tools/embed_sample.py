#!/usr/bin/env python3
"""Re-embed the sample topologies from data/ into index.html.

index.html carries its own copy of each sample inside
<script type="application/json" id="<tag>">...</script> so the page works
as a single file. Run this after editing a sample, then commit both files.

Usage: python3 tools/embed_sample.py [--check]
  --check  exit 1 if index.html is out of date (for CI / pre-commit)
"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PAGE = ROOT / "index.html"
SAMPLES = {  # script tag id -> file in data/
    "sample": "site_topology_sample.json",
    "sample-16evse": "site_topology_16evse.json",
}


def main():
    page = new = PAGE.read_text(encoding="utf-8")
    for tag, name in SAMPLES.items():
        data = json.loads((ROOT / "data" / name).read_text(encoding="utf-8"))
        blob = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
        rx = re.compile(r'(<script type="application/json" id="%s">)(.*?)(</script>)' % re.escape(tag), re.S)
        m = rx.search(new)
        if not m:
            sys.exit(f'index.html: <script id="{tag}"> tag not found')
        new = new[:m.start(2)] + blob + new[m.end(2):]
    if "--check" in sys.argv:
        if new != page:
            sys.exit("index.html is out of date with data/*.json samples; run tools/embed_sample.py")
        print("index.html samples are up to date")
        return
    if new == page:
        print("index.html already up to date")
    else:
        PAGE.write_text(new, encoding="utf-8")
        print("index.html updated from " + ", ".join(SAMPLES.values()))


if __name__ == "__main__":
    main()
