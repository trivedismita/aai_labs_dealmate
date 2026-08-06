# Auth contract

- `POST /v1/users`: create account.
- `POST /v1/auth/login`: set httpOnly, Secure, SameSite=Lax 7-day session cookie.
- Mutating requests require CSRF protection.
- Password hashing: argon2id.
