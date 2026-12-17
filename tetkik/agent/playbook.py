"""Deterministic baselines that use the same tools, validator and audit trail.

EscalateAllPlanner  what a rules-only system gives an analyst: every alert escalated.
PlaybookPlanner     a hand-written investigation checklist that looks only at
                    numbers (history, counterparties, screening). It cannot read
                    free-text descriptions, which is where an LLM should add value.
"""

from __future__ import annotations

from datetime import date

from ..rules import fmt_tl
from .base import Step, ToolCall

RULE_TR = {
    "structuring": "Eşik altı nakit (yapılandırma)", "pass_through": "Hızlı giriş-çıkış (aracı hesap)",
    "fan_in": "Çok sayıda göndericiden toplama", "profile_mismatch": "Profil uyumsuzluğu",
    "high_risk_geo": "Yüksek riskli ülke", "watchlist_hit": "İzleme listesi isabeti",
    "dormant": "Hareketsiz hesabın canlanması",
}


class _Scripted:
    name = "scripted"

    def begin(self, alert_id: str, tools: list[dict]) -> None:
        self.alert_id = alert_id
        self.obs: dict[str, dict] = {}
        self._n = 0
        self._gen = self._script()

    def next(self) -> Step:
        return next(self._gen)

    def observe(self, call: ToolCall, result: dict) -> None:
        self.obs[call.id] = result

    def observe_text(self, text: str) -> None:  # scripted planners never write free text
        pass

    def _ask(self, name: str, **args):
        self._n += 1
        cid = f"{self.name}-{self._n}"
        yield Step([ToolCall(cid, name, args)])
        return self.obs.get(cid, {})

    def _submit(self, report: dict):
        # A scripted planner cannot repair a rejected report; it resubmits and the
        # runner accepts the report with its issues once the repair budget is spent.
        while True:
            self._n += 1
            cid = f"{self.name}-{self._n}"
            yield Step([ToolCall(cid, "submit_report", report)])
            if self.obs.get(cid, {}).get("accepted", True):
                return


class EscalateAllPlanner(_Scripted):
    name = "escalate_all"

    def _script(self):
        alert = yield from self._ask("get_alert", alert_id=self.alert_id)
        yield from self._submit({
            "alert_id": self.alert_id, "recommendation": "escalate", "typology": alert["rule"],
            "confidence": "medium",
            "findings": [{"text": f"Kural tetiklendi: {alert['summary']}", "evidence": alert["trigger_tx_ids"]}],
            "mitigating": [],
            "narrative": f"{RULE_TR.get(alert['rule'], alert['rule'])} alarmı kural çıktısına göre "
                         f"analiste yönlendirildi [{alert['trigger_tx_ids'][0]}].",
        })


class PlaybookPlanner(_Scripted):
    name = "playbook"

    def _script(self):
        alert = yield from self._ask("get_alert", alert_id=self.alert_id)
        prof = yield from self._ask("get_customer_profile", customer_id=alert["customer_id"])
        acct = alert["account_id"]
        trig = yield from self._ask("list_transactions", account_id=acct, tx_ids=alert["trigger_tx_ids"],
                                    limit=200)
        months = (yield from self._ask("monthly_profile", account_id=acct, months=6))["months"]
        cs_in = yield from self._ask("counterparty_summary", account_id=acct, direction="in")
        cs_out = yield from self._ask("counterparty_summary", account_id=acct, direction="out")
        screen = yield from self._ask("screen_counterparties", account_id=acct)
        rule = alert["rule"]
        ctx = dict(alert=alert, prof=prof, trig=trig, months=months, prior=months[:-1],
                   cs_in=cs_in, cs_out=cs_out, screen=screen)
        rec, findings, mitigating, questions = getattr(self, f"_{rule}")(ctx)
        ids = alert["trigger_tx_ids"][:2]
        verdict = {"close": "kapatılması", "escalate": "ŞİB değerlendirmesine yönlendirilmesi",
                   "need_more_info": "müşteriden belge istenmesi"}[rec]
        narrative = (f"{RULE_TR[rule]} alarmı sabit kontrol listesiyle incelendi "
                     f"[{', '.join(ids)}]. {len(findings)} risk göstergesi ve {len(mitigating)} hafifletici "
                     f"unsur bulundu. Öneri: alarmın {verdict}.")
        yield from self._submit({
            "alert_id": self.alert_id, "recommendation": rec,
            "typology": rule if rec != "close" else "none",
            "confidence": "medium", "findings": findings, "mitigating": mitigating,
            "narrative": narrative, "open_questions": questions,
        })

    # -- helpers
    @staticmethod
    def _trigger_sum(ctx, direction=None) -> float:
        return sum(r["amount"] for r in ctx["trig"]["rows"] if direction in (None, r["direction"]))

    @staticmethod
    def _months_with(ctx, key: str, minimum: float) -> list[str]:
        return [m["month_id"] for m in ctx["prior"] if m[key] >= minimum]

    def _base_finding(self, ctx) -> dict:
        return {"text": f"Kural çıktısı: {ctx['alert']['summary']}", "evidence": ctx["alert"]["trigger_tx_ids"]}

    # -- per-rule checklists
    def _structuring(self, ctx):
        f = [self._base_finding(ctx)]
        recurring = self._months_with(ctx, "near_threshold_cash_deposits", 4)
        corporate = ctx["prof"]["kind"] == "corporate"
        if len(recurring) >= 3 and corporate:
            m = [{"text": f"Önceki {len(recurring)} ayın her birinde de eşik altı nakit yatırmalar var; "
                          "örüntü yeni değil.", "evidence": recurring},
                 {"text": f"Müşteri kurumsal ({ctx['prof']['occupation_or_sector']}); beyan edilen aylık ciro "
                          f"{fmt_tl(ctx['prof']['declared_monthly_income_or_turnover'])}.",
                  "evidence": [ctx["prof"]["customer_id"]]}]
            return "close", f, m, []
        f.append({"text": "Önceki aylarda benzer eşik altı nakit yatırma örüntüsü yok.",
                  "evidence": [x["month_id"] for x in ctx["prior"]]})
        return "escalate", f, [], []

    def _pass_through(self, ctx):
        f = [self._base_finding(ctx)]
        si, so = ctx["cs_in"]["share_seen_before_window"], ctx["cs_out"]["share_seen_before_window"]
        if si >= 0.5 and so >= 0.6:
            known = [r["tx_ids"][0] for r in ctx["cs_out"]["rows"] if r["seen_before_window"]][:10]
            return "close", f, [{"text": f"Çıkış yapılan karşı tarafların %{so * 100:.0f}'i alarm döneminden "
                                         "önce de düzenli olarak görülüyor.", "evidence": known}], []
        new = [r["tx_ids"][0] for r in ctx["cs_in"]["rows"] if not r["seen_before_window"]][:10]
        if new:
            f.append({"text": f"Para gönderen {ctx['cs_in']['distinct']} karşı taraftan çoğu hesapta daha önce "
                              "hiç görülmemiş.", "evidence": new})
        return "escalate", f, [], []

    def _fan_in(self, ctx):
        f = [self._base_finding(ctx)]
        share = ctx["cs_in"]["share_seen_before_window"]
        rows = ctx["cs_in"]["rows"]
        if share >= 0.6:
            known = [r["tx_ids"][0] for r in rows if r["seen_before_window"]][:10]
            return "close", f, [{"text": f"Gönderenlerin %{share * 100:.0f}'i önceki aylarda da düzenli olarak "
                                         "para göndermiş.", "evidence": known}], []
        new = [r["tx_ids"][0] for r in rows if not r["seen_before_window"]][:10]
        f.append({"text": f"Gönderenlerin %{(1 - share) * 100:.0f}'i hesapta ilk kez görülüyor.", "evidence": new})
        return "escalate", f, [], []

    def _profile_mismatch(self, ctx):
        f = [self._base_finding(ctx),
             {"text": f"Beyan edilen aylık gelir {fmt_tl(ctx['prof']['declared_monthly_income_or_turnover'])}.",
              "evidence": [ctx["prof"]["customer_id"]]}]
        rows = ctx["cs_in"]["rows"]
        total = sum(r["total"] for r in rows) or 1.0
        top = rows[0] if rows else None
        if top and top["total"] / total >= 0.85:
            f.append({"text": f"Girişlerin %{100 * top['total'] / total:.0f}'i tek bir karşı taraftan geliyor.",
                      "evidence": top["tx_ids"]})
            return "need_more_info", f, [], ["Tek kaynaktan gelen tutarın dayanağı olan belge istenmeli."]
        f.append({"text": f"Giriş {ctx['cs_in']['distinct']} farklı karşı taraftan geliyor.",
                  "evidence": [r["tx_ids"][0] for r in rows][:10]})
        return "escalate", f, [], []

    def _high_risk_geo(self, ctx):
        f = [self._base_finding(ctx)]
        recurring = self._months_with(ctx, "high_risk_country_tx", 1)
        since = date.fromisoformat(ctx["prof"]["customer_since"])
        years = (date.fromisoformat(ctx["alert"]["window_end"]) - since).days / 365
        if len(recurring) >= 3 and years >= 2:
            return "close", f, [
                {"text": f"Müşteri {years:.0f} yıldır bankanın müşterisi.", "evidence": [ctx["prof"]["customer_id"]]},
                {"text": f"Aynı ülkelerle işlemler önceki {len(recurring)} ayda da düzenli.", "evidence": recurring},
            ], []
        f.append({"text": f"Müşteri ilişkisi yeni ({years * 12:.0f} ay).", "evidence": [ctx["prof"]["customer_id"]]})
        return "escalate", f, [], []

    def _watchlist_hit(self, ctx):
        hits = ctx["screen"]["hits"]
        strong = [h for h in hits if h["list_type"] == "sanctions" and h["country_match"]]
        if strong:
            h = strong[0]
            return "escalate", [{"text": f"Karşı taraf {h['counterparty']}, yaptırım kaydı {h['entry_id']} ile "
                                         f"{h['score']:.2f} skorla eşleşiyor ve ülke de aynı.",
                                 "evidence": [h["entry_id"], *h["tx_ids"]]}], [], []
        f = [self._base_finding(ctx)]
        m = []
        for h in hits[:3]:
            m.append({"text": f"İsim benzerliği var ({h['score']:.2f}) ancak karşı tarafın ülkesi "
                              f"({h['counterparty_country']}) kayıttaki ülkeden ({h['entry_country']}) farklı.",
                      "evidence": [h["entry_id"], *h["tx_ids"]]})
        return ("close" if m else "escalate"), f, m, []

    def _dormant(self, ctx):
        f = [self._base_finding(ctx)]
        rows = ctx["cs_in"]["rows"]
        total = sum(r["total"] for r in rows) or 1.0
        own = [r for r in rows if r["same_as_customer"] or r["counterparty_type"] == "institution"]
        share = sum(r["total"] for r in own) / total
        if share >= 0.7:
            return "close", f, [{"text": f"Girişlerin %{share * 100:.0f}'i müşterinin kendi hesabından veya "
                                         "kurumlardan geliyor.", "evidence": [i for r in own for i in r["tx_ids"]]}], []
        return "escalate", f, [], []
