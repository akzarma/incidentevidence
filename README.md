# IncidentEvidence

[![Tests](https://github.com/akzarma/incidentevidence/actions/workflows/test.yml/badge.svg)](https://github.com/akzarma/incidentevidence/actions/workflows/test.yml) [![MIT License](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

When two incident notes disagree, a timeline alone does not say which conclusion is ready to share. IncidentEvidence turns a local JSON register of **claims**, **sources** and **recorded reviews** into a repeatable, claim-by-claim handoff report.

It shows where evidence conflicts, where only background context exists and where a source was collected after the reviewer signed off. It does **not** decide what actually happened. The analyst supplies each link and its meaning.

## Try it in a minute

Python 3.10+; no runtime dependencies, credentials, services or telemetry.

```sh
git clone https://github.com/akzarma/incidentevidence.git
cd incidentevidence
python3 -m venv .venv
. .venv/bin/activate
python -m pip install .
incident-evidence examples/tabletop.json
```

The example is a fictional scheduling exercise. The three claims have very different handoff outcomes:

| Claim | Result | What to do next |
|---|---|---|
| `claim-01` | `supported` | Its recorded review has supporting evidence and no contrary link. |
| `claim-02` | `needs-human-review` | The two sources disagree. Reconcile the discrepancy before reporting the claim. |
| `claim-03` | `not-supported` | Only contrary evidence was recorded. Do not present this claim as established. |

## Use it in an application

```python
from pathlib import Path
from incidentevidence import RegisterError, loads_register

try:
    report = loads_register(Path("examples/tabletop.json").read_bytes())
except RegisterError as exc:
    raise SystemExit(f"Invalid register: {exc}")

for claim in report["claims"]:
    if claim["status"] == "needs-human-review":
        print(claim["id"], claim["reasons"])
# claim-02 ['conflicting-evidence']
```

For an already-decoded dictionary use `assess_register(document)`. It returns a fresh, JSON-compatible object and does not mutate the input. Prefer `loads_register` for JSON text or bytes: a generic JSON decoder may already have thrown away duplicate keys.

### Use it as a pipeline gate

```sh
# The sample has two claims not marked supported. This exits 1 but writes the full report.
incident-evidence --require-supported examples/tabletop.json > report.json
# Read from standard input instead; the module entry point works too.
python -m incidentevidence - < examples/tabletop.json
```

| Exit code | Meaning |
|---|---|
| 0 | Valid register. In strict mode, at least one claim exists and every claim is marked supported. |
| 1 | Valid register, but the optional `--require-supported` policy was not met. |
| 2 | Invalid input, a file read error or a command-line usage error. |

## Version 1 input

Start with [the complete example](examples/tabletop.json). Unknown fields, dangling links and duplicate identifiers within a source or claim list are errors rather than silently ignored data.

| Object | Fields |
|---|---|
| Register | `version`: integer `1`; `sources` and `claims`: arrays. |
| Source | `id`; `origin` (which system or collection); `reference` (opaque record or version ID); `collected_at`; `sensitivity`. Each `(origin, reference)` pair must be unique. |
| Claim | `id`; `summary` (nonblank text, max 2,000 characters); `sensitivity`; `links` array; optional `review` object or null. |
| Link | `source_id` and `stance` (`supports`, `contradicts` or `context`). A source can be linked once per claim, and reused across claims. |
| Review | `by`: opaque reviewer ID; `at`: when that reviewer considered the claim and links as recorded. |

Identifiers are case-sensitive ASCII: a letter or digit followed by up to 95 letters, digits, dots, underscores, colons or hyphens. References are identifiers, not paths or URLs. Timestamps must include seconds and a known UTC offset (e.g. `2026-03-01T10:00:00Z` or `2026-03-01T15:30:00+05:30`); up to six fractional digits are accepted. Inputs may contain up to 10,000 sources, 10,000 claims, and 1,000 links per claim. JSON input is limited to 4 MiB.

## How to interpret the report

1. A claim stays `needs-human-review` if it has no recorded reviewer, no sources, only context, conflicting evidence, or any source collected after the review. The report lists each applicable reason.
2. With a recorded, chronologically valid review: supporting links and no contrary link yield `supported`; contrary links and no supporting link yield `not-supported`. Context can accompany either, but cannot resolve a conflict.
3. Sensitivity can only increase: each result inherits the highest label among the claim and **all** linked sources (`public < internal < restricted`). This is metadata, not access control.
4. Results sort by claim ID and source ID. There is no implicit current time or random ordering.

Raw summaries, origin/reference pairs, reviewer IDs and timestamps are omitted from the report. Claim and source IDs, classifications and link metadata **can still be sensitive**. Treat output accordingly. The register is a snapshot, not an authenticated chain of custody or audit log. Re-review after *any* edit; earlier timestamps cannot detect an edit, backdating, a forged review, an omitted source or a dishonest stance. The tool neither fetches records nor checks their contents. Preserve authoritative evidence separately.

## Contributing

Small fixture-driven changes are welcome. Read [CONTRIBUTING.md](CONTRIBUTING.md) and [SECURITY.md](SECURITY.md). Use invented records only. For general incident-response context, see [NIST SP 800-61 Rev. 3](https://doi.org/10.6028/NIST.SP.800-61r3); this library does not certify conformance.

[MIT license](LICENSE).

## Related projects

Complementary, independent tools for financial engineering and security-control reviews:

- [LedgerProof](https://github.com/akzarma/ledgerproof) — settlement reconciliation and double-entry ledger checks.
- [PolicyProof](https://github.com/akzarma/policyproof) — review of change approval and separation-of-duties evidence.
- [VendorBoundary](https://github.com/akzarma/vendorboundary) — vendor inventory and attestation review.
- [PrivacyScope](https://github.com/akzarma/privacyscope) — schema-based data minimisation and retention.
- [RecoveryProof](https://github.com/akzarma/recoveryproof) — synthetic restore exercise evidence and recovery objectives.

Each tool is independently installable. These are early open-source releases with synthetic examples, not audited production security products.
