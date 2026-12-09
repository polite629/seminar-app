"""Rule-based parsing. Used when no LLM is available or its answer is unusable,
and to fill fields the LLM left empty. Good for ISA's labelled text posts;
for CS posters it can only read the list title (date + topic + speaker)."""

import re
from datetime import date

MONTHS = {m: i + 1 for i, m in enumerate(
    "jan feb mar apr may jun jul aug sep oct nov dec".split())}

LABELS = {
    "speaker": ["speaker", "speakers", "講者", "主講人", "主講者", "演講者"],
    "title": ["topic", "title", "題目", "講題", "演講題目", "題 目"],
    "time": ["date", "time", "date & time", "時間", "日期", "時 間"],
    "location": ["location", "venue", "place", "room", "地點", "地 點"],
    "abstract": ["abstract", "摘要", "演講摘要"],
    "bio": ["biography", "bio", "speaker bio", "about the speaker", "short bio",
            "講者簡介", "講者介紹", "簡歷", "簡介"],
    "_other": ["hosted by", "host", "主持人", "聯絡人", "contact"],
}
_LABEL_RE = re.compile(
    r"^\s*(" + "|".join(sorted((re.escape(l) for ls in LABELS.values() for l in ls),
                               key=len, reverse=True)) + r")\.?\s*(?:[:：]\s*(.*)|$)",
    re.I)
_LABEL_KEY = {l.lower(): k for k, ls in LABELS.items() for l in ls}


def parse_labelled(text: str) -> dict[str, str]:
    """'Speaker:\\nName\\nTopic:\\n...' style text -> {field: value}."""
    out: dict[str, list[str]] = {}
    cur = None
    for line in text.splitlines():
        m = _LABEL_RE.match(line)
        if m:
            cur = _LABEL_KEY[m.group(1).lower()]
            out.setdefault(cur, [])
            if m.group(2):
                out[cur].append(m.group(2).strip())
        elif cur:
            out[cur].append(line.strip())
    return {k: "\n".join(v).strip() for k, v in out.items() if k != "_other" and any(v)}


def _closest_year(month: int, day: int, ref: date) -> int:
    best = None
    for y in (ref.year - 1, ref.year, ref.year + 1):
        try:
            d = date(y, month, day)
        except ValueError:
            continue
        if best is None or abs((d - ref).days) < abs((best - ref).days):
            best = d
    return best.year if best else ref.year


def parse_when(s: str, ref: date) -> str | None:
    """Find a date (and start time) in free text -> 'YYYY-MM-DD[ HH:mm]'."""
    if not s:
        return None
    y = mo = d = None
    pos = 0
    pats = [
        (r"(\d{2,3})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日", "roc"),
        (r"(20\d{2})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日", "ymd"),
        (r"(20\d{2})[-/.](\d{1,2})[-/.](\d{1,2})", "ymd"),
        (r"(20\d{2})-([A-Za-z]{3})[a-z]*-(\d{1,2})", "yMd"),
        (r"(\d{1,2})[-\s]([A-Za-z]{3})[a-z]*[-\s,]+(20\d{2})", "dMy"),
        (r"([A-Za-z]{3})[a-z]*\.?\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(20\d{2})", "Mdy"),
        (r"(?<![\d/])(\d{1,2})\s*月\s*(\d{1,2})\s*日", "md"),
        (r"(?<![\d/])(\d{1,2})/(\d{1,2})(?![\d/])", "md"),
    ]
    for pat, kind in pats:
        m = re.search(pat, s)
        if not m:
            continue
        g = m.groups()
        try:
            if kind == "roc":
                y, mo, d = int(g[0]) + 1911, int(g[1]), int(g[2])
            elif kind == "ymd":
                y, mo, d = int(g[0]), int(g[1]), int(g[2])
            elif kind == "yMd":
                y, mo, d = int(g[0]), MONTHS[g[1].lower()], int(g[2])
            elif kind == "dMy":
                y, mo, d = int(g[2]), MONTHS[g[1].lower()], int(g[0])
            elif kind == "Mdy":
                y, mo, d = int(g[2]), MONTHS[g[0].lower()], int(g[1])
            else:
                mo, d = int(g[0]), int(g[1])
                y = _closest_year(mo, d, ref)
            date(y, mo, d)
        except (KeyError, ValueError):
            y = None
            continue
        pos = m.end()
        break
    if y is None:
        return None
    out = f"{y:04d}-{mo:02d}-{d:02d}"

    # time: prefer one after the date, else anywhere
    for chunk in (s[pos:], s):
        t = re.search(r"(上午|下午|中午|晚上)?\s*(\d{1,2})\s*[:：]\s*(\d{2})\s*(am|pm|a\.m\.|p\.m\.)?",
                      chunk, re.I)
        if t:
            h, mi = int(t.group(2)), int(t.group(3))
            ampm = (t.group(1) or "") + (t.group(4) or "").lower()
            if any(k in ampm for k in ("下午", "晚上", "pm", "p.m.")) and h < 12:
                h += 12
            if h < 24 and mi < 60:
                return f"{out} {h:02d}:{mi:02d}"
    return out


def parse(dept: str, list_title: str, detail_text: str, posted: str | None) -> dict:
    """Best-effort talk record from the list title and the post body."""
    ref = date.fromisoformat(posted) if posted else date.today()
    rec = {"title": "", "start": None, "location": "", "speaker": "",
           "affiliation": "", "background": "", "abstract": ""}

    lab = parse_labelled(detail_text) if detail_text else {}
    if lab:
        rec["title"] = " ".join(lab.get("title", "").split())
        sp = lab.get("speaker", "").splitlines()
        if sp:
            rec["speaker"] = sp[0]
            rec["affiliation"] = ", ".join(sp[1:3])
        rec["location"] = " ".join(lab.get("location", "").split())
        rec["start"] = parse_when(lab.get("time", ""), ref)
        rec["abstract"] = lab.get("abstract", "")
        rec["background"] = lab.get("bio", "")

    # List titles: "12/17 (四) Topic 主講人: Name (Org)" or "[2026-Dec-02] Topic"
    t = list_title
    t = re.sub(r"^\s*\[[^\]]*\]\s*", "", t)
    t = re.sub(r"^\s*\d{1,2}/\d{1,2}\s*[（(][一二三四五六日][)）]\s*", "", t)
    m = re.search(r"\s*(?:主講人|講者|Speaker)\s*[:：]\s*", t)
    topic, speaker = (t[:m.start()], t[m.end():]) if m else (t, "")
    if not rec["title"]:
        rec["title"] = topic.strip()
    if not rec["speaker"] and speaker:
        # "Name (Org)" -> split on the LAST parenthesis; names may contain "(Maso)"
        m = re.match(r"(.*\S)\s*[（(]([^()（）]+)[)）]\s*$", speaker)
        rec["speaker"], rec["affiliation"] = (m.group(1), m.group(2)) if m else (speaker.strip(), "")
    if not rec["start"]:
        rec["start"] = parse_when(list_title, ref)
    return rec
