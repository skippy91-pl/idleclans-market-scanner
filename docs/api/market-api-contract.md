> **Status:** AKTUALNY  
> **Zakres:** Kontrakt danych API rynku obserwowany i konsumowany przez klientów repozytorium.  
> **Ostatnia merytoryczna zmiana:** 2026-12-12
> **Uwaga:** dokument jest autorytatywny wyłącznie w opisanym zakresie; bieżący status projektu znajduje się w [STATUS_PROJEKTU.md](../../STATUS_PROJEKTU.md).

# Kontrakt klienta API rynku Idle Clans

**Data:** 2026-10-25 (uzupełniono rzeczywistą próbką API)  
**Zakres:** odpowiedzi, które obecny `market_scanner.py` i `analyze_market_trends.py` konsumują.  
**Status:** kontrakt po stronie klienta; nie jest zastępstwem oficjalnego kontraktu serwera ani dowodem, że każdy opisany kształt jest gwarantowany przez API.

## Źródła i poziomy pewności

1. Kod repozytorium ustala faktyczne ścieżki żądań i pola odczytywane przez aplikację.
2. Dostarczony plik `swagger.json` opisuje OpenAPI 3.0.1, tytuł `IdleClansLeaderboardsService`, wersję `v1` oraz 43 operacje. Określa schematy dla `MarketSettingsInfo` i `ItemMetadata`, ale wiele operacji PlayerMarket ma odpowiedź `200` bez schematu.
3. Ręczny, tylko do odczytu test z Androida/Google Colab otrzymał HTTP 200 dla wszystkich sześciu endpointów dnia 2026-10-25. Próbka potwierdziła nazwy pól i kształty opisane poniżej. Zapisano jedynie skrócony raport kształtu, nie pełne payloady.
4. Dodatkowo 2026-11-21 ponownie sprawdzono przekazany egzemplarz OpenAPI: nadal deklaruje wersję 3.0.1, API `v1` i 43 operacje. `MarketSettingsInfo` oraz `ItemMetadata` mają jawne schematy, natomiast odpowiedzi 200 większości endpointów PlayerMarket nadal nie opisują schematu JSON. Ten przegląd specyfikacji nie jest nowym testem na żywo i nie potwierdza zmian zachowania API.
5. Wnioski o semantyce, której próbka nie dowodzi (np. dokładna metoda obliczenia średniej ceny), pozostają oznaczone jako niepotwierdzone. Testy na syntetycznych fixture'ach nadal nie dowodzą zgodności całego payloadu serwera.
6. Jednostkę `tradeVolume` jako ilość sztuk potwierdza live weryfikacja opisana w [DATA-PROVENANCE Dee IdleClans Market](https://github.com/letiendat1002/dee-idleclans-market/blob/6c0abc4607b79a34c6d1f87de5deeefefa6e39c1/docs/DATA-PROVENANCE.md). Nasz odczyt `summary?period=1d` z 2026-12-12 zwrócił 569 rekordów; dla każdego `tradeVolume` było równe sumie kubełków `volumes`. Oficjalny Swagger opisuje łączny wolumen okresu, ale nie deklaruje jednostki w schemacie.

## Wspólne zasady

- Base URL używany przez kod: `https://query.idleclans.com`.
- Wszystkie odnotowane wywołania aplikacji to `GET`. Moduły mają timeouty, a skaner wywołuje `raise_for_status()` dla krytycznych żądań.
- Nie ustawiono klucza API w nagłówkach przez kod tych modułów. Swagger definiuje schemat `ApiKey` (`X-Api-Key`), ale nie przypisuje go globalnie ani do konkretnych operacji. Nie zakładamy, że wszystkie endpointy wymagają klucza; zakres ochrony i limity należy potwierdzić u źródła.
- Liczby muszą być skończone. Składnia JSON i typ pola nie wystarczają do potwierdzenia świeżości danych.
- Testy kontraktowe nie wykonują żądań sieciowych. Używają tylko plików fixture i atrap odpowiedzi HTTP.

## Endpointy

| Endpoint | Użycie | Oczekiwanie po stronie klienta | Stan źródła |
|---|---|---|---|
| `GET /api/Configuration/market-settings` | Scanner i Analyzer pobierają stawkę podatku | Obiekt z numerycznym `sellTaxPercentage` w zakresie 0–100 | Swagger definiuje `MarketSettingsInfo`; pole nie jest oznaczone jako wymagane w schemacie, ale kod wymaga go do dalszej pracy |
| `GET /api/Items/metadata` | Nazwy i metadane przedmiotów | Niepusta lista obiektów z całkowitoliczbowym `id`; `name` może być null/nieobecne | Swagger definiuje `ItemMetadata` |
| `GET /api/PlayerMarket/items/prices/latest?includeAveragePrice=true` | Scanner | Lista obiektów; do obliczeń potrzebne są `itemId`, `lowestSellPrice` i `dailyAveragePrice` | Swagger opisuje najniższą/najwyższą cenę i opcjonalną średnią, ale odpowiedź `200` nie ma schematu; dokładne nazwy pól wymagają potwierdzenia |
| `GET /api/PlayerMarket/items/prices/summary?period=1d` | Scanner: wolumen; Analyzer: przebieg cen w okresie | Scanner akceptuje obiekt indeksowany ID przedmiotu (`tradeVolume`) lub listę (`itemId`, `tradeVolume`). Analyzer wymaga obiektu indeksowanego ID, a wewnątrz `tradeVolume` i listy numerycznej `prices` zawierającej co najmniej 2 wartości. `tradeVolume` to liczba sztuk przedmiotu będących przedmiotem obrotu w okresie; `1d` obejmuje ostatnie 24 godziny. | Swagger opisuje wolumen całkowity, czas ostatniej transakcji, najwyższą transakcję oraz równoległe tablice cen/wolumenów, ale nie definiuje schematu ani jednostki. Jednostkę potwierdza live weryfikacja społeczności; zrzut z 2026-12-12 potwierdził sumę kubełków dla 569 rekordów. |
| `GET /api/PlayerMarket/items/prices/history?period=7d` | Scanner: średnia ważona 7 dni | Preferowany kształt obiektu: klucz ID → lista wpisów `averagePrice` + `tradeVolume`; kod ma też ścieżkę kompatybilności dla listy z `itemId`. Co najmniej 3 poprawne punkty na przedmiot; cena i wolumen muszą być dodatnie | Swagger opisuje wynik pogrupowany po ID przedmiotu, ale odpowiedź `200` nie ma schematu; nazwy pól wynikają z oczekiwań kodu |
| `GET /api/PlayerMarket/items/prices/latest/comprehensive/{itemId}` | Analyzer: głębokość rynku | Obiekt z `itemId`, `lowestSellPricesWithVolume`, `highestBuyPricesWithVolume`, `averagePrice1Day`, `averagePrice7Days`, `averagePrice30Days`, `tradeVolume1Day` | **Potwierdzono rzeczywistą próbą** nazwy pól najwyższego poziomu. Zapisany raport nie zawiera pól wewnątrz tablic ofert, więc ich strukturę trzeba jeszcze pobrać przed poprawą parsera |

## Używane pola i reguły walidacji

### Market settings

- `sellTaxPercentage`: procent podatku płaconego przez sprzedającego, nie przez kupującego. Kod akceptuje 0–100; brak, wartość niefinitywna lub poza zakresem przerywa skan/analitykę.
- Pozostałe właściwości opisane przez Swagger to `maxOfferSlotsPremium` i `maxOfferSlotsFree`; bieżący ranking ich nie odczytuje.

### Item metadata

- `id`: identyfikator całkowity. Scanner odrzuca wpisy bez poprawnego całkowitoliczbowego ID.
- `name`: opcjonalna nazwa prezentacyjna; kod ma nazwę zastępczą, gdy jej nie ma.

### Latest prices

- `itemId`: całkowitoliczbowe ID przedmiotu.
- `lowestSellPrice`: cena używana jako szacowany koszt zakupu.
- `dailyAveragePrice`: cena używana jako średnia 24h do szacowania wartości sprzedaży przed podatkiem.
- Oba pola cenowe muszą być dodatnie i skończone. Przed zmianą nazewnictwa lub mapowania należy potwierdzić nazwy z rzeczywistą odpowiedzią API.

### Market summary: nazwy i jednostka wolumenu potwierdzone

Rzeczywista próbka z 2026-10-25 potwierdza, że `prices` to tablica liczb, `volumes` to równoległa tablica liczb, a rekord zawiera także `itemId`, `tradeVolume`, `lastTradeTimestamp` i `maxTradePrice`. Oficjalny opis endpointu mówi, że `tradeVolume` to łączny wolumen handlu w żądanym okresie, a `prices` i `volumes` są kubełkami ułożonymi od najstarszych; kubełki bez transakcji są pomijane. Live weryfikacja opisana przez Dee IdleClans Market potwierdza, że wolumen oznacza liczbę sztuk, nie ilość ofert ASK. Nasz odczyt z 2026-12-12 otrzymał 569 rekordów i w każdym `tradeVolume` równało się sumie `volumes`. Zapisany pojedynczy rekord służy jako fixture w `tests/fixtures/market_api/prices_summary_1d_live_sample.json`.

Rozmiar kubełka i dokładna metoda obliczenia średniej ceny nadal nie są zadeklarowane dla tego endpointu. Analyzer traktuje pierwszy i ostatni element `prices` jako najstarszą i najnowszą próbkę, a średnią liczy arytmetycznie ze wszystkich elementów; nie należy uważać jej za średnią ważoną wolumenem bez odrębnego potwierdzenia.

Scanner potrzebuje z tego endpointu `tradeVolume` oraz wykorzystuje je do sortowania kandydatów. HELM C-lite używa 15% potwierdzonej ilości sztuk z 24-godzinnego okresu jako jednego z limitów pojedynczego cyklu. To limit sizingu, nie przewidywanie płynności przyszłej ani czasu sprzedaży. Wspólny endpoint nie oznacza, że oba moduły mają identyczne wymagania dotyczące całego payloadu.

### Price history 7d

Rzeczywista próbka potwierdziła obiekt indeksowany ID, którego wartością jest tablica rekordów z `itemId`, `timestamp`, `lowesSellPrice`, `highestSellPrice`, `averagePrice` i `tradeVolume`. Uwaga: upstream używa dokładnie pisowni `lowesSellPrice` (jedno „t” w `lowest` brakuje). Nie należy normalizować tej nazwy w parserze bez uwzględnienia rzeczywistego klucza.

- Każdy wpis używany do średniej zawiera `averagePrice` i `tradeVolume`.
- Średnia jest ważona sumą wolumenów: `sum(averagePrice * tradeVolume) / sum(tradeVolume)`.
- Kod pomija wpisy niepoprawne i przedmiot bez minimum 3 poprawnych punktów. To reguła klienta, a nie limit potwierdzony przez API.
- Kod nie zapisuje historycznej średniej 7d ani historycznej stawki podatku w `price_history`; istniejąca baza nie wystarcza sama w sobie do wiernego replayu historycznego rankingu.

### Comprehensive depth

Próbka rzeczywista z 2026-10-25 potwierdziła pola najwyższego poziomu: `itemId`, `lowestSellPricesWithVolume`, `highestBuyPricesWithVolume`, `averagePrice1Day`, `averagePrice7Days`, `averagePrice30Days`, `tradeVolume1Day`. Dalsza próbka potwierdziła, że każda pozycja w obu tablicach ma postać `{ "key": cena, "value": ilość }`. `key` traktujemy jako cenę, a `value` jako ilość oferty. Poprzednia implementacja odczytywała nieistniejące pola `lowestPrices` i `highestPrices`, przez co głębokość rynku kończyła się zerami. Parser został dostosowany do nazewnictwa i struktury rzeczywistej odpowiedzi.

- Parser bierze pierwszą poprawną ofertę sprzedaży i kupna do wyznaczenia cen Top 1. Szacunek wykupu sumuje maksymalnie pierwszych 5 poprawnych poziomów sprzedaży. Pozycje bez dodatniej, skończonej ceny lub ilości są pomijane.
- Jeśli żądanie lub parsowanie się nie powiedzie, obecna funkcja zwraca zera dla pól głębokości. To bieżące zachowanie aplikacji, a nie stwierdzenie, że serwer zwrócił cenę 0.

## Suplement OpenAPI po stronie klienta

Plik [`market-api-client-contract.openapi.json`](../market-api-client-contract.openapi.json) jest formalnym, uzupełniającym kontraktem **konsumenta**. Dodaje `servers`, `operationId` i jawne schematy danych, których aktualny kod oczekuje. Nie zastępuje oficjalnego `swagger.json`. Dla czterech odpowiedzi PlayerMarket, których schematy nie występują w dostarczonej specyfikacji, wpis `x-upstream-schema-present: false` jawnie sygnalizuje, że pola nadal wymagają weryfikacji z rzeczywistą odpowiedzią.

Testy sprawdzają obecność serwera, identyfikatorów operacji, schematów odpowiedzi i oznaczeń niepewności, a także minimalne pola w syntetycznych fixture'ach.

## Zamrożone fixture'y

Wszystkie pliki z `tests/fixtures/market_api/` są **syntetycznymi minimalnymi przykładami zgodnymi z oczekiwaniami obecnego klienta**. Nie zawierają sekretów ani danych z produkcyjnej bazy.

- `market_settings.json`
- `items_metadata.json`
- `prices_latest.json`
- `prices_summary_1d.json`
- `prices_history_7d.json`
- `prices_comprehensive_42.json`

Testy korzystają z nich bez sieci. Gdy zostanie pozyskana dopuszczona, rzeczywista próbka odpowiedzi serwera, należy dodać osobny fixture z metadanymi źródła, datą pozyskania i usuniętymi ewentualnymi danymi wrażliwymi. Nie wolno po cichu zastępować syntetycznych przykładów odpowiedziami, których pochodzenie nie jest znane.

## Jak pobrać rzeczywistą próbkę odpowiedzi

Repozytorium zawiera ręczny, tylko do odczytu skrypt diagnostyczny: [`tools/probe_market_api_contract.py`](../../tools/probe_market_api_contract.py). Z poziomu katalogu głównego klona, na komputerze deweloperskim z dostępem do internetu, uruchom:

```bash
python -m pip install -r requirements.txt
python tools/probe_market_api_contract.py
```

Skrypt wykonuje tylko żądania GET do `market-settings`, `Items/metadata`, `prices/latest`, `prices/summary?period=1d`, `prices/history?period=7d` i `prices/latest/comprehensive/{itemId}`. ID dla ostatniego endpointu wybiera z odpowiedzi latest; można je też przekazać jawnie przez `--item-id 42`. Wypisuje status HTTP, Content-Type, nazwy pól, typy, długości tablic i ograniczone próbki wartości, zamiast zrzucać wielkie payloady.

Skrypt nie zapisuje plików, nie otwiera bazy SQLite, nie ładuje stanu projektu i nie wysyła webhooków. Nie wymaga klucza ani sekretów. Uruchom go lokalnie, nie przez ręczne uruchamianie produkcyjnego skanera na VPS. Zapisz lub wklej wynik JSON diagnostyki, aby porównać rzeczywisty kształt odpowiedzi z poniższymi założeniami. Jeśli DNS/sieć jest zablokowana, raport pokaże błąd połączenia; nie oznacza to błędu schematu API.

## Kwestie nierozstrzygnięte

1. Potwierdzić dokładną granularność kubełków `summary` i metodę agregacji cen. Jednostkę `volumes` i `tradeVolume` ustalono jako ilość sztuk; bieżący Swagger nie opisuje jednak schematu odpowiedzi.
2. Ustalić, które operacje wymagają `X-Api-Key`, jakie są limity żądań i czy istnieje nagłówek/field informujący o limitach.
3. Ustalić, czy odpowiedzi mają metadane czasu generowania, aby klient mógł odrzucać dane nieaktualne.
4. Po potwierdzeniu odpowiedzi upstream rozszerzyć źródłowy OpenAPI lub utrzymywać uzgodnione rozszerzenie kontraktu, z jawnym źródłem i datą weryfikacji.

## Zamrożona migawka z głębokością rynku

Do kolejnego etapu rankingu używaj nowego, tylko do odczytu narzędzia
[`tools/capture_market_depth_snapshot.py`](../../tools/capture_market_depth_snapshot.py).
Uruchom je z katalogu głównego repozytorium:

```bash
python -m pip install -r requirements.txt
python tools/capture_market_depth_snapshot.py
```

Narzędzie pobiera aktualne ustawienia rynku, katalog przedmiotów, aktualne ceny,
wolumeny 1d i historię cen 7d. Uruchamia na nich obecną funkcję obliczającą okazje,
sortuje kandydatów dokładnie tak jak obecny scanner, a potem wykonuje osobne żądanie
GET do `prices/latest/comprehensive/{itemId}` dla maksymalnie 20 najwyżej
sklasyfikowanych kandydatów. Limit można zmienić przez `--max-depth-requests N`;
wartość `0` oznacza wszystkich kandydatów. Domyślnie dodatkowo, niezależnie od świeżego rankingu, pobiera też
ID `946,367,446,54,226` z poprzedniej top piątki. Pozwala to zachować ich próbki
nawet wtedy, gdy w nowej migawce wypadną z listy kwalifikujących się okazji.
Te ID można zmienić opcją `--include-item-ids`; pusty argument wyłącza dodatkowe
ID. Nie zwiększaj limitu bez potrzeby: każdy kandydat to osobne żądanie API.

Narzędzie tworzy ZIP zawierający:

- `market_snapshot.json` — znormalizowane ceny, średnie 7d, wolumen, podatek,
  zastosowane progi rankingu oraz pełne poziomy ofert kupna i sprzedaży dla
  pobranych kandydatów;
- `manifest.json` — status HTTP, bajty, SHA-256 i czas osobnego żądania dla
  każdej odpowiedzi;
- `responses/` — surowe odpowiedzi API, w tym pojedyncze odpowiedzi depth.

Poziomy ofert mają strukturę `{ "key": cena, "value": ilość }`; migawka zapisuje
je jako listy `price`/`quantity`, sortując oferty sprzedaży rosnąco, a kupna
malejąco. Każdy element `market_depth` ma własne czasy rozpoczęcia i zakończenia
żądania, ponieważ głębokość nie jest pobierana atomowo z cenami i może zmienić się
między odczytami. Nie traktuj tych obserwacji jako gwarancji realizacji transakcji.

Narzędzie wykonuje tylko GET i nie otwiera ani nie modyfikuje SQLite, stanu skanera,
Discorda ani Uptime Kuma; nie składa ofert. Dla timeoutów i błędów HTTP 429/500/502/503/504
wykonuje maksymalnie trzy próby z ograniczonym backoffem; jeżeli serwer podaje numeryczny
`Retry-After`, skrypt go respektuje z limitem 30 sekund. Manifest zapisuje wszystkie próby.
Jeśli wymagany endpoint nie odpowie poprawnie albo walidacja payloadu się nie powiedzie,
narzędzie tworzy częściowe archiwum z manifestem i `capture_errors.json` zamiast zostawić
użytkownika z samym tracebackiem. Taki ZIP nie jest poprawną migawką do rankingu, ale zachowuje
dowody diagnostyczne. Nie commituj wygenerowanego ZIP-a do repozytorium.

## Eksperymentalne porównanie rankingu uwzględniającego księgę ofert

Gdy wejściowy zrzut zawiera pola `market_depth`, `tools/replay_market_ranking.py`
dodaje sekcję `depth_aware_candidate`, model realizacji ilościowej, ścisły ekran
natychmiastowej realizacji oraz porównanie ze starym rankingiem. Produkcyjny baseline
pozostaje niezmieniony.

Wersja `experimental_v2_quantity_aware_book_crossing_plus_conservative_future_reference`
łączy dwa rozdzielone widoki:

- **Szacunek przyszłego wyjścia:** cena wejścia z najlepszej oferty sprzedaży (ask),
  a punkt odniesienia wyjścia to `min(dailyAveragePrice, averagePrice7d)` po podatku.
  To hipoteza ceny w przyszłości, nie potwierdzenie realizowalności.
- **Natychmiastowa realizacja:** symulator kupuje wskazaną ilość przez poziomy ask od
  najtańszego i sprzedaje tę samą ilość przez poziomy bid od najwyższego. Wylicza
  koszt wejścia, przychód wyjścia, podatek, zysk i marżę po podatku tylko wtedy, gdy
  oba zamówienia można w całości wypełnić z zapisanych poziomów. Domyślne ilości to
  `1,5,10`; zmienia je opcja `--quantities 1,5,10`. Jeżeli poziomy z migawki nie
  wystarczają, wynik PnL i marża są `null`, a raport pokazuje ilość wypełnioną i brakującą.
  Model nie dopisuje brakującej ilości po hipotetycznej cenie. Ekran kwalifikacji
  natychmiastowej realizacji ocenia pierwszą ilość z parametru `--quantities` (domyślnie 1)
  względem minimalnej marży 8%.

Poziomy muszą mieć dodatnie, skończone ceny i ilości. Wartości top-of-book są porównywane
z najlepszym poziomem w listach; rozbieżność unieważnia wpis. ID przedmiotu w odpowiedzi
depth, jeśli podano, musi zgadzać się z ID w migawce.

Walidacja czasowa wymaga kompletnego zestawu timestampów pięciu podstawowych endpointów,
czasu rozpoczęcia i zakończenia każdego odczytu głębokości oraz stref czasowych UTC. Domyślnie
całe okno migawki nie może przekraczać 30 sekund; próg zmienia opcja
`--max-snapshot-skew-seconds 30`. Dla braku timestampu, błędnej kolejności lub przekroczenia
okna kandydaci są odrzucani ze względu na niespójność czasową. Raport podaje też wiek całej
migawki względem chwili uruchomienia. Dla powtarzalnych replayów archiwalnych bezwzględny limit
wieku domyślnie jest wyłączony; dla rankingu do użycia „na teraz” można go wymusić przez
`--max-data-age-seconds 120` (wartość przykładowa, w sekundach). Gdy limit zostanie przekroczony,
głębokość kandydatów nie przejdzie walidacji. Dzięki temu stary plik może służyć do analizy
historycznej, ale nie może zostać omyłkowo uznany za świeży sygnał bieżący.

`execution_screen` jest ścisłym testem natychmiastowego przecięcia spreadu. Jeśli bid jest
niższy od ask, taki handel zwykle kończy się stratą po podatku. Brak pozycji w tym ekranie
nie oznacza, że nie da się kupić i wystawić przedmiotu później; oznacza jedynie, że aktualna
księga nie uzasadnia natychmiastowego zyskownego round-trip.

Wszystkie wyniki są ograniczone do przedmiotów, dla których zapisano głębokość rynku.
Endpointy są pobierane kolejno, nie jako atomowa migawka, a średnie historyczne nie dowodzą,
że sprzedaż po cenie docelowej nastąpi w ciągu 12 godzin. Przed decyzją o wdrożeniu algorytmu
należy porównać go na wielu zamrożonych migawkach i zrealizowanych wynikach, a parametry
zatwierdzić osobno.
\n
