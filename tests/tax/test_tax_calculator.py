"""The independent calculator against the agreed examples and the app (issue #28)."""

from __future__ import annotations

import ast
import json
import os
import random
import shutil
from datetime import date, timedelta
from decimal import ROUND_FLOOR, Decimal
from pathlib import Path

import pytest

from tests.support.independent_tax_calculator import calculate, money
from tests.tax.test_tax_cases import (
    _canonical_totals,
    _rows_diff,
    _totals_diff,
    fixture_files,
    load_case_file,
    observe_app,
)

ROOT = Path(__file__).resolve().parents[2]
CALCULATOR = Path(__file__).resolve().parents[1] / "support" / "independent_tax_calculator.py"
SEEDS = int(os.environ.get("TAX_CALCULATOR_SEEDS", "100"))
TOTAL_KEYS = [
    "ltcg_112a",
    "stcg_111a",
    "ltcg_112",
    "slab_gains",
    "speculative",
    "exemption_used",
    "exemption_left",
    "loss_carried_forward",
    "estimated_tax",
    "units_held",
    "cost_held",
]


def test_calculator_imports_nothing_from_chavanni() -> None:
    tree = ast.parse(CALCULATOR.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert not alias.name.split(".")[0] == "chavanni", alias.name
                assert not alias.name.startswith("chavanni."), alias.name
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            assert module.split(".")[0] != "chavanni", module
            assert node.level == 0, "no relative imports in the standalone calculator"


@pytest.mark.parametrize("path", fixture_files(), ids=lambda p: p.stem)
def test_calculator_matches_agreed_examples(path: Path) -> None:
    case = load_case_file(path)
    result = calculate(case["inputs"], case["financial_year"])
    row_diff = _rows_diff(case["id"], case["expected"].get("rows", []), result["rows"])
    assert row_diff is None, row_diff
    expected_totals = case["expected"].get("totals", {})
    actual_totals = _canonical_totals(result["totals"], expected_totals)
    total_diff = _totals_diff(case["id"], expected_totals, actual_totals)
    assert total_diff is None, total_diff


# ----------------------------------------------------------------------------------------------
# Random portfolios: generator shared by the app comparison and the invariant tests
# ----------------------------------------------------------------------------------------------


def _rand_money(rng: random.Random, low: int, high: int) -> str:
    cents = rng.randint(low * 100, high * 100)
    return f"{cents / 100:.2f}"


def _sale_dates(rng: random.Random, fy: str) -> list[str]:
    if fy == "2018-19":
        choices = ["2018-05-15", "2018-09-10", "2018-12-20", "2019-02-15"]
    elif fy == "2022-23":
        choices = ["2022-06-10", "2022-10-15", "2023-01-20", "2023-03-10"]
    elif fy == "2023-24":
        choices = ["2023-06-15", "2023-10-10", "2024-01-15", "2024-03-20"]
    elif fy == "2024-25":
        choices = [
            "2024-07-22",
            "2024-07-23",
            "2024-09-10",
            "2024-12-15",
            "2025-02-20",
        ]
    elif fy == "2025-26":
        choices = ["2025-05-10", "2025-08-15", "2025-11-20", "2026-01-15", "2026-03-20"]
    else:
        choices = ["2026-05-10", "2026-07-15", "2026-09-20", "2026-10-05"]
    return sorted(rng.sample(choices, rng.randint(1, min(3, len(choices)))))


def _make_undated_case(seed: int) -> dict:
    """One dated purchase, undated statement units and several sales (issue #28 review B)."""
    rng = random.Random(seed)
    pan = "ABCDE1234F"
    account_id = "demat"
    undated = Decimal(rng.randint(5, 15))
    sale_units = [undated + Decimal(rng.randint(1, 25)) for _ in range(3)]
    buy_units = sum(sale_units, Decimal("0")) + Decimal(rng.randint(10, 50))
    buy_date = date(2022, 1, 10) + timedelta(days=rng.randint(0, 700))
    buy_price = Decimal(_rand_money(rng, 100, 1500))
    account = {
        "id": account_id,
        "pan": pan,
        "kind": "demat",
        "institution": "CDSL",
        "number": "1201",
    }
    instrument = {
        "id": "INST",
        "kind": "equity",
        "name": f"Undated Shares {seed} Ltd",
        "isin": f"INE{seed % 10000:04d}01010",
        "facts": {"listed": True},
    }
    txs: list[dict] = [
        {
            "id": "b1",
            "date": buy_date.isoformat(),
            "account": account_id,
            "instrument": "INST",
            "type": "BUY",
            "units": str(buy_units),
            "amount": f"{buy_units * buy_price:.2f}",
            "charges": "0.00",
            "stt": _rand_money(rng, 0, 5),
            "facts": {},
        },
        {
            "id": "ob",
            "date": "2024-05-01",
            "account": account_id,
            "instrument": "INST",
            "type": "OPENING_BALANCE",
            "units": str(undated),
            "amount": "0.00",
            "charges": "0.00",
            "stt": "0.00",
            "facts": {
                "cost_known": False,
                "acquired_known": False,
                "acquired_on": None,
            },
        },
    ]
    for idx, (day, units) in enumerate(
        zip(("2025-06-10", "2025-09-15", "2025-12-10"), sale_units, strict=True), start=1
    ):
        price = Decimal(_rand_money(rng, 100, 2000))
        txs.append(
            {
                "id": f"s{idx}",
                "date": day,
                "account": account_id,
                "instrument": "INST",
                "type": "SELL",
                "units": str(units),
                "amount": f"{units * price:.2f}",
                "charges": "0.00",
                "stt": _rand_money(rng, 0, 5),
                "facts": {},
            }
        )
    return {
        "id": f"random-undated-{seed}",
        "title": f"Random undated-units sales {seed}",
        "rules": ["section-112a-exemption"],
        "financial_year": "2025-26",
        "inputs": {
            "people": [{"pan": pan, "name": "Random Person"}],
            "accounts": [account],
            "instruments": [instrument],
            "transactions": txs,
            "corporate_actions": [],
        },
        "expected": {"rows": [], "totals": {}},
    }


def _make_moved_gold_case(seed: int) -> dict:
    """A gold ETF bought in one demat, moved to another and sold 12-24 months later."""
    rng = random.Random(seed)
    pan = "ABCDE1234F"
    buy_date = date(2023, 7, 1) + timedelta(days=rng.randint(0, 300))
    out_date = buy_date + timedelta(days=25)
    in_date = buy_date + timedelta(days=26)
    sale_date = date(2025, 6, 15)
    units = Decimal(rng.randint(50, 300))
    buy_price = Decimal(_rand_money(rng, 100, 5000))
    sale_price = Decimal(_rand_money(rng, 100, 6000))
    return {
        "id": f"random-moved-gold-{seed}",
        "title": f"Random moved gold ETF {seed}",
        "rules": ["holding-periods", "corporate-actions-and-transfers"],
        "financial_year": "2025-26",
        "inputs": {
            "people": [{"pan": pan, "name": "Random Person"}],
            "accounts": [
                {
                    "id": "demat_a",
                    "pan": pan,
                    "kind": "demat",
                    "institution": "CDSL",
                    "number": "1201",
                },
                {
                    "id": "demat_b",
                    "pan": pan,
                    "kind": "demat",
                    "institution": "NSDL",
                    "number": "1202",
                },
            ],
            "instruments": [
                {
                    "id": "GOLDETF",
                    "kind": "etf",
                    "name": f"Moved Gold ETF {seed}",
                    "isin": f"INF{seed % 10000:04d}01010",
                    "facts": {
                        "listed": True,
                        "amfi_category": "Other Scheme - Gold ETF",
                    },
                }
            ],
            "transactions": [
                {
                    "id": "t1",
                    "date": buy_date.isoformat(),
                    "account": "demat_a",
                    "instrument": "GOLDETF",
                    "type": "BUY",
                    "units": str(units),
                    "amount": f"{units * buy_price:.2f}",
                    "charges": _rand_money(rng, 0, 80),
                    "stt": _rand_money(rng, 0, 5),
                    "facts": {},
                },
                {
                    "id": "t2",
                    "date": out_date.isoformat(),
                    "account": "demat_a",
                    "instrument": "GOLDETF",
                    "type": "TRANSFER_OUT",
                    "units": str(units),
                    "amount": "0.00",
                    "charges": "0.00",
                    "stt": "0.00",
                    "facts": {},
                },
                {
                    "id": "t3",
                    "date": in_date.isoformat(),
                    "account": "demat_b",
                    "instrument": "GOLDETF",
                    "type": "TRANSFER_IN",
                    "units": str(units),
                    "amount": "0.00",
                    "charges": "0.00",
                    "stt": "0.00",
                    "facts": {},
                },
                {
                    "id": "t4",
                    "date": sale_date.isoformat(),
                    "account": "demat_b",
                    "instrument": "GOLDETF",
                    "type": "SELL",
                    "units": str(units),
                    "amount": f"{units * sale_price:.2f}",
                    "charges": _rand_money(rng, 0, 80),
                    "stt": _rand_money(rng, 0, 5),
                    "facts": {},
                },
            ],
            "corporate_actions": [],
        },
        "expected": {"rows": [], "totals": {}},
    }


def _make_multi_instrument_pan_case(seed: int) -> dict:
    """Two PANs and multiple instruments with cross-section gains and losses."""
    rng = random.Random(seed)
    pan_a, pan_b = "ABCDE1234F", "FGHIJ5678K"
    fy = rng.choice(["2022-23", "2023-24", "2024-25", "2025-26"])
    fy_start = int(fy.split("-")[0])
    sale_d1 = date(fy_start, 8, 15).isoformat()
    sale_d2 = date(fy_start, 11, 20).isoformat()
    eq_buy_lt = date(fy_start - 2, 5, 10).isoformat()
    eq_buy_st = date(fy_start, 4, 10).isoformat()
    gold_buy = date(fy_start - 4, 3, 10).isoformat()
    u1, u2, u3 = Decimal(rng.randint(20, 80)), Decimal(rng.randint(20, 80)), Decimal(rng.randint(15, 60))
    p1 = Decimal(_rand_money(rng, 200, 600))
    p2 = Decimal(_rand_money(rng, 200, 600))
    p3 = Decimal(_rand_money(rng, 400, 900))
    # Mix gains and losses across 112A, 111A and 112 so set-off and per-PAN exemption are exercised.
    s1_mult = Decimal("1.45") if seed % 2 == 0 else Decimal("0.70")
    s2_mult = Decimal("0.75") if seed % 2 == 0 else Decimal("1.35")
    s3_mult = Decimal("1.40") if seed % 3 != 0 else Decimal("0.80")
    return {
        "id": f"random-multi-{seed}",
        "title": f"Random multi-instrument multi-PAN {seed}",
        "rules": ["section-112a-exemption", "capital-loss-set-off"],
        "financial_year": fy,
        "inputs": {
            "people": [
                {"pan": pan_a, "name": "Person A"},
                {"pan": pan_b, "name": "Person B"},
            ],
            "accounts": [
                {"id": "demat_a", "pan": pan_a, "kind": "demat", "institution": "CDSL", "number": "1201"},
                {"id": "folio_a", "pan": pan_a, "kind": "mf_folio", "institution": "Example AMC", "number": "3001"},
                {"id": "demat_b", "pan": pan_b, "kind": "demat", "institution": "NSDL", "number": "1202"},
            ],
            "instruments": [
                {
                    "id": "EQ1",
                    "kind": "equity",
                    "name": f"Multi Equity {seed} Ltd",
                    "isin": f"INE{seed % 10000:04d}01011",
                    "facts": {"listed": True},
                },
                {
                    "id": "GOLDFOF",
                    "kind": "mutual_fund",
                    "name": f"Multi Gold Fund {seed}",
                    "isin": f"INF{seed % 10000:04d}01012",
                    "facts": {"listed": False, "fund_class": "other", "amfi_category": "FoF Domestic"},
                },
            ],
            "transactions": [
                {
                    "id": "a_b1",
                    "date": eq_buy_lt,
                    "account": "demat_a",
                    "instrument": "EQ1",
                    "type": "BUY",
                    "units": str(u1),
                    "amount": f"{u1 * p1:.2f}",
                    "charges": "10.00",
                    "stt": "5.00",
                    "facts": {},
                },
                {
                    "id": "a_b2",
                    "date": eq_buy_st,
                    "account": "demat_a",
                    "instrument": "EQ1",
                    "type": "BUY",
                    "units": str(u2),
                    "amount": f"{u2 * p2:.2f}",
                    "charges": "10.00",
                    "stt": "5.00",
                    "facts": {},
                },
                {
                    "id": "a_s1",
                    "date": sale_d1,
                    "account": "demat_a",
                    "instrument": "EQ1",
                    "type": "SELL",
                    "units": str(u1 + u2 // 2),
                    "amount": f"{(u1 + u2 // 2) * p1 * s1_mult:.2f}",
                    "charges": "15.00",
                    "stt": "5.00",
                    "facts": {},
                },
                {
                    "id": "a_g1",
                    "date": gold_buy,
                    "account": "folio_a",
                    "instrument": "GOLDFOF",
                    "type": "BUY",
                    "units": str(u3),
                    "amount": f"{u3 * p3:.2f}",
                    "charges": "0.00",
                    "stt": "0.00",
                    "facts": {},
                },
                {
                    "id": "a_gs1",
                    "date": sale_d2,
                    "account": "folio_a",
                    "instrument": "GOLDFOF",
                    "type": "REDEMPTION",
                    "units": str(u3),
                    "amount": f"{u3 * p3 * s3_mult:.2f}",
                    "charges": "0.00",
                    "stt": "0.00",
                    "facts": {},
                },
                {
                    "id": "b_b1",
                    "date": eq_buy_lt,
                    "account": "demat_b",
                    "instrument": "EQ1",
                    "type": "BUY",
                    "units": str(u1),
                    "amount": f"{u1 * p2:.2f}",
                    "charges": "10.00",
                    "stt": "5.00",
                    "facts": {},
                },
                {
                    "id": "b_s1",
                    "date": sale_d1,
                    "account": "demat_b",
                    "instrument": "EQ1",
                    "type": "SELL",
                    "units": str(u1),
                    "amount": f"{u1 * p2 * s2_mult:.2f}",
                    "charges": "10.00",
                    "stt": "5.00",
                    "facts": {},
                },
            ],
            "corporate_actions": [],
        },
        "expected": {"rows": [], "totals": {}},
    }


def _make_merger_demerger_case(seed: int) -> dict:
    """Equity merger or demerger (including fractional whole-share rounding ratios)."""
    rng = random.Random(seed)
    pan = "ABCDE1234F"
    is_merger = seed % 2 == 0
    units_1 = Decimal(rng.randint(25, 100))
    units_2 = Decimal(rng.randint(25, 100))
    total_units = units_1 + units_2
    ratio = rng.choice(["1:1", "1:2", "1:3", "2:3"])
    num, den = (Decimal(x) for x in ratio.split(":"))
    credited = (total_units * num / den).to_integral_value(rounding=ROUND_FLOOR)
    p1 = Decimal(_rand_money(rng, 100, 400))
    p2 = Decimal(_rand_money(rng, 100, 400))
    sale_p = Decimal(_rand_money(rng, 150, 700))
    sell_new = Decimal(rng.randint(1, int(credited)))
    txs: list[dict] = [
        {
            "id": "b1",
            "date": "2022-05-10",
            "account": "demat",
            "instrument": "OLDCO",
            "type": "BUY",
            "units": str(units_1),
            "amount": f"{units_1 * p1:.2f}",
            "charges": "10.00",
            "stt": "5.00",
            "facts": {},
        },
        {
            "id": "b2",
            "date": "2023-08-15",
            "account": "demat",
            "instrument": "OLDCO",
            "type": "BUY",
            "units": str(units_2),
            "amount": f"{units_2 * p2:.2f}",
            "charges": "10.00",
            "stt": "5.00",
            "facts": {},
        },
        {
            "id": "s1",
            "date": "2025-07-10",
            "account": "demat",
            "instrument": "NEWCO",
            "type": "SELL",
            "units": str(sell_new),
            "amount": f"{sell_new * sale_p:.2f}",
            "charges": "15.00",
            "stt": "5.00",
            "facts": {},
        },
    ]
    if not is_merger:
        sell_old = Decimal(rng.randint(1, int(total_units)))
        txs.append(
            {
                "id": "s2",
                "date": "2025-09-10",
                "account": "demat",
                "instrument": "OLDCO",
                "type": "SELL",
                "units": str(sell_old),
                "amount": f"{sell_old * sale_p:.2f}",
                "charges": "15.00",
                "stt": "5.00",
                "facts": {},
            }
        )
    action = {
        "id": "c1",
        "instrument": "OLDCO",
        "kind": "MERGER" if is_merger else "DEMERGER",
        "ex_date": "2024-06-15",
        "record_date": None,
        "allotment_date": None,
        "ratio": ratio,
        "resulting_instrument": "NEWCO",
        "cost_share_percent": None if is_merger else str(rng.choice([25, 30, 40])),
    }
    return {
        "id": f"random-{'merger' if is_merger else 'demerger'}-{seed}",
        "title": f"Random {'merger' if is_merger else 'demerger'} {seed}",
        "rules": ["corporate-actions-and-transfers", "holding-periods"],
        "financial_year": "2025-26",
        "inputs": {
            "people": [{"pan": pan, "name": "Random Person"}],
            "accounts": [
                {"id": "demat", "pan": pan, "kind": "demat", "institution": "CDSL", "number": "1201"}
            ],
            "instruments": [
                {
                    "id": "OLDCO",
                    "kind": "equity",
                    "name": f"Old Corp {seed} Ltd",
                    "isin": f"INE{seed % 10000:04d}01021",
                    "facts": {"listed": True},
                },
                {
                    "id": "NEWCO",
                    "kind": "equity",
                    "name": f"New Corp {seed} Ltd",
                    "isin": f"INE{seed % 10000:04d}01022",
                    "facts": {"listed": True},
                },
            ],
            "transactions": txs,
            "corporate_actions": [action],
        },
        "expected": {"rows": [], "totals": {}},
    }


def make_random_case(seed: int) -> dict:
    """A valid equity/fund portfolio with FIFO lots, rates, losses and sometimes an action."""
    if seed % 7 == 3:
        return _make_multi_instrument_pan_case(seed)
    if seed % 7 == 4:
        return _make_merger_demerger_case(seed)
    if seed % 7 == 5:
        return _make_undated_case(seed)
    if seed % 7 == 6:
        return _make_moved_gold_case(seed)
    rng = random.Random(seed)
    pan = "ABCDE1234F"
    kind = rng.choice(["equity", "equity", "equity", "etf", "mutual_fund"])
    account_id = "demat" if kind in ("equity", "etf") else "folio"
    account = {
        "id": account_id,
        "pan": pan,
        "kind": "demat" if kind == "demat" else ("mf_folio" if kind == "mutual_fund" else "demat"),
        "institution": "CDSL" if kind != "mutual_fund" else "Example AMC",
        "number": "1201" if kind != "mutual_fund" else "3001",
    }
    facts: dict[str, object] = {"listed": kind != "mutual_fund"}
    if kind in ("etf", "mutual_fund"):
        facts["fund_class"] = "equity_oriented"
        facts["amfi_category"] = (
            "Equity Scheme - Large Cap Fund"
            if kind == "mutual_fund"
            else "Exchange Traded Funds (ETFs) - Equity ETF"
        )
    if rng.random() < 0.2:
        facts["fmv_31_jan_2018"] = _rand_money(rng, 100, 500)
    instrument = {
        "id": "INST",
        "kind": kind,
        "name": f"Random {kind.title()} {seed} Ltd",
        "isin": f"INE{seed % 10000:04d}01010" if kind != "mutual_fund" else f"INF{seed % 10000:04d}01010",
        "facts": facts,
    }
    fy = rng.choice(["2018-19", "2022-23", "2023-24", "2024-25", "2025-26", "2026-27"])
    sales_dates = _sale_dates(rng, fy)
    fy_start = int(fy.split("-")[0])
    # Buys are before the sales, some before 1 Feb 2018 so the 31-Jan-2018 value can apply.
    buy_dates: list[str] = []
    if rng.random() < 0.25 or fy == "2018-19":
        buy_dates.append("2017-06-01")
    early_start = date(max(2016, fy_start - 3), 1, 10)
    early_end = date(fy_start, 3, 31)
    span = (early_end - early_start).days
    for _ in range(rng.randint(2, 4)):
        buy_dates.append((early_start + timedelta(days=rng.randint(0, span))).isoformat())
    buy_dates = sorted(set(buy_dates))
    txs: list[dict] = []
    total_bought = Decimal("0")
    for idx, d in enumerate(buy_dates):
        units = Decimal(rng.randint(10, 200))
        price = Decimal(_rand_money(rng, 20, 1500))
        amount = units * price
        total_bought += units
        txs.append(
            {
                "id": f"b{idx + 1}",
                "date": d,
                "account": account_id,
                "instrument": "INST",
                "type": "BUY",
                "units": str(units),
                "amount": f"{amount:.2f}",
                "charges": _rand_money(rng, 0, 40),
                "stt": _rand_money(rng, 0, 5),
                "facts": {},
            }
        )
    actions: list[dict] = []
    held_after = total_bought
    if rng.random() < 0.25:
        ex = date(2024, 6, 1) if fy in ("2024-25", "2025-26", "2026-27") else date(2023, 6, 1)
        if all(date.fromisoformat(d) < ex for d in buy_dates) and date.fromisoformat(sales_dates[0]) > ex:
            ratio = rng.choice(["2:1", "1:2"])
            num, den = (Decimal(x) for x in ratio.split(":"))
            actions.append(
                {
                    "id": "c1",
                    "instrument": "INST",
                    "kind": "SPLIT",
                    "ex_date": ex.isoformat(),
                    "record_date": None,
                    "allotment_date": None,
                    "ratio": ratio,
                    "resulting_instrument": None,
                    "cost_share_percent": None,
                }
            )
            held_after = held_after * num / den
            if kind in ("equity", "etf"):
                held_after = held_after.to_integral_value(rounding=ROUND_FLOOR)
    elif rng.random() < 0.25:
        ex = date(2024, 6, 1) if fy in ("2024-25", "2025-26", "2026-27") else date(2023, 6, 1)
        if all(date.fromisoformat(d) < ex for d in buy_dates) and date.fromisoformat(sales_dates[0]) > ex + timedelta(days=5):
            ratio = rng.choice(["1:2", "1:1"])
            num, den = (Decimal(x) for x in ratio.split(":"))
            bonus = held_after * num / den
            if kind in ("equity", "etf"):
                bonus = bonus.to_integral_value(rounding=ROUND_FLOOR)
            held_after += bonus
            actions.append(
                {
                    "id": "c1",
                    "instrument": "INST",
                    "kind": "BONUS",
                    "ex_date": ex.isoformat(),
                    "record_date": None,
                    "allotment_date": (ex + timedelta(days=4)).isoformat(),
                    "ratio": ratio,
                    "resulting_instrument": None,
                    "cost_share_percent": None,
                }
            )
    # Same-day speculative pair in some seeds.
    if rng.random() < 0.25 and date.fromisoformat(sales_dates[0]) > date(2024, 6, 1):
        day = (date.fromisoformat(sales_dates[0]) - timedelta(days=1)).isoformat()
        units = Decimal(rng.randint(1, 5))
        price = Decimal(_rand_money(rng, 20, 1500))
        txs.append(
            {
                "id": "sb",
                "date": day,
                "account": account_id,
                "instrument": "INST",
                "type": "BUY",
                "units": str(units),
                "amount": f"{units * price:.2f}",
                "charges": _rand_money(rng, 0, 10),
                "stt": _rand_money(rng, 0, 2),
                "facts": {},
            }
        )
        txs.append(
            {
                "id": "ss",
                "date": day,
                "account": account_id,
                "instrument": "INST",
                "type": "SELL",
                "units": str(units),
                "amount": f"{units * price * Decimal('1.02'):.2f}",
                "charges": _rand_money(rng, 0, 10),
                "stt": _rand_money(rng, 0, 2),
                "facts": {},
            }
        )
    sale_budget = held_after
    for idx, d in enumerate(sales_dates):
        if sale_budget <= Decimal("1"):
            break
        # Keep at least one unit for a later sale; the last sale may sell all that is left.
        max_units = int(sale_budget) if idx == len(sales_dates) - 1 else max(1, int(sale_budget) // 2)
        units = Decimal(rng.randint(1, max_units))
        sale_budget -= units
        price = Decimal(_rand_money(rng, 10, 1800))
        txs.append(
            {
                "id": f"s{idx + 1}",
                "date": d,
                "account": account_id,
                "instrument": "INST",
                "type": "SELL",
                "units": str(units),
                "amount": f"{units * price:.2f}",
                "charges": _rand_money(rng, 0, 40),
                "stt": _rand_money(rng, 0, 5),
                "facts": {},
            }
        )
    return {
        "id": f"random-{seed}",
        "title": f"Random portfolio {seed}",
        "rules": ["section-112a-exemption"],
        "financial_year": fy,
        "inputs": {
            "people": [{"pan": pan, "name": "Random Person"}],
            "accounts": [account],
            "instruments": [instrument],
            "transactions": txs,
            "corporate_actions": actions,
        },
        "expected": {"rows": [], "totals": {}},
    }


def test_calculator_matches_app_over_generated_portfolios(tmp_path: Path) -> None:
    for seed in range(SEEDS):
        case = make_random_case(seed)
        calc = calculate(case["inputs"], case["financial_year"])
        work = tmp_path / f"seed_{seed}"
        observed = observe_app(case, work, totals_keys=TOTAL_KEYS)
        shutil.rmtree(work, ignore_errors=True)
        row_diff = _rows_diff(case["id"], calc["rows"], observed["rows"])
        assert row_diff is None, f"seed {seed}\n{row_diff}\ninputs: {json.dumps(case['inputs'])}"
        expected_totals = {k: calc["totals"][k] for k in TOTAL_KEYS}
        actual_totals = _canonical_totals(observed["totals"], expected_totals)
        total_diff = _totals_diff(f"seed {seed}", expected_totals, actual_totals)
        assert total_diff is None, f"seed {seed}\n{total_diff}\ninputs: {json.dumps(case['inputs'])}"


# ----------------------------------------------------------------------------------------------
# Invariants that must hold for any portfolio
# ----------------------------------------------------------------------------------------------


def _simple_case(seed: int) -> dict:
    """A buys/sells-only equity portfolio with no corporate actions or grandfathering."""
    rng = random.Random(seed)
    pan = "ABCDE1234F"
    instrument = {
        "id": "INST",
        "kind": "equity",
        "name": f"Invariant Shares {seed} Ltd",
        "isin": f"INE{seed % 10000:04d}01010",
        "facts": {"listed": True},
    }
    account = {
        "id": "demat",
        "pan": pan,
        "kind": "demat",
        "institution": "CDSL",
        "number": "1201",
    }
    txs = []
    total_buy_units = Decimal("0")
    n = 0
    for i in range(rng.randint(2, 4)):
        n += 1
        units = Decimal(rng.randint(10, 100))
        price = Decimal(_rand_money(rng, 10, 500))
        total_buy_units += units
        txs.append(
            {
                "id": f"b{i}",
                "date": f"2023-{rng.randint(1, 9):02d}-{rng.randint(1, 28):02d}",
                "account": "demat",
                "instrument": "INST",
                "type": "BUY",
                "units": str(units),
                "amount": f"{units * price:.2f}",
                "charges": _rand_money(rng, 0, 20),
                "stt": _rand_money(rng, 0, 3),
                "facts": {},
            }
        )
    remaining = total_buy_units
    sells = rng.randint(1, 3)
    for i in range(sells):
        if remaining <= 0:
            break
        units = Decimal(rng.randint(1, int(remaining)))
        remaining -= units
        price = Decimal(_rand_money(rng, 10, 700))
        txs.append(
            {
                "id": f"s{i}",
                "date": f"2025-{rng.randint(4, 12):02d}-{rng.randint(1, 28):02d}",
                "account": "demat",
                "instrument": "INST",
                "type": "SELL",
                "units": str(units),
                "amount": f"{units * price:.2f}",
                "charges": _rand_money(rng, 0, 20),
                "stt": _rand_money(rng, 0, 3),
                "facts": {},
            }
        )
    return {
        "id": f"invariant-{seed}",
        "title": f"Invariant {seed}",
        "rules": ["section-112a-exemption"],
        "financial_year": "2025-26",
        "inputs": {
            "people": [{"pan": pan, "name": "Random Person"}],
            "accounts": [account],
            "instruments": [instrument],
            "transactions": sorted(txs, key=lambda t: (t["date"], t["id"])),
            "corporate_actions": [],
        },
        "expected": {"rows": [], "totals": {}},
    }


def test_random_portfolios_conserve_units_and_cost(tmp_path: Path) -> None:
    from chavanni.core.ledger.engine import replay_lots
    from chavanni.core.tax.gains import realized_gains
    from tests.tax.test_tax_cases import load_case

    for seed in range(25):
        case = _simple_case(seed)
        loaded = load_case(case, tmp_path / f"seed_{seed}")
        try:
            rep = replay_lots(loaded.ledger)
            report = realized_gains(loaded.ledger, "2025-26", "ABCDE1234F", replay=loaded.replay)
            bought_units = sum(
                (
                    Decimal(t["units"])
                    for t in case["inputs"]["transactions"]
                    if t["type"] == "BUY"
                ),
                Decimal("0"),
            )
            sold_units = sum((r.units for r in report.rows), Decimal("0")) + sum(
                (r.units for r in report.speculative_rows), Decimal("0")
            )
            held_units = sum((lot.remaining_units for lot in rep.open_lots), Decimal("0"))
            assert sold_units + held_units == bought_units, seed
            spent = sum(
                (
                    Decimal(t["amount"]) + Decimal(t["charges"])
                    for t in case["inputs"]["transactions"]
                    if t["type"] == "BUY"
                ),
                Decimal("0"),
            )
            closed_cost = sum((r.cost_of_acquisition for r in report.rows), Decimal("0")) + sum(
                (r.buy_amount + r.buy_fees for r in report.speculative_rows), Decimal("0")
            )
            held_cost = sum((lot.cost_with_fees for lot in rep.open_lots), Decimal("0"))
            assert abs(closed_cost + held_cost - spent) <= Decimal("0.05"), (
                seed,
                closed_cost,
                held_cost,
                spent,
            )
            # The independent calculator gives the same conservation.
            calc = calculate(case["inputs"], case["financial_year"])
            calc_sold = sum(
                (
                    Decimal(r["units"])
                    for r in calc["rows"]
                    if r["term"] != "UNKNOWN"
                ),
                Decimal("0"),
            )
            assert calc_sold + Decimal(calc["totals"]["units_held"]) == bought_units, seed
        finally:
            loaded.conn.close()


def test_random_rows_add_up_to_totals_and_calculator(tmp_path: Path) -> None:
    from chavanni.core.tax.gains import realized_gains
    from tests.tax.test_tax_cases import load_case

    for seed in range(40):
        case = make_random_case(seed)
        loaded = load_case(case, tmp_path / f"seed_{seed}")
        try:
            for person in case["inputs"]["people"]:
                pan = str(person["pan"]).upper()
                rep = realized_gains(
                    loaded.ledger, case["financial_year"], pan, replay=loaded.replay
                )
                section_sums = {
                    "112A": Decimal("0"),
                    "111A": Decimal("0"),
                    "112": Decimal("0"),
                    "SLAB": Decimal("0"),
                }
                for row in rep.rows:
                    key = "SLAB" if row.section in ("SLAB", "50AA") else row.section
                    section_sums[key] += row.gain
                assert section_sums["112A"] == rep.ltcg_112a_gain, (seed, pan)
                assert section_sums["111A"] == rep.stcg_111a_gain, (seed, pan)
                assert section_sums["112"] == rep.ltcg_112_gain, (seed, pan)
                assert section_sums["SLAB"] == rep.stcg_slab_gain, (seed, pan)
                assert sum((r.gain for r in rep.speculative_rows), Decimal("0")) == rep.speculative_gain, (seed, pan)
                assert rep.ltcg_112a_exemption_used <= rep.ltcg_112a_exemption_limit, (seed, pan)
            calc = calculate(case["inputs"], case["financial_year"])
            calc_sections = {
                "112A": Decimal("0"),
                "111A": Decimal("0"),
                "112": Decimal("0"),
                "SLAB": Decimal("0"),
            }
            for row in calc["rows"]:
                if row["section"] in calc_sections:
                    calc_sections[row["section"]] += Decimal(str(row["gain"]))
            assert calc_sections["112A"] == Decimal(str(calc["totals"]["ltcg_112a"])), seed
            assert calc_sections["111A"] == Decimal(str(calc["totals"]["stcg_111a"])), seed
            assert calc_sections["112"] == Decimal(str(calc["totals"]["ltcg_112"])), seed
            assert calc_sections["SLAB"] == Decimal(str(calc["totals"]["slab_gains"])), seed
        finally:
            loaded.conn.close()


def test_import_order_does_not_change_the_tax_result(tmp_path: Path) -> None:
    from chavanni.core.config import Config
    from chavanni.core.db.connect import connect_rw, write_tx
    from chavanni.core.db.migrate import migrate
    from chavanni.core.ingest.pipeline import commit_import, preview_import
    from chavanni.core.ledger.engine import load_ledger
    from chavanni.core.tax.gains import realized_gains

    def make_csv(name: str, rows: list[tuple[str, str, str, str]]) -> bytes:
        lines = ["account,pan,kind,isin,name,event_type,trade_date,quantity,price,amount,fees"]
        for etype, d, units, amount in rows:
            price = Decimal(amount) / Decimal(units)
            lines.append(
                f"ACC1,ABCDE1234F,equity,INE200A01011,Order Test Ltd,{etype},{d},{units},{price:.2f},{amount},0.00"
            )
        return ("\n".join(lines) + "\n").encode()

    runs = 0

    def run_order(order: list[bytes]) -> tuple[list[tuple], tuple]:
        nonlocal runs
        runs += 1
        cfg = Config.load(
            data_dir=tmp_path / f"order-{runs}" / "data",
            config_dir=tmp_path / f"order-{runs}" / "cfg",
        )
        cfg.ensure_dirs()
        migrate(cfg.db_path)
        conn = connect_rw(cfg.db_path)
        try:
            with write_tx(conn):
                conn.execute(
                    "INSERT INTO pans (pan, label, is_primary, created_at) VALUES ('ABCDE1234F', 'Person', 1, '2026-01-01')"
                )
            for idx, raw in enumerate(order):
                prev = preview_import(conn, raw, f"order-{idx}.csv")
                commit_import(
                    conn,
                    cfg,
                    prev,
                    raw,
                    pan_confirmations={u.account_key: "ABCDE1234F" for u in prev.unconfirmed_accounts},
                )
            ledger = load_ledger(conn, as_of=date(2026, 12, 18))
            rep = realized_gains(ledger, "2025-26", "ABCDE1234F")
            rows = sorted(
                (
                    r.sell_date.isoformat(),
                    r.acq_date.isoformat(),
                    str(r.units),
                    str(r.cost_of_acquisition),
                    str(r.sale_consideration),
                    str(r.gain),
                    r.term,
                    r.section,
                    str(r.tax_rate_pct),
                    r.rule_evidence,
                )
                for r in rep.rows
            )
            totals = (
                str(rep.ltcg_112a_gain),
                str(rep.stcg_111a_gain),
                str(rep.ltcg_112_gain),
                str(rep.stcg_slab_gain),
                str(rep.ltcg_112a_exemption_used),
                str(rep.estimated_stcg_111a_tax + rep.estimated_ltcg_112a_tax + rep.estimated_ltcg_112_tax),
            )
            return rows, totals
        finally:
            conn.close()

    for seed in range(6):
        rng = random.Random(seed)
        buys: list[tuple[str, str, str, str]] = []
        for d in ["2024-05-10", "2024-06-10", "2024-07-10", "2024-08-10"]:
            units = str(rng.randint(10, 50))
            amount = f"{Decimal(units) * Decimal(_rand_money(rng, 50, 200)):.2f}"
            buys.append(("BUY", d, units, amount))
        sells = [
            ("SELL", "2025-05-10", str(rng.randint(5, 20)), ""),
            ("SELL", "2025-06-10", str(rng.randint(5, 20)), ""),
        ]
        sells = [
            (et, d, u, f"{Decimal(u) * Decimal(_rand_money(rng, 50, 250)):.2f}")
            for et, d, u, _ in sells
        ]
        # Each file has its own buys before its sale; together FIFO depends on both files.
        file_a = make_csv("a", [buys[0], buys[2], sells[0]])
        file_b = make_csv("b", [buys[1], buys[3], sells[1]])
        first = run_order([file_a, file_b])
        second = run_order([file_b, file_a])
        assert first == second, (seed, first, second)



def test_random_portfolios_include_undated_repeated_sales_and_moved_gold_etf() -> None:
    undated = make_random_case(5)
    assert undated["id"] == "random-undated-5"
    result = calculate(undated["inputs"], undated["financial_year"])
    assert any(r.get("term") == "UNKNOWN" for r in result["rows"])
    assert any(r.get("evidence") == "Verified" for r in result["rows"])
    undated_units = Decimal(
        next(t["units"] for t in undated["inputs"]["transactions"] if t["type"] == "OPENING_BALANCE")
    )
    unknown_units = sum(
        (Decimal(r["units"]) for r in result["rows"] if r.get("term") == "UNKNOWN"),
        Decimal("0"),
    )
    # Repeated sales cannot mark more units of one purchase than the undated units count.
    assert Decimal("0") < unknown_units <= undated_units

    moved = make_random_case(6)
    assert moved["id"] == "random-moved-gold-6"
    moved_result = calculate(moved["inputs"], moved["financial_year"])
    assert len(moved_result["rows"]) == 1
    row = moved_result["rows"][0]
    assert row["section"] == "112" and row["rate_percent"] == "12.5"
    assert row["evidence"] == "Unverified"


def test_money_rounds_exact_half_paisa_up_on_both_sides() -> None:
    assert money(Decimal("7.675")) == Decimal("7.68")
    assert money(Decimal("-7.675")) == Decimal("-7.68")
    assert money(Decimal("10111.565")) == Decimal("10111.57")


# ----------------------------------------------------------------------------------------------
# Side-by-side regressions for the 8 latent oracle bugs (issue #377)
# ----------------------------------------------------------------------------------------------


def _assert_oracle_matches_app(
    case: dict,
    tmp_path: Path,
    *,
    totals_keys: list[str] = TOTAL_KEYS,
) -> tuple[dict, dict]:
    calc = calculate(case["inputs"], case["financial_year"])
    observed = observe_app(case, tmp_path / case["id"], totals_keys=totals_keys)
    row_diff = _rows_diff(case["id"], calc["rows"], observed["rows"])
    assert row_diff is None, row_diff
    expected_totals = {k: calc["totals"][k] for k in totals_keys}
    actual_totals = _canonical_totals(observed["totals"], expected_totals)
    total_diff = _totals_diff(case["id"], expected_totals, actual_totals)
    assert total_diff is None, total_diff
    return calc, observed


def test_grandfathering_does_not_apply_to_stcg_or_fy_2017_18(tmp_path: Path) -> None:
    stcg_case = {
        "id": "bug1-stcg-no-grandfathering",
        "title": "STCG sale in FY 2018-19 does not use 31-Jan-2018 FMV",
        "rules": ["grandfathering-31-jan-2018"],
        "financial_year": "2018-19",
        "inputs": {
            "people": [{"pan": "ABCDE1234F", "name": "Test Person"}],
            "accounts": [
                {"id": "demat", "pan": "ABCDE1234F", "kind": "demat", "institution": "CDSL", "number": "1201"}
            ],
            "instruments": [
                {
                    "id": "GFSTCG",
                    "kind": "equity",
                    "name": "Grandfather STCG Ltd",
                    "isin": "INE000A01091",
                    "facts": {"listed": True, "fmv_31_jan_2018": "1500.00"},
                }
            ],
            "transactions": [
                {
                    "id": "t1",
                    "date": "2017-06-01",
                    "account": "demat",
                    "instrument": "GFSTCG",
                    "type": "BUY",
                    "units": "100",
                    "amount": "100000.00",
                    "charges": "0.00",
                    "stt": "0.00",
                    "facts": {},
                },
                {
                    "id": "t2",
                    "date": "2018-04-10",
                    "account": "demat",
                    "instrument": "GFSTCG",
                    "type": "SELL",
                    "units": "100",
                    "amount": "300000.00",
                    "charges": "0.00",
                    "stt": "0.00",
                    "facts": {},
                },
            ],
            "corporate_actions": [],
        },
        "expected": {"rows": [], "totals": {}},
    }
    calc, _ = _assert_oracle_matches_app(stcg_case, tmp_path)
    assert calc["rows"][0]["term"] == "STCG"
    assert calc["rows"][0]["cost"] == "100000.00"
    assert calc["totals"]["estimated_tax"] == "30000.00"

    fy1718_case = {
        **stcg_case,
        "id": "bug1-fy1718-no-grandfathering",
        "financial_year": "2017-18",
        "inputs": {
            **stcg_case["inputs"],
            "transactions": [
                {**stcg_case["inputs"]["transactions"][0], "date": "2016-01-01"},
                {**stcg_case["inputs"]["transactions"][1], "date": "2018-03-15"},
            ],
        },
    }
    calc_1718 = calculate(fy1718_case["inputs"], fy1718_case["financial_year"])
    assert calc_1718["rows"][0]["term"] == "EXEMPT"
    assert calc_1718["rows"][0]["cost"] == "100000.00"


def test_demat_sgb_issue_early_redemption_and_pre_2018_cap_and_missing_maturity(tmp_path: Path) -> None:
    demat_early = {
        "id": "bug2-demat-sgb-early-redemption",
        "title": "Primary SGB in CDSL demat redeemed early is listed LTCG s.112",
        "rules": ["sgb-redemption-exemption"],
        "financial_year": "2026-27",
        "inputs": {
            "people": [{"pan": "ABCDE1234F", "name": "Test Person"}],
            "accounts": [
                {
                    "id": "demat",
                    "pan": "ABCDE1234F",
                    "kind": "demat",
                    "institution": "CDSL",
                    "number": "1208160012345678",
                }
            ],
            "instruments": [
                {
                    "id": "SGB2021",
                    "kind": "sgb",
                    "name": "SGB 2021-22 Series I",
                    "isin": "IN0020210012",
                    "facts": {
                        "sgb_series": "2021-22 Series I",
                        "sgb_issue_date": "2021-05-25",
                        "sgb_maturity_date": "2029-05-25",
                    },
                }
            ],
            "transactions": [
                {
                    "id": "t1",
                    "date": "2021-05-25",
                    "account": "demat",
                    "instrument": "SGB2021",
                    "type": "SGB_ISSUE",
                    "units": "10",
                    "amount": "47770.00",
                    "charges": "0.00",
                    "stt": "0.00",
                    "facts": {},
                },
                {
                    "id": "t2",
                    "date": "2026-06-01",
                    "account": "demat",
                    "instrument": "SGB2021",
                    "type": "SGB_PREMATURE",
                    "units": "10",
                    "amount": "75000.00",
                    "charges": "0.00",
                    "stt": "0.00",
                    "facts": {},
                },
            ],
            "corporate_actions": [],
        },
        "expected": {"rows": [], "totals": {}},
    }
    calc, _ = _assert_oracle_matches_app(demat_early, tmp_path)
    assert (calc["rows"][0]["term"], calc["rows"][0]["section"], calc["rows"][0]["rate_percent"]) == (
        "LTCG",
        "112",
        "12.5",
    )

    pre_2018_listed_sgb = {
        "id": "bug5-listed-sgb-pre-2018-rate",
        "title": "Listed SGB redeemed before 1 Apr 2018 uses 10% s.112(1) cap",
        "rules": ["sgb-redemption-exemption"],
        "financial_year": "2017-18",
        "inputs": {
            "people": [{"pan": "ABCDE1234F", "name": "Test Person"}],
            "accounts": [
                {
                    "id": "demat",
                    "pan": "ABCDE1234F",
                    "kind": "demat",
                    "institution": "CDSL",
                    "number": "1208160012345678",
                }
            ],
            "instruments": [
                {
                    "id": "SGB2016",
                    "kind": "sgb",
                    "name": "SGB 2016-17 Series I",
                    "isin": "IN0020160012",
                    "facts": {
                        "sgb_series": "2016-17 Series I",
                        "sgb_issue_date": "2016-08-05",
                        "sgb_maturity_date": "2024-08-05",
                    },
                }
            ],
            "transactions": [
                {
                    "id": "t1",
                    "date": "2016-08-05",
                    "account": "demat",
                    "instrument": "SGB2016",
                    "type": "BUY",
                    "units": "10",
                    "amount": "31190.00",
                    "charges": "0.00",
                    "stt": "0.00",
                    "facts": {},
                },
                {
                    "id": "t2",
                    "date": "2018-03-15",
                    "account": "demat",
                    "instrument": "SGB2016",
                    "type": "REDEMPTION",
                    "units": "10",
                    "amount": "41190.00",
                    "charges": "0.00",
                    "stt": "0.00",
                    "facts": {},
                },
            ],
            "corporate_actions": [],
        },
        "expected": {"rows": [], "totals": {}},
    }
    calc_pre18, _ = _assert_oracle_matches_app(pre_2018_listed_sgb, tmp_path)
    assert (calc_pre18["rows"][0]["term"], calc_pre18["rows"][0]["section"], calc_pre18["rows"][0]["rate_percent"]) == (
        "LTCG",
        "112",
        "10",
    )

    missing_maturity = {
        "id": "bug8-sgb-missing-maturity",
        "title": "Primary SGB redeemed from Apr 2026 without maturity date is UNKNOWN",
        "rules": ["sgb-redemption-exemption"],
        "financial_year": "2026-27",
        "inputs": {
            "people": [{"pan": "ABCDE1234F", "name": "Test Person"}],
            "accounts": [
                {"id": "demat", "pan": "ABCDE1234F", "kind": "demat", "institution": "CDSL", "number": "1201"}
            ],
            "instruments": [
                {
                    "id": "SGBNOMAT",
                    "kind": "sgb",
                    "name": "SGB Missing Maturity",
                    "isin": "IN0020200012",
                    "facts": {"sgb_issue_date": "2020-04-28"},
                }
            ],
            "transactions": [
                {
                    "id": "t1",
                    "date": "2020-04-28",
                    "account": "demat",
                    "instrument": "SGBNOMAT",
                    "type": "SGB_ISSUE",
                    "units": "10",
                    "amount": "46390.00",
                    "charges": "0.00",
                    "stt": "0.00",
                    "facts": {},
                },
                {
                    "id": "t2",
                    "date": "2026-06-01",
                    "account": "demat",
                    "instrument": "SGBNOMAT",
                    "type": "SGB_MATURITY",
                    "units": "10",
                    "amount": "70000.00",
                    "charges": "0.00",
                    "stt": "0.00",
                    "facts": {},
                },
            ],
            "corporate_actions": [],
        },
        "expected": {"rows": [], "totals": {}},
    }
    calc_nomat, _ = _assert_oracle_matches_app(missing_maturity, tmp_path)
    assert calc_nomat["rows"][0]["term"] == "UNKNOWN"
    assert calc_nomat["rows"][0]["cost"] == "46390.00"
    assert calc_nomat["rows"][0]["gain"] is None


def test_etf_pre_2022_and_post_ex_date_bonus_stripping(tmp_path: Path) -> None:
    etf_pre_2022 = {
        "id": "bug3-etf-pre-2022-bonus-stripping",
        "title": "ETF units were covered by s.94(8) before FY 2022-23",
        "rules": ["bonus-stripping"],
        "financial_year": "2021-22",
        "inputs": {
            "people": [{"pan": "ABCDE1234F", "name": "Test Person"}],
            "accounts": [
                {"id": "demat", "pan": "ABCDE1234F", "kind": "demat", "institution": "CDSL", "number": "1201"}
            ],
            "instruments": [
                {
                    "id": "ETFBS",
                    "kind": "etf",
                    "name": "Pre-2022 Equity ETF",
                    "isin": "INF000A01093",
                    "facts": {"listed": True, "fund_class": "equity_oriented"},
                }
            ],
            "transactions": [
                {
                    "id": "t1",
                    "date": "2021-04-10",
                    "account": "demat",
                    "instrument": "ETFBS",
                    "type": "BUY",
                    "units": "100",
                    "amount": "100000.00",
                    "charges": "0.00",
                    "stt": "0.00",
                    "facts": {},
                },
                {
                    "id": "t2",
                    "date": "2021-08-10",
                    "account": "demat",
                    "instrument": "ETFBS",
                    "type": "SELL",
                    "units": "100",
                    "amount": "70000.00",
                    "charges": "0.00",
                    "stt": "0.00",
                    "facts": {},
                },
            ],
            "corporate_actions": [
                {
                    "id": "c1",
                    "instrument": "ETFBS",
                    "kind": "BONUS",
                    "ex_date": "2021-05-14",
                    "record_date": "2021-05-15",
                    "allotment_date": "2021-05-20",
                    "ratio": "1:1",
                    "resulting_instrument": None,
                    "cost_share_percent": None,
                }
            ],
        },
        "expected": {"rows": [], "totals": {}},
    }
    calc_etf, _ = _assert_oracle_matches_app(etf_pre_2022, tmp_path)
    assert calc_etf["rows"][0]["gain"] == "0.00"
    assert calc_etf["rows"][0]["loss_ignored"] == "30000.00"

    post_ex_lot = {
        "id": "bug4-bonus-stripping-post-ex-date",
        "title": "Lot bought on ex-date (before record date) never received bonus and loss is allowed",
        "rules": ["bonus-stripping"],
        "financial_year": "2024-25",
        "inputs": {
            "people": [{"pan": "ABCDE1234F", "name": "Test Person"}],
            "accounts": [
                {"id": "demat", "pan": "ABCDE1234F", "kind": "demat", "institution": "CDSL", "number": "1201"}
            ],
            "instruments": [
                {
                    "id": "EXDATECO",
                    "kind": "equity",
                    "name": "Ex Date Strip Ltd",
                    "isin": "INE000A01094",
                    "facts": {"listed": True},
                }
            ],
            "transactions": [
                {
                    "id": "t0",
                    "date": "2023-01-10",
                    "account": "demat",
                    "instrument": "EXDATECO",
                    "type": "BUY",
                    "units": "10",
                    "amount": "10000.00",
                    "charges": "0.00",
                    "stt": "0.00",
                    "facts": {},
                },
                {
                    "id": "t1",
                    "date": "2024-05-14",
                    "account": "demat",
                    "instrument": "EXDATECO",
                    "type": "BUY",
                    "units": "50",
                    "amount": "50000.00",
                    "charges": "0.00",
                    "stt": "0.00",
                    "facts": {},
                },
                {
                    "id": "t2",
                    "date": "2024-08-10",
                    "account": "demat",
                    "instrument": "EXDATECO",
                    "type": "SELL",
                    "units": "60",
                    "amount": "36000.00",
                    "charges": "0.00",
                    "stt": "0.00",
                    "facts": {},
                },
            ],
            "corporate_actions": [
                {
                    "id": "c1",
                    "instrument": "EXDATECO",
                    "kind": "BONUS",
                    "ex_date": "2024-05-14",
                    "record_date": "2024-05-15",
                    "allotment_date": "2024-05-20",
                    "ratio": "1:1",
                    "resulting_instrument": None,
                    "cost_share_percent": None,
                }
            ],
        },
        "expected": {"rows": [], "totals": {}},
    }
    calc_ex, _ = _assert_oracle_matches_app(post_ex_lot, tmp_path)
    t1_row = next(r for r in calc_ex["rows"] if r["bought_by"] == "t1")
    assert Decimal(t1_row["gain"]) < Decimal("0")
    assert t1_row.get("loss_ignored", "0.00") == "0.00"


def test_merger_whole_share_rounding_and_pre_2020_mf_idcw_over_10l(tmp_path: Path) -> None:
    merger_case = {
        "id": "bug6-merger-whole-share-rounding",
        "title": "100 shares merged at 1:3 credits 33 whole shares",
        "rules": ["corporate-actions-and-transfers"],
        "financial_year": "2025-26",
        "inputs": {
            "people": [{"pan": "ABCDE1234F", "name": "Test Person"}],
            "accounts": [
                {"id": "demat", "pan": "ABCDE1234F", "kind": "demat", "institution": "CDSL", "number": "1201"}
            ],
            "instruments": [
                {
                    "id": "OLDM",
                    "kind": "equity",
                    "name": "Old Merge Ltd",
                    "isin": "INE000A01095",
                    "facts": {"listed": True},
                },
                {
                    "id": "NEWM",
                    "kind": "equity",
                    "name": "New Merge Ltd",
                    "isin": "INE000A01096",
                    "facts": {"listed": True},
                },
            ],
            "transactions": [
                {
                    "id": "t1",
                    "date": "2022-05-10",
                    "account": "demat",
                    "instrument": "OLDM",
                    "type": "BUY",
                    "units": "100",
                    "amount": "99000.00",
                    "charges": "0.00",
                    "stt": "0.00",
                    "facts": {},
                },
                {
                    "id": "t2",
                    "date": "2025-07-10",
                    "account": "demat",
                    "instrument": "NEWM",
                    "type": "SELL",
                    "units": "33",
                    "amount": "165000.00",
                    "charges": "0.00",
                    "stt": "0.00",
                    "facts": {},
                },
            ],
            "corporate_actions": [
                {
                    "id": "c1",
                    "instrument": "OLDM",
                    "kind": "MERGER",
                    "ex_date": "2024-06-01",
                    "record_date": None,
                    "allotment_date": None,
                    "ratio": "1:3",
                    "resulting_instrument": "NEWM",
                    "cost_share_percent": None,
                }
            ],
        },
        "expected": {"rows": [], "totals": {}},
    }
    calc_m, _ = _assert_oracle_matches_app(merger_case, tmp_path)
    assert calc_m["rows"][0]["units"] == "33"
    assert calc_m["totals"]["units_held"] == "0"

    mf_idcw_case = {
        "id": "bug7-pre-2020-mf-idcw-over-10l",
        "title": "Pre-Apr-2020 MF IDCW above 10L is wholly exempt under s.10(35)",
        "rules": ["dividends-and-interest"],
        "financial_year": "2019-20",
        "inputs": {
            "people": [{"pan": "ABCDE1234F", "name": "Test Person"}],
            "accounts": [
                {"id": "folio", "pan": "ABCDE1234F", "kind": "mf_folio", "institution": "Example AMC", "number": "3001"}
            ],
            "instruments": [
                {
                    "id": "IDCWFD",
                    "kind": "mutual_fund",
                    "name": "Example Equity IDCW Fund",
                    "isin": "INF000A01097",
                    "facts": {"listed": False, "fund_class": "equity_oriented"},
                }
            ],
            "transactions": [
                {
                    "id": "d1",
                    "date": "2019-12-15",
                    "account": "folio",
                    "instrument": "IDCWFD",
                    "type": "DIVIDEND",
                    "units": "0",
                    "amount": "1200000.00",
                    "charges": "0.00",
                    "stt": "0.00",
                    "facts": {},
                }
            ],
            "corporate_actions": [],
        },
        "expected": {"rows": [], "totals": {}},
    }
    calc_div, _ = _assert_oracle_matches_app(
        mf_idcw_case,
        tmp_path,
        totals_keys=["exempt_dividend", "taxable_dividend"],
    )
    assert calc_div["totals"]["exempt_dividend"] == "1200000.00"
    assert calc_div["totals"]["taxable_dividend"] == "0.00"
