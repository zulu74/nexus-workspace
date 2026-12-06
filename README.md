# Nexus Workspace

[![CI](https://github.com/zulu74/nexus-workspace/actions/workflows/ci.yml/badge.svg)](https://github.com/zulu74/nexus-workspace/actions/workflows/ci.yml)
![License](https://img.shields.io/badge/license-MIT-blue)


A small, working "unified workspace" suite — identity/SSO, an admin
console, chat, docs, and internal mail — built to prove out a real
microservices SSO architecture end to end, not to replace Microsoft
365 or Google Workspace. Every service here is fully functional,
tested; the scope is deliberately an MVP, not a rewrite of a product
built by thousands of engineers.

Built by James Zulu ([SentinelIT NextGen](https://sentinelitnextgen.co.za)).
More security projects: [secure-ingest-vault](https://github.com/zulu74/secure-ingest-vault),
[breach-replay-aws](https://github.com/zulu74/breach-replay-aws),
[secure-cloud-landing-zone](https://github.com/zulu74/secure-cloud-landing-zone).

**The differentiator is identity.** Most "build your own Office 365"
demos skip auth and hardcode a user. This one makes identity the
actual core: one sign-on, MFA, RBAC, and an audit trail that every
other service inherits for free — because that's the part that
actually matters once real users and real data are involved.

## Architecture

```
                         ┌─────────────────────┐
                         │   identity-service    │
                         │  (the only service    │
                         │   that sees a password)│
                         │                        │
                         │  • signup / org setup  │
                         │  • login + TOTP MFA    │
                         │  • RBAC (admin/member) │
                         │  • audit log           │
                         └──────────┬─────────────┘
                                    │ issues JWT (HS256, shared secret)
                    ┌───────────────┼───────────────┬───────────────┐
                    ▼               ▼               ▼               ▼
            admin-console    chat-service     docs-service    mail-service
            (user mgmt,      (WS real-time    (versioned      (intra-org
             policy, audit    channels,        markdown        compose/
             log UI)          persisted msgs)  documents)      inbox/sent)
```

Every service downstream of identity-service **trusts the JWT and
nothing else** — it never stores a password, never calls back to
identity-service to "check" a token (it verifies the signature
locally with the shared secret), and every row it writes is scoped to
`org_id`, so one tenant can never read another tenant's data even by
guessing an ID.

## What's real vs. simplified (read this before you demo it)

| | This project | What a production version would add |
|---|---|---|
| JWT signing | HS256, one shared secret via env var | RS256 + a JWKS endpoint other services fetch/cache, so no service needs the signing key |
| Mail | Intra-org only — a row insert, not real delivery | Real SMTP/MX routing, SPF/DKIM/DMARC, spam filtering — a genuinely different, much larger system |
| Docs | New version per save, no live co-editing | Operational-transform or CRDT merge (like Google Docs/Yjs) for simultaneous editors |
| Admin console | Talks directly to identity-service's API | A dedicated backend-for-frontend, rate limiting, CSRF protection |
| MFA | TOTP (Google Authenticator-style) | + WebAuthn/passkeys, backup codes, admin-forced reset flow |

Being upfront about this list is itself the point: a junior engineer
ships the demo and calls it done; a senior one writes down exactly
where the corners were cut and why, so nobody discovers it the hard
way in production.

## What is tested, exactly

| Service | Tests | What they prove |
|---|---|---|
| identity-service | 15 | JWT secret handling, login throttling, MFA, RBAC, audit log |
| chat-service | 11 | token checks (missing, forged, expired), org isolation of channels and messages, WebSocket delivery and persistence, WebSocket rejection (bad token, other org's channel) |
| docs-service | 9 | token checks, every save is a new version and old ones survive, other orgs cannot read, write or list versions |
| mail-service | 9 | token checks, inbox/sent/read behaviour, only the recipient can mark read, no cross-org visibility |
| whole stack | CI smoke test | `docker compose up`, then signup and one call to each service |

Not covered: browser-level UI tests, load tests, and the admin console's front-end logic.
Mail does not check that a recipient exists; it only guarantees that mail is invisible
outside the sender's organisation.

Run one service's tests from inside its folder (each has its own `app` package):
`cd chat-service && pip install -r requirements-dev.txt && pytest tests`.

## Running it locally

```bash
export NEXUS_JWT_SECRET=$(openssl rand -hex 32)   # required, no default
docker compose up --build
```

Then open:
- **Admin console** — http://localhost:8000
- **Chat** — http://localhost:8002/app/
- **Docs** — http://localhost:8003/app/
- **Mail** — http://localhost:8004/app/

First run: use the admin console to "Create organization instead" and
sign up — that creates your org and your admin account. Add a second
user from the Users tab, then log into chat/docs/mail as either
account (each app has its own login screen, since each is served
independently — see "What's real vs. simplified" above for why there's
no single cross-app session yet).

## Try the security features

- **Org-wide MFA policy**: Admin console → Security Policy → toggle it
  on, then try logging in as a user without MFA enrolled — login will
  demand a code that doesn't exist yet. Enroll via "My MFA" first.
- **Audit trail**: Admin console → Audit Log. Every login, failed
  login, user creation/deactivation, and policy change is recorded
  with actor, IP, and timestamp.
- **Tenant isolation**: create a second organization (different
  domain) and confirm its chat channels, docs, and mail are completely
  invisible to the first org — same codebase, zero data leakage,
  because every query is scoped by `org_id` pulled from the verified
  JWT, never from a client-supplied value.

## CV-ready summary

> Designed and built a microservices workspace suite (identity/SSO,
> admin console, real-time chat, versioned docs, internal mail) with a
> single identity provider issuing JWTs that every downstream service
> independently verifies — implementing org-scoped multi-tenancy, RBAC,
> TOTP-based MFA, and a full security audit trail. Each service is
> independently containerized and covered by automated tests (REST and
> WebSocket), with a CI smoke test that brings up the whole stack.

## Next steps

- Browser-level UI tests and screenshots of each app.
- Swap the shared-secret JWT for RS256 + a JWKS endpoint.
- Add a lightweight API gateway / BFF so the five apps share one login
  session instead of five separate ones.
- Real SMTP delivery for mail between organizations.
- CRDT-based live co-editing for docs.
