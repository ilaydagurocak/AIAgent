"""Evaluation on labelled alerts.

Metrics
  suspicious_recall   share of suspicious alerts NOT recommended for closing (higher is better)
  benign_closed       share of benign alerts correctly recommended for closing (workload saved)
  accuracy            escalate/need_more_info on suspicious + close on benign
  missed_after_gate   suspicious alerts that land in the fast-close queue (the dangerous error)
  valid_reports       reports with no validation issue after repairs
  human_priority      share routed to the priority queue
"""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .agent.loop import InvestigationResult, investigate
from .config import Settings
from .store import DataStore, load_labels


def run(store: DataStore, s: Settings, labels: dict, planner_factory: Callable, out_dir: Path,
        alert_ids: list[str] | None = None, workers: int = 1, model_name: str | None = None) -> dict:
    ids = alert_ids or sorted(store.alerts)
    out_dir.mkdir(parents=True, exist_ok=True)

    def one(aid: str) -> InvestigationResult:
        return investigate(store, s, aid, planner_factory(), out_dir, model_name=model_name)

    if workers > 1:
        with ThreadPoolExecutor(workers) as ex:
            results = list(ex.map(one, ids))
    else:
        results = [one(a) for a in ids]
    rows = []
    for r in results:
        lab = labels[r.alert_id]
        rows.append({**r.as_dict(), "label": lab.label, "scenario": lab.scenario, "difficulty": lab.difficulty})
    with (out_dir / "results.jsonl").open("w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")
    summary = summarize(rows)
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    return summary


def _metrics(rows: list[dict]) -> dict:
    sus = [r for r in rows if r["label"] == "suspicious"]
    ben = [r for r in rows if r["label"] == "benign"]

    def rec(r):
        return (r.get("report") or {}).get("recommendation")

    caught = sum(rec(r) != "close" for r in sus)
    closed = sum(rec(r) == "close" for r in ben)
    n = len(rows) or 1
    return {
        "n": len(rows), "suspicious": len(sus), "benign": len(ben),
        "accuracy": round((caught + closed) / n, 3),
        "suspicious_recall": round(caught / len(sus), 3) if sus else None,
        "benign_closed": round(closed / len(ben), 3) if ben else None,
        "missed_after_gate": sum(rec(r) == "close" and r["route"]["route"] == "close_suggested" for r in sus),
        "gate_caught_wrong_closes": sum(rec(r) == "close" and r["route"]["route"] == "human_priority" for r in sus),
        "valid_reports": round(sum(bool(r.get("report")) and not r["issues"] for r in rows) / n, 3),
        "no_report": sum(not r.get("report") for r in rows),
        "human_priority": round(sum(r["route"]["route"] == "human_priority" for r in rows) / n, 3),
        "avg_tool_calls": round(sum(r["tool_calls"] for r in rows) / n, 1),
        "avg_seconds": round(sum(r["seconds"] for r in rows) / n, 2),
        "prompt_tokens": sum(r["usage"]["prompt_tokens"] for r in rows),
        "completion_tokens": sum(r["usage"]["completion_tokens"] for r in rows),
    }


def summarize(rows: list[dict]) -> dict:
    by_diff = defaultdict(list)
    by_scen = defaultdict(list)
    for r in rows:
        by_diff[r["difficulty"]].append(r)
        by_scen[(r["label"], r["scenario"])].append(r)
    issues = Counter(i["code"] for r in rows for i in r["issues"])
    return {
        "planner": rows[0]["planner"] if rows else None,
        "overall": _metrics(rows),
        "by_difficulty": {k: _metrics(v) for k, v in sorted(by_diff.items())},
        "by_scenario": {f"{lab}:{sc}": dict(Counter((x.get("report") or {}).get("recommendation", "none")
                                                     for x in v))
                        for (lab, sc), v in sorted(by_scen.items())},
        "issue_codes": dict(issues),
    }


def load_summary(out_dir: Path) -> dict:
    return json.loads((out_dir / "summary.json").read_text(encoding="utf-8"))


def comparison_markdown(summaries: dict[str, dict], prices: dict[str, tuple[float, float]] | None = None) -> str:
    """One table per slice, planners as columns."""
    names = list(summaries)
    lines = ["| metric | " + " | ".join(names) + " |", "|---|" + "---:|" * len(names)]
    keys = [("accuracy", "Accuracy"), ("suspicious_recall", "Suspicious recall"),
            ("benign_closed", "Benign alerts closed"), ("missed_after_gate", "Suspicious in fast-close queue"),
            ("gate_caught_wrong_closes", "Wrong closes caught by policy gate"),
            ("valid_reports", "Reports passing validation"), ("human_priority", "Routed to priority queue"),
            ("avg_tool_calls", "Avg tool calls")]

    pct = {"accuracy", "suspicious_recall", "benign_closed", "valid_reports", "human_priority"}

    def fmt(k, v):
        if v is None:
            return "–"
        return f"{v * 100:.0f}%" if k in pct else str(v)

    out = []
    for title, getter in [("All alerts", lambda s: s["overall"]),
                          ("Numeric scenarios", lambda s: s["by_difficulty"].get("numeric", {})),
                          ("Context scenarios", lambda s: s["by_difficulty"].get("context", {}))]:
        out += [f"### {title}", "", *lines]
        for k, label in keys:
            out.append(f"| {label} | " + " | ".join(fmt(k, getter(summaries[n]).get(k)) for n in names) + " |")
        if prices and title == "All alerts":
            row = []
            for n in names:
                o = summaries[n]["overall"]
                pin, pout = prices.get(n, (0.0, 0.0))
                cost = (o["prompt_tokens"] * pin + o["completion_tokens"] * pout) / 1e6
                row.append(f"${cost:.2f}" if cost else "–")
            out.append("| Model cost | " + " | ".join(row) + " |")
        out.append("")
    return "\n".join(out)


def labels_for(data_dir) -> dict:
    labels = load_labels(data_dir)
    if not labels:
        raise SystemExit(f"{data_dir}/labels.jsonl yok; değerlendirme için etiketli veri gerekir")
    return labels
