"""Department sources. All NTHU department sites run on the same Rpage CMS,
so adding a source is usually just one more entry here.

How to find `site_id` / `category`: open the department's talk list page
("演講公告" → 更多...). Its URL looks like
    https://<host>/p/403-<site_id>-<category>-1.php
If the homepage only shows a tab, search the page source for
`mobile_rcg_mstr&Nbr=<category>` next to the tab id.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Source:
    dept: str          # short key stored in talks.json, used by the UI filter
    name: str          # display name
    base: str          # site root, no trailing slash
    site_id: int
    category: int
    pages: int = 2     # list pages to scan per run (12 posts per page)
    poster: bool = False  # True when posts are a poster image with no body text


SOURCES = [
    Source("cs", "資工系", "https://dcs.site.nthu.edu.tw", 1174, 67, pages=2, poster=True),
    Source("isa", "資應所", "https://isa.site.nthu.edu.tw", 1182, 2619, pages=1),
    # 資安所 (https://iis.site.nthu.edu.tw, site_id 1184) has no talk category
    # as of 2026-12. If one appears, add it like:
    # Source("iis", "資安所", "https://iis.site.nthu.edu.tw", 1184, <category>),
]
