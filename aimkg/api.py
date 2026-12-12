"""The agent's way in, as an MCP server (docs/DESIGN.md §2.6).
Run: pip install -e ".[api]" && python -m aimkg.api --db data/mit_graph.sqlite --html out/graph.html
stdio transport: never print to stdout here; logs go to stderr."""
from __future__ import annotations

import argparse
import functools
import sys

from .api_core import AgentAPI
from .connectors import OpenAlex, synthetic_sources
from .store import Store
from .trail import Trail


def _log(*a) -> None:
    print("[aimkg]", *a, file=sys.stderr, flush=True)


def build(db_path: str, sources: str = "openalex", html: str | None = None):
    from mcp.server.fastmcp import FastMCP

    store = Store(db_path)
    api = AgentAPI(store, Trail(store, [OpenAlex()] if sources == "openalex" else synthetic_sources()))
    mcp = FastMCP("aim-knowledge-graph")

    def tool(fn):
        """Register as an MCP tool; afterwards commit and refresh the HTML so the presenter just reloads."""
        @functools.wraps(fn)
        def run(*a, **k):
            try:
                return fn(*a, **k)
            finally:
                try:
                    store.commit()
                    if html:
                        from .viz import export
                        export(db_path, html)
                except Exception as e:  # noqa: BLE001
                    _log("post-call commit/export failed:", repr(e))
        return mcp.tool()(run)

    @tool
    def open_task(question: str, user_id: str = "demo", task_id: str | None = None) -> dict:
        """START HERE. Returns a task_id and a few starting dossiers (people/orgs) for the question: starting
        points, never the answer. Workflow: open_task -> read_dossier(id, reason) on a starting dossier ->
        next_degree to see who/what is one link away -> read the promising ones -> repeat. Answer only from
        what you read, citing each fact and its source URL at every hop. Pass the task_id to every later call."""
        return api.open_task(question, user_id, task_id)

    @tool
    def read_dossier(dossier_id: str, reason: str, task_id: str | None = None, links: str = "facts") -> dict:
        """Read one dossier: its facts (each with source URLs), the people/orgs it links to, and who links to it.
        Always give a short `reason` (why this dossier helps the question) and the task_id. Cite the source
        URLs from the `markdown` field in your answer. links: 'facts' (default), 'names', or 'none'."""
        return api.read_dossier(dossier_id, reason, task_id, links)

    @tool
    def next_degree(dossier_ids: list[str], task_id: str | None = None, link_types: list[str] | None = None) -> dict:
        """The dossiers one link away from each given dossier, with the fact that links them (predicate in
        `via`, e.g. research::coauthor, research::member_of). Use it to walk the graph hop by hop; you must
        find connections yourself by walking. link_types optionally filters by predicate prefix ('research')."""
        return api.next_degree(dossier_ids, task_id, link_types)

    @tool
    def follow_person(name: str, reason: str, task_id: str | None = None) -> dict:
        """Use when someone you need is NOT in the graph (search found nothing). Researches that one MIT person
        live from OpenAlex (a few seconds), adds them and their MIT co-authors, and returns their dossier plus
        how many new people joined the frontier. One person per call; use sparingly."""
        return api.follow_person(name, reason, task_id, live=True)

    @tool
    def continue_task(question: str, task_id: str) -> dict:
        """A follow-up question in the same task: returns fresh starting dossiers, keeps the same task_id."""
        return api.continue_task(question, task_id)

    return mcp


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--db", required=True)
    p.add_argument("--sources", choices=["openalex", "synthetic"], default="openalex")
    p.add_argument("--html", default=None, help="re-export this graph page after every tool call")
    a = p.parse_args()
    build(a.db, a.sources, a.html).run()
