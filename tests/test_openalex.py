"""The OpenAlex connector against fake JSON for fake people (no network)."""
import random

from aimkg.config import trail_settings
from aimkg.connectors import OpenAlex
from aimkg.connectors import openalex as oa
from aimkg.models import Ref
from aimkg.store import Store
from aimkg.trail import Trail

A = "https://openalex.org/A1"


def au(i, name, mit=True):
    return {"author": {"id": f"https://openalex.org/A{i}", "display_name": name},
            "institutions": [{"id": f"https://openalex.org/{oa.MIT if mit else 'I999'}"}]}


def author(i, name):
    return {"id": f"https://openalex.org/A{i}", "display_name": name, "orcid": None,
            "last_known_institutions": [{"id": f"https://openalex.org/{oa.MIT}", "display_name": "Massachusetts Institute of Technology"}],
            "affiliations": [], "topics": [{"display_name": "Fake Topic"}]}


def fake(monkeypatch, n_co=12, search_hits=True):
    calls = []

    def f(url):
        calls.append(url)
        if "/authors/A1" in url:
            return author(1, "Test Author A")
        if "/authors?" in url:
            return {"results": [author(1, "Test Author A")] if search_hits else []}
        if "/works?" in url:
            ws = [{"id": "https://openalex.org/W1", "title": "Fake Paper", "publication_year": 2020,
                   "authorships": [au(1, "Test Author A")] + [au(10 + k, f"Test Coauthor {k}") for k in range(n_co)]
                   + [au(99, "Outsider", mit=False)]},
                  {"id": "https://openalex.org/W2", "title": "Second", "publication_year": 2021,
                   "authorships": [au(1, "Test Author A"), au(10, "Test Coauthor 0")]}]
            return {"results": ws}
        raise AssertionError(url)

    monkeypatch.setattr(oa, "fetch", f)
    return calls


def person(ids=None):
    return {"id": "person:x", "kind": "person", "name": "Test Author A", "ids": ids or {}, "synthetic": 0}


def test_id_first_lookup_skips_search(monkeypatch):
    calls = fake(monkeypatch)
    rec = OpenAlex().lookup(person({"openalex": "A1"}), None, "trail")[0]
    assert rec.payload["match"] == 0.9 and not rec.synthetic and rec.url == "https://openalex.org/A1"
    assert not any("/authors?" in c for c in calls)


def test_mit_coauthors_deduped_and_capped(monkeypatch):
    fake(monkeypatch)
    facts = OpenAlex().lookup(person(), None, "trail")[0].payload["facts"]
    co = [f for f in facts if f["predicate"] == "research::coauthor"]
    names = [f["object"]["name"] for f in co]
    assert len(co) == 10 and len(set(names)) == 10 and "Outsider" not in names and "Test Author A" not in names
    assert co[0]["text"] == 'co-authored "Fake Paper" (2020)' and co[0]["valid_from"] == "2020"
    assert any(f["predicate"] == "research::member_of" and f["object"]["name"] == "MIT" for f in facts)


def test_no_hit_is_ambiguous(monkeypatch):
    fake(monkeypatch, search_hits=False)
    store = Store(":memory:")
    trail = Trail(store, [OpenAlex()], trail_settings(), random.Random(0))
    pid = trail.seed(Ref("person", "Test Nobody"), "seed")
    s = trail.step()
    assert s.ambiguous and store.entity(pid)["status"] == "ambiguous" and not store.facts_about(pid)


def test_research_now_grows_graph(monkeypatch):
    fake(monkeypatch, n_co=3)
    store = Store(":memory:")
    trail = Trail(store, [OpenAlex()], trail_settings(), random.Random(0))
    step, pid = trail.research_now("Test Author A", "asked")
    assert step and not step.ambiguous and step.new_on_frontier == 3
    assert store.entity(pid)["ids"]["openalex"] == "A1" and store.entity(pid)["status"] == "researched"
