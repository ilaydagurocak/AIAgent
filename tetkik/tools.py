"""The investigation tools an agent can call, with provenance tracking.

Design rules:
* Least privilege: a run can only read the alert's own customer and accounts.
* Masking: natural persons are pseudonymized before results leave this module.
* Provenance: every evidence ID returned to the agent is recorded in `seen`.
  The report validator rejects any citation the agent never actually saw.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
from typing import Literal

from pydantic import BaseModel, Field, ValidationError

from .config import Settings
from .models import Report, Transaction
from .privacy import Pseudonymizer
from .rules import RULES
from .screening import screen
from .store import DataStore


class ToolError(Exception):
    pass


# ------------------------------------------------------------------ args
class GetAlert(BaseModel):
    alert_id: str


class GetCustomerProfile(BaseModel):
    customer_id: str


class ListTransactions(BaseModel):
    account_id: str
    start: date | None = Field(None, description="Inclusive. Defaults to the alert window start.")
    end: date | None = Field(None, description="Inclusive. Defaults to the alert window end.")
    direction: Literal["in", "out"] | None = None
    channel: str | None = Field(None, description="cash, eft, havale, swift, card, atm, internal")
    min_amount: float | None = None
    tx_ids: list[str] | None = Field(None, description="Fetch these transactions only.")
    limit: int = Field(40, ge=1, le=200)


class MonthlyProfile(BaseModel):
    account_id: str
    months: int = Field(6, ge=1, le=24, description="How many months back from the alert window end.")


class CounterpartySummary(BaseModel):
    account_id: str
    direction: Literal["in", "out"]
    start: date | None = None
    end: date | None = None


class ScreenCounterparties(BaseModel):
    account_id: str
    start: date | None = None
    end: date | None = None


class RunRule(BaseModel):
    rule: Literal["structuring", "pass_through", "fan_in", "profile_mismatch", "high_risk_geo",
                  "watchlist_hit", "dormant"]
    account_id: str
    start: date | None = None
    end: date | None = None


TOOLS: dict[str, tuple[type[BaseModel], str]] = {
    "get_alert": (GetAlert, "Alarm kaydını, tetikleyen kuralı ve tetikleyen işlem ID'lerini getirir."),
    "get_customer_profile": (GetCustomerProfile,
                             "Müşterinin KYC profilini getirir: meslek/sektör, beyan edilen aylık gelir "
                             "veya ciro, risk seviyesi, müşteri olma tarihi, hesapları."),
    "list_transactions": (ListTransactions,
                          "Hesap hareketlerini filtreleyerek listeler. Kişi adları maskelenmiştir."),
    "monthly_profile": (MonthlyProfile,
                        "Hesabın aylık özetini verir (giriş/çıkış, nakit, eşik altı nakit, farklı karşı "
                        "taraf sayısı, yüksek riskli ülke işlemleri). Geçmişle kıyas için kullan."),
    "counterparty_summary": (CounterpartySummary,
                             "Karşı taraf bazında özet: adet, toplam, ilk/son tarih, alarm döneminden önce "
                             "de görülüp görülmediği, kaç ayda aktif olduğu, müşterinin kendisi olup olmadığı."),
    "screen_counterparties": (ScreenCounterparties,
                              "Karşı tarafları yaptırım/PEP listesine karşı tarar (yerelde, deterministik). "
                              "Liste kaydı ID'si, skor ve ülke eşleşmesi döner."),
    "run_rule": (RunRule, "Bir izleme kuralını belirtilen tarih aralığında çalıştırır."),
}


def _openai_tool(name: str, model: type[BaseModel], description: str) -> dict:
    schema = model.model_json_schema()
    schema.pop("title", None)
    return {"type": "function", "function": {"name": name, "description": description, "parameters": schema}}


def tool_specs(include_submit: bool = True) -> list[dict]:
    specs = [_openai_tool(n, m, d) for n, (m, d) in TOOLS.items()]
    if include_submit:
        specs.append(_openai_tool(
            "submit_report", Report,
            "İncelemeyi bitirir ve rapor taslağını gönderir. Her iddia araçlardan dönen kanıt ID'lerine "
            "dayanmalı. Bu çağrı en sonda ve bir kez yapılır.",
        ))
    return specs


# ------------------------------------------------------------------ registry
class ToolRegistry:
    def __init__(self, store: DataStore, s: Settings, alert_id: str, masker: Pseudonymizer | None = None):
        if alert_id not in store.alerts:
            raise KeyError(alert_id)
        self.store, self.s = store, s
        self.alert = store.alerts[alert_id]
        self.customer = store.customers[self.alert.customer_id]
        self.allowed_accounts = set(store.accounts_of(self.customer.customer_id))
        self.masker = masker or Pseudonymizer(self.customer.name, self.customer.kind == "individual")
        self.seen: set[str] = set()
        self.values: dict[str, dict[str, float]] = {}  # evidence id -> numbers it carries
        self.calls: list[dict] = []

    # -- helpers
    def _acct(self, account_id: str) -> str:
        if account_id not in self.allowed_accounts:
            raise ToolError(f"erişim yok: {account_id} bu alarmın müşterisine ait değil")
        return account_id

    def _window(self, start, end) -> tuple[date, date]:
        return start or self.alert.window_start, end or self.alert.window_end

    def _see(self, ids, values: dict[str, dict[str, float]] | None = None):
        self.seen.update(ids)
        if values:
            self.values.update(values)

    def _row(self, t: Transaction) -> dict:
        self._see([t.tx_id], {t.tx_id: {"amount": t.amount}})
        return {
            "tx_id": t.tx_id, "ts": t.ts.isoformat(timespec="minutes"), "direction": t.direction,
            "amount": t.amount, "channel": t.channel,
            "counterparty": self.masker.name(t.counterparty, t.counterparty_type),
            "counterparty_type": t.counterparty_type, "counterparty_country": t.counterparty_country,
            "description": self.masker.text(t.description), "branch": t.branch,
        }

    # -- dispatcher
    def call(self, name: str, args: dict) -> dict:
        if name not in TOOLS:
            raise ToolError(f"bilinmeyen araç: {name}")
        model, _ = TOOLS[name]
        try:
            parsed = model.model_validate(args or {})
        except ValidationError as e:
            raise ToolError(f"geçersiz argüman: {e.errors(include_url=False)}") from None
        result = getattr(self, name)(parsed)
        self.calls.append({"tool": name, "args": parsed.model_dump(mode="json")})
        return result

    # -- tools
    def get_alert(self, a: GetAlert) -> dict:
        if a.alert_id != self.alert.alert_id:
            raise ToolError("bu çalışma yalnızca kendi alarmını okuyabilir")
        al = self.alert
        self._see([al.alert_id, al.account_id, al.customer_id])
        self._see(al.trigger_tx_ids, {i: {"amount": self.store.tx[i].amount} for i in al.trigger_tx_ids})
        return {
            "alert_id": al.alert_id, "rule": al.rule, "customer_id": al.customer_id,
            "account_id": al.account_id, "created": al.created.isoformat(timespec="minutes"),
            "window_start": al.window_start.isoformat(), "window_end": al.window_end.isoformat(),
            "score": al.score, "summary": self.masker.text(al.summary), "trigger_tx_ids": al.trigger_tx_ids,
        }

    def get_customer_profile(self, a: GetCustomerProfile) -> dict:
        if a.customer_id != self.customer.customer_id:
            raise ToolError("bu çalışma yalnızca alarmdaki müşteriyi okuyabilir")
        c = self.customer
        self._see([c.customer_id], {c.customer_id: {"declared_monthly_income": c.declared_monthly_income or 0}})
        accts = []
        for aid in sorted(self.allowed_accounts):
            first, last = self.store.first_last(aid)
            self._see([aid])
            accts.append({"account_id": aid, "opened": self.store.accounts[aid].opened.isoformat(),
                          "first_tx": first.date().isoformat() if first else None,
                          "last_tx": last.date().isoformat() if last else None})
        return {
            "customer_id": c.customer_id,
            "name": self.masker.name(c.name, "person" if c.kind == "individual" else "company"),
            "kind": c.kind, "occupation_or_sector": c.occupation,
            "declared_monthly_income_or_turnover": c.declared_monthly_income,
            "risk_rating": c.risk_rating, "country": c.country, "birth_year": c.birth_year,
            "customer_since": c.onboarded.isoformat(), "accounts": accts,
        }

    def list_transactions(self, a: ListTransactions) -> dict:
        acct = self._acct(a.account_id)
        if a.tx_ids:
            txs = [self.store.tx[i] for i in a.tx_ids if i in self.store.tx and self.store.tx[i].account_id == acct]
        else:
            start, end = self._window(a.start, a.end)
            txs = self.store.transactions(acct, start, end)
        txs = [t for t in txs
               if (a.direction is None or t.direction == a.direction)
               and (a.channel is None or t.channel == a.channel)
               and (a.min_amount is None or t.amount >= a.min_amount)]
        limit = min(a.limit, self.s.max_rows_per_call)
        shown = txs if len(txs) <= limit else sorted(txs, key=lambda t: -t.amount)[:limit]
        shown.sort(key=lambda t: t.ts)
        return {
            "rows": [self._row(t) for t in shown],
            "matched": len(txs), "shown": len(shown),
            "note": "" if len(shown) == len(txs) else "Çok satır var; en büyük tutarlılar gösterildi.",
            "total_in": round(sum(t.amount for t in txs if t.direction == "in"), 2),
            "total_out": round(sum(t.amount for t in txs if t.direction == "out"), 2),
        }

    def monthly_profile(self, a: MonthlyProfile) -> dict:
        acct = self._acct(a.account_id)
        end = self.alert.window_end
        y, m = end.year, end.month
        months = []
        for _ in range(a.months):
            months.append((y, m))
            y, m = (y - 1, 12) if m == 1 else (y, m - 1)
        months.reverse()
        start = date(*months[0], 1)
        buckets: dict[tuple[int, int], list[Transaction]] = defaultdict(list)
        for t in self.store.transactions(acct, start, end):
            buckets[(t.ts.year, t.ts.month)].append(t)
        lo = self.s.cash_threshold * self.s.structuring_near_ratio
        out = []
        for ym in months:
            txs = buckets.get(ym, [])
            mid = f"M:{acct}:{ym[0]}-{ym[1]:02d}"
            row = {
                "month_id": mid,
                "inflow": round(sum(t.amount for t in txs if t.direction == "in"), 2),
                "outflow": round(sum(t.amount for t in txs if t.direction == "out"), 2),
                "n_in": sum(t.direction == "in" for t in txs),
                "n_out": sum(t.direction == "out" for t in txs),
                "cash_in": round(sum(t.amount for t in txs if t.direction == "in" and t.channel == "cash"), 2),
                "near_threshold_cash_deposits": sum(
                    t.direction == "in" and t.channel == "cash" and lo <= t.amount < self.s.cash_threshold
                    for t in txs),
                "distinct_in_counterparties": len({t.counterparty for t in txs if t.direction == "in"}),
                "high_risk_country_tx": sum(t.counterparty_country in self.s.high_risk_countries for t in txs),
            }
            self._see([mid], {mid: {k: v for k, v in row.items() if isinstance(v, int | float)}})
            out.append(row)
        return {"account_id": acct, "months": out,
                "alert_window": [self.alert.window_start.isoformat(), end.isoformat()]}

    def counterparty_summary(self, a: CounterpartySummary) -> dict:
        acct = self._acct(a.account_id)
        start, end = self._window(a.start, a.end)
        txs = [t for t in self.store.transactions(acct, start, end) if t.direction == a.direction]
        history = self.store.transactions(acct, end - timedelta(days=183), start - timedelta(days=1))
        hist_names = {t.counterparty for t in history}
        by_cp: dict[str, list[Transaction]] = defaultdict(list)
        for t in txs:
            by_cp[t.counterparty].append(t)
        all_recent = self.store.transactions(acct, end - timedelta(days=183), end)
        rows = []
        for name, group in sorted(by_cp.items(), key=lambda kv: -sum(t.amount for t in kv[1])):
            active_months = {(t.ts.year, t.ts.month) for t in all_recent if t.counterparty == name}
            rows.append({
                "counterparty": self.masker.name(name, group[0].counterparty_type),
                "counterparty_type": group[0].counterparty_type,
                "country": group[0].counterparty_country,
                "count": len(group), "total": round(sum(t.amount for t in group), 2),
                "first": group[0].ts.date().isoformat(), "last": group[-1].ts.date().isoformat(),
                "seen_before_window": name in hist_names,
                "months_active_last_6": len(active_months),
                "same_as_customer": self.masker.is_subject(name),
                "tx_ids": [self._row(t)["tx_id"] for t in group[:10]],
            })
        rows = rows[:40]
        return {"direction": a.direction, "window": [start.isoformat(), end.isoformat()],
                "distinct": len(by_cp), "rows": rows,
                "share_seen_before_window": round(
                    sum(r["seen_before_window"] for r in rows) / len(rows), 2) if rows else 0.0}

    def screen_counterparties(self, a: ScreenCounterparties) -> dict:
        acct = self._acct(a.account_id)
        start, end = self._window(a.start, a.end)
        txs = self.store.transactions(acct, start, end)
        results = []
        for name in sorted({t.counterparty for t in txs if t.counterparty_type != "institution"}):
            group = [t for t in txs if t.counterparty == name]
            hits = screen(name, self.store.watchlist, self.s.watchlist_threshold,
                          country=group[0].counterparty_country)
            for h in hits:
                entry = self.store.watchlist_by_id[h["entry_id"]]
                self._see([h["entry_id"]])
                results.append({
                    "counterparty": self.masker.name(name, group[0].counterparty_type),
                    "counterparty_country": group[0].counterparty_country,
                    "entry_id": h["entry_id"], "list_type": h["list_type"], "score": h["score"],
                    "entry_country": h["entry_country"], "country_match": h["country_match"],
                    "entry_birth_year": entry.birth_year, "entry_note": entry.note,
                    "tx_ids": [self._row(t)["tx_id"] for t in group[:10]],
                })
        return {"window": [start.isoformat(), end.isoformat()], "hits": results,
                "screened_counterparties": len({t.counterparty for t in txs})}

    def run_rule(self, a: RunRule) -> dict:
        acct = self._acct(a.account_id)
        start, end = self._window(a.start, a.end)
        f = RULES[a.rule](self.store, acct, start, end, self.s)
        if f is None:
            return {"rule": a.rule, "fired": False}
        for i in f.tx_ids:
            self._row(self.store.tx[i])
        return {"rule": a.rule, "fired": True, "score": f.score, "summary": self.masker.text(f.summary),
                "window": [f.window_start.isoformat(), f.window_end.isoformat()],
                "metrics": f.metrics, "tx_ids": f.tx_ids}

    # -- deterministic facts for the policy gate (not exposed to the agent)
    def hard_flags(self) -> list[dict]:
        flags = []
        acct = self.alert.account_id
        txs = self.store.transactions(acct, self.alert.window_start, self.alert.window_end)
        for name in {t.counterparty for t in txs if t.counterparty_type != "institution"}:
            country = next(t.counterparty_country for t in txs if t.counterparty == name)
            for h in screen(name, self.store.watchlist, self.s.sanctions_block_score, country=country):
                exact = h["score"] >= self.s.sanctions_exact_score
                if h["list_type"] == "sanctions" and (h["country_match"] or exact):
                    flags.append({"flag": "sanctions_match", "entry_id": h["entry_id"], "score": h["score"],
                                  "country_match": h["country_match"]})
        geo = RULES["high_risk_geo"](self.store, acct, self.alert.window_start, self.alert.window_end, self.s)
        if geo:
            flags.append({"flag": "high_risk_geo", "count": geo.metrics["count"], "total": geo.metrics["total"]})
        return flags
