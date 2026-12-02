// Vuorovarmuus, ensikäytön opastus: vaiheittainen ikkuna, joka korostaa kohdan, jota vaihe koskee.
// Näytetään automaattisesti ensimmäisellä käyntikerralla. Ohitus tai läpikäynti muistetaan
// selaimen localStorageen; jos muisti ei ole käytössä, sivu toimii silti. ?-painike avaa opastuksen uudelleen.
(function () {
  "use strict";
  const KEY = "ensikaynti-opastus";
  const STEPS = [
    { title: "Uusi asiakkuus: valitse palvelu ja kesto",
      text: "Palvelu määrää, ketkä tekijät soveltuvat (esim. toimistosiivous vain liiketiloihin sopivat).",
      targets: ["#palvelu-wrap", "#kesto-wrap"] },
    { title: "Valitse rytmi ja jakso",
      text: "Rytmi on käyntien väli. Varaus jatkuu toistaiseksi; saatavuus tarkistetaan valitulle jaksolle.",
      targets: ["#rytmi-wrap", "#janne-wrap", "#vaihe-wrap"] },
    { title: "Lue värit ja valitse ruutu",
      text: "Vihreä: sama tekijä ehtii kaikille käynneille. Keltainen: osa puuttuu, ja niille ehdotetaan tuuraajaa. " +
            "Punainen: ei varattavissa. Napauta ruutua.",
      targets: [".gridcard"] },
    { title: "Katso puutteet ja varaa",
      text: "Tähän tulevat sopivat tekijät, puuttuvat käynnit syineen ja tuuraajat. Varaus tallentuu CRM:ään.",
      targets: ["#detail"] },
    { title: "Tehdyt varaukset ja tulevat aukot",
      text: "Tehdyt varaukset -sivulla voit perua varauksen. Tulevat aukot näyttää nykyisten asiakkaiden käynnit, " +
            "joilta vakiotekijä puuttuu. Opastuksen saat uudelleen ?-painikkeesta.",
      targets: ["#nav-varaukset", "#nav-aukot"] },
  ];

  let step = 0;
  let card = null;
  let spot = null;
  let opener = null;

  function seen() {
    try { return localStorage.getItem(KEY) === "nähty"; } catch (e) { return false; }
  }
  function remember() {
    try { localStorage.setItem(KEY, "nähty"); } catch (e) { /* ei muistia: opastus näytetään uudelleen */ }
  }

  function targetsOf(s) {
    return s.targets.map((sel) => document.querySelector(sel))
      .filter((el) => el && !el.hidden && el.getClientRects().length);
  }

  // Korostus: kiinteä kehys kohteiden yhteisen alueen päällä. Kehyksen varjo himmentää muun sivun.
  function place() {
    if (!spot) return;
    const els = targetsOf(STEPS[step]);
    if (!els.length) { spot.hidden = true; return; }
    const rs = els.map((el) => el.getBoundingClientRect());
    const pad = 6;
    const top = Math.min(...rs.map((r) => r.top)) - pad;
    const left = Math.min(...rs.map((r) => r.left)) - pad;
    const bottom = Math.max(...rs.map((r) => r.bottom)) + pad;
    const right = Math.max(...rs.map((r) => r.right)) + pad;
    spot.hidden = false;
    Object.assign(spot.style, { top: top + "px", left: left + "px", width: (right - left) + "px",
                                height: (bottom - top) + "px" });
  }

  function show(n) {
    step = n;
    const s = STEPS[step];
    const last = step === STEPS.length - 1;
    card.innerHTML = `<p class="tour-count">Vaihe ${step + 1}/${STEPS.length}</p>
      <h2 id="tour-title">${s.title}</h2><p>${s.text}</p>
      <div class="tour-actions">
        <button type="button" class="secondary" data-act="skip">Ohita</button>
        <span class="tour-nav">
          ${step > 0 ? '<button type="button" class="secondary" data-act="prev">Edellinen</button>' : ""}
          <button type="button" class="primary" data-act="next">${last ? "Valmis" : "Seuraava"}</button>
        </span>
      </div>`;
    // Sivun loppuun tilaa kortin verran, jotta kohteen voi vierittää kortin yläpuolelle myös puhelimella.
    document.body.style.paddingBottom = (card.offsetHeight + 24) + "px";
    const first = targetsOf(s)[0];
    if (first) first.scrollIntoView({ block: "start", behavior: "smooth" });
    place();
    // vieritys kestää hetken: päivitetään kehys sen jälkeen
    setTimeout(place, 350);
    card.querySelector('[data-act="next"]').focus({ preventScroll: true });
  }

  function end() {
    remember();
    window.removeEventListener("scroll", place, true);
    window.removeEventListener("resize", place);
    document.removeEventListener("keydown", onKey);
    if (card) card.remove();
    if (spot) spot.remove();
    document.body.style.paddingBottom = "";
    card = spot = null;
    if (opener) opener.focus({ preventScroll: true });
  }

  function onKey(e) {
    if (e.key === "Escape") end();
  }

  function start(from) {
    if (card) end();
    opener = document.activeElement;
    spot = document.createElement("div");
    spot.className = "tour-spot";
    spot.setAttribute("aria-hidden", "true");
    card = document.createElement("div");
    card.className = "tour-card";
    card.setAttribute("role", "dialog");
    card.setAttribute("aria-labelledby", "tour-title");
    card.addEventListener("click", (e) => {
      const act = e.target.closest("[data-act]");
      if (!act) return;
      if (act.dataset.act === "skip") end();
      else if (act.dataset.act === "prev") show(Math.max(0, step - 1));
      else if (step === STEPS.length - 1) end();
      else show(step + 1);
    });
    document.body.append(spot, card);
    window.addEventListener("scroll", place, true);
    window.addEventListener("resize", place);
    document.addEventListener("keydown", onKey);
    show(from || 0);
  }

  const btn = document.getElementById("tour-open");
  if (btn) btn.addEventListener("click", () => start(0));
  if (!seen()) setTimeout(() => start(0), 400);   // annetaan kalenterin piirtyä ensin
  window.ensikayntiTour = { start };
})();
