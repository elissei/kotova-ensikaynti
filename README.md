# Ensikäynnin kalenteri (Kotova-demo)

> **Ongelma:** ensikäynnin tekijä joutuu soittamaan toimistoon, jotta toistuva aika ja vakiotekijä saadaan sovittua.
> **Ratkaisu:** puhelimella käytettävä komponentti näyttää CRM:n/ERP:n rajapinnasta vapaat toistuvat paikat koko sopimusjaksolle ja varaa paikan saman tien.
> **Poikkeus:** jos paikka on vapaa vain osan jaksosta (loma, määräaikainen sopimus), haku näyttää viikot ja ehdottaa tuuraajaa.
> **Kokeile näin:** kirjaudu (`demo`), vaihda sopimusjaksoksi 12 kk, napauta keltaista ruutua ke 8–11 ja varaa.
> **Demo:** https://ensikaynti-demo.onrender.com (ilmaistaso: ensimmäinen avaus voi kestää noin minuutin) · **Koodi:** https://github.com/elissei/kotova-ensikaynti

**Tiivistelmä.** Selaimessa toimiva minidemo siivousyrityksen vuorosuunnitteluun. Kun kokenut siivooja tekee uudelle asiakkaalle ensikäynnin, hän sopii saman tien toistuvan ajan ja vakiotekijän puhelimellaan, eikä toimistoon tarvitse soittaa. Hän valitsee alueen, palvelun, rytmin (joka viikko, joka 2. tai joka 4. viikko), käynnin keston ja sopimusjakson (1–12 kk). Viikkokalenteri näyttää tasatuntiset aloitusajat vihreinä, keltaisina tai punaisina sen mukaan, ehtiikö soveltuva tekijä kaikille jakson käynneille. Varaus tehdään sopimusjaksolle, ja varaus ja peruminen kulkevat demo-CRM:n rajapinnan kautta versiotarkistuksella ja idempotenssiavaimella. Jos vakiotekijä ei pääse kaikille käynneille, haku ehdottaa tuuraajaa, ja avoimiksi jäävät käynnit kirjataan toimistolle.

Kaikki data on kuvitteellista. Demo ei ole yhteydessä oikeisiin järjestelmiin.

## Ongelma

Uusi asiakas tulee usein kokeilusiivouksen tai kampanjan kautta, ja ensimmäiselle käynnille menee kokenut siivooja. Asiakkaan kotona sovitaan jatkosta: kuinka usein, minä päivänä ja kuka siivoaa jatkossa. Oletuksemme mukaan siivooja joutuu nyt soittamaan toimistoon, jotta joku tarkistaa vapaat ajat ERP:stä. Asiakas odottaa, ja kauppa voi jäädä auki.

Demossa ensikäynnin tekijä valitsee alueen, palvelun, rytmin, käynnin keston ja sopimusjakson. Viikkokalenteri näyttää heti, mitkä toistuvat ajat ovat vapaina koko jaksolle, mitkä osittain ja mitkä eivät ollenkaan, ja miksi.

## Ominaisuudet

- **Viikkokalenteri ma–pe, aloitusajat tunnin välein.** Rivit ovat tasatuntisia aloituksia 8.00:sta alkaen niin pitkälle kuin valittu kesto ehtii ennen klo 17:ää (3 h: 8.00–14.00, 2 h: 8.00–15.00). Käynti sopii tekijälle, jos hän on vapaana koko keston ajan.
- **Palvelu.** Valikossa ovat Kotovan sivuston palvelut. Toistuvina voi varata säännöllisen kotisiivouksen, sosiaalipalvelusiivouksen ja toimistosiivouksen. Kertasiivous, muuttosiivous ja ikkunanpesu näkyvät harmaina (ks. Oletukset ja rajaukset). Palvelu tallentuu varaukseen ja näkyy Tehdyt varaukset -sivulla ja varauksen tiedoissa.
- **Soveltuvat tekijät.** Toimistosiivouksessa kalenteri, tekijäehdotukset ja tuuraajat huomioivat vain tekijät, joiden sopimukseen kuuluvat liike- ja toimitilat. Kotisiivouksessa vastaavasti vain ne, joiden sopimukseen kuuluvat kotitaloudet. Punainen ruutu kertoo, jos soveltuvia tekijöitä ei ole tai ne ovat varattuja.
- **Liiketilan kohdekortti.** Toimistosiivouksen varauksessa kysytään neliöt ja vapaa viesti tekijälle. Ne näkyvät kohdekortissa, joka jaetaan myös tuuraajille.
- **Varaus sopimusjaksolle.** Varaus tehdään valitulle sopimusjaksolle (1, 3, 6 tai 12 kk): sen viimeinen käynti on jakson viimeinen käyntipäivä, ja juuri tämä jakso tarkistetaan kalenterissa. Jatkosta sovitaan jakson lopussa (ei demossa).
- **Rytmi** on käyntien väli: joka viikko, joka 2. viikko (A- tai B-viikot) tai joka 4. viikko. Joka 4. viikko on demon versio "kerran kuussa", ja vuodessa tulee 13 käyntiä, ei 12.
- **Varaus ja tuuraajat.** Osittain vapaalle ajalle ehdotetaan tuuraajaa, ja poikkeukset tallentuvat CRM:ään.
- **Peruminen.** Tehdyt varaukset -sivulta voi perua varauksen vahvistusdialogin kautta.
- **Opastus.** Ensimmäisellä käyntikerralla avautuu vaiheittainen opastus (Seuraava, Edellinen, Ohita), joka korostaa kohdan, jota vaihe koskee. Ohitus muistetaan selaimeen, ja opastuksen saa uudelleen yläpalkin ?-painikkeesta.

## Oletukset ja rajaukset

- **Työympäristö on oletus.** Jokaisen demotekijän sopimukseen kuuluu kotitaloudet, liike- ja toimitilat tai molemmat (20 tekijästä 10, 4 ja 6). Tämä on demon oletus, ei Kotovan tieto siitä, miten sopimukset oikeasti jaetaan.
- **Kertaluonteiset palvelut näkyvät harmaina.** Demo varaa toistuvia käyntejä, joten yksinkertaisempi ratkaisu oli rajata kertasiivous, muuttosiivous ja ikkunanpesu pois kuin tehdä niille oma yhden käynnin kulku. CRM hylkää ne myös rajapinnassa (422). Ikkunanpesun voi edelleen liittää toistuvaan siivoukseen valinnalla "Ikkunanpesu mukana".
- **Toimistosiivous edustaa liike- ja toimitiloja.** Liiketilan neliöt ja viesti tekijälle kysytään vain siinä. Lemmikkivalinta piilotetaan.

## Kokeilupolku arvioijalle

1. Kirjaudu tunnuksella `demo`. Salasana annetaan erikseen. Opastus avautuu ensimmäisellä kerralla: käy se läpi tai paina Ohita. Oletusvalinnat ovat valmiiksi Itä-Helsinki, säännöllinen kotisiivous, joka 2. viikko, 3 h ja sopimusjakso 3 kk.
2. Vaihda sopimusjaksoksi **12 kk**. Vihreitä ruutuja on vähemmän ja keltaisia enemmän, koska kesälomat ja määräaikaisten sopimusten päättymiset osuvat jaksolle.
3. Napauta keltaista ruutua **ke 8–11**. Paras tekijä Sari Laaksonen kattaa 24/26 käyntiä. Hän on kesälomalla kahdella käyntiviikolla, ja haku ehdottaa niille tuuraajan. Viikkonauha näyttää jokaisen käyntiviikon. Sininen viikko tarkoittaa tuuraajaa.
4. Valitse Sari, täytä asiakkaan nimi ja kohdekortti ja varaa. Ruudun luku pienenee (3 → 2) ja ruutu välähtää. Linkki "Näytä varaus CRM:ssä" näyttää varauksen sellaisena kuin CRM-rajapinta sen palauttaa. Kohdekortti on jaettu myös tuuraajalle.
5. Napauta punaista ruutua **pe 14–17**. Näet syyn ("soveltuvat tekijät varattu"), tekijäkohtaiset syyt ja painikkeen lähimpään vihreään vaihtoehtoon.
6. Avaa yläpalkista **Tehdyt varaukset**, valitse äsken tehty varaus ja paina **Peru varaus**: vahvistusdialogi näyttää asiakkaan, tekijän, ajan ja rytmin, ja perumisen jälkeen ke 8–11 -ruudun luku palaa (2 → 3).

Lisäksi kannattaa kokeilla:

- **B-viikot** (aloitusviikko) ja rytmit joka viikko ja joka 4. viikko.
- **Ikkunanpesu** ja **lemmikki**. Ne karsivat tekijöitä taidon ja eläinallergian perusteella.
- Alue **Nuuksio**. Kaikki 35 ruutua ovat punaisia, ja syynä on "alueella ei tekijöitä", koska ainoa lähellä asuva kulkee julkisilla.
- Ruutu **ke 8–11** 12 kk:n näkymässä: Aleksi Mattila (22/26) on listalla viimeisenä, koska hän aloittaa vasta myöhemmin ja ensikäynnin hoitaisi tuuraaja.
- Palvelu **Toimistosiivous**: kalenteri näyttää vain tekijät, joiden sopimukseen kuuluvat liike- ja toimitilat, ja lemmikkivalinta piiloutuu. Varauslomake kysyy yrityksen nimen, neliöt ja viestin tekijälle.
- **Käynnin kesto**: 2 h:n käynnillä kalenterissa on rivit 8.00–15.00, 3 h:n käynnillä 8.00–14.00.
- Varauslomakkeessa ehdotetut tuuraajat voi jättää pois. Silloin lomake varoittaa, että käyntejä jää ilman tekijää, ja vaatii erillisen vahvistuksen. Käynnit tallentuvat CRM:ään avoimiksi tehtäviksi.
- Näkymät **3 kk** ja **6 kk** sekä A- ja B-viikot: osa keltaisista ruuduista johtuu hiihtolomasta.
- **Toimistosiivous ja 6 kk**: määräaikaisen Pekka Lindqvistin sopimus päättyy kesken jakson (esim. ruutu to 8–11). Hänen kortissaan näkyy varoitus, ja varaus vaatii vahvistuksen "sovin jatkosta tietoisesti". Data luodaan suhteessa tähän päivään, joten tarkat ruudut vaihtelevat viikoittain.

## Mitä ruudun väri tarkoittaa

| Väri | Ehto | Luku ruudussa |
|---|---|---|
| vihreä | ainakin yksi tekijä täyttää kovat ehdot **jokaisella** jakson käyntiviikolla | montako tekijää |
| keltainen | kukaan ei kata kaikkia, mutta joku kattaa vähintään 60 % käynneistä | montako tekijää + paras kattavuus, esim. "24/26 vk" |
| punainen | kukaan ei kata 60 %:a | syy, esim. "varattu", "sopimus päättyy", "ei tekijää" tai "ei sopivia" (palvelun työympäristö ei kuulu kenenkään alueen tekijän sopimukseen) |

60 %:n raja on asetus (`MIN_PARTIAL_COVERAGE`). Sen alle jäävää paikkaa ei kannata luvata vakiopaikkana. Esimerkiksi määräaikaisella, jonka sopimus päättyy jakson puolivälissä, ruutu on punainen ja syynä "määräaikaiset päättyvät".

## Arkkitehtuuri

Yhdessä palvelussa on kaksi osaa:

```
selain ──► / (komponentti: web.py) ──► adapter.py (httpx) ──► /crm/api/... (demo-CRM: crm_api.py) ──► SQLite
                     │
                     └─► search.py (hakulogiikka, puhtaat funktiot domain-olioilla)
```

- **`/crm/api` (demo-CRM).** Token-suojattu JSON-rajapinta (`Authorization: Bearer …`). Se esittää yrityksen omaa CRM:ää/ERP:tä.
  - `GET /crm/api/cleaners`: siivoojat, työsuhteet, työajat, taidot, sopimuksen työympäristöt (`work_environments`) ja kalenterin versio.
  - `GET /crm/api/absences?from=&to=`: poissaolot.
  - `GET /crm/api/bookings?from=&to=&status=&source=`: toistuvat varaukset, tuuraukset ja vakiotekijän aukkopäivät (`gap_dates`). Oletuksena vain voimassa olevat (kalenterin kuormitus). `status=kaikki` tuo myös perutut, ja `source=ensikaynti` rajaa tämän komponentin tekemiin.
  - `GET /crm/api/bookings/{id}`: varaus (palvelu, aloitus `start_min` ja kesto), asiakas, kohdekortti (myös liiketilan `area_m2` ja `message`), vakiotekijän puuttuvat käynnit syineen (`gaps`), avoimet tehtävät (`open_tasks`) ja vahvistukset (`acknowledged`).
  - `POST /crm/api/bookings`: uusi varaus. Aloitus annetaan minuutteina (`start_min`, 15 minuutin välein), sopimusjakson viimeinen käyntipäivä on pakollinen (`end_date`, enintään noin kaksi vuotta), ja palvelun (`service`) pitää olla toistuva. Kaikkien tekijöiden sopimukseen pitää kuulua palvelun työympäristö, ja toimistosiivouksessa neliöt ovat pakolliset. Varauksessa on kolme suojaa:
    - **Versiotarkistus.** Kutsussa kerrotaan `expected_versions`, eli minkä version kunkin tekijän kalenterista kutsuja näki. Versio kasvaa, kun tekijälle tehdään varaus tai kun hänen poissaolonsa tai työsuhteensa muuttuu (SQLite-triggerit, joten myös muut kanavat kuin tämä rajapinta kasvattavat versiota). Jos versio on muuttunut, vastaus on **409** (`kind: version`).
    - **Aikojen päällekkäisyys.** Vaikka versio täsmäisi, CRM tarkistaa koko sopimusjaksolta, ettei tekijällä ole jo käyntiä, joka menee ajallisesti päällekkäin uuden kanssa niinä päivinä, joina hän tekisi uuden käynnin (esim. 8–11 ja 10–12). Olemassa olevan varauksen aukkopäivinä vakiotekijä ei ole varattu. Peräkkäiset käynnit (8–11 ja 11–13) sallitaan. Ristiriidasta tulee **409** (`kind: overlap`).
    - **Idempotenssiavain.** Lomake luo avaimen kerran. Jos sama avain tulee uudelleen (esim. yhteys katkesi ja käyttäjä painaa uudelleen), CRM palauttaa jo tehdyn varauksen eikä tee tuplaa.

    Tarkistukset ja kirjoitus tehdään samassa `BEGIN IMMEDIATE` -transaktiossa. Jos vakiotekijältä puuttuu käyntejä, kutsun pitää kertoa ne syineen sekä vahvistukset: myöhemmin alkava työsuhde, kesken päättyvä määräaikainen sopimus ja ilman tekijää jäävät käynnit. Tuuraamattomat käynnit tallentuvat avoimiksi tehtäviksi.
  - `POST /crm/api/bookings/{id}/cancel`: varauksen peruminen. Kutsu on POST eikä DELETE, koska kyse on tilasiirtymästä: varaus jää CRM:ään (tila `peruttu`, aikaleima `cancelled_at` ja syy), jotta historia ja audit säilyvät, ja kutsussa kulkee runko (versio, idempotenssiavain, syy), jota DELETE-kutsuissa ei kaikkialla tueta.
    - **Versiotarkistus.** Kutsussa kerrotaan `expected_version`, eli varauksen oma versio, jonka kutsuja näki. Versio kasvaa, kun varaus, sen tuuraukset tai puuttuvat käynnit muuttuvat (triggerit). Tekijän kalenterin muut muutokset eivät estä perumista. Ristiriidasta tulee **409**.
    - **Idempotenssi.** Jo peruttu varaus palauttaa 200:n ja tiedon `replayed` (sama avain) tai `already_cancelled` (joku muu perui), eikä mitään muuteta toiseen kertaan.
    - Perutun varauksen viikot vapautuvat: se ei enää kuormita kalenteria eikä estä päällekkäisyystarkistuksessa, ja sen tuuraukset ja avoimet tehtävät poistuvat käytöstä (ne jäävät varaukselle historiaksi). Vakiotekijän ja tuuraajien versio kasvaa.
  - `GET /crm/api/open-tasks`: käynnit, joille ei ole tekijää (toimiston työjono).
  - `POST /crm/api/absences`: poissaolon kirjaus, joka kasvattaa tekijän versiota. Rajapintaa käytetään testeissä esittämään "joku muu muuttaa kalenteria".
- **`/` (komponentti).** Käyttöliittymä ja hakulogiikka. Komponentti lukee ja kirjoittaa **vain CRM-rajapinnan kautta** (`adapter.py`, httpx). Demossa kutsut kulkevat saman prosessin läpi `ASGITransport`illa. Oikeaan järjestelmään liitettäessä asetetaan `CRM_BASE_URL` ja `CRM_API_TOKEN`. Testi `test_architecture.py` varmistaa, ettei komponentti tuo CRM:n tietokantamoduuleja.
- Varaus kulkee näin: selain → `POST /api/varaa` (istunto + CSRF) → komponentti tarkistaa valinnan, tuuraajat ja vahvistukset tuoreella datalla → `POST /crm/api/bookings` niillä versioilla, jotka käyttäjä näki ruudussa.
- Peruminen kulkee näin: **Tehdyt varaukset** (`/varaukset`) tai varauksen linkki → varaussivu → **Peru varaus** ja vahvistusdialogi → `POST /api/varaus/{id}/peru` (istunto + CSRF, idempotenssiavain luodaan kerran sivua kohden) → `POST /crm/api/bookings/{id}/cancel` sillä varauksen versiolla, jonka käyttäjä näki sivulla. Onnistumisen tai 409:n jälkeen sivu ladataan uudelleen CRM:stä. 503:n jälkeen käyttäjä voi yrittää uudelleen samalla avaimella, eikä varausta peruta kahdesti. Kalenterin luvut haetaan uudelleen, kun käyttäjä palaa kalenteriin.
- **Virhetilanteet.**
  - Jos CRM ei vastaa (aikakatkaisu, yhteysvirhe), komponentti palauttaa selkeän 503-viestin.
  - Jos varauksen vastaus katoaa matkalla, adapteri yrittää kerran uudelleen samalla idempotenssiavaimella.
  - Virheellinen syöte palauttaa 400:n. CRM:n validointivirheet näytetään selkokielisinä.
  - Ristiriidan (409) jälkeen käyttöliittymä hakee sekä kalenterin että ruudun uudelleen ja kertoo, kenen kalenteri muuttui.

Tiedostot:

| Tiedosto | Sisältö |
|---|---|
| `app/search.py` | kovat ehdot, rytmi ja pariteetti, kattavuus, pisteytys, punaisen syy, tuuraajaehdotus |
| `app/domain.py` | komponentin tietomalli (Cleaner, Absence, Booking, Query) |
| `app/adapter.py` | CRM-asiakas ja JSON → domain-muunnos |
| `app/web.py` | kirjautuminen, sivut ja komponentin JSON-reitit |
| `app/crm_api.py`, `crm_db.py`, `crm_seed.py` | demo-CRM: rajapinta, tietokanta ja esimerkkidata |
| `app/config.py` | alueet, aloitusajat, palvelut ja työympäristöt, jänteet, kynnys ja pisteytyksen painot |
| `app/static/app.js`, `varaus.js`, `tour.js` | kevyt JavaScript ilman kehystä (kalenteri; perumisen vahvistusdialogi; opastus) |

## Liitos oikeaan järjestelmään

Komponentti saa työkalenterin tiedot aina ajantasaisina rajapinnan kautta. Sillä ei ole omaa kopiota siivoojista, poissaoloista eikä varauksista.

- Jokainen kalenterinäkymä (`/api/kalenteri`) ja ruudun napautus (`/api/ruutu`) hakee siivoojat, poissaolot ja varaukset rajapinnasta.
- Varauksen jälkeen sekä kalenteri että ruudun tiedot haetaan uudelleen.
- Kun joku muu muuttaa kalenteria rajapinnan kautta, esimerkiksi toimisto ERP:ssä, muutos näkyy seuraavassa haussa ilman uudelleenkäynnistystä. Tämän varmistaa testi `test_change_made_through_crm_api_is_seen_on_next_fetch`.
- Demossa adapteri (`app/adapter.py`) kutsuu samassa palvelussa olevaa demo-CRM:ää (`/crm/api`).
- Tuotannossa sama adapteri osoitetaan ERP:n rajapintaan ympäristömuuttujilla:
  - `CRM_BASE_URL` on rajapinnan osoite, esim. `https://erp.example.fi`. Kun muuttuja on tyhjä, käytetään sisäistä demo-CRM:ää.
  - `CRM_API_TOKEN` on integraatiotunnuksen avain.
- Muuta koodia ei tarvitse muuttaa, jos ERP tarjoaa samat kuusi kutsua, joita komponentti käyttää:
  - tekijät
  - poissaolot
  - varaukset
  - yksittäinen varaus (`GET /bookings/{id}`)
  - varauksen peruminen versiotarkistuksella ja idempotenssiavaimella
  - uusi varaus versiotarkistuksella ja idempotenssiavaimella Jos sen muoto on toinen, muutos rajautuu adapterin muunnosfunktioihin (`to_cleaner`, `to_absence`, `to_booking`).
- Oikeaa järjestelmää ei ole liitetty demoon.

## Valinnat ja perustelut

- **Toistuva paikka arvioidaan viikko viikolta koko jänteeltä.** Jokaiselle käyntiviikolle tarkistetaan työsuhde, poissaolot, työpäivä ja työaika, onko aika vapaa koko keston ajan, ylittyykö tuntitoive sekä työympäristö, taidot ja rajoitteet. Näin kesäloma 7 kuukauden päästä näkyy jo nyt.
- **Rytmi ja pariteetti.** Joka 2. viikko on A- tai B-viikot. Joka 4. viikko on neljän viikon kierto (13 käyntiä vuodessa). Kalenterikuukauden mukaan toistuvaa käyntiä ei mallinneta, joten käyttöliittymä ei puhu "kerrasta kuussa". Käyttäjä valitsee aloitusviikon, ja vaihtoehdon nimessä näkyvät ISO-viikkonumerot. Viikot lasketaan kalenterin ensimmäisestä maanantaista, joten vuodenvaihde (2026 on 53 viikon vuosi) ei sotke pariteettia.
- **Pisteytys** (`config.SCORE`):
  - matka kotoa: −1,5/km (kilometrikorvaus)
  - tuntivajeen täyttyminen: +2/h, enintään käynnin kesto
  - kattavuus: +40 × ajallisesti painotettu osuus
  - toistaiseksi voimassa oleva sopimus: +10
  - jakson ensimmäinen käynti puuttuu: −15

  Perustelut näytetään tekijäkortissa ("+3 km kotoa", "tuntivajetta 6 h/vko", "sopimus voimassa toistaiseksi").
- **Jakson alku painaa eniten.** Lupaus "aina sama tekijä" tarkoittaa, että asiakas tapaa vakiotekijän heti alussa. Siksi alussa puuttuva käynti painaa enemmän kuin myöhemmin puuttuva (`config.COVERAGE_TIME_WEIGHT`).
  - Käynnin paino on `1 + 2 × 0,5^(viikkoja alusta / 8)`. Ensimmäinen viikko painaa 3, viikko 8 noin 2 ja puolen vuoden päässä oleva käynti noin 1.
  - Jos tekijä ei pääse ensimmäiselle käynnille, hän saa lisärangaistuksen. Kortissa näkyy punaisena "ensikäynnin hoitaa tuuraaja".
  - Esimerkki: Itä-Helsinki, 12 kk, ke 8–11. Aleksi Mattila (22/26) aloittaa vasta myöhemmin, joten hänen ensimmäiset käyntinsä hoitaisi tuuraaja. Hän on listalla viimeisenä Sari Laaksosen (24/26) ja Laura Salmisen (25/26) jälkeen.
- **Värikoodi ei painota.** Ruudun väri ja 60 %:n raja lasketaan edelleen käyntien määrästä. Painotus vaikuttaa vain tekijöiden järjestykseen.
- **Tuuraaja.** Puuttuville viikoille haetaan tekijää samoilla kovilla ehdoilla. Haku suosii yhtä henkilöä, joka kattaa mahdollisimman monta puuttuvaa viikkoa, koska asiakkaalle on parempi, että sama tuuraaja käy joka kerta. Tuuraaja saa kohdekortin (CRM:n `site_card.shared_with`). Määräaikaisen sopimuksen päättymisen jälkeisiä viikkoja ei tuurata automaattisesti. Ne näytetään varoituksena, ja varaus vaatii vahvistuksen.
- **Punaisen ruudun syy** päätellään järjestyksessä: kukaan ei ylety alueelle → kenenkään sopimukseen ei kuulu palvelun työympäristö → taito tai allergia → työaika → yleisin viikkokohtainen este (varattu, sopimus, poissa). Jos palvelu rajaa tekijöitä työympäristön mukaan, syy kertoo, että soveltuvat tekijät ovat varattuja, ja tekijäkohtaiset syyt listataan vain soveltuville. Lisäksi näytetään lähin vihreä ruutu. Etäisyys lasketaan riveinä, ja päivän vaihto vastaa kahta riviä.
- **Matka** lasketaan linnuntiestä, kertoimesta 1,25 ja kulkutavasta. Enimmäismatka on 35 min.
- **Versiotarkistus ja päällekkäisyystarkistus lukon sijaan.** Varauslukko rajattiin pois. Versio paljastaa, että tekijän tiedot (varaukset, poissaolot, työsuhde) ovat muuttuneet haun jälkeen. Päällekkäisyystarkistus estää tuplavarauksen silloinkin, kun muutos on tullut kanavasta, joka ei kasvata versiota. Haku, CRM ja esimerkkidata käyttävät samaa aikavälien päällekkäisyyssääntöä (`config.overlaps`). Testi `test_two_simultaneous_posts_only_one_wins` varmistaa, että kahdesta samanaikaisesta varauksesta vain toinen menee läpi.
- **Osittain katetun paikan varaus tallentaa poikkeukset.** CRM:ään tallentuvat vakiotekijän puuttuvat käynnit syineen, tuuraajat, avoimiksi jäävät käynnit ja käyttäjän vahvistukset sekä vakiotekijän työsuhteen alku- ja päättymispäivä varaushetkellä. Varaus on voimassa sopimusjakson loppuun, vaikka vakiotekijän sopimus päättyisi aiemmin. Sen jälkeisistä käynneistä tulee avoimia tehtäviä.
- **Varaus päättyy sopimusjakson loppuun.** Ulkoinen arvio löysi virheen: varaus tallentui toistaiseksi voimassa olevaksi, mutta päällekkäisyys tarkistettiin vain valitulta jaksolta. Myöhemmin alkava toinen varaus samaan aikaan saattoi siksi mennä päällekkäin jakson jälkeen. Vaihtoehtoja oli kaksi: tarkistaa kahden toistuvan sarjan törmäys ilman ylärajaa tai kirjata varaukselle päättymispäivä. Demossa valittiin päättymispäivä (`end_date` = jakson viimeinen käynti), koska silloin kalenterin tarkistama jakso, CRM:n päällekkäisyystarkistus ja varauksen voimassaolo ovat sama asia. Esimerkkidatan vanhat asiakkaat ovat edelleen toistaiseksi voimassa, ja uusi varaus tarkistetaan niitä vastaan koko jaksoltaan.
- **Avoin käynti ei kuluta vakiotekijän aikaa.** Jos vakiotekijä ei pääse käynnille, se kirjataan aukoksi (tuuraaja tai avoin tehtävä). Hakulogiikka ja CRM:n päällekkäisyystarkistus eivät laske aukkopäivää vakiotekijän työksi, joten vapautunut aika voidaan tarjota muille.
- **Ei salasanaoletusta.** Jos `DEMO_PASSWORD` puuttuu, prosessi arpoo kertakäyttöisen salasanan ja kirjoittaa sen lokiin (paikallinen kehitys). `SECRET_KEY` ja `CRM_API_TOKEN` arvotaan samoin, jos niitä ei ole asetettu.

## Demodata

Siivoojia on 20, kaikilla suomalainen nimi. Asiakkaita on noin 300, ja kaikki tiedot ovat keksittyjä. Mukana on:

- toistaiseksi voimassa olevia sopimuksia, määräaikaisia (päättyvät 3 tai 6 kk päästä) ja yksi uusi rekry, joka aloittaa kahden kuukauden päästä
- kokoaikaisia (32 h/vko asiakastyötä) ja osa-aikaisia (15–25 h/vko), joilla on vapaapäiviä ("ei torstaisin") tai pelkkiä aamupäiviä
- kesälomia (3–4 vk), hiihtolomia (viikko 8 tai 9) ja yksittäisiä vapaita maanantaisin tai perjantaisin
- kotialueita Helsingissä, Espoossa ja Vantaalla, kulkutapana auto tai julkiset, taitona ikkunanpesu, rajoitteena eläinallergia
- sopimuksen työympäristöt: 10 tekijällä kotitaloudet, 4:llä liike- ja toimitilat ja 6:lla molemmat (oletus, ks. yllä)
- kalentereita, jotka ovat 60–95 % täynnä tuntitoiveesta toistuvia, toistaiseksi voimassa olevia varauksia (joka viikko, joka 2. tai joka 4. viikko), jotka alkavat tasatunnein ja kestävät 2–3 h. Uuden rekryn kalenteri täyttyy vasta aloituspäivästä alkaen.
- varauksia palveluittain: kotisiivous, sosiaalipalvelusiivous ja toimistosiivous. Yritysasiakkaiden nimet ovat keksittyjä (esim. "Mallitoimisto Oy").

Data luodaan suhteessa kalenterin ensimmäiseen viikkoon (seuraava maanantai), ja satunnaisuudella on kiinteä siemen. Kokeilupolun kaksi ruutua (ke 8–11 ja pe 14–17) on rakennettu käsin, jotta polku toimii päivästä riippumatta. Testi `test_kokeilupolku.py` ajaa polun kuudella eri päivällä (1.12.2026–30.1.2027).

**Milloin data luodaan uudelleen:**
- aina, kun tietokanta on tyhjä tai luotu vanhemmalla tietomallilla (`PRAGMA user_version`). Vanha kanta luodaan silloin alusta.
- jokaisella käynnistyksellä, jos `RESEED_ON_START=1` (Renderissä päällä, koska levy ei säily)
- viikon vaihtuessa vain, jos `RESEED_WEEKLY=1`. Oletuksena tämä on pois päältä, joten tehdyt varaukset eivät katoa kesken käytön. Pitkään käynnissä olevassa paikallisessa demossa kokeilupolun käsin rakennetut ruudut siirtyvät viikon vaihtuessa A- ja B-viikkojen välillä. Silloin data kannattaa luoda uudelleen käynnistämällä palvelu `RESEED_ON_START=1`:llä.

## Käynnistys paikallisesti

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
$env:DEMO_PASSWORD = "<oma salasana>"
.venv\Scripts\python -m uvicorn app.main:app --port 8766
```

Avaa http://localhost:8766. Jos `DEMO_PASSWORD` jätetään asettamatta, salasana tulostuu lokiin. Tietokanta on `ensikaynti.db` (polku muutettavissa muuttujalla `ENSIKAYNTI_DB`). Muuttuja `RESEED_ON_START=1` luo datan uudelleen jokaisella käynnistyksellä.

CRM-rajapintaa voi kokeilla suoraan, jos `CRM_API_TOKEN` on asetettu:

```powershell
curl.exe -H "Authorization: Bearer $env:CRM_API_TOKEN" http://localhost:8766/crm/api/bookings/1
```

## Testaus

```powershell
.venv\Scripts\python -m pytest
```

Kaikki testit menevät läpi. Testitiedostot:

- `test_search.py` (punaisen ruudun syykombinaatiot mukaan lukien): hakulogiikka käsin rakennetulla datalla. Mukana ovat rytmi ja pariteetti (A/B, kerran kuussa), kovat ehdot (matka, taito, allergia, työpäivä, aamut, työsuhteen alku ja loppu, poissaolo, tuntitoive), aloitusrivit keston mukaan ja aikavälien päällekkäisyys, tuuraajan vaikutus varattuihin aikoihin, värit ja kattavuus, punaisen syyt, lähin vihreä, pisteytys, ajallinen painotus (aukot alussa vs. lopussa, puuttuva ensikäynti) sekä tuuraajan valinta (yksi henkilö, ei sopimuksen jälkeisiä viikkoja).
- `test_crm_api.py`: token, datan rakenne, versiotarkistus (201 → 409 eikä mitään tallenneta), kohdekortin jakaminen tuuraajalle ja syötteen validointi.
- `test_web.py`: kirjautuminen (väärä salasana, CSRF), JSON-reittien suojaus, varaus päästä päähän (luku pienenee, varaus näkyy CRM:ssä), versioristiriita käyttöliittymän kautta, sopimattoman tekijän hylkäys, aloitus, joka ei sovi valitulle kestolle, määräaikaisen vahvistus sekä se, että CRM-rajapinnan kautta tehty muutos näkyy komponentin seuraavassa haussa.
- `test_crm_rules.py`: puuttuvien käyntien, tuuraajien, avointen tehtävien ja vahvistusten tallentuminen, myöhemmin alkavan määräaikaisen kaksi vahvistusta, aikojen päällekkäisyys (myös eri aloituksilla) ja 15 minuutin aloitukset, version kasvu poissaolon ja työsuhteen muutoksesta, idempotenssiavain, kaksi samanaikaista POST-kutsua ja rajapintakuvauksen piilotus.
- `test_errors.py`:
  - CRM:n aikakatkaisu ja yhteysvirhe (503)
  - kadonnut vastaus ja uusi yritys samalla avaimella (ei tuplaa)
  - käyttäjän uusi yritys 503:n jälkeen
  - 409 ja sitä seuraava uudelleenhaku
  - tuuraajavalidoinnin hylkäykset
  - avoimiksi jäävät käynnit ja niiden vahvistus
  - myöhemmin aloittavan tekijän vahvistus
  - virheellinen syöte (400) ja liian pitkä teksti
  - CRM:n validointivirheen käännös
  - `CRM_BASE_URL`-haara
  - kirjautumisyritysten rajoitus
- `test_cancel.py`: peruminen vapauttaa paikan (ruudun luku palaa) ja sama aika voidaan varata uudelleen, soft delete (historia säilyy, avoimet tehtävät poistuvat), idempotentti uusi yritys ja jo peruttu varaus, 409 ja uudelleenhaku, token, web-polku CSRF:llä, CRM:n katkos (503) sekä vanhan tietokannan uudelleenluonti.
- `test_services.py`: toimistosiivous käyttää vain tekijöitä, joiden sopimukseen kuuluvat liiketilat, punaisen ruudun syyt ("ei soveltuvia tekijöitä", "soveltuvat tekijät varattu"), esimerkkidatan työympäristöt, CRM:n hylkäykset (kertaluonteinen palvelu, neliöt puuttuvat, väärä työympäristö), harmaat kertapalvelut ja palvelun, neliöiden ja viestin tallennus ja näkyminen.
- `test_review_fixes.py`: ulkoisen arvion löydökset: jakson jälkeen alkava varaus ei mene päällekkäin, päättymispäivä on pakollinen, avoin käynti ei kuormita vakiotekijää haussa eikä CRM:ssä, CRM:n virheteksti escapetaan HTML:ssä ja rytmin ja sopimusjakson nimet käyttöliittymässä.
- `test_kokeilupolku.py`: kokeilupolun vaiheet 1–6 kuudella eri päivällä.
- `test_architecture.py`: komponentti ei tuo CRM:n sisäisiä moduuleja.

Lisäksi kokeilupolku, opastus ja toimistosiivouksen varaus on käyty läpi selaimessa 375 px:n mobiilileveydellä ja työpöytäleveydellä.

## Julkaisu (Render)

`render.yaml` on valmis ilmaistasolle. Se olettaa, että tämä kansio on repositorion juuri. Jos repossa on yläkansio, lisää palveluun `rootDir: kotova-ensikaynti`. Hallintapaneelissa asetetaan `DEMO_PASSWORD`. `SECRET_KEY` ja `CRM_API_TOKEN` generoidaan. Ilmaistason levy ei säily, joten data luodaan uudelleen jokaisella käynnistyksellä, ja demossa tehdyt varaukset katoavat palvelun nukahtaessa.

## Keskeneräistä ja tunnetut rajoitukset

- **Arkipyhiä ei huomioida.** Esimerkiksi joulun ja uudenvuoden viikot lasketaan tavallisina käyntiviikkoina.
- **Aloitukset vain tasatunnein.** Oikeasti asiakas voisi haluta myös esimerkiksi varttia vaille tai yli -aikoja. Demossa riittää kerran tunnissa. CRM-rajapinta hyväksyy jo 15 minuutin välein alkavat käynnit, mutta kalenteri ei tarjoa niitä.
- **Siirtymää käyntien välillä ei mallinneta.** Käynnit voivat olla peräkkäin (esim. 8–11 ja 11–13) ilman matka-aikaa, ja matka arvioidaan vain kotoa asiakkaalle.
- **Kertaluonteisia palveluita ei voi varata** (kertasiivous, muuttosiivous, ikkunanpesu). Ne näkyvät valikossa harmaina.
- **Työympäristö on yksi kenttä per tekijä.** Esimerkiksi liiketilojen kokoa, kulkuoikeuksia tai turvallisuusselvityksiä ei mallinneta.
- **Kesälomien päivämäärät ovat kiinteitä** (seuraava kesä). Kokeilupolku on mitoitettu talvelle 2026–27. Huhtikuusta alkaen 3 kk:n näkymään osuisi kesälomia, ja polun ensimmäinen ruutu ei olisi enää vihreä.
- **Tuuraajaa ei voi vaihtaa käsin.** Käyttäjä voi vain jättää ehdotetut tuuraajat pois.
- **Data katoaa** Renderin uudelleenkäynnistyksessä (ilmaistaso).
- **Windowsin konsolissa** salasanalokin ääkköset voivat näkyä väärin.
- **Kirjautumisrajoitin** (8 epäonnistunutta yritystä / 10 min / IP) on prosessin muistissa. IP-osoitteena käytetään välityspalvelimen viimeisenä lisäämää `X-Forwarded-For`-arvoa. Rajoitin luottaa siis siihen, että välityspalvelin lisää osoitteen otsakkeen loppuun. Se riittää yhden palvelimen demoon, mutta useamman palvelimen ympäristössä se pitäisi siirtää yhteiseen varastoon.
- **Istuntoevästeen Secure-lippu** on päällä Renderissä (`RENDER`-muuttuja) tai kun `HTTPS_ONLY=1`. Paikallisesti se on pois, jotta http://localhost toimii.
- **Käyttöliittymällä ei ole omia automaattitestejä.** Selainlogiikka (409:n jälkeinen uudelleenhaku, lomakeluonnos, idempotenssiavain, opastus) on tarkistettu käsin selaimessa. Palvelinpuolen vastaava logiikka on testattu.

## Jatkokehitys

Rajattu pois yhden päivän takia (SUUNNITELMA.md, kohta 8):

- tekoälyn tulkitsemat muistiinpanot (vapaa teksti → kohdekortti ja vaatimukset)
- varauslukko paikan pitämiseksi sillä aikaa, kun asiakas miettii (nyt versiotarkistus)
- siivoojien oma näkymä ja kiinnostusmerkintä uusiin paikkoihin
- asiakkaan kuittaus (vahvistusviesti ja hyväksyntä)
- oikea reitityspalvelu matka-aikoihin
- irtoasiakkaat (kertasiivoukset)

Lisäksi: arkipyhät, tuuraajan valinta käsin, tuntien kirjaaminen todellisen keston mukaan ja kytkentä oikeaan CRM:ään `CRM_BASE_URL`-muuttujalla.

## Tekoälyn käyttö ja koodin tarkistus

Tein demon tekoälyavusteisesti (Claude Code). Koodin kirjoitti pääosin tekoäly, mutta ongelman, rajaukset ja painotukset valitsin itse:

- **Ongelman valinta.** Kävin ensin läpi yrityksen julkiset tiedot: palvelut, säännöt, roolit, kasvun ja myyntimallin. Hylkäsin reittioptimoinnin, koska kahden kohteen päivässä siitä saa vähän hyötyä. Päädyin uuden toistuvan asiakkaan sijoittamiseen, koska lupaus samasta työntekijästä tekee siitä pitkäaikaisen päätöksen.
- **Käyttäjä.** Tulin siihen johtopäätökseen, että ensikäynnin tekevällä siivoojalla pitäisi olla mahdollisuus sopia jatkosta asiakkaan kanssa, nähdä kalenteri reaaliajassa ja tehdä varaus saman tien. Ensikäynti voi olla ilmainen arviokäynti, kertasiivous tai kampanjan ilmaissiivous. Siksi käyttöliittymä on tehty ensisijaisesti puhelimelle.
- **Vaatimukset.** Määrittelin aikajänteet 1–12 kk, vihreät, keltaiset ja punaiset paikat sekä demodatan määräaikaiset sopimukset, lomat ja osa-aikaisuudet. Lisäksi vaadin, että komponentti lukee kalenterin aina tuoreena rajapinnasta eikä pidä omaa kopiota.

Tekoälyn tuotoksesta löytyneet virheet:

- Ensimmäinen pisteytys nosti parhaaksi tekijän, joka ei ollut vielä aloittanut työtään, joten asiakas olisi tavannut ensin tuuraajan. Painotin jakson alkua.
- Erillinen itsenäinen koodiarvio löysi integraation virhepoluista vakavia puutteita: osittain katettu varaus tallentui ilman merkintää, aikakatkaisu saattoi johtaa tuplavaraukseen, ja versioristiriidan jälkeen käyttöliittymä jäi silmukkaan. Korjasin ne ja kirjoitutin niille testit.
- Julkaisussa kirjautuminen ei toiminut. Selvitin lokista, että Renderiin tallennettu salasana poikkesi kirjoittamastani.

Työ tarkistettiin näin:

- **Automaattitestit:** hakulogiikka, CRM:n säännöt, virhepolut ja kokeilupolku usealla päivämäärällä.
- **Selaintarkistus:** kokeilupolku käytiin läpi 375 px:n ja työpöytäleveydellä.
- **Oma kokeilu:** kävin julkaistun demon itse läpi selaimessa ja puhelimella.
- **Erillinen koodiarvio:** toinen istunto arvioi koodin itsenäisesti, ja sen löydökset korjattiin. Löydöksiä olivat osittain katetun varauksen tallennus, virhepolut ja tuplavaraukset, 409-käsittely, punaisen ruudun syyt ja mobiilikäytettävyys. Korjauksille kirjoitettiin testit.

## Tunnukset

- Käyttäjätunnus: `demo` (rooli: ensikäynnin tekijä)
- Salasana: ympäristömuuttujasta `DEMO_PASSWORD`, annetaan erikseen
