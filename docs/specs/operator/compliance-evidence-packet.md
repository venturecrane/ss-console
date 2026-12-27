# Compliance evidence packet

**Status:** current, checked against the code 2026-12-15.

The packet SMD hands a firm or its outside counsel to show what the Operator did over a period. It opens with a plain-language page a non-technical reader can follow, then the records behind it (issues #802, #894).

## How it is made

A person at SMD runs `operator/bin/generate-evidence-packet.sh`, which calls `operator/bin/lib/evidence.py`, which builds the packet with `operator/adapter/evidence/` (`packet.py`, `packet_sources.py`, `packet_render.py`, `pdf.py`, `manifest.py`, `signing.py`). There is no button for it in the admin portal.

```
generate-evidence-packet.sh --customer <slug> --matter <id|all> \
  --from <ISO> --to <ISO> --output <path.tar.gz> --actor <name>
```

Other flags (help text in `evidence.py`): `--actor-role captain|compliance`, `--pinned-head`, `--acknowledge-unattributed-gap`, `--customer-yaml`, `--audit-db`, `--read-db`. `--read-db` is the seat's audit snapshot, such as the `machine-snapshot-<date>.sqlite` that decommission writes ([audit-retention.md](audit-retention.md)).

Exit codes: `0` built; `2` bad input or no `customer.yaml`; `3` build halted (a secret found in the output, the role check failed, the export row could not be written, a matter packet that would be empty while unattributed rows exist, or a pinned head the ledger no longer contains); `4` anything else.

## What is in it

A `tar.gz` with:

| File                            | What it holds                                                                                                                                  |
| ------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------- |
| `00-README.md`                  | The plain-language first page: period, scope, what each file holds, how to check a sent body against its row, and what was and was not checked |
| `01-summary.pdf`                | The same story as a PDF                                                                                                                        |
| `03-audit-log.csv`              | The audit rows for the period and scope                                                                                                        |
| `05-customer-yaml.redacted.yml` | The seat's configuration with secrets, tokens, OAuth scopes and contact addresses removed                                                      |
| `06-memory-snapshot.json`       | Memory rules and person mappings, voice samples as metadata only                                                                               |
| `07-skill-catalog.json`         | The skills active in the period                                                                                                                |
| `09-boot-checks.csv`            | The boot invariant results ([safety-invariants.md](safety-invariants.md))                                                                      |
| `manifest.json`                 | Each file's hash, the generation details, the signer block                                                                                     |
| `manifest.sig`                  | An Ed25519 signature over the manifest, when `EVIDENCE_PACKET_SIGNING_KEY_B64` is staged                                                       |

Without a signing key the manifest says `unsigned-stub` and the packet says so on its face. The public keys are listed in `src/lib/trust/signing-keys.ts`.

## What it claims, and what it does not

- **Coverage.** The README states which rows are in scope, and for a matter packet how many rows in the period carry no matter at all, so an empty section cannot read as "nothing happened".
- **Truncation.** With `--pinned-head` (the newest `audit_head_history` row for the seat), the build proves the ledger still contains that head and halts if it does not. Without it, the packet says its audit section was not checked for truncation. The chain itself is covered in [What the audit record can and cannot prove](../../handbook/security-trust.md#what-the-audit-record-can-and-cannot-prove).
- **The export itself.** Each build writes one `COMPLIANCE_PACKET_EXPORTED` row to the `--audit-db` file on the machine that built it (default `operator/customers/<slug>/.evidence-audit.sqlite`), not to the seat's ledger.

## Separately

A client admin can read one matter's audit record in the portal (`src/pages/portal/products/operator/[instance]/compliance/audit-record.astro`). That page is not the packet.

## Not built

The earlier design had a zip delivered by email within a minute from a dashboard button, and these further files: architecture controls, a narrated audit log, engagement-letter clauses per state, the DPA, the BAA and a decommission confirmation. None of them is built. Signed agreements are kept with the engagement, not in the packet.
