"""Change sets: typed proposals simulated on a scratch transaction and applied atomically (#204/#2)."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from collections import defaultdict
from collections.abc import Mapping, Sequence
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

from chavanni.core.account_labels import account_label as format_account_label
from chavanni.core.extensions.scopes import PROPOSE_KINDS
from chavanni.core.extensions.tokens import loads
from chavanni.core.ingest.pipeline.reread import state_fingerprint
from chavanni.core.ledger import corporate_actions as corp_actions
from chavanni.core.ledger.account_links import set_account_link
from chavanni.core.ledger.engine import load_ledger, replay_lots
from chavanni.core.ledger.isin_history import canonical_instrument_id, link_resolution
from chavanni.core.ledger.models import ZERO

SUPPORTED_OPERATION_KINDS = frozenset(PROPOSE_KINDS)


class ChangeError(ValueError):
    """A change set that cannot be accepted; the message is safe to show to the owner."""


class DuplicateChange(ChangeError):
    """The proposal duplicates an action already recorded in the ledger."""


def _now() -> str:
    return datetime.now(UTC).isoformat()


def ledger_generation(conn: sqlite3.Connection) -> str:
    """A fingerprint of everything that decides what a change set preview shows."""
    links = conn.execute(
        "SELECT id, account_id, target_kind, instrument_id, holds_in_account_id, created_at "
        "FROM account_links ORDER BY id"
    ).fetchall()
    base = state_fingerprint(conn)
    extra = json.dumps([tuple(r) for r in links], sort_keys=True, default=str)
    return hashlib.sha256(f"{base}|{extra}".encode()).hexdigest()


def _resolve_instrument(
    conn: sqlite3.Connection,
    *,
    field: str,
    instrument_id: object = None,
    isin: object = None,
    ticker: object = None,
) -> int:
    if instrument_id is not None and not isinstance(instrument_id, bool):
        try:
            iid = int(instrument_id)
        except (TypeError, ValueError) as exc:
            raise ChangeError(f"{field} must be an instrument id.") from exc
        row = conn.execute("SELECT id FROM instruments WHERE id = ?", (iid,)).fetchone()
        if row is None:
            raise ChangeError(f"{field}: instrument #{iid} was not found.")
        return int(row["id"])
    if isin:
        code = str(isin).strip().upper()
        rows = conn.execute(
            "SELECT id FROM instruments WHERE UPPER(isin) = ? ORDER BY id", (code,)
        ).fetchall()
        if not rows:
            raise ChangeError(f"{field}: no instrument with ISIN {code} is known to Chavanni.")
        if len(rows) > 1:
            resolution = link_resolution(conn)
            survivors = {resolution.survivor(int(r["id"])) for r in rows}
            if len(survivors) == 1:
                return survivors.pop()
        if len(rows) > 1:
            raise ChangeError(
                f"{field}: more than one instrument matches ISIN {code}; pass instrument_id."
            )
        return int(rows[0]["id"])
    if ticker:
        sym = str(ticker).strip().upper()
        rows = conn.execute(
            "SELECT id, exchange FROM instruments WHERE UPPER(ticker) = ? ORDER BY id", (sym,)
        ).fetchall()
        if not rows:
            raise ChangeError(f"{field}: no instrument with ticker {sym} is known to Chavanni.")
        if len(rows) > 1:
            exchanges = {str(r["exchange"] or "").upper() for r in rows}
            if len(exchanges) > 1:
                raise ChangeError(
                    f"{field}: ticker {sym} matches more than one exchange; pass instrument_id or isin."
                )
        return int(rows[0]["id"])
    raise ChangeError(f"{field}: give instrument_id, isin or ticker.")


def normalize_operations(
    conn: sqlite3.Connection,
    raw_ops: object,
    *,
    owner_choice_value: str | None = None,
) -> list[dict[str, Any]]:
    """Validate operations and resolve instrument/account identifiers."""
    if not isinstance(raw_ops, list) or not raw_ops:
        raise ChangeError("A change set needs at least one operation.")
    if len(raw_ops) > 20:
        raise ChangeError("A change set can hold at most 20 operations.")
    out: list[dict[str, Any]] = []
    for i, raw in enumerate(raw_ops):
        if not isinstance(raw, dict):
            raise ChangeError(f"operations[{i}] must be an object.")
        kind = str(raw.get("kind") or "").strip().lower()
        if kind not in SUPPORTED_OPERATION_KINDS:
            raise ChangeError(
                f"operations[{i}].kind '{kind}' is not supported yet. Supported: "
                + ", ".join(sorted(SUPPORTED_OPERATION_KINDS))
                + "."
            )
        if kind == "corporate_action":
            op = {"kind": kind}
            instrument_id = raw.get("instrument_id")
            if instrument_id is None:
                instrument_id = _resolve_instrument(
                    conn,
                    field=f"operations[{i}]",
                    isin=raw.get("instrument_isin") or raw.get("isin"),
                    ticker=raw.get("instrument_ticker") or raw.get("ticker"),
                )
            else:
                instrument_id = _resolve_instrument(
                    conn, field=f"operations[{i}].instrument_id", instrument_id=instrument_id
                )
            op["instrument_id"] = instrument_id
            action_kind = raw.get("action_kind")
            if action_kind in (None, "", "$choice", "owner_choice") or not str(action_kind).strip():
                action_kind = owner_choice_value or "$choice"
            op["action_kind"] = str(action_kind).strip().upper()
            for key in (
                "ex_date",
                "record_date",
                "allotment_date",
                "ratio_num",
                "ratio_den",
                "retained_cost_pct",
                "new_cost_pct",
                "new_instrument_id",
                "new_isin",
                "new_name",
            ):
                if key in raw and raw[key] not in (None, ""):
                    op[key] = raw[key]
            if isinstance(raw.get("choice_fields"), dict):
                op["choice_fields"] = {
                    str(k).upper(): {str(f): v for f, v in fields.items() if isinstance(fields, dict)}
                    for k, fields in raw["choice_fields"].items()
                    if isinstance(fields, dict)
                }
            out.append(op)
        elif kind == "isin_map":
            new_isin = str(raw.get("new_isin") or "").strip().upper()
            if not new_isin:
                raise ChangeError(f"operations[{i}] (isin_map) needs new_isin.")
            old_id = raw.get("old_instrument_id", raw.get("instrument_id"))
            if old_id is None:
                old_id = _resolve_instrument(
                    conn,
                    field=f"operations[{i}]",
                    isin=raw.get("old_isin") or raw.get("isin"),
                    ticker=raw.get("ticker"),
                )
            else:
                old_id = _resolve_instrument(
                    conn, field=f"operations[{i}].old_instrument_id", instrument_id=old_id
                )
            ex_date = raw.get("ex_date") or raw.get("changed_on")
            if not ex_date:
                raise ChangeError(f"operations[{i}] (isin_map) needs the change date as ex_date.")
            op = {
                "kind": "corporate_action",
                "instrument_id": old_id,
                "action_kind": "ISIN_CHANGE",
                "ex_date": str(ex_date),
                "new_isin": new_isin,
            }
            if raw.get("new_name"):
                op["new_name"] = raw["new_name"]
            if raw.get("new_instrument_id") is not None:
                op["new_instrument_id"] = raw["new_instrument_id"]
            out.append(op)
        else:  # account_link
            account_id = raw.get("account_id")
            if isinstance(account_id, bool) or not isinstance(account_id, int):
                raise ChangeError(f"operations[{i}] (account_link) needs a whole account_id.")
            target_kind = str(raw.get("target_kind") or "").strip().lower()
            if target_kind not in ("demat", "folio", "separate"):
                raise ChangeError(
                    f"operations[{i}] (account_link) target_kind must be demat, folio or separate."
                )
            op = {"kind": "account_link", "account_id": int(account_id), "target_kind": target_kind}
            if raw.get("holds_in_account_id") is not None:
                hass = raw["holds_in_account_id"]
                if isinstance(hass, bool) or not isinstance(hass, int):
                    raise ChangeError(f"operations[{i}].holds_in_account_id must be a whole number.")
                op["holds_in_account_id"] = int(hass)
            if raw.get("outside_demat"):
                op["outside_demat"] = True
            if raw.get("instrument_id") is not None:
                op["instrument_id"] = int(raw["instrument_id"])
            out.append(op)
    return out


def required_propose_scopes(
    ops: Sequence[Mapping[str, Any]], choice_spec: Mapping[str, Any] | None = None
) -> set[str]:
    """Every propose scope a normalized change set may need, including owner-choice outcomes."""
    scopes: set[str] = set()
    options = {
        str(o.get("value") or "").upper()
        for o in (choice_spec or {}).get("options", [])
        if isinstance(o, Mapping)
    }
    for op in ops:
        kind = str(op.get("kind") or "")
        if kind == "isin_map":
            scopes.add("propose:isin_map")
        elif kind == "account_link":
            scopes.add("propose:account_link")
        elif kind == "corporate_action":
            alternatives = {str(op.get("action_kind") or "").upper()}
            if alternatives & {"$CHOICE", "OWNER_CHOICE"}:
                alternatives.update(options)
            if isinstance(op.get("choice_fields"), Mapping):
                alternatives.update(str(k).upper() for k in op["choice_fields"])
            if "ISIN_CHANGE" in alternatives:
                scopes.add("propose:isin_map")
            if alternatives - {"ISIN_CHANGE", "$CHOICE", "OWNER_CHOICE", ""}:
                scopes.add("propose:corporate_action")
    return scopes


def preview_revision(
    ops: Sequence[Mapping[str, Any]],
    owner_choice_value: str | None,
    evidence: Mapping[str, Any],
    generation: str,
) -> str:
    """The exact preview revision an owner approves: operations + choice + evidence + generation."""
    payload = {
        "operations": list(ops),
        "owner_choice_value": owner_choice_value or "",
        "evidence": dict(evidence),
        "generation": str(generation or ""),
    }
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str).encode()
    ).hexdigest()


def _draft_from_op(
    op: Mapping[str, Any], owner_choice_value: str | None
) -> corp_actions.ActionDraft:
    action_kind = str(op["action_kind"])
    if action_kind in ("$CHOICE", "OWNER_CHOICE"):
        if not owner_choice_value:
            raise ChangeError("This proposal needs the owner to choose split or bonus first.")
        action_kind = owner_choice_value
    values = dict(op)
    choice_fields = op.get("choice_fields")
    if owner_choice_value and isinstance(choice_fields, Mapping):
        overrides = choice_fields.get(str(owner_choice_value).upper())
        if isinstance(overrides, Mapping):
            values.update(overrides)
    return corp_actions.parse_draft(
        instrument_id=int(values["instrument_id"]),
        action_kind=action_kind,
        ex_date=values.get("ex_date"),
        record_date=values.get("record_date"),
        allotment_date=values.get("allotment_date"),
        ratio_num=values.get("ratio_num", "1"),
        ratio_den=values.get("ratio_den", "1"),
        retained_cost_pct=values.get("retained_cost_pct"),
        new_cost_pct=values.get("new_cost_pct"),
        new_instrument_id=values.get("new_instrument_id"),
        new_isin=values.get("new_isin"),
        new_name=values.get("new_name"),
    )


def _recorded_duplicates(conn: sqlite3.Connection, ops: Sequence[Mapping[str, Any]], owner_choice_value: str | None) -> list[str]:
    """Why each operation duplicates an action already in the ledger (empty when fine)."""
    reasons: list[str] = []
    for op in ops:
        kind = op["kind"]
        if kind == "corporate_action":
            if str(op.get("action_kind")) == "$CHOICE" and not owner_choice_value:
                continue
            try:
                draft = _draft_from_op(op, owner_choice_value)
            except ChangeError as exc:
                if "owner to choose" in str(exc):
                    continue
                raise
            except corp_actions.CorporateActionError:
                raise
            iid = canonical_instrument_id(conn, int(draft.instrument_id))
            for row in conn.execute(
                "SELECT * FROM corporate_actions WHERE retired_at IS NULL ORDER BY id"
            ):
                if str(row["action_kind"]) != draft.action_kind:
                    continue
                if str(row["ex_date"]) != draft.ex_date.isoformat():
                    continue
                row_group = {
                    canonical_instrument_id(conn, int(row["instrument_id"])),
                }
                if row["new_instrument_id"] is not None:
                    row_group.add(canonical_instrument_id(conn, int(row["new_instrument_id"])))
                if iid in row_group:
                    reasons.append(
                        f"Already recorded as corporate action #{row['id']} "
                        f"({draft.action_kind} on {draft.ex_date.isoformat()})."
                    )
                    break
            if draft.action_kind == "ISIN_CHANGE" and draft.new_isin:
                link = conn.execute(
                    """
                    SELECT id FROM instrument_links
                    WHERE UPPER(new_isin) = ? AND undone_at IS NULL LIMIT 1
                    """,
                    (str(draft.new_isin).upper(),),
                ).fetchone()
                if link is not None:
                    reasons.append(f"Already mapped to ISIN {draft.new_isin} by link #{link['id']}.")
        elif kind == "account_link":
            existing = conn.execute(
                "SELECT id FROM account_links WHERE account_id = ? AND target_kind = ? "
                "AND COALESCE(instrument_id, 0) = COALESCE(?, 0) "
                "AND COALESCE(holds_in_account_id, 0) = COALESCE(?, 0)",
                (
                    int(op["account_id"]),
                    str(op["target_kind"]),
                    op.get("instrument_id"),
                    op.get("holds_in_account_id"),
                ),
            ).fetchone()
            if existing is not None:
                reasons.append(f"Account link #{existing['id']} already records this choice.")
    return reasons


def _apply_operations(
    conn: sqlite3.Connection, ops: Sequence[Mapping[str, Any]], owner_choice_value: str | None
) -> dict[str, Any]:
    """Apply operations inside the caller's transaction; returns ids needed to undo as one unit."""
    applied: dict[str, Any] = {"corporate_actions": [], "account_links": []}
    for op in ops:
        if op["kind"] == "corporate_action":
            draft = _draft_from_op(op, owner_choice_value)
            action_id = corp_actions.create_action(conn, draft)
            applied["corporate_actions"].append(
                {"id": int(action_id), "instrument_id": int(draft.instrument_id)}
            )
        elif op["kind"] == "account_link":
            account_id = int(op["account_id"])
            prior = [
                dict(r)
                for r in conn.execute(
                    "SELECT account_id, target_kind, instrument_id, holds_in_account_id, created_at "
                    "FROM account_links WHERE account_id = ? ORDER BY id",
                    (account_id,),
                )
            ]
            set_account_link(
                conn,
                account_id,
                op.get("holds_in_account_id"),
                outside=bool(op.get("outside_demat", False)),
                target_kind=op.get("target_kind"),
                instrument_id=op.get("instrument_id"),
            )
            after = [
                dict(r)
                for r in conn.execute(
                    "SELECT account_id, target_kind, instrument_id, holds_in_account_id, created_at "
                    "FROM account_links WHERE account_id = ? ORDER BY id",
                    (account_id,),
                )
            ]
            applied["account_links"].append(
                {"account_id": account_id, "prior": prior, "after": after}
            )
    return applied


def _units_and_cost_by_account(ledger) -> dict[tuple[int, int], tuple[Decimal, Decimal]]:
    rep = replay_lots(ledger)
    open_by_key: dict[tuple[int, int], list[Any]] = defaultdict(list)
    for lot in rep.open_lots:
        if lot.remaining_units > ZERO:
            open_by_key[(lot.account_id, lot.instrument_id)].append(lot)
    out: dict[tuple[int, int], tuple[Decimal, Decimal]] = {}
    for key, lots in open_by_key.items():
        units = sum((lot.remaining_units for lot in lots), ZERO)
        cost = sum((lot.paid_cost_with_fees for lot in lots), ZERO)
        out[key] = (units, cost)
    for key, units in rep.units_by_acc_inst.items():
        if key not in out and units > ZERO:
            out[key] = (units, ZERO)
    return out


def _manual_entry_warnings(
    conn: sqlite3.Connection,
    affected: Sequence[tuple[int, int]],
    ex_dates: Mapping[int, date],
) -> list[dict[str, Any]]:
    """Warn where an affected holding is hand-entered or older than the change's ex-date."""
    out: list[dict[str, Any]] = []
    for account_id, instrument_id in affected:
        rows = conn.execute(
            """
            SELECT origin, source_kind, event_type, trade_date, import_file_id
            FROM ledger_events
            WHERE account_id = ? AND instrument_id = ?
              AND event_type != 'REVERSAL'
              AND NOT EXISTS (
                  SELECT 1 FROM ledger_events r
                  WHERE r.event_type = 'REVERSAL' AND r.related_event_id = ledger_events.id
              )
            """,
            (account_id, instrument_id),
        ).fetchall()
        if not rows:
            continue
        manual_only = all(
            str(r["origin"] or "").startswith(("a", "e"))
            or str(r["source_kind"] or "") in ("manual", "manual_edit")
            for r in rows
        )
        ex_date = ex_dates.get(instrument_id)
        opening_before = False
        for r in rows:
            if str(r["event_type"]) == "OPENING_LOT" and ex_date is not None:
                try:
                    tdate = date.fromisoformat(str(r["trade_date"]))
                except ValueError:
                    tdate = None
                if tdate is not None and tdate < ex_date:
                    opening_before = True
        if manual_only or opening_before:
            out.append({"account_id": account_id, "instrument_id": instrument_id})
    return out


def simulate_preview(
    conn: sqlite3.Connection,
    ops: Sequence[Mapping[str, Any]],
    owner_choice_value: str | None,
    *,
    evidence: Mapping[str, Any] | None = None,
) -> tuple[dict[str, Any], str]:
    """Run the operations on a scratch savepoint and return (preview, ledger_generation)."""
    generation = ledger_generation(conn)
    started = not conn.in_transaction
    sp = "chavanni_change_preview"
    if started:
        conn.execute("BEGIN IMMEDIATE")
    conn.execute(f"SAVEPOINT {sp}")
    try:
        before = load_ledger(conn)
        applied_ids = _apply_operations(conn, ops, owner_choice_value)
        after = load_ledger(conn)
        before_state = _units_and_cost_by_account(before)
        after_state = _units_and_cost_by_account(after)
        resolution = link_resolution(conn)
        accounts: list[dict[str, Any]] = []
        ex_dates: dict[int, date] = {}
        for op in ops:
            if op["kind"] == "corporate_action" and op.get("ex_date"):
                try:
                    ex_dates[int(op["instrument_id"])] = date.fromisoformat(str(op["ex_date"]))
                except ValueError:
                    pass
        keys = sorted(set(before_state) | set(after_state))
        affected_pairs: list[tuple[int, int]] = []
        for key in keys:
            b_units, b_cost = before_state.get(key, (ZERO, ZERO))
            a_units, a_cost = after_state.get(key, (ZERO, ZERO))
            if b_units == a_units and b_cost == a_cost:
                continue
            affected_pairs.append(key)
            account = after.accounts.get(key[0]) or before.accounts.get(key[0])
            inst = after.instruments.get(key[1]) or before.instruments.get(key[1])
            if account is None or inst is None:
                continue
            accounts.append(
                {
                    "account_id": key[0],
                    "account_label": format_account_label(
                        account.institution, account.external_id, account.kind
                    ),
                    "instrument_id": resolution.survivor(key[1]),
                    "instrument_name": inst.name,
                    "isin": inst.isin,
                    "units_before": f"{b_units.normalize():f}",
                    "units_after": f"{a_units.normalize():f}",
                    "cost_before": f"{b_cost.normalize():f}",
                    "cost_after": f"{a_cost.normalize():f}",
                }
            )
        warnings = _manual_entry_warnings(conn, affected_pairs, ex_dates)
        for w in warnings:
            w["message"] = (
                "Entered by hand: check whether this quantity already includes the change."
            )
        # If no open-lot change was shown (e.g. pending bonus), still report the operations result.
        preview = {
            "accounts": accounts,
            "warnings": warnings,
            "applied_ids_preview": applied_ids,
            "evidence_quotes": (evidence or {}).get("quotes", []),
        }
        _ = after
    except BaseException:
        conn.execute(f"ROLLBACK TO {sp}")
        conn.execute(f"RELEASE {sp}")
        if started:
            conn.execute("ROLLBACK")
        raise
    else:
        conn.execute(f"ROLLBACK TO {sp}")
        conn.execute(f"RELEASE {sp}")
        if started:
            conn.execute("ROLLBACK")
    return preview, generation


def verify_evidence(evidence: object, *, staged_text: str | None = None) -> dict[str, Any]:
    """Normalize evidence and check each quote word for word against the stored source document."""
    if evidence is None:
        return {"source_url": None, "documents": [], "quotes": []}
    if not isinstance(evidence, dict):
        raise ChangeError("evidence must be an object.")
    raw_docs = evidence.get("documents") or []
    if not isinstance(raw_docs, list):
        raise ChangeError("evidence.documents must be a list.")
    docs: list[dict[str, str]] = []
    for i, d in enumerate(raw_docs):
        if not isinstance(d, dict):
            raise ChangeError(f"evidence.documents[{i}] must be an object.")
        name = str(d.get("name") or f"document-{i + 1}")
        text = d.get("text")
        if text is None and d.get("content") is not None:
            text = d.get("content")
        docs.append({"name": name, "text": str(text or "")})
    if staged_text and not docs:
        docs.append({"name": "staged source document", "text": staged_text})
    if evidence.get("document_text") and not docs:
        docs.append({"name": "source document", "text": str(evidence["document_text"])})
    raw_quotes = evidence.get("quotes") or []
    if not isinstance(raw_quotes, list):
        raise ChangeError("evidence.quotes must be a list.")
    quotes: list[dict[str, Any]] = []
    for i, q in enumerate(raw_quotes):
        if isinstance(q, str):
            qtext, doc_name = q, None
        elif isinstance(q, dict):
            qtext = str(q.get("text") or q.get("quote") or "")
            doc_name = q.get("document") or q.get("document_name")
        else:
            raise ChangeError(f"evidence.quotes[{i}] must be text or an object.")
        if not qtext:
            continue
        if doc_name:
            # A named document must exist and contain the quote; never fall back to other text.
            candidates = [d["text"] for d in docs if d["name"] == str(doc_name)]
        else:
            candidates = [d["text"] for d in docs]
        verified = any(qtext in text for text in candidates)
        quotes.append(
            {
                "text": qtext,
                "document": str(doc_name) if doc_name else None,
                "verified": verified,
            }
        )
    return {
        "source_url": evidence.get("source_url") or evidence.get("url"),
        "source_name": evidence.get("source_name") or evidence.get("producer"),
        "documents": [
            {"name": d["name"], "chars": len(d["text"]), "text": d["text"][:200_000]}
            for d in docs
        ],
        "quotes": quotes,
        "verified_against": "producer-supplied document",
    }


def operations_signature(ops: Sequence[Mapping[str, Any]]) -> str:
    return hashlib.sha256(
        json.dumps(list(ops), sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def normalize_owner_choice(spec: object) -> dict[str, Any] | None:
    if spec is None:
        return None
    if not isinstance(spec, dict):
        raise ChangeError("owner_choice must be an object with a prompt and options.")
    prompt = str(spec.get("prompt") or spec.get("label") or "").strip()
    if not prompt:
        raise ChangeError("owner_choice needs a prompt.")
    raw_options = spec.get("options")
    if not isinstance(raw_options, list) or len(raw_options) < 2:
        raise ChangeError("owner_choice needs at least two options.")
    options: list[dict[str, str]] = []
    for item in raw_options:
        if isinstance(item, dict):
            value = str(item.get("value") or "").strip()
            label = str(item.get("label") or value).strip()
        else:
            value = str(item).strip()
            label = value
        value = value.upper()
        if not value:
            raise ChangeError("owner_choice options need non-empty values.")
        options.append({"value": value, "label": label})
    choice_id = str(spec.get("id") or "choice").strip()
    return {"id": choice_id, "prompt": prompt, "options": options}


def apply_change_set_in_transaction(
    conn: sqlite3.Connection,
    change_set_id: int,
    *,
    expected_generation: str,
) -> dict[str, Any]:
    """Apply a pending change set atomically inside the caller's transaction."""
    row = conn.execute("SELECT * FROM change_sets WHERE id = ?", (change_set_id,)).fetchone()
    if row is None:
        raise ChangeError("Change proposal not found.")
    if row["status"] != "needs_review":
        raise ChangeError(f"This proposal is already {row['status']}.")
    generation = ledger_generation(conn)
    if expected_generation != generation:
        raise ChangeError(
            "The ledger changed since this preview was made. Refresh the preview before approving."
        )
    ops = loads(row["operations"], [])
    choice_value = row["owner_choice_value"]
    applied = _apply_operations(conn, ops, choice_value)
    now = _now()
    conn.execute(
        "UPDATE change_sets SET status = 'applied', applied_at = ?, decided_at = ?, "
        "updated_at = ?, applied_ids = ? WHERE id = ?",
        (now, now, now, json.dumps(applied, sort_keys=True), change_set_id),
    )
    return applied


def undo_change_set_in_transaction(conn: sqlite3.Connection, change_set_id: int) -> None:
    row = conn.execute("SELECT * FROM change_sets WHERE id = ?", (change_set_id,)).fetchone()
    if row is None:
        raise ChangeError("Change proposal not found.")
    if row["status"] != "applied":
        raise ChangeError(f"Only an applied change can be undone (this one is {row['status']}).")
    applied = loads(row["applied_ids"], {})
    now = _now()
    # Refuse instead of silently discarding edits/deletions made after this change was applied.
    for item in reversed(applied.get("corporate_actions", []) or []):
        action_id = int(item["id"])
        live = conn.execute(
            "SELECT retired_at FROM corporate_actions WHERE id = ?", (action_id,)
        ).fetchone()
        if live is None or live["retired_at"] is not None:
            raise ChangeError(
                "A corporate action from this change was edited or deleted after it was applied. "
                "Undo is refused so later changes are not lost."
            )
        replaced = conn.execute(
            "SELECT 1 FROM corporate_actions WHERE replaces_id = ? LIMIT 1", (action_id,)
        ).fetchone()
        if replaced is not None:
            raise ChangeError(
                "A corporate action from this change was edited later. Undo is refused so the "
                "edit is not lost."
            )
        corp_actions.delete_action(conn, action_id)
    for item in reversed(applied.get("account_links", []) or []):
        account_id = int(item["account_id"])
        current = [
            dict(r)
            for r in conn.execute(
                "SELECT account_id, target_kind, instrument_id, holds_in_account_id, created_at "
                "FROM account_links WHERE account_id = ? ORDER BY id",
                (account_id,),
            )
        ]
        expected = item.get("after")
        if expected is not None and current != expected:
            raise ChangeError(
                "Account links changed after this change was applied. Undo is refused so later "
                "edits are not lost."
            )
        conn.execute("DELETE FROM account_links WHERE account_id = ?", (account_id,))
        for prior in item.get("prior", []) or []:
            conn.execute(
                """
                INSERT INTO account_links (
                    account_id, target_kind, instrument_id, holds_in_account_id, created_at
                ) VALUES (?, ?, ?, ?, ?)
                """,
                (
                    int(prior["account_id"]),
                    prior["target_kind"],
                    prior.get("instrument_id"),
                    prior.get("holds_in_account_id"),
                    prior["created_at"],
                ),
            )
    conn.execute(
        "UPDATE change_sets SET status = 'undone', updated_at = ? WHERE id = ?",
        (now, change_set_id),
    )


__all__ = [
    "ChangeError",
    "DuplicateChange",
    "SUPPORTED_OPERATION_KINDS",
    "apply_change_set_in_transaction",
    "ledger_generation",
    "normalize_operations",
    "normalize_owner_choice",
    "operations_signature",
    "simulate_preview",
    "undo_change_set_in_transaction",
    "verify_evidence",
]
