"""Performance-path regressions: single-pass checkpoints must equal per-date full replays."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

from chavanni.core.analytics.returns import (
    _portfolio_values_on_dates,
    _sample_dates,
    twr_and_series,
)
from chavanni.core.clock import today_ist
from chavanni.core.config import Config
from chavanni.core.db.connect import connect_rw, write_tx
from chavanni.core.db.migrate import migrate
from chavanni.core.ledger.cache import LedgerCache
from chavanni.core.ledger.engine import load_ledger, price_on, replay_checkpoints, replay_lots
from chavanni.core.ledger.models import ZERO, Ledger
from chavanni.core.seed_demo import seed_demo_data


def _seeded(tmp_path: Path) -> tuple[Config, Ledger]:
    cfg = Config.load(data_dir=tmp_path / "data", config_dir=tmp_path / "cfg")
    cfg.ensure_dirs()
    migrate(cfg.db_path)
    conn = connect_rw(cfg.db_path)
    seed_demo_data(conn)
    # Add a mid-history split on a held stock so checkpoints straddle a corporate action.
    row = conn.execute("SELECT id FROM instruments WHERE ticker = 'INFY'").fetchone()
    split_day = (today_ist() - timedelta(days=400)).isoformat()
    with write_tx(conn):
        conn.execute(
            "INSERT OR IGNORE INTO corporate_actions (instrument_id, action_kind, ex_date, ratio_num, ratio_den, "
            "source, created_at) VALUES (?, 'SPLIT', ?, '2', '1', 'manual', ?)",
            (row["id"], split_day, datetime.now(UTC).isoformat()),
        )
    ledger = load_ledger(conn)
    conn.close()
    return cfg, ledger


def _reference_value_on(ledger: Ledger, d: date) -> tuple[Decimal, Decimal]:
    """The original O(D x E) per-date algorithm, kept here as the oracle."""
    rep = replay_lots(ledger, as_of=d)
    val = cost_total = ZERO
    trade_px: dict[int, tuple[date, Decimal]] = {}
    for ev in ledger.events:
        if ev.trade_date <= d and ev.price > ZERO and ledger.accounts[ev.account_id].status != "superseded":
            prev = trade_px.get(ev.instrument_id)
            if prev is None or ev.trade_date >= prev[0]:
                trade_px[ev.instrument_id] = (ev.trade_date, ev.price)
    for lot in rep.open_lots:
        if lot.remaining_units <= ZERO:
            continue
        cost = lot.remaining_cost + lot.remaining_fees
        if lot.cost_known:  # "invested" counts only what is known to have been paid (#13)
            cost_total += cost
        pt = price_on(ledger, lot.instrument_id, d)
        if pt is not None:
            val += lot.remaining_units * pt.price
        else:
            val += cost
    for state in rep.cash_balances.values():
        val += state.balance
        cost_total += state.total_contributions - state.total_withdrawals
    return val, cost_total


def test_checkpoints_match_full_replay_per_date(tmp_path: Path) -> None:
    _, ledger = _seeded(tmp_path)
    first = min(ev.trade_date for ev in ledger.events)
    dates = _sample_dates(first - timedelta(days=10), ledger.as_of, {ev.trade_date for ev in ledger.events})
    cps = replay_checkpoints(ledger, dates)
    for i, d in enumerate(dates):
        rep = replay_lots(ledger, as_of=d)
        for key, units in rep.units_by_acc_inst.items():
            got = cps[key][i][0] if key in cps else ZERO
            assert got == units, (d, key, got, units)


def test_single_pass_values_match_reference(tmp_path: Path) -> None:
    _, ledger = _seeded(tmp_path)
    first = min(ev.trade_date for ev in ledger.events)
    dates = _sample_dates(first, ledger.as_of, {ev.trade_date for ev in ledger.events})
    fast = _portfolio_values_on_dates(ledger, dates)
    for d, got in zip(dates, fast, strict=True):
        assert got == _reference_value_on(ledger, d), d


def test_twr_max_points_only_thins_series(tmp_path: Path) -> None:
    _, ledger = _seeded(tmp_path)
    start = date(2000, 1, 1)
    full = twr_and_series(ledger, start, ledger.as_of)
    thin = twr_and_series(ledger, start, ledger.as_of, max_points=20)
    assert full.twr_pct == thin.twr_pct
    assert len(thin.points) <= 21
    assert thin.points[0] == full.points[0] and thin.points[-1] == full.points[-1]


def test_ledger_cache_reuses_and_invalidates_on_commit(tmp_path: Path) -> None:
    cfg, _ = _seeded(tmp_path)
    cache = LedgerCache(cfg.db_path)
    try:
        a = cache.get()
        assert cache.get() is a  # reused while DB unchanged
        conn = connect_rw(cfg.db_path)
        with write_tx(conn):
            conn.execute("UPDATE pans SET label = 'Renamed' WHERE is_primary = 1")
        conn.close()
        b = cache.get()
        assert b is not a
        assert any(p.label == "Renamed" for p in b.pans.values())
    finally:
        cache.close()


def test_settings_summary_caches_corporate_action_coverage_and_invalidates(
    tmp_path: Path, monkeypatch
) -> None:
    from fastapi.testclient import TestClient

    from chavanni.web.app import create_app
    from chavanni.web.auth import create_session, session_cookie_name
    from chavanni.web.routes import settings as settings_route

    cfg, _ = _seeded(tmp_path)
    conn = connect_rw(cfg.db_path)
    try:
        sess = create_session(conn, scope="full")
    finally:
        conn.close()

    calls = 0
    orig = settings_route.corporate_action_coverage

    def _counting(*args, **kwargs):
        nonlocal calls
        calls += 1
        return orig(*args, **kwargs)

    monkeypatch.setattr(settings_route, "corporate_action_coverage", _counting)

    client = TestClient(create_app(cfg), base_url="https://localhost")
    client.cookies.set(session_cookie_name(cfg), sess.session_id)

    r1 = client.get("/api/settings/summary")
    assert r1.status_code == 200
    assert calls == 1

    # Repeat calls reuse the cached coverage without replaying the ledger.
    r2 = client.get("/api/settings/summary")
    assert r2.status_code == 200
    assert calls == 1
    assert r2.json()["corporate_action_coverage"] == r1.json()["corporate_action_coverage"]

    # Updating nse_bhavcopy_isins invalidates the derived cache entry.
    conn = connect_rw(cfg.db_path)
    try:
        infy_isin = conn.execute("SELECT isin FROM instruments WHERE ticker = 'INFY'").fetchone()[0]
        with write_tx(conn):
            conn.execute(
                "INSERT OR REPLACE INTO nse_bhavcopy_isins (isin, symbol, series, trade_date) "
                "VALUES (?, 'INFY', 'EQ', ?)",
                (infy_isin, today_ist().isoformat()),
            )
    finally:
        conn.close()

    r3 = client.get("/api/settings/summary")
    assert r3.status_code == 200
    assert calls == 2
    assert r3.json()["corporate_action_coverage"]["nse_official_count"] >= 1


def test_xirr_left_out_reasons_match_returns_left_out(tmp_path: Path) -> None:
    from chavanni.core.analytics.returns import (
        returns_left_out,
        xirr_left_out_reasons_for_instrument,
    )

    _, ledger = _seeded(tmp_path)
    rep = replay_lots(ledger)
    pans: list[str | None] = [None, *sorted(ledger.pans.keys())]
    for pan in pans:
        for inst_id in sorted(ledger.instruments.keys()):
            fast = xirr_left_out_reasons_for_instrument(ledger, inst_id, rep, pan=pan)
            full = returns_left_out(ledger, rep, pan=pan, instrument_id=inst_id).reasons.get(
                inst_id, ()
            )
            assert fast == full, (pan, inst_id, fast, full)


def test_overview_reuses_replay_and_avoids_quadratic_event_scans(
    tmp_path: Path, monkeypatch
) -> None:
    from chavanni.core.analytics import overview as overview_mod
    from chavanni.core.analytics import returns as returns_mod
    from chavanni.core.ledger import engine as engine_mod
    from chavanni.core.tax import gains as gains_mod

    cfg, ledger = _seeded(tmp_path)
    rep = replay_lots(ledger)

    reason_calls = 0
    orig_reason = returns_mod._event_scope_reason_codes

    def _count_reason(*args, **kwargs):
        nonlocal reason_calls
        reason_calls += 1
        return orig_reason(*args, **kwargs)

    replay_calls = 0
    orig_replay = engine_mod.replay_lots

    def _count_replay(*args, **kwargs):
        nonlocal replay_calls
        replay_calls += 1
        return orig_replay(*args, **kwargs)

    reconcile_checkpoints = 0
    orig_checkpoints = engine_mod.replay_checkpoints

    def _count_checkpoints(*args, **kwargs):
        nonlocal reconcile_checkpoints
        reconcile_checkpoints += 1
        return orig_checkpoints(*args, **kwargs)

    monkeypatch.setattr(returns_mod, "_event_scope_reason_codes", _count_reason)
    monkeypatch.setattr(engine_mod, "replay_lots", _count_replay)
    monkeypatch.setattr(gains_mod, "replay_lots", _count_replay)
    monkeypatch.setattr(engine_mod, "replay_checkpoints", _count_checkpoints)

    conn = connect_rw(cfg.db_path)
    try:
        overview_mod.compute_overview(
            ledger, conn, cfg, pan=None, bucket="all", period="ALL", today=ledger.as_of, replay=rep
        )
    finally:
        conn.close()

    # Precomputed replay must be reused everywhere in overview (including approaching LTCG).
    assert replay_calls == 0
    # One checkpoint pass for TWR and at most one for compute_reconcile (memoized for risk_notes).
    assert reconcile_checkpoints <= 2
    # Event scanning must scale linearly with events, not O(holdings x events).
    assert reason_calls <= len(ledger.events) * 6


def test_portfolio_values_and_chain_matches_separate_passes(tmp_path: Path, monkeypatch) -> None:
    from chavanni.core.analytics import returns as returns_mod
    from chavanni.core.analytics.returns import _portfolio_values_and_chain_on_dates

    _, ledger = _seeded(tmp_path)
    first = min(ev.trade_date for ev in ledger.events)
    dates = _sample_dates(first, ledger.as_of, {ev.trade_date for ev in ledger.events})
    excluded = {sorted(ledger.instruments.keys())[0], sorted(ledger.instruments.keys())[-1]}

    cp_calls = 0
    orig_cp = returns_mod.replay_checkpoints

    def _count_cp(*args, **kwargs):
        nonlocal cp_calls
        cp_calls += 1
        return orig_cp(*args, **kwargs)

    monkeypatch.setattr(returns_mod, "replay_checkpoints", _count_cp)

    values, chain_values = _portfolio_values_and_chain_on_dates(
        ledger, dates, chain_exclude_instruments=excluded
    )
    assert cp_calls == 1

    expected_values = _portfolio_values_on_dates(ledger, dates)
    expected_chain = [
        v[0] for v in _portfolio_values_on_dates(ledger, dates, exclude_instruments=excluded)
    ]
    assert values == expected_values
    assert chain_values == expected_chain


def test_price_on_and_after_use_single_pass_trade_and_statement_indices(
    tmp_path: Path,
) -> None:
    from chavanni.core.ledger.engine import (
        _statement_price_index,
        _trade_price_index,
        price_after,
    )

    _, ledger = _seeded(tmp_path)
    first = min(ev.trade_date for ev in ledger.events)
    mid = first + (ledger.as_of - first) // 2

    # Populate single-pass indices once via price_on / price_after across all instruments.
    for inst_id in sorted(ledger.instruments.keys()):
        p_on = price_on(ledger, inst_id, mid)
        p_after = price_after(ledger, inst_id, first - timedelta(days=1))
        if p_on is not None:
            assert p_on.as_of <= mid
        if p_after is not None:
            assert p_after.as_of > first - timedelta(days=1)

    trade_idx = _trade_price_index(ledger, None)
    stmt_idx = _statement_price_index(ledger)
    # Cached index objects are reused across calls rather than rescanning ledger.events.
    assert _trade_price_index(ledger, None) is trade_idx
    assert _statement_price_index(ledger) is stmt_idx
    for pairs, days in trade_idx.values():
        assert [p[0] for p in pairs] == days
        assert days == sorted(days)


def test_instrument_effective_kind_is_cached_and_event_facts_matches_full(
    tmp_path: Path, monkeypatch
) -> None:
    from chavanni.core.ledger import models as models_mod
    from chavanni.core.ledger.engine import event_facts
    from chavanni.core.ledger.quality import acquisition_facts

    _, ledger = _seeded(tmp_path)
    calls = 0
    orig = models_mod.effective_instrument_kind

    def _counting(*args, **kwargs):
        nonlocal calls
        calls += 1
        return orig(*args, **kwargs)

    monkeypatch.setattr(models_mod, "effective_instrument_kind", _counting)

    for inst in ledger.instruments.values():
        assert inst.effective_kind == orig(
            kind=inst.kind,
            isin=inst.isin,
            ticker=inst.ticker,
            name=inst.name,
            category=inst.category,
            sub_category=inst.sub_category,
            metadata=inst.metadata,
        )
    # Accessing inst.effective_kind on already-constructed instruments must not recompute.
    assert calls == 0

    for ev in ledger.events:
        got = event_facts(ledger, ev)
        if ev.event_type != "OPENING_LOT" or ev.statement_units is None:
            if ev.event_type in ("BUY", "DIVIDEND_REINVEST", "SWITCH_IN", "SGB_ISSUE", "RSU_VEST"):
                assert got == acquisition_facts(ev.event_type, ev.detail, ev.amount, ev.fees)


