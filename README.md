# Tetkik: an auditable AML alert investigation agent

Transaction-monitoring rules raise far more alerts than there are real cases, and analysts spend much of their day collecting the same evidence for every alert. Tetkik is an LLM agent that does that collection. For each alert it calls a set of read-only tools, writes a draft investigation report in Turkish in which every claim cites the transactions behind it, and recommends one of three outcomes: close the alert, escalate it for a suspicious transaction report (ŞİB), or ask the customer for documents.

The agent only drafts. Deterministic checks verify every draft, a policy gate decides which analyst queue it lands in, a human makes the final decision, and every step is written to a tamper-evident audit log.

![Architecture](docs/figures/architecture.png)

> All data in this repository is synthetic. Every person, company and watchlist entry is invented, and the high-risk country codes (XR, XS, XT) are fictional.

## What makes it auditable

| Guard | What it does | Where |
|---|---|---|
| Least privilege | A run can read only its own alert's customer and accounts | `tools.py` |
| Pseudonymization | Every natural person, the customer included, reaches the model as a token (`MÜŞTERİ`, `KİŞİ-003`). The token map stays on the bank side. | `privacy.py` |
| Local screening | Sanctions and PEP matching runs locally. The model sees only entry IDs, scores and country matches, never raw names. | `screening.py` |
| Provenance | Every ID a tool returns is recorded. A report may cite only IDs the agent actually saw. | `tools.py`, `validate.py` |
| Claim validation | Cited IDs must exist and have been seen. TL amounts must match the cited transactions, their sum or a monthly figure. A close needs mitigating facts and an escalation needs red flags. Failures go back to the agent for repair, at most 2 rounds. | `validate.py` |
| Policy gate | Deterministic hard flags (a sanctions match, a high-risk country) stop a fast close. Invalid, low-confidence or "need more info" drafts go to the priority queue. | `policy.py` |
| Human decision | The analyst console requires a written reason for every decision. Unmasking names is logged too. | `app/console.py` |
| Audit log | Append-only JSONL in which each record carries the SHA-256 of the previous one. Editing or deleting a line breaks the chain, and `tetkik verify` finds where. | `audit.py` |

## Results so far

There are 144 synthetic alerts, one for each of 24 scenarios. Every monitoring rule has a suspicious scenario and a benign twin that trips the same rule. In 14 **numeric** scenarios, history and counterparty counts tell the twins apart. In 10 **context** scenarios the numbers point the wrong way on purpose, and only descriptions and profile fit separate them. Examples: a shop whose cash deposits recur every month but run at three times its declared turnover, wedding gifts collected from relatives, and a sanctioned name used from another country. The context set measures whether an agent actually reads the evidence.

| | Escalate everything (rules only) | Fixed playbook (numbers only) | LLM agent |
|---|---:|---:|---:|
| Suspicious recall | 100% | 58% | *to be run* |
| Benign alerts correctly closed | 0% | 50% | |
| Suspicious alerts reaching the fast-close queue | 0 | 18 | |
| Wrong closes stopped by the policy gate | 0 | 12 | |
| Reports passing validation | 100% | 100% | |

The playbook is perfect on numeric scenarios (100% recall, 86% of benign alerts closed) and gets every context scenario wrong. That is the gap the LLM agent is meant to close. The policy gate already catches 12 of the playbook's 30 wrong closes (sanctioned names, new offshore payments) before they reach the fast-close queue. Full tables are in [results/baseline.md](results/baseline.md).

## Quick start

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[ui,mcp,dev]"

python -m tetkik generate                          # data/synth: 144 alerts, ~12.5k transactions
python -m tetkik eval                              # both baselines, writes runs/eval-*/
python -m tetkik investigate AL0014                # one alert, prints the Markdown draft
streamlit run app/console.py                       # analyst console
python -m tetkik verify runs/                      # check every audit chain
pytest -q                                          # 36 tests
```

### With an LLM

Copy `local.env.example` to `local.env` and fill in a key and model name. Any OpenAI-compatible endpoint works, including OpenAI, Gemini's OpenAI endpoint, vLLM and a local Ollama for an on-prem setup. Keys are read only from that git-ignored file.

```bash
python -m tetkik eval --planner llm --limit 12            # a small, cheap check first
python -m tetkik eval --planner escalate_all --planner playbook --planner llm \
    --price-in 0.40 --price-out 1.60                      # full comparison with cost
```

## Analyst console

The console shows the draft next to its evidence, colour-codes the three queues, verifies the audit chain live, and records the analyst's decision with a mandatory reason.

![Console](docs/figures/console-escalate.png)

In the example below, the playbook recommended closing an alert because the counterparty's country differs from the watchlist entry's. The policy gate held it back anyway: the name is an exact match to a sanctions entry.

![Policy gate](docs/figures/console-policy-gate.png)

## Other entry points

- **MCP server.** `python -m tetkik serve-mcp AL0014` exposes the same seven tools to any MCP client, scoped to one alert, with the same masking and provenance rules.
- **IBM AMLworld.** `python -m tetkik import-amlworld HI-Small_Trans.csv --config config/amlworld_usd.toml` converts the public synthetic AML dataset (Altman et al., NeurIPS 2023). Rules then raise alerts, and an alert is labelled by its triggering transactions. The adapter follows the published column layout. Check the printed counts against the dataset card on first use.

## Layout

```
tetkik/
  data/generator.py   24 scenarios, the alert comes from the real rule
  data/amlworld.py    IBM AMLworld adapter
  rules.py            7 deterministic monitoring rules
  tools.py            agent tools: least privilege, masking, provenance
  agent/              loop.py (runner), llm.py, playbook.py (baselines), prompts.py
  validate.py         claim and amount validation
  policy.py           routing gate
  audit.py            hash-chained log
  evaluate.py         metrics and comparison tables
app/console.py        Streamlit analyst console
docs/                 KURULUM (setup), MIMARI (design), DEGERLENDIRME (evaluation), in Turkish
```

## Limitations

- The data is synthetic. The scenarios encode typologies from public AML guidance, but real alert populations are mostly false positives and far noisier.
- Rule thresholds are illustrative, not legal limits. Replace them, and the fictional country codes, with a bank's own scenario parameters and the current FATF lists.
- Amount validation checks single amounts, sums and monthly figures. It does not check every arithmetic claim a model could make.
- This is a portfolio project, not a compliance product.

## License

MIT
