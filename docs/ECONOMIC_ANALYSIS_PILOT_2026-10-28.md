# Raport ekonomiczny i walidacja pilotażu market-depth — 2026-10-28

**Status:** analiza offline i narzędzia eksperymentalne; nie zatwierdzono zmiany produkcyjnej.  
**Repozytorium bazowe:** `main` na `cc967215a780707e3cefd2ea0aa932e675cdb8f2`.  
**Zakres:** odtworzenie oficjalnego analizatora, metryki ekonomiczne dla ilości 1/5/10/50, testy syntetyczne, powtarzalny replay w CI. Bez zmian na VPS, produkcyjnej SQLite, plikach stanu, cronie, kanałach alertów i rankingu produkcyjnym.

## Decyzje wykonawcze

| Etap | Status | Wynik |
|---|---|---|
| A. Audyt 24-godzinnego pilotażu | Zakończony z luką | 24 poprawne migawki zamiast planowanych 25; ostatni przebieg pominął capture i upload po upływie grace period. |
| B. Raport ekonomiczny offline | Zaimplementowany w tej gałęzi | Metryki wejścia/wyjścia, Capital Velocity, PnL najlepszego i najgorszego zaobserwowanego pełnego wyjścia, scenariusze spadku ceny, wpływ wielkości, ryzyko ceny, warianty rankingu. |
| C. Walidacja czasowa poza próbą | **Nie wykonano, brakuje danych** | 24 migawki obejmują ok. 23,14 h i nie stanowią niezależnego holdoutu. Wymagany osobny zbiór 7–14 dni z ustaloną przed analizą granicą czasową oraz co najmniej 12 h embargo między kalibracją a oceną wyjść. |
| D. Produkcja | **Bez zmian** | Ranking produkcyjny i próg marży 8% pozostają nietknięte; brak deployu i handlu automatycznego. |

## Audyt zbioru

Zarejestrowany pilot miał 25 zaplanowanych uruchomień, ale tylko 24 artefakty z migawkami. Uruchomienie #25 zakończyło się sukcesem jako zadanie harmonogramu, lecz krok walidacji okna czasowego pominął capture i upload. Grace period kończył się `2026-10-28T21:37:00Z`, a run #25 uruchomił się o `2026-10-28T21:47:24Z`. Nie traktujemy pominiętego capture jako próbki.

- Migawki: `2026-10-27T21:41:43.452384Z` – `2026-10-28T20:50:13.630587Z` (23,1417 h).
- 24/24 migawki przeszły kontrolę spójności czasowej; maksymalny rozrzut timestampów wyniósł 8,273 s wobec limitu 30 s.
- 24/24 archiwa ZIP przeszły kontrolę CRC. 522 pliki w manifestach zweryfikowano przez SHA-256 i rozmiar; zero rozbieżności.
- Pięć wspólnych endpointów zwróciło HTTP 200 w każdej z 24 migawek.
- Księgi: 397 pełnych odpowiedzi i 5 częściowych. Wszystkie pięć częściowych dotyczyło przedmiotu `961`: HTTP 200, ale `buy_levels` było puste, więc nie było księgi ofert kupna do symulacji wyjścia.
- Capture korzystał z GET-only. Nie złożono ofert, nie wysłano powiadomień i nie użyto produkcyjnej bazy.

Szczegółowy audyt danych źródłowych był zapisany w zewnętrznym raporcie audytu pilotażu. Surowe migawki i ZIP-y nie są commitowane do repozytorium.

## Odtwarzanie i kontrola zgodności

Nowe narzędzie `tools/analyze_economic_market_depth.py` najpierw wywołuje **istniejący** `tools/analyze_market_depth_pilot.py` na przechwyconych artefaktach i zapisuje jego własne raporty bazowe. Następnie oblicza metryki ekonomiczne na tej samej liście kandydatów eksperymentalnych. Ranking produkcyjny służy wyłącznie jako punkt porównania; nie jest modyfikowany.

Przykładowe uruchomienie na lokalnie pobranych ZIP-ach:

```bash
python tools/analyze_market_depth_pilot.py \
  --input /path/to/pilot-artifacts \
  --output-dir /tmp/official-pilot \
  --quantities 1,5,10

python tools/analyze_economic_market_depth.py \
  --input /path/to/pilot-artifacts \
  --output-dir /tmp/economic-pilot \
  --expected-reproduction docs/ECONOMIC_PILOT_REPRODUCTION_REFERENCE_2026-10-28.json \
  --quantities 1,5,10,50 \
  --horizons 1,6,12 \
  --exit-shocks 1,3,5
```

W raporcie wynikowym porównanie agregatów z poprzednią reprodukcją ma wykrywać nieoczekiwane rozbieżności w liczbie migawek, wierszy symulacji i porównaniach rankingu. Plik referencyjny zawiera jedynie liczby zbiorcze, a nie surowe dane. Replay pozostaje deterministyczny i offline: analizatory nie robią requestów do API rynku, nie otwierają bazy i nie wywołują webhooków.

Na gałęzi `feat/offline-economic-report-2026-10-28` CI pobiera archiwa zakończonego pilotażu przez GitHub Actions API w trybie read-only. Raporty wyjściowe są odkładane jako artefakt CI z retencją 14 dni; surowe archiwa nie trafiają do repozytorium. Job jest ograniczony do PR z prefiksem tej gałęzi i nie uruchamia kroków deploymentowych.

## Definicje metryk

- **Kapitał wejścia:** koszt pełnego hipotetycznego zakupu ilości docelowej na zaobserwowanych poziomach ask. Gdy głębokość nie wystarcza do pełnego wypełnienia, koszt nie jest imputowany.
- **Pełne wyjście:** cała ilość docelowa mieści się w później zaobserwowanych poziomach bid w danym horyzoncie. To nie jest dowód, że zlecenie rzeczywiście zostałoby wypełnione w kolejce.
- **Capital Velocity:** najlepszy zaobserwowany zysk po podatku podzielony przez kapitał wejścia i czas do tej obserwacji. Wartość opisowa ex post, bez annualizacji; nie jest prognozą ani miarą prawdopodobieństwa realizacji.
- **PnL najlepszego/najgorszego wyjścia:** najmocniejszy i najsłabszy wynik netto spośród obserwacji, w których pełna ilość mieściła się w książce. Raport podaje też liczbę obserwacji i rozróżnia niedojrzałe/cenzurowane okna.
- **Market impact / rozmiar:** średnia cena fillu w stosunku do najlepszego ask/bid i liczba pełnych filli dla ilości 1/5/10/50. Niepełna głębokość blokuje wniosek o pełnym wykonaniu; poziomy nie są ekstrapolowane.
- **Szok wyjścia:** sztuczne obniżenie cen bid o 1%, 3% lub 5%, z zachowaniem widocznych ilości, oraz ponowna symulacja sprzedaży. To scenariusz wrażliwości, nie model reakcji rynku.
- **Zmienność i drawdown:** odchylenie standardowe zmian procentowych między zaobserwowanymi cenami najlepszej oferty kupna bez annualizacji oraz szczytowe obsunięcie w sekwencji próbek. Timestampy są nierówne, zatem tych zwrotów nie należy traktować jak równomiernego szeregu czasowego.
- **Premia za ryzyko:** eksperymentalna heurystyka `mediana najlepszego zaobserwowanego marginesu netto − maksymalne zaobserwowane obsunięcie`, w punktach procentowych. Nie jest kalibrowana ani zwalidowana.
- **Undercutting o jeden tick:** celowo nieobliczany. Zebrane `market_settings.json` nie potwierdza minimalnego kroku ceny; nie zgadujemy tick size.

## Wyniki dotychczasowej reprodukcji źródłowej

Poniższe liczby to **poprzednia lokalna reprodukcja source-aligned**, a nie wynik samego oficjalnego skryptu. Job CI ponownie uruchamia oficjalny analizator i sprawdza te agregaty; w razie różnic trzeba je wyjaśnić, a nie nadpisywać referencję automatycznie.

| Wskaźnik | Reprodukcja lokalna |
|---|---:|
| Snapshoty porównane | 24 |
| Wiersze symulacji wejścia dla ilości 1/5/10 | 210 (70 na ilość) |
| Wiersze porównania rankingu | 402 |
| Przedmiot-snapshot z oboma rankingami | 149 |
| Promocje / degradacje / bez zmiany | 102 / 28 / 19 |
| Wykluczone z listy eksperymentalnej | 139 |
| Zaobserwowane zyskowne pełne wyjścia w 12 h (q=1/5/10) | 0 z 47 dojrzałych wejść z późniejszą księgą; na każdą ilość |
| Dojrzałe wejścia bez późniejszej księgi (q=1/5/10) | 20 na ilość; wynik `unknown`, nie strata |
| Cenzurowane okna 12 h (q=1/5/10) | 3 na ilość |

Brak zaobserwowanych zyskownych pełnych wyjść jest negatywnym sygnałem dla badanej hipotezy na tej próbce, ale nie dowodzi braku każdej możliwej transakcji: próbkowanie było godzinowe, występowały luki, a migawki nie odtwarzają kolejki ani handlu pomiędzy capture.

## Co blokuje dalszą walidację

1. Zebrać osobny, jakościowo kontrolowany okres 7–14 dni; nie używać bieżącego krótkiego pilotażu jednocześnie do dostrojenia i ogłoszenia sukcesu.
2. Przed analizą ustalić podział czasowy kalibracja/holdout oraz co najmniej 12 h embargo, by wynik z horyzontu wyjścia nie przeciekał między podzbiorami.
3. Porównać ranking bazowy, Capital Velocity i premię za ryzyko na tych samych snapshotach, a następnie tylko raz ocenić zamrożone warianty w późniejszym okresie.
4. Raportować liczbę kandydatów, pełnych wejść/wyjść, brakujących ksiąg, cenzurowanych okien i powtarzających się kohort. Nie traktować wielokrotnych migawek tego samego przedmiotu jak niezależnych transakcji.
5. Nie zmieniać progu 8% ani rankingu produkcyjnego na podstawie tej próbki. Etap D pozostaje zablokowany do walidacji i osobnej jawnej zgody właściciela.

## Granice bezpieczeństwa

- Bez zmian VPS, produkcyjnej bazy SQLite, plików stanu, cron, Discord/Uptime Kuma i sekretów.
- Bez automatycznego handlu, bez zmiany rankingu produkcyjnego ani progu 8%.
- Bez surowych artefaktów rynku, zrzutów DB lub runtime data w Git.
- Brak merge i deploy w ramach tego zadania.
