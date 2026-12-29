# ADR 0001 — Django + HTMX for the backend; defer "roll my own" to a future project

**Status:** Accepted (supersedes the previous "roll my own inside Next.js" decision)
**Date:** 2026-10-08
**Decider:** Kyle Tasker

---

## Context

Tally needs auth, a Postgres database, a server-rendered UI, push notifications, and (eventually) OAuth to Outlook / Google. I'm one person on a one-semester clock, supporting multiple users from day one, with an agentic v2 planned.

I iterated on this choice twice. First draft was **Supabase + Next.js** fastest and easiest was to get the app up and running. I pivoted away from it because I'd already shipped a backend-as-a-service (Firebase) and the capstone is a chance to understand the pieces those providers hide. Second draft was **build my own inside Next.js** Postgres + Auth.js + Drizzle + web-push + Vercel Cron, all written by me. The learning return was high, but the setup cost (3–5 weeks before anything habit-related gets built) was real.

This ADR replaces that second draft. The learning goal didn't go away it just moved. I want to learn **a real backend framework end-to-end** (auth, ORM, admin, forms, templates, CSRF, management commands, deployment), not the primitives those frameworks are built on top of. Building the primitives myself is a project I want to do when the semester isn't the constraint.

Options this ADR considered:

1. **Django 5 + templates + HTMX + Alpine.js on Railway.** Pure-Django server-rendered app. One codebase. Batteries included.
2. **Django + Django REST Framework** as a JSON API, with a Next.js or Vite+React SPA frontend. Keeps the demo's React feel; adds CORS, two deploys, a JS build pipeline.
3. **FastAPI + Jinja + HTMX.** More Pythonic, async-first, but auth/admin/forms/migrations are not included — I'd be back to assembling pieces, which is the thing I'm deferring.
4. **Rails or Phoenix.** Different ecosystems, same shape; chose Django because Python is the language I'll keep using afterward.
5. **Roll my own inside Next.js** (previous ADR). Deferred.
6. **Supabase + Next.js** (original). Rejected: already learned the Firebase lesson.

## Decision

Go with **option 1: Django 5 + templates + HTMX + Alpine.js on Railway**, Postgres also on Railway.

Specifically:
- **Backend framework:** Django 5 LTS, Python 3.12.
- **Database:** Railway Postgres (unchanged).
- **Frontend:** Django templates + HTMX for interactivity + Alpine.js for small client state. No SPA, no bundler.
- **Auth:** Django's built-in auth, custom user model with email as the identifier, Argon2 password hashing via `argon2-cffi`.
- **Push:** `pywebpush` + self-generated VAPID keys + `apps/push`.
- **Scheduler:** Django management command (`send_reminders`) invoked by Railway cron.
- **Admin:** Django admin, used for seeding `HabitTemplate` and ops-level inspection.

## Why

Primary reason: **learn a real backend framework end-to-end** the thing Supabase hides and the thing that assembling individual libraries doesn't teach, either. Django is the right vehicle: it's mature, well-documented, used widely in industry, and the patterns transfer (models, migrations, class-based views, forms, middleware, templates). I come out of this capstone able to open a Django codebase at a job and read it.

Secondary reasons:
- **Single codebase, single deploy.** Keeping the UI inside Django (option 1) instead of a split frontend/backend (option 2) means one language on the server, one CSRF story, one place to search when something breaks. The capstone is small; a split architecture would be more mechanics than learning.
- **HTMX fits the shape of the app.** (Found in demo build) Tap-to-log is a server-side state change that returns a small HTML fragment; that's exactly what HTMX is for. The demo's visual design ports cleanly to templates; it never needed to be an SPA.
- **The admin is free and real.** Seeding the 8 habit templates, inspecting a user's data when debugging, and ops tasks all live in `/admin/` without building a UI for them.
- **Multi-user ready.** Django's auth, sessions, CSRF, and permissions are built for multi-user from day one. Instead of writing a `scoped(userId)` helper and an ESLint rule to enforce it (previous ADR), I write a `Tracker.objects.for_user(user)` manager method and a cross-user integration test.
- **Learning return per week.** Three weeks of Django teaches me more about how a web framework works than three weeks of Auth.js + Drizzle + web-push + Vercel Cron would — because Django is a framework, not a toolbox.

## Trade-offs

- **Less learning about auth primitives.** I don't write password hashing, session cookies, or CSRF middleware; Django does. That's the trade — I'm choosing framework literacy over primitive literacy. The future "build from scratch" project is where I'll pay that bill.
- **Python on the backend, JS on the frontend.** Context-switching between the two is a small tax. HTMX reduces how much JS I actually write, which helps.
- **Vercel is out.** Django doesn't fit Vercel's serverless model well, so hosting moves to Railway (same place as the DB). Minor process change; Railway handles cron natively, which is a win.
- **No React component ecosystem.** The demo's components become templates and partials. For Tally's surface that's fine; for a richer app it would be a cost.
- **Push on iOS is finicky** regardless of framework. Expect this to be the hardest phase (unchanged from the prior ADR).
- **Scheduler is a management command, not a queue.** Simple and reliable at this scale. If reminder volume grows past what a single 5-min invocation can handle, migrate to `django-q2` or Celery. The code in `send_reminders` doesn't change.

## Consequences

- The schema moves from Drizzle TS to Django models (apps/*/models.py), with the same tables and the same user-scoping shape. The SQL view for dashboard stats stays as a raw SQL migration + unmanaged model.
- The authz pattern changes from a `scoped(userId)` helper on every query to a `for_user(user)` manager method + `@login_required` decorator on every view. Still enforced in app code; still tested with a non-negotiable cross-user integration test.
- Secrets strategy: `.env` locally (loaded by `django-environ`), Railway env vars in prod. The full list is in [`03-architecture.md §10`](../03-architecture.md#10--secrets--environments).
- The agentic v2 surface attaches via service functions (`services.logging.upsert_entry`, etc.) that the HTMX views already call; the agent's tool handlers reuse the same functions with the same `user` scoping. See [`03-architecture.md §12`](../03-architecture.md#12--deferred-agentic-surface-v2).
- The previous ADR (Auth.js + Drizzle + web-push) is now the plan for a **future side project**, where the goal is to understand the primitives. Noted here so future me doesn't rediscover the thinking from scratch.

## Revisit

Reopen this ADR if any of the following:
- Django templates + HTMX stop fitting a screen — e.g. the v2 agent's chat UI needs richer client state than Alpine can carry. If that happens, the move is to add a Vite+React island to the one page that needs it, not to rewrite the whole app.
- Shipping velocity collapses — if by the end of Phase D the Django setup has eaten weeks and the app still isn't close to functional, drop back to Supabase and ship.
- Multi-user grows beyond a few hundred and the single-container Django process starts hitting ceilings (unlikely during the capstone; worth noting).
- The agent in v2 needs a JSON API — then add `django-ninja` without changing the rest of the stack.
