/*
 * Browser-side PWA glue:
 *   - Register the service worker at page load
 *   - Ask the SW to flush its outbox whenever the browser reports online
 *     (iOS fallback, since iOS has no Background Sync)
 *   - Expose an Alpine component for the in-app Install button
 */

if ("serviceWorker" in navigator) {
  window.addEventListener("load", () => {
    navigator.serviceWorker
      .register("/sw.js", { scope: "/" })
      .catch((err) => console.warn("[pwa] SW registration failed:", err));
  });

  // iOS Safari: no Background Sync. Ping the SW when we come back online.
  window.addEventListener("online", () => {
    navigator.serviceWorker.controller &&
      navigator.serviceWorker.controller.postMessage("flush-entries");
  });
}

// Alpine component: renders a "Install" button only when the browser offers
// the native install prompt (Chrome/Edge/Android). iOS users never get this
// event — they go through the walkthrough screen instead.
document.addEventListener("alpine:init", () => {
  if (typeof Alpine === "undefined") return;

  Alpine.data("installPrompt", () => ({
    canInstall: false,
    installed: false,
    deferredPrompt: null,

    init() {
      // Hide the button when already running as an installed PWA.
      const isStandalone =
        window.matchMedia("(display-mode: standalone)").matches ||
        window.navigator.standalone === true;
      if (isStandalone) {
        this.installed = true;
        return;
      }

      window.addEventListener("beforeinstallprompt", (e) => {
        e.preventDefault();
        this.deferredPrompt = e;
        this.canInstall = true;
      });

      window.addEventListener("appinstalled", () => {
        this.canInstall = false;
        this.installed = true;
        this.deferredPrompt = null;
      });
    },

    async install() {
      if (!this.deferredPrompt) return;
      this.deferredPrompt.prompt();
      try {
        await this.deferredPrompt.userChoice;
      } finally {
        this.deferredPrompt = null;
        this.canInstall = false;
      }
    },
  }));
});
