# Changelog

## 0.3.0

- Een eigen dashboard met de kaart Energiepilot: jaar, maand en dag, en per dag in kwartieren, uren of dagdelen.
- Grafiek met eigen zon, batterij en net, kerncijfers en een tabel met je apparaten.
- Logo.

## 0.2.0 (29 december 2026)

- Neemt de uurwaarden over die Home Assistant van vroeger heeft, met dezelfde controle op vreemde waarden
- Instelstap **Historie**: vanaf welke datum overnemen, met per sensor hoe ver de gegevens teruggaan
- Sensor **Gegevens vanaf**
- Actie **Verbruik ophalen** (`energiepilot.haal_op`): verbruik per jaar, maand, dag, uur of kwartier
- Een vervangen sensor telt niet meer dubbel over de laatste dagen

## 0.1.0 (29 december 2026)

- Eerste versie: meet net, zon, batterij en losse apparaten elke minuut en bewaart het verbruik blijvend per kwartier
- Neemt bij de eerste start de laatste dagen over uit Home Assistant
- Vangt uitschieters, sprongen en stilstand van meters op
- Houdt rekening met herstarts en back-ups
