# API Reference

## Authentication

Existing Firebase authentication remains at `/api/v1/auth/*` and `/api/v1/admin/*`. Its request and response contracts are unchanged.

Phase 3 additive PostgreSQL authentication is at `/api/v1/auth-v2/*`.

### Register

`POST /api/v1/auth-v2/register`

Request:

```json
{
  "name": "Student Name",
  "email": "student@example.com",
  "password": "Strong-Password-123",
  "password_confirmation": "Strong-Password-123"
}
```

Response: access token, expiry, and PostgreSQL profile. Sets HttpOnly refresh cookie and readable CSRF cookie.

### Login

`POST /api/v1/auth-v2/login`

Request:

```json
{
  "email": "student@example.com",
  "password": "Strong-Password-123"
}
```

Returns a short-lived bearer access token and sets refresh/CSRF cookies.

### Refresh

`POST /api/v1/auth-v2/refresh`

Requires the refresh cookie and `X-CSRF-Token` header. Rotates the refresh token and sets replacement cookies.

### Logout

`POST /api/v1/auth-v2/logout`

Requires the refresh cookie and matching CSRF header. Revokes the current refresh-token family.

### Logout All

`POST /api/v1/auth-v2/logout-all`

Requires bearer access authentication. Revokes all active sessions for the authenticated user.

### Profile

- `GET /api/v1/auth-v2/profile`
- `PATCH /api/v1/auth-v2/profile`

Profile updates accept only `display_name`, `photo_url`, `department`, and `year`. Role, status, campus, and email changes are prohibited.

### Sessions

`GET /api/v1/auth-v2/sessions`

Lists active sessions for the authenticated PostgreSQL user.

### Password Reset

`POST /api/v1/auth-v2/password-reset/request`

Returns a generic response. No email is sent because no email provider is configured.

`POST /api/v1/auth-v2/password-reset/confirm`

Request:

```json
{
  "token": "signed-reset-token",
  "password": "New-Strong-Password-123",
  "password_confirmation": "New-Strong-Password-123"
}
```

The reset token is expiring and single-use. Successful reset revokes all sessions and refresh tokens.

## Common Errors

Auth-v2 returns structured errors:

```json
{
  "detail": {
    "code": "INVALID_CREDENTIALS",
    "message": "Email or password is incorrect."
  }
}
```

Validation failures use HTTP 422 and a `VALIDATION_ERROR` code where explicit JSON parsing is used.

## PostgreSQL Campus Management

These additive paths use auth-v2 bearer access tokens. The existing Firebase `/api/v1/campuses/*` and `/api/v1/admin/users*` APIs remain available unchanged.

| Method | Path | Authorization | Purpose |
|---|---|---|---|
| POST | `/api/v1/auth-v2/campuses` | ADMIN | Create campus; duplicate code is 409 |
| GET | `/api/v1/auth-v2/campuses` | Any active auth-v2 user | List; non-admins only see their assigned active campus |
| GET | `/api/v1/auth-v2/campuses/{campus_id}` | ADMIN or assigned user | Detail; inaccessible campus is 404 |
| PATCH | `/api/v1/auth-v2/campuses/{campus_id}` | ADMIN | Update campus, including activation |
| GET | `/api/v1/auth-v2/campuses/members` | ADMIN | Search/filter PostgreSQL members for assignment |
| PUT | `/api/v1/auth-v2/campuses/{campus_id}/members/{uid}` | ADMIN | Assign/reassign a member; returns `{uid, campus_id, campus_name}` |
| GET | `/api/v1/auth-v2/campuses/members/{uid}/assignments` | ADMIN or target user | Read assignment history |

Non-admin campus list requests are scoped to the user's assigned active campus. Campus assignment is transactional and idempotent; history records only actual changes.
