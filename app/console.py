"""Analyst console.  streamlit run app/console.py

Shows the agent's draft next to the evidence, lets an analyst record the
final decision, and writes every decision (and every unmasking) to the
hash-chained audit log.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pandas as pd
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tetkik.audit import AuditLog, verify  # noqa: E402
from tetkik.privacy import Pseudonymizer  # noqa: E402
from tetkik.report import CONF_TR, ROUTE_TR  # noqa: E402
from tetkik.rules import fmt_tl  # noqa: E402
from tetkik.store import DataStore  # noqa: E402

st.set_page_config(page_title="Tetkik · Alarm inceleme", page_icon="🔎", layout="wide")
ROUTE_ICON = {"close_suggested": "🟢", "escalate_suggested": "🟠", "human_priority": "🔴"}
DECISION_TR = {"escalate": "ŞİB değerlendirmesine gönder", "close": "Kapat", "need_more_info": "Ek belge iste"}
REC_SHORT = {"escalate": "ŞİB'e yönlendir", "close": "Kapat", "need_more_info": "Belge iste"}


@st.cache_resource
def load_store(path: str) -> DataStore:
    return DataStore.load(path)


def run_dirs(root: Path) -> list[Path]:
    return sorted({p.parent.parent for p in root.rglob("result.json")}, reverse=True)


def load_results(run: Path) -> dict[str, dict]:
    return {p.parent.name: json.loads(p.read_text(encoding="utf-8")) for p in sorted(run.glob("*/result.json"))}


def load_decisions(run: Path) -> dict[str, dict]:
    f = run / "decisions.jsonl"
    if not f.exists():
        return {}
    return {d["alert_id"]: d for d in map(json.loads, f.read_text(encoding="utf-8").splitlines()) if d}


# ------------------------------------------------------------------ sidebar
st.sidebar.title("🔎 Tetkik")
st.sidebar.caption("AML alarm inceleme ajanı · analist konsolu")
data_dir = st.sidebar.text_input("Veri klasörü", "data/synth")
runs = run_dirs(Path("runs"))
if not runs:
    st.info("Henüz çalıştırma yok. Önce: `python -m tetkik eval --planner playbook`")
    st.stop()
run = st.sidebar.selectbox("Çalıştırma", runs, format_func=lambda p: str(p.relative_to("runs")))
store = load_store(data_dir)
results = load_results(run)
decisions = load_decisions(run)
route_filter = st.sidebar.multiselect("Kuyruk", list(ROUTE_TR), default=list(ROUTE_TR),
                                      format_func=lambda r: f"{ROUTE_ICON[r]} {ROUTE_TR[r]}")
analyst = st.sidebar.text_input("Analist", "analist.1")

# ------------------------------------------------------------------ queue
queue = []
for aid, r in results.items():
    if r["route"]["route"] not in route_filter:
        continue
    a = store.alerts[aid]
    rep = r.get("report") or {}
    queue.append({"": ROUTE_ICON[r["route"]["route"]], "Alarm": aid, "Kural": a.rule,
                  "Öneri": REC_SHORT.get(rep.get("recommendation"), "—"),
                  "Karar": REC_SHORT.get(decisions.get(aid, {}).get("decision"), "")})
st.sidebar.metric("Kuyruktaki alarm", len(queue))
if not queue:
    st.warning("Bu filtrede alarm yok.")
    st.stop()

left, right = st.columns([3, 5], gap="large")
with left:
    st.subheader("Alarm kuyruğu")
    df = pd.DataFrame(queue)
    sel = st.dataframe(df, hide_index=True, use_container_width=True, height=620,
                       on_select="rerun", selection_mode="single-row")
    wanted = st.query_params.get("alert")
    ids = [q["Alarm"] for q in queue]
    if sel.selection.rows:
        aid = ids[sel.selection.rows[0]]
    else:
        aid = wanted if wanted in ids else ids[0]

r = results[aid]
a = store.alerts[aid]
rep = r.get("report")
adir = run / aid
pfile = adir / "pseudonyms.json"
mapping = json.loads(pfile.read_text(encoding="utf-8")) if pfile.exists() else {}

with right:
    head = st.columns([3, 2])
    head[0].markdown(f"## {aid} · `{a.rule}`")
    head[0].caption(f"Dönem {a.window_start} – {a.window_end} · müşteri {a.customer_id} · hesap {a.account_id} · "
                    f"skor {a.score:.2f}")
    ok, seq, msg = verify(adir / "audit.jsonl")
    head[1].markdown(f"**Denetim kaydı:** {'✅' if ok else '❌'} {msg}")
    unmask = head[1].toggle("Kişi adlarını göster (yetkili)", value=False)
    if unmask and st.session_state.get(f"unmasked-{run}-{aid}") is None:
        AuditLog(adir / "audit.jsonl").append("unmask_viewed", {"alert_id": aid, "analyst": analyst})
        st.session_state[f"unmasked-{run}-{aid}"] = True

    def show(text: str) -> str:
        return Pseudonymizer.unmask(text, mapping) if unmask else text

    route = r["route"]
    st.markdown(f"### {ROUTE_ICON[route['route']]} {ROUTE_TR[route['route']]}")
    for reason in route["reasons"]:
        st.markdown(f"- {reason}")

    if not rep:
        st.error("Ajan rapor üretemedi; alarm analiste olduğu gibi düştü.")
    else:
        c1, c2, c3 = st.columns([2, 1, 1])
        c1.metric("Öneri", REC_SHORT[rep["recommendation"]])
        c2.metric("Güven", CONF_TR[rep["confidence"]])
        c3.metric("Araç çağrısı", r["tool_calls"])
        st.markdown("#### Özet")
        st.info(show(rep["narrative"]))
        for title, key in (("Risk göstergeleri", "findings"), ("Hafifletici unsurlar", "mitigating")):
            if rep[key]:
                st.markdown(f"#### {title}")
                for claim in rep[key]:
                    ev = claim["evidence"]
                    st.markdown(f"- {show(claim['text'])}  \n  <span style='font-size:0.8em;color:#777'>"
                                f"Kanıt: {', '.join(ev[:8])}{' …' if len(ev) > 8 else ''}</span>",
                                unsafe_allow_html=True)
        if rep.get("open_questions"):
            st.markdown("#### Açık sorular")
            for q in rep["open_questions"]:
                st.markdown(f"- {show(q)}")
        if r["issues"]:
            st.markdown("#### Doğrulama sorunları")
            st.dataframe(pd.DataFrame(r["issues"]), hide_index=True, use_container_width=True)
        cited = []
        for claim in rep["findings"] + rep["mitigating"]:
            cited += [e for e in claim["evidence"] if e in store.tx and e not in cited]
        if cited:
            with st.expander(f"Atıf yapılan işlemler ({len(cited)})", expanded=len(cited) <= 10):
                rev = {v: k for k, v in mapping.items()}
                rows = []
                for i in cited:
                    t = store.tx[i]
                    who = t.counterparty if (unmask or t.counterparty_type != "person") else rev.get(
                        t.counterparty, "KİŞİ")
                    rows.append({"İşlem": t.tx_id, "Tarih": t.ts.strftime("%Y-%m-%d %H:%M"),
                                 "Yön": "giriş" if t.direction == "in" else "çıkış", "Tutar": fmt_tl(t.amount),
                                 "Kanal": t.channel, "Karşı taraf": who, "Ülke": t.counterparty_country,
                                 "Açıklama": t.description})
                st.dataframe(pd.DataFrame(rows), hide_index=True, use_container_width=True)

    st.markdown("---")
    st.markdown("#### Analist kararı")
    done = decisions.get(aid)
    if done:
        st.success(f"{DECISION_TR[done['decision']]} · {done['analyst']} · {done['ts'][:16]} · "
                   f"gerekçe: {done['reason']}")
    with st.form(f"decide-{aid}"):
        default = (rep or {}).get("recommendation", "escalate")
        choice = st.radio("Karar", list(DECISION_TR), index=list(DECISION_TR).index(default),
                          format_func=DECISION_TR.get, horizontal=True)
        reason = st.text_area("Gerekçe", placeholder="Kararın dayanağı (zorunlu)")
        if st.form_submit_button("Kararı kaydet", type="primary"):
            if not reason.strip():
                st.error("Gerekçe zorunlu.")
            else:
                rec = AuditLog(adir / "audit.jsonl").append("human_decision", {
                    "alert_id": aid, "decision": choice, "reason": reason, "analyst": analyst,
                    "agent_recommendation": (rep or {}).get("recommendation")})
                with (run / "decisions.jsonl").open("a", encoding="utf-8") as f:
                    f.write(json.dumps({"alert_id": aid, "decision": choice, "reason": reason, "analyst": analyst,
                                        "ts": rec["ts"], "audit_hash": rec["hash"]}, ensure_ascii=False) + "\n")
                st.rerun()
