"""Render an investigation result as a Turkish Markdown report for the analyst."""

from __future__ import annotations

from .rules import fmt_tl
from .store import DataStore

REC_TR = {"close": "Kapat (yanlış pozitif)", "escalate": "ŞİB değerlendirmesine yönlendir",
          "need_more_info": "Müşteriden ek bilgi/belge iste"}
ROUTE_TR = {"close_suggested": "Hızlı onay kuyruğu (kapatma önerisi)",
            "escalate_suggested": "ŞİB değerlendirme kuyruğu",
            "human_priority": "Öncelikli analist incelemesi"}
CONF_TR = {"low": "düşük", "medium": "orta", "high": "yüksek"}


def render_markdown(result: dict, store: DataStore) -> str:
    a = store.alerts[result["alert_id"]]
    rep = result.get("report")
    route = result.get("route", {})
    out = [f"# İnceleme taslağı: {a.alert_id}", "",
           f"- **Kural:** {a.rule} (skor {a.score:.2f})",
           f"- **Dönem:** {a.window_start} – {a.window_end}",
           f"- **Müşteri / hesap:** {a.customer_id} / {a.account_id}",
           f"- **Hazırlayan:** {result['planner']} · {result['tool_calls']} araç çağrısı · "
           f"{result['repairs']} onarım turu",
           f"- **Yönlendirme:** {ROUTE_TR.get(route.get('route'), route.get('route'))}"]
    for r in route.get("reasons", []):
        out.append(f"  - {r}")
    out.append("")
    if not rep:
        out += ["> Ajan rapor üretemedi. Alarm analiste olduğu gibi gider.", ""]
        if result.get("error"):
            out += [f"Hata: `{result['error']}`", ""]
        return "\n".join(out)
    out += [f"## Öneri: {REC_TR[rep['recommendation']]}",
            f"Tipoloji: `{rep['typology']}` · Güven: {CONF_TR[rep['confidence']]}", "",
            "## Özet", rep["narrative"], ""]
    for title, key in (("Risk göstergeleri", "findings"), ("Hafifletici unsurlar", "mitigating")):
        if rep.get(key):
            out.append(f"## {title}")
            for c in rep[key]:
                out.append(f"- {c['text']}  \n  <sub>Kanıt: {', '.join(c['evidence'][:12])}"
                           f"{' …' if len(c['evidence']) > 12 else ''}</sub>")
            out.append("")
    if rep.get("open_questions"):
        out += ["## Açık sorular", *[f"- {q}" for q in rep["open_questions"]], ""]
    if result.get("issues"):
        out += ["## Doğrulama sorunları", *[f"- `{i['code']}` ({i['where']}): {i['detail']}"
                                            for i in result["issues"]], ""]
    cited = []
    for c in rep["findings"] + rep["mitigating"]:
        cited += [e for e in c["evidence"] if e in store.tx and e not in cited]
    if cited:
        out += ["## Atıf yapılan işlemler", "",
                "| İşlem | Tarih | Yön | Tutar | Kanal | Ülke | Açıklama |",
                "|---|---|---|---:|---|---|---|"]
        for i in cited[:40]:
            t = store.tx[i]
            out.append(f"| {t.tx_id} | {t.ts:%Y-%m-%d %H:%M} | {'giriş' if t.direction == 'in' else 'çıkış'} | "
                       f"{fmt_tl(t.amount)} | {t.channel} | {t.counterparty_country} | {t.description} |")
        if len(cited) > 40:
            out.append(f"\n… ve {len(cited) - 40} işlem daha.")
        out.append("")
    out.append("_Bu bir taslaktır. Nihai karar yetkili analiste aittir._")
    return "\n".join(out)
