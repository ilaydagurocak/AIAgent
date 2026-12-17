from collections import Counter
from datetime import date

from tetkik.data.generator import generate
from tetkik.rules import RULES, run_all
from tetkik.screening import normalize, screen, similarity


def test_generation_is_deterministic(settings):
    a, la = generate(24, seed=3, s=settings)
    b, lb = generate(24, seed=3, s=settings)
    assert [t.model_dump() for t in a.tx.values()] == [t.model_dump() for t in b.tx.values()]
    assert la == lb


def test_every_alert_matches_its_rule(store, labels, settings):
    for a in store.alerts.values():
        f = RULES[a.rule](store, a.account_id, a.window_start, a.window_end, settings)
        assert f is not None, a.alert_id
        assert f.tx_ids == a.trigger_tx_ids


def test_label_balance(labels):
    c = Counter(lb.label for lb in labels.values())
    assert c["suspicious"] == c["benign"] == 24
    d = Counter(lb.difficulty for lb in labels.values())
    assert d == {"numeric": 28, "context": 20}


def test_alerts_do_not_leak_labels(store):
    for a in store.alerts.values():
        text = (a.summary + " " + a.rule).lower()
        assert "suspicious" not in text and "benign" not in text


def test_random_people_never_resemble_watchlist(store, labels):
    watch_scenarios = {"sanctions_true_match", "name_false_positive", "sanctions_exact_name_other_country"}
    for a in store.alerts.values():
        if labels[a.alert_id].scenario in watch_scenarios:
            continue
        hits = [screen(t.counterparty, store.watchlist, 0.85)
                for t in store.transactions(a.account_id) if t.counterparty_type == "person"]
        assert not any(hits), a.alert_id


def test_turkish_folding_and_similarity():
    assert normalize("Şükrü Öztürk A.Ş.") == "SUKRU OZTURK"
    assert normalize("İLAYDA ığdır") == "ILAYDA IGDIR"
    assert similarity("Selim Karadağ", "SELIM KARADAGLI") > 0.9
    assert similarity("Karadağ Selim", "Selim Karadağ") == 1.0
    assert similarity("Ahmet Yılmaz", "Varden Kolosov") < 0.5


def test_rules_return_none_on_quiet_window(store, settings):
    a = next(iter(store.alerts.values()))
    assert run_all(store, a.account_id, date(2020, 1, 1), date(2020, 1, 31), settings) == []
