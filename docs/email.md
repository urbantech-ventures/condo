
# Email & Notifications

The email subsystem covers three flows:

1. **Verification** during registration (a 6-digit code).
2. **Welcome** message right after the user picks their first interests.
3. **Periodic digests** of new directory sites in the user's interests.

All three are sent by `mailer.py`, which renders an HTML template and hands the
message to whatever SMTP server you have configured in the admin UI.

## SMTP configuration

The admin UI at `/admin → Users → Email Settings` writes to the `email_config`
table in `users.db`. Defaults if the table is empty:

| Key | Default | Notes |
|-----|---------|-------|
| `smtp_host` | `127.0.0.1` | local test SMTP |
| `smtp_port` | `2525` | matches `aiosmtpd` defaults |
| `smtp_user` | (empty) | optional |
| `smtp_pass` | (empty) | optional |
| `smtp_tls` | `false` | set `true` for SMTPS |
| `from_addr` | `noreply@example.invalid` | shown as the `From` header |
| `enabled` | `false` | **must be `true` for any email to actually send** |

If `enabled` is `false`, `mailer.send_email()` logs the would-be send and
returns `False` without touching the network.

### Local test SMTP

For development, run a sink with no auth on 127.0.0.1:2525:

```bash
python3 -m aiosmtpd -n -l 127.0.0.1:2525
```

Configure `enabled=true`, `smtp_host=127.0.0.1`, `smtp_port=2525` and you can
inspect every outgoing message in the terminal without delivering anything to
the real internet.

### API for SMTP config

```http
GET  /api/email/config       (admin only)  → returns the dict above
POST /api/email/config       (admin only)  body: same shape, partial OK
POST /api/email/test         (admin only)  body: {"to": "user@example.com"}
```

`/api/email/test` renders the welcome template and tries to send it; the response
is `{"ok": true}` on success, otherwise `{"ok": false}` with the error in the
server log.

## Verification flow (registration)

`/register` is a 4-step wizard:

1. Username, password, email.
2. Verification code (6 digits, sent by email).
3. Pick interest categories.
4. Pick digest frequency (daily / weekly / monthly).

The flow uses two endpoints:

### `POST /api/auth/send-code`

Body:

```json
{
  "username": "alice",
  "password": "long-enough-password",
  "email": "user@example.com",
  "interests": ["renewable-energy", "machine-learning"],
  "email_freq": "weekly"
}
```

The server validates the username, password length (≥ 8 chars), and email,
generates a random 6-digit code, stashes it in an in-memory
`_pending_verifications` dict keyed by email, and emails the code via
`mailer.verification_email()`. The pending record expires after 600 seconds
(10 minutes).

Response: `{"ok": true, "message": "Verification code sent"}`.

The frontend enforces a **30-second cooldown** before allowing the user to
request another code. There is no server-side cooldown enforcement; the limit
is purely UI.

### `POST /api/auth/register`

Body:

```json
{
  "email": "user@example.com",
  "code": "123456"
}
```

The server looks up the pending record by email, checks that:

- A record exists (else "No pending verification. Request a new code.").
- It has not expired (else "Code expired. Request a new one.").
- The code matches (else "Invalid code").

If all three pass, the account is created (`user_mgmt.create_user`), a session
cookie is issued, the profile is saved (`save_profile(email, interests,
email_freq)`), and the pending record is removed. Response includes
`Set-Cookie: session=...; Max-Age=604800` (7 days).

## Welcome email

Triggered the first time the user saves a profile with non-empty interests
(`POST /api/profile`). The template (`mailer.welcome_email()`) renders the
selected interests as colored pills:

```
Welcome to .condo, alice! Your account has been created.
We'll keep you updated on new sites matching your interests:
  [renewable-energy] [machine-learning] [...]
```

The send happens in a daemon thread so the API response does not block on SMTP.

## Digest emails

A second background thread (`mailer.email_worker()`) wakes once an hour:

```python
while True:
    time.sleep(3600)
    cfg = user_mgmt.get_email_config()
    if cfg['enabled'] != 'true':
        continue
    for u in user_mgmt.get_users_due_for_email():
        sites = _get_new_sites_for_interests(u['interests'])
        html  = mailer.update_email(u['username'], sites, u['email_freq'])
        if mailer.send_email(u['email'], subject, html):
            user_mgmt.update_last_email(u['id'])
```

`get_users_due_for_email` returns users whose `last_email` timestamp is older
than their selected frequency:

| Frequency | Interval |
|-----------|----------|
| `daily` | 86 400 s |
| `weekly` | 604 800 s |
| `monthly` | 2 592 000 s |

Users with empty `interests` or empty `email` are skipped.

The digest body (`mailer.update_email`) lists up to 20 new sites that match the
user's interests. Each row shows a 3-letter abbreviation, title, hostname, and
top-3 categories. If more than 20 match, the trailer reads "and N more...".

If no sites match this period, the digest still goes out with a "no new sites
were found" body --- this confirms the digest pipeline is alive.

## Templates

All three templates share a wrapper (`mailer._base_template`) with:

- Black header bar (`#171717`) carrying the `.condo` wordmark.
- White rounded card body.
- Footer "The Internet's Business Directory".

Verification card: large monospace 6-digit code on a soft gray background.

Welcome card: greeting + colored interest pills + "update from your profile" hint.

Digest card: numbered list of new-site rows, colored chip per row, optional
"and N more" trailer.

## Files

| File | Purpose |
|------|---------|
| `mailer.py` | Templates + `send_email` + `email_worker` |
| `users.py` | `email_config` table + `get_users_due_for_email` + `save_profile` + `update_last_email` |
| `server.py` (verification routes) | `/api/auth/send-code` + `/api/auth/register` |

## Endpoints

| Endpoint | Method | Auth | Purpose |
|----------|--------|------|---------|
| `/api/auth/send-code` | POST | none | Step 1: stash registration + email code |
| `/api/auth/register` | POST | none | Step 2: verify code + create account + session |
| `/api/email/config` | GET / POST | admin | Read or update SMTP settings |
| `/api/email/test` | POST | admin | Render + send the welcome template |

See [API reference](api.md) for the full schemas.
