# Authentication Architecture

## Production flow

Production authentication is provided by FastAPI Auth-v2 and PostgreSQL.
Firebase authentication routes are not registered in production, and the
frontend has no Firebase SDK dependency or authentication fallback.

Registration creates a PostgreSQL user with a normalized email, an Argon2id
password hash, `STUDENT` role, active status, and no campus assignment.
Registration payloads cannot choose a role, status, or campus. Administrators
manage roles, account status, and campus assignments through authenticated
PostgreSQL routes.

## Access tokens and sessions

Auth-v2 issues short-lived JWT access tokens signed by the API with HS256.
Tokens identify a PostgreSQL user and session; authorization uses the role and
campus values loaded from PostgreSQL, not client-supplied role claims. Protected
requests reject invalid/expired tokens, suspended users, and revoked or expired
sessions.

Refresh tokens are high-entropy random values. PostgreSQL stores only their
SHA-256 hashes. The raw refresh token is sent only in an HttpOnly cookie.
Rotation replaces tokens; reuse of a consumed token revokes its token family
and session. Logout revokes the current family, logout-all revokes all active
sessions, and password reset revokes active sessions and refresh tokens.

The browser keeps access tokens in memory. Refresh and logout require a
readable CSRF cookie and matching `X-CSRF-Token` header. Production requires
secure cookies, HTTPS, exact HTTPS CORS origins, and separate high-entropy
access, refresh, and password-reset secrets. Vercel proxies `/api/v1/*` to
Render, and production frontend builds use `/api/v1` as their API base. This
keeps the host-only refresh and readable CSRF cookies first-party to the
frontend origin and avoids third-party-cookie blocking. Keep the Render CORS
allowlist exact; do not use wildcard origins with credentials.

## Password reset

Password reset tokens are signed, expire according to
`AUTH_V2_PASSWORD_RESET_MINUTES`, and are stored only as hashes. The request
endpoint always returns the same generic response for known and unknown
accounts. Reset email is sent only to the address already stored on the
account; access to that mailbox is the verification step for setting a
password, so knowing the address alone cannot claim an account. This also
supports imported Firebase users whose PostgreSQL profile has no Auth-v2
password hash. SMTP delivery uses TLS and the configured HTTPS `FRONTEND_URL`.
New links carry the reset token in the URL fragment, which is not sent in the
HTTP request. The frontend removes both fragment and legacy query-string reset
tokens from browser history when opening the reset page. Delivery errors are
logged without recipient, token, or provider-message contents; a token whose
email delivery failed is invalidated. Production startup requires
`SMTP_HOST`, `SMTP_FROM_EMAIL`, and TLS configuration.

## API endpoints

Paths are relative to `/api/v1/auth-v2`:

| Method | Path | Purpose | Protection |
|---|---|---|---|
| POST | `/register` | Create a STUDENT account | IP rate limit |
| POST | `/login` | Authenticate and create a session | IP rate limit |
| POST | `/refresh` | Rotate refresh token | Refresh cookie + CSRF |
| POST | `/logout` | Revoke current token family | Refresh cookie + CSRF |
| POST | `/logout-all` | Revoke all user sessions | Bearer access token |
| GET | `/profile` | Read PostgreSQL profile | Bearer access token |
| PATCH | `/profile` | Update allowed profile fields | Bearer access token |
| GET | `/sessions` | List active sessions | Bearer access token |
| POST | `/password-reset/request` | Request reset email | IP rate limit |
| POST | `/password-reset/confirm` | Consume reset token | IP rate limit |
| GET | `/admin/guard-check` | Verify administrator authorization | ADMIN role |

Campus, queue, Lost & Found, announcement, event, registration, and notification
APIs are also registered under `/api/v1/auth-v2`. Production does not expose
the legacy Firebase route family.

## Frontend integration

The frontend exclusively uses Auth-v2. It restores sessions through the
refresh-cookie flow, stores access tokens in memory, and sends CSRF headers for
state-changing cookie operations. A failed Auth-v2 request never falls back to
Firebase.

## Operational limits and configuration

Sensitive authentication endpoints use the existing in-process IP
sliding-window limiter. It is not shared across multiple API instances; a
distributed limiter is still required for horizontally scaled deployments.

Production configuration must provide:

- `DATABASE_URL` pointing to PostgreSQL.
- `AUTH_V2_ENABLED=true`.
- Distinct, high-entropy values for `AUTH_V2_ACCESS_TOKEN_SECRET`,
  `AUTH_V2_REFRESH_TOKEN_SECRET`, and `AUTH_V2_PASSWORD_RESET_SECRET`.
- `AUTH_V2_COOKIE_SECURE=true` and an HTTPS frontend/CORS configuration.
- TLS-enabled SMTP settings for password-reset delivery.

Firebase credentials are not required for production startup, readiness,
authentication, or core data routes. Firebase Admin dependencies remain
optional for retained compatibility, migration tooling, and FCM.
