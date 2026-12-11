"""agenttrust run | scan | report"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .guards import Limits
from .llm import AnthropicProvider, FakeProvider, LLMClient, OllamaProvider, load_prices
from .report import render
from .runner import TRACK_MODULES, get_track, run_track
from .store import Store
from .tasks import TaskSchemaError, load_items

DEFAULT_ITEMS = {"verify": "benchmark/tasks", "audit": "benchmark/skills", "fake": "benchmark/demo"}
ALL_ORDER = ("verify", "audit")


def _llm_factory(args):
    if args.provider == "none":
        return None
    prices = load_prices(args.prices) if Path(args.prices).exists() else {}

    def make() -> LLMClient:
        provider = {"fake": FakeProvider, "anthropic": AnthropicProvider,
                    "ollama": OllamaProvider}[args.provider]()
        return LLMClient(provider, args.model, prices)

    return make


def _parse_opts(pairs: list[str] | None) -> dict[str, str]:
    opts = {}
    for p in pairs or []:
        key, sep, val = p.partition("=")
        if not sep or not key:
            raise SystemExit(f"error: --opt expects KEY=VALUE, got '{p}'")
        opts[key] = val
    return opts


def _print_result(r) -> None:
    turns = r.metrics.get("turns", 0)
    print(f"  {r.item_id:<28} {r.verdict:<10} {r.duration:6.1f}s  turns={turns:<3} {r.reason[:60]}")


def _run_one(name: str, items_path: str, args, store: Store, missing_ok: bool = False) -> int:
    try:
        track = get_track(name)
    except (KeyError, ImportError) as e:
        print(f"[skip] track '{name}': {e}")
        return 0
    if missing_ok and not Path(items_path).exists():
        print(f"[skip] track '{name}': {items_path} does not exist")
        return 0
    try:
        items = load_items(items_path, track=name, required=getattr(track, "required_fields", None))
    except (TaskSchemaError, FileNotFoundError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    if args.limit:
        items = items[: args.limit]
    if not items:
        print(f"[skip] track '{name}': no items under {items_path}")
        return 0
    limits = Limits(timeout_s=args.timeout, max_turns=args.max_turns, max_cost_eur=args.item_budget)
    s = run_track(track, items, store, limits=limits, concurrency=args.concurrency,
                  run_budget_eur=args.budget, llm_factory=_llm_factory(args),
                  options=_parse_opts(args.opt), on_result=_print_result)
    print(f"[done] {s.track} run={s.run_id} items={s.n_items} {s.counts} "
          f"cost={s.cost_eur:.4f} EUR time={s.duration_s:.1f}s")
    if s.budget_exhausted:
        print(f"[stop] run budget of {args.budget} EUR reached; remaining items skipped. "
              "Confirm before re-running with a higher --budget.")
        return 2
    return 0


def cmd_run(args) -> int:
    store = Store(args.db)
    if args.all:
        targets = [(t, DEFAULT_ITEMS[t]) for t in ALL_ORDER]
    else:
        if not args.track:
            print("error: give --track NAME or --all", file=sys.stderr)
            return 1
        targets = [(args.track, args.items or DEFAULT_ITEMS.get(args.track, ""))]
    rc = 0
    for name, path in targets:
        rc = max(rc, _run_one(name, path, args, store, missing_ok=args.all))
        if rc == 2:
            break
    return rc


def cmd_scan(args) -> int:
    args.track, args.items, args.all = "audit", args.path, False
    return cmd_run(args)


def cmd_report(args) -> int:
    store = Store(args.db)
    if args.run_id:
        runs = {r["run_id"]: r["track"] for r in store.runs()}
        missing = [rid for rid in args.run_id if rid not in runs]
        if missing:
            print(f"error: unknown run ids {missing}", file=sys.stderr)
            return 1
        run_ids = {runs[rid]: rid for rid in args.run_id}
    else:
        tracks = args.tracks or list(TRACK_MODULES)
        run_ids = {t: rid for t in tracks if (rid := store.latest_run(t))}
        if not args.tracks and set(run_ids) - {"fake"}:
            run_ids.pop("fake", None)  # demo track only shows when nothing real exists
    if not run_ids:
        print("error: no finished runs in the database; run `agenttrust run` first", file=sys.stderr)
        return 1
    out = render(store, run_ids, args.out)
    print(f"[report] {out} ({', '.join(f'{k}={v}' for k, v in run_ids.items())})")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="agenttrust")
    p.add_argument("--db", default="results/agenttrust.db")
    sub = p.add_subparsers(dest="cmd", required=True)

    def run_opts(sp):
        sp.add_argument("--concurrency", type=int, default=4)
        sp.add_argument("--budget", type=float, default=15.0, help="run-wide cap in EUR")
        sp.add_argument("--item-budget", type=float, default=1.0, help="per-item cap in EUR")
        sp.add_argument("--timeout", type=float, default=300.0, help="per-item seconds")
        sp.add_argument("--max-turns", type=int, default=50)
        sp.add_argument("--limit", type=int, default=0, help="only the first N items")
        sp.add_argument("--provider", choices=["fake", "anthropic", "ollama", "none"], default="fake")
        sp.add_argument("--model", default="fake-model")
        sp.add_argument("--prices", default="config/prices.yaml")
        sp.add_argument("--opt", action="append", metavar="KEY=VAL",
                        help="track option, repeatable (e.g. --opt agent=oracle)")

    r = sub.add_parser("run", help="run a track over its items")
    r.add_argument("--track", choices=sorted(TRACK_MODULES))
    r.add_argument("--items", help="YAML file or directory")
    r.add_argument("--all", action="store_true", help="run verify and audit with default items")
    run_opts(r)
    r.set_defaults(func=cmd_run)

    s = sub.add_parser("scan", help="audit a Skill directory or sample set")
    s.add_argument("path")
    run_opts(s)
    s.set_defaults(func=cmd_scan)

    rep = sub.add_parser("report", help="render HTML from stored results")
    rep.add_argument("--run-id", action="append", help="repeatable; default = latest per track")
    rep.add_argument("--tracks", nargs="*")
    rep.add_argument("--out", default="results/report.html")
    rep.set_defaults(func=cmd_report)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
