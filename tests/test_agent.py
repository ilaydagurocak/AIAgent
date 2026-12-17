import json

from conftest import FakeClient, alert_of, last_tool_result

from tetkik.agent.llm import LLMPlanner
from tetkik.agent.loop import investigate
from tetkik.agent.playbook import EscalateAllPlanner, PlaybookPlanner
from tetkik.audit import read, verify
from tetkik.rules import fmt_tl


def _good_report(store, aid):
    a = store.alerts[aid]
    ins = [i for i in a.trigger_tx_ids if store.tx[i].direction == "in"]
    total = sum(store.tx[i].amount for i in ins)
    return {"alert_id": aid, "recommendation": "escalate", "typology": a.rule, "confidence": "medium",
            "findings": [{"text": f"Eşik altı nakit yatırmaların toplamı {fmt_tl(total)}.", "evidence": ins},
                         {"text": "Beyan edilen gelirle uyumsuz.", "evidence": [a.customer_id]}],
            "mitigating": [], "narrative": f"Kısa süre içinde eşik altı nakit yatırmalar [{ins[0]}].",
            "open_questions": ["Paranın kaynağı nedir?"]}


def test_llm_loop_repairs_a_bad_report(store, labels, settings, tmp_path):
    aid = alert_of(labels, "structuring_cash")
    a = store.alerts[aid]
    good = _good_report(store, aid)
    bad = dict(good, findings=good["findings"] + [{"text": "Uydurma.", "evidence": ["T999999"]}])

    def fix(messages):
        res = last_tool_result(messages)
        assert res["accepted"] is False and res["issues"][0]["code"] == "unknown_evidence"
        return [("submit_report", good)]

    client = FakeClient([
        [("get_alert", {"alert_id": aid})],
        [("get_customer_profile", {"customer_id": a.customer_id}),
         ("list_transactions", {"account_id": a.account_id, "tx_ids": a.trigger_tx_ids})],
        [("submit_report", bad)],
        fix,
    ])
    res = investigate(store, settings, aid, LLMPlanner("fake", client=client), tmp_path, model_name="fake")
    assert res.error is None and res.repairs == 1 and res.issues == []
    assert res.route["route"] == "escalate_suggested"
    assert res.usage == {"prompt_tokens": 400, "completion_tokens": 80}
    assert verify(tmp_path / aid / "audit.jsonl")[0]
    types = [r["type"] for r in read(tmp_path / aid / "audit.jsonl")]
    assert types.count("report_submitted") == 2 and types[-1] == "run_finished"
    # every tool call got exactly one tool message, in order
    last = client.requests[-1]["messages"]
    asked = [c["id"] for m in last if m["role"] == "assistant" for c in m.get("tool_calls", [])]
    answered = [m["tool_call_id"] for m in last if m["role"] == "tool"]
    assert asked[: len(answered)] == answered
    # the model never saw the customer's real name
    blob = json.dumps([r["messages"] for r in client.requests], ensure_ascii=False)
    assert store.customers[a.customer_id].name not in blob
    assert (tmp_path / aid / "report.md").read_text(encoding="utf-8").startswith(f"# İnceleme taslağı: {aid}")


def test_llm_bad_arguments_and_text_replies_do_not_crash(store, labels, settings):
    aid = alert_of(labels, "payroll_cycle")
    client = FakeClient([
        "Önce düşüneyim.",
        [("list_transactions", "{not json")],
        [("unknown_tool", {})],
        [("get_alert", {"alert_id": aid})],
        lambda m: [("submit_report", {"alert_id": aid})],  # schema error -> repair
        [("submit_report", _good_report(store, aid) | {"findings": [{"text": "Kural tetiklendi.",
                                                                    "evidence": store.alerts[aid].trigger_tx_ids}],
                                                       "narrative": "Özet."})],
    ])
    res = investigate(store, settings, aid, LLMPlanner("fake", client=client))
    assert res.error is None and res.report and res.repairs == 1
    assert res.tool_calls == 3


def test_api_failure_routes_to_human(store, settings):
    aid = sorted(store.alerts)[0]
    res = investigate(store, settings, aid, LLMPlanner("fake", client=FakeClient([RuntimeError("503")])))
    assert res.report is None and "503" in res.error
    assert res.route["route"] == "human_priority"


def test_tool_budget_is_enforced(store, settings):
    aid = sorted(store.alerts)[0]
    a = store.alerts[aid]
    turns = [[("monthly_profile", {"account_id": a.account_id})]] * (settings.max_tool_calls + 5)
    res = investigate(store, settings, aid, LLMPlanner("fake", client=FakeClient(turns)))
    assert res.tool_calls == settings.max_tool_calls and res.report is None
    assert res.route["route"] == "human_priority"


def test_baselines_produce_valid_reports(store, settings):
    for aid in sorted(store.alerts)[:12]:
        for planner in (PlaybookPlanner(), EscalateAllPlanner()):
            res = investigate(store, settings, aid, planner)
            assert res.report and res.issues == [], (aid, planner.name, res.issues)
