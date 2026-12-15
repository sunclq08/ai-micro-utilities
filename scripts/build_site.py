#!/usr/bin/env python3
"""Build the local static utility hub from outputs/ without publishing it."""

import argparse
import html
import json
import os
import re
import sys
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import quote, urljoin, urlsplit, urlunsplit

from build_automation import write_automation


DESCRIPTION = "R&D 인건비 월별 정산, CSV 파일 대조, 정규표현식 테스트, 드론 촬영 GSD 계산을 브라우저에서 바로 시작하세요."
HUB_TITLE = "웹 유틸리티 허브"
MARKER = ".web-utility-factory"
PUBLIC_ASSETS = (
    "month-close-csv-free-preview-ko.pdf",
    "rd-month-close-actual-sample.csv",
    "rd-month-close-multi-month-sample.csv",
    "rd-month-close-plan-sample.csv",
    "rd-month-close-preview-calculator.csv",
)
MANAGED = re.compile(r"<!-- factory:(head|header|related|footer):start -->.*?<!-- factory:\1:end -->", re.DOTALL)
OG_FIELDS = {"og:title", "og:description", "og:url"}
INFO_PAGES = {
    "privacy.html": ("개인정보처리방침", "도구 입력값의 처리, 방문 분석, 쿠키와 광고 운영 방식에 관한 안내입니다.", """
    <h2>도구 입력값</h2>
    <p>계산기와 변환기에 입력한 값이나 선택한 파일은 사용자의 브라우저에서 처리합니다. 사이트는 도구 입력값을 서버로 전송하거나 보관하지 않습니다. 복사한 결과나 다운로드한 파일은 사용자의 기기에서 직접 관리할 수 있습니다.</p>
    <h2>사이트 접속 정보</h2>
    <p>페이지와 일부 화면 스타일을 제공하는 Cloudflare Pages와 jsDelivr에 접속할 때는 IP 주소, 요청 주소, 브라우저 정보가 해당 서비스에 전달될 수 있습니다. 자세한 처리 방식은 <a href="https://www.cloudflare.com/privacypolicy/">Cloudflare 개인정보처리방침</a>과 <a href="https://www.jsdelivr.com/terms/privacy-policy">jsDelivr 개인정보처리방침</a>에서 확인할 수 있습니다.</p>
    <h2>방문 및 성능 분석</h2>
    <p>운영 사이트의 허브와 도구 페이지는 <a href="https://developers.cloudflare.com/web-analytics/about/">Cloudflare Web Analytics</a>를 사용합니다. 방문한 페이지 주소, 유입 경로, 페이지 로드 시간 등 방문 및 성능 통계에 필요한 정보가 Cloudflare로 전달됩니다. 도구 입력값과 계산 결과는 브라우저 내에서만 처리됩니다.</p>
    <h2>쿠키와 광고</h2>
    <p>Cloudflare Web Analytics는 분석용 쿠키나 브라우저 저장소를 사용하지 않습니다. 광고는 현재 미운영 상태입니다. 광고를 도입하면 이용 업체와 쿠키 사용 목적, 선택 방법을 이 페이지에 안내합니다.</p>
    <h2>개인정보 관련 문의</h2>
    <p>문의 방법은 <a href="about.html#contact">사이트 소개·문의</a>에서 확인할 수 있습니다. 공개 문의에는 개인정보나 실제 작업 자료를 올리지 마세요.</p>"""),
    "about.html": ("사이트 소개·문의", "웹 유틸리티 허브에서 제공하는 도구의 용도와 오류 제보·기능 제안 방법을 소개합니다.", """
    <h2>웹 유틸리티 허브</h2>
    <p>연구·행정, 측량·공학, 개발·데이터, 일반 사무에 필요한 계산기와 변환기를 모았습니다. 브라우저에서 도구를 열고, 각 도구에 표시된 사용법과 입력 예시로 계산·변환 기준을 확인할 수 있습니다.</p>
    <h2 id="contact">문의와 오류 제보</h2>
    <p><a href="https://github.com/sunclq08/ai-micro-utilities/issues">GitHub 이슈</a>에서 오류를 제보하거나 새 도구를 제안할 수 있습니다. 도구 이름, 재현 순서, 기대한 결과를 알려주세요. 공개 이슈에는 개인을 식별할 수 있는 입력값, 업무 원본이나 연락처를 올리지 마세요.</p>"""),
}


class Document(HTMLParser):
    def __init__(self, source):
        super().__init__()
        self.offsets = [0] + [match.end() for match in re.finditer("\n", source)]
        self.title = ""
        self.in_title = False
        self.description = ""
        self.category = ""
        self.hub_description = ""
        self.language = ""
        self.share_images = []
        self.head_end = self.body_start = self.body_end = None
        self.metadata_edits = []
        self.feed(source)
        self.close()

    def source_offset(self):
        line, column = self.getpos()
        return self.offsets[line - 1] + column

    def handle_starttag(self, tag, attrs):
        start = self.source_offset()
        end = start + len(self.get_starttag_text())
        attributes = {name: value or "" for name, value in attrs}
        if tag == "html":
            self.language = attributes.get("lang", "").strip()
        elif tag == "title":
            self.in_title = True
        elif tag == "meta" and self.head_end is None:
            meta_name = attributes.get("name", "").lower()
            if meta_name == "description":
                self.description = self.description or attributes.get("content", "")
            elif meta_name == "tool-category":
                self.category = attributes.get("content", "").strip()
            elif meta_name == "hub-description":
                self.hub_description = attributes.get("content", "").strip()
            names = {attributes.get(attr, "").lower() for attr in ("property", "name")}
            if "og:image" in names and (image := attributes.get("content", "").strip()):
                self.share_images.append((start, end, image))
            if OG_FIELDS.intersection(names):
                self.metadata_edits.append((start, end, ""))
        elif tag == "link" and "canonical" in attributes.get("rel", "").lower().split():
            self.metadata_edits.append((start, end, ""))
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


@dataclass(frozen=True)
class Tool:
    slug: str
    category: str
    source: str
    document: Document

    @property
    def directory_url(self):
        return quote(self.slug, safe="") + "/"

    @property
    def title(self):
        return " ".join(self.document.title.split()) or self.slug.replace("-", " ")

    @property
    def description(self):
        return " ".join(self.document.description.split())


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


def page_metadata(title, description, canonical):
    tags = (f'<link rel="canonical" href="{html.escape(canonical)}">',) + tuple(
        f'<meta property="{name}" content="{html.escape(value)}">'
        for name, value in (("og:title", title), ("og:description", description), ("og:url", canonical))
    )
    return "\n  ".join(tags)


def info_links(prefix=""):
    links = "\n    ".join(f'<a href="{prefix}{name}">{title}</a>' for name, (title, _, _) in INFO_PAGES.items())
    return f'<nav class="site-links flex flex-wrap gap-x-4 gap-y-2" aria-label="사이트 정보">\n    {links}\n  </nav>'


def tool_page(tool, shell, canonical, related):
    source, document = tool.source, tool.document
    if (document.head_end is None or document.body_start is None or document.body_end is None
            or not document.head_end < document.body_start <= document.body_end):
        raise ValueError(f"outputs/{tool.slug}/index.html needs a head and an explicit body with closing tags.")

    head = shell["head"].replace("__COMMON_JS__", "../assets/common.js")
    head += "\n" + page_metadata(tool.title, tool.description or f"{tool.title}을 브라우저에서 이용하세요.", canonical)
    header = shell["header"].replace("__HUB_URL__", "../index.html")
    footer = shell["footer"].replace("__HUB_URL__", "../index.html")
    footer = footer.replace("</footer>", "\n  " + info_links("../") + "\n</footer>")
    after_tool = managed("footer", footer)
    if related:
        links = "\n".join(f'  <li><a href="../{alt.directory_url}" class="underline">{html.escape(alt.title)}</a></li>' for alt in related)
        after_tool = managed("related", '<section class="mx-auto max-w-5xl px-5 py-6" aria-labelledby="related-tools-title" data-related-tools>\n'
                             '<h2 id="related-tools-title" class="mb-2 text-lg font-semibold">관련 도구</h2>\n'
                             f'<ul class="list-disc space-y-1 pl-5">\n{links}\n</ul>\n</section>') + after_tool
    share_image_edits = [
        (start, end, f'<meta property="og:image" content="{html.escape(urljoin(canonical, value))}">')
        for start, end, value in document.share_images
    ]
    edits = document.metadata_edits + share_image_edits + [
        (document.head_end, document.head_end, managed("head", head)),
        (document.body_end, document.body_end, after_tool),
        (document.body_start, document.body_start, managed("header", header)),
    ]
    for start, end, replacement in sorted(edits, key=lambda edit: edit[:2], reverse=True):
        source = source[:start] + replacement + source[end:]
    return source


def hub_page(tools, canonical, verification):
    cards = []
    for tool in tools:
        description = tool.document.hub_description or tool.description
        category = html.escape(tool.category)
        language = html.escape(tool.document.language)
        heading_lang = f' lang="{language}"' if language and language != "ko" else ""
        paragraph_lang = "" if tool.document.hub_description else heading_lang
        card = (
            f'<li class="card" data-tool-card data-tool-category="{category}" data-tool-slug="{html.escape(tool.slug)}">'
            f'<h2{heading_lang}><a href="{tool.directory_url}">{html.escape(tool.title)}</a></h2>'
        )
        if description:
            card += f'<p{paragraph_lang}>{html.escape(description)}</p>'
        if category:
            card += f'<span class="category">{category}</span>'
        cards.append(card + "</li>")
    cards_html = "\n".join(cards)
    category_options = "".join(
        f'<option>{html.escape(category)}</option>' for category in sorted({tool.category for tool in tools if tool.category})
    )
    empty = ' hidden' if tools else ''
    verification_tags = "".join(
        f'\n  <meta name="{html.escape(name)}" content="{html.escape(token)}">'
        for name, token in verification.items()
    )
    return f"""<!doctype html>
<html lang="ko">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{HUB_TITLE}</title>
  <meta name="description" content="{DESCRIPTION}">
  {page_metadata(HUB_TITLE, DESCRIPTION, canonical)}{verification_tags}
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
    .filters {{ display:grid; grid-template-columns:minmax(12rem,2fr) minmax(9rem,1fr) auto; align-items:end; gap:.8rem; max-width:46rem; }}
    .filters input, .filters select, .filters button {{ width:100%; min-height:3.1rem; font:inherit; color:inherit; background:#fff; border:1px solid #8b9eb6; border-radius:.6rem; padding:.7rem .85rem; }}
    .filters button {{ cursor:pointer; }}
    .filters button:disabled {{ cursor:default; color:#52657b; }}
    @media(max-width:36rem) {{ .filters {{ grid-template-columns:minmax(0,1fr) auto; }} .filters div:first-child {{ grid-column:1/-1; }} }}
    @media(max-width:22rem) {{ .filters {{ grid-template-columns:minmax(0,1fr); }} }}
    :focus-visible {{ outline:3px solid #0068ab; outline-offset:4px; }}
    .status {{ color:#43566e; margin:1.4rem 0 .7rem; }}
    ul {{ list-style:none; margin:0; padding:0; display:grid; gap:1rem; grid-template-columns:repeat(auto-fit,minmax(min(100%,17rem),1fr)); }}
    .card {{ background:#fff; border:1px solid #cbd8e5; border-radius:.75rem; padding:1.25rem; }}
    .card:focus-within, .card:hover {{ border-color:#0068ab; }}
    .card a {{ color:#064f86; text-underline-offset:.2em; }}
    .card h2 {{ font-size:1.25rem; margin:0 0 .65rem; }}
    .card p {{ line-height:1.55; color:#43566e; margin:0 0 .65rem; }}
    .category {{ color:#52657b; font-size:.875rem; }}
    .empty {{ padding:1rem 1.25rem; border:1px dashed #91a5bd; border-radius:.75rem; }}
    .workflows {{ margin-top:2rem; border:1px solid #c1dcd3; background:#e6f4ed; border-radius:1rem; padding:1.4rem; color:#124c41; }}
    .workflows h2 {{ font-size:1.35rem; letter-spacing:-.035em; margin:0; }}
    .workflows p {{ margin:.65rem 0 1rem; line-height:1.65; }}
    .workflows a {{ color:#124c41; font-weight:700; text-underline-offset:.25rem; }}
    .workflows nav {{ display:flex; gap:1rem; flex-wrap:wrap; font-size:.92rem; }}
    footer {{ border-top:1px solid #cbd8e5; padding:1.25rem; }}
    .site-links {{ display:flex; flex-wrap:wrap; gap:.5rem 1rem; }}
    .site-links a {{ color:#064f86; text-underline-offset:.2em; }}
  </style>
</head>
<body>
  <header><div class="wrap"><h1>{HUB_TITLE}</h1><p>{DESCRIPTION}</p></div></header>
  <main><div class="wrap">
    <div class="filters" data-tool-filters hidden>
      <div><label for="tool-search">도구 검색</label>
        <input id="tool-search" type="search" placeholder="예: 월마감, CSV 검산" autocomplete="off" data-tool-search></div>
      <div><label for="tool-category">분류</label>
        <select id="tool-category" data-tool-category-filter><option value="">전체</option>{category_options}</select></div>
      <button type="button" data-tool-reset>필터 초기화</button>
    </div>
    <p class="status" data-tool-status role="status">{len(tools)}개 도구</p>
    <ul aria-label="웹 도구" id="tool-list">{cards_html}</ul>
    <p class="empty" data-tool-empty{empty}>아직 등록된 도구가 없습니다.</p>
    <section class="workflows" aria-label="정산 자동화">
      <h2><a href="automation/" hreflang="en">n8n 정산 자동화 영문 가이드 3편 모아보기 →</a></h2>
      <p>영문 가이드를 읽거나 아래 예제로 바로 실습해 보세요. 가입하거나 내 파일을 올리지 않고도 가명 CSV와 검산 결과를 비교할 수 있습니다.</p>
      <nav aria-label="정산 예제 바로가기">
        <a href="automation/csv-ledger-reconciliation/">계획·실제 원장 대조</a>
        <a href="automation/duplicate-invoice-detector/">중복 청구서 확인</a>
        <a href="automation/payment-reconciliation/">결제·환불 정산</a>
      </nav>
    </section>
    <div data-ad-slot="hub-footer" hidden></div>
  </div></main>
  <footer><div class="wrap">{info_links()}</div></footer>
</body>
</html>
"""


def info_page(title, description, content, canonical):
    return f"""<!doctype html>
<html lang="ko">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{html.escape(title)}</title>
  <meta name="description" content="{html.escape(description)}">
  {page_metadata(title, description, canonical)}
  <style>
    :root {{ color-scheme:light; font-family:system-ui,sans-serif; color:#142339; background:#f2f6fa; }}
    body {{ margin:0; line-height:1.65; }}
    header, footer {{ background:#102039; color:#fff; padding:1rem 1.25rem; }}
    .wrap {{ width:min(100%,46rem); margin-inline:auto; }}
    main {{ padding:2rem 1.25rem 3rem; }}
    article {{ background:#fff; border:1px solid #cbd8e5; border-radius:.75rem; padding:clamp(1rem,5vw,2rem); }}
    h1 {{ margin:0; font-size:clamp(1.65rem,5vw,2.55rem); letter-spacing:-.04em; }}
    h2 {{ margin:1.5rem 0 .35rem; font-size:1.2rem; }}
    p {{ margin:0; }}
    a {{ color:inherit; text-underline-offset:.2em; }}
    article a {{ color:#064f86; }}
    :focus-visible {{ outline:3px solid currentColor; outline-offset:4px; }}
    .site-links {{ display:flex; flex-wrap:wrap; gap:.5rem 1rem; }}
  </style>
</head>
<body>
  <header><div class="wrap"><a href="index.html">{HUB_TITLE}</a></div></header>
  <main><div class="wrap"><article>
    <h1>{html.escape(title)}</h1>{content}
  </article></div></main>
  <footer><div class="wrap">{info_links()}</div></footer>
</body>
</html>
"""


NOT_FOUND_PAGE = """<!doctype html>
<html lang="ko">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="robots" content="noindex">
  <title>페이지를 찾을 수 없습니다 | 웹 유틸리티 허브</title>
</head>
<body style="margin:3rem auto;padding:0 1rem;max-width:40rem;font-family:system-ui,sans-serif">
  <main>
    <h1>페이지를 찾을 수 없습니다</h1>
    <a href="/">웹 유틸리티 허브로 이동</a>
  </main>
</body>
</html>
"""


def load_categories(root):
    catalog = root / "topics.json"
    if not catalog.is_file():
        return {}
    return {
        item["slug"]: item["category"].strip()
        for item in json.loads(catalog.read_text(encoding="utf-8-sig"))["topics"]
        if isinstance(item.get("category"), str)
    }


def write_site(root, destination, base):
    common = root / "assets" / "common.js"
    shell = json.loads(common.with_name("tool-shell.json").read_text(encoding="utf-8"))
    (destination / "assets").mkdir(parents=True)
    (destination / "assets" / "common.js").write_bytes(common.read_bytes())
    for name in PUBLIC_ASSETS:
        asset = common.with_name(name)
        if asset.is_symlink():
            raise ValueError(f"The public asset must be a real file: {name}")
        if asset.is_file():
            (destination / "assets" / name).write_bytes(asset.read_bytes())
    outputs = root / "outputs"
    if outputs.is_symlink():
        raise ValueError("outputs must be a real directory.")
    folders = sorted(outputs.iterdir()) if outputs.exists() else []
    categories = load_categories(root)
    reserved = {
        "404", "404.html", "ads.txt", "assets", "automation", "index.html", "robots.txt", "sitemap.xml", "sitemap.txt",
        *INFO_PAGES, *(Path(name).stem for name in INFO_PAGES),
    }
    tools = []
    urls = [base]
    for folder in folders:
        index = folder / "index.html"
        if folder.name.startswith(".") or folder.is_symlink() or not folder.is_dir():
            continue
        if index.is_symlink() or not index.is_file():
            continue
        if folder.name.casefold() in reserved:
            raise ValueError(f"Tool folder conflicts with a reserved site path: {folder.name}")
        source = MANAGED.sub("", index.read_text(encoding="utf-8-sig"))
        document = Document(source)
        tools.append(Tool(folder.name, categories.get(folder.name) or document.category, source, document))

    tools.sort(key=lambda tool: (tool.title.casefold(), tool.slug))
    grouped = {}
    for tool in tools:
        if tool.category:
            grouped.setdefault(tool.category, []).append(tool)
    for tool in tools:
        related = [other for other in grouped.get(tool.category, ()) if other.slug != tool.slug][:3]
        canonical = base + tool.directory_url
        target = destination / tool.slug
        target.mkdir()
        (target / "index.html").write_text(tool_page(tool, shell, canonical, related), encoding="utf-8")
        urls.append(canonical)

    verification = shell.get("site_verification", {}).get(base, {})
    (destination / "index.html").write_text(hub_page(tools, base, verification), encoding="utf-8")
    (destination / "404.html").write_text(NOT_FOUND_PAGE, encoding="utf-8")
    for name, (title, description, content) in INFO_PAGES.items():
        canonical = base + Path(name).stem
        (destination / name).write_text(info_page(title, description, content, canonical), encoding="utf-8")
        urls.append(canonical)
    urls.extend(write_automation(root, destination, base, page_metadata))
    sitemap = ET.Element("urlset", xmlns="http://www.sitemaps.org/schemas/sitemap/0.9")
    for url in urls:
        ET.SubElement(ET.SubElement(sitemap, "url"), "loc").text = url
    ET.indent(sitemap)
    ET.ElementTree(sitemap).write(destination / "sitemap.xml", encoding="utf-8", xml_declaration=True)
    (destination / "sitemap.txt").write_text("\n".join(urls) + "\n", encoding="utf-8")
    (destination / "robots.txt").write_text(f"User-agent: *\nAllow: /\nSitemap: {base}sitemap.xml\n", encoding="utf-8")
    ads_txt = shell.get("ads_txt", {}).get(base)
    if ads_txt:
        (destination / "ads.txt").write_bytes(f"{ads_txt}\n".encode("ascii"))
    (destination / MARKER).write_text("Generated by scripts/build_site.py\n", encoding="utf-8")
    return len(tools)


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
