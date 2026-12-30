"""De database van Energiepilot (SQLite), los van die van Home Assistant.

Alle functies hier blokkeren en horen in de executor. Verbruik en meterstaat
gaan in één transactie naar de schijf: na een stroomstoring of herstart staat
alles er of niets ervan.

Er wordt bewust geen WAL gebruikt: buiten een transactie is er maar één
bestand, dat zo in een back-up kan.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date
import json
import logging
import math
from pathlib import Path
import sqlite3
import threading
from typing import Any

from .kern.controle import Afwijking, Meterstaat
from .kern.historie import Historie, Reeks
from .kern.klimaat import Tijden
from .kern.meten import KWARTIER_S, UUR_S, Blok

_LOGGER = logging.getLogger(__name__)

VERSIE = 7
KOPIEEN = 4
BEWAAR = 60  # zoveel uitkomsten tegelijk onthouden
STAND_DAGEN = 60
TERUG_S = 2 * UUR_S  # zo ver terug kan een verandering begonnen zijn
GELIJK_KWH = 0.002

WARMTE = """
CREATE TABLE IF NOT EXISTS warmte_stand (datum TEXT PRIMARY KEY, stand REAL NOT NULL,
    nieuw INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS warmte_maand (maand TEXT PRIMARY KEY, gj REAL NOT NULL);
CREATE TABLE IF NOT EXISTS warmte_bron (id INTEGER PRIMARY KEY CHECK (id = 1),
    bron TEXT NOT NULL, naam TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS warmte_uur (start INTEGER PRIMARY KEY, gj REAL NOT NULL,
    kosten REAL, vast REAL);
CREATE TABLE IF NOT EXISTS thermostaat (id INTEGER PRIMARY KEY CHECK (id = 1),
    entiteit TEXT NOT NULL, naam TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS afrekening (begin TEXT PRIMARY KEY, voorschot REAL,
    bonus REAL);
CREATE TABLE IF NOT EXISTS stook_uur (start INTEGER PRIMARY KEY,
    gezien_s REAL NOT NULL, stook_s REAL NOT NULL, entiteit TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS klimaat (apparaat TEXT PRIMARY KEY, units TEXT NOT NULL,
    laatste INTEGER);
CREATE TABLE IF NOT EXISTS klimaat_tijd (apparaat TEXT NOT NULL, start INTEGER NOT NULL,
    verwarmen_s REAL NOT NULL, koelen_s REAL NOT NULL, standby_s REAL NOT NULL,
    PRIMARY KEY (apparaat, start)) WITHOUT ROWID;
"""

SCHEMA = """
CREATE TABLE meter (
    id INTEGER PRIMARY KEY,
    rol TEXT NOT NULL,
    bron TEXT NOT NULL,
    naam TEXT NOT NULL,
    soort TEXT NOT NULL,
    eenheid TEXT NOT NULL,
    actief INTEGER NOT NULL DEFAULT 1,
    staat TEXT,
    historie TEXT,
    UNIQUE (rol, bron)
);
CREATE TABLE verbruik (
    meter INTEGER NOT NULL REFERENCES meter (id),
    start INTEGER NOT NULL,
    duur INTEGER NOT NULL,
    hoeveelheid REAL NOT NULL,
    gedekt_s REAL NOT NULL,
    kwaliteit TEXT NOT NULL,
    PRIMARY KEY (meter, start, duur)
) WITHOUT ROWID;
CREATE INDEX verbruik_start ON verbruik (start);
CREATE TABLE stand (
    meter INTEGER NOT NULL REFERENCES meter (id),
    ts INTEGER NOT NULL,
    stand REAL NOT NULL,
    PRIMARY KEY (meter, ts)
) WITHOUT ROWID;
CREATE TABLE afwijking (
    id INTEGER PRIMARY KEY,
    meter INTEGER NOT NULL REFERENCES meter (id),
    van INTEGER NOT NULL,
    tot INTEGER NOT NULL,
    oud REAL NOT NULL,
    nieuw REAL NOT NULL,
    gebruikt REAL NOT NULL,
    reden TEXT NOT NULL
);
CREATE TABLE marktprijs (
    soort TEXT NOT NULL,
    start INTEGER NOT NULL,
    duur INTEGER NOT NULL,
    prijs REAL NOT NULL,
    PRIMARY KEY (soort, start)
) WITHOUT ROWID;
CREATE TABLE tarief (
    id INTEGER PRIMARY KEY,
    soort TEXT NOT NULL,
    naam TEXT NOT NULL,
    van TEXT NOT NULL,
    tot TEXT,
    gegevens TEXT NOT NULL
);
"""

# (begin, GJ, verbruikskosten, vaste kosten); kosten alleen als de bron ze geeft.
type WarmteUur = tuple[int, float, float | None, float | None]


def _gelijk(ervoor: Reeks, eigen: dict[int, float]) -> tuple[float, float]:
    """De laatste kwartiergrens waarop onze stand en die van nu gelijk zijn.

    Een verandering valt pas op als het verschil groot genoeg is. Het begin
    ervan ligt dus eerder; wat daar tussen zit, zou anders wegvallen.
    """
    verschil = [
        (abs(eigen[int(ts)] - stand), (ts, stand))
        for ts, stand in reversed(ervoor)
        if int(ts) in eigen
    ]
    for d, r in verschil:
        if d <= GELIJK_KWH:
            return r
    return min(verschil)[1] if verschil else ervoor[-1]


class Gesloten(RuntimeError):
    """De database is al dicht, want Energiepilot stopt of laadt opnieuw."""


class TeNieuw(Exception):
    """De database komt van een nieuwere versie van Energiepilot."""


@dataclass
class Schrijf:
    """Alles van één meting van één meter."""

    meter: int
    staat: Meterstaat
    blokken: dict[int, Blok] = field(default_factory=dict)
    afwijkingen: list[Afwijking] = field(default_factory=list)
    standen: list[tuple[int, float]] = field(default_factory=list)
    overgenomen: bool = False

    def neem_op(self, later: Schrijf) -> None:
        """Voeg een latere meting toe die nog niet geschreven is."""
        self.staat = later.staat
        for start, b in later.blokken.items():
            hier = self.blokken.setdefault(start, Blok())
            hier.kwh += b.kwh
            hier.gedekt_s += b.gedekt_s
            hier.geschat |= b.geschat
        self.afwijkingen += later.afwijkingen
        self.standen += later.standen


def _controleer(pad: Path) -> bool:
    """Is dit een hele database?"""
    try:
        db = sqlite3.connect(f"file:{pad}?mode=ro", uri=True)
        try:
            return db.execute("PRAGMA quick_check").fetchone()[0] == "ok"
        finally:
            db.close()
    except sqlite3.DatabaseError:
        return False


class Database:
    def __init__(self, map_: Path) -> None:
        self.map = map_
        self.pad = map_ / "energiepilot.db"
        self._slot = threading.RLock()
        self._db: sqlite3.Connection | None = None
        self.hersteld: str | None = None  # naam van de gebruikte kopie, of "leeg"
        self._bewaard: dict[Any, tuple[Any, float, bool]] = {}
        self._stand = 0  # telt elke wijziging, zodat `bewaar` niets ouds geeft

    # ── openen en sluiten ──
    def open(self) -> None:
        self.map.mkdir(parents=True, exist_ok=True)
        if self.pad.exists() and not _controleer(self.pad):
            self._herstel()
        db = sqlite3.connect(self.pad, check_same_thread=False, isolation_level=None)
        try:
            db.execute("PRAGMA foreign_keys = ON")
            db.execute("PRAGMA synchronous = FULL")
            versie = db.execute("PRAGMA user_version").fetchone()[0]
            if versie > VERSIE:
                raise TeNieuw(f"versie {versie}, verwacht hoogstens {VERSIE}")
            if versie == 0:
                db.executescript(
                    f"BEGIN; {SCHEMA} {WARMTE} PRAGMA user_version = {VERSIE}; COMMIT;"
                )
            elif versie < VERSIE:
                oud = (
                    "ALTER TABLE meter ADD COLUMN historie TEXT;" if versie == 1 else ""
                )
                db.executescript(
                    f"BEGIN; {oud} {WARMTE} PRAGMA user_version = {VERSIE}; COMMIT;"
                )
        except BaseException:
            db.close()
            raise
        self._db = db

    def _herstel(self) -> None:
        """Bewaar het kapotte bestand en zet de nieuwste goede kopie terug."""
        n = 1
        while (weg := self.map / f"beschadigd-{date.today()}-{n}.db").exists():
            n += 1
        self.pad.rename(weg)
        journaal = self.map / "energiepilot.db-journal"
        if journaal.exists():
            journaal.rename(weg.with_name(weg.name + "-journal"))
        self.hersteld = "leeg"
        for kopie in reversed(self.kopieen()):
            if _controleer(kopie):
                tijdelijk = self.map / "terugzetten.tmp"
                tijdelijk.write_bytes(kopie.read_bytes())
                tijdelijk.replace(self.pad)
                self.hersteld = kopie.name
                break
        _LOGGER.error(
            "Database beschadigd, bewaard als %s; teruggezet: %s",
            weg.name,
            self.hersteld,
        )

    def sluit(self) -> None:
        with self._slot:
            if self._db is not None:
                self._db.close()
                self._db = None

    @contextmanager
    def _transactie(
        self, vanaf: float = 0, warmte: bool = True
    ) -> Iterator[sqlite3.Connection]:
        """`vanaf` en `warmte` zeggen welke gegevens er wijzigen, voor `bewaar`."""
        with self._slot:
            db = self.db
            db.execute("BEGIN IMMEDIATE")
            try:
                yield db
            except BaseException:
                db.execute("ROLLBACK")
                raise
            db.execute("COMMIT")
            self._stand += 1
            self._bewaard = {
                k: v
                for k, v in self._bewaard.items()
                if v[1] <= vanaf and not (warmte and v[2])
            }

    def bewaar[T](
        self,
        sleutel: Any,
        reken: Callable[[], T],
        tot: float = math.inf,
        warmte: bool = False,
    ) -> T:
        """Uitkomst van `reken`, onthouden tot de gegevens eronder wijzigen.

        Hij hangt af van de stroomgegevens voor `tot` en, met `warmte`, van de
        warmte. De uitkomst wordt gedeeld: verander er niets in.
        """
        with self._slot:
            if self._db is not None and sleutel in self._bewaard:
                # Achteraan zetten: wat het langst niet gevraagd is, gaat eerst weg.
                vak = self._bewaard[sleutel] = self._bewaard.pop(sleutel)
                return vak[0]
            stand = self._stand
        uit = reken()
        with self._slot:
            if stand == self._stand:  # niet tijdens het rekenen gewijzigd
                self._bewaard[sleutel] = (uit, tot, warmte)
                while len(self._bewaard) > BEWAAR:
                    del self._bewaard[next(iter(self._bewaard))]
        return uit

    def is_bewaard(self, sleutel: Any) -> bool:
        with self._slot:
            return sleutel in self._bewaard

    @property
    def db(self) -> sqlite3.Connection:
        if self._db is None:
            raise Gesloten("database is gesloten")
        return self._db

    # ── wekelijkse kopie ──
    def kopieen(self) -> list[Path]:
        return sorted(self.map.glob("kopie-*.db"))

    def maak_kopie(self, vandaag: date) -> bool:
        """Maak een gecontroleerde kopie als de laatste een week oud is."""
        oud = self.kopieen()
        if oud and oud[-1].stem[6:] <= vandaag.isoformat():
            laatste = date.fromisoformat(oud[-1].stem[6:])
            if (vandaag - laatste).days < 7:
                return False
        tijdelijk = self.map / "kopie.tmp"
        tijdelijk.unlink(missing_ok=True)
        with self._slot:
            doel = sqlite3.connect(tijdelijk)
            try:
                self.db.backup(doel)
            finally:
                doel.close()
        if not _controleer(tijdelijk):
            tijdelijk.unlink(missing_ok=True)
            raise sqlite3.DatabaseError("de kopie is niet goed")
        tijdelijk.replace(self.map / f"kopie-{vandaag.isoformat()}.db")
        for k in self.kopieen()[:-KOPIEEN]:
            k.unlink()
        return True

    # ── meters ──
    def zet_meters(self, meters: Iterable[dict[str, str]]) -> dict[tuple, int]:
        """Maak of heractiveer deze meters; andere worden niet meer gemeten.

        Hun gegevens blijven staan. Vervangt een meter een andere met dezelfde
        rol (of een apparaat met dezelfde naam), dan telt hij pas vanaf de
        laatste meting van zijn voorganger, anders zou die tijd dubbel tellen.
        """
        ids: dict[tuple, int] = {}
        with self._transactie() as db:
            liep = {r[0] for r in db.execute("SELECT id FROM meter WHERE actief = 1")}
            db.execute("UPDATE meter SET actief = 0")
            for m in meters:
                oud = db.execute(
                    "SELECT naam FROM meter WHERE rol = :rol AND bron = :bron", m
                ).fetchone()
                if m["rol"] == "apparaat" and oud and oud[0] != m["naam"]:
                    # De bewaarde standen verhuizen mee met de nieuwe naam.
                    for tabel in ("klimaat", "klimaat_tijd"):
                        db.execute(
                            f"UPDATE OR REPLACE {tabel} SET apparaat = ? "
                            "WHERE apparaat = ?",
                            (m["naam"], oud[0]),
                        )
                db.execute(
                    "INSERT INTO meter (rol, bron, naam, soort, eenheid) "
                    "VALUES (:rol, :bron, :naam, :soort, :eenheid) "
                    "ON CONFLICT (rol, bron) DO UPDATE SET naam = :naam, actief = 1",
                    m,
                )
                ids[(m["rol"], m["bron"])] = db.execute(
                    "SELECT id FROM meter WHERE rol = :rol AND bron = :bron", m
                ).fetchone()[0]
            for id_ in ids.values():
                if id_ in liep:
                    continue
                gestopt = db.execute(
                    "SELECT v.staat FROM meter v JOIN meter n ON n.id = ? "
                    "WHERE v.actief = 0 AND v.rol = n.rol "
                    "AND (v.rol <> 'apparaat' OR v.naam = n.naam)",
                    (id_,),
                ).fetchall()
                laatst = [json.loads(r[0]).get("ts") for r in gestopt if r[0]]
                vanaf = max((t for t in laatst if t), default=None)
                eigen = db.execute(
                    "SELECT staat FROM meter WHERE id = ?", (id_,)
                ).fetchone()[0]
                eigen_ts = json.loads(eigen).get("ts") if eigen else None
                if vanaf is not None and (eigen_ts is None or eigen_ts < vanaf):
                    db.execute(
                        "UPDATE meter SET staat = NULL, historie = ? WHERE id = ?",
                        (json.dumps({"ondergrens": vanaf}), id_),
                    )
        return ids

    def historie(self, meter: int) -> dict[str, Any]:
        """Hoe ver het overnemen van deze meter is, met de naad als die er is."""
        with self._slot:
            rij = self.db.execute(
                "SELECT historie FROM meter WHERE id = ?", (meter,)
            ).fetchone()
            h = json.loads(rij[0]) if rij and rij[0] else {}
            if "naad" not in h:
                naad = self.db.execute(
                    "SELECT ts, stand FROM stand WHERE meter = ? AND ts > ? "
                    "ORDER BY ts LIMIT 1",
                    (meter, h.get("ondergrens", 0)),
                ).fetchone()
                if naad:
                    h["naad"] = list(naad)
        return h

    def schrijf_historie(
        self, meter: int, h: Historie | None, voortgang: dict[str, Any]
    ) -> None:
        """Vervang de uren van deze meter. Wat ouder is dan `h.eerste` blijft staan.

        Verbeterde waarden blijven ook staan.
        """
        with self._transactie() as db:
            db.execute(
                "UPDATE meter SET historie = ? WHERE id = ?",
                (json.dumps(voortgang), meter),
            )
            if h is None:
                return
            db.execute(
                "DELETE FROM verbruik WHERE meter = ? AND duur = ? "
                "AND start >= ? AND start < ? AND kwaliteit <> 'verbeterd'",
                (meter, UUR_S, h.eerste, h.grens),
            )
            db.execute(
                "DELETE FROM afwijking WHERE meter = ? AND van >= ? AND tot <= ?",
                (meter, h.eerste, h.grens),
            )
            db.executemany(
                "INSERT OR IGNORE INTO verbruik VALUES (?, ?, ?, ?, ?, ?)",
                self._rijen(meter, h.uren, UUR_S, True),
            )
            self._tel_op(db, self._rijen(meter, h.kwartieren, KWARTIER_S, True))
            self._zet_afwijkingen(db, meter, h.afwijkingen)

    @staticmethod
    def _rijen(meter: int, blokken: dict[int, Blok], duur: int, overgenomen: bool):
        gewoon = "overgenomen" if overgenomen else "gemeten"
        return [
            (meter, s, duur, b.kwh, b.gedekt_s, "geschat" if b.geschat else gewoon)
            for s, b in blokken.items()
        ]

    @staticmethod
    def _tel_op(db: sqlite3.Connection, rijen: Iterable[tuple]) -> None:
        db.executemany(
            "INSERT INTO verbruik VALUES (?, ?, ?, ?, ?, ?) "
            "ON CONFLICT DO UPDATE SET "
            "hoeveelheid = hoeveelheid + excluded.hoeveelheid, "
            "gedekt_s = gedekt_s + excluded.gedekt_s, "
            "kwaliteit = CASE WHEN kwaliteit = 'gemeten' "
            "THEN excluded.kwaliteit ELSE kwaliteit END",
            rijen,
        )

    @staticmethod
    def _zet_afwijkingen(
        db: sqlite3.Connection, meter: int, afwijkingen: Iterable[Afwijking]
    ) -> None:
        db.executemany(
            "INSERT INTO afwijking "
            "(meter, van, tot, oud, nieuw, gebruikt, reden) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            [
                (meter, int(a.van), int(a.tot), a.oud, a.nieuw, a.gebruikt, a.reden)
                for a in afwijkingen
            ],
        )

    def hernoem_bron(self, oud: str, nieuw: str) -> None:
        with self._transactie() as db:
            db.execute(
                "UPDATE OR IGNORE meter SET bron = ? WHERE bron = ?", (nieuw, oud)
            )

    def hernoem_warmte(self, oud: str, nieuw: str) -> None:
        with self._transactie(math.inf) as db:
            db.execute("UPDATE warmte_bron SET bron = ? WHERE bron = ?", (nieuw, oud))
            db.execute(
                "UPDATE thermostaat SET entiteit = ? WHERE entiteit = ?", (nieuw, oud)
            )
            db.execute(
                "UPDATE stook_uur SET entiteit = ? WHERE entiteit = ?", (nieuw, oud)
            )

    def staat(self, meter: int) -> Meterstaat:
        with self._slot:
            rij = self.db.execute(
                "SELECT staat FROM meter WHERE id = ?", (meter,)
            ).fetchone()
        return Meterstaat.uit_dict(json.loads(rij[0]) if rij and rij[0] else None)

    def standen(self, meter: int, van: float) -> list[tuple[int, float]]:
        with self._slot:
            return self.db.execute(
                "SELECT ts, stand FROM stand WHERE meter = ? AND ts >= ? ORDER BY ts",
                (meter, int(van)),
            ).fetchall()

    def knip(self, meter: int, reeks: Reeks, i: int) -> Meterstaat:
        """Vergeet de metingen vanaf waar de historie veranderd is (`reeks[i]`).

        Wat ervoor ligt blijft staan. Geeft de meterstaat om vandaar opnieuw te
        tellen; lag alles anders, dan is die leeg en worden de uren opnieuw
        overgenomen.
        """
        with self._transactie() as db:
            eerste = db.execute(
                "SELECT min(ts) FROM stand WHERE meter = ?", (meter,)
            ).fetchone()[0]
            hele = [r for r in reeks if r[0] % KWARTIER_S == 0 and r[0] > eerste]
            # De laatste kwartiergrens van voor de verandering.
            ervoor = [r for r in hele if r[0] < reeks[i][0]]
            if ervoor:
                eigen = dict(
                    db.execute(
                        "SELECT ts, stand FROM stand WHERE meter = ? AND ts >= ?",
                        (meter, int(ervoor[-1][0]) - TERUG_S),
                    )
                )
                anker = _gelijk(ervoor, eigen)
            elif hele and eerste < reeks[0][0]:
                anker = hele[0]
            else:
                anker = None
            staat = Meterstaat()
            vanaf = 0
            if anker:
                vanaf = int(anker[0])
                staat = Meterstaat(ts=anker[0], stand=anker[1], gewijzigd=anker[0])
            else:
                rij = db.execute(
                    "SELECT historie FROM meter WHERE id = ?", (meter,)
                ).fetchone()
                oud = json.loads(rij[0]) if rij[0] else {}
                houd = {k: v for k, v in oud.items() if k == "ondergrens"}
                db.execute(
                    "UPDATE meter SET historie = ? WHERE id = ?",
                    (json.dumps(houd) if houd else None, meter),
                )
            db.execute(
                "DELETE FROM verbruik WHERE meter = ? AND duur = ? AND start >= ?",
                (meter, KWARTIER_S, vanaf),
            )
            # Ook de oude standen net voor het anker, anders lijkt het elk uur
            # opnieuw veranderd.
            db.execute(
                "DELETE FROM stand WHERE meter = ? AND ts >= ?",
                (meter, min(vanaf + 1, int(reeks[i][0]))),
            )
            db.execute(
                "DELETE FROM afwijking WHERE meter = ? AND tot > ?", (meter, vanaf)
            )
            db.execute(
                "UPDATE meter SET staat = ? WHERE id = ?",
                (json.dumps(staat.naar_dict()), meter),
            )
        return staat

    # ── schrijven ──
    def schrijf(
        self,
        regels: Iterable[Schrijf],
        duur: int,
        prijzen: Iterable[tuple[str, int, int, float]] = (),
    ) -> None:
        regels, prijzen = list(regels), list(prijzen)
        vanaf = min(
            [*(t for r in regels for t in r.blokken), *(p[1] for p in prijzen)],
            default=math.inf,
        )
        with self._transactie(vanaf, warmte=False) as db:
            db.executemany(
                "INSERT OR REPLACE INTO marktprijs VALUES (?, ?, ?, ?)", prijzen
            )
            for r in regels:
                db.execute(
                    "UPDATE meter SET staat = ? WHERE id = ?",
                    (json.dumps(r.staat.naar_dict()), r.meter),
                )
                self._tel_op(db, self._rijen(r.meter, r.blokken, duur, r.overgenomen))
                self._zet_afwijkingen(db, r.meter, r.afwijkingen)
                db.executemany(
                    "INSERT OR REPLACE INTO stand VALUES (?, ?, ?)",
                    [(r.meter, t, s) for t, s in r.standen],
                )

    def ruim_op(self, nu: float) -> None:
        with self._transactie(math.inf, warmte=False) as db:
            db.execute(
                "DELETE FROM stand WHERE ts < ?", (int(nu) - STAND_DAGEN * 86400,)
            )

    # ── lezen ──
    def verbruik(self, van: int, tot: int) -> list[dict[str, Any]]:
        with self._slot:
            rijen = self.db.execute(
                "SELECT m.rol, m.naam, v.start, v.duur, v.hoeveelheid, "
                "v.gedekt_s, v.kwaliteit FROM verbruik v JOIN meter m "
                "ON m.id = v.meter WHERE v.start >= ? AND v.start < ? "
                "ORDER BY v.start, m.id",
                (van, tot),
            ).fetchall()
        namen = (
            "rol",
            "naam",
            "start",
            "duur",
            "hoeveelheid",
            "gedekt_s",
            "kwaliteit",
        )
        return [dict(zip(namen, r, strict=True)) for r in rijen]

    def afwijkingen(self, aantal: int = 100) -> list[dict[str, Any]]:
        with self._slot:
            rijen = self.db.execute(
                "SELECT a.id, m.naam, a.van, a.tot, a.oud, a.nieuw, a.gebruikt, "
                "a.reden FROM afwijking a JOIN meter m ON m.id = a.meter "
                "ORDER BY a.tot DESC, a.id DESC LIMIT ?",
                (aantal,),
            ).fetchall()
        namen = ("id", "naam", "van", "tot", "oud", "nieuw", "gebruikt", "reden")
        return [dict(zip(namen, r, strict=True)) for r in rijen]

    def eerste(self) -> int | None:
        with self._slot:
            return self.db.execute("SELECT min(start) FROM verbruik").fetchone()[0]

    def aantal_afwijkingen(self) -> int:
        with self._slot:
            return self.db.execute("SELECT count(*) FROM afwijking").fetchone()[0]

    # ── tarieven en warmte ──
    def tarieven(self) -> list[dict[str, Any]]:
        with self._slot:
            rijen = self.db.execute(
                "SELECT id, soort, naam, van, tot, gegevens FROM tarief "
                "ORDER BY soort, van"
            ).fetchall()
        namen = ("id", "soort", "naam", "van", "tot")
        return [
            {**dict(zip(namen, r[:5], strict=True)), "gegevens": json.loads(r[5])}
            for r in rijen
        ]

    def zet_tarief(self, t: dict[str, Any], sluit: tuple[int, str] | None) -> None:
        """Bewaar een tarief; `sluit` is (id, einddatum) van de vorige periode."""
        with self._transactie() as db:
            if sluit:
                db.execute("UPDATE tarief SET tot = ? WHERE id = ?", sluit[::-1])
            db.execute(
                "INSERT OR REPLACE INTO tarief VALUES (?, ?, ?, ?, ?, ?)",
                (
                    t["id"],
                    t["soort"],
                    t["naam"],
                    t["van"],
                    t["tot"],
                    json.dumps(t["gegevens"]),
                ),
            )

    def wis_tarief(self, id_: int) -> None:
        with self._transactie() as db:
            db.execute("DELETE FROM tarief WHERE id = ?", (id_,))

    def warmte(self) -> tuple[list[tuple[str, float, bool]], dict[str, float]]:
        with self._slot:
            standen = self.db.execute(
                "SELECT datum, stand, nieuw FROM warmte_stand ORDER BY datum"
            ).fetchall()
            maanden = self.db.execute(
                "SELECT maand, gj FROM warmte_maand ORDER BY maand"
            ).fetchall()
        return [(d, s, bool(n)) for d, s, n in standen], dict(maanden)

    def zet_warmte(self, sleutel: str, waarde: float | None, nieuw: bool) -> None:
        """Sleutel is een datum (stand) of een maand (verbruik); None wist."""
        tabel, kolom = (
            ("warmte_stand", "datum")
            if len(sleutel) == 10
            else ("warmte_maand", "maand")
        )
        with self._transactie(math.inf) as db:
            if waarde is None:
                db.execute(f"DELETE FROM {tabel} WHERE {kolom} = ?", (sleutel,))
            elif tabel == "warmte_stand":
                db.execute(
                    "INSERT OR REPLACE INTO warmte_stand VALUES (?, ?, ?)",
                    (sleutel, waarde, int(nieuw)),
                )
            else:
                db.execute(
                    "INSERT OR REPLACE INTO warmte_maand VALUES (?, ?)",
                    (sleutel, waarde),
                )

    def warmtebron(self) -> dict[str, Any]:
        """De gekoppelde bron en wat ervan bewaard is."""
        with self._slot:
            bron = self.db.execute("SELECT bron, naam FROM warmte_bron").fetchone()
            rij = self.db.execute(
                "SELECT count(*), min(start), max(start), sum(gj), count(kosten) "
                "FROM warmte_uur"
            ).fetchone()
        namen = ("aantal", "eerste", "laatste", "gj", "met_kosten")
        return {
            "bron": bron[0] if bron else None,
            "naam": bron[1] if bron else None,
            **dict(zip(namen, rij, strict=True)),
        }

    def koppel_warmte(self, bron: str | None, naam: str = "", wis: bool = False):
        """Zonder bron stopt de koppeling; de gegevens gaan alleen weg met `wis`."""
        with self._transactie(math.inf) as db:
            db.execute("DELETE FROM warmte_bron")
            if wis:
                db.execute("DELETE FROM warmte_uur")
            if bron:
                db.execute("INSERT INTO warmte_bron VALUES (1, ?, ?)", (bron, naam))

    def warmte_uren(self) -> list[WarmteUur]:
        with self._slot:
            return self.db.execute(
                "SELECT start, gj, kosten, vast FROM warmte_uur ORDER BY start"
            ).fetchall()

    def zet_warmte_uren(self, bron: str, uren: list[WarmteUur]) -> None:
        """Vervang de tijd die `uren` beslaat; wat daarbuiten ligt, blijft."""
        if not uren:
            return
        with self._transactie(math.inf) as db:
            nu = db.execute("SELECT bron FROM warmte_bron").fetchone()
            if not nu or nu[0] != bron:  # ondertussen ontkoppeld of gewisseld
                return
            db.execute(
                "DELETE FROM warmte_uur WHERE start BETWEEN ? AND ?",
                (min(uren)[0], max(uren)[0]),
            )
            db.executemany("INSERT INTO warmte_uur VALUES (?, ?, ?, ?)", uren)

    def thermostaat(self) -> dict[str, Any]:
        with self._slot:
            t = self.db.execute("SELECT entiteit, naam FROM thermostaat").fetchone()
            laatste = self.db.execute("SELECT max(start) FROM stook_uur").fetchone()[0]
        return {
            "entiteit": t[0] if t else None,
            "naam": t[1] if t else None,
            "laatste": laatste,
        }

    def kies_thermostaat(
        self, entiteit: str | None, naam: str = "", vanaf: int = 0
    ) -> None:
        """Zonder thermostaat wordt er niet gesplitst; bewaarde uren blijven.

        Bij een andere thermostaat vervallen de uren sinds `vanaf`: die worden
        opnieuw gelezen, zodat een verkeerde keuze te herstellen is.
        """
        with self._transactie(math.inf) as db:
            db.execute("DELETE FROM thermostaat")
            if entiteit:
                db.execute("INSERT INTO thermostaat VALUES (1, ?, ?)", (entiteit, naam))
                db.execute(
                    "DELETE FROM stook_uur WHERE entiteit <> ? AND start >= ?",
                    (entiteit, vanaf),
                )

    def stook_uren(self) -> dict[int, tuple[float, float]]:
        """Leeg als er geen thermostaat gekozen is."""
        with self._slot:
            rijen = self.db.execute(
                "SELECT start, gezien_s, stook_s FROM stook_uur "
                "WHERE EXISTS (SELECT 1 FROM thermostaat)"
            ).fetchall()
        return {start: (gezien, stook) for start, gezien, stook in rijen}

    def zet_stook_uren(
        self, entiteit: str, uren: dict[int, tuple[float, float]]
    ) -> None:
        with self._transactie(math.inf) as db:
            nu = db.execute("SELECT entiteit FROM thermostaat").fetchone()
            if not nu or nu[0] != entiteit:  # ondertussen gewisseld
                return
            db.executemany(
                "INSERT OR REPLACE INTO stook_uur VALUES (?, ?, ?, ?)",
                [(start, *w, entiteit) for start, w in uren.items()],
            )

    # ── standen van airco's ──
    def zet_klimaat(self, keuze: dict[str, list[str]]) -> None:
        """Per apparaat de binnenunits. Bewaarde standen blijven altijd staan."""
        nieuw = {naam: json.dumps(sorted(units)) for naam, units in keuze.items()}
        with self._slot:
            oud = dict(self.db.execute("SELECT apparaat, units FROM klimaat"))
        if nieuw == oud:
            return
        with self._transactie(warmte=False) as db:
            for naam in oud.keys() - nieuw.keys():
                db.execute("DELETE FROM klimaat WHERE apparaat = ?", (naam,))
            for naam, units in nieuw.items():
                if oud.get(naam) != units:  # opnieuw lezen zover dat kan
                    db.execute(
                        "INSERT OR REPLACE INTO klimaat VALUES (?, ?, NULL)",
                        (naam, units),
                    )

    def klimaat(self) -> dict[str, tuple[list[str], int | None]]:
        """Apparaat → (binnenunits, laatst gelezen kwartier)."""
        with self._slot:
            rijen = self.db.execute("SELECT * FROM klimaat").fetchall()
        return {naam: (json.loads(units), laatste) for naam, units, laatste in rijen}

    def zet_klimaat_tijden(self, naam: str, units: list[str], tijden: Tijden) -> None:
        if not tijden:
            return
        with self._transactie(min(tijden), warmte=False) as db:
            nu = db.execute(
                "SELECT units FROM klimaat WHERE apparaat = ?", (naam,)
            ).fetchone()
            if not nu or json.loads(nu[0]) != units:  # ondertussen gewijzigd
                return
            db.executemany(
                "INSERT OR REPLACE INTO klimaat_tijd VALUES (?, ?, ?, ?, ?)",
                [(naam, start, *t) for start, t in tijden.items()],
            )
            db.execute(
                "UPDATE klimaat SET laatste = ? WHERE apparaat = ?",
                (max(tijden), naam),
            )

    def klimaat_tijden(self, van: int, tot: int) -> dict[str, Tijden]:
        """Alleen van apparaten waarvoor nu binnenunits gekozen zijn."""
        with self._slot:
            uit: dict[str, Tijden] = {
                r[0]: {} for r in self.db.execute("SELECT apparaat FROM klimaat")
            }
            rijen = self.db.execute(
                "SELECT * FROM klimaat_tijd WHERE start >= ? AND start < ?", (van, tot)
            ).fetchall()
        for naam, start, *t in rijen:
            if naam in uit:
                uit[naam][start] = tuple(t)
        return uit

    def afrekening(self, begin: str) -> tuple[float | None, float | None]:
        """(voorschot per maand, eenmalige bonus) van een contractjaar."""
        with self._slot:
            rij = self.db.execute(
                "SELECT voorschot, bonus FROM afrekening WHERE begin = ?", (begin,)
            ).fetchone()
        return (rij[0], rij[1]) if rij else (None, None)

    def zet_afrekening(
        self, begin: str, voorschot: float | None, bonus: float | None
    ) -> None:
        with self._transactie(math.inf, warmte=False) as db:
            db.execute(
                "INSERT OR REPLACE INTO afrekening VALUES (?, ?, ?)",
                (begin, voorschot, bonus),
            )

    def marktprijzen(self, van: int, tot: int) -> list[tuple[int, int, float]]:
        with self._slot:
            return self.db.execute(
                "SELECT start, duur, prijs FROM marktprijs WHERE soort = 'stroom' "
                "AND start >= ? AND start < ? ORDER BY start",
                (van - 86400, tot),
            ).fetchall()
