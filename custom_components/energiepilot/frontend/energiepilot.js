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
const kwh = (v) => `${getal(v, Math.abs(v) < 10 ? 2 : 1)} kWh`;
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
  if (zicht === "jaar") return [new Date(j, 0, 1), new Date(j, 11, 31)];
  if (zicht === "maand") return [new Date(j, m, 1), new Date(j, m + 1, 0)];
  return [d, d];
}

function titel(zicht, d) {
  if (zicht === "jaar") return `${d.getFullYear()}`;
  if (zicht === "maand") return `${MAANDEN[d.getMonth()]} ${d.getFullYear()}`;
  return `${DAGEN[d.getDay()]} ${d.getDate()} ${MAANDEN[d.getMonth()]} ${d.getFullYear()}`;
}

function naamVanBlok(per, d, lang) {
  const uu = String(d.getHours()).padStart(2, "0");
  const mm = String(d.getMinutes()).padStart(2, "0");
  if (per === "maand") return lang ? `${MAANDEN[d.getMonth()]} ${d.getFullYear()}` : MAANDEN[d.getMonth()].slice(0, 3);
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
    if (!this.shadowRoot) {
      // Meteen de stijl, anders heeft de kaart nog geen breedte om op te tekenen.
      this.attachShadow({ mode: "open" }).innerHTML = `<style>${STIJL}</style>`;
    }
  }

  set hass(hass) {
    const eerste = !this._hass;
    this._hass = hass;
    if (eerste) this._laad();
  }

  connectedCallback() {
    this._breedte = new ResizeObserver(() => this._teken());
    this._breedte.observe(this);
    // Vandaag groeit door.
    this._timer = setInterval(() => this._hass && this._laad(), 5 * 60 * 1000);
  }

  disconnectedCallback() {
    this._breedte?.disconnect();
    clearInterval(this._timer);
  }

  getCardSize() {
    return 12;
  }

  getGridOptions() {
    return { columns: "full" };
  }

  get _per() {
    return { jaar: "maand", maand: "dag", dag: this._fijn }[this._zicht];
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
    if (this._zicht === "jaar") this._zicht = "maand";
    else if (this._zicht === "maand") this._zicht = "dag";
    else return;
    this._datum = new Date(d.getFullYear(), d.getMonth(), d.getDate());
    this._laad();
  }

  _knop(actie, tekst, aan = false, uit = false, label = "") {
    return `<button data-a="${actie}" class="${aan ? "aan" : ""}" ${uit ? "disabled" : ""} ${label ? `aria-label="${label}"` : ""}>${tekst}</button>`;
  }

  _teken() {
    if (!this.shadowRoot || !this.clientWidth) return;
    const data = this._data;
    const [van, tot] = periode(this._zicht, this._datum);
    const vandaag = new Date(new Date().setHours(0, 0, 0, 0));
    const begin = data?.eerste ? new Date(`${data.eerste}T00:00`) : null;

    const balk = `<div class="balk">
      <div class="groep">
        ${this._knop("vorige", "‹", false, begin && van <= begin, "Vorige periode")}
        <span class="titel">${titel(this._zicht, this._datum)}</span>
        ${this._knop("volgende", "›", false, tot >= vandaag, "Volgende periode")}
      </div>
      <div class="groep">
        ${["jaar", "maand", "dag"].map((z) => this._knop(`z:${z}`, z[0].toUpperCase() + z.slice(1), z === this._zicht)).join("")}
        ${this._knop("vandaag", "Vandaag")}
      </div>
    </div>`;

    let inhoud;
    if (this._fout) inhoud = `<ha-card class="leeg">Energiepilot: ${veilig(this._fout)}</ha-card>`;
    else if (!data) inhoud = `<ha-card class="leeg">Laden…</ha-card>`;
    else inhoud = this._inhoud(data);

    this.shadowRoot.innerHTML = `<style>${STIJL}</style>${balk}${inhoud}`;
    this.shadowRoot.querySelectorAll("button[data-a]").forEach((b) => {
      b.onclick = () => this._doe(b.dataset.a);
    });
    this._koppelGrafiek();
  }

  _doe(actie) {
    if (actie === "vorige") return this._schuif(-1);
    if (actie === "volgende") return this._schuif(1);
    if (actie === "zoom") return this._zoom(this._kies);
    if (actie === "vandaag") {
      this._datum = new Date(new Date().setHours(0, 0, 0, 0));
      this._zicht = "dag";
    } else if (actie.startsWith("z:")) this._zicht = actie.slice(2);
    else if (actie.startsWith("f:")) this._fijn = actie.slice(2);
    this._laad();
  }

  _inhoud(data) {
    const blokken = data.blokken.map((b) => ({ ...b, w: afgeleid(b.waarden) }));
    const som = {};
    for (const b of blokken) for (const [k, v] of Object.entries(b.w)) som[k] = (som[k] || 0) + v;
    const rollen = new Set(data.meters.map((m) => m.rol));
    if (!data.meters.length) return `<ha-card class="leeg">Geen gegevens in deze periode.</ha-card>`;

    const kern = [
      ["verbruik", "Verbruik", "mdi:home-lightning-bolt", "var(--primary-text-color)", true],
      ["net_in", "Van het net", "mdi:transmission-tower-export", SOORTEN[2][2], rollen.has("net_in")],
      ["net_uit", "Teruglevering", "mdi:transmission-tower-import", SOORTEN[3][2], rollen.has("net_uit")],
      ["zon", "Zonopwek", "mdi:solar-power", SOORTEN[0][2], rollen.has("zon")],
    ].filter((k) => k[4])
      .map(([k, naam, icoon, kleur]) => `<ha-card class="kern"><ha-icon icon="${icoon}" style="color:${kleur}"></ha-icon>
        <div><div class="klein">${naam}</div><div class="groot">${kwh(som[k] || 0)}</div></div></ha-card>`)
      .join("");

    const fijn = this._zicht !== "dag" ? "" : `<div class="groep">
      ${[["kwartier", "Kwartier"], ["uur", "Uur"], ["dagdeel", "Dagdeel"]]
        .map(([p, n]) => this._knop(`f:${p}`, n, p === this._fijn, p === "kwartier" && !data.kwartieren)).join("")}
    </div>`;

    const soorten = SOORTEN.filter(([k]) => (k === "eigen_zon" ? rollen.has("zon") : rollen.has(k)));
    this._blokken = blokken;
    this._soorten = soorten;

    const apparaten = data.meters.filter((m) => m.rol === "apparaat");
    let tabel = "";
    if (apparaten.length) {
      const totaal = som.verbruik || 0;
      const rest = Math.max(0, totaal - apparaten.reduce((s, m) => s + (som[m.sleutel] || 0), 0));
      const rij = (naam, v) => {
        const deel = totaal ? Math.min(100, (v / totaal) * 100) : 0;
        return `<tr><td>${veilig(naam)}<div class="streep"><i style="width:${deel}%"></i></div></td>
          <td>${kwh(v)}</td><td>${getal(deel, 0)}%</td></tr>`;
      };
      tabel = `<ha-card><h3>Apparaten</h3><table>
        <tr><th>Naam</th><th>Verbruik</th><th>Aandeel</th></tr>
        ${apparaten.map((m) => rij(m.naam, som[m.sleutel] || 0)).join("")}
        ${rij("Overig", rest)}
      </table></ha-card>`;
    }

    const geschat = blokken.reduce((s, b) => s + b.geschat, 0);
    return `<div class="kerncijfers">${kern}</div>
      <ha-card><div class="kop"><h3>Energie</h3>${fijn}</div>
        <div class="grafiek">${this._grafiek()}<div class="popup" hidden></div></div>
        <div class="legenda">${soorten.map(([, n, k]) => `<span><i style="background:${k}"></i>${n}</span>`).join("")}
          ${geschat ? `<span><i class="arcering"></i>Deels geschat</span>` : ""}</div>
      </ha-card>${tabel}`;
  }

  _grafiek() {
    const b = this._blokken;
    const breed = Math.max(280, this.clientWidth - 34);
    const hoog = 280, links = 40, onder = 20, boven = 16;
    const op = Math.max(0, ...b.map((x) => this._soorten.reduce((s, [k, , , r]) => s + (r > 0 ? x.w[k] || 0 : 0), 0)));
    const neer = Math.max(0, ...b.map((x) => this._soorten.reduce((s, [k, , , r]) => s + (r < 0 ? x.w[k] || 0 : 0), 0)));
    const stap = schaal(Math.max(op + neer, 0.1));
    const top = Math.max(1, Math.ceil(op / stap)) * stap;
    const bodem = Math.ceil(neer / stap) * stap;
    const y = (v) => boven + ((top - v) / (top + bodem)) * (hoog - boven - onder);
    const vak = (breed - links) / b.length;
    const staaf = Math.max(1, Math.min(48, vak * 0.75));

    let uit = `<svg width="${breed}" height="${hoog}" role="img" aria-label="Energie per periode">
      <defs><pattern id="arc" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
      <rect width="2" height="6" class="arc"/></pattern></defs><text x="0" y="10" class="as">kWh</text>`;
    for (let v = -bodem; v <= top + stap / 2; v += stap) {
      const n = Math.round(v / stap) * stap;
      uit += `<line x1="${links}" x2="${breed}" y1="${y(n)}" y2="${y(n)}" class="${n ? "lijn" : "nul"}"/>
        <text x="${links - 6}" y="${y(n) + 4}" class="as" text-anchor="end">${getal(Math.abs(n), stap < 1 ? (stap < 0.1 ? 2 : 1) : 0)}</text>`;
    }
    // Zoveel tijdlabels als er zonder overlap passen.
    const per = this._per;
    const nodig = per === "dagdeel" ? 56 : 24;
    let elke = Math.max(1, Math.ceil(nodig / vak));
    if (per === "kwartier") elke = Math.max(4, Math.ceil(elke / 4) * 4);
    b.forEach((x, i) => {
      const mid = links + vak * (i + 0.5);
      let boven_ = 0, onder_ = 0;
      for (const [k, , kleur, r] of this._soorten) {
        const v = x.w[k] || 0;
        if (v <= 0) continue;
        const [y1, y2] = r > 0 ? [y(boven_ + v), y(boven_)] : [y(-onder_), y(-onder_ - v)];
        if (r > 0) boven_ += v;
        else onder_ += v;
        uit += `<rect x="${mid - staaf / 2}" y="${y1}" width="${staaf}" height="${Math.max(0, y2 - y1)}" style="fill:${kleur}"/>`;
      }
      if (x.geschat && boven_ + onder_)
        uit += `<rect x="${mid - staaf / 2}" y="${y(boven_)}" width="${staaf}" height="${y(-onder_) - y(boven_)}" fill="url(#arc)"/>`;
      if (i % elke === 0)
        uit += `<text x="${mid}" y="${hoog - 4}" class="as" text-anchor="middle">${naamVanBlok(per, new Date(x.van), false)}</text>`;
      uit += `<rect class="raak" data-i="${i}" x="${links + vak * i}" y="0" width="${vak}" height="${hoog}"/>`;
    });
    return `${uit}</svg>`;
  }

  _koppelGrafiek() {
    const popup = this.shadowRoot.querySelector(".popup");
    if (!popup) return;
    const toon = (el, aanraken) => {
      const i = Number(el.dataset.i), x = this._blokken[i];
      this._kies = i;
      const regels = this._soorten
        .filter(([k]) => (x.w[k] || 0) >= 0.0005)
        .map(([k, naam, kleur]) => `<div><span><i style="background:${kleur}"></i>${naam}</span><b>${kwh(x.w[k])}</b></div>`)
        .join("");
      popup.innerHTML = `<strong>${naamVanBlok(this._per, new Date(x.van), true)}</strong>${regels}
        <div class="totaal"><span>Verbruik</span><b>${kwh(x.w.verbruik)}</b></div>
        ${x.geschat >= 0.0005 ? `<div><span>Waarvan geschat</span><b>${kwh(x.geschat)}</b></div>` : ""}
        ${aanraken && this._zicht !== "dag" ? this._knop("zoom", "Inzoomen") : ""}`;
      popup.hidden = false;
      popup.classList.toggle("tik", aanraken);
      const vak = popup.parentElement.clientWidth;
      const links = el.x.baseVal.value + el.width.baseVal.value + 6;
      popup.style.left = `${links + popup.offsetWidth > vak ? Math.max(0, el.x.baseVal.value - popup.offsetWidth - 6) : links}px`;
      const knop = popup.querySelector("button");
      if (knop) knop.onclick = () => this._doe("zoom");
    };
    this.shadowRoot.querySelectorAll(".raak").forEach((el) => {
      el.onpointerenter = (e) => e.pointerType === "mouse" && toon(el, false);
      el.onpointerup = (e) => {
        if (e.pointerType === "mouse") this._zoom(Number(el.dataset.i));
        else toon(el, true);
      };
    });
    this.shadowRoot.querySelector("svg").onpointerleave = (e) => {
      if (e.pointerType === "mouse") popup.hidden = true;
    };
  }
}

const STIJL = `
  :host { display: flex; flex-direction: column; gap: 8px; color: var(--primary-text-color); }
  ha-card { padding: 16px; }
  h3 { margin: 0; font-size: 16px; font-weight: 500; }
  .leeg { color: var(--secondary-text-color); }
  .balk, .kop { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; justify-content: space-between; }
  .kop { margin-bottom: 8px; }
  .groep { display: flex; gap: 4px; align-items: center; }
  .titel { min-width: 170px; text-align: center; font-size: 18px; }
  button { font: inherit; color: var(--primary-text-color); background: var(--card-background-color, #fff);
    border: 1px solid var(--divider-color, #ddd); border-radius: 18px; padding: 6px 14px; min-width: 36px; cursor: pointer; }
  button.aan { background: var(--primary-color); border-color: var(--primary-color); color: var(--text-primary-color, #fff); }
  button:disabled { opacity: .4; cursor: default; }
  .kerncijfers { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 8px; }
  .kern { display: flex; gap: 12px; align-items: center; padding: 12px; }
  .klein { font-size: 12px; color: var(--secondary-text-color); }
  .groot { font-size: 20px; white-space: nowrap; }
  .grafiek { position: relative; }
  svg { display: block; touch-action: pan-y; }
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
  .popup[hidden] { display: none; }
  .popup div { display: flex; justify-content: space-between; gap: 16px; margin-top: 3px; }
  .popup .totaal { border-top: 1px solid var(--divider-color, #ddd); padding-top: 3px; }
  .popup button { margin-top: 8px; width: 100%; }
  .popup i, .legenda i { display: inline-block; width: 10px; height: 10px; border-radius: 2px; margin-right: 5px; }
  .legenda { display: flex; flex-wrap: wrap; gap: 6px 14px; justify-content: center; font-size: 12px; margin-top: 8px; }
  .arcering { background: repeating-linear-gradient(45deg, var(--secondary-text-color) 0 2px, transparent 2px 4px); }
  table { width: 100%; border-collapse: collapse; margin-top: 8px; color: inherit; }
  th { font-weight: 400; font-size: 12px; color: var(--secondary-text-color); text-align: left; }
  td, th { padding: 6px 0; border-bottom: 1px solid var(--divider-color, #ddd); }
  td + td, th + th { text-align: right; padding-left: 16px; white-space: nowrap; width: 1%; }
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
