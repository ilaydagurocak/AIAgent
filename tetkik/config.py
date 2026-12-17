"""Scenario parameters and runtime settings.

The thresholds below are illustrative values for the synthetic data. A bank
replaces them with its own monitoring-scenario parameters. The high-risk
country codes are fictional ISO user-assigned codes (XR, XS, XT); replace
them with the jurisdictions on the current FATF lists for real use.
"""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field, fields
from pathlib import Path


@dataclass
class Settings:
    # --- detection rules
    cash_threshold: float = 100_000.0
    structuring_near_ratio: float = 0.85
    structuring_min_count: int = 4
    structuring_window_days: int = 10
    pass_through_min_inflow: float = 150_000.0
    pass_through_out_ratio: float = 0.80
    pass_through_window_days: int = 3
    fan_in_min_distinct: int = 15
    fan_in_window_days: int = 7
    profile_multiple: float = 10.0
    profile_min_inflow: float = 250_000.0
    profile_window_days: int = 30
    high_risk_countries: tuple[str, ...] = ("XR", "XS", "XT")
    high_risk_min_amount: float = 50_000.0
    watchlist_threshold: float = 0.85
    dormant_min_gap_days: int = 180
    dormant_min_inflow: float = 100_000.0

    # --- policy gate
    sanctions_block_score: float = 0.92   # with a country match
    sanctions_exact_score: float = 0.98   # regardless of country

    # --- agent
    max_tool_calls: int = 24
    max_repair_rounds: int = 2
    max_rows_per_call: int = 60
    temperature: float = 0.0

    # --- model endpoint (OpenAI-compatible); keys come from the environment only
    base_url: str | None = field(default_factory=lambda: os.getenv("TETKIK_BASE_URL"))
    model: str | None = field(default_factory=lambda: os.getenv("TETKIK_MODEL"))

    @classmethod
    def load(cls, path: str | Path | None = None) -> Settings:
        s = cls()
        if path:
            data = tomllib.loads(Path(path).read_text(encoding="utf-8"))
            names = {f.name for f in fields(cls)}
            for section in data.values() if all(isinstance(v, dict) for v in data.values()) else [data]:
                for k, v in section.items():
                    if k not in names:
                        raise ValueError(f"unknown setting: {k}")
                    setattr(s, k, tuple(v) if isinstance(v, list) else v)
        return s


def api_key() -> str | None:
    return os.getenv("TETKIK_API_KEY") or os.getenv("OPENAI_API_KEY")


def load_env_file(path: str | Path = "local.env") -> None:
    """Read KEY=VALUE lines into os.environ without overriding existing values."""
    p = Path(path)
    if not p.exists():
        return
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))
