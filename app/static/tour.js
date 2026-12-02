// Ensikäytön opastus: vaiheittainen ikkuna, joka korostaa kohdan, jota vaihe koskee.
// Näytetään automaattisesti ensimmäisellä käyntikerralla. Ohitus tai läpikäynti muistetaan
// selaimen localStorageen; jos muisti ei ole käytössä, sivu toimii silti. ?-painike avaa opastuksen uudelleen.
(function () {
  "use strict";
  const KEY = "ensikaynti-opastus";
  const STEPS = [
    { title: "Valitse palvelu ja kesto",
      text: "Valitse asiakkaan palvelu, esimerkiksi säännöllinen kotisiivous tai toimistosiivous, ja yhden käynnin kesto. " +
            "Toimistosiivouksessa kalenteri näyttää vain tekijät, joiden sopimukseen kuuluvat liike- ja toimitilat.",
      targets: ["#palvelu-wrap", "#kesto-wrap"] },
    { title: "Valitse jakso ja rytmi",
      text: "Rytmi kertoo käyntien välin: joka viikko, joka 2. viikko tai joka 4. viikko. Sopimusjakso on aika, " +
            "jolle varaus tehdään ja jolta vapaat ajat tarkistetaan, esimerkiksi 12 kk. Aloitusviikko valitsee A- tai B-viikot.",
      targets: ["#rytmi-wrap", "#janne-wrap", "#vaihe-wrap"] },
    { title: "Lue värit",
      text: "Vihreä: tekijä ehtii kaikille käynneille, ja luku kertoo, montako tekijää. Keltainen: vain osalle, " +
            "puuttuville ehdotetaan tuuraajaa. Punainen: ei varattavissa, ja ruutua napauttamalla näet syyn.",
      targets: [".legend"] },
    { title: "Valitse ruutu",
      text: "Rivit ovat aloitusaikoja tasatunnein ja sarakkeet arkipäiviä. Napauta ruutua, jonka asiakas haluaa.",
      targets: ["#grid"] },
    { title: "Katso tekijäehdotus ja varaa",
      text: "Tähän tulevat sopivat tekijät paremmuusjärjestyksessä perusteluineen. Valitse tekijä, täytä asiakkaan " +
            "tiedot ja kohdekortti ja varaa. Varaus tallentuu CRM:ään.",
      targets: ["#detail"] },
    { title: "Tarkista tai peru",
      text: "Tehdyt varaukset -sivulla näet varaukset CRM:stä ja voit perua varauksen. Tämän opastuksen saat " +
            "uudelleen ?-painikkeesta.",
      targets: [".navlink"] },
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
