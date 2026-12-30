# Changelog

## 0.12.1 (30 december 2026)

- Zonopwek: van de zelf gebruikte zon staat er nu bij hoeveel direct is gebruikt en hoeveel via de accu

## 0.12.0 (30 december 2026)

- Airco splitsen in verwarmen, koelen en stand-by: kies bij het apparaat de binnenunits die op de meter zitten (optioneel)
- De tegel **Warmte en koude** telt stadsverwarming en airco samen, met de verdeling eronder. Zonder airco heet hij **Kosten warmte**
- **Kosten stroom** en **Bespaard door batterij** hebben ook een verdeling; de losse tabel *Batterij* vervalt
- De tegels en grafieken met kosten zijn zonder vaste kosten; die staan samen onderaan in de tabel, met de vermindering energiebelasting
- Gekozen knoppen zijn blauw, los van het thema
- De airco staat onder **Verbruik**, in de grafiek **Warmte en koude** en gesplitst in de tabel
- Nieuwe kleuren: verwarming oranje, tapwater groen, airco verwarmen rood en koelen blauw

## 0.11.0 (30 december 2026)

- Nieuwe tegels: kosten en besparing groot bovenaan, daaronder een energiebalans die laat zien waar de stroom vandaan komt en waar die heen gaat

## 0.10.4 (30 december 2026)

- Invoervelden en keuzelijsten zijn even doorzichtig als de knoppen en hebben dezelfde vorm

## 0.10.3 (30 december 2026)

- Na een herstart en na een tariefwijziging worden de jaren op de achtergrond alvast berekend, zodat Jaar en Jaren meteen openen
- Een voorschot, bonus of meterstand invullen laat de berekende jaren staan

## 0.10.2 (30 december 2026)

- Jaarafrekening: het betaalde voorschot staat ter info onder het totaal; het telt niet mee in het totaal
- Jaar en Jaren openen veel sneller: afgesloten jaren worden onthouden in plaats van bij elke klik opnieuw berekend

## 0.10.1 (30 december 2026)

- Jaarafrekening zonder verwachting: een lopend contractjaar telt alleen wat gemeten is, tot en met gisteren, met het voorschot van de volle maanden. Een contract dat nog niet loopt staat er niet bij

## 0.10.0 (30 december 2026)

- Overzicht **Jaren**: verbruik en kosten van maximaal tien jaar naast elkaar
- Tabblad **Jaarafrekening**: de afrekening van stroom per contractjaar, opgebouwd zoals die van je leverancier, met je voorschot en een eenmalige bonus
- Loopt het contractjaar nog, dan schat Energiepilot de rest uit je verbruik op dezelfde dagen een jaar eerder
- Het begin van het contract is nu bij elk tarief in te vullen, ook zonder salderen

## 0.9.0 (30 december 2026)

- Zonnebonus bij een dynamisch contract: een percentage bovenop teruglevering tussen zonsopkomst en zonsondergang. Optioneel: leeg laten is geen bonus

## 0.8.1 (30 december 2026)

- Opgelost: salderen bij normaal en dal en bij tijdblokken. Een overschot in het ene tarief werd vergoed tegen de prijs van het andere tarief; het telt nu tegen de prijs van het eigen tarief, zoals op de jaarnota. Contracten met één tarief en dynamische contracten rekenen hetzelfde als voorheen

## 0.8.0 (30 december 2026)

- Stadsverwarming splitsen in verwarming en tapwater. Optioneel: kies op het tabblad **Meterstanden** de thermostaat van de stadsverwarming
- Verwarmen beide tegelijk, dan schat Energiepilot de verdeling uit de verwarmtijd en het verbruik van je andere stookuren

## 0.7.0 (30 december 2026)

- Stadsverwarming koppelen: verbruik en kosten automatisch overnemen, bijvoorbeeld uit de integratie [Eneco](https://github.com/frankwiersma/ha-eneco). Koppelen gaat op het tabblad **Meterstanden**
- Met een koppeling is de stadsverwarming ook per dag en per uur te zien
- Eén grafiek voor de stadsverwarming: kosten als staven (linkeras) en verbruik in GJ als lijn (rechteras)
- Verbruik dat zelf is ingevoerd blijft staan en vult de dagen die de koppeling niet heeft
- Apparaten zonder verbruik in de gekozen periode staan niet meer in het kostenoverzicht
- Opgelost: melding "database is gesloten" in het logboek als je snel achter elkaar apparaten toevoegt

## 0.6.2 (30 december 2026)

- Opgelost: werd het verbruik van een apparaat achteraf op een andere tijd gezet, dan kon het begin van de beurt wegvallen

## 0.6.1 (30 december 2026)

- Tegel **Bespaard door batterij**: groen als de batterij geld bespaart, rood als hij geld kost
- Maand kiezen in een rooster met twaalf maanden per jaar, in plaats van een lange lijst
- Knoppen iets donkerder, passend bij een licht of donker thema

## 0.6.0 (30 december 2026)

- Krijgt de teller van een apparaat achteraf historie in Home Assistant, dan neemt Energiepilot die vanzelf over
- Klik op de datum, de maand of het jaar om er direct een te kiezen
- Aanraakscherm: schuif met je vinger langs de staven; een tweede tik, het kruisje, scrollen of ernaast tikken sluit de popup
- Jaar: grafiek met het verbruik van de stadsverwarming in GJ
- Knoppen in dezelfde stijl als de grafieken en netjes uitgelijnd
- Bedragen in de tegels in de gewone tekstkleur; legenda bij de batterij: Bespaard en Gekost
- Een meting die precies tijdens het herladen viel, gaf een foutmelding in het logboek

## 0.5.0 (30 december 2026)

- Nieuwe tariefsoort: vast met eigen tijdblokken, met per blok de uren, de dagen, de periode van het jaar en de prijs
- Salderen per tarief bij normaal en dal en bij tijdblokken: teruglevering valt eerst weg tegen afname in hetzelfde tarief, een overschot daarna tegen de andere tarieven

## 0.4.3 (30 december 2026)

- Kleuren bij de kerncijfers bovenin: kosten rood, opbrengst groen, en een eigen kleur voor verbruik, net, zon en batterij

## 0.4.2 (29 december 2026)

- Tarieven: vermindering energiebelasting per jaar, bij elk stroomcontract en verrekend per dag
- Bij een dag tellen de vaste kosten mee in het totaal

## 0.4.1 (29 december 2026)

- Salderen gaat in op de begindatum van het contract; verbruik van daarvoor telt niet meer mee
- Het begin van het contract vul je in als dag-maand; het veld verschijnt nu zodra je salderen aanvinkt
- Onwaarschijnlijk hoge vaste kosten worden geweigerd, bijvoorbeeld door een vergeten komma
- De tabel met alle waarden staat bij een dag per dagdeel
- Uitleg over de berekening uit de kaart gehaald

## 0.4.0 (29 december 2026)

- Tarieven per periode: vast, vast met normaal en dal, of dynamisch; achteraf te wijzigen
- Kosten en inkoopprijs in de kaart, met salderen over het contractjaar tot 2027
- **Bespaard door batterij**: de rekening met en zonder batterij
- Stadsverwarming: meterstanden of maandverbruik invoeren, met kosten per maand en jaar
- Kosten en gemiddelde prijs per apparaat
- Tabblad met opgevangen afwijkingen
- Nieuwe opmaak van de kaart, breder dashboard en tegels voor batterij in en uit
- De database wordt bij de eerste start vanzelf bijgewerkt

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
