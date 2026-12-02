# Ensikäynnin kalenteri: SUUNNITELMA

> **Alkuperäinen suunnitelma (1.12.2026).** Toteutus on muuttunut tämän jälkeen: kolmen tunnin lohkojen tilalla ovat tasatuntiset aloitukset, ja kehystys ja termit ovat uusia. Ajantasainen kuvaus on README:ssä.

Hyväksytty 1.12.2026. Uusi demo tulee omaan kansioonsa, ja nykyinen `kotova-tyonjohto` jää ennalleen.

**Aikataulu: demon pitää olla valmis huomenna.** Laajuus on mitoitettu yhdelle työpäivälle.

## 1. Ongelma

Uusi asiakas tulee usein kokeilusiivouksen tai kampanjan kautta. Ensimmäiselle käynnille menee kokenut siivooja, ei myyjä. Asiakkaan kotona hän sopii jatkosta: kuinka usein, minä päivänä ja kuka siivoaa jatkossa. Tällä hetkellä hän joutuu (oletuksemme mukaan) soittamaan toimistoon, jotta joku tarkistaa vapaat ajat ERP:stä. Asiakas odottaa, ja kauppa voi jäädä auki.

**Ratkaisu:** puhelimella käytettävä komponentti, joka on liitetty CRM:ään/ERP:hen. Ensikäynnin tekijä näkee itse, mitkä toistuvat aikapaikat ovat vapaana valitulla aikajänteellä, ja voi sopia ajan ja tekijän saman tien.

## 2. Käyttäjä

Demossa on yksi käyttäjätyyppi: **ensikäynnin tekijä**. Se on kokenut työntekijä, jolla on valtuudet sopia asiakkaan kanssa. Muita rooleja ei ole. Siivoojat ovat demossa dataa eivätkä kirjaudu. Tunnus on `demo`, ja salasana annetaan muuttujassa `DEMO_PASSWORD`.

## 3. Työnkulku

1. **Valinnat:** asiakkaan alue, rytmi (1, 2 tai 4 kertaa kuukaudessa), käynnin kesto ja **aikajänne: 1, 3, 6 tai 12 kk**.
2. **Viikkokalenteri:** ma–pe ja kolme aikalohkoa (8–11, 11–14, 14–17). Jokaisessa ruudussa on väri ja luku:
   - **vihreä:** ainakin yksi tekijä voi ottaa paikan koko aikajänteen ajan. Luku kertoo, montako tekijää.
   - **keltainen:** paikka on vapaana vain osan aikajänteestä (loma, määräaikaisen työsuhteen päättyminen). Luku kertoo, montako tekijää, ja ruudussa näkyy kattavuus, esim. "10/12 vk".
   - **punainen:** ei varattavissa juuri nyt. Napautus näyttää syyn, esim. "kaikki varattu", "alueella ei tekijöitä" tai "määräaikaiset päättyvät".
3. **Ruudun napautus:** sopivat tekijät listataan perusteluineen, esim. "+3 km kotoa, tuntivajetta 6 h/vko, sopimus voimassa toistaiseksi".
4. **Varaus:** käyttäjä kirjaa asiakkaan perustiedot ja lyhyen kohdekortin (tavoitteet, erityispiirteet, älä tee) ja varaa paikan. Varaus lähetetään CRM-rajapintaan, ja kalenterin luvut päivittyvät.

## 4. Poikkeus

**Paikka on vapaa vain osan aikajänteestä** (keltainen ruutu):

- Ruutu näyttää kattavuuden viikko viikolta: mitkä viikot vakiotekijä hoitaa ja millä viikoilla tämä on poissa ja miksi (loma tai sopimuksen päättyminen).
- Puuttuville viikoille haku ehdottaa tuuraajaa samoilla ehdoilla, ja tuuraaja saa kohdekortin.
- Jos vakiotekijän määräaikainen sopimus päättyy kesken jakson, se näytetään selvästi. Käyttäjä voi valita silloin toisen tekijän tai sopia jatkosta tietoisesti.
- Punaisen ruudun napautus näyttää syyn ja lähimmän vihreän vaihtoehdon.

## 5. Demodata (kuvitteellinen)

Noin 20 siivoojaa suomalaisilla nimillä. Ominaisuudet vaihtelevat:

- **Työsuhde:**
  - toistaiseksi voimassa oleva, tai
  - määräaikainen (esim. päättyy 3 tai 6 kk päästä), tai
  - alkaa myöhemmin (uusi rekry).
- **Työaika:**
  - kokoaikainen tai osa-aikainen, tuntitoive h/vko
  - työpäivät (esim. "ei torstaisin")
  - vain aamupäivät
- **Poissaolot:** vuosilomat (kesä 3–4 vk, talviloma 1 vk) ja yksittäiset vapaat.
- **Kotialue ja kulkutapa:** auto tai julkiset. Alueita ovat Helsinki, Espoo ja Vantaa.
- **Taidot ja rajoitteet:** ikkunanpesu, eläinallergia.
- **Olemassa olevat toistuvat varaukset:** kalenterit ovat valmiiksi 60–95 % täynnä, jotta ruutujen määrät vaihtelevat.

Data on rakennettu niin, että aikajänteen vaihto muuttaa kuvaa näkyvästi. 1 kk:n näkymä on vihreämpi, ja 6–12 kk:n näkymässä keltaista ja punaista on enemmän lomien ja sopimusten päättymisen takia.

## 6. Arkkitehtuuri

Yhdessä Render-palvelussa on kaksi osaa:

- **`/crm`, demo-CRM:n rajapinta:** token-suojattu JSON-rajapinta. Se tarjoilee siivoojat, työsuhteet, poissaolot ja toistuvat varaukset ja ottaa vastaan uudet varaukset (POST, versiotarkistus).
- **`/` (komponentti):** käyttöliittymä ja hakulogiikka. Komponentti lukee ja kirjoittaa **vain CRM-rajapinnan kautta**. Tämä näyttää, miten se liitettäisiin oikeaan järjestelmään.

Tekniikka:
- Python, FastAPI, Jinja ja SQLite.
- Käyttöliittymä tehdään mobiili edellä, kevyellä JavaScriptillä ja ilman frontend-kehystä.
- Testit pytestillä.
- Matka-aika lasketaan linnuntien etäisyydestä ja kerroimesta.

## 7. Hakulogiikka

Hakulogiikka on puhtaita funktioita, jotka testataan yksikkötesteillä.

- **Kovat ehdot**, jotka tarkistetaan jokaiselta aikajänteen viikolta:
  - työsuhde voimassa
  - ei poissaoloa
  - työpäivä ja työaika sopivat
  - lohko on vapaa
  - tuntitoive ei ylity
  - taidot ja rajoitteet täyttyvät
- **Rytmi:** kahden viikon rytmissä tarkistetaan parittomat tai parilliset viikot. Kerran kuukaudessa tarkoittaa joka neljättä viikkoa.
- **Kattavuus** on niiden viikkojen osuus, jolloin ehdot täyttyvät.
- **Pisteytys:**
  - matka kotoa (kilometrikorvaus)
  - tuntivajeen täyttyminen
  - kattavuus
  - sopimuksen jatkuvuus (toistaiseksi voimassa oleva ennen määräaikaista)

## 8. Rajaukset (yhden päivän takia)

**Mukana:**
- kalenteri ja aikajänteet
- ruudun tekijälista
- varaus ja kohdekortti
- poikkeus: osittainen kattavuus ja tuuraaja
- punaisen ruudun syy
- demo-CRM:n rajapinta
- testit
- Render-julkaisu
- README

**Pois, mainitaan jatkokehityksenä:**
- tekoälyn tulkitsemat muistiinpanot
- varauslukko (versiotarkistus riittää)
- siivoojien oma näkymä ja kiinnostusmerkintä
- asiakkaan kuittaus
- oikea reitityspalvelu
- irtoasiakkaat

## 9. Kokeilupolku arvioijalle

1. Kirjaudu tunnuksella `demo` ja valitse alue Itä-Helsinki, rytmi 2 krt/kk ja aikajänne 3 kk.
2. Vaihda aikajänteeksi 12 kk ja katso, miten ruudut muuttuvat.
3. Napauta keltaista ruutua. Paras tekijä on lomalla kesällä, ja haku ehdottaa tuuraajaa.
4. Varaa paikka, ja ruudun luku pienenee. Näet varauksen myös CRM-rajapinnasta.
5. Napauta punaista ruutua ja lue syy.
