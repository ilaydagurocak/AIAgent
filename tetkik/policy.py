"""Policy gate: deterministic routing after the agent's draft.

The agent only drafts. A human analyst makes every final decision. The gate
decides which queue the draft lands in:

    close_suggested     analyst can confirm a close quickly
    escalate_suggested  analyst reviews for a suspicious transaction report (ŞİB)
    human_priority      the draft cannot be trusted as is, or policy forbids a quick close
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .models import Report
from .validate import Issue


@dataclass
class Route:
    route: str
    reasons: list[str] = field(default_factory=list)
    hard_flags: list[dict] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {"route": self.route, "reasons": self.reasons, "hard_flags": self.hard_flags}


def gate(report: Report | None, issues: list[Issue], hard_flags: list[dict]) -> Route:
    if report is None:
        return Route("human_priority", ["Ajan raporu tamamlayamadı"], hard_flags)
    reasons = []
    if issues:
        reasons.append(f"Rapor doğrulamadan geçmedi ({len(issues)} sorun)")
    if report.recommendation == "need_more_info":
        reasons.append("Ajan ek bilgi/belge istedi")
    if report.confidence == "low":
        reasons.append("Ajanın güveni düşük")
    if report.recommendation == "close":
        for f in hard_flags:
            if f["flag"] == "sanctions_match":
                why = "ülke de eşleşiyor" if f.get("country_match") else "isim neredeyse birebir aynı"
                reasons.append(f"Yaptırım listesi olası gerçek eşleşme ({f['entry_id']}, skor {f['score']:.2f}, "
                               f"{why}): hızlı kapatılamaz")
            elif f["flag"] == "high_risk_geo":
                reasons.append("Yüksek riskli ülke işlemleri var: kapatma için geliştirilmiş inceleme gerekir")
    if reasons:
        return Route("human_priority", reasons, hard_flags)
    return Route("escalate_suggested" if report.recommendation == "escalate" else "close_suggested",
                 [], hard_flags)
