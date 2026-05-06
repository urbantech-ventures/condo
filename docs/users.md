
# User Management

.condo includes a local user system backed by SQLite (`users.db`). It provides
authentication, sessions, role-based access control, per-user profiles
(interests + email digest), saved comparisons with snapshots, notifications,
invite codes, and feature gates. Optional WorkOS SSO is wired in but disabled
unless `WORKOS_API_KEY`/`WORKOS_CLIENT_ID` are present.

The implementation lives in `users.py`; routes live in `server.py`.

## Database Schema

`users.db` contains the following tables:

### `users`

| Column | Type | Description |
|--------|------|-------------|
| `id` | INTEGER | Primary key (auto-increment) |
| `username` | TEXT | Unique username |
| `password_hash` | TEXT | SHA-256 hex digest of `salt + password` |
| `salt` | TEXT | 16-byte random hex (per user) |
| `role` | TEXT | `admin` or `user` |
| `created_at` | TEXT | ISO 8601 UTC timestamp |

### `sessions`

| Column | Type | Description |
|--------|------|-------------|
| `token` | TEXT | Primary key --- 64-char random hex |
| `user_id` | INTEGER | FK → `users(id)` (CASCADE) |
| `created_at` | TEXT | ISO 8601 |
| `expires_at` | TEXT | ISO 8601 (default 7 days; 30 days when "remember") |

### `user_profiles`

| Column | Type | Description |
|--------|------|-------------|
| `user_id` | INTEGER | PK + FK → `users(id)` (CASCADE) |
| `email` | TEXT | Default `''` |
| `interests` | TEXT | JSON array of category slugs |
| `email_freq` | TEXT | `daily` / `weekly` / `monthly` (default `weekly`) |
| `last_email` | TEXT | Last digest send timestamp |

Profile rows are upserted by `user_mgmt.save_profile()`. Used by `/profile` and
the email worker.

### `email_config`

| Column | Type | Description |
|--------|------|-------------|
| `key` | TEXT | PK |
| `value` | TEXT | Setting value |

Keys: `smtp_host`, `smtp_port`, `smtp_user`, `smtp_pass`, `smtp_tls`,
`from_addr`, `enabled`. See [Email & Notifications](email.md).

### `saved_comparisons`

| Column | Type | Description |
|--------|------|-------------|
| `id` | INTEGER | PK |
| `user_id` | INTEGER | FK (CASCADE) |
| `name` | TEXT | User-given name |
| `pinned_hosts` | TEXT | JSON array |
| `created_at` | TEXT | ISO 8601 |

### `comparison_snapshots`

| Column | Type | Description |
|--------|------|-------------|
| `id` | INTEGER | PK |
| `comparison_id` | INTEGER | FK (CASCADE) |
| `snapshot_at` | TEXT | ISO 8601 |
| `data` | TEXT | JSON dump of the directory at snapshot time |

### `user_categories`

Per-user custom categories (separate from the global ones in `sites.json`).

| Column | Type | Description |
|--------|------|-------------|
| `id` | INTEGER | PK |
| `user_id` | INTEGER | FK (CASCADE) |
| `name` | TEXT | --- |
| `keywords` | TEXT | JSON array |
| `created_at` | TEXT | ISO 8601 |

### `notifications`

| Column | Type | Description |
|--------|------|-------------|
| `id` | INTEGER | PK |
| `user_id` | INTEGER | FK (CASCADE) |
| `comparison_id` | INTEGER | optional FK (CASCADE) |
| `type` | TEXT | event type tag |
| `message` | TEXT | rendered text |
| `data` | TEXT | JSON payload |
| `read` | INTEGER | 0 or 1 |
| `created_at` | TEXT | ISO 8601 |

### `invite_codes`

| Column | Type | Description |
|--------|------|-------------|
| `id` | INTEGER | PK |
| `code` | TEXT | UNIQUE invite token |
| `features` | TEXT | JSON array of feature names |
| `created_by` | INTEGER | admin FK |
| `redeemed_by` | INTEGER | user FK (nullable) |
| `created_at` / `redeemed_at` / `expires_at` | TEXT | ISO 8601 |
| `max_uses` | INTEGER | default 1 |
| `use_count` | INTEGER | default 0 |

### `user_features`

| Column | Type | Description |
|--------|------|-------------|
| `id` | INTEGER | PK |
| `user_id` | INTEGER | FK (CASCADE) |
| `feature` | TEXT | feature name |
| `granted_at` | TEXT | ISO 8601 |
| `granted_via` | INTEGER | optional FK to `invite_codes(id)` |

`UNIQUE(user_id, feature)`.

## Bootstrap

`init_db()` runs on every server start. It is safe to call repeatedly because
every `CREATE TABLE` is `IF NOT EXISTS`.

If the `users` table is empty after creating the schema, a default admin is
seeded:

| Field | Value |
|-------|-------|
| Username | `admin` |
| Password | `admin` |
| Role | `admin` |

:::{warning}
Change the default admin password the first time you log in. The credentials
are seeded only when `users.db` is brand new --- if you delete the file, the
seed runs again on next launch.
:::

## Authentication Flow

1. The user navigates to `/admin/login` or `/login`.
2. The page calls `POST /api/auth/login` with `{username, password}`.
3. On success the server creates a session token (64 hex chars), stores it
   with a 7-day expiry (30-day if `remember: true`), and sets
   `Set-Cookie: session=<token>; Path=/; HttpOnly; SameSite=Lax`.
4. Subsequent requests carry the cookie. `_get_session_user()` parses it and
   `users.get_session()` validates expiry.
5. `POST /api/auth/logout` deletes the row and clears the cookie.

For self-registration the flow is two-step (`send-code` then `register`); see
[Email & Notifications](email.md).

## Role enforcement

The helper `_require_admin()` in `server.py` is called at the top of every
admin route:

```python
if not self._require_admin():
    self._json({'error': 'admin required'}, 403); return
```

It returns the user dict on success, or `None` on failure (and the route is
expected to write the 403 response itself). Non-admin users hit any of these
endpoints and get back `{"error": "admin required"}` with status `403`.

The full admin-only list:

- All `/api/users/*` (except `/api/auth/me`)
- All `/api/discovery/*` and `/api/discover/*`
- All `/api/staging/*`
- `/api/email/config`, `/api/email/test`
- `/api/invites/*` (except `/validate`)
- `/api/features/user`, `/api/features/set`
- `/api/topology`
- `/api/categories/realestate-db` is public, but `/api/categories/add|delete`
  require any session.

## Password Hashing

```python
hash = sha256(salt + password)         # 16-byte random salt per user
secrets.compare_digest(stored, candidate)  # constant-time compare
```

This is fine for a personal LAN tool but **not** suitable for an internet-facing
deployment --- swap to bcrypt/scrypt/argon2 if you ever expose the server.

## Saved Comparisons

The pin-and-compare workflow on the search page can save its current state for
later review:

1. User pins one or more domains in the search UI.
2. Click "Save Comparison" → `POST /api/comparisons/save` with
   `{name, pinned_hosts}`.
3. Server takes an immediate snapshot (`add_snapshot`) and returns the new id.
4. `/api/comparisons` lists comparisons, `/api/comparisons/history?id=N`
   returns every snapshot, `/api/comparisons/snapshot` adds a fresh one,
   `/api/comparisons/interval` schedules automatic snapshots every N days.

A background snapshot thread runs hourly and takes a snapshot of any
comparison whose interval is due. New host matches against pinned hosts
generate notifications for the owning user.

## Invite Codes & Feature Gates

Every API/UI feature that costs CPU or external calls can be gated by a
feature flag. Available features:

| Slug | Description |
|------|-------------|
| `search` | Search & Pin |
| `finance` | Financial Data & Terminal |
| `comparisons` | Saved Comparisons & Snapshots |
| `discovery` | Site Discovery & AI |
| `email` | Email Digest & Notifications |
| `categories` | Custom Categories |

Admins generate invite codes (`/api/invites/create`) tied to a feature subset
plus optional `max_uses` and `expires_days`. New users land at
`/register?invite=CODE`; the code is validated (`/api/invites/validate`) and
redeemed (`/api/invites/redeem`) to grant the listed features.

Existing users' features can be edited directly with
`POST /api/features/set {user_id, features}` (admin).

The dispatcher `_check_feature(user, feature)` runs before any gated route.
If the user lacks the feature, the request returns 403.

## Notifications

The `notifications` table is filled by:

- The hourly snapshot worker, when a comparison gains a new high-match host.
- The discovery worker (planned), when new sites match a user's interests.

The badge in the top-right of the navbar polls `/api/notifications/count` and
shows the unread number. The list is shown on `/profile` under the
"Notifications" section.

## SSO (optional)

If `WORKOS_API_KEY` and `WORKOS_CLIENT_ID` are set in `.env`, the login page
swaps to a "Sign in with WorkOS" button. The OAuth callback is handled by
`users.handle_workos_callback`; on success a local row is created (or matched
by email) and a normal session cookie is issued.

`get_auth_provider()` returns `'workos'` or `'local'` so the login page can
adjust the UI.

## API Endpoints

See the [API reference](api.md) for the full list. Key user-related endpoints:

| Endpoint | Method | Auth | Purpose |
|----------|--------|------|---------|
| `/api/auth/login` | POST | none | Sign in (sets cookie) |
| `/api/auth/logout` | POST | session | Sign out |
| `/api/auth/me` | GET | session | Current user |
| `/api/auth/send-code` | POST | none | Step 1 of registration |
| `/api/auth/register` | POST | none | Step 2 of registration |
| `/api/auth/provider` | GET | none | Auth backend in use |
| `/api/users` | GET | admin | List users |
| `/api/users/add\|update\|password\|delete` | POST | admin | CRUD |
| `/api/profile` | GET / POST | session | Read / save profile |
| `/api/comparisons*` | various | session | Saved comparisons |
| `/api/notifications*` | various | session | Inbox |
| `/api/invites*` | various | admin (mostly) | Invite code lifecycle |
| `/api/features\|/api/features/user\|/api/features/set` | various | session / admin | Feature flags |

## Implementation Details

### SQLite configuration

```sql
PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;
```

WAL allows concurrent reads while a write is in flight (the server is
multi-threaded). `foreign_keys=ON` ensures `ON DELETE CASCADE` actually
fires.

### Snapshot storage

Each `comparison_snapshots.data` row is the full directory state as JSON.
Append-only; never updated. This makes diffing across snapshots trivial at
the cost of disk space (~MB per snapshot once the directory grows).

### Session cleanup

`get_session(token)` runs `_cleanup_expired(conn)` as a side effect on every
call, deleting any session whose `expires_at` has passed.
