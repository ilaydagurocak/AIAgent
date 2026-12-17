import json

import pytest

from tetkik.agent.loop import investigate
from tetkik.agent.playbook import PlaybookPlanner
from tetkik.tools import ToolError, ToolRegistry, tool_specs


def test_tool_specs_are_valid_openai_functions():
    specs = tool_specs()
    names = [s["function"]["name"] for s in specs]
    assert names[-1] == "submit_report" and len(set(names)) == len(names) == 8
    for s in specs:
        assert s["type"] == "function" and s["function"]["parameters"]["type"] == "object"


def test_least_privilege(store, settings):
    alerts = sorted(store.alerts.values(), key=lambda a: a.alert_id)
    reg = ToolRegistry(store, settings, alerts[0].alert_id)
    other = alerts[1]
    with pytest.raises(ToolError):
        reg.call("list_transactions", {"account_id": other.account_id})
    with pytest.raises(ToolError):
        reg.call("get_alert", {"alert_id": other.alert_id})
    with pytest.raises(ToolError):
        reg.call("get_customer_profile", {"customer_id": other.customer_id})
    with pytest.raises(ToolError):
        reg.call("list_transactions", {"account_id": alerts[0].account_id, "limit": "lots"})


def test_provenance_records_only_returned_ids(store, settings):
    a = next(iter(store.alerts.values()))
    reg = ToolRegistry(store, settings, a.alert_id)
    assert reg.seen == set()
    out = reg.call("list_transactions", {"account_id": a.account_id, "limit": 5})
    assert {r["tx_id"] for r in out["rows"]} <= reg.seen
    assert len(out["rows"]) <= 5
    hidden = [t.tx_id for t in store.transactions(a.account_id) if t.tx_id not in reg.seen]
    assert hidden  # the account has more transactions than were shown


def test_no_real_person_name_reaches_the_model(store, settings, tmp_path):
    """Run the playbook on every alert and scan all tool results in the audit log."""
    for a in store.alerts.values():
        res = investigate(store, settings, a.alert_id, PlaybookPlanner(), tmp_path)
        seen_text = (tmp_path / a.alert_id / "audit.jsonl").read_text(encoding="utf-8")
        tool_results = [json.loads(line)["payload"]["result"] for line in seen_text.splitlines()
                        if '"type": "tool_result"' in line]
        blob = json.dumps(tool_results, ensure_ascii=False)
        people = {t.counterparty for t in store.transactions(a.account_id) if t.counterparty_type == "person"}
        cust = store.customers[a.customer_id]
        if cust.kind == "individual":
            people.add(cust.name)
        leaked = [p for p in people if p in blob]
        assert not leaked, (a.alert_id, leaked[:3])
        assert res.report is not None


def test_counterparty_summary_marks_own_transfers(store, labels, settings):
    aid = next(a for a, lb in labels.items() if lb.scenario == "returning_resident")
    a = store.alerts[aid]
    reg = ToolRegistry(store, settings, aid)
    out = reg.call("counterparty_summary", {"account_id": a.account_id, "direction": "in"})
    own = [r for r in out["rows"] if r["same_as_customer"]]
    assert own and own[0]["counterparty"] == "MÜŞTERİ" and own[0]["country"] == "DE"
