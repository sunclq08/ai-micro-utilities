#!/usr/bin/env python3
"""Build the local static utility hub from outputs/ without publishing it."""

import argparse
import html
import json
import os
import re
import sys
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import quote, urlsplit, urlunsplit


DESCRIPTION = "계산기와 파일 변환기 등 브라우저에서 바로 쓰는 실무 웹 도구 모음입니다."
MARKER = ".web-utility-factory"
MANAGED = re.compile(r"<!-- factory:(head|header|footer):start -->.*?<!-- factory:\1:end -->", re.DOTALL)


class Document(HTMLParser):
    def __init__(self, source):
        super().__init__()
        self.offsets = [0] + [match.end() for match in re.finditer("\n", source)]
        self.title = ""
        self.in_title = False
        self.description = ""
        self.head_end = self.body_start = self.body_end = None
        self.canonicals = []
        self.feed(source)
        self.close()

    def source_offset(self):
        line, column = self.getpos()
        return self.offsets[line - 1] + column

    def handle_starttag(self, tag, attrs):
        start = self.source_offset()
        end = start + len(self.get_starttag_text())
        attributes = {name: value or "" for name, value in attrs}
        if tag == "title":
            self.in_title = True
        elif tag == "meta" and attributes.get("name", "").lower() == "description":
            self.description = self.description or attributes.get("content", "")
        elif tag == "link" and "canonical" in attributes.get("rel", "").lower().split():
            self.canonicals.append((start, end, ""))
        elif tag == "body" and self.body_start is None:
            self.body_start = end

    def handle_endtag(self, tag):
        if tag == "title":
            self.in_title = False
        elif tag == "head" and self.head_end is None:
            self.head_end = self.source_offset()
        elif tag == "body" and self.body_end is None:
            self.body_end = self.source_offset()

    def handle_data(self, data):
        if self.in_title:
            self.title += data


def base_url():
    parsed = urlsplit(os.environ.get("SITE_BASE_URL", "http://localhost:8000").strip())
    if (parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username is not None
            or parsed.query or parsed.fragment or re.search(r"[\s\\]", parsed.netloc + parsed.path)):
        raise ValueError("SITE_BASE_URL needs an absolute HTTP(S) URL, optionally with a path, without credentials, query or fragment.")
    _ = parsed.port  # Check the port syntax before using the URL in the static files.
    path = quote(parsed.path.rstrip("/"), safe="/%:@!$&'()*+,;=-._~") + "/"
    return urlunsplit((parsed.scheme, parsed.netloc, path, "", ""))


def managed(slot, markup):
    return f"\n<!-- factory:{slot}:start -->\n{markup}\n<!-- factory:{slot}:end -->\n"


def tool_page(source, shell, canonical, folder):
    source = MANAGED.sub("", source)
    document = Document(source)
    if (document.head_end is None or document.body_start is None or document.body_end is None
            or not document.head_end < document.body_start <= document.body_end):
        raise ValueError(f"outputs/{folder}/index.html needs a head and an explicit body with closing tags.")

    head = shell["head"].replace("__COMMON_JS__", "../assets/common.js")
    head += f'\n<link rel="canonical" href="{html.escape(canonical)}">'
    header = shell["header"].replace("__HUB_URL__", "../index.html")
    footer = shell["footer"].replace("__HUB_URL__", "../index.html")
    edits = document.canonicals + [
        (document.head_end, document.head_end, managed("head", head)),
        (document.body_end, document.body_end, managed("footer", footer)),
        (document.body_start, document.body_start, managed("header", header)),
    ]
    for start, end, replacement in sorted(edits, key=lambda edit: edit[:2], reverse=True):
        source = source[:start] + replacement + source[end:]
    title = " ".join(document.title.split()) or folder.replace("-", " ")
    description = " ".join(document.description.split())
    return source, title, description


def hub_page(cards, canonical, verification):
    cards_html = "\n".join(
        '<li class="card" data-tool-card>'
        f'<a href="{html.escape(link)}"><h2>{html.escape(title)}</h2></a>'
        + (f'<p>{html.escape(description)}</p>' if description else "")
        + f'<span class="slug">{html.escape(slug)}</span></li>'
        for title, description, link, slug in cards
    )
    empty = ' hidden' if cards else ''
    verification_tags = "".join(
        f'\n  <meta name="{html.escape(name)}" content="{html.escape(token)}">'
        for name, token in verification.items()
    )
    return f"""<!doctype html>
<html lang="ko">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>웹 유틸리티 허브</title>
  <meta name="description" content="{DESCRIPTION}">
  <link rel="canonical" href="{html.escape(canonical)}">{verification_tags}
  <script src="assets/common.js" defer></script>
  <style>
    :root {{ color-scheme:light; font-family:system-ui,sans-serif; color:#142339; background:#f2f6fa; }}
    * {{ box-sizing:border-box; }}
    [hidden] {{ display:none !important; }}
    body {{ margin:0; }}
    header {{ background:#102039; color:#fff; padding:clamp(2.5rem,8vw,5rem) 1.25rem 3rem; }}
    .wrap {{ width:min(100%,68rem); margin-inline:auto; }}
    h1 {{ margin:0; font-size:clamp(2.25rem,6vw,4.25rem); letter-spacing:-.06em; }}
    header p {{ margin:1rem 0 0; color:#c2d5ea; max-width:38rem; line-height:1.65; }}
    main {{ padding:2rem 1.25rem 4rem; }}
    label {{ display:block; font-weight:700; margin-bottom:.65rem; }}
    input {{ width:100%; max-width:38rem; font:inherit; color:inherit; background:#fff; border:1px solid #8b9eb6; border-radius:.6rem; padding:.9rem 1rem; }}
    :focus-visible {{ outline:3px solid #0068ab; outline-offset:4px; }}
    .status {{ color:#43566e; margin:1.4rem 0 .7rem; }}
    ul {{ list-style:none; margin:0; padding:0; display:grid; gap:1rem; grid-template-columns:repeat(auto-fit,minmax(min(100%,17rem),1fr)); }}
    .card {{ background:#fff; border:1px solid #cbd8e5; border-radius:.75rem; padding:1.25rem; }}
    .card:focus-within, .card:hover {{ border-color:#0068ab; }}
    .card a {{ color:#064f86; text-underline-offset:.2em; }}
    .card h2 {{ font-size:1.25rem; margin:0 0 .65rem; }}
    .card p {{ line-height:1.55; color:#43566e; margin:0 0 .65rem; }}
    .slug {{ color:#52657b; font-size:.875rem; overflow-wrap:anywhere; }}
    .empty {{ padding:1rem 1.25rem; border:1px dashed #91a5bd; border-radius:.75rem; }}
  </style>
</head>
<body>
  <header><div class="wrap"><h1>웹 유틸리티 허브</h1><p>{DESCRIPTION}</p></div></header>
  <main><div class="wrap">
    <label for="tool-search">도구 검색</label>
    <input id="tool-search" type="search" placeholder="예: 계산기, CSV" autocomplete="off" data-tool-search>
    <p class="status" data-tool-status role="status">{len(cards)}개 도구</p>
    <ul aria-label="웹 도구" id="tool-list">{cards_html}</ul>
    <p class="empty" data-tool-empty{empty}>아직 등록된 도구가 없습니다.</p>
    <div data-ad-slot="hub-footer" hidden></div>
  </div></main>
</body>
</html>
"""


def write_site(root, destination, base):
    common = root / "assets" / "common.js"
    shell = json.loads(common.with_name("tool-shell.json").read_text(encoding="utf-8"))
    (destination / "assets").mkdir(parents=True)
    (destination / "assets" / "common.js").write_bytes(common.read_bytes())
    outputs = root / "outputs"
    if outputs.is_symlink():
        raise ValueError("outputs must be a real directory.")
    folders = sorted(outputs.iterdir()) if outputs.exists() else []
    cards = []
    urls = [base]
    for folder in folders:
        index = folder / "index.html"
        if folder.name.startswith(".") or folder.is_symlink() or not folder.is_dir():
            continue
        if index.is_symlink() or not index.is_file():
            continue
        if folder.name.casefold() in {"assets", "index.html", "robots.txt", "sitemap.xml"}:
            raise ValueError(f"Tool folder conflicts with a reserved site path: {folder.name}")
        path = quote(folder.name, safe="") + "/index.html"
        canonical = base + path
        rendered, title, description = tool_page(index.read_text(encoding="utf-8-sig"), shell, canonical, folder.name)
        target = destination / folder.name
        target.mkdir()
        (target / "index.html").write_text(rendered, encoding="utf-8")
        cards.append((title, description, path, folder.name))
        urls.append(canonical)

    cards.sort(key=lambda card: (card[0].casefold(), card[3]))
    verification = shell.get("site_verification", {}).get(base, {})
    (destination / "index.html").write_text(hub_page(cards, base, verification), encoding="utf-8")
    sitemap = ET.Element("urlset", xmlns="http://www.sitemaps.org/schemas/sitemap/0.9")
    for url in urls:
        ET.SubElement(ET.SubElement(sitemap, "url"), "loc").text = url
    ET.indent(sitemap)
    ET.ElementTree(sitemap).write(destination / "sitemap.xml", encoding="utf-8", xml_declaration=True)
    (destination / "robots.txt").write_text(f"User-agent: *\nAllow: /\nSitemap: {base}sitemap.xml\n", encoding="utf-8")
    (destination / MARKER).write_text("Generated by scripts/build_site.py\n", encoding="utf-8")
    return len(cards)


def install_dist(staged, target):
    if target.is_symlink() or (target.exists() and not target.is_dir()):
        raise ValueError("dist must be a real directory.")
    previous = staged.with_name("previous")
    if target.exists():
        if not (target / MARKER).is_file() and any(target.iterdir()):
            raise ValueError("dist contains existing files without the factory build marker.")
        target.rename(previous)
    try:
        staged.rename(target)
    except OSError:
        if previous.exists():
            previous.rename(target)
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--check", action="store_true", help="Run a complete build in a temporary directory.")
    args = parser.parse_args()
    root = args.root.resolve()
    try:
        base = base_url()
        temporary_parent = None if args.check else root
        with TemporaryDirectory(prefix=".factory-site-", dir=temporary_parent) as temp:
            stage = Path(temp) / "site"
            count = write_site(root, stage, base)
            if not args.check:
                install_dist(stage, root / "dist")
    except (OSError, ValueError, KeyError) as error:
        print(f"Site build failed: {error}", file=sys.stderr)
        return 1
    print(f"{'Checked' if args.check else 'Built'} {count} tool(s) for {base}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
