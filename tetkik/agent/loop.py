"""The investigation runner: planner-agnostic agent loop with guards."""

from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

from pydantic import ValidationError

from ..audit import AuditLog, sha256_json
from ..config import Settings
from ..models import Report
from ..policy import gate
from ..report import render_markdown
from ..store import DataStore
from ..tools import ToolError, ToolRegistry, tool_specs
from ..validate import validate_report
from .base import Planner
from .prompts import NUDGE, SYSTEM


@dataclass
class InvestigationResult:
    alert_id: str
    planner: str
    report: dict | None
    issues: list[dict]
    route: dict
    tool_calls: int = 0
    model_steps: int = 0
    repairs: int = 0
    usage: dict = field(default_factory=lambda: {"prompt_tokens": 0, "completion_tokens": 0})
    seconds: float = 0.0
    out_dir: str | None = None
    error: str | None = None

    def as_dict(self) -> dict:
        return asdict(self)


def investigate(store: DataStore, s: Settings, alert_id: str, planner: Planner,
                out_dir: str | Path | None = None, model_name: str | None = None) -> InvestigationResult:
    t0 = time.monotonic()
    reg = ToolRegistry(store, s, alert_id)
    specs = tool_specs()
    adir = Path(out_dir) / alert_id if out_dir else None
    audit = AuditLog(adir / "audit.jsonl") if adir else None

    def log(type_: str, payload: dict):
        if audit:
            audit.append(type_, payload)

    log("run_started", {
        "alert_id": alert_id, "planner": planner.name, "model": model_name,
        "data_fingerprint": store.fingerprint, "settings": {k: v for k, v in vars(s).items()},
        "system_prompt_sha256": sha256_json(SYSTEM) if planner.name == "llm" else None,
        "tool_specs_sha256": sha256_json(specs),
    })

    res = InvestigationResult(alert_id=alert_id, planner=planner.name, report=None, issues=[], route={})
    report: Report | None = None
    issues = []
    nudges = 0
    try:
        planner.begin(alert_id, specs)
        while report is None and res.tool_calls < s.max_tool_calls:
            step = planner.next()
            res.model_steps += 1
            for k in res.usage:
                res.usage[k] += step.usage.get(k, 0)
            log("model_step", {"n": res.model_steps, "text": step.text[:2000], "usage": step.usage,
                               "calls": [{"id": c.id, "name": c.name, "args": c.args} for c in step.calls]})
            if not step.calls:
                nudges += 1
                if nudges > 2:
                    break
                planner.observe_text(NUDGE)
                continue
            for call in step.calls:
                if report is not None:
                    planner.observe(call, {"error": "rapor zaten kabul edildi"})
                    continue
                if call.name == "submit_report":
                    report, issues = _handle_submit(call, planner, reg, s, res, log)
                    continue
                try:
                    result = reg.call(call.name, call.args)
                except ToolError as e:
                    result = {"error": str(e)}
                res.tool_calls += 1
                log("tool_result", {"call_id": call.id, "name": call.name, "args": call.args,
                                    "result_sha256": sha256_json(result), "result": result})
                planner.observe(call, result)
    except Exception as e:  # model/API failure: the alert goes to a human, nothing is lost
        res.error = f"{type(e).__name__}: {e}"
        log("error", {"error": res.error})

    route = gate(report, issues, reg.hard_flags())
    res.report = report.model_dump() if report else None
    res.issues = [i.as_dict() for i in issues]
    res.route = route.as_dict()
    res.seconds = round(time.monotonic() - t0, 3)
    log("policy_route", route.as_dict())
    log("run_finished", {"tool_calls": res.tool_calls, "model_steps": res.model_steps,
                         "repairs": res.repairs, "usage": res.usage, "seconds": res.seconds})
    if adir:
        res.out_dir = str(adir)
        (adir / "result.json").write_text(json.dumps(res.as_dict(), ensure_ascii=False, indent=2, default=str),
                                          encoding="utf-8")
        (adir / "pseudonyms.json").write_text(json.dumps(reg.masker.mapping(), ensure_ascii=False, indent=2),
                                              encoding="utf-8")
        (adir / "report.md").write_text(render_markdown(res.as_dict(), store), encoding="utf-8")
    return res


def _handle_submit(call, planner, reg: ToolRegistry, s: Settings, res: InvestigationResult, log):
    try:
        report = Report.model_validate(call.args)
    except ValidationError as e:
        errs = e.errors(include_url=False)
        log("report_rejected", {"call_id": call.id, "schema_errors": errs})
        if res.repairs >= s.max_repair_rounds:
            planner.observe(call, {"accepted": False, "error": "şema hatası, onarım hakkı bitti"})
            raise RuntimeError("submit_report schema errors after all repair rounds") from None
        res.repairs += 1
        planner.observe(call, {"accepted": False, "schema_errors": errs,
                               "instruction": "Şemaya uygun olarak submit_report'u tekrar çağır."})
        return None, []
    issues = validate_report(report, reg)
    accepted = not issues or res.repairs >= s.max_repair_rounds
    log("report_submitted", {"call_id": call.id, "report": report.model_dump(),
                             "issues": [i.as_dict() for i in issues], "accepted": accepted})
    if accepted:
        planner.observe(call, {"accepted": True, "issues_remaining": len(issues)})
        return report, issues
    res.repairs += 1
    planner.observe(call, {"accepted": False, "issues": [i.as_dict() for i in issues],
                           "instruction": "Yalnızca bu sorunları düzelt ve submit_report'u tekrar çağır."})
    return None, []
