"""OpenAlex: real authors, their affiliations, topics and MIT-centric co-authors (docs/DESIGN.md §2.1).

Terms: CC0 data, free API. Without a key the budget is tiny and shared per IP, so every GET is cached
on disk forever (data/openalex_cache) and a build stays under ~300 uncached requests.
No contact info is ever sent: the User-Agent is generic; an optional key comes from OPENALEX_API_KEY."""
from __future__ import annotations

import hashlib
import json
import os
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from ..models import Reason, Record, Trigger
from .base import Connector, SourceRules

BASE = "https://api.openalex.org"
MIT = "I63966007"   # Massachusetts Institute of Technology (verified via /institutions?search=...)
CACHE = Path(__file__).resolve().parents[2] / "data" / "openalex_cache"
STATS = {"uncached": 0, "cached": 0, "cost_usd": 0.0}

RULES = SourceRules(
    terms_url="https://openalex.org/pricing",
    rate_per_sec=8, daily_limit=300, cadence_days=180, may_store=["*"],
    notes="CC0. No key: ~$0.10/day shared per IP (a search can cost 10x a get). Cache everything; select= fields only.")


def _short(openalex_id: str | None) -> str:
    return (openalex_id or "").rsplit("/", 1)[-1]


def _ssl_context() -> ssl.SSLContext:
    """python.org builds on macOS ship without CA certs: use certifi if present, else the system bundle."""
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        sysca = Path("/etc/ssl/cert.pem")
        return ssl.create_default_context(cafile=str(sysca) if sysca.exists() else None)


def fetch(url: str) -> dict[str, Any]:
    """GET one URL as JSON, cached on disk by URL (without api_key). Patched in tests."""
    clean = urllib.parse.urlsplit(url)
    q = [kv for kv in urllib.parse.parse_qsl(clean.query, keep_blank_values=True) if kv[0] != "api_key"]
    key = hashlib.sha1(urllib.parse.urlunsplit(clean._replace(query=urllib.parse.urlencode(q))).encode()).hexdigest()
    path = CACHE / f"{key}.json"
    if path.exists():
        STATS["cached"] += 1
        return json.loads(path.read_text())
    if os.environ.get("OPENALEX_API_KEY"):
        url += ("&" if "?" in url else "?") + "api_key=" + urllib.parse.quote(os.environ["OPENALEX_API_KEY"])
    req = urllib.request.Request(url, headers={"User-Agent": "aimkg-demo/0.2", "Accept": "application/json"})
    last: Exception | None = None
    for attempt in range(4):
        time.sleep(0.12 + attempt * 1.5)
        try:
            with urllib.request.urlopen(req, timeout=30, context=_ssl_context()) as r:
                data = json.loads(r.read())
            break
        except urllib.error.HTTPError as e:
            last = e
            if e.code == 404:
                data = {"error": 404}
                break
            if e.code != 429 and e.code < 500:
                raise RuntimeError(f"OpenAlex error {e.code} for {url.split('api_key')[0]}") from e
        except (urllib.error.URLError, TimeoutError) as e:
            last = e
    else:
        raise RuntimeError(f"OpenAlex unreachable or over budget ({last}); cached data is still usable") from last
    STATS["uncached"] += 1
    STATS["cost_usd"] += (data.get("meta") or {}).get("cost_usd", 0) or 0   # kept to watch the free budget
    data.pop("meta", None)
    CACHE.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data))
    print(f"openalex GET {url.split('?')[0]} (uncached #{STATS['uncached']})", file=sys.stderr)
    return data


def _url(path: str, **params: Any) -> str:
    return f"{BASE}{path}?" + urllib.parse.urlencode(params, safe=":,|") if params else f"{BASE}{path}"


def _org_name(inst: dict[str, Any]) -> str:
    n = inst.get("display_name", "")
    return "MIT" if n == "Massachusetts Institute of Technology" else n


class OpenAlex(Connector):
    name = "openalex"
    rules = RULES

    def __init__(self, max_coauthors: int = 10, n_works: int = 15) -> None:
        self.max_coauthors, self.n_works = max_coauthors, n_works

    def covers(self, p: dict[str, Any]) -> bool:
        return p["kind"] == "person" and not p.get("synthetic")

    def _author(self, p: dict[str, Any]) -> dict[str, Any] | None:
        if p["ids"].get("openalex"):
            a = fetch(_url(f"/authors/{p['ids']['openalex']}", select=AUTHOR_FIELDS))
            return None if a.get("error") else a
        res = fetch(_url("/authors", search=p["name"], filter=f"affiliations.institution.id:{MIT}",
                         sort="works_count:desc", **{"per-page": 3}, select=AUTHOR_FIELDS)).get("results", [])
        return res[0] if res else None

    def lookup(self, p: dict[str, Any], reason: Reason, trigger: Trigger) -> list[Record]:
        a = self._author(p)
        if a is None:
            return [Record(self.name, f"{BASE}/authors?search={urllib.parse.quote(p['name'])}", {"match": 0.0}, trigger)]
        aid = _short(a["id"])
        ids = {"openalex": aid, **({"orcid": a["orcid"].rsplit("/", 1)[-1]} if a.get("orcid") else {})}
        me = {"kind": "person", "name": p["name"], "ids": ids}
        facts: list[dict[str, Any]] = []
        insts, seen = [], set()
        for inst in [i for i in a.get("last_known_institutions") or []] + \
                [x["institution"] for x in sorted(a.get("affiliations") or [], key=lambda x: -max(x.get("years") or [0]))]:
            if inst.get("id") and inst["id"] not in seen:
                seen.add(inst["id"])
                insts.append(inst)
        insts.sort(key=lambda i: _short(i["id"]) != MIT)   # MIT first, stable otherwise
        for inst in insts[:3]:
            org = {"kind": "org", "name": _org_name(inst), "ids": {"openalex": _short(inst["id"])}}
            facts.append({"subject": me, "predicate": "research::member_of", "object": org,
                          "text": f"affiliated with {org['name']}", "confidence": 0.9})
        for t in (a.get("topics") or [])[:3]:
            facts.append({"subject": me, "predicate": "about::field", "value": t["display_name"],
                          "text": "research topic", "confidence": 0.9})
        works = fetch(_url("/works", filter=f"author.id:{aid}", sort="cited_by_count:desc", select="id,title,publication_year,authorships",
                           **{"per-page": self.n_works})).get("results", [])
        best: dict[str, dict[str, Any]] = {}   # co-author id -> their most-cited shared work (works come sorted)
        for w in works:
            for au in w.get("authorships") or []:
                x = au.get("author") or {}
                xid = _short(x.get("id"))
                if not xid or xid == aid or xid in best:
                    continue
                if any(_short(i.get("id")) == MIT for i in au.get("institutions") or []):
                    best[xid] = {"w": w, "name": x.get("display_name") or xid}
        for xid, b in list(best.items())[: self.max_coauthors]:
            w = b["w"]
            yr = w.get("publication_year")
            facts.append({"subject": me, "predicate": "research::coauthor",
                          "object": {"kind": "person", "name": b["name"], "ids": {"openalex": xid}},
                          "text": f'co-authored "{w.get("title")}" ({yr})', "valid_from": str(yr) if yr else None,
                          "confidence": 0.9})
        for w in works[:3]:
            if w.get("title"):
                facts.append({"subject": me, "predicate": "research::authored", "text": f'authored "{w["title"]}"',
                              "object": {"kind": "work", "name": w["title"], "ids": {"openalex": _short(w["id"])}},
                              "valid_from": str(w["publication_year"]) if w.get("publication_year") else None,
                              "confidence": 0.9})
        return [Record(self.name, f"https://openalex.org/{aid}", {"match": 0.9, "ids": ids, "facts": facts}, trigger)]


AUTHOR_FIELDS = "id,display_name,orcid,last_known_institutions,affiliations,topics,works_count"
