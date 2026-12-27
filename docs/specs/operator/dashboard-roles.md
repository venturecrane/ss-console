# Client portal roles

**Status:** current, checked against the code 2026-12-15.

**Spec for issue #788.** A client's own people are administrators (stored as `principal`) or staff (`staff`) on their Operator. A third stored role, `compliance`, is no longer offered to anyone new, and nobody held it on 2026-12-27. `staff` replaced the first draft's `operator` so the role would not share the product's name. This page first held a tab-by-tab permission matrix for a dashboard (Today, Queue, Memory, Voice, blind tests) that was never built; the portal is a management console, not a work surface ([ADR 0052](../../adr/0052-operator-portal-management-console-not-data-surface.md)), and the role model was re-derived from [the client portal design](../../design/operator/02-client-portal.md) §2.

## Where roles live

- **Grants:** the console D1 table `product_roles` (migration `0038_portal_clerk_subscriptions_substrate.sql`), one row per user, client, product and role. An administrator (stored as `principal`) grants and revokes roles on the Team page; the writes are `src/lib/portal/product-roles-mutations.ts`. A user may hold several roles; they add up.
- **Checks:** every Operator portal page calls `resolveOperatorAccess` (`src/lib/portal/operator-access.ts`) with the roles it admits. A user without one of them is redirected. Sign-in is Clerk.
- **`customer.yaml` `users[]`** lists the client's people with a role from the same vocabulary (`ACCEPTED_USER_ROLES` in `src/lib/operator/customer-yaml/types.ts`). The validator checks it, and the `mcp_connector` block may only grant access to an email listed there. It does not grant portal access; `product_roles` does.

## What each role may do

| Role         | Who                                                   | May operate (when SMD has switched the domain on for the client)  |
| ------------ | ----------------------------------------------------- | ----------------------------------------------------------------- |
| `principal`  | the owner or partner; the buyer                       | every switchable domain, the team, client systems and setup       |
| `staff`      | the day-to-day people                                 | `runtime` and `observability` (acting on routed work, ack, pause) |
| `compliance` | older read-only role, still stored, no longer offered | `compliance` (exporting the evidence packet)                      |

The matrix is `OPERABILITY` in `src/lib/portal/operator/client-rbac.ts`. It is one of three layers a client action passes: SMD's authority switch for the domain (`src/lib/operator/authority.ts`, the `authority:` block), this role check, and the Operator's own permissions (ADR 0056). Read access is separate: every role can read every domain except cost (`canClientRead`). While a domain's switch is off, every role sees it read-only with a way to ask SMD.

Pages that admit only administrators: OAuth connect and its callback, setup intake, and the API key page. The Compliance view and its audit record admit administrators and compliance. The rest of the Operator pages admit all three roles.

## The dedicated Compliance view (#895)

`/portal/products/operator/<instance>/compliance` groups the audit entry point, the firm's audit retention and the evidence packet for a compliance reviewer (`src/lib/portal/operator/compliance.ts`).

- **Opt-in: `customer.yaml` `compliance_enabled`** (top-level boolean, default false), read from the D1 projection. When false, the view shows an empty state that points to the activity log, which all three roles can open (`/portal/products/operator/<instance>/activity`). The flag is explicit rather than derived from "someone holds the compliance role", so separation of duties is a decision the firm makes.
- **Retention is read-only here.** It shows `memory.retention.audit_log_days` against the vertical's default (`VERTICAL_AUDIT_LOG_DAYS_DEFAULTS`), and the default when no override has projected. Changing it is a `customer.yaml` pull request ([audit-retention.md](audit-retention.md)).
