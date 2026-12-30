"""Elke minuut meten en opslaan.

De meting zelf loopt in de event loop. Wat er geschreven moet worden wacht in
`_wacht`: mislukt het schrijven of loopt er een back-up, dan blijft het daar
staan en gaat het de volgende keer alsnog mee.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
import logging
import sqlite3

from homeassistant.components.recorder import get_instance
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import issue_registry as ir
from homeassistant.util import dt as dt_util

from . import bronnen
from .const import (
    APPARAAT,
    DOMAIN,
    GEEN_WAARDE_S,
    LADEN,
    NET_IN,
    NET_UIT,
    ONTLADEN,
    OVERNEMEN_DAGEN,
    PAUZE,
    STIL_KWH,
    ZON,
)
from .historie import lees
from .kern.controle import Meterstaat, Uitkomst, verwerk
from .kern.historie import Historie, Reeks, herzien, stilgevallen
from .kern.meten import KWARTIER_S, bewezen_zon, daglicht, verdeel
from .opslag import Database, Schrijf

_LOGGER = logging.getLogger(__name__)


@dataclass
class Meter:
    """Een sensor die gemeten wordt."""

    rol: str
    entiteit: str
    naam: str
    max_kw: float
    vermogen: str | None = None
    id: int = 0
    staat: Meterstaat | None = None
    geteld: float = 0.0
    ondergrens: float = 0.0  # daarvoor telde een voorganger
    laatst_goed: float | None = None

    def rij(self) -> dict[str, str]:
        return {
            "rol": self.rol,
            "bron": self.entiteit,
            "naam": self.naam,
            "soort": "stroom",
            "eenheid": "kWh",
        }


class Meetdienst:
    def __init__(
        self, hass: HomeAssistant, db: Database, meters: list[Meter], prijs: str | None
    ) -> None:
        self.hass = hass
        self.db = db
        self.meters = meters
        self.prijs = prijs
        self.laatst_opgeslagen: datetime | None = None
        self.afwijkingen: list[dict] = []
        self.aantal_afwijkingen = 0
        self.eerste: int | None = None
        self.licht = daglicht(hass.config.latitude, hass.config.longitude)
        self._wacht: dict[int, Schrijf] = {}
        self._prijzen: dict[int, tuple[int, float]] = {}
        self._prijzen_bekend: list[tuple[int, int, float]] = []
        self._slot = asyncio.Lock()
        self.actief = True
        self.voorrekenen: asyncio.Task | None = None
        self._schrijffout = False
        self._luisteraars: list[Callable[[], None]] = []
        # Stand van de andere meters toen de zonneteller voor het laatst liep
        self._zon_ijk: tuple[float, float] | None = None

    # ── begin ──
    async def async_laad(self) -> None:
        def laad() -> None:
            ids = self.db.zet_meters(m.rij() for m in self.meters)
            for m in self.meters:
                m.id = ids[(m.rol, m.entiteit)]
                m.staat = self.db.staat(m.id)
                m.ondergrens = self.db.historie(m.id).get("ondergrens", 0.0)
            self._lees_afwijkingen()

        await self.hass.async_add_executor_job(laad)
        nu = dt_util.utcnow().timestamp()
        for m in self.meters:
            m.laatst_goed = nu

    async def async_neem_over(self) -> None:
        """Haal op wat Home Assistant per 5 minuten bewaarde sinds onze laatste stand.

        Bij de eerste start zijn dat ongeveer tien dagen.
        """
        nu = dt_util.utcnow()
        grens = nu - timedelta(days=OVERNEMEN_DAGEN)
        reeksen: dict[int, Reeks] = {}
        try:
            for m in self.meters:
                reeksen[m.id] = await get_instance(self.hass).async_add_executor_job(
                    lees, self.hass, m.entiteit, grens, nu, "5minute"
                )
        except Exception:
            _LOGGER.exception("Waarden van Home Assistant overnemen is mislukt")
            return
        net = [r for m in self.meters if m.rol == NET_IN for r in reeksen[m.id]]
        stil = stilgevallen(reeksen.values(), sorted(net))

        def reken() -> list[Schrijf]:
            uit = []
            for m in self.meters:
                if (i := self._herzien(m, reeksen[m.id])) is not None:
                    _LOGGER.info("Historie van %s is veranderd, opnieuw", m.naam)
                    m.staat = self.db.knip(m.id, reeksen[m.id], i)
                s = m.staat
                regel = Schrijf(m.id, s, overgenomen=True)
                for i, (ts, stand) in enumerate(reeksen[m.id]):
                    if ts <= max(s.ts or 0, m.ondergrens) or (i and ts in stil):
                        continue
                    self._voeg_toe(m, regel, verwerk(s, ts, stand, m.max_kw))
                    regel.standen.append((int(ts), stand))
                regel.staat = _kopie(s)
                uit.append(regel)
            return uit

        for regel in await self.hass.async_add_executor_job(reken):
            self._zet_klaar(regel)
        await self.async_schrijf()

    def _herzien(self, m: Meter, reeks: Reeks) -> int | None:
        """Alleen bij apparaten: hun teller kan achteraf gevuld worden."""
        if m.rol != APPARAAT or not reeks:
            return None
        reeks = [r for r in reeks if r[0] > m.ondergrens]
        return herzien(self.db.standen(m.id, reeks[0][0]), reeks) if reeks else None

    async def async_historie_veranderd(self) -> bool:
        """Heeft Home Assistant intussen andere historie van een apparaat?"""
        nu = dt_util.utcnow()
        grens = nu - timedelta(days=OVERNEMEN_DAGEN)
        for m in self.meters:
            if m.rol != APPARAAT:
                continue
            reeks = await get_instance(self.hass).async_add_executor_job(
                lees, self.hass, m.entiteit, grens, nu, "5minute"
            )
            if (
                await self.hass.async_add_executor_job(self._herzien, m, reeks)
                is not None
            ):
                return True
        return False

    async def async_zet_historie(
        self, meter: int, h: Historie | None, voortgang: dict
    ) -> None:
        def schrijf() -> None:
            self.db.schrijf_historie(meter, h, voortgang)
            self._lees_afwijkingen()

        async with self._slot:
            await self.hass.async_add_executor_job(schrijf)
        self._meld()

    # ── meten ──
    async def async_minuut(self, nu: datetime) -> None:
        if not self.actief:  # wordt net afgesloten; de volgende start vult aan
            return
        self.meet(nu.timestamp(), nu.minute % 5 == 0)
        if nu.minute % 15 == 0:
            self._meet_prijzen()
        await self.async_schrijf()

    def meet(self, ts: float, bewaar_stand: bool = False) -> None:
        for m in self.meters:
            stand = bronnen.meterstand(self.hass, m.entiteit)
            if stand is not None:
                m.laatst_goed = ts
            w = bronnen.vermogen(self.hass, m.vermogen)
            regel = Schrijf(m.id, m.staat)
            self._voeg_toe(m, regel, verwerk(m.staat, ts, stand, m.max_kw, w))
            if bewaar_stand and stand is not None:
                regel.standen.append((int(ts), stand))
            regel.staat = _kopie(m.staat)
            self._zet_klaar(regel)
        self._meldingen(ts)

    def _voeg_toe(self, m: Meter, regel: Schrijf, uit: Uitkomst) -> None:
        m.geteld += sum(t.kwh for t in uit.toenames)
        licht = self.licht if m.rol == ZON else None
        regel.neem_op(
            Schrijf(
                m.id, m.staat, verdeel(uit, KWARTIER_S, licht), list(uit.afwijkingen)
            )
        )

    def _meet_prijzen(self) -> None:
        if not self.prijs or bronnen.fout_prijs(self.hass, self.prijs):
            return
        prijzen = bronnen.marktprijzen(self.hass.states.get(self.prijs))
        if prijzen != self._prijzen_bekend:
            self._prijzen_bekend = prijzen
            self._prijzen.update({v: (d, p) for v, d, p in prijzen})

    # ── schrijven ──
    def _zet_klaar(self, regel: Schrijf) -> None:
        if regel.meter in self._wacht:
            self._wacht[regel.meter].neem_op(regel)
        else:
            self._wacht[regel.meter] = regel

    async def async_schrijf(self) -> None:
        async with self._slot:
            if not self.hass.data.get(PAUZE):
                await self._schrijf()

    async def _schrijf(self) -> None:
        regels, self._wacht = self._wacht, {}
        prijzen, self._prijzen = self._prijzen, {}
        nieuw = any(r.afwijkingen for r in regels.values())

        def schrijf() -> None:
            self.db.schrijf(
                regels.values(),
                KWARTIER_S,
                [("stroom", v, d, p) for v, (d, p) in prijzen.items()],
            )
            if nieuw:
                self._lees_afwijkingen()

        try:
            await self.hass.async_add_executor_job(schrijf)
        except (sqlite3.Error, OSError) as fout:
            later, self._wacht = self._wacht, regels
            for r in later.values():
                self._zet_klaar(r)
            self._prijzen = prijzen | self._prijzen
            if not self._schrijffout:
                _LOGGER.error("Opslaan mislukt, wordt opnieuw geprobeerd: %s", fout)
            self._schrijffout = True
        else:
            self._schrijffout = False
            self.laatst_opgeslagen = dt_util.utcnow()
        self._melding("schrijffout", self._schrijffout)
        self._meld()

    @callback
    def _meld(self) -> None:
        for f in self._luisteraars:
            f()

    def _lees_afwijkingen(self) -> None:
        self.afwijkingen = self.db.afwijkingen(10)
        self.aantal_afwijkingen = self.db.aantal_afwijkingen()
        self.eerste = self.db.eerste()

    async def async_pauzeer(self) -> None:
        """Schrijf alles weg en laat het bestand met rust (back-up)."""
        async with self._slot:
            if not self.hass.data.get(PAUZE):
                await self._schrijf()
            self.hass.data[PAUZE] = True

    async def async_onderhoud(self, nu: datetime) -> None:
        """Dagelijks: oude ruwe standen weg, en elke week een kopie."""

        def onderhoud() -> None:
            self.db.ruim_op(nu.timestamp())
            if self.db.maak_kopie(dt_util.as_local(nu).date()):
                _LOGGER.debug("Wekelijkse kopie gemaakt")

        async with self._slot:
            if not self.actief or self.hass.data.get(PAUZE):
                return
            try:
                await self.hass.async_add_executor_job(onderhoud)
            except (sqlite3.Error, OSError) as fout:
                _LOGGER.error("Onderhoud van de database mislukt: %s", fout)

    async def async_stop(self) -> None:
        # Loopt er een back-up, dan gaat er niets verloren: de meterstand in de
        # database is dan ouder en het verschil wordt na de start aangevuld.
        self.actief = False
        await self.async_schrijf()

    # ── meldingen ──
    def _meldingen(self, ts: float) -> None:
        for m in self.meters:
            self._melding(
                f"geen_waarde_{m.id}",
                ts - (m.laatst_goed or ts) > GEEN_WAARDE_S,
                "geen_waarde",
                {"sensor": m.entiteit, "naam": m.naam},
            )
        zon = [m for m in self.meters if m.rol == ZON]
        if not zon:
            return

        def som(rol: str) -> float:
            return sum(m.geteld for m in self.meters if m.rol == rol)

        bewijs = som(NET_UIT) + som(LADEN) - som(NET_IN) - som(ONTLADEN)
        if self._zon_ijk is None or som(ZON) > self._zon_ijk[0]:
            self._zon_ijk = (som(ZON), bewijs)
        gemist = max(
            bewezen_zon(0, bewijs - self._zon_ijk[1], 0, 0),
            *((m.staat.tweede or 0) for m in zon),
        )
        self._melding("zon_stil", gemist > STIL_KWH, plaats={"sensor": zon[0].entiteit})

    @callback
    def _melding(
        self,
        id_: str,
        aan: bool,
        sleutel: str | None = None,
        plaats: dict[str, str] | None = None,
    ) -> None:
        bestaat = ir.async_get(self.hass).async_get_issue(DOMAIN, id_) is not None
        if aan and not bestaat:
            ir.async_create_issue(
                self.hass,
                DOMAIN,
                id_,
                is_fixable=False,
                severity=ir.IssueSeverity.WARNING,
                translation_key=sleutel or id_,
                translation_placeholders=plaats,
            )
        elif bestaat and not aan:
            ir.async_delete_issue(self.hass, DOMAIN, id_)

    @callback
    def luister(self, f: Callable[[], None]) -> Callable[[], None]:
        self._luisteraars.append(f)
        return lambda: self._luisteraars.remove(f)


def _kopie(s: Meterstaat) -> Meterstaat:
    return Meterstaat.uit_dict(s.naar_dict())
