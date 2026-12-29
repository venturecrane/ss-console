---
paths:
  - "src/**"
  - "wrangler.toml"
---

# The web app: routing, local dev and design system

Moved here from the root `CLAUDE.md` on 2026-12-01 so it loads when a session works on the website, admin portal or client portal, instead of on every turn.

## Three-subdomain architecture

One Astro app on Cloudflare Workers, one Worker (`ss-web`), three custom domains, routed by `src/middleware.ts`. Its header comment documents the rewrite, the Clerk-primary auth model, and the legacy magic-link fallback; `src/lib/auth/admin-session-shim.ts` is the admin bridge.

| Host                  | Serves                                   | Auth role |
| --------------------- | ---------------------------------------- | --------- |
| `smd.services`        | Marketing pages                          | Public    |
| `admin.smd.services`  | Admin portal (rewritten to `/admin/*`)  | `admin`   |
| `portal.smd.services` | Client portal (rewritten to `/portal/*`) | `client`  |

**Env vars.** `APP_BASE_URL` (marketing, SignWell webhooks), `ADMIN_BASE_URL` (OAuth redirect URI, outbound admin links; strict, no fallback), `PORTAL_BASE_URL` (portal links, falls back to `APP_BASE_URL`). See `src/lib/config/app-url.ts`.

**Env access in code.** Adapter v13 removed `Astro.locals.runtime`; import `env` from `cloudflare:workers` (typed by augmenting `Cloudflare.Env` in `src/env.d.ts`).

## Local subdomain testing

Subdomain routing does not fire at `localhost:4321`; hit `/admin/*` and `/portal/*` directly. For full-fidelity testing add `127.0.0.1 admin.localhost` and `127.0.0.1 portal.localhost` to `/etc/hosts` and set matching `ADMIN_BASE_URL` / `PORTAL_BASE_URL` in `.dev.vars`.

## Design system

Load the enterprise pattern + component catalog before any UI work: design briefs, wireframes, component generation, design-related PR review:

- Patterns (cross-venture UX problem/solution pairs): `crane_doc('global', 'design-system.patterns.index.md')`
- Components (per-venture catalog of atoms, molecules, organisms): `crane_doc('global', 'design-system.components.index.md')`

Then read `docs/style/UI-PATTERNS.md`: its "Look and feel" section and rules are this venture's design reference. Color, type and spacing values live in the `@venturecrane/tokens` package, mapped in `src/styles/global.css`.

The catalog is the shared vocabulary across all eight ventures: eight named patterns (status display by context, redundancy ban, button hierarchy, heading skip ban, typography scale, spacing rhythm, shared primitives, actions and menus) plus the components map (atoms / molecules / organisms with per-venture implementations). The catalog is a map, not a library; each venture maintains its own source. Cite a pattern by its file slug (`patterns/03-button-hierarchy.md`, etc.) when referencing it in PRs and skill output.
