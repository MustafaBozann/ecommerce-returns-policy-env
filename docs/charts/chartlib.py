"""Tiny dependency-free SVG chart writer for the README figures.

Each chart is written twice, <name>-light.svg and <name>-dark.svg, and shown with a <picture> element so it
follows the GitHub theme. Model logos: Simple Icons 11.0.0 (CC0); the marks are trademarks of their owners
and are used only to identify the models.
"""
from __future__ import annotations

from html import escape
from pathlib import Path

THEMES = {
    "light": {"bg": "#ffffff", "text": "#191919", "muted": "#666666", "grid": "#e4e4e4", "base": "#bdbdbd",
              "s1": "#257de0", "s2": "#f47230", "good": "#0aac23", "bad": "#dc3c3d", "none": "#ececec",
              "on": "#ffffff"},
    "dark": {"bg": "#0d1117", "text": "#efefef", "muted": "#9c9c9c", "grid": "#2a2f36", "base": "#4a4f57",
             "s1": "#338ced", "s2": "#e76624", "good": "#0aac23", "bad": "#dc3c3d", "none": "#21262d",
             "on": "#ffffff"},
}
FONT = "-apple-system,BlinkMacSystemFont,'Segoe UI',Helvetica,Arial,sans-serif"
LOGO_PATHS = {
    "openai": None,  # filled in from the icon file by load_logos()
    "nvidia": None,  # filled in from the icon file by load_logos()
}


def load_logos(icon_dir: Path) -> None:
    import re
    for name in LOGO_PATHS:
        LOGO_PATHS[name] = re.search(r'd="([^"]+)"', (icon_dir / f"{name}.svg").read_text(encoding="utf-8")).group(1)


def logo(name: str, x: float, y: float, size: float, color: str) -> str:
    k = size / 24
    return f'<path transform="translate({x:.1f},{y:.1f}) scale({k:.4f})" d="{LOGO_PATHS[name]}" fill="{color}"/>'


def _svg(w: int, h: int, t: dict, body: list[str], title: str) -> str:
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" '
            f'role="img" aria-label="{escape(title)}" font-family="{FONT}">'
            f'<title>{escape(title)}</title><rect width="{w}" height="{h}" rx="8" fill="{t["bg"]}"/>'
            + "".join(body) + "</svg>\n")


def _text(x, y, s, fill, size=13, anchor="start", weight=400):
    return (f'<text x="{x:.1f}" y="{y:.1f}" fill="{fill}" font-size="{size}" text-anchor="{anchor}" '
            f'font-weight="{weight}">{escape(s)}</text>')


def _legend(series, t, x, y):
    out = []
    for name, slot, lg in series:
        out.append(f'<rect x="{x}" y="{y - 10}" width="12" height="12" rx="3" fill="{t[slot]}"/>')
        x += 18
        if lg:
            out.append(logo(lg, x, y - 11, 14, t["text"] if lg == "openai" else "#76B900"))
            x += 19
        out.append(_text(x, y, name, t["text"], 13))
        x += 9 * len(name) + 26
    return out


def bar_chart(out_dir: Path, name: str, title: str, subtitle: str, groups: list[str],
              series: list[tuple[str, str, str | None]], values: list[list], width: int = 760) -> None:
    """values[s][g] = (fraction 0..1, label) or None for 'not run'. One y-axis, 0-100 %."""
    for mode, t in THEMES.items():
        h, left, top, plot_h = 352, 56, 116, 180
        plot_w = width - left - 24
        body = [_text(24, 32, title, t["text"], 16, weight=600), _text(24, 54, subtitle, t["muted"], 13)]
        body += _legend(series, t, 24, 80)
        for p in (0, 25, 50, 75, 100):
            y = top + plot_h * (1 - p / 100)
            body.append(f'<line x1="{left}" x2="{left + plot_w}" y1="{y:.1f}" y2="{y:.1f}" '
                        f'stroke="{t["base"] if p == 0 else t["grid"]}" stroke-width="1"/>')
            body.append(_text(left - 8, y + 4, f"{p}%", t["muted"], 11, "end"))
        gw = plot_w / len(groups)
        bw = min(56, (gw - 28) / len(series))
        for g, label in enumerate(groups):
            gx = left + gw * g + (gw - bw * len(series) - 2 * (len(series) - 1)) / 2
            for s, (_, slot, _) in enumerate(series):
                v = values[s][g]
                x = gx + s * (bw + 2)
                if v is None:
                    body.append(_text(x + bw / 2, top + plot_h - 8, "not run", t["muted"], 11, "middle"))
                    continue
                frac, lab = v
                bh = max(plot_h * frac, 0)
                y = top + plot_h - bh
                if bh >= 4:
                    body.append(f'<path d="M{x:.1f},{top + plot_h:.1f} V{y + 4:.1f} Q{x:.1f},{y:.1f} {x + 4:.1f},{y:.1f} '
                                f'H{x + bw - 4:.1f} Q{x + bw:.1f},{y:.1f} {x + bw:.1f},{y + 4:.1f} V{top + plot_h:.1f} Z" '
                                f'fill="{t[slot]}"/>')
                body.append(_text(x + bw / 2, y - 6, lab, t["text"], 12, "middle", 600))
            body.append(_text(left + gw * g + gw / 2, top + plot_h + 22, label, t["text"], 13, "middle"))
        (out_dir / f"{name}-{mode}.svg").write_text(_svg(width, h, t, body, title), encoding="utf-8", newline="\n")


def grid_chart(out_dir: Path, name: str, title: str, subtitle: str, rows: list[tuple[str, str]],
               cols: list[tuple[str, str | None]], cells: list[list]) -> None:
    """cells[r][c] = True (pass), False (fail), None (not run), or a string like '2/2'."""
    for mode, t in THEMES.items():
        lw, tw, cw, ch, top = 230, 70, 118, 26, 112
        w = lw + tw + cw * len(cols) + 24
        h = top + ch * len(rows) + 46
        body = [_text(24, 32, title, t["text"], 16, weight=600), _text(24, 54, subtitle, t["muted"], 13)]
        for c, (cname, lg) in enumerate(cols):
            cx = lw + tw + cw * c + cw / 2
            if lg:
                body.append(logo(lg, cx - 8, top - 50, 16, t["text"] if lg == "openai" else "#76B900"))
            body.append(_text(cx, top - 14, cname, t["text"], 12, "middle", 600))
        body.append(_text(24, top - 14, "Task", t["muted"], 12, weight=600))
        body.append(_text(lw, top - 14, "Label", t["muted"], 12, weight=600))
        for r, (rname, rlabel) in enumerate(rows):
            y = top + ch * r
            body.append(_text(24, y + 17, rname, t["text"], 13))
            body.append(_text(lw, y + 17, rlabel, t["muted"], 12))
            for c in range(len(cols)):
                v = cells[r][c]
                x = lw + tw + cw * c + 6
                if v is None:
                    fill, mark, ink = t["none"], "not run", t["muted"]
                elif v is False:
                    fill, mark, ink = t["bad"], "✕ fail", t["on"]
                else:
                    fill, mark, ink = t["good"], "✓ " + (v if isinstance(v, str) else "pass"), t["on"]
                body.append(f'<rect x="{x:.1f}" y="{y + 2:.1f}" width="{cw - 12}" height="{ch - 4}" rx="4" fill="{fill}"/>')
                body.append(_text(x + (cw - 12) / 2, y + 17, mark, ink, 12, "middle", 600))
        body.append(_text(24, h - 16, "Each cell is one run (reward 1.0 = pass). 'not run': the task was added after that run.",
                          t["muted"], 11))
        (out_dir / f"{name}-{mode}.svg").write_text(_svg(w, h, t, body, title), encoding="utf-8", newline="\n")


def picture(path: str, name: str, alt: str) -> str:
    return (f'<picture>\n  <source media="(prefers-color-scheme: dark)" srcset="{path}/{name}-dark.svg">\n'
            f'  <img alt="{escape(alt)}" src="{path}/{name}-light.svg">\n</picture>')
