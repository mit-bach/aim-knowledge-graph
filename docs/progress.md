# Progress

## To do / open
- [ ] Open `out/graph.html` in a real browser once before the demo (needs internet for vis-network CDN)
- [ ] Optional: free OpenAlex API key (env `OPENALEX_API_KEY`) for a bigger daily budget; no key ≈ 100 searches/day
- [ ] After the demo: `claude mcp remove aimkg`
- [ ] Open: more connectors (DBLP, ORCID, SEC), evals in three arms, de-noising OpenAlex affiliations

## 2026-12-11/12: real-data demo (local only, not committed)
- Added an OpenAlex connector, a build script (8 MIT robotics/ML seeds, 2 hops, 60 researched), an interactive graph page with an agent-path replay, and a live `follow_person`.
- Graph: 377 dossiers (192 people, 66 orgs, 119 works), 1,057 facts, 877 links; about 120 API requests, all cached in `data/openalex_cache/`.
- Decisions:
  - Co-authors are kept only if they list MIT on the shared paper, so the graph stays centred on MIT.
  - Every response is cached on disk, so rebuilds and the demo cost nothing.
  - Claude Code is connected through local-scope MCP, so no config goes into the repo.
  - `mcp` is pinned below 2, because 2.x removed FastMCP.
- Real-person data lives only in `data/` and `out/`, both gitignored.
