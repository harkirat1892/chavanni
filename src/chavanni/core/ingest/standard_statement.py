"""Standard Chavanni statement JSON (format `chavanni-statement` v1, issue #204/#2).

This is the versioned JSON contract that outside converters produce. It mirrors the internal
`ParsedStatement` (accounts, instruments, events, closing snapshots) with decimals as strings and
dates as ISO `YYYY-MM-DD`. It goes through the same validation, account matching, duplicate and
conflict flow as a built-in parser.
"""

from __future__ import annotations

import json
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from chavanni.core.ingest.models import (
    MAX_FIELD_CHARS,
    IngestionError,
    ParsedAccount,
    ParsedEvent,
    ParsedInstrument,
    ParsedSnapshot,
    ParsedStatement,
    compute_dedup_key,
)
from chavanni.core.log_redaction import redact_text

STATEMENT_FORMAT = "chavanni-statement"
STATEMENT_VERSION = 1
STANDARD_SOURCE_KIND = "standard_statement"
STANDARD_PARSER_VERSION = f"standard-statement-v{STATEMENT_VERSION}"
MAX_EVENTS = 200_000
MAX_ACCOUNTS = 200
MAX_INSTRUMENTS = 20_000

ACCOUNT_KINDS = frozenset(
    {"mf_folio", "demat", "broker", "fixed_income", "manual", "nps"}
)
INSTRUMENT_KINDS = frozenset(
    {"mutual_fund", "equity", "etf", "sgb", "epf", "ppf", "custom", "nps"}
)
EVENT_TYPES = frozenset(
    {
        "BUY",
        "SELL",
        "SWITCH_IN",
        "SWITCH_OUT",
        "DIVIDEND",
        "BONUS",
        "SPLIT",
        "MERGER",
        "DEMERGER",
        "OPENING_LOT",
        "OPENING_BALANCE",
        "CONTRIBUTION",
        "INTEREST",
        "REDEMPTION",
        "MATURITY",
        "TRANSFER_IN",
        "TRANSFER_OUT",
        "GIFT_IN",
        "GIFT_OUT",
        "STT_CREDIT",
        "FEE",
        "REVERSAL",
    }
)


def statement_json_schema() -> dict[str, Any]:
    """The published JSON Schema for standard statements (v1)."""
    dec = {
        "type": "string",
        "pattern": r"^-?[0-9]+(\.[0-9]+)?$",
        "description": "Exact decimal as a string, for example '12.3450'.",
    }
    iso_date = {
        "type": "string",
        "pattern": r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$",
        "description": "ISO date YYYY-MM-DD.",
    }
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": "https://chavanni.local/schemas/statement-v1.json",
        "title": "Chavanni standard statement v1",
        "type": "object",
        "additionalProperties": False,
        "required": ["format", "version", "accounts", "instruments", "events", "snapshots"],
        "properties": {
            "format": {"const": STATEMENT_FORMAT},
            "version": {"const": STATEMENT_VERSION},
            "producer": {
                "type": "object",
                "description": "Which converter or agent produced this statement.",
                "properties": {
                    "id": {"type": "string", "maxLength": 100},
                    "version": {"type": "string", "maxLength": 40},
                    "note": {"type": "string", "maxLength": 300},
                },
                "additionalProperties": True,
            },
            "source_kind": {
                "type": "string",
                "description": "Optional original source label, for example 'zerodha_tradebook'.",
                "maxLength": 60,
            },
            "accounts": {
                "type": "array",
                "maxItems": MAX_ACCOUNTS,
                "items": {
                    "type": "object",
                    "required": ["account_key", "kind", "institution", "external_id"],
                    "properties": {
                        "account_key": {"type": "string", "maxLength": 200},
                        "kind": {"type": "string", "enum": sorted(ACCOUNT_KINDS)},
                        "institution": {"type": "string", "maxLength": 120},
                        "external_id": {"type": "string", "maxLength": 120},
                        "detected_pan": {"type": ["string", "null"], "maxLength": 10},
                        "holding_pattern": {"type": "string", "maxLength": 20},
                        "holder_names": {"type": "array", "items": {"type": "string"}},
                        "holder_pans": {"type": "array", "items": {"type": "string"}},
                        "coverage_start": {"anyOf": [iso_date, {"type": "null"}]},
                        "coverage_end": {"anyOf": [iso_date, {"type": "null"}]},
                        "listing_complete": {"type": "boolean"},
                    },
                    "additionalProperties": False,
                },
            },
            "instruments": {
                "type": "object",
                "description": "Map of instrument_key to instrument facts.",
                "additionalProperties": {
                    "type": "object",
                    "required": ["kind", "name"],
                    "properties": {
                        "instrument_key": {"type": "string"},
                        "kind": {"type": "string", "enum": sorted(INSTRUMENT_KINDS)},
                        "isin": {"type": ["string", "null"], "maxLength": 12},
                        "amfi_code": {"type": ["string", "null"], "maxLength": 20},
                        "ticker": {"type": ["string", "null"], "maxLength": 40},
                        "exchange": {"type": ["string", "null"], "maxLength": 20},
                        "name": {"type": "string", "maxLength": MAX_FIELD_CHARS},
                        "amc": {"type": ["string", "null"]},
                        "category": {"type": ["string", "null"]},
                        "sub_category": {"type": ["string", "null"]},
                        "plan_type": {"type": ["string", "null"]},
                        "option_type": {"type": ["string", "null"]},
                        "currency": {"type": "string", "maxLength": 8},
                        "metadata": {"type": "object"},
                    },
                    "additionalProperties": False,
                },
            },
            "events": {
                "type": "array",
                "maxItems": MAX_EVENTS,
                "items": {
                    "type": "object",
                    "required": [
                        "account_key",
                        "instrument_key",
                        "event_type",
                        "trade_date",
                        "quantity",
                        "price",
                        "amount",
                    ],
                    "properties": {
                        "account_key": {"type": "string"},
                        "instrument_key": {"type": "string"},
                        "event_type": {"type": "string"},
                        "trade_date": iso_date,
                        "settle_date": {"anyOf": [iso_date, {"type": "null"}]},
                        "quantity": dec,
                        "price": dec,
                        "amount": dec,
                        "fees": dec,
                        "currency": {"type": "string", "maxLength": 8},
                        "dedup_key": {"type": "string", "maxLength": 80},
                        "occurrence_index": {"type": "integer", "minimum": 0},
                        "detail": {"type": "object"},
                        "description": {"type": "string", "maxLength": 500},
                    },
                    "additionalProperties": False,
                },
            },
            "warnings": {
                "type": "array",
                "description": "Optional notes from the producer to show in the preview.",
                "items": {"type": "string", "maxLength": 300},
            },
            "snapshots": {
                "type": "array",
                "maxItems": MAX_EVENTS,
                "items": {
                    "type": "object",
                    "required": [
                        "account_key",
                        "instrument_key",
                        "as_of",
                        "reported_units",
                    ],
                    "properties": {
                        "account_key": {"type": "string"},
                        "instrument_key": {"type": "string"},
                        "as_of": iso_date,
                        "reported_units": dec,
                        "reported_value": {"anyOf": [dec, {"type": "null"}]},
                    },
                    "additionalProperties": False,
                },
            },
        },
    }


def _need_obj(value: object, field: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise IngestionError(f"Standard statement: '{field}' must be an object.")
    return value


def _need_list(value: object, field: str) -> list[Any]:
    if not isinstance(value, list):
        raise IngestionError(f"Standard statement: '{field}' must be a list.")
    return value


def _need_str(value: object, field: str, *, allow_empty: bool = False, max_len: int = 500) -> str:
    if not isinstance(value, str):
        raise IngestionError(f"Standard statement: '{field}' must be text.")
    text = value.strip()
    if not text and not allow_empty:
        raise IngestionError(f"Standard statement: '{field}' is required.")
    if len(value) > max_len:
        raise IngestionError(
            f"Standard statement: '{field}' is longer than {max_len} characters."
        )
    return text


def _opt_str(value: object, field: str, max_len: int = 500) -> str | None:
    if value is None:
        return None
    text = _need_str(value, field, allow_empty=True, max_len=max_len)
    return text or None


def _date(value: object, field: str, *, optional: bool = False) -> date | None:
    if value is None or (optional and value == ""):
        if optional:
            return None
        raise IngestionError(f"Standard statement: '{field}' is required.")
    if not isinstance(value, str):
        raise IngestionError(f"Standard statement: '{field}' must be a YYYY-MM-DD date.")
    try:
        return date.fromisoformat(value.strip())
    except ValueError as exc:
        raise IngestionError(
            f"Standard statement: '{field}' must be an ISO date YYYY-MM-DD (got '{value}')."
        ) from exc


def _decimal(value: object, field: str, *, default: Decimal | None = None) -> Decimal:
    if value is None and default is not None:
        return default
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        raise IngestionError(
            f"Standard statement: '{field}' must be a decimal string, for example '12.34'."
        )
    try:
        dec = Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise IngestionError(f"Standard statement: '{field}' is not a valid decimal.") from exc
    if not dec.is_finite():
        raise IngestionError(f"Standard statement: '{field}' must be finite.")
    return dec


def parse_standard_statement(data: object) -> ParsedStatement:
    """Validate standard statement JSON and convert it to the internal ParsedStatement."""
    root = _need_obj(data, "statement")
    if root.get("format") != STATEMENT_FORMAT:
        raise IngestionError(
            f"Standard statement must have format '{STATEMENT_FORMAT}'."
        )
    if root.get("version") != STATEMENT_VERSION:
        raise IngestionError(
            f"Unsupported standard statement version '{root.get('version')}'. "
            f"This Chavanni supports version {STATEMENT_VERSION}."
        )
    raw_accounts = _need_list(root.get("accounts"), "accounts")
    raw_instruments = _need_obj(root.get("instruments"), "instruments")
    raw_events = _need_list(root.get("events"), "events")
    raw_snapshots = _need_list(root.get("snapshots"), "snapshots")
    if len(raw_accounts) > MAX_ACCOUNTS:
        raise IngestionError(f"Standard statement has more than {MAX_ACCOUNTS} accounts.")
    if len(raw_events) > MAX_EVENTS or len(raw_snapshots) > MAX_EVENTS:
        raise IngestionError(f"Standard statement has more than {MAX_EVENTS} rows.")

    accounts: list[ParsedAccount] = []
    seen_accounts: set[str] = set()
    for i, item in enumerate(raw_accounts):
        obj = _need_obj(item, f"accounts[{i}]")
        key = _need_str(obj.get("account_key"), f"accounts[{i}].account_key", max_len=200)
        if key in seen_accounts:
            raise IngestionError(f"Standard statement: duplicate account_key '{key}'.")
        seen_accounts.add(key)
        kind = _need_str(obj.get("kind"), f"accounts[{i}].kind", max_len=30).lower()
        if kind not in ACCOUNT_KINDS:
            raise IngestionError(
                f"Standard statement: accounts[{i}].kind '{kind}' is not supported."
            )
        pan = _opt_str(obj.get("detected_pan"), f"accounts[{i}].detected_pan", max_len=10)
        if pan:
            pan = pan.upper()
        holder_names = obj.get("holder_names") or []
        holder_pans = obj.get("holder_pans") or []
        if not isinstance(holder_names, list) or not all(isinstance(x, str) for x in holder_names):
            raise IngestionError(f"Standard statement: accounts[{i}].holder_names must be text.")
        if not isinstance(holder_pans, list) or not all(isinstance(x, str) for x in holder_pans):
            raise IngestionError(f"Standard statement: accounts[{i}].holder_pans must be text.")
        accounts.append(
            ParsedAccount(
                account_key=key,
                kind=kind,
                institution=_need_str(
                    obj.get("institution"), f"accounts[{i}].institution", allow_empty=True, max_len=120
                ),
                external_id=_need_str(
                    obj.get("external_id"),
                    f"accounts[{i}].external_id",
                    allow_empty=True,
                    max_len=120,
                ),
                detected_pan=pan,
                holding_pattern=_opt_str(
                    obj.get("holding_pattern"), f"accounts[{i}].holding_pattern", max_len=20
                )
                or "single",
                holder_names=tuple(holder_names),
                holder_pans=tuple(p.upper() for p in holder_pans),
                coverage_start=_date(
                    obj.get("coverage_start"), f"accounts[{i}].coverage_start", optional=True
                ),
                coverage_end=_date(
                    obj.get("coverage_end"), f"accounts[{i}].coverage_end", optional=True
                ),
                listing_complete=bool(obj.get("listing_complete", True)),
            )
        )

    instruments: dict[str, ParsedInstrument] = {}
    if len(raw_instruments) > MAX_INSTRUMENTS:
        raise IngestionError(f"Standard statement has more than {MAX_INSTRUMENTS} instruments.")
    for key, item in raw_instruments.items():
        if not isinstance(key, str) or not key.strip() or len(key) > 120:
            raise IngestionError("Standard statement: instrument keys must be non-empty text.")
        obj = _need_obj(item, f"instruments.{key}")
        ikind = _need_str(obj.get("kind"), f"instruments.{key}.kind", max_len=30).lower()
        if ikind not in INSTRUMENT_KINDS:
            raise IngestionError(
                f"Standard statement: instruments.{key}.kind '{ikind}' is not supported."
            )
        isin = _opt_str(obj.get("isin"), f"instruments.{key}.isin", max_len=12)
        if isin:
            isin = isin.upper()
            if len(isin) != 12:
                raise IngestionError(
                    f"Standard statement: instruments.{key}.isin must be a 12-character ISIN."
                )
        metadata = obj.get("metadata") or {}
        if not isinstance(metadata, dict):
            raise IngestionError(f"Standard statement: instruments.{key}.metadata must be an object.")
        instruments[key] = ParsedInstrument(
            instrument_key=key,
            kind=ikind,
            isin=isin,
            amfi_code=_opt_str(obj.get("amfi_code"), f"instruments.{key}.amfi_code", max_len=20),
            ticker=_opt_str(obj.get("ticker"), f"instruments.{key}.ticker", max_len=40),
            exchange=_opt_str(obj.get("exchange"), f"instruments.{key}.exchange", max_len=20),
            name=_need_str(
                obj.get("name"), f"instruments.{key}.name", max_len=MAX_FIELD_CHARS
            ),
            amc=_opt_str(obj.get("amc"), f"instruments.{key}.amc", max_len=120),
            category=_opt_str(obj.get("category"), f"instruments.{key}.category", max_len=80),
            sub_category=_opt_str(
                obj.get("sub_category"), f"instruments.{key}.sub_category", max_len=80
            ),
            plan_type=_opt_str(obj.get("plan_type"), f"instruments.{key}.plan_type", max_len=40),
            option_type=_opt_str(
                obj.get("option_type"), f"instruments.{key}.option_type", max_len=40
            ),
            currency=_opt_str(obj.get("currency"), f"instruments.{key}.currency", max_len=8)
            or "INR",
            metadata=dict(metadata),
        )

    events: list[ParsedEvent] = []
    seen_event_identities: set[tuple[str, int]] = set()
    seen_occ: dict[str, int] = {}
    for i, item in enumerate(raw_events):
        obj = _need_obj(item, f"events[{i}]")
        acc_key = _need_str(obj.get("account_key"), f"events[{i}].account_key", max_len=200)
        inst_key = _need_str(obj.get("instrument_key"), f"events[{i}].instrument_key", max_len=120)
        if acc_key not in seen_accounts:
            raise IngestionError(
                f"Standard statement: events[{i}] names unknown account_key '{acc_key}'."
            )
        if inst_key not in instruments:
            raise IngestionError(
                f"Standard statement: events[{i}] names unknown instrument_key '{inst_key}'."
            )
        ev_type = _need_str(obj.get("event_type"), f"events[{i}].event_type", max_len=40).upper()
        if ev_type not in EVENT_TYPES:
            raise IngestionError(
                f"Standard statement: events[{i}].event_type '{ev_type}' is not supported."
            )
        detail = obj.get("detail") or {}
        if not isinstance(detail, dict):
            raise IngestionError(f"Standard statement: events[{i}].detail must be an object.")
        trade_date = _date(obj.get("trade_date"), f"events[{i}].trade_date")
        quantity = _decimal(obj.get("quantity"), f"events[{i}].quantity")
        price = _decimal(obj.get("price"), f"events[{i}].price")
        amount = _decimal(obj.get("amount"), f"events[{i}].amount")
        dkey = _opt_str(obj.get("dedup_key"), f"events[{i}].dedup_key", max_len=80) or ""
        if not dkey:
            dkey = compute_dedup_key(
                event_type=ev_type,
                instrument_key=inst_key,
                trade_date=trade_date,  # type: ignore[arg-type]
                quantity=quantity,
                amount=amount,
                external_ref=str(detail.get("trade_id") or detail.get("order_id") or "") or None,
            )
        if "occurrence_index" in obj:
            occurrence = obj.get("occurrence_index")
            if isinstance(occurrence, bool) or not isinstance(occurrence, int) or occurrence < 0:
                raise IngestionError(
                    f"Standard statement: events[{i}].occurrence_index must be a non-negative whole number."
                )
        else:
            occurrence = seen_occ.get(dkey, 0)
        seen_occ[dkey] = max(seen_occ.get(dkey, 0), occurrence + 1)
        identity = (dkey, occurrence)
        if identity in seen_event_identities:
            raise IngestionError(
                f"Standard statement: events[{i}] repeats the same dedup_key and occurrence_index."
            )
        seen_event_identities.add(identity)
        events.append(
            ParsedEvent(
                account_key=acc_key,
                instrument_key=inst_key,
                event_type=ev_type,
                trade_date=trade_date,  # type: ignore[arg-type]
                settle_date=_date(obj.get("settle_date"), f"events[{i}].settle_date", optional=True),
                quantity=quantity,
                price=price,
                amount=amount,
                fees=_decimal(obj.get("fees"), f"events[{i}].fees", default=Decimal("0")),
                currency=_opt_str(obj.get("currency"), f"events[{i}].currency", max_len=8)
                or "INR",
                dedup_key=dkey,
                occurrence_index=occurrence,
                detail=dict(detail),
                description=_opt_str(
                    obj.get("description"), f"events[{i}].description", max_len=500
                )
                or "",
            )
        )

    snapshots: list[ParsedSnapshot] = []
    for i, item in enumerate(raw_snapshots):
        obj = _need_obj(item, f"snapshots[{i}]")
        acc_key = _need_str(obj.get("account_key"), f"snapshots[{i}].account_key", max_len=200)
        inst_key = _need_str(
            obj.get("instrument_key"), f"snapshots[{i}].instrument_key", max_len=120
        )
        if acc_key not in seen_accounts:
            raise IngestionError(
                f"Standard statement: snapshots[{i}] names unknown account_key '{acc_key}'."
            )
        if inst_key not in instruments:
            raise IngestionError(
                f"Standard statement: snapshots[{i}] names unknown instrument_key '{inst_key}'."
            )
        reported_value = obj.get("reported_value")
        snapshots.append(
            ParsedSnapshot(
                account_key=acc_key,
                instrument_key=inst_key,
                as_of=_date(obj.get("as_of"), f"snapshots[{i}].as_of"),  # type: ignore[arg-type]
                reported_units=_decimal(
                    obj.get("reported_units"), f"snapshots[{i}].reported_units"
                ),
                reported_value=(
                    None
                    if reported_value is None
                    else _decimal(reported_value, f"snapshots[{i}].reported_value")
                ),
            )
        )

    warnings: list[str] = []
    raw_warnings = root.get("warnings") or []
    if not isinstance(raw_warnings, list) or not all(isinstance(w, str) for w in raw_warnings):
        raise IngestionError("Standard statement: warnings must be a list of text.")
    for note in raw_warnings:
        if note.strip():
            warnings.append(redact_text(note.strip())[:300])
    producer = root.get("producer")
    if isinstance(producer, dict):
        pid = str(producer.get("id") or "").strip()
        pver = str(producer.get("version") or "").strip()
        if pid:
            warnings.append(
                f"Standard statement produced by {pid}{(' ' + pver) if pver else ''}."
            )
        pnote = str(producer.get("note") or "").strip()
        if pnote:
            warnings.append(redact_text(pnote)[:300])
    source_label = _opt_str(root.get("source_kind"), "source_kind", max_len=60)
    if source_label:
        warnings.append(f"Original source: {source_label}.")
    return ParsedStatement(
        source_kind=STANDARD_SOURCE_KIND,
        parser_version=STANDARD_PARSER_VERSION,
        accounts=accounts,
        instruments=instruments,
        events=events,
        snapshots=snapshots,
        warnings=warnings,
    )


def is_standard_statement_bytes(raw_bytes: bytes) -> bool:
    """Quickly recognise standard statement JSON without parsing the whole payload."""
    if not raw_bytes or raw_bytes.lstrip()[:1] != b"{":
        return False
    head = raw_bytes[:2048]
    return b'"chavanni-statement"' in head


def parse_standard_statement_bytes(raw_bytes: bytes) -> ParsedStatement:
    if len(raw_bytes) > 50 * 1024 * 1024:
        raise IngestionError("File exceeds the 50 MB upload cap.")
    try:
        data = json.loads(raw_bytes.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise IngestionError(f"Standard statement is not valid JSON: {exc}") from exc
    return parse_standard_statement(data)


__all__ = [
    "STANDARD_PARSER_VERSION",
    "STANDARD_SOURCE_KIND",
    "STATEMENT_FORMAT",
    "STATEMENT_VERSION",
    "is_standard_statement_bytes",
    "parse_standard_statement",
    "parse_standard_statement_bytes",
    "statement_json_schema",
]
