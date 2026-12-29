"""De database van Energiepilot (SQLite), los van die van Home Assistant.

Alle functies hier blokkeren en horen in de executor. Verbruik en meterstaat
gaan in één transactie naar de schijf: na een stroomstoring of herstart staat
alles er of niets ervan.

Er wordt bewust geen WAL gebruikt: buiten een transactie is er maar één
bestand, dat zo in een back-up kan.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date
import json
import logging
from pathlib import Path
import sqlite3
import threading
from typing import Any

from .kern.controle import Afwijking, Meterstaat
from .kern.meten import Blok

_LOGGER = logging.getLogger(__name__)

VERSIE = 1
KOPIEEN = 4
STAND_DAGEN = 60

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
                    f"BEGIN; {SCHEMA} PRAGMA user_version = {VERSIE}; COMMIT;"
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
    def _transactie(self) -> Iterator[sqlite3.Connection]:
        with self._slot:
            db = self.db
            db.execute("BEGIN IMMEDIATE")
            try:
                yield db
            except BaseException:
                db.execute("ROLLBACK")
                raise
            db.execute("COMMIT")

    @property
    def db(self) -> sqlite3.Connection:
        if self._db is None:
            raise RuntimeError("database is gesloten")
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

        Hun gegevens blijven staan.
        """
        ids: dict[tuple, int] = {}
        with self._transactie() as db:
            db.execute("UPDATE meter SET actief = 0")
            for m in meters:
                db.execute(
                    "INSERT INTO meter (rol, bron, naam, soort, eenheid) "
                    "VALUES (:rol, :bron, :naam, :soort, :eenheid) "
                    "ON CONFLICT (rol, bron) DO UPDATE SET naam = :naam, actief = 1",
                    m,
                )
                ids[(m["rol"], m["bron"])] = db.execute(
                    "SELECT id FROM meter WHERE rol = :rol AND bron = :bron", m
                ).fetchone()[0]
        return ids

    def hernoem_bron(self, oud: str, nieuw: str) -> None:
        with self._transactie() as db:
            db.execute(
                "UPDATE OR IGNORE meter SET bron = ? WHERE bron = ?", (nieuw, oud)
            )

    def staat(self, meter: int) -> Meterstaat:
        with self._slot:
            rij = self.db.execute(
                "SELECT staat FROM meter WHERE id = ?", (meter,)
            ).fetchone()
        return Meterstaat.uit_dict(json.loads(rij[0]) if rij and rij[0] else None)

    # ── schrijven ──
    def schrijf(
        self,
        regels: Iterable[Schrijf],
        duur: int,
        prijzen: Iterable[tuple[str, int, int, float]] = (),
    ) -> None:
        with self._transactie() as db:
            db.executemany(
                "INSERT OR REPLACE INTO marktprijs VALUES (?, ?, ?, ?)", prijzen
            )
            for r in regels:
                db.execute(
                    "UPDATE meter SET staat = ? WHERE id = ?",
                    (json.dumps(r.staat.naar_dict()), r.meter),
                )
                db.executemany(
                    "INSERT INTO verbruik VALUES (?, ?, ?, ?, ?, ?) "
                    "ON CONFLICT DO UPDATE SET "
                    "hoeveelheid = hoeveelheid + excluded.hoeveelheid, "
                    "gedekt_s = gedekt_s + excluded.gedekt_s, "
                    "kwaliteit = CASE WHEN kwaliteit = 'gemeten' "
                    "THEN excluded.kwaliteit ELSE kwaliteit END",
                    [
                        (
                            r.meter,
                            start,
                            duur,
                            b.kwh,
                            b.gedekt_s,
                            "geschat"
                            if b.geschat
                            else "overgenomen"
                            if r.overgenomen
                            else "gemeten",
                        )
                        for start, b in r.blokken.items()
                    ],
                )
                db.executemany(
                    "INSERT INTO afwijking "
                    "(meter, van, tot, oud, nieuw, gebruikt, reden) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?)",
                    [
                        (
                            r.meter,
                            int(a.van),
                            int(a.tot),
                            a.oud,
                            a.nieuw,
                            a.gebruikt,
                            a.reden,
                        )
                        for a in r.afwijkingen
                    ],
                )
                db.executemany(
                    "INSERT OR REPLACE INTO stand VALUES (?, ?, ?)",
                    [(r.meter, t, s) for t, s in r.standen],
                )

    def ruim_op(self, nu: float) -> None:
        with self._transactie() as db:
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

    def aantal_afwijkingen(self) -> int:
        with self._slot:
            return self.db.execute("SELECT count(*) FROM afwijking").fetchone()[0]
