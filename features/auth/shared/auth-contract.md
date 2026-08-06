# Auth contract

Implemented in `features/auth/backend/`; published in `openapi/openapi.yaml`.

- `POST /v1/users`: create account. argon2id hash — never returned, never logged,
  never echoed in an error.
- `POST /v1/auth/login`: sets an httpOnly, Secure, SameSite=Lax, 7-day session
  cookie. `INVALID_CREDENTIALS` does not distinguish an unknown email from a
  wrong password — the difference is a user-enumeration oracle.
- Mutating requests require a CSRF token (`X-CSRF-Token`).
- `sessions` stores only hashes of the cookie and CSRF token, so a database dump
  hands nobody a live session.
- `DELETE /v1/users/me` cascades, but anonymises `correction_events` rather than
  deleting them.

Cookies, not Bearer JWT: the two need different defenses and picking both means
implementing neither properly. This is API spec §11 Q4, still PROPOSED.
