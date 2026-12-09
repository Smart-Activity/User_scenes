# Smart Activity User Scenes

Ontwikkelversie **0.1.0** voor **Home Assistant Core 2026.12.0**. Bewaar gedeelde lichtscènes vanuit je dashboard en open ze na een herstart opnieuw als gewone `scene.*`-entiteiten. De integratie draait lokaal en gebruikt de bestaande Home Assistant-sessie van de gebruiker.

## Lokaal installeren

1. Kopieer de map `custom_components/user_scenes` uit deze repository of ZIP naar `/config/custom_components/user_scenes` op je eigen installatie.
2. Herstart Home Assistant. Ga naar **Instellingen → Apparaten en diensten → Integratie toevoegen** en kies **Smart Activity User Scenes**.
3. Selecteer de ruimtes, optionele uitsluitingslabels en de gewone gebruikers die scènes mogen beheren. Het standaardmaximum is 10 plaatsen per ruimte. Het ingestelde maximum van 1–100 geldt per geselecteerde ruimte.
4. Via **Configureren** kun je deze keuzes aanpassen. Een lagere limiet beperkt nieuwe scènes. Scènes boven de limiet blijven beschikbaar. Een uitgeschakelde ruimte houdt haar opgeslagen scènes en blokkeert de acties totdat de ruimte opnieuw is ingeschakeld.

De repository bevat HACS-metadata en een voorlopig integratiepictogram voor het type **Integration**. HACS-installatie via `Smart-Activity/user_scenes` is pas mogelijk zodra een bevoegde beheerder de repository beschikbaar maakt. Gebruik voor de lokale ontwikkeltest de handmatige installatie.

## Acties

Gebruik de technische `area_id` uit Home Assistant, bijvoorbeeld `woonkamer`.

| Actie | Gegevens | Gedrag |
| --- | --- | --- |
| `user_scenes.create` | `area_id`, `slot`, `name`, optioneel `icon` | Legt de actuele lichtinstellingen vast in een lege plaats |
| `user_scenes.update` | `area_id`, `slot` | Vervangt de momentopname en behoudt naam, pictogram en identiteit |
| `user_scenes.activate` | `area_id`, `slot`, optioneel `transition` in seconden | Speelt de opgeslagen instellingen af |
| `user_scenes.rename` | `area_id`, `slot`, `name`, optioneel `icon` | Wijzigt de naam en eventueel het pictogram met behoud van het entiteits-ID |
| `user_scenes.delete` | `area_id`, `slot` | Verwijdert de scène en maakt de plaats vrij |
| `user_scenes.list` | `area_id` | Geeft `area_id`, `slot_limit` en een lijst met `slot`, `name`, `icon` en `entity_id` terug |

`list` geeft actieantwoorddata. Kies in Ontwikkelaarstools **Acties** voor de actie met antwoord, of vraag via de Home Assistant API expliciet een antwoord op. Een lege lijst bevat geen zichtbare opgeslagen scènes voor de gekozen ruimte. Activeren kan ook via `scene.turn_on` met het entiteits-ID uit `list`.

```yaml
action: user_scenes.create
data:
  area_id: woonkamer
  slot: 1
  name: Avond
  icon: mdi:weather-night
```

[Het Mushroom-voorbeeld](examples/mushroom.yaml) bevat kaarten voor opslaan, overschrijven (lang indrukken, met bevestiging) en activeren. Pas de `area_id` aan en plak het voorbeeld als handmatige kaart. Mushroom is alleen nodig voor dit dashboardvoorbeeld.

## Detectie en opslag

- De integratie zoekt geregistreerde `light.*`-entiteiten. De ruimte van de entiteit heeft voorrang op de ruimte van haar apparaat. Een uitsluitingslabel op de entiteit, het apparaat of de ruimte sluit de lamp uit. Uitgeschakelde lampen, bekende groepen en doorgeefentiteiten, en lampen met een ledenlijst in `entity_id` worden overgeslagen.
- De momentopname bevat aan/uit, geldige helderheid en maximaal één kleurrepresentatie uit de actieve kleurmodus. Kleureffecten, flitsen en overige attributen vallen buiten de opname. HA en de lampintegratie bepalen welke ondersteunde kleurconversies en overgangen werkelijk worden uitgevoerd.
- Opnieuw afspelen gebruikt de vaste registeridentiteit van de lamp, zodat een handmatig hernoemd lamp-ID naar dezelfde lamp verwijst. Ontbrekende, onbeschikbare, verplaatste of inmiddels uitgesloten lampen worden overgeslagen. Nieuwe lampen verschijnen na opnieuw vastleggen. Lampaansturing verloopt per lamp en kan gedeeltelijk slagen bij een apparaatfout of wijziging tijdens het afspelen.
- HA Store bewaart de scènes in `/config/.storage/user_scenes.<config_entry_id>`. Neem dit bestand en de HA-registers mee in je back-up. De identiteit per scène blijft bij herstart, bijwerken en hernoemen gelijk. Na verwijderen en opnieuw aanmaken krijgt de nieuwe scène een eigen identiteit. Het verwijderen van de integratie via HA verwijdert ook haar scèneopslag.

## Toegang en grenzen

De beheerder kiest welke gewone gebruikers toegang hebben tot **alle** geselecteerde ruimtes. Zij delen de scènes. Ook beheerders werken binnen de geselecteerde ruimtes. Elke actie vereist de context van een actief, aangemeld account. Achtergrondautomatiseringen zonder gebruikerscontext en systeemaccounts krijgen geen toegang, ook via `scene.turn_on`. Vanuit het dashboard zijn de acties rechtstreeks aan te roepen via de ingelogde gebruiker.

Voor wijzigen en activeren controleert de integratie HA-lees- en bedienrechten op de scène en toepasselijke lampen. Voor vastleggen controleert ze die rechten op alle in aanmerking komende lampen. De lijstactie filtert op leesrechten en geeft uitsluitend scènemetadata terug. Scènenamen, pictogrammen en activeringstijden in de algemene HA-entiteitenweergave vallen onder de bestaande HA-leesrechten. Kies daarom scènenamen die andere HA-gebruikers met leesrechten mogen zien.

De toegangslijst geldt voor deze integratie. Directe bediening via HA en neveneffecten van andere integraties of bestaande automatiseringen vallen onder de toegangsregels en configuratie van HA zelf. Geef proxyverlichting een uitsluitingslabel als die entiteiten andere apparaten aansturen. Gedrag via externe integraties en de scheiding tussen gewone gebruikers moeten nog worden bevestigd in een werkende HA-installatie.

## Verificatie

De implementatie is gebaseerd op de broncode van de Core-tag [2026.12.0](https://github.com/home-assistant/core/tree/2026.12.0). De workflow gebruikt het officiële Core-containerimage met die tag om de configuratiestromen, autorisatie, acties, opslag, native scèneroutering en registers te testen. Voer lokaal dezelfde opdracht uit met Docker:

```sh
docker run --rm --entrypoint python3 -e PYTHONDONTWRITEBYTECODE=1 \
  -v "$PWD:/repo:ro" -w /repo ghcr.io/home-assistant/home-assistant:2026.12.0 \
  -m unittest discover -s tests -v
```

Met alleen Python kun je de momentopnametests draaien:

```sh
python3 -m unittest discover -s tests -p test_snapshot.py -v
```

Controleer op je eigen HA-installatie met een beheerder, een toegelaten gewoon account en een gewoon account zonder toegang:

1. Bewaar een scène met een beschikbare lamp aan en een lamp uit. Herstart Core en controleer de scène, het entiteits-ID en de herstelde lichtinstellingen.
2. Hernoem de scène, overschrijf de opname en activeer via zowel de dashboardactie als `scene.turn_on`. Verwijder de scène en controleer na een herstart of de plaats leeg is.
3. Herhaal de beheeracties met het toegelaten account. Controleer met het andere account dat lijst, wijzigen en beide activatiepaden worden geweigerd. Test ook intrekking van toegang en een gebruiker met alleen leesrechten.
4. Voeg na opname een uitsluitingslabel toe of verplaats een lamp naar een andere ruimte. Activeer de opname en controleer de betrokken lampen en bestaande andere scènes.

Controleer foutmeldingen in **Instellingen → Systeem → Logboeken**. Schakel desgewenst debuglogging in bij de integratie. Debugberichten vermelden het aantal vastgelegde en aangestuurde lampen.

Status van deze lokale oplevering: de tests zonder Home Assistant zijn lokaal uitvoerbaar. De Core-tests en compatibiliteit met HACS en Mushroom moeten nog in een geschikte omgeving worden bevestigd. De test op de eigen installatie gaat vooraf aan gebruik bij IGC.

## Licentie

MIT-voorstel voor Smart Activity, ter goedkeuring vóór publicatie.
