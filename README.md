# Tally

**A habit tracking and building app.** One tap per habit, one screen a day — small enough to actually use, effective enough to bring value.

**▶ Try it:** [web-production-b1c719.up.railway.app](https://web-production-b1c719.up.railway.app/) — sign up on your phone, then add it to your home screen.

Built by [@kylet1975](https://github.com/kylet1975).

Make it painless to track the handful of habits you actually care about on your phone. Pick from a short library of templates (or build your own), commit each morning to the habits you're taking on today, log them in one tap, and watch honest streaks fill in. Reminders land where you already look. No points, no badges — just honest counts.

---

## Features

- **Today screen** — every habit you've committed to today, one tap to log. HTMX swaps, no page reloads.
- **Commit, then enforce** — each morning, pick the habits you're taking on today. Streaks only hold you to what you picked. Cadence (daily, weekdays, `MWF`, …) is a suggested pattern, not a trap. Background in [docs/decisions/0002-armed-day-model.md](docs/decisions/0002-armed-day-model.md).
- **Habit library** — preset templates with search and filters. Templates are starting points; edit the target to fit you.
- **Focus page** — swipe right on a habit for its streaks, completion rates, best weekday and hour, an hour-of-day histogram, and your notes.
- **Journal notes** — an optional short note on any logged entry.
- **Conditional habits** — "if I work out, I get ice cream" (reward) or "if I skip X, I owe Y" (consequence, with a grace window).
- **Reminders** — Web Push: a morning "pick today's habits" nudge at your chosen time, an afternoon check-in if you haven't picked yet, per-habit reminders, and streak milestones (7 / 21 / 50 / 100).
- **Learn tab** — short lessons on how habits form and stick.
- **Installable PWA** — add Tally (or a single habit) to your home screen.
- **Calendar sync** — optional Outlook, Google, or Apple (ICS) calendar integration.

---

## Run it locally

Requires **Python 3.12+** and nothing else.

```bash
git clone https://github.com/kylet1975/Tally.git
cd Tally
```

```bash
cp .env.example .env             # Windows (PowerShell/cmd): copy .env.example .env
python -m venv .venv
source .venv/bin/activate        # Windows (PowerShell/cmd): .venv\Scripts\activate
                                  # Windows (Git Bash): source .venv/Scripts/activate

pip install -r requirements.txt
python manage.py migrate         # creates db.sqlite3
python manage.py seed_demo       # loads the habit library + a ready-made demo account
python manage.py runserver
```

Open **http://localhost:8000** and sign in with the demo account:

| Email | Password |
|---|---|
| `demo@tally.local` | `tallydemo123` |

It's already email-verified and has three daily habits (Water, Read,
Workout) with two weeks of history, gaps included, so streaks and the focus
page have something to show. Today is left unlogged so you can tap. Re-run
`seed_demo` any time to reset it. The command refuses to run with
`DEBUG` off, so this password never exists on a deployed app.

> **Want to try sign-up too?** Create an account on the sign-up screen. Local
> development prints email to the terminal instead of sending it, so look in
> the `runserver` output for the `/verify/` URL and paste it into your browser.
> The verification email is sent once, at sign-up. Signing in never sends one.

### Secrets

**None are needed to run Tally locally.** The copied `.env` works as is.
Its values are blank except three plain email defaults (port 587, TLS on, 10s
timeout), and with blanks the app uses SQLite, prints email to the terminal,
and uses a development signing key. Every variable is optional locally.
Where each one comes from if you want to turn a feature on:

| Variable | Needed for | Where it comes from |
|---|---|---|
| `SECRET_KEY` | Production only | Generate: `python -c "from django.core.management.utils import get_random_secret_key as k; print(k())"` |
| `DATABASE_URL` | Production only | Railway injects it from the Postgres service. Leave blank for SQLite. |
| `ADMIN_EMAIL`, `ADMIN_PASSWORD` | Auto-created admin on deploy | You choose them. Locally, use `python manage.py createsuperuser` instead. |
| `ALLOWED_HOSTS` | Production only | Your deployed hostname(s). Dev already allows localhost. |
| `VAPID_PUBLIC_KEY`, `VAPID_PRIVATE_KEY`, `VAPID_SUBJECT` | Push notifications | Generate: `python manage.py generate_vapid_keys`. Subject is a `mailto:` address. |
| `CALENDAR_ENCRYPTION_KEY` | Calendar sync | Generate: `python manage.py generate_calendar_key` |
| `OUTLOOK_CLIENT_ID`, `OUTLOOK_CLIENT_SECRET` | Outlook calendar | Azure portal → App registrations |
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` | Google calendar | Google Cloud console → APIs & Services → Credentials |
| `EMAIL_BACKEND`, `BREVO_API_KEY` (or Resend / Postmark) | Real email in production | Brevo dashboard → SMTP & API → API keys |
| `DEFAULT_FROM_EMAIL`, `EMAIL_HOST` … `EMAIL_TIMEOUT` | Sender address / plain SMTP | Your mail provider. Unused locally. |

The comments in [`.env.example`](.env.example) explain each one in more detail.

### What to try once it's running

1. **Sign in as the demo user** — Today lists three habits, none done yet.
   (A fresh sign-up instead shows the empty state: no habits yet.)
2. **Add a habit** — *Library* tab, pick a template (or build a custom one),
   adjust the target, save.
3. **Pick today's habits** — go to `/today/pick/` and arm the habits you are
   committing to today. Tally only holds you to what you armed.
4. **Log one** — back on Today, tap a habit's circle. It fills with no
   page reload, and the "N of M done today" count updates.
5. **Add a note** — the textarea appears once a habit is logged.
6. **Open a habit's focus page** — swipe right on a row, or visit `/t/<slug>/focus/`,
   for streaks, completion rates, and the hour-of-day histogram.

### Running the tests

```bash
python manage.py test
```

About 300 tests (2 skipped on SQLite), under a minute. See [docs/test-plan.md](docs/test-plan.md)
for what they cover and what they deliberately don't.

> **If the first run seems to hang on Windows**, it is almost certainly
> Defender scanning the freshly created virtualenv. Let it finish once, or add
> your `.venv` folder to the antivirus exclusion list.

### Deploying

`config/settings/dev.py` is the default and is what the commands above use.
`config/settings/prod.py` is the production profile: Postgres, HTTPS-only
cookies, HSTS, WhiteNoise's manifest static storage, and email over an HTTPS
API. It requires `SECRET_KEY` and `DATABASE_URL` to be set. `Procfile` and
`railway.toml` configure the web service on [Railway](https://railway.app).
Railway's deploy health check requests `/health/` over plain HTTP, so prod
allows its host and exempts that path from the HTTPS redirect.

#### Scheduled jobs

Reminders and the daily loop run as management commands on a schedule.
On Railway, each one is its **own cron service** deploying this repo, with the
same environment variables as the web service. Railway does not read cron
jobs from `railway.toml`. Each command only acts on users whose local time
falls in the current 5-minute window, so all of them run every 5 minutes.

| Service | Start command | Schedule | What it does |
|---|---|---|---|
| `send-reminders` | `python manage.py send_reminders` | `*/5 * * * *` | Per-habit reminder pushes |
| `morning-push` | `python manage.py morning_push` | `*/5 * * * *` | "Pick today's habits" push at each user's chosen time |
| `afternoon-nag` | `python manage.py afternoon_nag` | `*/5 * * * *` | 4 PM nudge for users who haven't picked yet |
| `daily-rollover` | `python manage.py daily_rollover` | `*/5 * * * *` | Opens and expires conditional-habit obligations after midnight |
| `sync-pending-calendars` | `python manage.py sync_pending_calendars` | `*/5 * * * *` | Pushes changed habits to connected calendars (only needed if calendar sync is configured) |

Without these services, the app still works, but no reminders are sent and
conditional habits never open their "you owe" obligations.

---

## Clickable demo

Open [tally-demo.html](tally-demo.html) in a browser. It's a single self-contained HTML file — no server, no build step — with every screen and flow. Click the chips at the top to jump between screens, or follow the in-screen buttons. Dark mode follows your system; the **Toggle theme** button overrides it.

---

## Stack

A server-rendered Django app with HTMX for interactivity. Rationale and alternatives are in [docs/decisions/0001-django-htmx-stack.md](docs/decisions/0001-django-htmx-stack.md).

- **Django 5 (LTS)** on Python 3.12 — auth, ORM, migrations, admin, forms, CSRF, templates.
- **Postgres** in production, SQLite locally.
- **Django templates + HTMX + Alpine.js** — server-rendered HTML, HTMX for tap-to-log and inline swaps, Alpine for small client state. No build step, no SPA.
- **Custom user model + Argon2** — email as the login identifier.
- **WhiteNoise** — serves static files in production.
- **pywebpush** — self-generated VAPID keys, own subscribe endpoint and dispatch loop.
- **Management commands on a cron** — reminders, morning push, afternoon check-in, and daily rollover.
- **PWA** — manifest + hand-rolled service worker + installable per-habit URLs.

**Multi-user from day one.** Authorization is enforced in app code via `Model.objects.for_user(request.user)` on every view, and a cross-user integration test guards it. Details in [docs/03-architecture.md §4](docs/03-architecture.md#4--authorization-filter-by-requestuser-every-time).

### Where things live

```
apps/                       ← Django apps: accounts, habits, push, calendars, learn, common
config/                     ← settings (base / dev / prod), urls, wsgi
templates/, static/         ← server-rendered UI, CSS, JS, icons
tally-demo.html             ← clickable demo of every screen
docs/
├── 02-prd.md               ← product requirements
├── 03-architecture.md      ← stack, schema, authz
├── test-plan.md            ← acceptance criteria ↔ tests
├── design/ui-notes.md      ← visual language, components
└── decisions/              ← architecture decision records
.env.example                ← every env var, all optional for a local run
```

---

## Roadmap

- **UI polish on Today and Focus** — phone-width layout fixes, a clearer "done" state on each row, and a live progress summary at the top of Today.
- **A more lifelike clock** — let each habit have its own time on a given day ("Run at 7:00 today, 18:00 tomorrow") and show those times on the clock face so the day reads like a schedule.
- **Interactive Learn-tab exercises** — apply each lesson directly to a habit.
- **Show/hide password toggle** on the auth forms.
- **SMS reminders** as an alternative to push.
- **Agentic customization** — let an assistant set up and tune habits for you. The service layer is already shaped for it; see [docs/03-architecture.md §12](docs/03-architecture.md#12--deferred-agentic-surface-v2).

## Feedback

Found a bug or have an idea? [Open an issue](https://github.com/kylet1975/Tally/issues).

Copyright © 2026 Kyle Tasker. All rights reserved. The source is public to read; it is not licensed for reuse.
