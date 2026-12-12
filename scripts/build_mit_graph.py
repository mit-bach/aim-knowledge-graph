"""Build the real MIT people graph from OpenAlex (CC0), then export the HTML. Data goes under data/ and out/ only.
Seeds (one name per line) come from data/seeds.txt, which is gitignored; copy schema/seeds.example.txt there.
Run: python scripts/build_mit_graph.py [--steps 60] [--max-hops 2] [--seeds "A;B"] [--seeds-file F] [--keep]"""
import argparse
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from aimkg import groupings, viz  # noqa: E402
from aimkg.checks import failures, run_checks  # noqa: E402
from aimkg.config import trail_settings  # noqa: E402
from aimkg.connectors import OpenAlex  # noqa: E402
from aimkg.connectors.openalex import STATS  # noqa: E402
from aimkg.models import Ref  # noqa: E402
from aimkg.store import Store  # noqa: E402
from aimkg.trail import Trail  # noqa: E402


ap = argparse.ArgumentParser()
ap.add_argument("--db", default="data/mit_graph.sqlite")
ap.add_argument("--out", default="out/graph.html")
ap.add_argument("--steps", type=int, default=60)
ap.add_argument("--max-hops", type=int, default=2)
ap.add_argument("--seeds", help='names separated by ";" (overrides --seeds-file)')
ap.add_argument("--seeds-file", default="data/seeds.txt")
ap.add_argument("--keep", action="store_true", help="keep an existing DB instead of starting fresh")
a = ap.parse_args()

if a.seeds:
    seeds = [s.strip() for s in a.seeds.split(";") if s.strip()]
elif Path(a.seeds_file).exists():
    seeds = [s.strip() for s in Path(a.seeds_file).read_text().splitlines() if s.strip() and not s.startswith("#")]
else:
    sys.exit(f"No seeds: copy schema/seeds.example.txt to {a.seeds_file} and put real names in it, or pass --seeds.")

db = Path(a.db)
db.parent.mkdir(parents=True, exist_ok=True)
if db.exists() and not a.keep:
    db.unlink()
store = Store(str(db))
cfg = {**trail_settings(), "max_hops": a.max_hops, "explore_share": 0.0, "daily_budget": max(a.steps, 1000)}
trail = Trail(store, [OpenAlex()], cfg, random.Random(0))
for name in seeds:
    trail.seed(Ref("person", name), "seed: MIT faculty (OpenAlex)")
steps = trail.run(a.steps)
groups = groupings.compute(store)
fails = failures(run_checks(store))
store.commit()
print("steps:", len(steps), "| ambiguous:", sum(s.ambiguous for s in steps))
print("graph:", store.counts(), "| groupings:", len(groups))
print("check failures:", fails or "none")
print(f"uncached OpenAlex requests: {STATS['uncached']} (cached hits {STATS['cached']}, reported cost ${STATS['cost_usd']:.4f})")
viz.export(str(db), a.out)
print("wrote", a.out)
