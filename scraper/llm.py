"""Talk extraction through OpenRouter free models.

Free models come and go, so candidates are read from OpenRouter's public model
list on each run (any `:free` model that accepts the needed input), with
OPENROUTER_MODELS as an optional preferred list in front.
"""

import base64
import json
import os
import re
import time

import requests
from openai import OpenAI, APIStatusError, APIError

from . import rpage

API_BASE = "https://openrouter.ai/api/v1"
MAX_MODELS_PER_ITEM = 3
PAUSE_SECONDS = 4  # free tier: ~20 requests/minute

# Tried first when present in the free list; the rest follow in list order.
PREFERRED = [
    "google/gemma-4-31b-it:free",
    "nvidia/nemotron-3.5-super-vl:free",
    "google/gemma-4-26b-a4b-it:free",
    "meta/muse-ember-1.1:free",
]

FIELDS = ("title", "start", "end", "location", "speaker", "affiliation",
          "background", "abstract", "is_talk")

SYSTEM = """You extract seminar/talk details from a university department announcement
(National Tsing Hua University, Taiwan). Reply with ONE JSON object and nothing else:

{
  "is_talk": true,            // false if this is not a talk/seminar/lecture/workshop announcement
  "title": "",                // talk title, original language; if both Chinese and English, keep both
  "start": "YYYY-MM-DD HH:mm",// start time, 24h, Taiwan time. "YYYY-MM-DD" if no time given
  "end": "HH:mm",             // end time or null
  "location": "",             // room / building, as written
  "speaker": "",              // name(s) only
  "affiliation": "",          // speaker's title and organization, short
  "background": "",           // speaker background in 1-2 sentences (education, position, research)
  "abstract": ""              // what the talk is about, at most 2 sentences
}

Rules:
- Dates like 115年 use the ROC calendar: add 1911 (115年 = 2026).
- 上午 = AM, 下午/晚上 = PM.
- Write background and abstract in the language of the announcement.
- Use "" (or null for end) when a field is truly not stated. Do not invent facts."""


class QuotaExhausted(Exception):
    pass


class Extractor:
    def __init__(self, api_key: str):
        self.client = OpenAI(base_url=API_BASE, api_key=api_key, max_retries=0, timeout=90)
        self._models: list[dict] | None = None
        self.calls = 0

    # ---- model choice -------------------------------------------------
    def _free_models(self) -> list[dict]:
        if self._models is None:
            try:
                data = requests.get(f"{API_BASE}/models", timeout=30).json()["data"]
            except Exception as e:  # noqa: BLE001
                print(f"  ! could not list models: {e}")
                data = []
            self._models = [m for m in data if m["id"].endswith(":free")
                            and "text" in m.get("architecture", {}).get("output_modalities", ["text"])]
        return self._models

    def candidates(self, vision: bool) -> list[str]:
        ok = [m["id"] for m in self._free_models()
              if not vision or "image" in m.get("architecture", {}).get("input_modalities", [])]
        env = [s.strip() for s in os.getenv("OPENROUTER_MODELS", "").split(",") if s.strip()]
        ordered = env + [m for m in PREFERRED if m in ok] + ok
        ordered.append("openrouter/free")  # OpenRouter's own free router, last resort
        return list(dict.fromkeys(ordered))

    # ---- extraction ---------------------------------------------------
    def extract(self, *, list_title: str, posted: str | None, text: str,
                images: list[str]) -> tuple[dict, str] | None:
        """Returns (fields, model_id) or None if every model failed."""
        user_text = (f"List title: {list_title}\nPosted on: {posted or 'unknown'}\n\n"
                     f"Announcement body:\n{text[:6000] or '(no text; the details are in the attached poster image)'}")
        content: list[dict] = [{"type": "text", "text": user_text}]
        for url in images[:2]:
            try:
                r = rpage.get(url)
                mime = r.headers.get("content-type", "image/png").split(";")[0]
                if not mime.startswith("image/"):
                    continue
                b64 = base64.b64encode(r.content).decode()
                content.append({"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}})
            except Exception as e:  # noqa: BLE001
                print(f"  ! image download failed {url}: {e}")
        vision = len(content) > 1

        for model in self.candidates(vision)[:MAX_MODELS_PER_ITEM]:
            if self.calls:
                time.sleep(PAUSE_SECONDS)
            self.calls += 1
            try:
                resp = self.client.chat.completions.create(
                    model=model,
                    messages=[{"role": "system", "content": SYSTEM},
                              {"role": "user", "content": content}],
                    temperature=0,
                )
                raw = resp.choices[0].message.content or ""
                data = parse_json(raw)
                if data is None:
                    print(f"  ! {model}: unparseable reply: {raw[:120]!r}")
                    continue
                return clean(data), model
            except APIStatusError as e:
                msg = str(e)
                print(f"  ! {model}: HTTP {e.status_code} {msg[:160]}")
                if e.status_code == 401:
                    raise QuotaExhausted("invalid OPENROUTER_API_KEY") from e
                if e.status_code == 429 and "per-day" in msg:
                    raise QuotaExhausted("daily free-model quota used up") from e
            except (APIError, IndexError, AttributeError) as e:
                print(f"  ! {model}: {type(e).__name__}: {str(e)[:160]}")
        return None


def parse_json(raw: str) -> dict | None:
    raw = re.sub(r"<think>.*?</think>", "", raw, flags=re.S)
    raw = re.sub(r"```(?:json)?", "", raw)
    start, end = raw.find("{"), raw.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        data = json.loads(raw[start:end + 1])
    except json.JSONDecodeError:
        # tolerate // comments and trailing commas copied from the template
        s = re.sub(r"(?m)\s//[^\n\"]*$", "", raw[start:end + 1])
        s = re.sub(r",\s*([}\]])", r"\1", s)
        try:
            data = json.loads(s)
        except json.JSONDecodeError:
            return None
    return data if isinstance(data, dict) else None


def clean(d: dict) -> dict:
    out = {}
    for k in FIELDS:
        v = d.get(k)
        if k == "is_talk":
            out[k] = v is not False and str(v).lower() != "false"
            continue
        v = "" if v is None else " ".join(str(v).split())
        if v.lower() in ("null", "none", "n/a", "unknown", "未提供", "無"):
            v = ""
        out[k] = v
    if out["start"] and not re.fullmatch(r"\d{4}-\d{2}-\d{2}( \d{2}:\d{2})?", out["start"]):
        out["start"] = ""
    if out["end"] and not re.fullmatch(r"\d{1,2}:\d{2}", out["end"]):
        out["end"] = ""
    return out
