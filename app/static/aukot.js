// Aukkojen ennakointi: "Vahvista tuuraaja" ja "Kirjaa avoimeksi tehtäväksi". Ei kehystä.
(function () {
  "use strict";
  window.addEventListener("pageshow", (e) => { if (e.persisted) location.reload(); });
  const CSRF = document.querySelector('meta[name="csrf-token"]').content;
  const newKey = () => (window.crypto && crypto.randomUUID) ? crypto.randomUUID()
    : "a" + Date.now().toString(36) + Math.random().toString(36).slice(2, 12);

  document.querySelectorAll("button.confirm").forEach((btn) => {
    const key = newKey();          // sama painike → sama avain: uudelleenyritys ei kirjaa kahdesti
    const errEl = btn.closest("li").querySelector(".err");
    btn.addEventListener("click", async () => {
      const label = btn.textContent;
      btn.disabled = true;
      btn.textContent = "Tallennetaan…";
      errEl.hidden = true;
      const d = btn.dataset;
      let r, j;
      try {
        r = await fetch("/api/aukot/vahvista", {
          method: "POST",
          headers: { "Content-Type": "application/json", Accept: "application/json", "X-CSRF-Token": CSRF },
          body: JSON.stringify({
            booking_id: +d.booking, booking_version: +d.version, date: d.date,
            cleaner_id: d.cleaner ? +d.cleaner : null,
            cleaner_version: d.cleanerVersion ? +d.cleanerVersion : null, idempotency_key: key,
          }),
        });
        const type = r.headers.get("content-type") || "";
        j = type.includes("application/json") ? await r.json() : { error: `Palvelin vastasi virheellä (${r.status}).` };
      } catch (e) {
        j = { error: "Yhteys katkesi. Yritä uudelleen: tuurausta ei kirjata kahdesti.", retry: true };
      }
      if (r && r.status === 401) { location.href = "/login"; return; }
      if (r && (r.ok || r.status === 409)) {
        if ("scrollRestoration" in history) history.scrollRestoration = "manual";
        window.scrollTo(0, 0);
        location.reload();
        return;
      }
      errEl.textContent = j.error || "Kirjaus epäonnistui.";
      errEl.hidden = false;
      btn.disabled = false;
      btn.textContent = j.retry ? "Yritä uudelleen" : label;
    });
  });
})();
