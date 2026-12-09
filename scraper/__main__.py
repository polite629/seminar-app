"""Update docs/talks.json from all sources.

    python -m scraper              # normal run (uses OPENROUTER_API_KEY if set)
    python -m scraper --no-llm     # rules only, no API calls
    python -m scraper --reparse    # parse every listed post again
"""

import argparse
import json
import os
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from dotenv import load_dotenv

from . import fallback, rpage
from .llm import Extractor, QuotaExhausted
from .sources import SOURCES

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "docs" / "talks.json"
TW = timezone(timedelta(hours=8))
MAX_LLM_ATTEMPTS = 3   # per post, across runs, before settling for the rules result
DEFAULT_MINUTES = 120  # assumed length when a talk has no end time


def load() -> dict:
    if DATA.exists():
        return json.loads(DATA.read_text(encoding="utf-8"))
    return {"updated_at": None, "sources": [], "talks": []}


def ended(start: str | None, end: str | None, now: datetime) -> bool:
    """True once a talk is over. Unknown date -> not ended; today without a time -> not ended."""
    day, _, hm = (start or "").partition(" ")
    try:
        d = date.fromisoformat(day)
    except ValueError:
        return False
    if d != now.date() or not hm:
        return d < now.date()
    begin = datetime.fromisoformat(f"{day}T{hm}").replace(tzinfo=TW)
    finish = (datetime.fromisoformat(f"{day}T{end}").replace(tzinfo=TW)
              if end and end > hm else begin + timedelta(minutes=DEFAULT_MINUTES))
    return now > finish


def merge_start(rule: str | None, llm: str) -> str | None:
    """Date from the rules (list titles are reliable), time from the LLM when it has one."""
    if not llm:
        return rule
    if not rule:
        return llm
    rd, _, rt = rule.partition(" ")
    ld, _, lt = llm.partition(" ")
    if rd != ld:
        print(f"  ~ date mismatch rules={rd} llm={ld}; keeping rules date")
    t = lt or rt
    return f"{rd} {t}" if t else rd


def build(src, item, detail, rule: dict, llm: tuple[dict, str] | None, prev: dict | None) -> dict:
    rec = {
        "id": item.id, "dept": src.dept, "url": item.url,
        "list_title": item.title, "posted": item.posted,
        "poster": detail.images[0] if src.poster and detail.images else None,
        "is_talk": True, "end": "",
        **rule,
    }
    rec["background"] = shorten(rec["background"], 400)
    rec["abstract"] = shorten(rec["abstract"], 400)
    rec["parsed_by"] = "rules"
    rec["attempts"] = (prev or {}).get("attempts", 0)
    if llm:
        data, model = llm
        for k, v in data.items():
            if k == "start":
                rec["start"] = merge_start(rule["start"], v)
            elif v != "":
                rec[k] = v
        rec["parsed_by"] = model
    return rec


def shorten(s: str, n: int) -> str:
    s = " ".join((s or "").split())
    return s if len(s) <= n else s[: n - 1].rstrip() + "…"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-llm", action="store_true")
    ap.add_argument("--reparse", action="store_true")
    ap.add_argument("--max-llm", type=int, default=int(os.getenv("MAX_LLM_PER_RUN", "30")),
                    help="max posts sent to the LLM per run (free tier allows ~50 requests/day)")
    args = ap.parse_args()

    load_dotenv(ROOT / ".env")
    key = os.getenv("OPENROUTER_API_KEY", "").strip()
    extractor = Extractor(key) if key and not args.no_llm else None
    if not extractor:
        print("LLM disabled (no OPENROUTER_API_KEY or --no-llm): using rule-based parsing only")

    db = load()
    talks = {t["id"]: t for t in db["talks"]}
    before = json.dumps(db["talks"], ensure_ascii=False, sort_keys=True)
    now = datetime.now(TW)
    llm_budget = args.max_llm

    for src in SOURCES:
        print(f"== {src.name} ({src.dept})")
        try:
            items = rpage.fetch_list(src)
        except Exception as e:  # noqa: BLE001 - one broken site must not stop the others
            print(f"  ! list failed: {e}")
            continue
        skipped = 0
        for item in items:
            prev = talks.get(item.id)
            # Past talks are not wanted: decide from the list title before fetching anything
            title_start = fallback.parse(src.dept, item.title, "", item.posted)["start"]
            if ended(title_start, "", now) or (prev and ended(prev.get("start"), prev.get("end"), now)):
                skipped += 1
                continue
            retry_llm = (extractor and prev and prev.get("parsed_by") == "rules"
                         and prev.get("attempts", 0) < MAX_LLM_ATTEMPTS)
            if prev and not args.reparse and not retry_llm:
                continue
            if prev and retry_llm and llm_budget <= 0:
                continue
            try:
                detail = rpage.fetch_detail(item.url)
            except Exception as e:  # noqa: BLE001
                print(f"  ! {item.id} detail failed: {e}")
                continue
            rule = fallback.parse(src.dept, item.title, detail.text, item.posted)
            if ended(rule["start"], "", now):
                skipped += 1
                continue

            llm = None
            if extractor and llm_budget > 0:
                llm_budget -= 1
                try:
                    llm = extractor.extract(list_title=item.title, posted=item.posted,
                                            text=detail.text,
                                            images=detail.images if src.poster else [])
                except QuotaExhausted as e:
                    print(f"  ! LLM stopped: {e}")
                    extractor = None
                if not llm:
                    prev = {**(prev or {}), "attempts": (prev or {}).get("attempts", 0) + 1}

            rec = build(src, item, detail, rule, llm, prev)
            talks[item.id] = rec
            print(f"  + {item.id} [{rec['parsed_by']}] {rec['start']} | {rec['title'][:50]}")
        print(f"  {skipped} past talks skipped")

    kept = [t for t in talks.values() if not ended(t.get("start"), t.get("end"), now)]
    kept.sort(key=lambda t: (t.get("start") or "9999", t["id"]))

    db["sources"] = [{"dept": s.dept, "name": s.name,
                      "url": f"{s.base}/p/403-{s.site_id}-{s.category}-1.php"} for s in SOURCES]
    db["talks"] = kept
    if json.dumps(kept, ensure_ascii=False, sort_keys=True) != before or not DATA.exists():
        db["updated_at"] = datetime.now(TW).isoformat(timespec="minutes")
        DATA.write_text(json.dumps(db, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(f"wrote {len(kept)} talks -> {DATA}")
    else:
        print("no changes")


if __name__ == "__main__":
    main()
