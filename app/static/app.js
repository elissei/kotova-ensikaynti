// Ensikäynnin kalenteri: kevyt JavaScript ilman kehystä.
// Hakee näkymän komponentin JSON-reiteiltä (/api/...). Komponentti puolestaan puhuu CRM:lle adapterin kautta.
(function () {
  "use strict";
  const form = document.getElementById("q");
  const gridEl = document.getElementById("grid");
  const titleEl = document.getElementById("title");
  const detailEl = document.getElementById("detail");
  const phaseSel = document.getElementById("vaihe");
  const CSRF = document.querySelector('meta[name="csrf-token"]').content;
  const FIELDS = ["name", "address", "phone", "goals", "specifics", "dont", "area_m2", "message"];
  const serviceSel = document.getElementById("palvelu");
  const petsWrap = document.getElementById("lemmikit-wrap");
  let grid = null;            // viimeisin kalenterivastaus
  let selected = null;        // {weekday, start}
  let cellData = null;        // viimeisin ruutuvastaus
  let gridReq = 0;
  let cellReq = 0;
  // Asiakaslomakkeen luonnos säilyy, vaikka suodattimia muutetaan tai ruutu haetaan uudelleen.
  const draft = {};
  let openFor = null;         // tekijä, jonka varauslomake on auki
  let formKey = null;         // idempotenssiavain: sama lomake → sama varaus CRM:ssä
  let formCtx = null;         // mihin varaukseen avain liittyy

  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
  })[c]);

  function params() {
    const fd = new FormData(form);
    const p = {};
    for (const [k, v] of fd.entries()) p[k] = v;
    return p;
  }
  const qs = (p) => new URLSearchParams(p).toString();

  function newKey() {
    if (window.crypto && crypto.randomUUID) return crypto.randomUUID();
    return "k" + Date.now().toString(36) + Math.random().toString(36).slice(2, 12);
  }

  // Vastaus luetaan JSONina vain, jos palvelin todella palautti JSONia (esim. välityspalvelimen
  // virhesivu on HTML).
  async function readJSON(r) {
    const type = r.headers.get("content-type") || "";
    if (!type.includes("application/json")) {
      return { error: r.ok ? "Odottamaton vastaus palvelimelta." : `Palvelin vastasi virheellä (${r.status}). Yritä uudelleen.` };
    }
    try { return await r.json(); } catch (e) { return { error: "Vastausta ei voitu lukea." }; }
  }

  async function getJSON(url) {
    const r = await fetch(url, { headers: { Accept: "application/json" } });
    if (r.status === 401) { location.href = "/login"; throw new Error("401"); }
    const j = await readJSON(r);
    if (!r.ok) throw new Error(j.error || j.detail || r.statusText);
    return j;
  }

  // Valinnat osoiteriville: paluu varaussivulta tai sivun päivitys säilyttää näkymän.
  // Jos osoitteessa ei ole valintoja (esim. linkki "Kalenteriin" varauslistalta), käytetään istunnon
  // viimeisimpiä valintoja. Muisti on vain selaimen välilehdellä, ei kalenteridataa.
  const VIEW_KEY = "ensikaynti-nakyma";
  function restoreParams() {
    let search = location.search;
    if (!search) {
      try { search = sessionStorage.getItem(VIEW_KEY) || ""; } catch (e) { search = ""; }
    }
    const u = new URLSearchParams(search);
    for (const [k, v] of u.entries()) {
      form.querySelectorAll(`[name="${CSS.escape(k)}"]`).forEach((el) => {
        if (el.type === "radio") el.checked = el.value === v;
        else if (el.type === "checkbox") el.checked = v === el.value;
        else if (el.tagName === "SELECT" && el.name === "vaihe") el.innerHTML = `<option value="${esc(v)}">…</option>`;
        else el.value = v;
      });
    }
  }

  // ---------------------------------------------------------------- kalenteri
  async function loadGrid(opts = {}) {
    const my = ++gridReq;
    history.replaceState(null, "", "/?" + qs(params()));
    try { sessionStorage.setItem(VIEW_KEY, "?" + qs(params())); } catch (e) { /* ei muistia: oletusnäkymä */ }
    gridEl.classList.add("loading");
    try {
      const g = await getJSON("/api/kalenteri?" + qs(params()));
      if (my !== gridReq) return;
      const before = grid;
      grid = g;
      renderPhases(g);
      // Rivit riippuvat käynnin kestosta: jos valittu aloitus ei enää ole kalenterissa, valinta poistuu.
      if (selected && !g.rows.some((r) => r.start === selected.start)) {
        selected = null;
        openFor = null;
        detailEl.classList.add("empty");
        detailEl.innerHTML = '<p class="muted">Valittu aloitusaika ei sovi tälle kestolle. Napauta uutta ruutua.</p>';
      }
      renderGrid(g, opts.highlight ? before : null);
      if (selected && !opts.keepDetail) loadCell(selected.weekday, selected.start, { quiet: true });
    } catch (e) {
      if (e.message !== "401" && my === gridReq) titleEl.textContent = "Virhe: " + e.message;
    } finally {
      if (my === gridReq) gridEl.classList.remove("loading");
    }
  }

  function renderPhases(g) {
    const html = g.phases.map((p) => `<option value="${p.value}">${esc(p.label)}</option>`).join("");
    if (phaseSel.innerHTML !== html) phaseSel.innerHTML = html;
    phaseSel.value = String(g.phase);
    phaseSel.disabled = g.phases.length < 2;
  }

  function cellText(c) {
    if (c.status === "green") return `<b>${c.count}</b><small>${c.count === 1 ? "tekijä" : "tekijää"}</small>`;
    if (c.status === "yellow") return `<b>${c.count}</b><small>${c.covered}/${c.total} vk</small>`;
    return `<b aria-hidden="true">–</b><small>${esc(c.short)}</small>`;
  }
  const statusWord = { green: "vapaa koko jaksolle", yellow: "osittain vapaa", red: "ei varattavissa" };

  function renderGrid(g, before) {
    titleEl.textContent = g.title;
    let html = '<div class="gh"></div>' + g.days.map((d) => `<div class="gh">${esc(d)}</div>`).join("");
    g.rows.forEach((row) => {
      const b = row.start;
      html += `<div class="bh">${esc(row.label)}</div>`;
      g.days.forEach((_, wd) => {
        const c = g.cells.find((x) => x.weekday === wd && x.start === b);
        const prev = before && before.cells.find((x) => x.weekday === wd && x.start === b);
        const changed = prev && (prev.count !== c.count || prev.status !== c.status);
        const sel = selected && selected.weekday === wd && selected.start === b;
        const what = c.status === "red" ? esc(c.reason) : c.count + (c.count === 1 ? " tekijä" : " tekijää");
        html += `<button type="button" class="cell ${c.status}${sel ? " sel" : ""}${changed ? " changed" : ""}"
          data-wd="${wd}" data-s="${b}" aria-label="${esc(c.label)}: ${statusWord[c.status]}, ${what}">
          ${cellText(c)}</button>`;
      });
    });
    gridEl.innerHTML = html;
  }

  gridEl.addEventListener("click", (e) => {
    const btn = e.target.closest(".cell");
    if (!btn) return;
    selected = { weekday: +btn.dataset.wd, start: +btn.dataset.s };
    gridEl.querySelectorAll(".cell.sel").forEach((x) => x.classList.remove("sel"));
    btn.classList.add("sel");
    loadCell(selected.weekday, selected.start);
  });

  // Liike- ja toimitiloissa ei kysytä lemmikkiä. Palvelun työympäristö on valinnan data-env-attribuutissa.
  function syncService() {
    const opt = serviceSel.options[serviceSel.selectedIndex];
    if (!opt || opt.disabled) serviceSel.value = "kotisiivous";
    const business = (serviceSel.options[serviceSel.selectedIndex].dataset.env || "koti") === "liike";
    petsWrap.hidden = business;
    if (business) form.elements.lemmikit.checked = false;
  }

  form.addEventListener("change", (e) => {
    if (e.target.name === "rytmi") phaseSel.value = "0";
    if (e.target.name === "palvelu") syncService();
    loadGrid();
  });

  // ---------------------------------------------------------------- ruutu
  async function loadCell(wd, start, opts = {}) {
    const my = ++cellReq;
    if (!opts.quiet) detailEl.innerHTML = '<p class="muted">Haetaan tekijöitä…</p>';
    detailEl.classList.remove("empty");
    try {
      const d = await getJSON("/api/ruutu?" + qs({ ...params(), pv: wd, alku: start }));
      if (my !== cellReq) return;          // käyttäjä ehti valita toisen ruudun
      cellData = d;
      renderDetail(d, opts.message);
      if (opts.scroll || (!opts.quiet && window.matchMedia("(max-width: 899px)").matches)) {
        detailEl.scrollIntoView({ behavior: "smooth", block: "start" });
      }
    } catch (e) {
      if (e.message !== "401" && my === cellReq) detailEl.innerHTML = `<p class="flash err">${esc(e.message)}</p>`;
    }
  }

  function renderDetail(d, message) {
    const c = d.cell;
    let html = `<header class="dh ${c.status}"><h2>${esc(d.title)}</h2><p class="small">${esc(d.subtitle)}</p></header>`;
    if (message) html += message;
    if (c.status === "red") {
      html += `<div class="redbox"><p><b>Ei varattavissa: ${esc(c.reason)}.</b></p>`;
      if (d.reason_lines.length) html += `<ul class="small">${d.reason_lines.map((l) => `<li>${esc(l)}</li>`).join("")}</ul>`;
      html += "</div>";
      if (c.nearest) {
        html += `<p>Lähin vihreä vaihtoehto: <button type="button" class="chip go" data-wd="${c.nearest.weekday}" data-s="${c.nearest.start}">${esc(c.nearest.label)} →</button></p>`;
      } else {
        html += `<p class="muted">Tällä tarkistusjaksolla ei ole vihreää ruutua. Kokeile lyhyempää jaksoa tai keltaista ruutua tuuraajan kanssa.</p>`;
      }
    } else {
      html += c.status === "yellow"
        ? `<p class="note yellow">Kukaan ei ehdi kaikille ${c.total} käynnille. Enimmillään katetaan ${c.covered}/${c.total} käyntiä; puuttuville viikoille ehdotetaan tuuraajaa, joka saa kohdekortin.</p>`
        : `<p class="note green">${c.count} ${c.count === 1 ? "tekijä ehtii" : "tekijää ehtii"} kaikille ${c.total} käynnille.</p>`;
      html += d.candidates.map((k, i) => candidateHTML(k, i)).join("");
    }
    detailEl.innerHTML = html;
    // Auki ollut lomake avataan uudelleen luonnoksen kanssa, jos tekijä on yhä listalla.
    if (openFor !== null) {
      const art = detailEl.querySelector(`.cand[data-id="${openFor}"]`);
      if (art) openBooking(openFor, art, { focus: false }); else openFor = null;
    }
  }

  const WEEK_LEGEND = `<p class="wlegend small" aria-hidden="true"><span class="wk ok">vk</span> vakiotekijä
    <span class="wk sub">vk</span> tuuraaja <span class="wk miss">vk</span> ei tekijää
    <span class="wk gap">vk</span> työsuhde päättynyt</p>`;

  function weeksHTML(k) {
    return `<div class="weeks" aria-label="Kattavuus viikoittain">` + k.weeks.map((w) => {
      const cls = w.ok ? "ok" : (w.sub ? "sub" : (w.reason_code === "sopimus" ? "gap" : "miss"));
      const tip = w.ok ? `vk ${w.week} (${w.label}): ${k.name}` :
        `vk ${w.week} (${w.label}): ${w.reason}${w.sub ? " → tuuraa " + w.sub.name : ""}`;
      return `<span class="wk ${cls}" title="${esc(tip)}">${w.week}</span>`;
    }).join("") + "</div>" + WEEK_LEGEND;
  }

  function candidateHTML(k, i) {
    const missing = k.weeks.filter((w) => !w.ok);
    let h = `<article class="cand${i === 0 ? " best" : ""}" data-id="${k.id}">
      <div class="ch"><h3>${esc(k.name)}${i === 0 ? ' <span class="tag">paras</span>' : ""}</h3>
      <span class="cov ${k.full ? "green" : "yellow"}">${k.covered}/${k.total} käyntiä</span></div>
      <ul class="notes">${k.notes.map((n) => `<li${n.startsWith("ensikäynnin") ? ' class="alert"' : ""}>${esc(n)}</li>`).join("")}</ul>`;
    if (k.start_warning) h += `<p class="warn">⚠ ${esc(k.start_warning)}</p>`;
    if (k.contract_warning) h += `<p class="warn">⚠ ${esc(k.contract_warning)}</p>`;
    if (k.contract_after_warning) h += `<p class="warn">⚠ ${esc(k.contract_after_warning)}</p>`;
    if (!k.full) {
      h += weeksHTML(k);
      h += `<ul class="miss small">` + missing.map((w) => {
        const sub = w.sub ? ` → <b>tuuraa ${esc(w.sub.name)}</b>` :
          (w.reason_code === "sopimus" ? " → <i>jatko sovitaan erikseen</i>" : " → <i>ei tuuraajaa</i>");
        return `<li>vk ${w.week} (${esc(w.label)}): ${esc(w.reason)}${sub}</li>`;
      }).join("") + `</ul>`;
      if (k.sub_people.length) {
        h += `<p class="small muted">Tuuraaja saa kohdekortin. ${k.sub_people.map((p) => `${esc(p.name)}: ${p.dates.length} käyntiä`).join(", ")}.</p>`;
      }
    }
    h += `<button type="button" class="primary pick" data-id="${k.id}">Valitse ${esc(k.name.split(" ")[0])}</button>
      <div class="bookslot"></div></article>`;
    return h;
  }

  detailEl.addEventListener("click", (e) => {
    const go = e.target.closest(".go");
    if (go) {
      selected = { weekday: +go.dataset.wd, start: +go.dataset.s };
      renderGrid(grid, null);
      loadCell(selected.weekday, selected.start);
      return;
    }
    const pick = e.target.closest(".pick");
    if (pick) openBooking(+pick.dataset.id, pick.closest(".cand"));
  });

  // ---------------------------------------------------------------- varaus
  function uncoveredCount(k, useSubs) {
    return k.missing - (useSubs ? k.substitutes.length : 0);
  }

  function openBooking(id, art, opts = {}) {
    detailEl.querySelectorAll(".bookslot").forEach((s) => (s.innerHTML = ""));
    const k = cellData.candidates.find((x) => x.id === id);
    openFor = id;
    // Uusi idempotenssiavain vain, kun varattava kokonaisuus vaihtuu.
    const ctx = JSON.stringify([params(), cellData.cell.weekday, cellData.cell.start, id]);
    if (ctx !== formCtx) { formCtx = ctx; formKey = newKey(); }
    const slot = art.querySelector(".bookslot");
    const useSubs = draft.subs !== false;
    const business = cellData.service && cellData.service.env === "liike";
    const businessFields = business ? `
      <div class="row2"><label>Neliöt * <input name="area_m2" required inputmode="numeric" pattern="[0-9]*" maxlength="6" autocomplete="off" placeholder="esim. 240"></label><span></span></div>
      <label>Viesti tekijälle <textarea name="message" rows="2" maxlength="1000" placeholder="esim. hälytys, avaimet, aukioloajat"></textarea></label>` : "";
    slot.innerHTML = `<form class="book" novalidate>
      <h4>${business ? "Yrityksen tiedot ja kohdekortti" : "Asiakkaan tiedot ja kohdekortti"}</h4>
      <p class="small muted">Varaus jatkuu toistaiseksi. Saatavuus on tarkistettu valitulle jaksolle (${esc(params().janne)} kk), ja CRM tarkistaa päällekkäisyydet myös sen jälkeen.</p>
      <label>${business ? "Yritys" : "Nimi"} * <input name="name" required maxlength="120" autocomplete="off"></label>
      <div class="row2"><label>Osoite <input name="address" maxlength="200" autocomplete="off"></label>
      <label>Puhelin <input name="phone" maxlength="40" inputmode="tel" autocomplete="off"></label></div>
      <label>Tavoitteet <textarea name="goals" rows="2" maxlength="1000" placeholder="esim. keittiö ja kylpyhuone aina perusteellisesti"></textarea></label>
      <label>Erityispiirteet <textarea name="specifics" rows="2" maxlength="1000" placeholder="esim. avain lokerossa, kissa makuuhuoneessa"></textarea></label>
      <label>Älä tee <textarea name="dont" rows="2" maxlength="1000" placeholder="esim. älä siirrä työpöydän papereita"></textarea></label>${businessFields}
      ${k.substitutes.length ? `<label class="check"><input type="checkbox" name="subs" ${useSubs ? "checked" : ""}> Tuuraajat ehdotuksen mukaan (${k.substitutes.length} käyntiä)</label>` : ""}
      ${k.start_warning ? `<label class="check warnbox"><input type="checkbox" name="ack_start"> Vahvistan: vakiotekijä aloittaa myöhemmin, ensimmäiset käynnit hoitaa joku muu</label>` : ""}
      ${k.contract_after_warning ? `<p class="warn">⚠ ${esc(k.contract_after_warning)}</p>` : ""}
      ${k.contract_warning ? `<label class="check warnbox"><input type="checkbox" name="ack_contract"> Sovin jatkosta tietoisesti: sopimuksen päättymisen jälkeen tekijä sovitaan erikseen</label>` : ""}
      <div class="uncovered"></div>
      <label class="check"><input type="checkbox" name="assessment" ${draft.assessment ? "checked" : ""}> Aloita ilmaisella arviointikäynnillä (1 h)</label>
      <p class="small muted assess-note" hidden></p>
      <p class="err small" role="alert" hidden></p>
      <button type="submit" class="primary">Varaa ${esc(k.name)}</button>
    </form>`;
    const f = slot.querySelector("form");
    FIELDS.forEach((n) => { if (draft[n] && f.elements[n]) f.elements[n].value = draft[n]; });
    const refreshUncovered = () => {
      const subsBox = f.elements.subs;
      const n = uncoveredCount(k, subsBox ? subsBox.checked : false);
      const box = f.querySelector(".uncovered");
      const was = f.elements.ack_uncovered ? f.elements.ack_uncovered.checked : false;
      box.innerHTML = n > 0 ? `<p class="warn">⚠ ${n} käyntiä jää ilman tekijää. Ne kirjataan CRM:ään avoimiksi tehtäviksi, ja toimisto sopii niistä erikseen.</p>
        <label class="check warnbox"><input type="checkbox" name="ack_uncovered" ${was ? "checked" : ""}> Vahvistan: ${n} käyntiä jää avoimiksi</label>` : "";
    };
    refreshUncovered();
    f.addEventListener("input", () => {
      FIELDS.forEach((n) => { if (f.elements[n]) draft[n] = f.elements[n].value; });
      if (f.elements.subs) draft.subs = f.elements.subs.checked;
    });
    const refreshAssessment = () => {
      const note = f.querySelector(".assess-note");
      note.hidden = !f.elements.assessment.checked;
      if (note.hidden) return;
      // Arviointikäynti: sama viikonpäivä ja kellonaika viikkoa ennen sarjan ensimmäistä käyntiä.
      const a = new Date(cellData.first_date + "T12:00:00");
      a.setDate(a.getDate() - 7);
      const s0 = cellData.cell.start;
      const hm = (m) => (m % 60 ? `${Math.floor(m / 60)}.${String(m % 60).padStart(2, "0")}` : `${m / 60}`);
      note.textContent = `Arviointikäynti ${["su", "ma", "ti", "ke", "to", "pe", "la"][a.getDay()]} ${a.getDate()}.${a.getMonth() + 1}. ` +
        `klo ${hm(s0)}–${hm(s0 + 60)}, ilmainen (0 €). Sama vakiotekijä käy kohteessa ennen sarjaa.` +
        (a <= new Date() ? " Päivä on jo mennyt: varatessa voit siirtää sarjan alkua tai varata ilman arviointikäyntiä." : "");
    };
    refreshAssessment();
    f.addEventListener("change", (e) => {
      if (e.target.name === "assessment") { draft.assessment = e.target.checked; refreshAssessment(); }
      if (e.target.name === "subs") { draft.subs = e.target.checked; refreshUncovered(); }
    });
    if (opts.focus !== false) f.elements.name.focus();
    f.addEventListener("submit", (e) => { e.preventDefault(); submitBooking(k, f); });
  }

  async function submitBooking(k, f, opts = {}) {
    const err = f.querySelector(".err");
    const btn = f.querySelector("button[type=submit]");
    const showErr = (t) => { err.textContent = t; err.hidden = false; btn.disabled = false; };
    f.querySelectorAll(".assess-choices").forEach((x) => x.remove());
    err.hidden = true;
    const el = f.elements;
    if (!el.name.value.trim()) { showErr("Asiakkaan nimi puuttuu."); el.name.focus(); return; }
    if (el.area_m2 && !/^[0-9]{1,6}$/.test(el.area_m2.value.trim())) {
      showErr("Anna liike- tai toimitilan neliöt numerona."); el.area_m2.focus(); return;
    }
    for (const n of ["ack_start", "ack_contract", "ack_uncovered"]) {
      if (el[n] && !el[n].checked) { showErr("Vahvista keltaisella merkityt kohdat ennen varausta."); return; }
    }
    btn.disabled = true;
    const useSubs = el.subs ? el.subs.checked : false;
    const versions = { [k.id]: k.version };
    const subs = useSubs ? k.substitutes : [];
    subs.forEach((s) => (versions[s.cleaner_id] = s.version));
    const body = {
      query: params(), weekday: cellData.cell.weekday, start: cellData.cell.start, cleaner_id: k.id,
      versions, substitutions: subs.map((s) => ({ date: s.date, cleaner_id: s.cleaner_id })),
      acknowledge_start: !!(el.ack_start && el.ack_start.checked),
      acknowledge_contract: !!(el.ack_contract && el.ack_contract.checked),
      acknowledge_uncovered: !!(el.ack_uncovered && el.ack_uncovered.checked),
      assessment: !!(el.assessment && el.assessment.checked) && !opts.skipAssessment,
      assessment_shift: !!opts.shift,
      idempotency_key: formKey,
      customer: { name: el.name.value, address: el.address.value, phone: el.phone.value },
      site_card: { goals: el.goals.value, specifics: el.specifics.value, dont: el.dont.value,
                   area_m2: el.area_m2 ? el.area_m2.value.trim() : null, message: el.message ? el.message.value : "" },
    };
    let r, j;
    try {
      r = await fetch("/api/varaa", {
        method: "POST", headers: { "Content-Type": "application/json", "X-CSRF-Token": CSRF },
        body: JSON.stringify(body),
      });
      j = await readJSON(r);
    } catch (e) {
      showErr("Yhteys katkesi. Varaus voi olla kesken: paina Varaa uudelleen, niin tuplavarausta ei synny.");
      return;
    }
    if (r.status === 409) {
      // Joku muutti kalenteria: haetaan kalenteri JA ruutu uudelleen, jotta versiot ovat tuoreet.
      const msg = `<p class="flash err" role="alert">${esc(j.error || "Kalenteri muuttui.")}</p>`;
      formCtx = null;
      await loadGrid({ highlight: true, keepDetail: true });
      await loadCell(cellData.cell.weekday, cellData.cell.start, { quiet: true, message: msg, scroll: true });
      return;
    }
    if (r.status === 422 && j.assessment_problem) {
      // Arviointikäynti ei käy: käyttäjä valitsee, jätetäänkö se pois vai siirretäänkö sarjan alkua.
      showErr(j.error);
      const choices = document.createElement("div");
      choices.className = "assess-choices";
      choices.innerHTML = `<button type="button" class="secondary" data-c="skip">Varaa ilman arviointikäyntiä</button>` +
        (j.can_shift ? `<button type="button" class="secondary" data-c="shift">${esc(j.shift_text)}</button>` : "");
      err.after(choices);
      choices.addEventListener("click", (e) => {
        const c = e.target.closest("[data-c]");
        if (!c) return;
        choices.remove();
        if (c.dataset.c === "skip") { el.assessment.checked = false; draft.assessment = false; }
        submitBooking(k, f, c.dataset.c === "skip" ? { skipAssessment: true } : { shift: true });
      });
      return;
    }
    if (!r.ok) { showErr(j.error || "Varaus epäonnistui."); return; }
    const msg = `<p class="flash ok" role="status">✓ ${esc(j.message)} <a href="${esc(j.url)}">Näytä varaus CRM:ssä →</a></p>`;
    FIELDS.forEach((n) => delete draft[n]);
    delete draft.subs;
    delete draft.assessment;
    openFor = null;
    formCtx = null;
    await loadGrid({ highlight: true, keepDetail: true });
    await loadCell(cellData.cell.weekday, cellData.cell.start, { quiet: true, message: msg, scroll: true });
  }

  restoreParams();
  syncService();
  loadGrid();
  // Paluu varaussivulta (esim. perumisen jälkeen) voi tulla selaimen välimuistista: haetaan luvut uudelleen.
  window.addEventListener("pageshow", (e) => { if (e.persisted) loadGrid({ highlight: true }); });
})();
