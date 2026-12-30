<p align="center"><img src="custom_components/energiepilot/brand/logo@2x.png" alt="Energiepilot" width="420"></p>

# Energiepilot

Home Assistant-integratie die het verbruik van net, zon, batterij en losse
apparaten per kwartier meet, blijvend bewaart en toont van jaar tot kwartier,
met prijzen, kosten en stadsverwarming.

[Installeren](#installeren) · [Werking](#werking) · [Dashboard](#dashboard) · [Tarieven en kosten](#tarieven-en-kosten) · [Gegevens](#gegevens) · [Licentie](#licentie)

## Installeren

### Wat je nodig hebt

- Home Assistant 2026.10 of nieuwer
- de Marketplace (voorheen HACS)
- een P1-meter met een totaalteller voor verbruik

### Stappen

1. Voeg in de Marketplace `https://github.com/chrisv99/energiepilot` toe als eigen repository (type *Integratie*), download **Energiepilot** en herstart Home Assistant.
2. Voeg bij *Apparaten en diensten* de integratie **Energiepilot** toe. Sensoren uit je Energie-dashboard zijn al ingevuld.
3. Voeg losse apparaten toe met **Apparaat toevoegen**.
4. Kies bij *Dashboard toevoegen* onder *Community-dashboards* **Energiepilot**. Ververs de pagina als het er nog niet tussen staat.

### Bronnen

| Bron | Eenheid | Verplicht |
|---|---|---|
| Verbruik van het net, een of meer sensoren | Wh, kWh of MWh | ja |
| Teruglevering | Wh, kWh of MWh | nee |
| Totale opwek van de zonnepanelen | Wh, kWh of MWh | nee |
| Huidig vermogen van de zonnepanelen | W of kW | nee, alleen voor de melding dat de teller stilstaat |
| Batterij geladen en ontladen | Wh, kWh of MWh | nee |
| Kale beursprijs (Nord Pool, `raw_today`) | per kWh | nee, alleen bij een dynamisch contract |
| Losse apparaten | Wh, kWh of MWh | nee |

Gebruik voor energie altijd een totaalteller, geen teller die elke dag opnieuw
begint.

## Werking

- Elke minuut worden de meterstanden gelezen en de toename bij het lopende kwartier opgeteld.
- Bij de eerste start worden de 5-minutenwaarden overgenomen die Home Assistant nog heeft, meestal ongeveer tien dagen.
- Van daarvoor worden de uurwaarden overgenomen, standaard alles wat er is. Opnieuw overnemen telt niets dubbel.
- Na een herstart of storing wordt het gemiste verbruik over de gemiste kwartieren verdeeld en als geschat bewaard. Het totaal blijft gelijk aan de meterstand.
- Een onmogelijke sprong of daling telt pas mee als hij een kwartier aanhoudt. Een teller die overloopt, stilstaat of opnieuw begint wordt herkend.
- Per meter is een maximaal vermogen in te stellen. Meer dan dat kan er nooit bij komen.
- Staat de zonneteller stil, geeft een sensor lang geen waarde of lukt opslaan niet, dan komt er een melding onder *Reparaties*.

| Sensor | Toont |
|---|---|
| Laatst opgeslagen | Wanneer er voor het laatst is opgeslagen |
| Gegevens vanaf | De eerste dag waarvan er gegevens zijn |
| Afwijkingen | Hoeveel vreemde waarden zijn opgevangen, met de laatste tien als attribuut |

De actie `energiepilot.haal_op` geeft het verbruik per meter terug, per jaar,
maand, dag, uur of kwartier.

## Dashboard

- Jaren (maximaal tien), jaar, maand en dag; tik of klik op een staaf om in te zoomen. Een dag is te zien in kwartieren, uren of dagdelen. Klik op de datum om direct een andere dag, maand of jaar te kiezen.
- Tegels met kosten, bespaard door batterij, verbruik, van het net, teruglevering, zonopwek en batterij in en uit.
- Uitklapbaar een tabel met alle waarden, bij een dag per dagdeel.
- Grafiek met eigen zon, batterij en net; wat geschat is, is gearceerd.
- Grafieken met inkoopprijs, kosten stroom, bespaard door batterij en kosten stadsverwarming.
- Per apparaat het verbruik, het aandeel, de gemiddelde prijs en de kosten.

Dagen van vóór de installatie hebben uurwaarden en dus geen kwartieren. De
kaart is ook los te gebruiken als `custom:energiepilot-card`; andere
onderdelen zijn niet nodig.

## Tarieven en kosten

Vul na het installeren in de kaart je tarieven in; zonder tarief zijn alleen
kWh te zien.

- **Tarieven:** per periode voor stroom (vast, normaal en dal, eigen tijdblokken, of dynamisch) en stadsverwarming (per GJ), met vaste kosten, vermindering energiebelasting (per jaar, verrekend per dag) en terugleververgoeding. Een nieuwe periode sluit de vorige af.
- **Tijdblokken:** voor vaste contracten met prijzen per dagdeel of seizoen. Per blok vul je de uren, de dagen (alle, maandag t/m vrijdag, weekend, of weekend en feestdagen), de periode van het jaar en de prijs in. Past een moment in meer blokken, dan geldt het bovenste; buiten de blokken geldt de gewone prijs. *Voorbeeld zomer en winter* vult een indeling met zes prijzen vast in.
- **Meterstanden:** stand of maandverbruik van de stadsverwarming in GJ. Zelf ingevoerde warmte is alleen per maand en jaar te zien.
- **Bedragen** worden steeds opnieuw berekend; een tarief achteraf wijzigen verandert de bedragen en niet het verbruik.
- **Kosten** in de tegels en grafieken zijn zonder vaste kosten. Die staan samen onderaan in de tabel, met de vermindering energiebelasting.
- **Zelf gebruikte zon** is alles wat niet is teruggeleverd. *Direct* ging naar het huis, *via de accu* is wat er van de zon in de accu ging. De zon telt eerst voor het huis; dat is niet apart te meten als de accu tegelijk van het net laadt.
- **Bespaard door batterij** is de rekening zonder batterij min de rekening met batterij. Per uur of dag kan dat negatief zijn.
- **Salderen** (tot 2027) wordt verrekend vanaf het begin van het contract, per contractjaar. Dat is de begindatum van de periode, of een ingevulde dag en maand als de prijs tijdens het contract wijzigde. Bij meer tarieven valt teruglevering weg tegen de prijs van het eigen tarief, ook als een overschot van de afname in een ander tarief afgaat, zoals op een jaarnota. Alleen wat je over het hele contractjaar meer teruglevert dan je afneemt krijgt de vergoeding. Dag- en maandbedragen zijn dan een benadering.
- **Dynamisch:** beursprijzen worden bewaard vanaf de installatie. Voor eerdere dagen is er geen prijs, en dat staat erbij.
- **Zonnebonus** (optioneel, bij een dynamisch contract zoals dat van Zonneplan): een percentage bovenop de terugleververgoeding (beursprijs plus opslag) voor kwartieren tussen zonsopkomst en zonsondergang, alleen als dat bedrag positief is. De zontijden volgen uit de locatie van Home Assistant. Een jaarmaximum van de leverancier wordt niet meegerekend.
- Een nieuw apparaat begint met de historie die Home Assistant van die sensor heeft. Komt daar later oudere historie bij (tot ongeveer tien dagen terug), dan volgt Energiepilot binnen een uur.
- Kosten per apparaat zijn een schatting tegen de inkoopprijs van elk moment.

Alleen een beheerder kan tarieven en standen wijzigen.

### Airco: verwarmen en koelen splitsen

Kies bij het apparaat, onder **Verwarmen en koelen splitsen met**, alle
binnenunits die op dezelfde meter zitten. Dit is optioneel; zonder keuze is de
airco een gewoon apparaat.

- Staat er een binnenunit op verwarmen, dan telt het verbruik als verwarmen. Koelen en drogen tellen als koelen; staat alles uit of op ventileren, dan is het stand-by.
- Op automatisch is splitsen alleen mogelijk als de airco meldt of hij verwarmt of koelt.
- Splitsen kan zover Home Assistant de standen nog kent, standaard 10 dagen terug. Daarna bewaart Energiepilot ze zelf. Ouder verbruik heet *niet gesplitst*.
- De tegel en de grafiek **Warmte en koude** tellen de airco mee, zonder de vaste kosten van de stadsverwarming; die staan in de tabel. De kosten van de airco zitten ook in **Kosten stroom**; tel de twee tegels dus niet bij elkaar op.

### Jaarafrekening

Het tabblad **Jaarafrekening** laat per contractjaar zien wat je voor stroom betaalt: afname, teruglevering, salderen, vaste kosten en de vermindering energiebelasting. Vul je voorschot per maand in en je ziet of je ongeveer geld terugkrijgt of moet bijbetalen.

- **Contractjaar:** loopt van het begin van het contract tot een jaar later, of tot het laatste tarief van dat contract eindigt. Wijzigt de prijs tijdens het contract, vul dan bij elke periode dezelfde begindatum in.
- **Lopend jaar:** telt alleen wat gemeten is, tot en met gisteren, en vergelijkt dat met het voorschot van de volle maanden. Er wordt niets geschat; de stand voorspelt de eindafrekening dus niet.
- **Onvolledig:** ontbreekt er een tarief, dan is er geen totaal. Ontbreken er metingen, dan staat dat erbij.

Het blijft een benadering: je leverancier rekent met eigen meterstanden.

### Stadsverwarming koppelen

Met de integratie [Eneco](https://github.com/frankwiersma/ha-eneco) hoef je
verbruik en kosten van de stadsverwarming niet zelf in te voeren.

1. Installeer Eneco via HACS en log in met je Mijn Eneco-gegevens. Energiepilot krijgt die gegevens niet te zien.
2. Ga in de kaart naar **Meterstanden** en kies **Koppelen**.
3. Kies *Eneco heat*. De historie wordt meteen overgenomen; daarna kijkt Energiepilot elk uur of er iets nieuws is.

- Verbruik is te zien per jaar, maand, dag en uur. Van de eerste tijd heeft Eneco soms alleen dagtotalen.
- Kosten komen van Eneco, inclusief btw en vaste kosten. Een eigen warmtetarief geldt alleen voor dagen zonder kosten van Eneco.
- Eneco loopt achter: de laatste dagen kunnen nog ontbreken.
- Ontkoppelen laat de overgenomen gegevens staan.
- Andere statistieken in GJ zijn ook te koppelen. De kosten volgen dan uit je eigen tarief.

#### Verwarming en tapwater splitsen

Optioneel. Kies op het tabblad **Meterstanden** bij de koppeling
**Thermostaat kiezen** en selecteer de thermostaat die de stadsverwarming
aanstuurt. Hij moet in Home Assistant melden wanneer hij verwarmt (`hvac_action`).

- Verwarmt de thermostaat niet, dan telt alle warmte als tapwater.
- Verwarmt hij wel, dan gaat het normale verbruik voor die verwarmtijd eraf; de rest is tapwater. Wat normaal is, leert Energiepilot uit je eigen stookuren; tot er zes zijn, rekent het met 0,052 GJ per uur verwarmen. Dit deel is een schatting.
- Splitsen kan zover Home Assistant de thermostaat nog kent, standaard 10 dagen terug. Daarna bewaart Energiepilot de verwarmtijd zelf. Oudere warmte heet *niet gesplitst*.
- Kies *Geen* om niet te splitsen.

## Gegevens

- Alles staat in `/config/energiepilot/energiepilot.db` (SQLite) en gaat mee in de back-up van Home Assistant.
- Elke week komt er een gecontroleerde kopie in dezelfde map; de laatste vier blijven staan. Is de database beschadigd, dan wordt de nieuwste goede kopie teruggezet.
- De integratie verwijderen verwijdert de gegevens niet.
- Er gaat niets naar buiten.

## Licentie

Deze integratie is gratis voor persoonlijk, niet-commercieel gebruik. Zie [LICENSE](LICENSE).
