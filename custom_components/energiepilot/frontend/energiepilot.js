// Energiepilot: kaart en dashboard, zonder bouwstap en zonder andere onderdelen.
const SOORTEN = [
  // sleutel, naam, kleur, richting
  ["eigen_zon", "Eigen zon", "var(--energy-solar-color, #ff9800)", 1],
  ["ontladen", "Uit batterij", "var(--energy-battery-out-color, #4db6ac)", 1],
  ["net_in", "Van het net", "var(--energy-grid-consumption-color, #488fc2)", 1],
  ["net_uit", "Teruglevering", "var(--energy-grid-return-color, #8353d1)", -1],
  ["laden", "Naar batterij", "var(--energy-battery-in-color, #f06292)", -1],
];
const DAGDELEN = ["Nacht", "Ochtend", "Middag", "Avond"];
const MAANDEN = "januari februari maart april mei juni juli augustus september oktober november december".split(" ");
const DAGEN = "zo ma di wo do vr za".split(" ");

const getal = (v, n = 1) => v.toLocaleString("nl-NL", { minimumFractionDigits: n, maximumFractionDigits: n });
const kwh = (v) => `${getal(v, Math.abs(v) < 10 ? 2 : Math.abs(v) < 1000 ? 1 : 0)} kWh`;
const euro = (v, n = 2) => `${v < -0.0049 ? "−" : ""}€ ${getal(Math.abs(v) < 0.005 && n === 2 ? 0 : Math.abs(v), n)}`;
const som_van = (rij, k) => rij.reduce((s, x) => s + (x?.[k] || 0), 0);
const datum = (t) => (t ? t.split("-").reverse().join("-") : "");
const KLEUR = {
  kosten: "var(--energy-grid-consumption-color, #488fc2)",
  opbrengst: "var(--success-color, #43a047)",
  verlies: "var(--error-color, #db4437)",
  warmte: "#EF9F27",
  tapwater: "var(--green-color, #4caf50)",
  rest: "#b58d7f",
  verwarmen: "var(--red-color, #f44336)",
  koelen: "#378ADD",
  onbekend: "#b4b2a9",
  gj: "var(--primary-text-color)",
  vast: "#888780",
  prijs: "var(--primary-color)",
};
// Kerncijfers bovenin: dezelfde kleuren als de dashboards van Accupilot en Accustrategie.
const TEGEL = {
  verbruik: "#378ADD",
  net_in: "var(--red-color, #f44336)",
  net_uit: "var(--green-color, #4caf50)",
  zon: "#EF9F27",
  laden: "#378ADD",
  ontladen: "var(--green-color, #4caf50)",
};
// Warmte met een gekozen thermostaat: [sleutel, tekst, kleur, icoon].
const WARMTEDELEN = [
  ["verwarming", "Verwarming", KLEUR.warmte, "mdi:radiator"],
  ["tapwater", "Tapwater", KLEUR.tapwater, "mdi:water-boiler"],
  ["rest", "Warmte, niet gesplitst", KLEUR.rest, "mdi:help-circle-outline"],
];
// Een airco met gekozen binnenunits: [sleutel, tekst, kleur, telt als warmte of koude].
const AIRCODELEN = [
  ["verwarmen", "verwarmen", KLEUR.verwarmen, true],
  ["koelen", "koelen", KLEUR.koelen, true],
  ["rest", "niet gesplitst", KLEUR.onbekend, true],
  ["standby", "stand-by", KLEUR.vast, false],
];
/* Alles wat warmte of koude levert, als gelijke posten. De tegel, de grafiek en
   de tabel lezen alleen deze lijst; een nieuwe bron (zoals gas) hoort hier bij.
   Een post is {bron, naam, kleur, icoon, eenheid, hoeveel(x), kosten(x)}, met x
   een staaf: h is de stadsverwarming, kwh en euro zijn die van de airco's. */
function warmteposten(meters, gesplitst) {
  const uit = [{ bron: "svw", naam: "Warmte, vaste kosten", kort: "Vaste kosten", kleur: KLEUR.vast, icoon: "mdi:calendar-month", kosten: (x) => x.h?.vast || 0 }];
  const zonder = (h, wat) => h?.[wat === "gj" ? "gj" : "verbruik"] || 0;
  if (gesplitst)
    for (const [deel, naam, kleur, icoon] of [WARMTEDELEN[1], WARMTEDELEN[0], WARMTEDELEN[2]]) {
      const lees = (wat) => ({ h }) => (h?.splitsing ? h.splitsing[deel][wat] : deel === "rest" ? zonder(h, wat) : 0);
      uit.push({ bron: "svw", deel, naam, kort: naam, kleur, icoon, eenheid: "GJ", hoeveel: lees("gj"), kosten: lees("kosten") });
    }
  else uit.push({ bron: "svw", naam: "Stadsverwarming", kort: "Stadsverwarming", kleur: KLEUR.warmte, icoon: "mdi:radiator", eenheid: "GJ", hoeveel: ({ h }) => zonder(h, "gj"), kosten: ({ h }) => zonder(h, "kosten") });
  const aircos = [...new Set(meters.filter((m) => m.rol === "deel").map((m) => m.naam.slice(m.naam.indexOf(":") + 1)))];
  for (const apparaat of aircos)
    for (const [deel, tekst, kleur, telt] of AIRCODELEN) {
      const sleutel = `deel:${deel}:${apparaat}`;
      uit.push({ bron: "airco", apparaat, deel, telt, naam: `${apparaat} (${tekst})`, kort: `${apparaat} ${tekst}`, kleur, icoon: "mdi:air-conditioner", eenheid: "kWh", hoeveel: (x) => x.kwh?.[sleutel] || 0, kosten: (x) => x.euro?.[sleutel] || 0 });
    }
  return uit;
}
// Eén uur: de kosten volgen de verdeling van de GJ.
const uurSplitsing = (u) => {
  if (u.tapwater == null) return null;
  const deel = (gj) => ({ gj, kosten: u.gj > 0 ? ((u.kosten || 0) * gj) / u.gj : 0 });
  return { verwarming: deel(Math.max(0, u.gj - u.tapwater)), tapwater: deel(u.tapwater), rest: { gj: 0, kosten: 0 } };
};
// Velden van de formulieren: [naam, label, soort].
const STROOM = {
  vast: [["prijs", "Prijs per kWh", "getal"]],
  dubbel: [["prijs_normaal", "Normaaltarief per kWh", "getal"], ["prijs_dal", "Daltarief per kWh", "getal"], ["dal_vanaf", "Dal begint om", [["23", "23:00"], ["21", "21:00"]]]],
  blokken: [["prijs", "Prijs per kWh buiten de tijdblokken", "getal"]],
  dynamisch: [["opslag", "Opslag per kWh (zonder btw)", "getal"], ["energiebelasting", "Energiebelasting per kWh (zonder btw)", "getal"], ["btw", "Btw %", "getal"], ["zonnebonus", "Zonnebonus % op terugleveren overdag (leeg = geen)", "getal"]],
};

// Tijdblokken: het eerste blok dat past bepaalt de prijs.
const BLOKDAGEN = [["alle", "Alle dagen"], ["week", "Ma t/m vr"], ["weekend", "Za en zo"], ["weekend_feest", "Za, zo, feest"]];
const LEEG_BLOK = { begin: "", eind: "", dagen: "alle", van: "", tot: "", prijs: "", terugleverkosten: "" };
const ZOMER = { begin: "01-04", eind: "30-09" };
const WINTER = { begin: "01-10", eind: "31-03" };
const SEIZOENEN = [
  { ...ZOMER, dagen: "weekend_feest", van: "12:00", tot: "16:00" },
  { ...ZOMER, dagen: "week", van: "12:00", tot: "16:00" },
  { ...ZOMER, dagen: "alle", van: "00:00", tot: "24:00" },
  { ...WINTER, dagen: "alle", van: "12:00", tot: "16:00" },
  { ...WINTER, dagen: "alle", van: "01:00", tot: "06:00" },
];

const iso = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const veilig = (s) => String(s).replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);

// Eigen zon is wat niet is teruggeleverd; verbruik is wat het huis zelf gebruikte.
function afgeleid(w) {
  const v = (k) => w[k] || 0;
  return {
    ...w,
    eigen_zon: Math.max(0, v("zon") - v("net_uit")),
    verbruik: Math.max(0, v("net_in") + v("zon") + v("ontladen") - v("net_uit") - v("laden")),
  };
}

function periode(zicht, d) {
  const j = d.getFullYear(), m = d.getMonth();
  if (zicht === "jaren") {
    const nu = new Date().getFullYear();
    return [new Date(nu - 9, 0, 1), new Date(nu, 11, 31)];
  }
  if (zicht === "jaar") return [new Date(j, 0, 1), new Date(j, 11, 31)];
  if (zicht === "maand") return [new Date(j, m, 1), new Date(j, m + 1, 0)];
  return [d, d];
}

function titel(zicht, d) {
  if (zicht === "jaren") return "Alle jaren";
  if (zicht === "jaar") return `${d.getFullYear()}`;
  if (zicht === "maand") return `${MAANDEN[d.getMonth()]} ${d.getFullYear()}`;
  return `${DAGEN[d.getDay()]} ${d.getDate()} ${MAANDEN[d.getMonth()]} ${d.getFullYear()}`;
}

function naamVanBlok(per, d, lang) {
  const uu = String(d.getHours()).padStart(2, "0");
  const mm = String(d.getMinutes()).padStart(2, "0");
  if (per === "jaar") return `${d.getFullYear()}`;
  if (per === "maand") return lang ? `${MAANDEN[d.getMonth()]} ${d.getFullYear()}` : d.toLocaleDateString("nl-NL", { month: "short" }).replace(".", "");
  if (per === "dag") return lang ? `${DAGEN[d.getDay()]} ${d.getDate()} ${MAANDEN[d.getMonth()]}` : `${d.getDate()}`;
  if (per === "dagdeel") return DAGDELEN[Math.floor(d.getHours() / 6)];
  return lang ? `${uu}:${mm}` : uu;
}

function schaal(max) {
  const macht = 10 ** Math.floor(Math.log10(max / 3));
  const stap = [1, 2, 5, 10].map((f) => f * macht).find((s) => s >= max / 3);
  return stap;
}

class EnergiepilotCard extends HTMLElement {
  setConfig() {
    this._zicht = "dag";
    this._datum = new Date(new Date().setHours(0, 0, 0, 0));
    this._fijn = "uur";
    this._tab = "overzicht";
    this._form = null;
    if (!this.shadowRoot) {
      // Meteen de stijl, anders heeft de kaart nog geen breedte om op te tekenen.
      this.attachShadow({ mode: "open" }).innerHTML = `<style>${STIJL}</style>`;
    }
  }

  set hass(hass) {
    const eerste = !this._hass;
    const thema = this._hass?.themes !== hass.themes;
    this._hass = hass;
    if (eerste) this._laad();
    else if (thema) this._kleur();
  }

  // Lichte tekst betekent een donkere achtergrond, welk thema het ook is.
  _kleur() {
    const [r, g, b] = (getComputedStyle(this).color.match(/[\d.]+/g) || [0, 0, 0]).map(Number);
    this.toggleAttribute("donker", r * 0.3 + g * 0.6 + b * 0.1 > 140);
  }

  connectedCallback() {
    this._breedte = new ResizeObserver(() => {
      if (this.clientWidth === this._wijd) return;
      this._wijd = this.clientWidth;
      this._teken();
    });
    this._breedte.observe(this);
    // Ergens anders tikken of scrollen sluit een popup.
    this._sluit = (e) => {
      const pad = e.composedPath?.() || [];
      if (this._kiesjaar && !pad.some((el) => el.classList?.contains("titel"))) {
        this._kiesjaar = null;
        this.shadowRoot?.querySelector(".maanden")?.remove();
      }
      if (pad.some((el) => el.classList?.contains("grafiek") && el.querySelector(".popup:not([hidden])"))) return;
      this.shadowRoot?.querySelectorAll(".popup").forEach((p) => (p.hidden = true));
    };
    this._sluitAlles = () => this.shadowRoot?.querySelectorAll(".popup.tik").forEach((p) => (p.hidden = true));
    window.addEventListener("pointerdown", this._sluit, true);
    window.addEventListener("scroll", this._sluitAlles, { capture: true, passive: true });
    // Vandaag groeit door.
    this._timer = setInterval(() => this._hass && this._tab === "overzicht" && this._laad(), 5 * 60 * 1000);
  }

  disconnectedCallback() {
    this._breedte?.disconnect();
    window.removeEventListener("pointerdown", this._sluit, true);
    window.removeEventListener("scroll", this._sluitAlles, true);
    clearInterval(this._timer);
  }

  getCardSize() {
    return 12;
  }

  getGridOptions() {
    return { columns: "full" };
  }

  get _per() {
    return { jaren: "jaar", jaar: "maand", maand: "dag", dag: this._fijn }[this._zicht];
  }

  async _laad() {
    const [van, tot] = periode(this._zicht, this._datum);
    const vraag = (this._vraag = (this._vraag || 0) + 1);
    try {
      const data = await this._hass.callWS({ type: "energiepilot/reeks", van: iso(van), tot: iso(tot), per: this._per });
      if (vraag !== this._vraag) return;
      // Oude dagen hebben alleen uurwaarden.
      if (this._per === "kwartier" && !data.kwartieren) {
        this._fijn = "uur";
        return this._laad();
      }
      this._data = data;
      this._fout = null;
    } catch (fout) {
      if (vraag !== this._vraag) return;
      this._fout = fout.message || String(fout);
    }
    this._kies = null;
    this._teken();
  }

  _schuif(n) {
    const d = new Date(this._datum);
    if (this._zicht === "jaar") d.setFullYear(d.getFullYear() + n, 0, 1);
    else if (this._zicht === "maand") d.setMonth(d.getMonth() + n, 1);
    else d.setDate(d.getDate() + n);
    this._datum = d;
    this._laad();
  }

  _zoom(i) {
    const d = new Date(this._data.blokken[i].van);
    if (this._zicht === "jaren") this._zicht = "jaar";
    else if (this._zicht === "jaar") this._zicht = "maand";
    else if (this._zicht === "maand") this._zicht = "dag";
    else return;
    this._datum = new Date(d.getFullYear(), d.getMonth(), d.getDate());
    this._laad();
  }

  _knop(actie, tekst, aan = false, uit = false, label = "") {
    return `<button data-a="${actie}" class="${aan ? "aan" : ""}" ${uit ? "disabled" : ""} ${label ? `aria-label="${label}"` : ""}>${tekst}</button>`;
  }

  // De titel is zelf de kiezer: het veld van de browser ligt er onzichtbaar op.
  _kiezer(begin, vandaag) {
    const tekst = titel(this._zicht, this._datum);
    if (this._zicht === "jaren") return `<span class="titel">${tekst}</span>`;
    const laatste = iso(vandaag), eerste = begin ? iso(begin) : "";
    let veld;
    if (this._zicht === "dag")
      veld = `<input type="date" data-kies aria-label="Kies een dag" value="${iso(this._datum)}" min="${eerste}" max="${laatste}">`;
    else if (this._zicht === "maand") {
      veld = this._knop("kiesmaand", "", false, false, "Kies een maand") + (this._kiesjaar ? this._maanden(begin || this._datum, vandaag) : "");
    } else {
      const nu = this._datum.getFullYear(), opties = [];
      for (let j = vandaag.getFullYear(); j >= (begin || this._datum).getFullYear(); j--) opties.push(j);
      veld = `<select data-kies aria-label="Kies een jaar">${opties.map((j) => `<option value="${j}-01-01" ${j === nu ? "selected" : ""}>${j}</option>`).join("")}</select>`;
    }
    return `<span class="titel">${tekst}<ha-icon icon="mdi:menu-down"></ha-icon>${veld}</span>`;
  }

  // Niet elke browser heeft een eigen maandkiezer, vandaar deze.
  _maanden(begin, vandaag) {
    const j = this._kiesjaar;
    const nr = (d) => d.getFullYear() * 12 + d.getMonth();
    return `<div class="maanden"><div class="groep">${this._knop("kiesjaar:-1", "‹", false, j <= begin.getFullYear(), "Vorig jaar")}<b>${j}</b>${this._knop("kiesjaar:1", "›", false, j >= vandaag.getFullYear(), "Volgend jaar")}</div>
      <div class="rooster">${MAANDEN.map((naam, m) => this._knop(`kies:${iso(new Date(j, m, 1))}`, naam.slice(0, 3).replace("maa", "mrt"), j * 12 + m === nr(this._datum), j * 12 + m < nr(begin) || j * 12 + m > nr(vandaag), `${naam} ${j}`)).join("")}</div></div>`;
  }

  _teken() {
    if (!this.shadowRoot || !this.clientWidth) return;
    const data = this._data;
    const [van, tot] = periode(this._zicht, this._datum);
    const vandaag = new Date(new Date().setHours(0, 0, 0, 0));
    const begin = data?.eerste ? new Date(`${data.eerste}T00:00`) : null;
    const tabs = `<nav>${[["overzicht", "Overzicht"], ["afrekening", "Jaarafrekening"], ["tarieven", "Tarieven"], ["standen", "Meterstanden"]]
      .map(([t, n]) => this._knop(`t:${t}`, n, t === this._tab)).join("")}</nav>`;

    const balk = this._tab !== "overzicht" ? "" : `<div class="balk">
      <div class="groep">
        ${this._zicht === "jaren" ? "" : this._knop("vorige", "‹", false, begin && van <= begin, "Vorige periode")}
        ${this._kiezer(begin, vandaag)}
        ${this._zicht === "jaren" ? "" : this._knop("volgende", "›", false, tot >= vandaag, "Volgende periode")}
      </div>
      <div class="groep">
        ${["jaren", "jaar", "maand", "dag"].map((z) => this._knop(`z:${z}`, z[0].toUpperCase() + z.slice(1), z === this._zicht)).join("")}
        ${this._knop("vandaag", "Vandaag")}
      </div>
    </div>`;

    this._grafieken = [];
    let inhoud;
    if (this._fout) inhoud = `<div class="leeg">Energiepilot: ${veilig(this._fout)}</div>`;
    else if (this._tab === "tarieven") inhoud = this._tarieven();
    else if (this._tab === "standen") inhoud = this._standen();
    else if (this._tab === "afrekening") inhoud = this._afrekening();
    else if (!data) inhoud = `<div class="leeg">Laden…</div>`;
    else inhoud = this._inhoud(data);

    // Uitgeklapte onderdelen blijven open na opnieuw tekenen.
    const open = [...this.shadowRoot.querySelectorAll("details[open]")].map((d) => d.dataset.d);
    this.toggleAttribute("smal", this.clientWidth < 560);
    this._kleur();
    this.shadowRoot.innerHTML = `<style>${STIJL}</style>${tabs}${balk}<ha-card class="vlak">${inhoud}</ha-card>`;
    open.forEach((d) => this.shadowRoot.querySelector(`details[data-d="${d}"]`)?.setAttribute("open", ""));
    this.shadowRoot.querySelectorAll("button[data-a]").forEach((b) => {
      b.onclick = () => this._doe(b.dataset.a);
    });
    const kies = this.shadowRoot.querySelector("[data-kies]");
    if (kies) {
      kies.onclick = () => {
        try {
          if (kies.type === "date") kies.showPicker?.();
        } catch {
          // Oudere browsers openen de kalender zelf bij het tikken.
        }
      };
      kies.onchange = () => {
        const d = new Date(`${kies.value}T00:00`);
        // Tijdens het typen is de datum nog niet af.
        if (Number.isNaN(d.getTime()) || (kies.min && kies.value < kies.min) || (kies.max && kies.value > kies.max)) return;
        this._datum = d;
        this._laad();
      };
    }
    this.shadowRoot.querySelectorAll("[data-veld]").forEach((el) => {
      el.oninput = el.onchange = () => {
        const waarde = el.type === "checkbox" ? el.checked : el.value;
        const [veld, nr, deel] = el.dataset.veld.split(".");
        if (deel) this._form[veld][nr][deel] = waarde;
        else this._form[veld] = waarde;
        // Deze keuzes bepalen welke velden er staan.
        if (["vorm", "salderen"].includes(veld)) this._teken();
      };
    });
    this._grafieken.forEach((g, n) => this._koppelGrafiek(g, n));
    const jaar = this.shadowRoot.querySelector("[data-jaar]");
    if (jaar) jaar.onchange = () => this._rekening(jaar.value);
    const bedragen = [...this.shadowRoot.querySelectorAll("[data-afr]")];
    bedragen.forEach((el) => (el.onchange = () => this._zetRekening(bedragen)));
  }

  _doe(actie) {
    const [wat, wie] = actie.split(":");
    if (actie === "kiesmaand") {
      this._kiesjaar = this._kiesjaar ? null : this._datum.getFullYear();
      return this._teken();
    }
    if (wat === "kiesjaar") {
      this._kiesjaar += Number(wie);
      return this._teken();
    }
    this._kiesjaar = null;
    if (wat === "kies") {
      this._datum = new Date(`${wie}T00:00`);
      return this._laad();
    }
    if (actie === "vorige") return this._schuif(-1);
    if (actie === "volgende") return this._schuif(1);
    if (actie === "zoom") return this._zoom(this._kies);
    if (wat === "t") {
      this._tab = wie;
      this._form = null;
      this._fout = this._melding = null;
      if (wie === "afrekening") return this._rekening(this._afrBegin);
      return wie === "overzicht" ? this._laad() : this._beheer({ type: "energiepilot/beheer" });
    }
    if (actie === "koppel") return this._koppel();
    if (actie === "thermostaat") return this._open("thermostaat");
    if (actie === "ontkoppel") {
      if (!confirm("De koppeling stoppen? Wat al is overgenomen, blijft bewaard.")) return;
      return this._beheer({ type: "energiepilot/warmte_koppel", bron: null });
    }
    if (actie === "wisbron") {
      if (!confirm("Alle overgenomen warmtegegevens verwijderen? Wat je zelf hebt ingevoerd, blijft.")) return;
      return this._beheer({ type: "energiepilot/warmte_koppel", bron: null, wis: true });
    }
    if (wat === "nieuw") return this._open(wie);
    if (wat === "wijzig" || wat === "kopie") return this._open("tarief", Number(wie), wat === "kopie");
    if (actie === "stop") {
      this._form = this._melding = null;
      return this._teken();
    }
    if (actie === "bewaar") return this._bewaar();
    if (wat.startsWith("blok")) {
      const b = (this._form.blokken ||= []);
      const n = Number(wie);
      if (wat === "blokbij") b.push({ ...LEEG_BLOK });
      if (wat === "blokseizoen") b.push(...SEIZOENEN.map((x) => ({ ...LEEG_BLOK, ...x })));
      if (wat === "blokweg") b.splice(n, 1);
      if (wat === "blokop") b.splice(n - 1, 0, ...b.splice(n, 1));
      return this._teken();
    }
    if (wat === "wis") {
      if (!confirm("Deze periode verwijderen? De bedragen van die tijd vervallen; het verbruik blijft.")) return;
      return this._beheer({ type: "energiepilot/tarief_wis", tarief_id: Number(wie) });
    }
    if (wat === "wisw") {
      if (!confirm(`De invoer van ${datum(wie)} verwijderen?`)) return;
      return this._beheer({ type: "energiepilot/warmte_zet", sleutel: wie, waarde: null });
    }
    if (actie === "vandaag") {
      this._datum = new Date(new Date().setHours(0, 0, 0, 0));
      this._zicht = "dag";
    } else if (wat === "z") this._zicht = wie;
    else if (wat === "f") this._fijn = wie;
    this._laad();
  }

  async _rekening(begin, vraag) {
    this._afrBegin = begin;
    const nr = (this._afrVraag = (this._afrVraag || 0) + 1);
    try {
      const data = await this._hass.callWS(vraag || { type: "energiepilot/afrekening", ...(begin ? { begin } : {}) });
      if (nr !== this._afrVraag) return;
      this._afr = data;
      this._fout = this._melding = null;
    } catch (fout) {
      if (nr !== this._afrVraag) return;
      if (vraag) this._melding = fout.message || String(fout);
      else this._fout = fout.message || String(fout);
    }
    this._teken();
  }

  _zetRekening(velden) {
    const uit = { type: "energiepilot/afrekening_zet", begin: this._afr.rekening.begin };
    for (const el of velden) {
      const tekst = el.value.trim().replace(",", ".");
      const waarde = tekst === "" ? null : Number(tekst);
      if (waarde !== null && !(waarde >= 0)) {
        this._melding = "Vul een bedrag van 0 of hoger in.";
        return this._teken();
      }
      uit[el.dataset.afr] = waarde;
    }
    return this._rekening(uit.begin, uit);
  }

  _afrekening() {
    const d = this._afr;
    if (!d) return `<div class="leeg">Laden…</div>`;
    const r = d.rekening;
    if (!r) return `<div class="leeg">Nog geen afrekening. Voeg bij <b>Tarieven</b> een stroomtarief toe.</div>`;
    const kort = (t) => datum(t).slice(0, 5);
    const loopt = r.loopt;
    const status = loopt ? `Lopend jaar, gemeten tot en met ${datum(r.gemeten_tot)}` : "Afgesloten jaar";
    const keuze = `<select data-jaar aria-label="Kies een contractjaar">${d.jaren.map((j) => `<option value="${j.begin}" ${j.begin === r.begin ? "selected" : ""}>${datum(j.begin)} t/m ${datum(j.tot)} · ${veilig(j.naam)}</option>`).join("")}</select>`;
    const voorschot = r.voorschot === null || !r.maanden ? null : r.voorschot * r.maanden;
    const verschil = voorschot === null || r.totaal === null ? null : voorschot - r.totaal;
    const tegel = (naam, waarde, onder, kleur) => `<article><div class="klein">${naam}</div><div class="groot" ${kleur ? `style="color:${kleur}"` : ""}>${waarde}</div><small>${onder}</small></article>`;
    const veld = (naam, label, waarde) => `<article><label class="klein">${label}<input data-afr="${naam}" inputmode="decimal" value="${waarde === null ? "" : String(waarde).replace(".", ",")}" ${this._hass.user?.is_admin === false ? "disabled" : ""}></label></article>`;
    const tegels = [
      tegel(loopt ? "Tot nu toe" : "Jaarbedrag", r.totaal === null ? "–" : euro(r.totaal), "alleen stroom"),
      veld("voorschot", "Voorschot per maand (€)", r.voorschot),
      veld("bonus", "Eenmalige bonus (€)", r.bonus),
      verschil === null ? tegel(loopt ? "Stand tot nu toe" : "Terug of bijbetalen", "–", r.voorschot === null ? "vul je voorschot in" : !r.maanden ? "nog geen volle maand" : "geen totaal")
        : tegel(loopt ? "Stand tot nu toe" : verschil >= 0 ? "Terug te krijgen" : "Bij te betalen", euro(Math.abs(verschil)), `${loopt ? (verschil >= 0 ? "te veel betaald · " : "te weinig betaald · ") : ""}${r.maanden} × ${euro(r.voorschot)} voorschot`, verschil >= 0 ? KLEUR.opbrengst : KLEUR.verlies),
    ].join("");
    const toelichting = (x) => x.kwh !== undefined ? `${getal(x.kwh, 0)} kWh × ${euro(x.prijs, 5)}`
      : x.per_maand !== undefined ? `${x.dagen} dagen, ${euro(x.per_maand)} per maand` : x.dagen !== undefined ? `${x.dagen} dagen` : "";
    let groep = "", rijen = "";
    for (const x of r.regels) {
      if (x.groep !== groep) {
        groep = x.groep;
        rijen += `<tr class="kopje"><td colspan="3">${groep}</td></tr>`;
      }
      rijen += `<tr><td>${veilig(x.naam)}</td><td data-k="">${toelichting(x)}</td><td>${euro(x.bedrag)}</td></tr>`;
    }
    // Alleen ter info: het voorschot telt niet mee in het totaal.
    const slot = voorschot === null ? "" : `<tr><td>Ter info: betaald voorschot</td><td>${r.maanden} × ${euro(r.voorschot)}</td><td>${euro(voorschot)}</td></tr>`;
    return `<div class="balk">${keuze}</div>
      <p class="klein">${status}: ${getal(r.kwh.net_in, 0)} kWh van het net, ${getal(r.kwh.net_uit, 0)} kWh teruggeleverd</p>
      ${r.meldingen.map((m) => `<p class="melding"><ha-icon icon="mdi:alert-outline"></ha-icon>${veilig(m)}</p>`).join("")}
      ${this._melding ? `<p class="fout">${veilig(this._melding)}</p>` : ""}
      <section>${tegels}</section>
      <figure><figcaption>Afrekening ${kort(r.begin)} t/m ${kort(r.gemeten_tot)}</figcaption><div class="schuif"><table class="stapel nota"><tbody>${rijen}
        <tr class="som"><td>Totaal stroom</td><td></td><td>${r.totaal === null ? "–" : euro(r.totaal)}</td></tr>${slot}</tbody></table></div></figure>
      <p class="klein">Een benadering: je leverancier rekent met eigen meterstanden en kan anders afronden.${loopt ? " De stand tot nu toe voorspelt de eindafrekening niet: de rest van het jaar, zoals de winter, telt nog niet mee." : ""}</p>`;
  }

  async _beheer(vraag) {
    try {
      this._gegevens = await this._hass.callWS(vraag);
      this._form = this._melding = this._fout = null;
    } catch (fout) {
      // Bij een afgewezen invoer blijft het formulier staan.
      if (this._form) this._melding = fout.message || String(fout);
      else this._fout = fout.message || String(fout);
    }
    this._teken();
  }

  async _koppel() {
    try {
      this._bronnen = await this._hass.callWS({ type: "energiepilot/warmte_bronnen" });
    } catch (fout) {
      this._fout = fout.message || String(fout);
      return this._teken();
    }
    this._open("koppel", this._bronnen[0]?.id);
  }

  _open(wat, id, kopie) {
    this._melding = null;
    if (wat === "koppel") this._form = { wat, bron: id };
    else if (wat === "thermostaat") this._form = { wat, entiteit: this._gegevens.koppeling.thermostaat?.entiteit || "" };
    else if (wat === "stand" || wat === "maand") this._form = { wat, sleutel: "", waarde: "", nieuw: false };
    else {
      const t = this._gegevens.tarieven.find((x) => x.id === id);
      this._form = t
        ? { wat: "tarief", ...t.gegevens, soort: t.soort, naam: t.naam, id: kopie ? null : t.id, van: kopie ? "" : t.van, tot: kopie ? "" : t.tot || "" }
        : { wat: "tarief", soort: wat, naam: "", van: "", tot: "", vorm: "vast", btw: 21, dal_vanaf: "23", contractstart: "", salderen: false };
    }
    // Eigen kopie: annuleren mag de bewaarde blokken niet veranderen.
    if (this._form.blokken) this._form.blokken = this._form.blokken.map((b) => ({ ...LEEG_BLOK, ...b }));
    this._teken();
    this.shadowRoot.querySelector("form")?.scrollIntoView({ block: "nearest" });
  }

  _bewaar() {
    const f = this._form;
    if (f.wat === "tarief") {
      const { wat, id, soort, naam, van, tot, ...gegevens } = f;
      return this._beheer({ type: "energiepilot/tarief_zet", tarief: { id, soort, naam, van, tot: tot || null, gegevens } });
    }
    if (f.wat === "koppel") return this._beheer({ type: "energiepilot/warmte_koppel", bron: f.bron });
    if (f.wat === "thermostaat") return this._beheer({ type: "energiepilot/thermostaat", entiteit: f.entiteit || null });
    const waarde = Number(String(f.waarde).replace(",", "."));
    if (!f.sleutel || String(f.waarde).trim() === "" || Number.isNaN(waarde)) {
      this._melding = "Vul de datum en de waarde in.";
      return this._teken();
    }
    return this._beheer({ type: "energiepilot/warmte_zet", sleutel: f.sleutel, waarde, nieuw: !!f.nieuw });
  }

  _veld([naam, label, soort]) {
    if (soort === "blokken") return this._blokken();
    const [veld, nr, deel] = naam.split(".");
    const v = (deel ? this._form[veld][nr][deel] : this._form[veld]) ?? "";
    if (Array.isArray(soort))
      return `<label>${label}<select data-veld="${naam}">${soort.map(([w, n]) => `<option value="${w}" ${String(v) === w ? "selected" : ""}>${n}</option>`).join("")}</select></label>`;
    if (soort === "vink") return `<label class="vink"><input type="checkbox" data-veld="${naam}" ${v ? "checked" : ""}>${label}</label>`;
    const type = soort === "datum" ? "date" : soort === "maand" ? "month" : "text";
    return `<label>${label}<input type="${type}" data-veld="${naam}" value="${veilig(v)}" ${soort === "getal" ? 'inputmode="decimal"' : soort === "dagmaand" ? 'placeholder="27-07"' : soort === "klok" ? 'placeholder="12:00"' : ""}></label>`;
  }

  _blokken() {
    const rijen = this._form.blokken || [];
    return `<div class="blokken"><div class="klein">Tijdblokken: past een moment in meer blokken, dan geldt het bovenste. Periode als dag-maand, leeg is het hele jaar. Terugleverkosten leeg: die van hierboven.</div>
      ${rijen.map((_, n) => `<fieldset><legend>Blok ${n + 1}</legend><div class="velden">${[
        ["begin", "Periode vanaf", "dagmaand"], ["eind", "Periode tot en met", "dagmaand"], ["dagen", "Dagen", BLOKDAGEN],
        ["van", "Van (uur)", "klok"], ["tot", "Tot (uur)", "klok"], ["prijs", "Prijs per kWh", "getal"],
        ["terugleverkosten", "Terugleverkosten", "getal"],
      ].map(([k, l, s]) => this._veld([`blokken.${n}.${k}`, l, s])).join("")}</div>
        <div class="groep">${n ? this._knop(`blokop:${n}`, "Omhoog") : ""}${this._knop(`blokweg:${n}`, "Verwijder")}</div></fieldset>`).join("")}
      <div class="groep">${this._knop("blokbij", "Tijdblok toevoegen")}${rijen.length ? "" : this._knop("blokseizoen", "Voorbeeld zomer en winter")}</div></div>`;
  }

  _formulier(kop, velden, knop = "Opslaan") {
    return `<form onsubmit="return false"><figcaption>${kop}</figcaption><div class="velden">${velden.map((v) => this._veld(v)).join("")}</div>
      ${this._melding ? `<p class="fout">${veilig(this._melding)}</p>` : ""}
      <div class="groep">${this._knop("bewaar", knop, true)}${this._knop("stop", "Annuleren")}</div></form>`;
  }

  _tarieven() {
    const g = this._gegevens;
    if (!g) return `<div class="leeg">Laden…</div>`;
    const admin = this._hass.user?.is_admin !== false;
    const prijs = (t) => {
      const x = t.gegevens;
      if (t.soort === "warmte") return `${euro(x.prijs_per_gj)} per GJ`;
      if (x.vorm === "vast") return `${euro(x.prijs, 3)} per kWh`;
      if (x.vorm === "dubbel") return `${euro(x.prijs_normaal, 3)} / ${euro(x.prijs_dal, 3)}`;
      if (x.vorm === "blokken") {
        const p = [x.prijs, ...x.blokken.map((b) => b.prijs)];
        return `${euro(Math.min(...p), 3)} tot ${euro(Math.max(...p), 3)}`;
      }
      return `beurs + ${euro(x.opslag, 3)}${x.zonnebonus ? `, zonnebonus ${String(x.zonnebonus).replace(".", ",")}%` : ""}`;
    };
    const lijst = (soort, kop) => {
      const rijen = g.tarieven.filter((t) => t.soort === soort);
      return `<figure><div class="kop"><figcaption>${kop}</figcaption>${admin ? this._knop(`nieuw:${soort}`, "Periode toevoegen") : ""}</div>
        ${rijen.length ? `<div class="schuif"><table class="stapel"><thead><tr><th>Naam</th><th>Van</th><th>Tot en met</th><th>Prijs</th><th></th></tr></thead><tbody>
          ${rijen.map((t) => `<tr><td>${veilig(t.naam)}</td><td data-k="Van">${datum(t.van)}</td><td data-k="Tot en met">${t.tot ? datum(t.tot) : "loopt door"}</td><td data-k="Prijs">${prijs(t)}</td>
            <td>${admin ? this._knop(`wijzig:${t.id}`, "Wijzig") + this._knop(`kopie:${t.id}`, "Kopieer") + this._knop(`wis:${t.id}`, "Wis") : ""}</td></tr>`).join("")}
          </tbody></table></div>` : `<p class="leeg">Nog geen tarief. Zonder tarief worden alleen kWh getoond.</p>`}
      </figure>`;
    };
    const f = this._form;
    let form = "";
    if (f?.wat === "tarief") {
      const velden = [["naam", "Naam", "tekst"], ["van", "Vanaf", "datum"], ["tot", "Tot en met (leeg = loopt door)", "datum"]];
      if (f.soort === "warmte") velden.push(["prijs_per_gj", "Prijs per GJ (met btw)", "getal"], ["vast_per_maand", "Vaste kosten per maand", "getal"]);
      else {
        velden.push(["vorm", "Soort", [["vast", "Vast"], ["dubbel", "Vast, normaal en dal"], ["blokken", "Vast, eigen tijdblokken"], ["dynamisch", "Dynamisch"]]], ...STROOM[f.vorm],
          ["vergoeding", f.vorm === "dynamisch" ? "Terugleveren: opslag op de beursprijs" : "Terugleververgoeding per kWh", "getal"],
          ["terugleverkosten", "Terugleverkosten per kWh", "getal"],
          ["vast_per_maand", "Vaste kosten per maand", "getal"],
          ["vermindering_per_jaar", "Vermindering energiebelasting per jaar (met btw)", "getal"],
          ["salderen", "Salderen (tot 2027)", "vink"]);
        velden.push(["contractstart", "Begin contract, dag-maand (leeg = Vanaf)", "dagmaand"]);
        if (f.vorm === "blokken") velden.push(["blokken", "", "blokken"]);
      }
      form = this._formulier(f.id ? "Periode wijzigen" : "Nieuwe periode", velden);
    }
    return `${lijst("stroom", "Stroom")}${lijst("warmte", "Stadsverwarming")}${form}
      <p class="klein">Bedragen in euro. Vaste prijzen zijn inclusief btw. Een nieuwe periode sluit de lopende periode vanzelf af.
      Wijzig je een tarief achteraf, dan kloppen alle bedragen van die tijd meteen.</p>`;
  }

  _standen() {
    const g = this._gegevens;
    if (!g) return `<div class="leeg">Laden…</div>`;
    const admin = this._hass.user?.is_admin !== false;
    const regels = [
      ...g.standen.map((s) => [s.datum, `Stand ${getal(s.stand, 3)} GJ${s.nieuw ? " (nieuwe meter)" : ""}`]),
      ...g.maanden.map((m) => [m.maand, `Verbruik ${getal(m.gj, 3)} GJ`]),
    ].sort((a, b) => b[0].localeCompare(a[0]));
    const f = this._form;
    let form = "";
    if (f?.wat === "stand") form = this._formulier("Meterstand", [["sleutel", "Datum", "datum"], ["waarde", "Stand in GJ", "getal"], ["nieuw", "Nieuwe meter", "vink"]]);
    if (f?.wat === "koppel")
      form = this._bronnen.length ? this._formulier("Stadsverwarming koppelen", [["bron", "Bron", this._bronnen.map((b) => [b.id, veilig(b.naam)])]], "Koppelen")
        : `<form><figcaption>Stadsverwarming koppelen</figcaption><p class="leeg">Geen bron gevonden. Installeer eerst de integratie Eneco (ha-eneco, via HACS) en log daar in. Daarna kan het even duren voordat de gegevens er zijn.</p><div class="groep">${this._knop("stop", "Sluiten")}</div></form>`;
    if (f?.wat === "thermostaat") {
      const alle = Object.entries(this._hass.states || {}).filter(([id]) => id.startsWith("climate."))
        .map(([id, s]) => [id, veilig(s.attributes?.friendly_name || id)]).sort((a, b) => a[1].localeCompare(b[1]));
      if (f.entiteit && !alle.some(([id]) => id === f.entiteit)) alle.unshift([f.entiteit, veilig(g.koppeling.thermostaat.naam)]);
      form = this._formulier("Verwarming en tapwater splitsen", [["entiteit", "Thermostaat van de stadsverwarming", [["", "Geen (niet splitsen)"], ...alle]]]);
    }
    if (f?.wat === "maand") form = this._formulier("Verbruik van een maand", [["sleutel", "Maand", "maand"], ["waarde", "Verbruik in GJ", "getal"]]);
    const reden = { overloop: "teller overgelopen", inhaal: "stilstand ingehaald", uitschieter: "uitschieter genegeerd", terug: "teller viel terug en herstelde", niveau: "teller op nieuw niveau" };
    const tijd = (t) => new Date(t).toLocaleString("nl-NL", { day: "2-digit", month: "2-digit", year: "numeric", hour: "2-digit", minute: "2-digit" });
    const k = g.koppeling;
    const dagVan = (t) => new Date(t).toLocaleDateString("nl-NL", { day: "numeric", month: "long", year: "numeric" });
    const gekoppeld = `<figure><div class="kop"><figcaption>Koppeling stadsverwarming</figcaption><div class="groep">${!admin ? "" : k.bron ? this._knop("ontkoppel", "Ontkoppelen")
      : (k.aantal ? this._knop("wisbron", "Gegevens wissen") : "") + this._knop("koppel", "Koppelen")}</div></div>
      ${k.bron ? `<p>Gekoppeld aan <b>${veilig(k.naam)}</b></p>` : ""}
      ${k.aantal ? `<p class="klein">${getal(k.gj, 2)} GJ overgenomen, van ${dagVan(k.eerste)} tot en met ${dagVan(k.laatste)}. ${k.met_kosten ? "De kosten komen van de bron." : "De kosten volgen uit je eigen tarief."}</p>`
        : `<p class="leeg">${k.bron ? "Nog geen gegevens ontvangen. Energiepilot kijkt elk uur opnieuw." : "Haal je verbruik en kosten automatisch op, bijvoorbeeld uit de integratie Eneco."}</p>`}
      ${!k.bron && !k.aantal ? "" : `<div class="kop"><p class="klein">${k.thermostaat?.entiteit ? `Verwarming en tapwater gesplitst met <b>${veilig(k.thermostaat.naam)}</b>` : "Verwarming en tapwater worden niet gesplitst."}</p>
        ${admin ? `<div class="groep">${this._knop("thermostaat", k.thermostaat?.entiteit ? "Thermostaat wijzigen" : "Thermostaat kiezen")}</div>` : ""}</div>`}
      </figure>`;
    return `${gekoppeld}${["koppel", "thermostaat"].includes(f?.wat) ? form : ""}<figure><div class="kop"><figcaption>Zelf ingevoerd</figcaption><div class="groep">${admin ? this._knop("nieuw:stand", "Stand invoeren") + this._knop("nieuw:maand", "Maandverbruik") : ""}</div></div>
        ${regels.length ? `<table><tbody>${regels.map(([d, t]) => `<tr><td>${datum(d)}</td><td>${t}</td><td>${admin ? this._knop(`wisw:${d}`, "Wis") : ""}</td></tr>`).join("")}</tbody></table>`
          : `<p class="leeg">Nog niets ingevoerd. ${k.aantal ? "Alleen nodig voor dagen die de koppeling niet heeft." : "Twee meterstanden of een maandverbruik is genoeg om te beginnen."}</p>`}
      </figure>${["koppel", "thermostaat"].includes(f?.wat) ? "" : form}
      <details data-d="afw"><summary>Afwijkingen (${g.afwijkingen.length})</summary><div class="schuif">
        <table><thead><tr><th>Wanneer</th><th>Meter</th><th>Van stand</th><th>Naar stand</th><th>Geteld</th><th>Reden</th></tr></thead><tbody>
        ${g.afwijkingen.map((a) => `<tr><td>${tijd(a.tot)}</td><td>${veilig(a.naam)}</td><td>${getal(a.oud, 1)}</td><td>${getal(a.nieuw, 1)}</td><td>${kwh(a.gebruikt)}</td><td>${reden[a.reden] || veilig(a.reden)}</td></tr>`).join("")}
        </tbody></table></div></details>`;
  }

  _inhoud(data) {
    const blokken = data.blokken.map((b, i) => ({ ...b, w: afgeleid(b.waarden), k: data.kosten?.[i], h: data.warmte?.[i] }));
    const som = {};
    for (const b of blokken) for (const [k, v] of Object.entries(b.w)) som[k] = (som[k] || 0) + v;
    const rollen = new Set(data.meters.map((m) => m.rol));
    const geld = blokken.filter((b) => b.k?.totaal !== undefined).map((b) => b.k);
    // Een dag heeft alleen warmte als er een bron gekoppeld is.
    const warm = data.warmte_dag ? [data.warmte_dag] : blokken.map((b) => b.h).filter(Boolean);
    if (!data.meters.length && !warm.length) return `<div class="leeg">Geen gegevens in deze periode.</div>`;
    const batterij = rollen.has("laden") || rollen.has("ontladen");
    const dag = this._zicht === "dag";
    const zonder = som_van(blokken.map((b) => b.k), "zonder_prijs");

    const deel = (v, t) => (t > 0 ? Math.round(Math.min(1, Math.max(0, v / t)) * 100) : 0);
    const extra = (geld.length && data.dag_vast) || { vast: 0, vermindering: 0 };
    const totaal = som_van(geld, "totaal") + extra.vast - extra.vermindering;
    const bespaard = som_van(geld, "bespaard");
    const teken = (icoon, kleur) => `<span class="teken" style="--k:${kleur || "var(--primary-text-color)"}"><ha-icon icon="${icoon}"></ha-icon></span>`;
    // Warmte en koude: elke bron levert posten, zie warmteposten().
    const posten = warmteposten(data.meters, warm.some((h) => h.splitsing));
    const totalen = [...warm.map((h) => ({ h })), ...blokken.map((b) => ({ kwh: b.waarden, euro: b.k?.apparaten }))];
    for (const p of posten) {
      p.som = p.hoeveel ? totalen.reduce((s, x) => s + p.hoeveel(x), 0) : 0;
      p.bedrag = totalen.reduce((s, x) => s + p.kosten(x), 0);
    }
    const airco = posten.filter((p) => p.bron === "airco" && p.som >= 0.005);
    const klimaat = geld.length ? airco.filter((p) => p.telt) : [];
    // Vaste kosten staan alleen in de tabel: van een airco zijn ze niet bekend.
    const rang = (p) => (p.deel === "verwarming" ? 0 : p.hoeveel ? 1 : 2);
    const svw = posten.filter((p) => p.bron === "svw").sort((a, b) => rang(a) - rang(b));
    const inTegel = [...svw.filter((p) => p.hoeveel && Math.abs(p.bedrag) >= 0.005), ...klimaat];
    const warmteTotaal = som_van(inTegel, "bedrag");
    // Balk met regels eronder: [naam, bedrag, kleur, lengte in de balk].
    const verdeel = (rij, voet = "") => {
      const vol = rij.reduce((t, [, , , lang]) => t + lang, 0);
      return `<div class="verdeling"><div class="meter">${rij.map(([, , kleur, lang]) => (lang ? `<i style="width:${(100 * lang) / vol}%;background:${kleur}"></i>` : "")).join("")}</div>
        ${rij.map(([naam, v, kleur]) => `<div class="regel"><span>${kleur ? `<i class="vak" style="background:${kleur}"></i>` : ""}${veilig(naam)}</span><span>${euro(v)}</span></div>`).join("")}${voet && `<small>${voet}</small>`}</div>`;
    };
    const verdeling = !inTegel.length ? "" : verdeel(inTegel.map((p) => [p.kort, p.bedrag, p.kleur, Math.max(0, p.bedrag)]), warm.length && klimaat.length ? "Airco telt ook mee in stroom" : "");
    const [afname, terug, met, zonderBatterij] = ["inkoop", "teruglevering", "met", "zonder"].map((k) => som_van(geld, k));
    const perStroom = verdeel([["Afname", afname, TEGEL.net_in, Math.abs(afname)], ...(rollen.has("net_uit") ? [["Teruglevering", terug, TEGEL.net_uit, Math.abs(terug)]] : [])]);
    const perBatterij = verdeel([["Zonder batterij", zonderBatterij, "", 0], ["Met batterij", met, TEGEL.verbruik, Math.max(0, met)], [bespaard < -0.0049 ? "Gekost" : "Bespaard", Math.abs(bespaard), bespaard < -0.0049 ? KLEUR.verlies : KLEUR.opbrengst, Math.abs(bespaard)]]);
    const gjTekst = warm.length ? `${getal(som_van(warm, "gj"), 2)} GJ` : "";
    const tegels = [
      geld.length && ["mdi:cash", "Kosten stroom", euro(met), `${met < -0.0049 ? "opbrengst, " : ""}zonder vaste kosten`, "", perStroom],
      geld.length && batterij && ["mdi:piggy-bank-outline", "Bespaard door batterij", euro(bespaard), "t.o.v. geen batterij", bespaard > 0.0049 ? KLEUR.opbrengst : bespaard < -0.0049 ? KLEUR.verlies : "", perBatterij],
      (warm.length || klimaat.length) && [klimaat.length ? "mdi:thermometer" : "mdi:radiator", klimaat.length ? "Warmte en koude" : "Kosten warmte", euro(warmteTotaal),
        [gjTekst, warm.length && "zonder vaste kosten", !warm.length && "airco telt ook mee in stroom"].filter(Boolean).join(" · "), "", verdeling],
    ].filter(Boolean)
      .map(([icoon, naam, waarde, onder, kleur, extra = ""]) => `<article>${teken(icoon, kleur)}<div><div class="klein">${naam}</div><small>${onder}</small></div><div class="groot" ${kleur ? `style="color:${kleur}"` : ""}>${waarde}</div>${extra}</article>`)
      .join("");
    // Wat er binnenkomt is samen evenveel als waar het heen gaat; de balkjes
    // van beide kanten hebben daarom dezelfde schaal.
    const post = (rol, icoon, naam, uitleg = "") => rollen.has(rol) && [icoon, naam, som[rol] || 0, uitleg, TEGEL[rol]];
    // Direct en via de accu zijn samen altijd het deel dat zelf gebruikt is.
    const zelf = deel(som.eigen_zon || 0, som.zon), viaAccu = Math.min(zelf, deel(som.zon_accu || 0, som.zon));
    const zonPost = post("zon", "mdi:solar-power-variant", "Zonopwek", som.zon > 0 ? `${zelf}% zelf gebruikt` : "");
    if (zonPost && som.zon > 0 && rollen.has("laden")) zonPost.push([], `${zelf - viaAccu}% direct · ${viaAccu}% via de accu`);
    const kanten = [
      ["Komt binnen", [
        post("net_in", "mdi:transmission-tower", "Van het net"),
        zonPost,
        post("ontladen", "mdi:battery-minus", "Batterij uit"),
      ]],
      ["Gaat naar", [
        ["mdi:home-lightning-bolt", "Verbruik", som.verbruik || 0, `${deel((som.verbruik || 0) - (som.net_in || 0), som.verbruik)}% niet uit het net`, TEGEL.verbruik,
          [...new Set(airco.map((p) => p.apparaat))].map((a) => [a, airco.filter((p) => p.apparaat === a)])],
        post("net_uit", "mdi:transmission-tower-export", "Teruglevering"),
        post("laden", "mdi:battery-plus", "Batterij in"),
      ]],
    ].map(([naam, rij]) => [naam, rij.filter(Boolean)]);
    const samen = kanten.map(([, rij]) => rij.reduce((t, x) => t + x[2], 0));
    const schaal = Math.max(...samen);
    const balans = !data.meters.length ? "" : `<div class="balans">${kanten.map(([naam, rij], i) => `<article>
      <div class="kop"><b>${naam}</b><span class="klein">${kwh(samen[i])}</span></div>
      ${rij.map(([icoon, tekst, v, uitleg, kleur, delen = [], voet = ""]) => `<div class="post">${teken(icoon, kleur)}<div>
        <div class="regel"><span>${tekst}${uitleg ? ` <small>${uitleg}</small>` : ""}</span><b>${kwh(v)}</b></div>
        <div class="meter"><i style="width:${schaal > 0 ? Math.max(0, v / schaal) * 100 : 0}%;background:${kleur}"></i></div>${voet ? `<small>${voet}</small>` : ""}
        ${delen.map(([naam, stukken]) => `<div class="waarvan"><div class="regel"><small>waarvan ${veilig(naam)}</small><small>${kwh(som_van(stukken, "som"))}</small></div>
          <div class="meter">${stukken.map((p) => `<i style="width:${schaal > 0 ? (100 * p.som) / schaal : 0}%;background:${p.kleur}" title="${veilig(p.kort)} ${kwh(p.som)}"></i>`).join("")}</div></div>`).join("")}</div></div>`).join("")}
    </article>`).join("")}</div>`;

    const fijn = !dag ? "" : `<div class="groep">
      ${[["kwartier", "Kwartier"], ["uur", "Uur"], ["dagdeel", "Dagdeel"]]
        .map(([p, n]) => this._knop(`f:${p}`, n, p === this._fijn, p === "kwartier" && !data.kwartieren)).join("")}
    </div>`;

    const per = this._per;
    const soorten = SOORTEN.filter(([k]) => (k === "eigen_zon" ? rollen.has("zon") : rollen.has(k)));
    const tijd = (b) => naamVanBlok(per, new Date(b.van), true);
    const rij = (naam, waarde, kleur) => `<div><span>${kleur ? `<i style="background:${kleur}"></i>` : ""}${naam}</span><b>${waarde}</b></div>`;
    const figuur = (kop, extra, grafiek, legenda = "") => `<figure><div class="kop"><figcaption>${kop}</figcaption>${extra}</div>${grafiek}
      ${legenda ? `<div class="legenda">${legenda}</div>` : ""}</figure>`;
    const vak = (naam, kleur) => `<span><i style="background:${kleur}"></i>${naam}</span>`;
    let uit = `${tegels ? `<section class="geld">${tegels}</section>` : ""}${balans}`;
    if (zonder > 0.05) uit += `<p class="klein">Voor ${kwh(zonder)} is geen tarief of beursprijs bekend; dat zit niet in de bedragen.</p>`;
    else if (!geld.length && data.meters.length) uit += `<p class="klein">Voeg bij <b>Tarieven</b> een periode toe om ook prijzen en kosten te zien.</p>`;

    if (this._zicht === "jaren" && data.eerste) {
      const start = new Date(`${data.eerste}T00:00`);
      const later = start.getMonth() || start.getDate() > 1;
      uit += `<p class="klein">${later ? `${start.getFullYear()} begint op ${start.getDate()} ${MAANDEN[start.getMonth()]}. ` : ""}${new Date().getFullYear()} loopt nog. Tik op een jaar in een grafiek om in te zoomen.</p>`;
    }

    const geschat = blokken.reduce((s, b) => s + b.geschat, 0);
    if (data.meters.length)
      uit += figuur("Energie", fijn, this._grafiek({
        eenheid: "kWh", per,
        punten: blokken.map((b) => ({
          van: b.van, geschat: b.geschat > 0,
          delen: soorten.map(([k, , kleur, r]) => [(b.w[k] || 0) * r, kleur]),
          popup: () => `<strong>${tijd(b)}</strong>${soorten.filter(([k]) => (b.w[k] || 0) >= 0.0005).map(([k, n, c]) => rij(n, kwh(b.w[k]), c)).join("")}
            <div class="totaal"><span>Verbruik</span><b>${kwh(b.w.verbruik)}</b></div>${b.geschat >= 0.0005 ? rij("Waarvan geschat", kwh(b.geschat)) : ""}`,
        })),
      }), soorten.map(([, n, k]) => vak(n, k)).join("") + (geschat ? `<span><i class="arcering"></i>Deels geschat</span>` : ""));

    // Prijs: bij een dag per kwartier, anders het gewogen gemiddelde per staaf.
    const prijzen = dag
      ? (data.prijzen || []).map((p) => ({ van: p.van, v: p.prijs, per: "kwartier" }))
      : blokken.map((b) => ({ van: b.van, v: b.k?.prijs ?? null, per }));
    if (prijzen.some((p) => p.v !== null))
      uit += figuur("Inkoopprijs per kWh", "", this._grafiek({
        eenheid: "€", per: dag ? "kwartier" : per, hoog: 180, lijn: !dag,
        punten: prijzen.map((p) => ({
          van: p.van, delen: [[p.v ?? 0, KLEUR.prijs]], leeg: p.v === null,
          popup: () => `<strong>${naamVanBlok(p.per, new Date(p.van), true)}</strong>${rij("Prijs", p.v === null ? "onbekend" : euro(p.v, 3))}`,
        })),
      }));

    if (geld.length) {
      uit += figuur("Kosten stroom", "", this._grafiek({
        eenheid: "€", per, hoog: 180,
        punten: blokken.map((b) => ({
          van: b.van,
          delen: [[b.k?.met || 0, (b.k?.met || 0) < 0 ? KLEUR.opbrengst : KLEUR.kosten]],
          popup: () => `<strong>${tijd(b)}</strong>${b.k?.met === undefined ? rij("Kosten", "onbekend") : `${rij("Inkoop", euro(b.k.inkoop))}${rij("Teruglevering", euro(b.k.teruglevering))}
            <div class="totaal"><span>Totaal</span><b>${euro(b.k.met)}</b></div>`}`,
        })),
      }), vak("Betalen", KLEUR.kosten) + vak("Levert op", KLEUR.opbrengst));
      if (batterij)
        uit += figuur("Bespaard door batterij", "", this._grafiek({
          eenheid: "€", per, hoog: 180,
          punten: blokken.map((b) => ({
            van: b.van,
            delen: [[b.k?.bespaard || 0, (b.k?.bespaard || 0) < 0 ? KLEUR.verlies : KLEUR.opbrengst]],
            popup: () => `<strong>${tijd(b)}</strong>${b.k?.bespaard === undefined ? rij("Bespaard", "onbekend") : `${rij("Zonder batterij", euro(b.k.zonder))}${rij("Met batterij", euro(b.k.met))}
              <div class="totaal"><span>${b.k.bespaard < -0.0049 ? "Gekost" : "Bespaard"}</span><b>${euro(Math.abs(b.k.bespaard))}</b></div>`}`,
          })),
        }), vak("Bespaard", KLEUR.opbrengst) + vak("Gekost", KLEUR.verlies));
    }

    // Warmte en koude: kosten als staven (links) en GJ als lijn (rechts).
    // Stadsverwarming per dag en uur alleen met echte waarden; die komen van een
    // gekoppelde bron.
    const metWarmte = warm.length && (dag ? data.warmte_uren?.length : this._zicht === "jaar" || this._zicht === "jaren" || warm.some((h) => h.bron));
    if (metWarmte || klimaat.length) {
      let staven = blokken.map((b) => ({ van: b.van, h: metWarmte ? b.h : null, kwh: b.waarden, euro: b.k?.apparaten }));
      if (dag) {
        const uren = new Map();
        const uur = (van) => uren.get(+new Date(van)) || uren.set(+new Date(van), { van, h: null }).get(+new Date(van));
        for (const u of data.deel_uren || []) Object.assign(uur(u.van), { kwh: u.kwh, euro: u.kosten });
        for (const u of data.warmte_uren || []) uur(u.van).h = { gj: u.gj, verbruik: u.kosten || 0, vast: 0, totaal: u.kosten || 0, geschat: u.geschat, splitsing: uurSplitsing(u) };
        staven = [...uren.values()].sort((x, y) => new Date(x.van) - new Date(y.van));
      }
      const perWarmte = dag ? "uur" : per;
      const metKosten = klimaat.length > 0 || staven.some((x) => x.h?.totaal);
      const waarde = metKosten ? "kosten" : "hoeveel";
      const mee = posten.filter((p) => p.hoeveel && (p.bron === "airco" ? klimaat.includes(p) : metWarmte) && (p.deel === "verwarming" || p.deel === "tapwater" || staven.some((x) => Math.abs(p[waarde](x)) >= 0.0005)));
      const lijn = metWarmte && metKosten;
      const geschat = staven.some((x) => x.h?.geschat);
      uit += figuur(klimaat.length ? "Warmte en koude" : "Stadsverwarming", "", this._grafiek({
        eenheid: metKosten ? "€" : "GJ", per: perWarmte, hoog: 200, rechts: lijn ? { eenheid: "GJ", kleur: KLEUR.gj } : null,
        punten: staven.map((x) => ({
          van: x.van, rechts: x.h ? x.h.gj : null,
          geschat: x.h?.geschat, // alleen over het deel van de stadsverwarming
          geschatTot: mee.filter((p) => p.bron === "svw").reduce((s, p) => s + Math.max(0, p[waarde](x)), 0),
          delen: mee.map((p) => [p[waarde](x), p.kleur]),
          popup: () => {
            const regels = mee.filter((p) => Math.abs(p.kosten(x)) >= 0.005 || p.hoeveel?.(x) >= 0.0005);
            const tekst = (p) => [p.hoeveel && (p.eenheid === "GJ" ? `${getal(p.hoeveel(x), dag ? 3 : 2)} GJ` : kwh(p.hoeveel(x))), metKosten && euro(p.kosten(x))].filter(Boolean).join(" · ");
            return `<strong>${naamVanBlok(perWarmte, new Date(x.van), true)}</strong>${regels.map((p) => rij(veilig(p.kort), tekst(p), p.kleur)).join("") || rij("Verbruik", x.h || x.kwh ? "geen" : "geen gegevens")}
              ${x.h && regels.filter((p) => p.eenheid === "GJ").length > 1 ? rij("Stadsverwarming samen", `${getal(x.h.gj, dag ? 3 : 2)} GJ`, lijn ? KLEUR.gj : "") : ""}
              ${metKosten && regels.length > 1 ? `<div class="totaal"><span>Totaal</span><b>${euro(regels.reduce((s, p) => s + p.kosten(x), 0))}</b></div>` : ""}`;
          },
        })),
      }), mee.map((p) => vak(veilig(p.kort), p.kleur)).join("") + (lijn ? vak(klimaat.length ? "Stadsverwarming in GJ (rechteras)" : "Verbruik in GJ (rechteras)", KLEUR.gj) : "")
        + (geschat ? `<span><i class="arcering"></i>${dag && posten.some((p) => p.deel === "tapwater") ? "Verdeling geschat" : "Deels geschat"}</span>` : ""));
    }

    // Wat als 0,00 kWh getoond zou worden, laten we weg.
    const apparaten = data.meters.filter((m) => m.rol === "apparaat" && (som[m.sleutel] || 0) >= 0.005);
    const kosten = {};
    for (const k of geld) for (const [n, v] of Object.entries(k.apparaten)) kosten[n] = (kosten[n] || 0) + v;
    const vastStroom = [["Stroom, vaste kosten", som_van(geld, "vast") + extra.vast, "mdi:calendar-month"], ["Vermindering energiebelasting", -som_van(geld, "vermindering") - extra.vermindering, "mdi:cash-minus"]].filter(([, v]) => Math.abs(v) >= 0.005);
    if (apparaten.length || warm.length || vastStroom.length) {
      const verbruik = som.verbruik || 0;
      const rest = Math.max(0, verbruik - apparaten.reduce((s, m) => s + (som[m.sleutel] || 0), 0));
      const gekocht = som_van(geld, "gekocht");
      const gemiddeld = gekocht > 0 ? som_van(geld, "inkoop") / gekocht : null;
      const regel = (naam, v, bedrag, icoon = "mdi:power-plug", kleur = "") => {
        const aandeel = verbruik ? Math.min(100, (v / verbruik) * 100) : 0;
        const prijs = geld.length && bedrag !== null && v > 0 ? euro(bedrag / v, 3) : "–";
        return `<tr><td><ha-icon icon="${icoon}"${kleur ? ` style="color:${kleur}"` : ""}></ha-icon>${veilig(naam)}<div class="streep"><i style="width:${aandeel}%${kleur ? `;background:${kleur}` : ""}"></i></div></td>
          <td data-k="Verbruik">${kwh(v)}</td><td data-k="Aandeel">${getal(aandeel, 0)}%</td><td data-k="Gem. prijs">${prijs}</td><td data-k="Kosten">${geld.length && bedrag !== null ? euro(bedrag) : "–"}</td></tr>`;
      };
      let rijen = apparaten.map((m) => {
        const delen = airco.filter((p) => p.apparaat === m.naam);
        return delen.length ? delen.map((p) => regel(p.naam, p.som, p.bedrag, p.icoon, p.kleur)).join("") : regel(m.naam, som[m.sleutel] || 0, kosten[m.sleutel] || 0);
      }).join("");
      if (apparaten.length) rijen += regel("Overig", rest, gemiddeld === null ? null : rest * gemiddeld);
      if (warm.length) {
        const gj = som_van(warm, "gj");
        const splitsing = posten.some((p) => p.deel === "tapwater");
        const geschat = warm.some((h) => h.splitsing?.geschat) ? " (geschat)" : "";
        const teken = (p) => `<ha-icon icon="${p.icoon}" style="color:${p.kleur}"></ha-icon>`;
        const vast = posten.find((p) => p.bron === "svw" && !p.hoeveel);
        for (const p of svw.filter((p) => p.hoeveel && (p.deel !== "rest" || p.som >= 0.005)))
          rijen += `<tr><td>${teken(p)}${p.naam}${p.deel && p.deel !== "rest" ? geschat : ""}</td><td data-k="Verbruik">${getal(p.som, 2)} GJ</td><td data-k="Aandeel">${splitsing && gj > 0 ? `${getal((100 * p.som) / gj, 0)}%` : ""}</td>
            <td data-k="Prijs">${p.som > 0 ? `${euro(p.bedrag / p.som)}/GJ` : "–"}</td><td data-k="Kosten">${euro(p.bedrag)}</td></tr>`;
        if (vast.bedrag) rijen += `<tr><td>${teken(vast)}${vast.naam}</td><td></td><td></td><td></td><td data-k="Kosten">${euro(vast.bedrag)}</td></tr>`;
      }
      const vasteRij = (icoon, naam, v) => `<tr><td><ha-icon icon="${icoon}" style="color:${KLEUR.vast}"></ha-icon>${naam}</td><td></td><td></td><td></td><td data-k="Kosten">${euro(v)}</td></tr>`;
      rijen += vastStroom.map(([naam, v, icoon]) => vasteRij(icoon, naam, v)).join("");
      uit += `<figure><figcaption>${apparaten.length || warm.length ? "Apparaten en warmte" : "Vaste kosten"}</figcaption><div class="schuif"><table class="stapel">
        <tr class="koprij"><th>Naam</th><th>Verbruik</th><th>Aandeel</th><th>Gem. prijs</th><th>Kosten</th></tr>${rijen}</table></div>
        ${geld.length && apparaten.length ? `<p class="klein">Kosten van apparaten zijn geschat tegen de inkoopprijs van elk moment; met zon of batterij zijn ze samen hoger dan de rekening.</p>` : ""}</figure>`;
    }

    const kolommen = [["verbruik", "Verbruik"], ["net_in", "Van net"], ["net_uit", "Terug"], ["zon", "Zon"], ["laden", "Batt. in"], ["ontladen", "Batt. uit"]]
      .filter(([k]) => k === "verbruik" || rollen.has(k));
    const cel = (w, k) => getal(w[k] || 0, 2);
    // Bij een dag staat de tabel altijd per dagdeel; uren en kwartieren staan in de grafiek.
    let regels = blokken.filter((b) => Object.keys(b.waarden).length)
      .map((b) => ({ naam: tijd(b), deel: new Date(b.van).getHours() / 6 | 0, w: b.w, kosten: b.k?.totaal }));
    if (dag) {
      const delen = [];
      for (const r of regels) {
        const d = (delen[r.deel] ??= { naam: DAGDELEN[r.deel], w: {} });
        for (const [k, v] of Object.entries(r.w)) d.w[k] = (d.w[k] || 0) + v;
        if (r.kosten !== undefined) d.kosten = (d.kosten || 0) + r.kosten;
      }
      regels = delen.filter(Boolean);
    }
    uit += `<details data-d="alles"><summary>Alle waarden</summary><div class="schuif"><table>
      <thead><tr><th></th>${kolommen.map(([, n]) => `<th>${n} kWh</th>`).join("")}${geld.length ? "<th>Kosten</th>" : ""}</tr></thead>
      <tbody>${regels
        .map((r) => `<tr><td>${r.naam}</td>${kolommen.map(([k]) => `<td>${cel(r.w, k)}</td>`).join("")}${geld.length ? `<td>${r.kosten === undefined ? "–" : euro(r.kosten)}</td>` : ""}</tr>`).join("")}
        ${[["Vaste kosten", extra.vast], ["Vermindering energiebelasting", -extra.vermindering]].filter(([, v]) => v)
          .map(([naam, v]) => `<tr><td>${naam}</td>${kolommen.map(() => "<td></td>").join("")}<td>${euro(v)}</td></tr>`).join("")}
        <tr class="som"><td>Totaal${vastStroom.length ? " met vaste kosten" : ""}</td>${kolommen.map(([k]) => `<td>${cel(som, k)}</td>`).join("")}${geld.length ? `<td>${euro(totaal)}</td>` : ""}</tr></tbody>
    </table></div></details>`;
    return uit;
  }

  _grafiek({ eenheid, per, punten, hoog = 280, lijn = false, rechts = null }) {
    const n = this._grafieken.length;
    this._grafieken.push(punten);
    const breed = Math.max(260, this.clientWidth - 60);
    const links = 44, onder = 20, boven = 16;
    const eind = breed - (rechts ? 40 : 0);
    const kant = (p, r) => p.delen.reduce((s, [v]) => s + (v * r > 0 ? v * r : 0), 0);
    const op = Math.max(0, ...punten.map((p) => kant(p, 1)));
    const neer = Math.max(0, ...punten.map((p) => kant(p, -1)));
    const stap = schaal(Math.max(op + neer, eenheid === "€" ? 0.02 : 0.1));
    const top = Math.max(1, Math.ceil(op / stap)) * stap;
    const bodem = Math.ceil(neer / stap) * stap;
    const y = (v) => boven + ((top - v) / (top + bodem)) * (hoog - boven - onder);
    const vak = (eind - links) / punten.length;
    // De rechteras gebruikt dezelfde lijnen als de linker, met eigen getallen.
    const vakken = Math.round(top / stap);
    const mooi = (v) => {
      const macht = 10 ** Math.floor(Math.log10(v));
      return [1, 2, 2.5, 5, 10].map((f) => f * macht).find((x) => x >= v * 0.9999);
    };
    const stapR = rechts ? mooi(Math.max(0.004, ...punten.map((p) => p.rechts || 0)) / vakken) : 1;
    const cijfersR = stapR >= 1 && stapR % 1 === 0 ? 0 : Math.min(3, Math.ceil(-Math.log10(stapR)) + (/25$|2\.5/.test(stapR.toPrecision(2)) ? 1 : 0));
    const staaf = Math.max(1, Math.min(48, vak * 0.75));
    const cijfers = stap >= 1 ? 0 : stap >= 0.1 ? 1 : 2;

    let uit = `<svg data-g="${n}" width="${breed}" height="${hoog}" role="img">
      <defs><pattern id="arc${n}" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
      <rect width="2" height="6" class="arc"/></pattern></defs><text x="0" y="10" class="as">${eenheid}</text>${rechts ? `<text x="${breed}" y="10" class="as" text-anchor="end">${rechts.eenheid}</text>` : ""}`;
    for (let v = -bodem; v <= top + stap / 2; v += stap) {
      const w = Math.round(v / stap) * stap;
      uit += `<line x1="${links}" x2="${eind}" y1="${y(w)}" y2="${y(w)}" class="${w ? "lijn" : "nul"}"/>
        <text x="${links - 6}" y="${y(w) + 4}" class="as" text-anchor="end">${getal(w || 0, cijfers)}</text>`;
      if (rechts && w >= 0) uit += `<text x="${eind + 6}" y="${y(w) + 4}" class="as">${getal(((w || 0) / stap) * stapR || 0, cijfersR)}</text>`;
    }
    // Zoveel tijdlabels als er zonder overlap passen.
    let elke = Math.max(1, Math.ceil((per === "dagdeel" ? 56 : 24) / vak));
    if (per === "kwartier") elke = Math.max(4, Math.ceil(elke / 4) * 4);
    let pad = "", los = true;
    punten.forEach((p, i) => {
      const mid = links + vak * (i + 0.5);
      let hoogte = 0, diepte = 0;
      if (lijn) {
        if (p.leeg) los = true;
        else {
          const v = p.delen[0][0];
          pad += `${los ? "M" : "L"}${mid} ${y(v)}`;
          los = false;
          uit += `<circle cx="${mid}" cy="${y(v)}" r="2.5" style="fill:${p.delen[0][1]}"/>`;
        }
      } else
        for (const [v, kleur] of p.delen) {
          if (!v) continue;
          const [y1, y2] = v > 0 ? [y(hoogte + v), y(hoogte)] : [y(-diepte), y(-diepte + v)];
          if (v > 0) hoogte += v;
          else diepte -= v;
          uit += `<rect x="${mid - staaf / 2}" y="${y1}" width="${staaf}" height="${Math.max(0, y2 - y1)}" style="fill:${kleur}"/>`;
        }
      if (p.geschat && hoogte + diepte) {
        const [boven, onder] = p.geschatTot === undefined ? [hoogte, -diepte] : [p.geschatTot, 0];
        uit += `<rect x="${mid - staaf / 2}" y="${y(boven)}" width="${staaf}" height="${y(onder) - y(boven)}" fill="url(#arc${n})"/>`;
      }
      if (i % elke === 0)
        uit += `<text x="${mid}" y="${hoog - 4}" class="as" text-anchor="middle">${naamVanBlok(per, new Date(p.van), false)}</text>`;
    });
    if (rechts) {
      let d = "", weg = true, stippen = "";
      punten.forEach((p, i) => {
        if (p.rechts === null) return void (weg = true);
        const x = links + vak * (i + 0.5), h = y((p.rechts / stapR) * stap);
        d += `${weg ? "M" : "L"}${x} ${h}`;
        weg = false;
        stippen += `<circle cx="${x}" cy="${h}" r="2.5" style="fill:${rechts.kleur}"/>`;
      });
      uit += `<path d="${d}" fill="none" stroke-width="2" style="stroke:${rechts.kleur}"/>${stippen}`;
    }
    if (pad) uit += `<path d="${pad}" fill="none" stroke-width="2" style="stroke:${punten[0].delen[0][1]}"/>`;
    punten.forEach((p, i) => {
      uit += `<rect class="raak" data-i="${i}" x="${links + vak * i}" y="0" width="${vak}" height="${hoog}"/>`;
    });
    return `<div class="grafiek">${uit}</svg><div class="popup" hidden></div></div>`;
  }

  _koppelGrafiek(punten, n) {
    const svg = this.shadowRoot.querySelector(`svg[data-g="${n}"]`);
    if (!svg) return;
    const popup = svg.parentElement.querySelector(".popup");
    // Alleen grafieken met dezelfde staven als de energiegrafiek kunnen zoomen.
    const zoombaar = this._zicht !== "dag" && punten.length === this._data.blokken.length;
    const toon = (el, aanraken) => {
      const i = Number(el.dataset.i);
      this._kies = i;
      this.shadowRoot.querySelectorAll(".popup").forEach((p) => (p.hidden = true));
      popup.innerHTML = (aanraken ? this._knop("dicht", "×", false, false, "Sluiten") : "") + punten[i].popup() + (aanraken && zoombaar ? this._knop("zoom", "Inzoomen") : "");
      popup.hidden = false;
      popup.classList.toggle("tik", aanraken);
      const vak = popup.parentElement.clientWidth;
      const links = el.x.baseVal.value + el.width.baseVal.value + 6;
      popup.style.left = `${links + popup.offsetWidth > vak ? Math.max(0, el.x.baseVal.value - popup.offsetWidth - 6) : links}px`;
      const knop = popup.querySelector('[data-a="zoom"]');
      if (knop) knop.onclick = () => this._doe("zoom");
      const dicht = popup.querySelector('[data-a="dicht"]');
      if (dicht) dicht.onclick = () => (popup.hidden = true);
    };
    const raken = [...svg.querySelectorAll(".raak")];
    raken.forEach((el) => {
      el.onpointerenter = (e) => e.pointerType === "mouse" && toon(el, false);
      el.onclick = () => {
        if (!vinger && zoombaar) this._zoom(Number(el.dataset.i));
      };
    });
    // Met een vinger: tik voor de popup, tik nog eens op dezelfde staaf om hem
    // te sluiten, en schuif opzij om langs de staven te gaan. Op en neer
    // blijft scrollen; de browser breekt het gebaar dan zelf af.
    let vinger = null;
    const onder = (x) => {
      const r = svg.getBoundingClientRect();
      const px = ((x - r.left) / r.width) * svg.width.baseVal.value;
      const eerste = raken[0].x.baseVal.value, breed = raken[0].width.baseVal.value;
      return raken[Math.min(raken.length - 1, Math.max(0, Math.floor((px - eerste) / breed)))];
    };
    svg.onpointerdown = (e) => {
      if (e.pointerType === "mouse") {
        vinger = null;
        return;
      }
      vinger = { x: e.clientX, open: popup.hidden ? null : this._kies, schuift: false };
    };
    svg.onpointermove = (e) => {
      if (e.pointerType === "mouse" || !vinger || vinger.klaar) return;
      if (!vinger.schuift && Math.abs(e.clientX - vinger.x) < 8) return;
      if (!vinger.schuift) svg.setPointerCapture?.(e.pointerId);
      vinger.schuift = true;
      const el = onder(e.clientX);
      if (popup.hidden || Number(el.dataset.i) !== this._kies) toon(el, true);
    };
    svg.onpointerup = (e) => {
      if (e.pointerType === "mouse" || !vinger) return;
      const el = onder(e.clientX);
      if (!vinger.schuift) {
        if (vinger.open === Number(el.dataset.i)) popup.hidden = true;
        else toon(el, true);
      }
      vinger.klaar = true;
    };
    svg.onpointercancel = () => {
      if (vinger) vinger.klaar = true;
    };
    svg.onpointerleave = (e) => {
      if (e.pointerType === "mouse") popup.hidden = true;
    };
  }
}

const STIJL = `
  :host { display: flex; flex-direction: column; gap: 8px; color: var(--primary-text-color); --knop: rgba(0,0,0,.07); --knop-aan: rgba(0,0,0,.13); --blauw: #378ADD; color-scheme: light; }
  :host([donker]) { --knop: rgba(0,0,0,.2); --knop-aan: rgba(0,0,0,.32); color-scheme: dark; }
  ha-card.vlak { padding: 16px; }
  nav { display: flex; gap: 4px; }
  form { margin-top: 10px; border: 1px solid var(--primary-color); border-radius: 12px; padding: 10px 12px; }
  .velden { display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 10px; margin: 8px 0; align-items: end; }
  label { display: flex; flex-direction: column; gap: 4px; font-size: .85em; }
  label.vink { flex-direction: row; align-items: center; min-height: 36px; }
  /* Velden zijn even doorzichtig als de knoppen; de lijst zelf moet dekken. */
  input, select { font: inherit; font-size: 16px; color: var(--primary-text-color); background: var(--knop); box-sizing: border-box; height: 36px;
    border: 1px solid rgba(127,127,127,.25); border-radius: 18px; padding: 0 14px; min-width: 0; }
  input:hover, select:hover { background-color: var(--knop-aan); }
  input:focus, select:focus { outline: none; border-color: var(--blauw); }
  input[type="checkbox"] { height: 18px; width: 18px; margin: 0 4px 0 0; padding: 0; accent-color: var(--primary-color); }
  input[type="checkbox"]:focus-visible { outline: 2px solid var(--primary-color); outline-offset: 2px; }
  select { appearance: none; -webkit-appearance: none; padding-right: 34px; text-overflow: ellipsis; cursor: pointer;
    background-image: linear-gradient(45deg, transparent 50%, currentColor 50%), linear-gradient(-45deg, transparent 50%, currentColor 50%);
    background-size: 5px 5px; background-position: right 18px center, right 13px center; background-repeat: no-repeat; }
  option { color: #212121; background: #fff; }
  :host([donker]) option { color: #fff; background: #2b2b2b; }
  .blokken { grid-column: 1 / -1; }
  fieldset { margin: 10px 0; border: 1px solid var(--divider-color, #ddd); border-radius: 12px; padding: 4px 12px 10px; min-width: 0; }
  fieldset .velden { grid-template-columns: repeat(auto-fit, minmax(125px, 1fr)); align-items: end; margin: 4px 0 8px; }
  legend { padding: 0 6px; font-weight: 500; }
  .fout { color: var(--error-color, #db4437); }
  .melding { margin: 8px 0; padding: 8px 12px; border-radius: 12px; border: 1px solid var(--warning-color, #ff9800); font-size: .9em; }
  .melding ha-icon { --mdc-icon-size: 18px; vertical-align: -3px; margin-right: 6px; color: var(--warning-color, #ff9800); }
  article label { opacity: 1; }
  article input { width: 100%; box-sizing: border-box; }
  figure .nota tr.kopje td { font-weight: 500; padding-top: 14px; text-align: left; }
  figure .nota td:nth-child(2) { opacity: .75; }
  td button { height: 28px; padding: 0 10px; margin-left: 4px; font-size: .85em; }
  :host([smal]) .stapel, :host([smal]) .stapel tbody { display: block; width: 100%; }
  :host([smal]) .stapel thead, :host([smal]) .stapel .koprij { display: none; }
  :host([smal]) .stapel tr { display: flex; flex-wrap: wrap; justify-content: space-between; gap: 2px 12px; padding: 8px 0; border-bottom: 1px solid var(--divider-color, #ddd); }
  :host([smal]) .stapel td { border: 0; padding: 0 4px; width: auto; }
  :host([smal]) .stapel td:first-child { flex-basis: 100%; text-align: left; }
  :host([smal]) .stapel td:empty { display: none; }
  :host([smal]) .nota td:first-child { font-weight: 500; }
  :host([smal]) .stapel td[data-k]::before { content: attr(data-k) " "; color: var(--secondary-text-color); font-size: .85em; }
  .leeg { color: var(--secondary-text-color); }
  .balk, .kop { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; justify-content: space-between; }
  .kop { margin-bottom: 8px; }
  .groep { display: flex; gap: 4px; align-items: center; }
  .titel { position: relative; display: inline-flex; align-items: center; justify-content: center; box-sizing: border-box; height: 36px;
    min-width: 200px; padding: 0 6px 0 14px; font-size: 16px; font-weight: 500; white-space: nowrap;
    background: var(--knop); border: 1px solid rgba(127,127,127,.25); border-radius: 18px; }
  :host([smal]) .balk .groep { width: 100%; }
  :host([smal]) .balk .titel { flex: 1; min-width: 0; }
  :host([smal]) .balk .groep + .groep button { flex: 1; padding: 0 6px; }
  :host([smal]) nav { flex-wrap: wrap; }
  :host([smal]) nav button { flex: 1 1 40%; padding: 0 6px; }
  .titel:hover, button:not(.aan):not(:disabled):hover { background: var(--knop-aan); }
  .titel:focus-within { border-color: var(--blauw); }
  .titel ha-icon { --mdc-icon-size: 20px; opacity: .7; }
  .maanden { position: absolute; top: calc(100% + 6px); left: 50%; transform: translateX(-50%); z-index: 5; width: 250px; box-sizing: border-box; padding: 10px;
    font-size: 14px; background: var(--card-background-color, #fff); -webkit-backdrop-filter: blur(24px); backdrop-filter: blur(24px);
    border: 1px solid var(--divider-color, #ddd); border-radius: 12px; box-shadow: 0 4px 16px rgba(0,0,0,.3); }
  .maanden .groep { justify-content: space-between; margin-bottom: 8px; }
  .rooster { display: grid; grid-template-columns: repeat(3, 1fr); gap: 6px; }
  .titel > button, .titel input, .titel select { position: absolute; inset: 0; width: 100%; height: 100%; padding: 0; margin: 0; opacity: 0; cursor: pointer; }
  button { font: inherit; line-height: 1; display: inline-flex; align-items: center; justify-content: center; box-sizing: border-box; height: 36px;
    color: var(--primary-text-color); background: var(--knop);
    border: 1px solid rgba(127,127,127,.25); border-radius: 18px; padding: 0 14px; min-width: 36px; cursor: pointer; }
  button.aan { background: var(--blauw); border-color: var(--blauw); color: #fff; }
  button:disabled { opacity: .4; cursor: default; }
  section { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 10px; }
  article { background: rgba(127,127,127,.12); border-radius: 12px; padding: 12px 14px; }
  article small { opacity: .7; }
  .geld { grid-template-columns: repeat(auto-fit, minmax(210px, 1fr)); }
  .geld article { display: grid; grid-template-columns: auto 1fr; gap: 6px 12px; align-items: center; align-content: start; }
  .geld .groot { grid-column: 1 / -1; font-size: 1.9em; line-height: 1.15; margin: 0; }
  .teken { width: 36px; height: 36px; border-radius: 50%; flex: none; display: inline-flex; align-items: center; justify-content: center;
    color: var(--k); background: color-mix(in srgb, var(--k) 17%, transparent); }
  .teken ha-icon { --mdc-icon-size: 20px; }
  .balans { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }
  .geld + .balans { margin-top: 10px; }
  .balans article { min-width: 0; }
  .balans b { font-weight: 500; white-space: nowrap; }
  .post { display: flex; gap: 12px; align-items: center; margin-top: 10px; }
  .post > div { flex: 1; min-width: 0; }
  .regel { display: flex; justify-content: space-between; align-items: baseline; gap: 8px; }
  .regel small { margin-left: 4px; }
  .meter { height: 6px; border-radius: 3px; background: rgba(127,127,127,.25); margin-top: 5px; overflow: hidden; }
  .meter { display: flex; }
  .meter i { display: block; height: 100%; border-radius: 3px; flex: none; }
  .meter i + i, .meter i:not(:last-child) { border-radius: 0; }
  .waarvan { margin: 6px 0 0 14px; }
  .waarvan .meter { height: 4px; margin-top: 3px; }
  .verdeling { grid-column: 1 / -1; font-size: .9em; }
  .verdeling .regel { margin-top: 5px; }
  .vak { display: inline-block; width: 10px; height: 10px; border-radius: 2px; margin-right: 6px; }
  :host([smal]) .balans { grid-template-columns: 1fr; }
  :host([smal]) .regel small { display: block; margin: 0; }
  :host([smal]) .geld { grid-template-columns: 1fr; }
  :host([smal]) .geld article { grid-template-columns: auto 1fr auto; }
  :host([smal]) .geld .groot { grid-column: auto; font-size: 1.5em; }
  .klein { font-size: .85em; opacity: .8; }
  .groot { font-size: 1.6em; font-weight: 500; margin: 2px 0; white-space: nowrap; }
  figure, details { margin: 10px 0 0; border: 1px solid rgba(127,127,127,.25); border-radius: 12px; padding: 10px 12px; }
  figure { background: rgba(127,127,127,.06); }
  figcaption, summary { font-weight: 500; }
  summary { cursor: pointer; }
  details[open] > summary { margin-bottom: 8px; }
  details p { margin: 8px 0; }
  .schuif { overflow-x: auto; }
  figure ha-icon { --mdc-icon-size: 18px; vertical-align: -3px; margin-right: 6px; color: var(--primary-color); }
  .grafiek { position: relative; }
  svg { display: block; touch-action: pan-y; user-select: none; -webkit-user-select: none; -webkit-touch-callout: none; }
  .as { font-size: 11px; fill: var(--secondary-text-color); }
  .lijn { stroke: var(--divider-color, #ddd); stroke-width: 1; }
  .nul { stroke: var(--secondary-text-color); stroke-width: 1; }
  .arc { fill: var(--card-background-color, #fff); opacity: .6; }
  .raak { fill: transparent; cursor: pointer; }
  .raak:hover { fill: var(--primary-text-color); opacity: .06; }
  .popup { position: absolute; top: 8px; z-index: 2; min-width: 190px; padding: 8px 10px; font-size: 12px;
    background: var(--card-background-color, #fff); border: 1px solid var(--divider-color, #ddd);
    border-radius: 8px; box-shadow: 0 2px 8px rgba(0,0,0,.2); pointer-events: none; }
  .popup.tik { pointer-events: auto; }
  .popup.tik strong { display: block; padding-right: 28px; }
  .popup[hidden] { display: none; }
  .popup div { display: flex; justify-content: space-between; gap: 16px; margin-top: 3px; }
  .popup .totaal { border-top: 1px solid var(--divider-color, #ddd); padding-top: 3px; }
  .popup button { margin-top: 8px; width: 100%; }
  .popup button[data-a="dicht"] { position: absolute; top: 0; right: 0; width: 36px; height: 32px; min-width: 0; margin: 0; padding: 0; font-size: 18px; border: 0; background: none; }
  .popup i, .legenda i { display: inline-block; width: 10px; height: 10px; border-radius: 2px; margin-right: 5px; }
  .legenda { display: flex; flex-wrap: wrap; gap: 6px 14px; justify-content: center; font-size: 12px; margin-top: 8px; }
  .arcering { background: repeating-linear-gradient(45deg, var(--secondary-text-color) 0 2px, transparent 2px 4px); }
  table { width: 100%; border-collapse: collapse; color: inherit; margin-top: 4px; }
  th { font-weight: 400; opacity: .75; text-align: left; }
  td, th { padding: 7px 8px; border-bottom: 1px solid rgba(127,127,127,.18); white-space: nowrap; }
  tbody tr:last-child > td { border-bottom: none; }
  td + td, th + th { text-align: right; }
  figure td + td, figure th + th { width: 1%; padding-left: 16px; }
  tr.som td { font-weight: 600; }
  .streep { height: 4px; margin-top: 4px; }
  .streep i { display: block; height: 4px; border-radius: 2px; background: var(--primary-color); }
`;

class EnergiepilotDashboard extends HTMLElement {
  static async generate(config, hass) {
    try {
      return await hass.callWS({ type: "energiepilot/dashboard" });
    } catch (fout) {
      return {
        views: [
          {
            title: "Energiepilot",
            cards: [
              {
                type: "markdown",
                content: "Het dashboard van Energiepilot is niet te laden. Controleer of de integratie is geïnstalleerd en ververs de pagina.",
              },
            ],
          },
        ],
      };
    }
  }
}

if (!customElements.get("energiepilot-card")) {
  customElements.define("energiepilot-card", EnergiepilotCard);
  window.customCards = window.customCards || [];
  window.customCards.push({
    type: "energiepilot-card",
    name: "Energiepilot",
    description: "Verbruik per jaar, maand, dag en kwartier.",
    documentationURL: "https://github.com/chrisv99/energiepilot",
  });
}
if (!customElements.get("ll-strategy-dashboard-energiepilot")) {
  customElements.define("ll-strategy-dashboard-energiepilot", EnergiepilotDashboard);
  window.customStrategies = window.customStrategies || [];
  window.customStrategies.push({
    type: "energiepilot",
    strategyType: "dashboard",
    name: "Energiepilot",
    description: "Verbruik, teruglevering, zon, batterij en apparaten, van jaar tot kwartier.",
    documentationURL: "https://github.com/chrisv99/energiepilot",
  });
}
