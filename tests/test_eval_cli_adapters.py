import asyncio
import json
from pathlib import Path

import pytest

from tetkik import evaluate
from tetkik.agent.playbook import PlaybookPlanner
from tetkik.cli import main
from tetkik.config import Settings
from tetkik.data.amlworld import convert
from tetkik.store import DataStore


def test_eval_summary(store, labels, settings, tmp_path):
    ids = sorted(store.alerts)[:16]
    summary = evaluate.run(store, settings, labels, PlaybookPlanner, tmp_path, ids)
    o = summary["overall"]
    assert o["n"] == 16 and 0 <= o["accuracy"] <= 1 and o["valid_reports"] == 1.0
    assert set(summary["by_difficulty"]) <= {"numeric", "context"}
    md = evaluate.comparison_markdown({"playbook": summary})
    assert "| Suspicious recall |" in md and "### Context scenarios" in md
    assert len((tmp_path / "results.jsonl").read_text().splitlines()) == 16


def test_cli_end_to_end(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    main(["generate", "--out", "data/synth", "--n", "24", "--seed", "5"])
    main(["eval", "--data", "data/synth", "--planner", "playbook", "--limit", "6"])
    out = capsys.readouterr().out
    assert "playbook" in out and "Suspicious recall" in out
    run = next((tmp_path / "runs").glob("eval-*/playbook"))
    aid = sorted(p.name for p in run.iterdir() if p.is_dir())[0]
    main(["review", aid, "--run", str(run), "--decision", "close", "--reason", "Belgeler incelendi",
          "--analyst", "test"])
    with pytest.raises(SystemExit) as e:
        main(["verify", str(run)])
    assert e.value.code == 0
    decisions = (run / "decisions.jsonl").read_text(encoding="utf-8")
    assert json.loads(decisions)["decision"] == "close"


def test_settings_toml(tmp_path):
    p = tmp_path / "s.toml"
    p.write_text('[rules]\ncash_threshold = 5000.0\nhigh_risk_countries = ["XX"]\n')
    s = Settings.load(p)
    assert s.cash_threshold == 5000.0 and s.high_risk_countries == ("XX",)
    p.write_text("[rules]\nnot_a_setting = 1\n")
    with pytest.raises(ValueError):
        Settings.load(p)


def test_amlworld_adapter(tmp_path):
    header = ("Timestamp,From Bank,Account,To Bank,Account,Amount Received,Receiving Currency,"
              "Amount Paid,Payment Currency,Payment Format,Is Laundering")
    rows = []
    for k in range(6):  # structuring-like cash deposits into 0020-B, laundering
        rows.append(f"2022/09/0{k + 1} 10:{k:02d},0010,A{k},0020,B,9500.00,US Dollar,9500.00,US Dollar,Cash,1")
    for k in range(5):  # unrelated euro traffic is skipped
        rows.append(f"2022/09/0{k + 1} 11:00,0030,C,0040,D,500.00,Euro,500.00,Euro,ACH,0")
    for k in range(3):  # quiet benign account
        rows.append(f"2022/09/0{k + 1} 12:00,0050,E,0060,F,120.00,US Dollar,120.00,US Dollar,ACH,0")
    csv = tmp_path / "trans.csv"
    csv.write_text(header + "\n" + "\n".join(rows) + "\n")
    s = Settings.load(Path(__file__).resolve().parents[1] / "config" / "amlworld_usd.toml")
    info = convert(csv, tmp_path / "out", s)
    assert info["rows"] == 9 and info["alerts"] == 1 and info["suspicious_alerts"] == 1
    store = DataStore.load(tmp_path / "out")
    alert = next(iter(store.alerts.values()))
    assert alert.rule == "structuring" and len(alert.trigger_tx_ids) == 6


def test_mcp_server_scoped_to_alert(store, settings):
    pytest.importorskip("mcp")
    from tetkik.mcp_server import build_server

    a = store.alerts[sorted(store.alerts)[0]]
    srv = build_server(store, settings, a.alert_id)

    async def go():
        tools = await srv.list_tools()
        ok = await srv.call_tool("get_alert", {"alert_id": a.alert_id})
        denied = await srv.call_tool("list_transactions", {"account_id": "A9999"})
        return tools, ok, denied

    tools, ok, denied = asyncio.run(go())
    assert len(tools) == 7
    assert a.trigger_tx_ids[0] in ok.content[0].text
    assert "erişim yok" in denied.content[0].text
    assert a.trigger_tx_ids[0] in srv.registry.seen
