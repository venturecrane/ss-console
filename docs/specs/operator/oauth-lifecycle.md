# Connector sign-ins (OAuth tokens)

**Status:** current, checked against the code 2026-12-15.

**Spec for issue #789.** How a seat gets the credential a connector signs in with, where it rests, and what happens when it stops working. The first version of this spec planned a shared token library (`operator/adapter/oauth_lifecycle.py`), a `bin/reauth-connector.sh` that emailed a re-consent link, per-connector `oauth_scopes.json` and `refresh_policy.json` files, a daily probe Worker and a scope table for fifteen vendors. None of that was built. This page describes the three paths that exist.

## The rule that holds

A client's tokens rest only on that client's own Fly volume, never in Infisical or a shared store ([ADR 0010](../../adr/0010-per-customer-oauth-token-storage.md)), and a connector's sign-in never passes through a component that can reach another client's seat ([ADR 0054](../../adr/0054-machine-hosted-oauth-callback.md), [ADR 0007](../../adr/0007-per-customer-machine-isolation.md)).

## Path 1: the firm signs in on its own seat (Smokeball)

For a connector the firm authorizes (`authorization_code`), the whole exchange happens on the seat ([ADR 0054](../../adr/0054-machine-hosted-oauth-callback.md)):

- The firm's connector app redirects to `https://hermes-<slug>.fly.dev/oauth/<connector>/callback`, a route on the seat's webhook gate.
- `operator/hermes-smd-overlay/shared/oauth_callback.py` checks the signed `state` with the seat's own key (`SMOKEBALL_OAUTH_STATE_KEY`, derived from a master and the slug, so a state made for another client cannot verify), exchanges the code with the seat's own client id and secret, and writes the refresh token to a file on the volume. It then starts the webhook reconcile so the firm's subscriptions are made at once.
- `operator/templates/entrypoint.sh` keeps that file's owner and mode at each boot. The connector (`operator/connectors/smokeball/smokeball_connector/client.py`) mints access tokens from it and keeps a rotated refresh token.

## Path 2: no consent at all (Microsoft Graph mail)

`operator/connectors/msgraph-mail` uses an app-only token minted from the tenant id and the client id and secret held as the seat's Fly secrets (`manifest.toml`). There is no refresh token and no token file; the token is fetched again when it expires. Each connector's `manifest.toml` names its `auth_model`: `client_credentials` (a token minted from a key the seat holds, as GA4 does), `static` (a key or password the firm issues, as WordPress uses), or `authorization_code` (path 1).

## Path 3: the client principal connects in the portal (Google)

The portal routes `src/pages/portal/products/operator/oauth/[connector]/index.ts` (start) and `callback.ts` admit principals only ([ADR 0036](../../adr/0036-oauth-token-relay-fly-secret-restart.md)). The callback checks the signed state (`src/lib/oauth/state.ts`, ten-minute life) and that it was issued to the signed-in user, exchanges the code through `src/lib/oauth/providers.ts` (`google-workspace`, `ms-graph`), and hands the token to `src/lib/oauth/store.ts`. The store relays only `google-workspace`: it sets the seat's `GOOGLE_TOKEN_JSON` Fly secret and restarts the Machine, and the seat decodes it. Any other provider is refused (`store_failed`). The callback writes the outcome to the console audit log (`src/lib/oauth/audit.ts`) with no token in it. Callbacks land on the portal, never on admin.

ADR 0054 records that this Worker relay needs a Fly token on the public Worker, and that it was retired for connectors for that reason. This repo cannot show whether the Worker holds that token today.

## When a token stops working

The pager emails SMD twice over. `connector_token_expiring` warns before a stored sign-in runs out (today Smokeball's, five days ahead), from the file age each heartbeat carries (`shared/connector_check.py`, `workers/fleet-alerts/src/token-expiry.ts`). `connector_down` fires when a connector keeps failing (ADR 0080, `workers/fleet-alerts/src/index.ts`). A new consent is a fresh run of the path above.

The audit record does not say it: the vocabulary has `CONNECTOR_AUTH_EXPIRED`, `CONNECTOR_AUTH_RESTORED` and `CONNECTOR_TOKEN_REFRESHED` (`operator/contracts/audit-action-vocabulary.json`), and no seat code writes them (2026-12-15).
