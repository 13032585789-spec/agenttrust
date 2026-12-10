"""HTML report over one or more tracks (one section per track plus an overview).

Each track may define ``summarize(results) -> dict[str, str|float]`` for its own
headline metrics (e.g. pass rate for verify, precision/recall for audit). Without
it, the report shows generic verdict counts, cost and duration.
"""

from __future__ import annotations

import html
import json
import time
from collections import Counter
from pathlib import Path
from typing import Any

from jinja2 import Environment, PackageLoader, select_autoescape

from .store import Result, Store


def generic_summary(results: list[Result]) -> dict[str, Any]:
    n = len(results)
    counts = Counter(r.verdict for r in results)
    judged = counts["pass"] + counts["fail"]
    return {
        "items": n,
        "pass_rate": f"{counts['pass'] / judged:.1%}" if judged else "n/a",
        "verdicts": dict(sorted(counts.items())),
        "cost_eur": round(sum(r.cost for r in results), 4),
        "duration_s": round(sum(r.duration for r in results), 2),
        "failure_reasons": Counter(
            r.reason.split(":")[0] for r in results if r.verdict != "pass" and r.reason
        ).most_common(8),
    }


def build_sections(store: Store, run_ids: dict[str, str]) -> list[dict[str, Any]]:
    from .runner import get_track  # local import: tracks may be unimplemented

    sections = []
    for track_name, run_id in run_ids.items():
        results = store.results(run_id=run_id)
        summary = generic_summary(results)
        try:
            track = get_track(track_name)
            extra = getattr(track, "summarize", None)
            if extra:
                summary["track_metrics"] = extra(results)
        except (KeyError, ImportError):
            pass
        sections.append({
            "track": track_name,
            "run_id": run_id,
            "summary": summary,
            "rows": [{
                "item_id": r.item_id, "verdict": r.verdict, "reason": r.reason,
                "cost": f"{r.cost:.4f}", "duration": f"{r.duration:.2f}",
                "metrics": html.escape(json.dumps(
                    {k: v for k, v in r.metrics.items() if k != "traceback"},
                    ensure_ascii=False, default=str)),
            } for r in results],
        })
    return sections


def render(store: Store, run_ids: dict[str, str], out: str | Path,
           title: str = "AgentTrust report") -> Path:
    env = Environment(loader=PackageLoader("agenttrust.core", "templates"),
                      autoescape=select_autoescape(["html", "j2"]))
    sections = build_sections(store, run_ids)
    page = env.get_template("report.html.j2").render(
        title=title,
        generated=time.strftime("%Y-%m-%d %H:%M"),
        sections=sections,
        total_cost=round(sum(s["summary"]["cost_eur"] for s in sections), 4),
        total_items=sum(s["summary"]["items"] for s in sections),
    )
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(page, encoding="utf-8")
    return out
