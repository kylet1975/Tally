# Architecture

Living draft. The clickable demo (`tally-demo.html`) is the source of truth for screens and copy; this doc is the source of truth for stack, schema, and policies. If they disagree, this doc wins for the backend and the demo wins for the UI — reconcile and update both.

> **Decision log.** The stack is **Django 5** (server-rendered templates, HTMX, Alpine.js) on Railway, with Postgres also on Railway. The rejected alternatives — managed BaaS (Supabase/Firebase) and roll-my-own-inside-Next.js — are documented in [`decisions/0001-django-htmx-stack.md`](decisions/0001-django-htmx-stack.md). The motivation is to learn a real backend framework with batteries included; "build it entirely from scratch" is explicitly deferred to a future project.

> **Scope note.** Tally is a **multi-user** app from day one. The schema below carries a `user` foreign key on every writable table; §4 and §11 explain how multi-user is enforced and how it stays safe as the app grows. An **agentic surface** (chat-driven habit management + user-controlled customization) is planned for v2 — see §12.

---

## 1 · Stack

| Layer | Choice | Why |
|---|---|---|
| Backend framework | **Django 5 (LTS)** on Python 3.11+ | Batteries included: auth, ORM, migrations, admin, forms, CSRF, templates — all first-party. Mature, well-documented, teaches patterns that carry across jobs. |

| Hosting | **Railway** | Same platform as Postgres (one dashboard, one env). Native cron for the reminder loop. Nixpacks auto-detects Django. |

| Database | **Railway Postgres** | Unchanged from the prior draft. Standard Postgres connection string. |

| ORM + migrations | **Django ORM** + `makemigrations` / `migrate` | Models are the source of truth; migrations are generated Python files committed to the repo. |

| Auth | **Django's built-in auth** with a **custom user model** (email as the identifier) | Sessions, password hashing (PBKDF2 default, swap to Argon2 via `argon2-cffi`), password reset, admin — all free. |

| Templates | **Django templates** + `{% include %}` partials for HTMX fragments | Server-renders every screen. One codebase. |

| Interactivity | **HTMX** for tap-to-log, inline edits, modal fetches; **Alpine.js** for tiny client state (toggles, chip filters) | No build step, no bundler, no SPA. Add JS where it earns its place. |

| Static files | **WhiteNoise** | Serves CSS/JS/icons from Django in prod without an S3 bucket. |

| Scheduled push | **Django management command** (`send_reminders`) invoked by **Railway cron** every 5 min | No separate worker service. Celery stays off the stack until it's actually needed. |

| Web Push | **pywebpush** | VAPID keys in env, subscription table, dispatch loop in `apps/push`. |

| Rate limiting | **django-ratelimit** | Per-IP on auth routes, per-user on write routes. |

| OAuth (calendar) | **requests-oauthlib** | Lightweight; no `django-allauth` since we don't need social login. |

| Env / secrets | **django-environ** | `.env` locally, Railway env vars in prod. |

| Prod server | **gunicorn** + **uvicorn worker** | ASGI for future async bits (push dispatch, calendar sync). |

**Rejected / not used (now):**
- **Supabase / Firebase** — would hide auth, ORM, admin. The learning return is low (I've already shipped on Firebase).
- **Roll-my-own inside Next.js** — the previous draft. Deferred; not worth the build time for this app.
- **Celery + Redis** — a correct choice at scale; overkill for a 5-min cron at this scale. Added later only if the management-command approach falls over.
- **Django REST Framework / django-ninja** — unused until the v2 agent needs a JSON API. HTMX returns HTML partials, not JSON.
- **Social OAuth libraries (django-allauth)** — only needed if we add "sign in with Google." Not in requirements.

---

## 2 · Project layout (planned)

```
tally/                              # repo root
├── manage.py
├── pyproject.toml                  # or requirements.txt
├── Procfile                        # railway process declaration
├── railway.toml                    # cron + build config
├── config/                         # Django project (not an app)
│   ├── settings/
│   │   ├── base.py
│   │   ├── dev.py                  # DEBUG=True, local DB
│   │   └── prod.py                 # Railway, WhiteNoise, secure cookies
│   ├── urls.py
│   ├── asgi.py
│   └── wsgi.py
├── apps/
│   ├── accounts/                   # custom user, profiles, sign-up/sign-in views
│   │   ├── models.py               # User(AbstractBaseUser), Profile
│   │   ├── forms.py
│   │   ├── views.py
│   │   ├── urls.py
│   │   ├── managers.py
│   │   └── tests.py
│   ├── habits/                     # trackers, entries, templates, library, today, stats
│   │   ├── models.py               # HabitTemplate, Tracker, Entry
│   │   ├── views.py                # TodayView, LibraryView, HabitFormView, StatsView
│   │   ├── forms.py                # TrackerForm (the "outline")
│   │   ├── urls.py
│   │   ├── managers.py             # Tracker.objects.for_user(user)
│   │   ├── services/
│   │   │   ├── streaks.py          # pure fn, unit-tested
│   │   │   └── logging.py          # upsert_entry(user, tracker_id, date)
│   │   ├── management/
│   │   │   └── commands/
│   │   │       ├── seed_templates.py
│   │   │       └── send_reminders.py   # Railway cron hits this
│   │   └── tests.py
│   ├── push/
│   │   ├── models.py               # PushSubscription
│   │   ├── views.py                # POST /push/subscribe
│   │   ├── services.py             # send_push(subscription, payload)
│   │   └── tests.py
│   ├── calendars/
│   │   ├── models.py               # CalendarConnection
│   │   ├── providers/{outlook.py, google.py, ics.py}
│   │   ├── views.py                # OAuth callback, ICS feed
│   │   └── services.py             # debounced sync
│   └── common/
│       ├── middleware.py           # request-id, security headers
│       ├── decorators.py           # @htmx_only, @verified_email_required
│       └── context_processors.py   # expose nav state to templates
├── templates/
│   ├── base.html                   # <head>, CSS tokens, HTMX + Alpine includes
│   ├── _partials/                  # HTMX fragments
│   │   ├── habit_row.html          # the row that tap-to-log swaps
│   │   └── streak_pill.html
│   ├── accounts/
│   │   ├── sign_in.html
│   │   ├── sign_up.html
│   │   └── verify_email.html
│   ├── habits/
│   │   ├── today.html
│   │   ├── library.html
│   │   ├── form.html
│   │   └── stats.html
│   ├── settings/
│   │   └── settings.html
│   └── pwa/
│       └── install.html
├── static/
│   ├── css/
│   │   └── tokens.css              # mirrors the demo
│   ├── js/
│   │   ├── htmx.min.js
│   │   ├── alpine.min.js
│   │   └── sw.js                   # service worker (served from root via view)
│   └── icons/
├── manifest.webmanifest            # served via a Django view at /manifest.webmanifest
└── docs/, tally-demo.html          # unchanged
```

---

## 3 · Database schema (as Django models)

Five product models + Django's built-in `auth_user` + one `vw_tracker_stats` view (unmanaged model). Everything a user writes carries a `user` FK and is filtered in app code (§4).

```python
# apps/accounts/models.py
from django.db import models
from django.contrib.auth.models import AbstractUser

class User(AbstractUser):
    # email is the login identifier; USERNAME_FIELD = "email"
    email = models.EmailField(unique=True)
    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = []
    # username inherited and kept nullable so admin still works

class Profile(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE, primary_key=True)
    display_name = models.CharField(max_length=120, blank=True)
    timezone = models.CharField(max_length=64, default="America/New_York")  # everyone on Eastern (Phase V)
    # JSONField leaves room for the v2 agent surface without a new migration
    preferences = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

# apps/habits/models.py
class HabitTemplate(models.Model):
    slug = models.SlugField(unique=True)
    name = models.CharField(max_length=120)
    description = models.CharField(max_length=240, blank=True)
    default_unit = models.CharField(max_length=32)
    default_target = models.PositiveIntegerField()
    default_cadence = models.CharField(max_length=32)   # 'daily' | 'weekdays' | 'custom:MTWRF'
    icon = models.CharField(max_length=8, blank=True)
    category = models.CharField(max_length=32, blank=True)

class Tracker(models.Model):
    user = models.ForeignKey("accounts.User", on_delete=models.CASCADE, related_name="trackers")
    template = models.ForeignKey(HabitTemplate, on_delete=models.SET_NULL, null=True, blank=True)
    slug = models.SlugField()                           # used by /t/<slug>/
    name = models.CharField(max_length=120)
    why = models.CharField(max_length=240, blank=True)
    unit = models.CharField(max_length=32)
    target = models.PositiveIntegerField()
    cadence = models.CharField(max_length=32)
    reminder_time = models.TimeField(null=True, blank=True)
    archived_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = [("user", "slug")]
        indexes = [models.Index(fields=["user"], condition=models.Q(archived_at__isnull=True),
                                name="trackers_active_user_idx")]

class Entry(models.Model):
    tracker = models.ForeignKey(Tracker, on_delete=models.CASCADE, related_name="entries")
    entry_date = models.DateField()
    value = models.PositiveIntegerField(default=1)
    logged_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = [("tracker", "entry_date")]
        indexes = [models.Index(fields=["-entry_date"])]

# apps/push/models.py
class PushSubscription(models.Model):
    user = models.ForeignKey("accounts.User", on_delete=models.CASCADE, related_name="push_subscriptions")
    endpoint = models.URLField(max_length=500)
    p256dh = models.CharField(max_length=128)
    auth = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = [("user", "endpoint")]

# apps/calendars/models.py
class CalendarConnection(models.Model):
    OUTLOOK = "outlook"; GOOGLE = "google"; APPLE_ICS = "apple-ics"
    PROVIDER_CHOICES = [(OUTLOOK, "Outlook"), (GOOGLE, "Google"), (APPLE_ICS, "Apple (ICS)")]

    user = models.ForeignKey("accounts.User", on_delete=models.CASCADE, related_name="calendar_connections")
    provider = models.CharField(max_length=16, choices=PROVIDER_CHOICES)
    account_email = models.EmailField(blank=True)
    access_token_encrypted = models.BinaryField(null=True, blank=True)
    refresh_token_encrypted = models.BinaryField(null=True, blank=True)
    expires_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = [("user", "provider", "account_email")]
```

**Dashboard view** (unmanaged — materialized by a raw SQL migration, Django just reads from it):

```sql
create view vw_tracker_stats as
select
  t.id as tracker_id,
  t.user_id,
  count(e.*) filter (where e.entry_date >= current_date - interval '14 days') as days_14,
  count(e.*) filter (where e.entry_date >= current_date - interval '30 days') as days_30,
  (
    select max(streak_len) from (
      select count(*) as streak_len from (
        select entry_date,
               entry_date - (row_number() over (order by entry_date))::int as grp
        from habits_entry
        where tracker_id = t.id and value >= t.target
      ) g
      group by grp
    ) s
  ) as longest_streak
from habits_tracker t
left join habits_entry e on e.tracker_id = t.id
group by t.id;
```

```python
# apps/habits/models.py (continued)
class TrackerStats(models.Model):
    tracker = models.OneToOneField(Tracker, on_delete=models.DO_NOTHING, primary_key=True)
    user = models.ForeignKey("accounts.User", on_delete=models.DO_NOTHING)
    days_14 = models.IntegerField()
    days_30 = models.IntegerField()
    longest_streak = models.IntegerField()

    class Meta:
        managed = False
        db_table = "vw_tracker_stats"
```

---

## 4 · Authorization (filter by `request.user`, every time)

Django's auth gives us `request.user` on every view. The rule: **every queryset that touches a user-owned model filters by `request.user`.** Codified in a custom manager so views don't accidentally bypass it:

```python
# apps/habits/managers.py
class TrackerManager(models.Manager):
    def for_user(self, user):
        return self.get_queryset().filter(user=user)
```

Every view starts with:

```python
@login_required
@verified_email_required
def today(request):
    trackers = Tracker.objects.for_user(request.user).filter(archived_at__isnull=True)
    ...
```

**Enforcement mechanics:**
- `@login_required` on every app view (`LOGIN_URL = "/sign-in"`).
- `@verified_email_required` (custom decorator) bounces unverified users to a "check your email" page.
- An integration test seeds users A and B, logs in as A, and asserts A cannot GET/POST/PATCH/DELETE B's trackers, entries, push subs, or calendar connections. This test is non-negotiable (§11).
- A code-review rule / `pre-commit` check greps for `Tracker.objects.all(` and `Entry.objects.all(` in `apps/` and fails if either appears outside `apps/habits/managers.py`.

Why not Django's permission objects (`has_perm` etc.)? Django permissions are per-model, not per-object. Per-object permissions would need `django-guardian` or similar; `for_user()` filter is simpler and matches the "every row has a user" shape of the data.

---

## 5 · Streaks

Streak = longest run of consecutive days where `entry.value >= tracker.target`. Computed server-side by the SQL view in §3 (`vw_tracker_stats` → `TrackerStats`), rendered by the Stats template, and included inline on the Today row via HTMX fragment.

A pure Python version lives at `apps/habits/services/streaks.py` for unit tests covering: empty, single day, broken-by-one, DST boundary, timezone edge at midnight.

Milestones (7, 21, 50, 100) are checked **inside the Entry save path** (`services/logging.py`): after a successful upsert, if the streak crosses a threshold, enqueue a Web Push via `apps.push.services`.

---

## 6 · HTMX interaction model

The point of HTMX is: no JSON API, no client router, no bundler. Each interactive action is a Django view that returns an HTML partial.

| Action | URL | Returns |
|---|---|---|
| Tap-to-log on Today | `POST /habits/<id>/entries` (hx-target: the habit row) | `_partials/habit_row.html` with the new "done" state and streak |
| Add from library | `GET /habits/new?template=<slug>` | Full form page |
| Save new tracker | `POST /habits/new` | Redirect to Today (full page, `HX-Location`) |
| Edit tracker | `PATCH /habits/<id>` (via HTMX button) | Updated row partial |
| Toggle setting | `POST /settings/preferences` (hx-target: the toggle) | Updated toggle partial |

Alpine.js handles the small pieces HTMX doesn't: the active chip in the library row (`x-data="{active: 'all'}"`), the mobile nav current state, the theme toggle.

CSRF: Django's token is injected into HTMX via `hx-headers='{"X-CSRFToken": "{{ csrf_token }}"}'` in `base.html`. Don't forget this — HTMX won't send the cookie-based CSRF automatically.

---

## 7 · PWA + per-tracker URLs

- `manifest.webmanifest` served by a Django view at `/manifest.webmanifest` so query params can vary (per-tracker install URLs below).
- Service worker at `/sw.js`, also served by a Django view so it can be at the origin root (service workers can only control their directory and below).
- The service worker:
  1. Precaches the shell (`/today`, base CSS/JS, icons).
  2. Runtime-caches HTMX responses with stale-while-revalidate.
  3. Queues failed `POST /habits/<id>/entries` for background sync (`sync` event).
- A per-tracker install URL is `/t/<slug>/`. The manifest at `/manifest.webmanifest?tracker=<slug>` returns a dynamic manifest with `start_url=/t/<slug>/` and a `name` that includes the habit, so installing it from a tracker's detail page creates its own home-screen icon.

---

## 8 · Reminders & push

Owned end to end:

- Generate VAPID keys once (`python manage.py generate_vapid_keys` — a thin wrapper around `pywebpush`), store in env.
- Browser asks for permission after the user logs their first entry (not on page load).
- Subscription JSON is `POST`ed to `/push/subscribe` and written to `PushSubscription`.
- A management command, `python manage.py send_reminders`, is invoked by **Railway cron** every 5 minutes:
  - Query `Tracker.objects.filter(reminder_time__gte=..., reminder_time__lt=...)` for the current 5-min bucket in each user's timezone.
  - For each matching user, send Web Push to every row in `PushSubscription`.
  - If `pywebpush` returns 404/410, delete the stale subscription.
- Streak milestones send on write, not on schedule, from `services/logging.py`.
- The cron trigger is Railway-owned; no cron-secret header needed (Railway cron runs the command inside the Django container itself).

```toml
# railway.toml (sketch)
[deploy]
startCommand = "gunicorn config.wsgi:application --workers 2 --worker-class uvicorn.workers.UvicornWorker"

[[cron]]
name = "send-reminders"
schedule = "*/5 * * * *"
command = "python manage.py send_reminders"
```

---

## 9 · Calendar integration

- **Outlook / Google:** OAuth 2.0 against Microsoft Graph / Google Calendar APIs via `requests-oauthlib`. Tokens encrypted at rest (`cryptography.fernet`) with a key stored in env; refresh on expiry.
- **Apple:** no API — Django serves a per-user ICS feed at `/calendars/ics/<user_id>/?token=<signed>` that regenerates on tracker change. User subscribes once in Apple Calendar.
- Writes are debounced inside `services.py`: a burst of edits produces one calendar update after 10s of quiet, not one per edit. Implementation: Django cache + a management command, or just a `django-q2` task if we add that later.

---

## 10 · Secrets & environments

| Env var | Where | Notes |
|---|---|---|
| `DATABASE_URL` | server | Railway Postgres connection string (parsed by `django-environ`). |
| `SECRET_KEY` | server | Django signing key. `django-admin shell -c "from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())"`. |
| `ALLOWED_HOSTS` | server | Comma-separated list (`tally.up.railway.app,localhost`). |
| `DJANGO_SETTINGS_MODULE` | server | `config.settings.prod` in prod, `config.settings.dev` locally. |
| `VAPID_PUBLIC_KEY`, `VAPID_PRIVATE_KEY` | server | Web Push. |
| `VAPID_SUBJECT` | server | `mailto:…` string required by the spec. |
| `CALENDAR_ENCRYPTION_KEY` | server | Fernet key for OAuth token storage. |
| `OUTLOOK_CLIENT_ID`, `OUTLOOK_CLIENT_SECRET` | server | OAuth. |
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` | server | OAuth. |

Local: `.env`, gitignored, loaded by `django-environ`. Prod: Railway project env vars. The `settings/prod.py` module reads all of these; `settings/dev.py` overrides for local work (`DEBUG=True`, SQLite fallback if `DATABASE_URL` is unset).

---

## 11 · Multi-user considerations

Tally is a multi-user app from day one. The pieces that matter:

- **Sign-up is open** (anyone with an email can register) but email verification is required before Today loads. Unverified users hit `templates/accounts/verify_email.html`.
- **Rate limiting** via `django-ratelimit`:
  - `/sign-up`, `/sign-in`, `/password-reset`: 6/min per IP.
  - All `POST` views in `apps/habits`: 60/min per user.
- **Argon2 password hashing.** Add `argon2-cffi` and set:

  ```python
  PASSWORD_HASHERS = [
      "django.contrib.auth.hashers.Argon2PasswordHasher",
      "django.contrib.auth.hashers.PBKDF2PasswordHasher",  # fallback for existing hashes
  ]
  ```

- **Session rotation on password change.** `update_session_auth_hash(request, user)` after `set_password` is called. Django handles this when you use the built-in form; a custom change endpoint must call it explicitly.
- **CSRF enabled everywhere.** HTMX is wired to send the token (§6). Admin, forms, and management views all check CSRF by default.
- **Secure cookies in prod**: `SESSION_COOKIE_SECURE = True`, `CSRF_COOKIE_SECURE = True`, `SECURE_SSL_REDIRECT = True`, `SECURE_HSTS_SECONDS = 31536000`.
- **Deletion.** `User.delete()` cascades across every FK (`on_delete=CASCADE`). A `/settings/delete-account/` flow confirms, requires the current password, and runs the delete inside a `transaction.atomic()`.
- **Audit log (deferred).** When the v2 agent lands, every write made on behalf of a user by the agent gets logged to an `audit_events` table along with the prompt that caused it. Scoping that in now so I don't retro-fit it later.
- **Data isolation test.** The cross-user test in §4 is the single most important test in the project. If that test is green, no user can read another user's data; if it's red, the whole app is unsafe. Run on every PR.

---

## 12 · Deferred: agentic surface (v2)

Not in v1, but shaped to receive it:

- **`Profile.preferences` is a JSONField** so the agent can read/write a user's customization (theme, default reminder time, dashboard preferences) without a migration.
- **Views are already thin wrappers over services.** The v2 agent calls the same `services.logging.upsert_entry(user, ...)` function the HTMX view calls, with the same `user` scoping — so authz in §4 covers it with zero new policy.
- **Where the LLM lives.** Server-side only. The browser talks to `/agent/`; the Django view holds the LLM API key, builds a per-user context, and runs a tool-use loop whose tools are the service functions above.
- **Model choice is a v2 decision** but Claude via the Anthropic API is the current default — the Messages API's tool-use loop fits the "user said X, call the right mutation" shape.
- **API surface for the agent.** If v2 needs a JSON API (vs the HTMX HTML approach), add `django-ninja` at that point. Not needed before.

