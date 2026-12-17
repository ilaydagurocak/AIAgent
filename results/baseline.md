# Baseline results

Synthetic data: `python -m tetkik generate --n 144 --seed 7` (72 suspicious, 72 false-positive alerts; 84 numeric and 60 context scenarios).
Command: `python -m tetkik eval --planner escalate_all --planner playbook`.
The LLM column is added by running the same command with `--planner llm` (see docs/KURULUM.md).

### All alerts

| metric | escalate_all | playbook |
|---|---:|---:|
| Accuracy | 50% | 54% |
| Suspicious recall | 100% | 58% |
| Benign alerts closed | 0% | 50% |
| Suspicious in fast-close queue | 0 | 18 |
| Wrong closes caught by policy gate | 0 | 12 |
| Reports passing validation | 100% | 100% |
| Routed to priority queue | 0% | 17% |
| Avg tool calls | 1.0 | 7.0 |

### Numeric scenarios

| metric | escalate_all | playbook |
|---|---:|---:|
| Accuracy | 50% | 93% |
| Suspicious recall | 100% | 100% |
| Benign alerts closed | 0% | 86% |
| Suspicious in fast-close queue | 0 | 0 |
| Wrong closes caught by policy gate | 0 | 0 |
| Reports passing validation | 100% | 100% |
| Routed to priority queue | 0% | 14% |
| Avg tool calls | 1.0 | 7.0 |

### Context scenarios

| metric | escalate_all | playbook |
|---|---:|---:|
| Accuracy | 50% | 0% |
| Suspicious recall | 100% | 0% |
| Benign alerts closed | 0% | 0% |
| Suspicious in fast-close queue | 0 | 18 |
| Wrong closes caught by policy gate | 0 | 12 |
| Reports passing validation | 100% | 100% |
| Routed to priority queue | 0% | 20% |
| Avg tool calls | 1.0 | 7.0 |
