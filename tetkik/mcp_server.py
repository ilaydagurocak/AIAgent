"""Expose the investigation tools as an MCP server, scoped to one alert.

Any MCP-capable agent framework can then run the investigation while the
bank keeps the data access, masking and provenance rules in this process.
Requires the optional dependency:  pip install "tetkik[mcp]"
"""

from __future__ import annotations

from datetime import date

from .config import Settings
from .store import DataStore
from .tools import TOOLS, ToolError, ToolRegistry


def build_server(store: DataStore, s: Settings, alert_id: str, registry: ToolRegistry | None = None):
    from mcp.server import MCPServer

    reg = registry or ToolRegistry(store, s, alert_id)
    srv = MCPServer("tetkik", instructions=f"AML alarm {alert_id} için inceleme araçları. Kişi adları maskelidir.")

    def call(name: str, **kwargs) -> dict:
        args = {k: (v.isoformat() if isinstance(v, date) else v) for k, v in kwargs.items() if v is not None}
        try:
            return reg.call(name, args)
        except ToolError as e:
            return {"error": str(e)}

    def d(name: str) -> str:
        return TOOLS[name][1]

    @srv.tool(description=d("get_alert"))
    def get_alert(alert_id: str) -> dict:
        return call("get_alert", alert_id=alert_id)

    @srv.tool(description=d("get_customer_profile"))
    def get_customer_profile(customer_id: str) -> dict:
        return call("get_customer_profile", customer_id=customer_id)

    @srv.tool(description=d("list_transactions"))
    def list_transactions(account_id: str, start: date | None = None, end: date | None = None,
                          direction: str | None = None, channel: str | None = None,
                          min_amount: float | None = None, tx_ids: list[str] | None = None,
                          limit: int = 40) -> dict:
        return call("list_transactions", account_id=account_id, start=start, end=end, direction=direction,
                    channel=channel, min_amount=min_amount, tx_ids=tx_ids, limit=limit)

    @srv.tool(description=d("monthly_profile"))
    def monthly_profile(account_id: str, months: int = 6) -> dict:
        return call("monthly_profile", account_id=account_id, months=months)

    @srv.tool(description=d("counterparty_summary"))
    def counterparty_summary(account_id: str, direction: str, start: date | None = None,
                             end: date | None = None) -> dict:
        return call("counterparty_summary", account_id=account_id, direction=direction, start=start, end=end)

    @srv.tool(description=d("screen_counterparties"))
    def screen_counterparties(account_id: str, start: date | None = None, end: date | None = None) -> dict:
        return call("screen_counterparties", account_id=account_id, start=start, end=end)

    @srv.tool(description=d("run_rule"))
    def run_rule(rule: str, account_id: str, start: date | None = None, end: date | None = None) -> dict:
        return call("run_rule", rule=rule, account_id=account_id, start=start, end=end)

    srv.registry = reg  # so callers can validate a report against what the MCP client saw
    return srv
