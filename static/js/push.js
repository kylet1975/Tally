/*
 * Phase G — Web Push client glue.
 *
 * Two Alpine components:
 *   - `pushBanner`   : the "want a daily nudge?" banner on Today. Shown
 *                      only after the user's first entry this session AND
 *                      only when notifications are still at the default
 *                      permission (not granted, not denied).
 *   - `pushSubscriber`: the explicit enable/disable toggle on the
 *                      Notifications settings page. Also handles the
 *                      actual browser-side subscription flow.
 *
 * Both share the `subscribeFlow()` helper below.
 */

const VAPID_PUBLIC_KEY = document
  .querySelector('meta[name="vapid-public-key"]')
  ?.getAttribute("content") || "";

function urlBase64ToUint8Array(base64) {
  const padding = "=".repeat((4 - (base64.length % 4)) % 4);
  const b64 = (base64 + padding).replace(/-/g, "+").replace(/_/g, "/");
  const raw = atob(b64);
  const out = new Uint8Array(raw.length);
  for (let i = 0; i < raw.length; i++) out[i] = raw.charCodeAt(i);
  return out;
}

function csrfToken() {
  return document.querySelector('meta[name="csrf-token"]')?.getAttribute("content") || "";
}

function pushSupported() {
  return (
    "serviceWorker" in navigator &&
    "PushManager" in window &&
    "Notification" in window &&
    !!VAPID_PUBLIC_KEY
  );
}

async function subscribeFlow() {
  if (!pushSupported()) return { ok: false, reason: "unsupported" };

  const perm = await Notification.requestPermission();
  if (perm !== "granted") return { ok: false, reason: "denied" };

  const reg = await navigator.serviceWorker.ready;
  const sub = await reg.pushManager.subscribe({
    userVisibleOnly: true,
    applicationServerKey: urlBase64ToUint8Array(VAPID_PUBLIC_KEY),
  });

  const res = await fetch("/push/subscribe/", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "X-CSRFToken": csrfToken(),
    },
    body: JSON.stringify(sub.toJSON ? sub.toJSON() : sub),
  });
  if (!res.ok) return { ok: false, reason: "server" };
  return { ok: true, subscription: sub };
}

async function unsubscribeFlow() {
  if (!pushSupported()) return { ok: false };
  const reg = await navigator.serviceWorker.ready;
  const sub = await reg.pushManager.getSubscription();
  if (!sub) return { ok: true };
  await sub.unsubscribe();
  await fetch("/push/unsubscribe/", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "X-CSRFToken": csrfToken(),
    },
    body: JSON.stringify({ endpoint: sub.endpoint }),
  });
  return { ok: true };
}

document.addEventListener("alpine:init", () => {
  if (typeof Alpine === "undefined") return;

  // Today-screen banner: nudge the user to enable push after their first tap.
  Alpine.data("pushBanner", () => ({
    visible: false,
    supported: pushSupported(),

    init() {
      if (!this.supported) return;
      if (Notification.permission !== "default") return;

      // Appear only after an HTMX swap on a habit row (the user just logged).
      // One-time per session via sessionStorage.
      if (sessionStorage.getItem("tally.pushBannerShown")) return;

      document.body.addEventListener("htmx:afterSwap", (evt) => {
        const target = evt.target;
        if (target && target.classList && target.classList.contains("habit-row")) {
          this.visible = true;
          sessionStorage.setItem("tally.pushBannerShown", "1");
        }
      });
    },

    dismiss() { this.visible = false; },

    async enable() {
      const result = await subscribeFlow();
      this.visible = false;
      if (result.ok) {
        // Lightweight feedback. Could be an in-page message later.
        alert("Notifications on. You'll see your daily nudges from now on.");
      } else if (result.reason === "denied") {
        alert("Notifications blocked. You can turn them on later in Settings → Notifications.");
      }
    },
  }));

  // Explicit toggle on the Settings → Notifications page.
  Alpine.data("pushSubscriber", () => ({
    supported: pushSupported(),
    subscribed: false,

    async init() {
      if (!this.supported) return;
      const reg = await navigator.serviceWorker.ready;
      const sub = await reg.pushManager.getSubscription();
      this.subscribed = sub !== null;
    },

    async subscribe() {
      const result = await subscribeFlow();
      if (result.ok) this.subscribed = true;
    },

    async unsubscribe() {
      await unsubscribeFlow();
      this.subscribed = false;
    },
  }));
});
