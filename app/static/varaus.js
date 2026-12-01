// Varaussivu ja varauslista: perumisen vahvistusdialogi. Ei kehystä.
(function () {
  "use strict";
  // Takaisin-painikkeella selain voi palauttaa sivun välimuistista: haetaan tila CRM:stä uudelleen.
  window.addEventListener("pageshow", (e) => { if (e.persisted) location.reload(); });

  const dlg = document.getElementById("cancel-dialog");
  const openBtn = document.getElementById("cancel-open");
  if (!dlg || !openBtn) return;
  const form = document.getElementById("cancel-form");
  const msgEl = document.getElementById("cancel-msg");
  const confirmBtn = document.getElementById("cancel-confirm");
  const CSRF = document.querySelector('meta[name="csrf-token"]').content;
  // Idempotenssiavain luodaan kerran sivua kohden: uudelleenyritys ei peru kahdesti.
  const key = (window.crypto && crypto.randomUUID) ? crypto.randomUUID()
    : "p" + Date.now().toString(36) + Math.random().toString(36).slice(2, 12);

  function showErr(text) {
    msgEl.textContent = text;
    msgEl.hidden = false;
  }

  openBtn.addEventListener("click", () => {
    msgEl.hidden = true;
    if (dlg.showModal) dlg.showModal(); else dlg.setAttribute("open", "");
  });
  document.getElementById("cancel-close").addEventListener("click", () => dlg.close());

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    confirmBtn.disabled = true;
    confirmBtn.textContent = "Perutaan…";
    msgEl.hidden = true;
    let r, j;
    try {
      r = await fetch(`/api/varaus/${encodeURIComponent(dlg.dataset.id)}/peru`, {
        method: "POST",
        headers: { "Content-Type": "application/json", Accept: "application/json", "X-CSRF-Token": CSRF },
        body: JSON.stringify({ version: +dlg.dataset.version, idempotency_key: key,
                               reason: form.elements.reason.value })
      });
      const type = r.headers.get("content-type") || "";
      j = type.includes("application/json") ? await r.json()
        : { error: `Palvelin vastasi virheellä (${r.status}). Yritä uudelleen.` };
    } catch (err) {
      j = { error: "Yhteys katkesi. Yritä uudelleen: varaus perutaan vain kerran.", retry: true };
    }
    if (r && r.status === 401) { location.href = "/login"; return; }
    // Onnistui tai varausta oli muutettu (409): ladataan sivu, jolloin näkyy CRM:n tuore tila ja viesti.
    if (r && (r.ok || r.status === 409)) {
      // Viesti on sivun alussa: ei palauteta vierityskohtaa.
      if ("scrollRestoration" in history) history.scrollRestoration = "manual";
      window.scrollTo(0, 0);
      location.reload();
      return;
    }
    showErr(j.error || "Peruminen epäonnistui.");
    confirmBtn.disabled = false;
    confirmBtn.textContent = j.retry ? "Yritä uudelleen" : "Peru varaus";
  });
})();
