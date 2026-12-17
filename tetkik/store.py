"""Read-only access to a data directory.

A data directory holds JSONL files:
customers, accounts, transactions, watchlist, alerts (and labels, which
only the evaluator reads).
"""

from __future__ import annotations

import bisect
import hashlib
import json
from collections import defaultdict
from datetime import date, datetime, time
from pathlib import Path

from .models import Account, Alert, Customer, Label, Transaction, WatchlistEntry

FILES = ("customers", "accounts", "transactions", "watchlist", "alerts")


def _read_jsonl(path: Path):
    with path.open(encoding="utf-8") as f:
        for line in f:
            if line.strip():
                yield json.loads(line)


def write_jsonl(path: Path, rows) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        for r in rows:
            d = r.model_dump(mode="json") if hasattr(r, "model_dump") else r
            f.write(json.dumps(d, ensure_ascii=False) + "\n")


class DataStore:
    def __init__(
        self,
        customers: list[Customer],
        accounts: list[Account],
        transactions: list[Transaction],
        watchlist: list[WatchlistEntry],
        alerts: list[Alert],
        fingerprint: str = "in-memory",
    ):
        self.customers = {c.customer_id: c for c in customers}
        self.accounts = {a.account_id: a for a in accounts}
        self.watchlist = list(watchlist)
        self.watchlist_by_id = {w.entry_id: w for w in watchlist}
        self.alerts = {a.alert_id: a for a in alerts}
        self.tx = {t.tx_id: t for t in transactions}
        self._by_account: dict[str, list[Transaction]] = defaultdict(list)
        for t in sorted(transactions, key=lambda t: (t.ts, t.tx_id)):
            self._by_account[t.account_id].append(t)
        self._ts_index = {a: [t.ts for t in txs] for a, txs in self._by_account.items()}
        self._accounts_of: dict[str, list[str]] = defaultdict(list)
        for a in accounts:
            self._accounts_of[a.customer_id].append(a.account_id)
        self.fingerprint = fingerprint

    # ------------------------------------------------------------ loading
    @classmethod
    def load(cls, data_dir: str | Path) -> DataStore:
        d = Path(data_dir)
        h = hashlib.sha256()
        for name in FILES:
            h.update((d / f"{name}.jsonl").read_bytes())
        return cls(
            customers=[Customer(**r) for r in _read_jsonl(d / "customers.jsonl")],
            accounts=[Account(**r) for r in _read_jsonl(d / "accounts.jsonl")],
            transactions=[Transaction(**r) for r in _read_jsonl(d / "transactions.jsonl")],
            watchlist=[WatchlistEntry(**r) for r in _read_jsonl(d / "watchlist.jsonl")],
            alerts=[Alert(**r) for r in _read_jsonl(d / "alerts.jsonl")],
            fingerprint=h.hexdigest()[:16],
        )

    def save(self, data_dir: str | Path) -> None:
        d = Path(data_dir)
        write_jsonl(d / "customers.jsonl", self.customers.values())
        write_jsonl(d / "accounts.jsonl", self.accounts.values())
        write_jsonl(d / "transactions.jsonl", sorted(self.tx.values(), key=lambda t: t.tx_id))
        write_jsonl(d / "watchlist.jsonl", self.watchlist)
        write_jsonl(d / "alerts.jsonl", self.alerts.values())

    # ------------------------------------------------------------ queries
    def customer_of(self, account_id: str) -> Customer:
        return self.customers[self.accounts[account_id].customer_id]

    def accounts_of(self, customer_id: str) -> list[str]:
        return list(self._accounts_of.get(customer_id, []))

    def transactions(
        self, account_id: str, start: date | datetime | None = None, end: date | datetime | None = None
    ) -> list[Transaction]:
        """Transactions of an account with start <= ts <= end (dates are inclusive days)."""
        txs = self._by_account.get(account_id, [])
        idx = self._ts_index.get(account_id, [])
        lo = 0 if start is None else bisect.bisect_left(idx, _as_dt(start, False))
        hi = len(txs) if end is None else bisect.bisect_right(idx, _as_dt(end, True))
        return txs[lo:hi]

    def first_last(self, account_id: str) -> tuple[datetime | None, datetime | None]:
        idx = self._ts_index.get(account_id, [])
        return (idx[0], idx[-1]) if idx else (None, None)


def _as_dt(d: date | datetime, end_of_day: bool) -> datetime:
    if isinstance(d, datetime):
        return d
    return datetime.combine(d, time.max if end_of_day else time.min)


def load_labels(data_dir: str | Path) -> dict[str, Label]:
    p = Path(data_dir) / "labels.jsonl"
    return {r["alert_id"]: Label(**r) for r in _read_jsonl(p)} if p.exists() else {}
