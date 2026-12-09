"""Fetching from NTHU Rpage CMS sites (list pages and post pages)."""

import re
from dataclasses import dataclass, field
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

from .sources import Source

HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; nthu-seminar-app/1.0)"}
TIMEOUT = 30

_session = requests.Session()
_session.headers.update(HEADERS)


def get(url: str) -> requests.Response:
    r = _session.get(url, timeout=TIMEOUT)
    r.raise_for_status()
    return r


@dataclass
class ListItem:
    id: str
    url: str
    title: str
    posted: str | None  # YYYY-MM-DD when the list shows it


@dataclass
class Detail:
    title: str
    text: str
    images: list[str] = field(default_factory=list)


BLOCK_TAGS = ["p", "div", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6",
              "table", "ul", "ol", "section", "blockquote"]
INVISIBLE = dict.fromkeys(map(ord, "​‌‍﻿"), None)


def block_text(el) -> str:
    """Text with line breaks only at block boundaries, so inline <span>s stay on one line."""
    for br in el.find_all("br"):
        br.replace_with("\n")
    for blk in el.find_all(BLOCK_TAGS):
        blk.insert_after("\n")
    raw = el.get_text("").translate(INVISIBLE).replace("\xa0", " ")
    lines = (" ".join(ln.split()) for ln in raw.splitlines())
    return "\n".join(ln for ln in lines if ln)


def post_id(src: Source, url: str) -> str | None:
    m = re.search(r"/p/406-\d+-(\d+)", url)
    return f"{src.dept}-{m.group(1)}" if m else None


def fetch_list(src: Source) -> list[ListItem]:
    items: list[ListItem] = []
    seen = set()
    for page in range(1, src.pages + 1):
        url = f"{src.base}/p/403-{src.site_id}-{src.category}-{page}.php?Lang=zh-tw"
        soup = BeautifulSoup(get(url).text, "html.parser")
        for box in soup.select("#pageptlist .mtitle"):
            a = box.find("a", href=True)
            if not a:
                continue
            href = urljoin(url, a["href"]).replace("?Lang=zh-tw", "")
            pid = post_id(src, href)
            if not pid or pid in seen:
                continue
            seen.add(pid)
            date = box.select_one(".mdate")
            posted = date.get_text(strip=True) if date else None
            items.append(ListItem(pid, href, " ".join(a.get_text().split()), posted or None))
    return items


def fetch_detail(url: str) -> Detail:
    soup = BeautifulSoup(get(url).text, "html.parser")
    title_el = soup.select_one(".mpgtitle")
    title = " ".join(title_el.get_text().split()) if title_el else ""
    body = soup.select_one(".mpgdetail")
    text = ""
    if body:
        for tag in body(["script", "style"]):
            tag.decompose()
        text = block_text(body)
    images: list[str] = []
    for img in soup.select(".mcont img[src]"):
        src = urljoin(url, img["src"])
        if "/var/file/" in src and src not in images:
            images.append(src)
    return Detail(title, text, images)
