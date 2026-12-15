"""Regenerates the README figures: python docs/charts/make_charts.py (no dependencies)."""
import sys
from pathlib import Path
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from chartlib import bar_chart, grid_chart, load_logos  # noqa: E402
load_logos(HERE)

bar_chart(HERE, "pass-k", "One pass in one world is not the same as knowing the task",
          "GPT-6 Luna, 100 generated tasks x 3 world variants (300 episodes). pass^k = passed in all k variants.",
          ["pass^1", "pass^2", "pass^3"],
          [("GPT-6 Luna", "s1", "openai")],
          [[(0.82, "82%"), (0.71, "71%"), (0.63, "63%")]])
