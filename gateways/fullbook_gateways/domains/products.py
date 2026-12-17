"""Products: the model portfolios, on and off the approved shelf. Read only."""

from __future__ import annotations

import json
import sqlite3
from datetime import date
from pathlib import Path
from typing import Annotated

from fastmcp import FastMCP
from pydantic import Field

from ..shapes import Envelope, Evidence, Portfolio
from ..storage import connect
from ..synth.model import Book
from ..text import money, percent, to_cents
from .common import PORTFOLIO_ID_PATTERN, READ_ONLY, NotFound, unknown

DOMAIN = "products"


def fill(conn: sqlite3.Connection, book: Book) -> None:
    conn.execute(
        """
        CREATE TABLE portfolios (
            portfolio_id TEXT PRIMARY KEY,
            position INTEGER NOT NULL,
            name TEXT NOT NULL,
            risk_band TEXT NOT NULL,
            expected_return REAL NOT NULL,
            volatility REAL NOT NULL,
            fee_pct REAL NOT NULL,
            min_investment REAL NOT NULL,
            on_shelf INTEGER NOT NULL,
            disclosures TEXT NOT NULL
        )
        """
    )
    conn.executemany(
        "INSERT INTO portfolios VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            (
                p.portfolio_id,
                position,
                p.name,
                p.risk_band,
                p.expected_return,
                p.volatility,
                p.fee_pct,
                p.min_investment,
                int(p.on_shelf),
                json.dumps(p.disclosures),
            )
            for position, p in enumerate(book.portfolios)
        ],
    )


class ProductsStore:
    def __init__(self, path: Path) -> None:
        self.path = path

    def all(self) -> list[Portfolio]:
        with connect(self.path) as conn:
            rows = conn.execute("SELECT * FROM portfolios ORDER BY position").fetchall()
        return [
            Portfolio(
                portfolio_id=r["portfolio_id"],
                name=r["name"],
                risk_band=r["risk_band"],
                expected_return=r["expected_return"],
                volatility=r["volatility"],
                fee_pct=r["fee_pct"],
                min_investment=r["min_investment"],
                on_shelf=bool(r["on_shelf"]),
                disclosures=json.loads(r["disclosures"]),
            )
            for r in rows
        ]

    def get(self, portfolio_id: str) -> Portfolio:
        for portfolio in self.all():
            if portfolio.portfolio_id == portfolio_id:
                return portfolio
        raise NotFound(portfolio_id)


def _evidence(portfolio: Portfolio, as_of: date) -> Evidence:
    shelf = "On the approved shelf" if portfolio.on_shelf else "Not on the approved shelf"
    return Evidence(
        ref=f"products:portfolio:{portfolio.portfolio_id}",
        label=f"Portfolio: {portfolio.name} ({portfolio.portfolio_id})",
        value=(
            f"{shelf}. Risk band {portfolio.risk_band}. "
            f"Expected return {percent(portfolio.expected_return)} a year, "
            f"volatility {percent(portfolio.volatility)}, fee {percent(portfolio.fee_pct, 2)} a year, "
            f"minimum {money(to_cents(portfolio.min_investment))}."
        ),
        source=DOMAIN,
        as_of=as_of,
    )


def build_server(store: ProductsStore, as_of: date) -> FastMCP:
    mcp = FastMCP(
        "Harbourline product shelf",
        instructions=(
            "Read-only list of model portfolios at a fictional bank. `on_shelf` says whether a portfolio "
            "is approved for recommendation. Expected returns are planning assumptions."
        ),
    )

    @mcp.tool(annotations=READ_ONLY)
    def list_portfolios() -> Envelope[list[Portfolio]]:
        """List every model portfolio with risk band, expected return, fee and whether it is on the approved shelf."""
        portfolios = store.all()
        return Envelope[list[Portfolio]](data=portfolios, evidence=[_evidence(p, as_of) for p in portfolios])

    @mcp.tool(annotations=READ_ONLY)
    def get_portfolio(
        portfolio_id: Annotated[
            str, Field(pattern=PORTFOLIO_ID_PATTERN, description="Portfolio id, for example MP-BAL.")
        ],
    ) -> Envelope[Portfolio]:
        """Get one model portfolio: risk band, expected return, volatility, fee, minimum, shelf status and disclosures."""
        try:
            portfolio = store.get(portfolio_id)
        except NotFound:
            raise unknown("portfolio", portfolio_id, DOMAIN) from None
        return Envelope[Portfolio](data=portfolio, evidence=[_evidence(portfolio, as_of)])

    return mcp
