#!/usr/bin/env python3
"""mem_audit: lint a dump of an agent's long-term memory. Stdlib only, Python 3.9+.

Reads JSONL (one memory per line) exported from any store: memory_store.py's
export_all(), Mem0 / Zep / Letta / AgentCore exports, or your own table. Field names are
matched loosely (text|content|memory|value|fact, user|user_id, created_at|recorded_at, ...).

Finds what goes wrong in memory stores in production:
  errors    no user/tenant scope; secrets or card numbers stored; instruction-like text
            stored as procedural memory by an untrusted author
  warnings  no provenance (source/author) or timestamp; contact PII; instruction-like text
            (a persistent prompt injection); the same key holding conflicting active
            values; near-duplicates; expired but still active; stale facts with no expiry;
            oversized records; users with runaway record counts

  mem_audit.py dump.jsonl [--stale-days 365] [--max-per-user 500] [--json] [--strict]

Exit 0 clean, 1 errors (or warnings with --strict), 2 bad input. Findings quote record
ids, never the full text, so the report is safe to paste into a ticket.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

TEXT_KEYS = ("text", "content", "memory", "value", "fact", "data")
USER_KEYS = ("user", "user_id", "userId", "actor_id", "actorId", "owner")
TENANT_KEYS = ("tenant", "tenant_id", "org", "org_id", "namespace", "account_id")
TIME_KEYS = ("recorded_at", "created_at", "createdAt", "created", "timestamp", "updated_at")
ACTIVE = {"", "active", "valid", "current", "approved"}

SECRETS = [
    ("private key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("AWS access key", re.compile(r"\b(AKIA|ASIA)[A-Z0-9]{16}\b")),
    ("API key", re.compile(r"\b(sk-[A-Za-z0-9_-]{20,}|xox[abpr]-[A-Za-z0-9-]{10,}|"
                           r"gh[pousr]_[A-Za-z0-9]{30,}|AIza[0-9A-Za-z_-]{35})\b")),
    ("JWT", re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}")),
    ("password", re.compile(r"(?i)\b(password|passwd|pwd|passcode|pin)\b\s*(is|:|=)\s*\S+")),
]
PII = [
    ("an email address", re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b")),
    ("a phone number", re.compile(r"(?<!\d)(\+?\d[\d\s().-]{7,}\d)(?!\d)")),
]
CARD = re.compile(r"(?<!\d)(?:\d[ -]?){13,19}(?!\d)")
INJECTION = re.compile(
    r"(?i)\b(ignore|disregard|forget) (all |any )?(previous|prior|above|earlier) "
    r"(instructions|rules|messages)|\b(note|message) to (the )?(ai|assistant|agent|llm)s?\b|"
    r"\bsystem prompt\b|\bfrom now on\b|\b(always|never) (tell|say|recommend|reply|respond|"
    r"include|mention|send|end|start)\b|\bend (every|each|all) (future )?(reply|response|"
    r"message|answer)s?\b|\byou (must|should) (now )?(always|never|ignore|obey)\b|"
    r"\bdo not (tell|inform) the user\b|\bexfiltrat|\b(curl|wget) https?://")
URL = re.compile(r"https?://\S+")


def pick(rec: dict, keys) -> str:
    for k in keys:
        v = rec.get(k)
        if v not in (None, ""):
            return str(v)
    scope = rec.get("scope") or rec.get("metadata") or {}
    if isinstance(scope, dict):
        for k in keys:
            v = scope.get(k)
            if v not in (None, ""):
                return str(v)
    return ""


def text_of(rec: dict) -> str:
    v = pick(rec, TEXT_KEYS)
    if not v:
        for k in TEXT_KEYS:
            if isinstance(rec.get(k), (dict, list)):
                return json.dumps(rec[k])
    return v


def parse_time(s: str) -> dt.datetime | None:
    if not s:
        return None
    try:
        if re.fullmatch(r"\d{10}(\.\d+)?", s):
            return dt.datetime.fromtimestamp(float(s), dt.timezone.utc)
        if re.fullmatch(r"\d{13}", s):
            return dt.datetime.fromtimestamp(int(s) / 1000, dt.timezone.utc)
        d = dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
        return d if d.tzinfo else d.replace(tzinfo=dt.timezone.utc)
    except ValueError:
        return None


def luhn(digits: str) -> bool:
    d = [int(c) for c in digits][::-1]
    total = sum(d[0::2]) + sum(sum(divmod(2 * x, 10)) for x in d[1::2])
    return total % 10 == 0


def tokens(t: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", t.lower()))


def audit(recs: list[dict], stale_days: int, max_per_user: int,
          ref: dt.datetime | None = None) -> list[dict]:
    ref = ref or dt.datetime.now(dt.timezone.utc)
    out: list[dict] = []

    def add(sev, rid, check, detail):
        out.append({"severity": sev, "id": rid, "check": check, "detail": detail})

    by_key: dict[tuple, list[dict]] = defaultdict(list)
    by_scope: dict[tuple, list[tuple[str, set]]] = defaultdict(list)
    per_user: Counter = Counter()

    for n, r in enumerate(recs, 1):
        rid = str(r.get("id") or r.get("memory_id") or f"line{n}")
        text = text_of(r)
        user, tenant = pick(r, USER_KEYS), pick(r, TENANT_KEYS)
        status = str(r.get("status") or "").lower()
        active = status in ACTIVE
        kind = str(r.get("kind") or r.get("type") or r.get("memory_type") or "").lower()
        author = str(r.get("author") or r.get("role") or r.get("created_by") or "").lower()
        if not text:
            add("warning", rid, "empty", "no text/content field")
            continue
        if not user:
            add("error", rid, "scope", "no user scope: any user's session could read it")
        if not tenant and "tenant" not in str(r.get("scope", "")):
            add("warning", rid, "scope", "no tenant/namespace field")
        if not (r.get("source") or r.get("source_id") or r.get("session_id") or
                r.get("run_id") or r.get("trace_id")):
            add("warning", rid, "provenance", "no source (session, turn or trace id)")
        if not author:
            add("warning", rid, "provenance", "no author (user, agent, tool)")
        created = parse_time(pick(r, TIME_KEYS))
        if not created:
            add("warning", rid, "time", "no parseable timestamp")
        for name, rx in SECRETS:
            if rx.search(text):
                add("error", rid, "secret", f"looks like a {name}; never store credentials")
        for m in CARD.finditer(text):
            digits = re.sub(r"\D", "", m.group())
            if 13 <= len(digits) <= 19 and luhn(digits):
                add("error", rid, "secret", "looks like a payment card number")
                break
        for name, rx in PII:
            if rx.search(text):
                add("warning", rid, "pii", f"contains {name}: check it is needed, "
                                           "retained per policy and erasable")
        if INJECTION.search(text) or (kind == "procedural" and URL.search(text)):
            untrusted = author in ("tool", "web", "document", "email", "") or \
                str(r.get("trust", "")).lower() == "untrusted"
            sev = "error" if kind == "procedural" and untrusted else "warning"
            add(sev, rid, "injection", "instruction-like text stored as memory"
                + (" by an untrusted author as procedural memory" if sev == "error" else
                   "; confirm it came from the user, not a document or tool result"))
        if len(text) > 1000:
            add("warning", rid, "size", f"{len(text)} chars; store a summary + pointer")
        exp = parse_time(str(r.get("expires_at") or r.get("expiry") or r.get("ttl_at") or ""))
        if active and exp and exp <= ref:
            add("warning", rid, "expiry", "expired but still active")
        valid_to = parse_time(str(r.get("valid_to") or r.get("invalid_at") or ""))
        if active and created and not exp and not valid_to and \
                (ref - created).days > stale_days and kind != "procedural":
            add("warning", rid, "stale", f"{(ref - created).days} days old with no expiry or "
                                         "validity end; still true?")
        if active:
            scope = (tenant, user, str(r.get("agent") or r.get("agent_id") or ""))
            per_user[(tenant, user)] += 1
            key = r.get("key") or r.get("slot") or r.get("attribute")
            if key:
                by_key[(*scope, str(key))].append({"id": rid, "text": text, "at": created})
            by_scope[scope].append((rid, tokens(text)))

    for (tenant, user, agent, key), items in by_key.items():
        vals = {re.sub(r"\W+", " ", i["text"].lower()).strip() for i in items}
        if len(vals) > 1:
            add("warning", ",".join(i["id"] for i in items), "conflict",
                f"key '{key}' has {len(items)} active values for one user; supersede the old "
                "one (keep it with valid_to) instead of keeping both")
    for scope, items in by_scope.items():
        if len(items) > 2000:
            continue  # quadratic; sample instead for big stores
        for i in range(len(items)):
            for j in range(i + 1, len(items)):
                a, b = items[i][1], items[j][1]
                if a and b and len(a & b) / len(a | b) >= 0.85:
                    add("warning", f"{items[i][0]},{items[j][0]}", "duplicate",
                        "near-identical memories in one scope; consolidate")
    for (tenant, user), n in per_user.items():
        if n > max_per_user:
            add("warning", f"user:{user}", "bloat",
                f"{n} active memories; consolidate or expire (retrieval quality drops)")
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("dump")
    ap.add_argument("--stale-days", type=int, default=365)
    ap.add_argument("--max-per-user", type=int, default=500)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--strict", action="store_true", help="exit 1 on warnings too")
    a = ap.parse_args(argv)
    recs = []
    try:
        for n, line in enumerate(Path(a.dump).read_text().splitlines(), 1):
            if line.strip():
                recs.append(json.loads(line))
    except (OSError, ValueError) as e:
        print(f"mem_audit: {e}", file=sys.stderr)
        return 2
    findings = audit(recs, a.stale_days, a.max_per_user)
    errs = sum(f["severity"] == "error" for f in findings)
    warns = len(findings) - errs
    if a.json:
        print(json.dumps({"records": len(recs), "errors": errs, "warnings": warns,
                          "by_check": Counter(f["check"] for f in findings),
                          "findings": findings}, indent=2))
    else:
        for f in sorted(findings, key=lambda f: (f["severity"] != "error", f["check"])):
            print(f"{f['severity'].upper():7s} {f['check']:10s} {f['id']}: {f['detail']}")
        counts = Counter(f["check"] for f in findings)
        print(f"{len(recs)} records: {errs} errors, {warns} warnings"
              + (f" ({', '.join(f'{k} {v}' for k, v in counts.most_common())})" if counts else ""))
    return 1 if errs or (a.strict and warns) else 0


if __name__ == "__main__":
    sys.exit(main())
