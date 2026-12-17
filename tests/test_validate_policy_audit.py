import json

import pytest

from tetkik.audit import AuditLog, verify
from tetkik.models import Report
from tetkik.policy import gate
from tetkik.rules import fmt_tl
from tetkik.tools import ToolRegistry
from tetkik.validate import amounts_in, parse_number, validate_report


@pytest.mark.parametrize("raw,value", [
    ("95.000,00", 95000.0), ("1.250.000", 1250000.0), ("1,250,000.50", 1250000.5),
    ("95000", 95000.0), ("1,2", 1.2), ("12.5", 12.5), ("950,000", 950000.0),
])
def test_parse_number(raw, value):
    assert parse_number(raw) == pytest.approx(value)


def test_amounts_in_text():
    got = amounts_in("Toplam 1.250.000,00 TL giriş; yaklaşık 1,2 milyon TL çıkış ve 500 bin TL")
    assert [round(v) for v, _ in got] == [1250000, 1200000, 500000]


def _registry_with_trigger(store, settings):
    a = next(iter(store.alerts.values()))
    reg = ToolRegistry(store, settings, a.alert_id)
    reg.call("get_alert", {"alert_id": a.alert_id})
    return a, reg


def _report(a, **kw):
    base = {"alert_id": a.alert_id, "recommendation": "escalate", "typology": a.rule, "confidence": "medium",
            "findings": [], "mitigating": [], "narrative": "Özet."}
    base.update(kw)
    return Report.model_validate(base)


def test_valid_report_passes(store, settings):
    a, reg = _registry_with_trigger(store, settings)
    ins = [i for i in a.trigger_tx_ids if store.tx[i].direction == "in"] or a.trigger_tx_ids
    total = sum(store.tx[i].amount for i in ins)
    rep = _report(a, findings=[{"text": f"Toplam {fmt_tl(total)} işlem.", "evidence": ins}],
                  narrative=f"Toplam {fmt_tl(total)} [{ins[0]}].")
    assert validate_report(rep, reg) == []


def test_fabricated_and_unseen_evidence(store, settings):
    a, reg = _registry_with_trigger(store, settings)
    unseen = next(t.tx_id for t in store.transactions(a.account_id) if t.tx_id not in reg.seen)
    rep = _report(a, findings=[{"text": "Uydurma kanıt.", "evidence": ["T999999"]},
                               {"text": "Görülmemiş kanıt.", "evidence": [unseen]}],
                  narrative="Bkz. [T888888].")
    codes = sorted(i.code for i in validate_report(rep, reg))
    assert codes == ["unknown_evidence", "unknown_evidence", "unseen_evidence"]


def test_wrong_amount_is_flagged(store, settings):
    a, reg = _registry_with_trigger(store, settings)
    tid = a.trigger_tx_ids[0]
    wrong = store.tx[tid].amount * 3 + 17
    rep = _report(a, findings=[{"text": f"İşlem tutarı {fmt_tl(wrong)}.", "evidence": [tid]}],
                  narrative=f"Toplam {fmt_tl(wrong * 2)}.")
    issues = validate_report(rep, reg)
    assert [i.code for i in issues] == ["unsupported_amount", "unsupported_amount"]
    assert {i.where for i in issues} == {"findings[0]", "narrative"}


def test_close_needs_mitigating_and_escalate_needs_findings(store, settings):
    a, reg = _registry_with_trigger(store, settings)
    assert [i.code for i in validate_report(_report(a, recommendation="close"), reg)] == ["missing_mitigating"]
    assert [i.code for i in validate_report(_report(a), reg)] == ["missing_findings"]


def test_policy_gate():
    rep = Report(alert_id="AL0001", recommendation="close", typology="none", confidence="high",
                 mitigating=[{"text": "x", "evidence": ["T000001"]}], narrative="x")
    assert gate(rep, [], []).route == "close_suggested"
    sanctions = [{"flag": "sanctions_match", "entry_id": "L001", "score": 1.0, "country_match": False}]
    r = gate(rep, [], sanctions)
    assert r.route == "human_priority" and "L001" in r.reasons[0]
    assert gate(rep.model_copy(update={"recommendation": "need_more_info"}), [], []).route == "human_priority"
    assert gate(rep.model_copy(update={"recommendation": "escalate"}), [], sanctions).route == "escalate_suggested"
    assert gate(None, [], []).route == "human_priority"


def test_audit_chain_detects_tampering(tmp_path):
    p = tmp_path / "audit.jsonl"
    log = AuditLog(p)
    for k in range(5):
        log.append("event", {"k": k})
    assert verify(p)[0]
    # reopening continues the same chain
    AuditLog(p).append("event", {"k": 5})
    assert verify(p) == (True, None, "6 kayıt, zincir sağlam")

    lines = p.read_text().splitlines()
    rec = json.loads(lines[2])
    rec["payload"]["k"] = 99
    p.write_text("\n".join(lines[:2] + [json.dumps(rec)] + lines[3:]) + "\n")
    ok, seq, _ = verify(p)
    assert not ok and seq == 3

    p.write_text("\n".join(lines[:2] + lines[3:]) + "\n")  # delete a record
    ok, seq, _ = verify(p)
    assert not ok and seq == 4
