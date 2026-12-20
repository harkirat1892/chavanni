"""Extension contract scopes and contract version rules (#204/#2)."""

from __future__ import annotations

from collections.abc import Iterable

CONTRACT_VERSION = "chavanni/1"
SUPPORTED_CONTRACTS = frozenset({CONTRACT_VERSION})

READ_SCOPES = (
    "read:holdings",
    "read:events",
    "read:tax",
    "read:reconcile",
    "read:jobs",
    "read:instruments.held",
    "read:prices",
)
SUBMIT_SCOPES = ("submit:files", "submit:statements")
PROPOSE_KINDS = ("corporate_action", "account_link", "isin_map")
PUBLISH_SCOPES = ("publish:reports",)

ALL_SCOPES = (*READ_SCOPES, *SUBMIT_SCOPES, *(f"propose:{k}" for k in PROPOSE_KINDS), *PUBLISH_SCOPES)


def normalize_scopes(raw: Iterable[object]) -> list[str]:
    """Normalize scope strings, keeping order and dropping duplicates.

    Accepts full scope strings (`read:holdings`) and a few natural aliases used by manifests.
    Raises ValueError for a scope the contract does not know.
    """
    out: list[str] = []
    for item in raw:
        text = str(item).strip().lower()
        if not text:
            continue
        if text in ("read", "read:*"):
            text = "read:*"
        elif text in ("submit", "submit:*"):
            text = "submit:*"
        elif text in ("publish", "publish:*"):
            text = "publish:*"
        elif text in ("publish:holding_note", "publish:cards", "publish:card", "publish:note"):
            text = "publish:reports"
        elif not text.startswith(("read:", "submit:", "propose:", "publish:")):
            raise ValueError(
                f"Unknown extension scope '{text}'. Use read:<name>, submit:files, "
                "submit:statements, propose:<kind> or publish:reports."
            )
        if text not in out:
            out.append(text)
    return out


def scope_granted(granted: Iterable[str], required: str) -> bool:
    """Whether a granted scope set covers the required scope (read:* spans every read scope)."""
    have = set(granted)
    if required in have:
        return True
    family = required.split(":", 1)[0]
    return f"{family}:*" in have


def require_scope(granted: Iterable[str], required: str) -> None:
    if not scope_granted(granted, required):
        raise PermissionError(
            f"This token is not allowed to use {required}. Ask the owner to add the scope in "
            "Settings → Connections."
        )


def missing_scopes(granted: Iterable[str], requested: Iterable[str]) -> list[str]:
    """Requested scopes the current token/extension does not have yet."""
    have = set(granted)
    out = []
    for req in requested:
        if req in have:
            continue
        family, _, _ = req.partition(":")
        if f"{family}:*" in have:
            continue
        out.append(req)
    return out


def manifest_scopes(section: object) -> list[str]:
    """Turn the manifest's [scopes] table into full scope strings."""
    if not isinstance(section, dict):
        return []
    out: list[str] = []
    read = section.get("read", [])
    if isinstance(read, str):
        read = [read]
    for name in read or []:
        text = str(name).strip().lower()
        out.append(text if text.startswith("read:") else f"read:{text}")
    for name in section.get("propose", []) or []:
        text = str(name).strip().lower()
        out.append(text if text.startswith("propose:") else f"propose:{text}")
    submit = section.get("submit", []) or []
    if isinstance(submit, str):
        submit = [submit]
    for name in submit:
        text = str(name).strip().lower()
        out.append(text if text.startswith("submit:") else f"submit:{text}")
    publish = section.get("publish", []) or []
    if isinstance(publish, str):
        publish = [publish]
    for name in publish:
        text = str(name).strip().lower()
        out.append(text if text.startswith("publish:") else f"publish:{text}")
    return normalize_scopes(out)
