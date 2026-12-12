#!/usr/bin/env python3
"""Re-embed data/site_topology_sample.json into index.html.

index.html carries its own copy of the sample inside
<script type="application/json" id="sample">...</script> so the page works
as a single file. Run this after editing the sample, then commit both files.

Usage: python3 tools/embed_sample.py [--check]
  --check  exit 1 if index.html is out of date (for CI / pre-commit)
"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PAGE = ROOT / "index.html"
SAMPLE = ROOT / "data" / "site_topology_sample.json"
TAG = re.compile(r'(<script type="application/json" id="sample">)(.*?)(</script>)', re.S)


def main():
    page = PAGE.read_text(encoding="utf-8")
    data = json.loads(SAMPLE.read_text(encoding="utf-8"))
    blob = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    m = TAG.search(page)
    if not m:
        sys.exit("index.html: sample <script> tag not found")
    new = page[:m.start(2)] + blob + page[m.end(2):]
    if "--check" in sys.argv:
        if new != page:
            sys.exit("index.html is out of date with data/site_topology_sample.json; run tools/embed_sample.py")
        print("index.html sample is up to date")
        return
    if new == page:
        print("index.html already up to date")
    else:
        PAGE.write_text(new, encoding="utf-8")
        print("index.html updated from data/site_topology_sample.json")


if __name__ == "__main__":
    main()
