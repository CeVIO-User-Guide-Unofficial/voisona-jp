"""Mirror the Japanese VoiSona guide. Python 3.10+."""
import argparse
import hashlib
import json
import os
import re
import tempfile
import threading
from collections import Counter
import time
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from pathlib import Path
from urllib.parse import quote, unquote, urldefrag, urljoin, urlsplit

import requests
from bs4 import BeautifulSoup
from markdown_it import MarkdownIt
from markdownify import MarkdownConverter
from PIL import Image

SITE = "https://manual.voisona.com"
ROOT = SITE + "/ja"
CDN = "https://dzg3qwsgar3bn.cloudfront.net/voisona-manual/"
LOCAL = threading.local()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def write(path, data):
    if path.exists() and path.read_bytes() == data:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(data)
    tmp.replace(path)
    return True


def dump(path, obj):
    write(path, (json.dumps(obj, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode())


def fetch(url, headers):
    if not hasattr(LOCAL, "session"):
        LOCAL.session = requests.Session()
    current = url
    for _ in range(8):
        for attempt in range(4):
            time.sleep(0.25 if not attempt else 2 ** attempt)
            try:
                r = LOCAL.session.get(current, headers=headers, timeout=(8, 30),
                                      allow_redirects=False)
                r.raise_for_status()
                break
            except requests.RequestException as exc:
                code = exc.response.status_code if exc.response is not None else 0
                if attempt == 3 or (400 <= code < 500 and code not in (408, 429)):
                    raise
        if not r.is_redirect:
            return r
        current = urljoin(current, r.headers["Location"])
        if not kind(current) and current != SITE + "/sitemap.xml":
            raise ValueError(f"out-of-scope redirect: {current}")
    raise ValueError("too many redirects")


def check_image(data):
    with Image.open(BytesIO(data)) as img:
        img.verify()
    with Image.open(BytesIO(data)) as img:
        img.load()


def resolve(base, href):
    target, fragment = urldefrag(urljoin(base, href))
    if target.startswith(SITE + "/"):
        target = target.rstrip("/") if target != SITE + "/" else target
    fragment = fragment.removeprefix("block-")
    if target.endswith("/ja/talk/pc/2b6e9bc7efb18061b230e8d6235f8ef4"):
        # Old links to style and ACC in the Talk manual.
        fragment = {
            "2b7e9bc7efb18008b7e1da155c6a8029": "3efe9bc7efb18009adb5c51378f562e6",
            "2b7e9bc7efb180c59de5f2e3c82285d7": "3efe9bc7efb18043936bea2ef8174359",
        }.get(fragment, fragment)
    return target, fragment


def kind(url):
    if url.startswith(CDN) and re.fullmatch(r"[\w/-]+\.(png|jpe?g|webp|gif)", url[len(CDN):], re.I):
        return "image"
    if url.startswith(SITE + "/") and re.fullmatch(r"/(?:ja(?:/[\w-]+)*|[a-f0-9]{32})", url[len(SITE):]):
        return "page"


def paths(url):
    if kind(url) == "image":
        return "images/" + digest(url.encode())[:24] + Path(url).suffix, None
    if kind(url) != "page":
        raise ValueError(url)
    key = url[len(SITE)+1:]
    return "raw/" + key + ".html", "pages/" + key + ".md"


def prepare(soup):
    content = soup.main
    for el in content.select(".notion-hash-link, .notion-page-link-datetime, svg, .breadcrumbs"):
        el.decompose()
    for el in content.select(".notion-page-link, .notion-table-of-contents-item"):
        el.wrap(soup.new_tag("p"))
    for el in content.select("div.notion-text, div.notion-callout-text"):
        if not el.find(["div", "ul", "ol", "table", "p"]):
            el.name = "p"
    for el in content.select("h1[id], h2[id], h3[id], h4[id], h5[id], h6[id], .notion-callout[id]"):
        anchor = el["id"].removeprefix("block-")
        if re.fullmatch("[a-f0-9]{32}", anchor):
            el.insert_before(soup.new_tag("p", string=None))
            el.previous_sibling.string = "ANCHOR" + anchor
    return content


def relative(src, dest):
    return quote(Path(os.path.relpath(dest, Path(src).parent)).as_posix(), safe="/-._~")


def localized(tag, url):
    return kind(url) and tag.get_text(strip=True) != "English"


def references(soup):
    for tag in soup.select("a[href], img[src]"):
        yield tag, "src" if tag.name == "img" else "href"


def render(soup, url, records):
    content = prepare(soup)
    src = records[url]["markdown"]
    for tag, attr in references(content):
        target, fragment = resolve(records[url]["final"], tag[attr])
        if target in records:
            item = records[target]
            value = relative(src, item.get("markdown", item["path"]))
        else:
            value = quote(target, safe=":/?&=%+@,;$!~*-._")
        tag[attr] = value + ("#" + quote(fragment, safe="%") if fragment else "")
    converter = MarkdownConverter(heading_style="ATX", bullets="-", autolinks=False,
                                  keep_inline_images_in=[t.name for t in content.find_all(True)])
    text = converter.convert_soup(content).strip()
    text = re.sub(r'ANCHOR([a-f0-9]{32})', r'<a name="\1"></a>', text)
    text = re.sub(r"(?m)^[ \t]+$", "", text)
    return (re.sub(r"\n{3,}", "\n\n", text) + "\n").encode()


def index(pages, records):
    lines = ["# VoiSona 日本語マニュアル", "", f"[公式サイト]({ROOT})"]
    groups = {}
    for url, soup in sorted(pages.items()):
        crumbs = [a["href"] for a in soup.select(".breadcrumbs a[href]")]
        group = next((p for p in reversed(crumbs) if p.startswith("/ja/")), "/ja")
        label = soup.title.text
        if "titleタイトル" in soup.main.get_text():
            label += "（仮ページ）"
        groups.setdefault(group, []).append(f"- [{label}]({records[url]['markdown']})")
    for group, rows in sorted(groups.items()):
        lines.extend(["", "## " + group[1:].replace("/", " / "), "", *rows])
    return ("\n".join(lines) + "\n").encode()


class Mirror:
    def __init__(self, directory, refresh_images=False, offline=False):
        self.base = Path(directory)
        self.manifest = self.base / "manifest.json"
        self.previous = json.loads(self.manifest.read_text("utf8")) if self.manifest.exists() else {}
        self.records = {}
        self.refresh_images = refresh_images
        self.offline = offline
        self.errors = {}
        self.stats = {"downloaded": 0, "cached": 0, "unchanged": 0, "written": 0}

    def load(self, url):
        path, md = paths(url)
        old = self.previous.get(url, {})
        file = self.base / path
        cache = file.read_bytes() if file.is_file() else None
        if cache is not None and digest(cache) != old.get("sha256"):
            cache = None
        if self.offline or (not md and not self.refresh_images and cache is not None):
            if cache is None:
                raise ValueError("missing or corrupt offline file")
            return old.copy(), cache, "cached"
        headers = {}
        if cache is not None:
            for key, header in [("etag", "If-None-Match"), ("modified", "If-Modified-Since")]:
                if old.get(key):
                    headers[header] = old[key]
        response = fetch(url, headers)
        if response.status_code == 304 and cache is not None:
            return old.copy(), cache, "cached"
        data = response.content
        if not md:
            check_image(data)
        item = dict(path=path, sha256=digest(data), final=response.url,
                    etag=response.headers.get("ETag"), modified=response.headers.get("Last-Modified"))
        if md:
            item["markdown"] = md
        return item, data, "unchanged" if data == cache else "downloaded"

    def run(self, workers=4):
        with tempfile.TemporaryDirectory() as folder:
            self.build(Path(folder), workers)

    def build(self, stage, workers):
        pages = {}
        todo = {ROOT}
        if self.offline:
            todo.update(u for u in self.previous if kind(u) == "page")
        else:
            xml = BeautifulSoup(fetch(SITE + "/sitemap.xml", {}).content, "xml")
            if not xml.find("loc"):
                raise ValueError("empty sitemap")
            todo.update(t.text for t in xml.find_all("loc") if kind(t.text) == "page")
        seen = set()
        with ThreadPoolExecutor(workers) as pool:
            while todo:
                jobs = {url: pool.submit(self.load, url) for url in sorted(todo)}
                seen.update(todo)
                todo.clear()
                for url, job in jobs.items():
                    try:
                        item, data, status = job.result()
                        if "markdown" in item:
                            soup = BeautifulSoup(data, "lxml", from_encoding="utf-8")
                            if not soup.main or not soup.title:
                                raise ValueError("no guide content")
                            if not url.startswith(ROOT) and not soup.select_one('.breadcrumbs a[href="/ja"]'):
                                continue
                            pages[url] = soup
                            for tag, attr in references(soup.main):
                                target, _ = resolve(item["final"], tag[attr])
                                if localized(tag, target) and target not in seen:
                                    todo.add(target)
                                elif attr == "src" and not kind(target):
                                    self.errors[target] = "unsupported image URL"
                        self.records[url] = item
                        self.stats[status] += 1
                        write(stage / item["path"], data)
                    except Exception as exc:
                        self.errors[url] = str(exc)
                print(f"{len(self.records)} resources, {len(todo)} queued", flush=True)

        if self.errors:
            self.fail()
        write(stage / "index.md", index(pages, self.records))
        for url, soup in pages.items():
            item = self.records[url]
            data = render(soup, url, self.records)
            item["markdown_sha256"] = digest(data)
            write(stage / item["markdown"], data)
        self.errors.update(verify(stage, self.records))
        if self.errors:
            self.fail()
        for path in stage.rglob("*"):
            if path.is_file():
                changed = write(self.base / path.relative_to(stage), path.read_bytes())
                if path.suffix == ".md" and path.name != "index.md":
                    self.stats["written"] += changed
        dump(self.base / "errors.json", self.errors)
        dump(self.manifest, self.records)
        print(len(pages), "pages,", len(self.records)-len(pages), "images,", self.stats)

    def fail(self):
        dump(self.base / "errors.json", self.errors)
        raise SystemExit(f"{len(self.errors)} errors, see {self.base / 'errors.json'}")


def verify(base, records):
    errors = {}
    parser = MarkdownIt("commonmark").enable("table")
    for url, item in records.items():
        try:
            data = (base / item["path"]).read_bytes()
            if digest(data) != item["sha256"]:
                raise ValueError("hash mismatch")
            if "markdown" not in item:
                check_image(data)
                continue
            path = base / item["markdown"]
            md = path.read_bytes()
            if digest(md) != item["markdown_sha256"]:
                raise ValueError("Markdown hash mismatch")
            source = prepare(BeautifulSoup(data, "lxml", from_encoding="utf-8"))
            expected = Counter()
            for tag, attr in references(source):
                dest, frag = resolve(item["final"], tag[attr])
                if dest in records:
                    resource = records[dest]
                    dest = relative(item["markdown"], resource.get("markdown", resource["path"]))
                expected[attr, unquote(dest + ("#" + frag if frag else ""))] += 1
            actual = Counter()
            for block in parser.parse(md.decode()):
                for token in block.children or []:
                    if token.type not in ("link_open", "image"):
                        continue
                    href = token.attrGet("src" if token.type == "image" else "href")
                    actual["src" if token.type == "image" else "href", unquote(href)] += 1
                    target = urlsplit(href)
                    if target.scheme or target.netloc:
                        if token.type == "image" or (kind(href) and href in records):
                            errors[href] = f"not localized in {path}"
                    elif target.path and not (path.parent / unquote(target.path)).is_file():
                        errors[href] = f"broken link in {path}"
                    elif target.fragment and not target.scheme and not target.netloc:
                        linked = path.parent / unquote(target.path) if target.path else path
                        if f'<a name="{target.fragment}">' not in linked.read_text("utf8"):
                            errors[href] = f"broken anchor in {path}"
            if expected != actual:
                errors[url] = f"missing {expected - actual}, unexpected {actual - expected}"
        except Exception as exc:
            errors[url] = str(exc)
    return errors


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", default="docs")
    parser.add_argument("--workers", type=int, choices=range(1, 9), default=4)
    parser.add_argument("--refresh-images", action="store_true")
    parser.add_argument("--offline", action="store_true")
    args = parser.parse_args()
    Mirror(args.output, args.refresh_images, args.offline).run(args.workers)
