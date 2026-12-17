"""Deterministic transaction-monitoring rules.

Each rule scans one account between two dates and returns its strongest
Finding, or None. The same rules create the alerts, run inside the agent's
`run_rule` tool and feed the policy gate, so the agent can never overrule
a rule by simply not looking at it.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, timedelta

from .config import Settings
from .models import Finding, Transaction
from .screening import screen
from .store import DataStore

Rule = Callable[[DataStore, str, date, date, Settings], Finding | None]


def _windows(txs: list[Transaction], days: int):
    """Yield (i, j) so txs[i:j] all fall within `days` of txs[i]."""
    j = 0
    for i, t in enumerate(txs):
        limit = t.ts + timedelta(days=days)
        j = max(j, i)
        while j < len(txs) and txs[j].ts < limit:
            j += 1
        yield i, j


def _fmt(x: float) -> str:
    return f"{x:,.2f}".replace(",", "_").replace(".", ",").replace("_", ".") + " TL"


def structuring(store, account_id, start, end, s: Settings):
    lo, hi = s.cash_threshold * s.structuring_near_ratio, s.cash_threshold
    txs = [t for t in store.transactions(account_id, start, end)
           if t.direction == "in" and t.channel == "cash" and lo <= t.amount < hi]
    best = max((txs[i:j] for i, j in _windows(txs, s.structuring_window_days)), key=len, default=[])
    if len(best) < s.structuring_min_count:
        return None
    total = sum(t.amount for t in best)
    return Finding(
        rule="structuring", account_id=account_id,
        window_start=best[0].ts.date(), window_end=best[-1].ts.date(),
        score=min(1.0, len(best) / (2 * s.structuring_min_count) + 0.5),
        tx_ids=[t.tx_id for t in best],
        summary=f"{s.structuring_window_days} gün içinde eşiğin hemen altında {len(best)} nakit "
                f"yatırma, toplam {_fmt(total)}",
        metrics={"count": len(best), "total": round(total, 2), "branches": len({t.branch for t in best})},
    )


def pass_through(store, account_id, start, end, s: Settings):
    txs = [t for t in store.transactions(account_id, start, end) if t.channel != "internal"]
    best = None
    for i, j in _windows(txs, s.pass_through_window_days):
        win = txs[i:j]
        inflow = sum(t.amount for t in win if t.direction == "in")
        outflow = sum(t.amount for t in win if t.direction == "out")
        if inflow >= s.pass_through_min_inflow and outflow >= s.pass_through_out_ratio * inflow:
            if best is None or inflow > best[1]:
                best = (win, inflow, outflow)
    if not best:
        return None
    win, inflow, outflow = best
    return Finding(
        rule="pass_through", account_id=account_id,
        window_start=win[0].ts.date(), window_end=win[-1].ts.date(),
        score=min(1.0, outflow / inflow),
        tx_ids=[t.tx_id for t in win],
        summary=f"{s.pass_through_window_days} gün içinde {_fmt(inflow)} giriş, "
                f"{_fmt(outflow)} çıkış (%{100 * outflow / inflow:.0f})",
        metrics={"inflow": round(inflow, 2), "outflow": round(outflow, 2),
                 "out_ratio": round(outflow / inflow, 3)},
    )


def fan_in(store, account_id, start, end, s: Settings):
    txs = [t for t in store.transactions(account_id, start, end) if t.direction == "in"]
    best: list[Transaction] = []
    for i, j in _windows(txs, s.fan_in_window_days):
        win = txs[i:j]
        if len({t.counterparty for t in win}) > len({t.counterparty for t in best}):
            best = win
    distinct = len({t.counterparty for t in best})
    if distinct < s.fan_in_min_distinct:
        return None
    total = sum(t.amount for t in best)
    return Finding(
        rule="fan_in", account_id=account_id,
        window_start=best[0].ts.date(), window_end=best[-1].ts.date(),
        score=min(1.0, distinct / (2 * s.fan_in_min_distinct) + 0.5),
        tx_ids=[t.tx_id for t in best],
        summary=f"{s.fan_in_window_days} gün içinde {distinct} farklı kişiden {len(best)} giriş, "
                f"toplam {_fmt(total)}",
        metrics={"distinct": distinct, "count": len(best), "total": round(total, 2)},
    )


def profile_mismatch(store, account_id, start, end, s: Settings):
    cust = store.customer_of(account_id)
    if cust.declared_monthly_income is None:
        return None
    limit = max(s.profile_min_inflow, s.profile_multiple * cust.declared_monthly_income)
    txs = [t for t in store.transactions(account_id, start, end) if t.direction == "in"]
    best, best_sum = None, 0.0
    for i, j in _windows(txs, s.profile_window_days):
        total = sum(t.amount for t in txs[i:j])
        if total > best_sum:
            best, best_sum = txs[i:j], total
    if not best or best_sum < limit:
        return None
    ratio = best_sum / cust.declared_monthly_income
    return Finding(
        rule="profile_mismatch", account_id=account_id,
        window_start=best[0].ts.date(), window_end=best[-1].ts.date(),
        score=min(1.0, ratio / (3 * s.profile_multiple) + 0.5),
        tx_ids=[t.tx_id for t in best],
        summary=f"{s.profile_window_days} günlük giriş {_fmt(best_sum)}, beyan edilen aylık "
                f"gelirin {ratio:.1f} katı",
        metrics={"inflow": round(best_sum, 2), "declared": cust.declared_monthly_income,
                 "multiple": round(ratio, 1)},
    )


def high_risk_geo(store, account_id, start, end, s: Settings):
    txs = [t for t in store.transactions(account_id, start, end)
           if t.counterparty_country in s.high_risk_countries and t.amount >= s.high_risk_min_amount]
    if not txs:
        return None
    total = sum(t.amount for t in txs)
    return Finding(
        rule="high_risk_geo", account_id=account_id,
        window_start=txs[0].ts.date(), window_end=txs[-1].ts.date(),
        score=min(1.0, 0.5 + len(txs) / 10),
        tx_ids=[t.tx_id for t in txs],
        summary=f"Yüksek riskli ülkelerle {len(txs)} işlem, toplam {_fmt(total)} "
                f"({', '.join(sorted({t.counterparty_country for t in txs}))})",
        metrics={"count": len(txs), "total": round(total, 2)},
    )


def watchlist_hit(store, account_id, start, end, s: Settings):
    txs = store.transactions(account_id, start, end)
    best = None
    for name in {t.counterparty for t in txs if t.counterparty_type != "institution"}:
        country = next(t.counterparty_country for t in txs if t.counterparty == name)
        hits = screen(name, store.watchlist, s.watchlist_threshold, country=country)
        if hits and (best is None or hits[0]["score"] > best[1]["score"]):
            best = (name, hits[0])
    if not best:
        return None
    name, hit = best
    matched = [t for t in txs if t.counterparty == name]
    return Finding(
        rule="watchlist_hit", account_id=account_id,
        window_start=matched[0].ts.date(), window_end=matched[-1].ts.date(),
        score=hit["score"],
        tx_ids=[t.tx_id for t in matched],
        summary=f"Karşı taraf adı izleme listesi kaydı {hit['entry_id']} ile benzer "
                f"(skor {hit['score']:.2f}, liste: {hit['list_type']})",
        metrics={"entry_id": hit["entry_id"], "score": hit["score"],
                 "country_match": str(hit["country_match"])},
    )


def dormant(store, account_id, start, end, s: Settings):
    txs = store.transactions(account_id, start, end)
    if not txs:
        return None
    first = txs[0]
    before = store.transactions(account_id, None, first.ts - timedelta(seconds=1))
    if not before:
        return None
    gap = (first.ts - before[-1].ts).days
    inflow = sum(t.amount for t in txs if t.direction == "in")
    if gap < s.dormant_min_gap_days or inflow < s.dormant_min_inflow:
        return None
    return Finding(
        rule="dormant", account_id=account_id,
        window_start=first.ts.date(), window_end=txs[-1].ts.date(),
        score=min(1.0, 0.5 + gap / 1000),
        tx_ids=[t.tx_id for t in txs],
        summary=f"{gap} gün hareketsiz kalan hesapta {_fmt(inflow)} giriş",
        metrics={"gap_days": gap, "inflow": round(inflow, 2), "last_before": before[-1].tx_id},
    )


RULES: dict[str, Rule] = {
    "structuring": structuring,
    "pass_through": pass_through,
    "fan_in": fan_in,
    "profile_mismatch": profile_mismatch,
    "high_risk_geo": high_risk_geo,
    "watchlist_hit": watchlist_hit,
    "dormant": dormant,
}


def run_all(store: DataStore, account_id: str, start: date, end: date, s: Settings) -> list[Finding]:
    out = []
    for fn in RULES.values():
        f = fn(store, account_id, start, end, s)
        if f:
            out.append(f)
    return out


def fmt_tl(x: float) -> str:
    return _fmt(x)
