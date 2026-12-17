"""Report validation: every claim must be backed by evidence the agent saw.

Checks
* unknown_evidence    cited ID does not exist in the data
* unseen_evidence     cited ID exists but no tool ever returned it in this run
* unsupported_amount  a TL amount in a claim does not match the cited evidence
* narrative_citation  the narrative cites an ID that is unknown or unseen
* missing_findings    escalate without any red-flag claim
* missing_mitigating  close without any mitigating claim
* wrong_alert         report is about another alert
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .models import Claim, Report
from .tools import ToolRegistry

ID_RE = re.compile(r"\b(T\d{6}|C\d{4}|A\d{4}|L\d{3}|AL\d{4}|M:A\d{4}:\d{4}-\d{2})\b")
CITE_RE = re.compile(r"\[([^\[\]]+)\]")
LOOKS_LIKE_ID = re.compile(r"^(?:AL\d|M:|[TCAL]\d)")
AMOUNT_RE = re.compile(
    r"(?P<num>\d{1,3}(?:[.,]\d{3})+(?:[.,]\d{1,2})?|\d+(?:[.,]\d{1,2})?)\s*"
    r"(?P<unit>milyon|bin)?\s*(?:TL|₺|TRY)\b",
    re.IGNORECASE,
)


@dataclass
class Issue:
    code: str
    where: str
    detail: str

    def as_dict(self) -> dict:
        return {"code": self.code, "where": self.where, "detail": self.detail}


def parse_number(raw: str) -> float:
    """Parse 1.250.000,50 / 1,250,000.50 / 95000 / 1,2 style numbers."""
    s = raw
    if "," in s and "." in s:
        dec = "," if s.rfind(",") > s.rfind(".") else "."
        thou = "." if dec == "," else ","
        s = s.replace(thou, "").replace(dec, ".")
    elif "," in s:
        head, _, tail = s.rpartition(",")
        s = s.replace(",", "") if len(tail) == 3 and head else s.replace(",", ".")
    elif "." in s:
        head, _, tail = s.rpartition(".")
        if len(tail) == 3 and head:
            s = s.replace(".", "")
    return float(s)


def amounts_in(text: str) -> list[tuple[float, float]]:
    """Return (value, relative tolerance) for every TL amount in the text."""
    out = []
    for m in AMOUNT_RE.finditer(text):
        v = parse_number(m.group("num"))
        unit = (m.group("unit") or "").lower()
        tol = 0.005
        if unit == "milyon":
            v, tol = v * 1_000_000, 0.05
        elif unit == "bin":
            v, tol = v * 1_000, 0.05
        out.append((v, tol))
    return out


def _supported_values(claim: Claim, reg: ToolRegistry) -> list[float]:
    vals: list[float] = []
    tx_amounts: dict[str, list[float]] = {"in": [], "out": []}
    for e in claim.evidence:
        nums = reg.values.get(e, {})
        vals.extend(nums.values())
        if e in reg.store.tx:
            tx_amounts[reg.store.tx[e].direction].append(reg.store.tx[e].amount)
    ins, outs = tx_amounts["in"], tx_amounts["out"]
    for group in (ins, outs, ins + outs):
        if group:
            vals.append(sum(group))
            vals.append(sum(group) / len(group))
            vals.extend((min(group), max(group)))
    # month aggregates cited together (e.g. "son 3 ayda toplam ...")
    months = [reg.values[e] for e in claim.evidence if e.startswith("M:") and e in reg.values]
    for key in ("inflow", "outflow", "cash_in"):
        if len(months) > 1:
            vals.append(sum(m.get(key, 0.0) for m in months))
            vals.append(sum(m.get(key, 0.0) for m in months) / len(months))
    return vals


def _check_ids(ids, where: str, reg: ToolRegistry, issues: list[Issue]):
    for e in ids:
        if not _exists(e, reg):
            issues.append(Issue("unknown_evidence", where, f"{e} veride yok"))
        elif e not in reg.seen:
            issues.append(Issue("unseen_evidence", where, f"{e} bu incelemede hiçbir araçtan dönmedi"))


def _exists(e: str, reg: ToolRegistry) -> bool:
    st = reg.store
    return (e in st.tx or e in st.customers or e in st.accounts or e in st.alerts
            or e in st.watchlist_by_id or (e.startswith("M:") and e in reg.values))


def validate_report(report: Report, reg: ToolRegistry) -> list[Issue]:
    issues: list[Issue] = []
    if report.alert_id != reg.alert.alert_id:
        issues.append(Issue("wrong_alert", "alert_id", f"{report.alert_id} != {reg.alert.alert_id}"))
    for section in ("findings", "mitigating"):
        for i, claim in enumerate(getattr(report, section)):
            where = f"{section}[{i}]"
            _check_ids(claim.evidence, where, reg, issues)
            supported = _supported_values(claim, reg)
            for value, tol in amounts_in(claim.text):
                if not any(abs(value - s) <= max(1.0, tol * max(abs(s), 1.0)) for s in supported):
                    issues.append(Issue("unsupported_amount", where,
                                        f"{value:,.2f} TL atıf yapılan kanıtlarla eşleşmiyor"))
    cited = []
    for group in CITE_RE.findall(report.narrative):
        cited.extend(p.strip() for p in re.split(r"[,;\s]+", group) if p.strip())
    _check_ids([c for c in cited if LOOKS_LIKE_ID.match(c)], "narrative", reg, issues)
    # Narrative amounts must restate a number that some claim already supports.
    pool = [v for c in report.findings + report.mitigating for v in _supported_values(c, reg)]
    for value, tol in amounts_in(report.narrative):
        if not any(abs(value - s) <= max(1.0, tol * max(abs(s), 1.0)) for s in pool):
            issues.append(Issue("unsupported_amount", "narrative",
                                f"{value:,.2f} TL hiçbir iddianın kanıtıyla desteklenmiyor"))
    if report.recommendation == "escalate" and not report.findings:
        issues.append(Issue("missing_findings", "findings", "escalate önerisi en az bir bulgu ister"))
    if report.recommendation == "close" and not report.mitigating:
        issues.append(Issue("missing_mitigating", "mitigating", "close önerisi en az bir hafifletici unsur ister"))
    return issues
