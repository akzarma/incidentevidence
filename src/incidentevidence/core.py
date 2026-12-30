"""Evaluate recorded links between claims and evidence. No I/O or time-of-day input."""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import Any

MAX_BYTES = 4 * 1024 * 1024
MAX_ROWS = 10_000
_TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,95}", re.ASCII)
_TIMESTAMP = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}"
    r"(?:\.[0-9]{1,6})?(?:Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])"
)
_LEVELS = ("public", "internal", "restricted")
_STANCES = ("supports", "contradicts", "context")


class RegisterError(ValueError):
    """Malformed or ambiguous input. Messages identify fields, not source content."""


def _object(value: Any, path: str, required: tuple, optional: tuple = ()) -> dict:
    if type(value) is not dict:
        raise RegisterError(f"{path}: expected an object")
    for field in required:
        if field not in value:
            raise RegisterError(f"{path}.{field}: missing required field")
    if set(value) - set(required) - set(optional):
        raise RegisterError(f"{path}: unexpected field")
    return value


def _rows(value: Any, path: str, limit: int = MAX_ROWS) -> list:
    if type(value) is not list or len(value) > limit:
        raise RegisterError(f"{path}: expected an array with at most {limit} items")
    return value


def _token(value: Any, path: str) -> str:
    if not isinstance(value, str) or not _TOKEN.fullmatch(value):
        raise RegisterError(f"{path}: expected a short ASCII identifier")
    return value


def _enum(value: Any, path: str, allowed: tuple) -> str:
    if not isinstance(value, str) or value not in allowed:
        raise RegisterError(f"{path}: expected one of {', '.join(allowed)}")
    return value


def _time(value: Any, path: str) -> datetime:
    if not isinstance(value, str) or not _TIMESTAMP.fullmatch(value) or value.endswith("-00:00"):
        raise RegisterError(f"{path}: expected a timestamp with a known UTC offset")
    try:
        # Accept Z uniformly on supported Python versions.
        return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)
    except (ValueError, OverflowError):
        raise RegisterError(f"{path}: invalid timestamp") from None


def _no_duplicates(pairs: list) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise RegisterError("input: duplicate JSON object key")
        result[key] = value
    return result


def _bad_constant(value: str) -> None:
    raise RegisterError("input: non-finite JSON number")


def loads_register(data: bytes | str) -> dict:
    """Parse UTF-8 JSON and assess it. Reject duplicate keys and oversized input."""
    if not isinstance(data, (bytes, str)):
        raise RegisterError("input: expected bytes or text")
    if len(data) > MAX_BYTES:
        raise RegisterError("input: maximum size is 4 MiB")
    try:
        if isinstance(data, bytes):
            data = data.decode("utf-8")
        elif len(data.encode("utf-8")) > MAX_BYTES:
            raise RegisterError("input: maximum size is 4 MiB")
        document = json.loads(data, object_pairs_hook=_no_duplicates, parse_constant=_bad_constant)
    except RegisterError:
        raise
    except (ValueError, RecursionError, UnicodeError):
        raise RegisterError("input: invalid UTF-8 JSON") from None
    return assess_register(document)


def assess_register(document: dict) -> dict:
    """Check a decoded register; return a new JSON-compatible report, never mutate input.

    A 'supported' status describes reviewed link metadata, not real-world truth.
    Use loads_register when the original input is JSON, to detect duplicate keys.
    """
    doc = _object(document, "$", ("version", "sources", "claims"))
    if type(doc["version"]) is not int or doc["version"] != 1:
        raise RegisterError("$.version: expected integer 1")

    sources: dict[str, tuple[datetime, int]] = {}
    source_refs: set[tuple[str, str]] = set()
    for i, raw in enumerate(_rows(doc["sources"], "$.sources")):
        path = f"$.sources[{i}]"
        source = _object(raw, path, ("id", "origin", "reference", "collected_at", "sensitivity"))
        sid = _token(source["id"], f"{path}.id")
        if sid in sources:
            raise RegisterError(f"{path}.id: duplicate source ID")
        origin = _token(source["origin"], f"{path}.origin")
        reference = _token(source["reference"], f"{path}.reference")
        if (origin, reference) in source_refs:
            raise RegisterError(f"{path}.reference: duplicate origin/reference pair")
        source_refs.add((origin, reference))
        when = _time(source["collected_at"], f"{path}.collected_at")
        level = _enum(source["sensitivity"], f"{path}.sensitivity", _LEVELS)
        sources[sid] = (when, _LEVELS.index(level))

    seen: set[str] = set()
    claims = []
    counts = dict.fromkeys(("supported", "not-supported", "needs-human-review"), 0)
    for i, raw in enumerate(_rows(doc["claims"], "$.claims")):
        path = f"$.claims[{i}]"
        claim = _object(raw, path, ("id", "summary", "sensitivity", "links"), ("review",))
        cid = _token(claim["id"], f"{path}.id")
        if cid in seen:
            raise RegisterError(f"{path}.id: duplicate claim ID")
        seen.add(cid)
        summary = claim["summary"]
        if not isinstance(summary, str) or not summary.strip() or len(summary) > 2000:
            raise RegisterError(f"{path}.summary: expected 1–2000 characters, not blank")
        level = _LEVELS.index(_enum(claim["sensitivity"], f"{path}.sensitivity", _LEVELS))
        reviewed_at = None
        if claim.get("review") is not None:
            review = _object(claim["review"], f"{path}.review", ("by", "at"))
            _token(review["by"], f"{path}.review.by")
            reviewed_at = _time(review["at"], f"{path}.review.at")
        links: dict[str, str] = {}
        stale = False
        for j, entry in enumerate(_rows(claim["links"], f"{path}.links", 1_000)):
            lpath = f"{path}.links[{j}]"
            link = _object(entry, lpath, ("source_id", "stance"))
            sid = _token(link["source_id"], f"{lpath}.source_id")
            if sid not in sources:
                raise RegisterError(f"{lpath}.source_id: unknown source ID")
            if sid in links:
                raise RegisterError(f"{lpath}.source_id: duplicate source in claim")
            links[sid] = _enum(link["stance"], f"{lpath}.stance", _STANCES)
            collected_at, slevel = sources[sid]
            level = max(level, slevel)
            stale = stale or (reviewed_at is not None and collected_at > reviewed_at)

        reasons = []
        if not links:
            reasons.append("no-sources")
        stances = set(links.values())
        if links and not stances.intersection(("supports", "contradicts")):
            reasons.append("context-only")
        if {"supports", "contradicts"} <= stances:
            reasons.append("conflicting-evidence")
        if reviewed_at is None:
            reasons.append("no-recorded-review")
        if stale:
            reasons.append("evidence-after-review")
        if reasons:
            status = "needs-human-review"
        elif "contradicts" in stances:
            status = "not-supported"
        else:
            status = "supported"
        counts[status] += 1
        claims.append({
            "id": cid, "status": status, "reasons": reasons, "sensitivity": _LEVELS[level],
            "links": [{"source_id": key, "stance": links[key]} for key in sorted(links)],
        })
    return {
        "report_version": 1,
        "source_count": len(sources),
        "claim_count": len(claims),
        "counts": counts,
        "claims": sorted(claims, key=lambda item: item["id"]),
    }
