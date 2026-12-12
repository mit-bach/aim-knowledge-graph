"""Export the graph as one self-contained HTML page. Run: python scripts/export_graph.py --db data/mit_graph.sqlite --out out/graph.html"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from aimkg import viz  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--db", default="data/mit_graph.sqlite")
ap.add_argument("--out", default="out/graph.html")
a = ap.parse_args()
viz.export(a.db, a.out)
print("wrote", a.out)
