"""Command line: python -m tetkik <command> ..."""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from .config import Settings, api_key, load_env_file


def _planner_factory(name: str, s: Settings):
    from .agent.playbook import EscalateAllPlanner, PlaybookPlanner

    if name == "playbook":
        return PlaybookPlanner
    if name == "escalate_all":
        return EscalateAllPlanner
    if name == "llm":
        from .agent.llm import LLMPlanner

        if not s.model:
            raise SystemExit("TETKIK_MODEL tanımlı değil. local.env dosyasına model adını yaz (docs/KURULUM.md).")
        key = api_key()
        if not key and not s.base_url:
            raise SystemExit("API anahtarı yok. local.env içine TETKIK_API_KEY yaz ya da TETKIK_BASE_URL ile "
                             "yerel bir modele (ör. Ollama) bağlan.")
        return lambda: LLMPlanner(s.model, base_url=s.base_url, api_key=key, temperature=s.temperature)
    raise SystemExit(f"bilinmeyen planner: {name}")


def cmd_generate(a, s):
    from .data.generator import write_dataset

    store, labels = write_dataset(a.out, a.n, a.seed, s)
    sus = sum(lb.label == "suspicious" for lb in labels)
    print(f"{a.out}: {len(store.customers)} müşteri, {len(store.tx)} işlem, {len(store.alerts)} alarm "
          f"({sus} şüpheli, {len(labels) - sus} yanlış pozitif)")


def cmd_import_amlworld(a, s):
    from .data.amlworld import convert

    info = convert(a.csv, a.out, s, currency=a.currency, max_rows=a.max_rows, max_alerts=a.max_alerts)
    print(json.dumps(info, indent=2))


def cmd_investigate(a, s):
    from .agent.loop import investigate
    from .store import DataStore

    store = DataStore.load(a.data)
    factory = _planner_factory(a.planner, s)
    out = Path(a.out) / time.strftime("%Y%m%d-%H%M%S")
    r = investigate(store, s, a.alert_id, factory(), out, model_name=s.model if a.planner == "llm" else None)
    print((Path(r.out_dir) / "report.md").read_text(encoding="utf-8"))
    print(f"\n[kayıtlar: {r.out_dir}]")


def cmd_eval(a, s):
    from . import evaluate
    from .store import DataStore

    store = DataStore.load(a.data)
    labels = evaluate.labels_for(a.data)
    ids = sorted(store.alerts)[: a.limit] if a.limit else None
    root = Path(a.out) / time.strftime("eval-%Y%m%d-%H%M%S")
    summaries = {}
    for name in a.planner:
        factory = _planner_factory(name, s)
        workers = a.workers if name == "llm" else 1
        summaries[name] = evaluate.run(store, s, labels, factory, root / name, ids, workers,
                                       model_name=s.model if name == "llm" else None)
        o = summaries[name]["overall"]
        print(f"{name:13s} accuracy {o['accuracy']:.0%}  recall {o['suspicious_recall']:.0%}  "
              f"benign closed {o['benign_closed']:.0%}  missed after gate {o['missed_after_gate']}  "
              f"valid {o['valid_reports']:.0%}")
    prices = {"llm": (a.price_in, a.price_out)} if a.price_in or a.price_out else None
    md = evaluate.comparison_markdown(summaries, prices)
    (root / "comparison.md").write_text(md, encoding="utf-8")
    print(f"\n{md}\n[sonuçlar: {root}]")


def cmd_verify(a, s):
    from .audit import verify

    paths = sorted(Path(a.path).rglob("audit.jsonl")) if Path(a.path).is_dir() else [Path(a.path)]
    bad = 0
    for p in paths:
        ok, seq, msg = verify(p)
        bad += not ok
        if not ok or len(paths) == 1:
            print(f"{'OK ' if ok else 'BOZUK'} {p}: {msg}" + (f" (kayıt {seq})" if seq else ""))
    print(f"{len(paths) - bad}/{len(paths)} denetim kaydı sağlam")
    sys.exit(1 if bad else 0)


def cmd_review(a, s):
    from .audit import AuditLog

    adir = Path(a.run) / a.alert_id
    if not (adir / "audit.jsonl").exists():
        raise SystemExit(f"{adir}/audit.jsonl yok")
    rec = AuditLog(adir / "audit.jsonl").append("human_decision", {
        "alert_id": a.alert_id, "decision": a.decision, "reason": a.reason, "analyst": a.analyst,
    })
    with (Path(a.run) / "decisions.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps({"alert_id": a.alert_id, "decision": a.decision, "reason": a.reason,
                            "analyst": a.analyst, "ts": rec["ts"], "audit_hash": rec["hash"]},
                           ensure_ascii=False) + "\n")
    print(f"{a.alert_id}: karar kaydedildi ({a.decision}), denetim özeti {rec['hash'][:12]}")


def cmd_serve_mcp(a, s):
    from .mcp_server import build_server
    from .store import DataStore

    build_server(DataStore.load(a.data), s, a.alert_id).run()


def main(argv=None):
    p = argparse.ArgumentParser(prog="tetkik", description="AML alarm inceleme ajanı")
    p.add_argument("--config", help="TOML ayar dosyası (config/tetkik.toml)")
    p.add_argument("--env", default="local.env", help="anahtarların okunacağı dosya")
    sub = p.add_subparsers(dest="cmd", required=True)

    g = sub.add_parser("generate", help="sentetik veri üret")
    g.add_argument("--out", default="data/synth")
    g.add_argument("--n", type=int, default=144)
    g.add_argument("--seed", type=int, default=7)
    g.set_defaults(fn=cmd_generate)

    w = sub.add_parser("import-amlworld", help="IBM AMLworld CSV dosyasını Tetkik verisine çevir")
    w.add_argument("csv")
    w.add_argument("--out", default="data/amlworld")
    w.add_argument("--currency", default="US Dollar")
    w.add_argument("--max-rows", type=int)
    w.add_argument("--max-alerts", type=int, default=300)
    w.set_defaults(fn=cmd_import_amlworld)

    i = sub.add_parser("investigate", help="tek bir alarmı incele")
    i.add_argument("alert_id")
    i.add_argument("--data", default="data/synth")
    i.add_argument("--planner", default="playbook", choices=["playbook", "escalate_all", "llm"])
    i.add_argument("--out", default="runs")
    i.set_defaults(fn=cmd_investigate)

    e = sub.add_parser("eval", help="etiketli alarmlar üzerinde değerlendir")
    e.add_argument("--data", default="data/synth")
    e.add_argument("--planner", action="append", choices=["playbook", "escalate_all", "llm"])
    e.add_argument("--limit", type=int)
    e.add_argument("--workers", type=int, default=4)
    e.add_argument("--out", default="runs")
    e.add_argument("--price-in", type=float, default=0.0, help="USD / 1M girdi token")
    e.add_argument("--price-out", type=float, default=0.0, help="USD / 1M çıktı token")
    e.set_defaults(fn=cmd_eval)

    v = sub.add_parser("verify", help="denetim kaydı zincirini doğrula")
    v.add_argument("path")
    v.set_defaults(fn=cmd_verify)

    r = sub.add_parser("review", help="analist kararını denetim kaydına yaz")
    r.add_argument("alert_id")
    r.add_argument("--run", required=True, help="investigate/eval çıktı klasörü")
    r.add_argument("--decision", required=True, choices=["close", "escalate", "need_more_info"])
    r.add_argument("--reason", required=True)
    r.add_argument("--analyst", required=True)
    r.set_defaults(fn=cmd_review)

    m = sub.add_parser("serve-mcp", help="araçları bir alarm için MCP sunucusu olarak aç (stdio)")
    m.add_argument("alert_id")
    m.add_argument("--data", default="data/synth")
    m.set_defaults(fn=cmd_serve_mcp)

    a = p.parse_args(argv)
    load_env_file(a.env)
    s = Settings.load(a.config)
    if a.cmd == "eval" and not a.planner:
        a.planner = ["escalate_all", "playbook"]
    a.fn(a, s)


if __name__ == "__main__":
    main()
