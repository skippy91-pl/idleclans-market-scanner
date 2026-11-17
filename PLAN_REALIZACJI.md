# Plan realizacji — mapa dalszego rozwoju

Ten dokument opisuje wyłącznie przyszłe zadania. Bieżący stan, wdrożenie, decyzje produkcyjne i metryki znajdują się w [STATUS_PROJEKTU.md](STATUS_PROJEKTU.md). Obowiązujący kontrakt agenta znajduje się w [AGENTS.md](AGENTS.md), a specyfikacje skryptów w [docs/SCRIPT_SPECIFICATIONS.md](docs/SCRIPT_SPECIFICATIONS.md).

## 1. Market Flipper — walidacja rzeczywistych realizacji

Najważniejszym zadaniem analitycznym jest wykorzystanie lokalnego dziennika `journal.py` do porównania potencjału Top 1 i `priority_passive` z ręcznie zarejestrowanymi wynikami.

- Uzupełniać kompletne cykle BUY → SELL: ilości fill/partial fill, zmiany limitu, anulowania, zakończenia i rzeczywiste zmiany salda złota.
- Obliczać zysk netto, czas zajęcia slotu i rotację kapitału wyłącznie dla zamkniętych, zbilansowanych cykli.
- Oddzielać obserwacje niekompletne i cenzurowane od zamkniętych realizacji. Nie imputować brakujących wartości.
- Porównywać wycenę Top 1 i `priority_passive` na tych samych migawkach, bez wnioskowania o FIFO, ETA lub fill probability z pojedynczej księgi.

Prace pozostają analityczne; składanie ofert jest ręczne.

## 2. Crafting Arbitrage — dopracowanie raportów

V3, V3.1, 168-recepturowy katalog, porównanie ścieżek `expanded`/ `direct` i CLI są już scalone na `main` oraz wdrożone. Dalsze prace powinny rozwijać czytelność raportów i walidację założeń, bez automatycznego handlu.

### A. Bogatszy raport Discord

- Rozważyć przejście z pojedynczego tekstowego pola `content` na ustrukturyzowane embedy.
- Rozdzielić dane partii, wariant wykonania, ścieżkę produkcji, zysk netto, ROI, GP/h, Max batch, bottleneck i odporność V3.1.
- Walidować limity Discord przed wysyłką i kontrolowanie dzielić długie wyniki.
- Zachować `--dry-run` i testy bez prawdziwych webhooków.

### B. Wiele wielkości partii

- Rozważyć parametr listy wielkości partii, zachowując kompatybilność z aktualnym `--crafts`.
- Każdą wielkość partii wyceniać niezależnie przez sweep rzeczywistych poziomów ASK/BID.
- Raportować wykonalność, Max batch i bottleneck osobno dla każdej partii.
- Nie ekstrapolować ceny z Top 1 na większe ilości i nie przedstawiać nieosiągalnej partii jako wykonalnej.

### C. Walidacja katalogu i danych wejściowych

- Rejestrować pochodzenie i datę przeglądu danych receptur.
- Wychwytywać brakujące lub niehandlowalne pozycje katalogu oraz konflikty ID.
- Zachować jawne rozróżnienie braku księgi, niepełnej płynności, zerowej ceny i rzeczywistego zera.
- Utrzymywać testy DAG, wspólnych półproduktów, powtarzających się wejść, zaokrągleń partii i wymuszonych trybów `path_mode`.

## 3. Uptime Kuma — obserwacja łączności

Audyt po wdrożeniu run #455 zakończył się sukcesem, ale w zastanych logach znalazł wpisy błędów PUSH/timeout. To nie jest dowód bieżącej awarii.

- Sprawdzić kolejne logi po wdrożeniu i porównać nowe wpisy z czasem runu #455.
- Zweryfikować dostępność endpointów push przez autoryzowane środowisko operacyjne.
- Nie zapisywać wartości URL ani tokenów w dokumentacji, Issue, logach lub raportach.
- Nie zmieniać konfiguracji produkcyjnej ani workflow bez osobnego polecenia operatora.

## 4. Niezmienne ograniczenia produkcyjne

- `market_scanner.py` i `analyze_market_trends.py` pozostają w trybie utrzymaniowym.
- Ranking produkcyjny i próg marży **8%** nie są przedmiotem prac w tym planie.
- Wynik pilotażu market-depth pozostaje **NO-GO** dla zmian produkcyjnego rankingu/progów. Powrót do tego tematu wymaga nowej hipotezy, prerejestracji i jawnej decyzji operatora.
- Market Flipper i Crafting Arbitrage są narzędziami analitycznymi; handel pozostaje ręczny.
- Testy wykorzystują fixture'y, mocki, katalogi tymczasowe i bazy tymczasowe. Nie dotykają produkcyjnej bazy.
- Nie commitować logów, baz SQLite, snapshotów ani surowych danych runtime.

## Dokumenty referencyjne

- [Status projektu](STATUS_PROJEKTU.md)
- [Specyfikacja skryptów](docs/SCRIPT_SPECIFICATIONS.md)
- [Instrukcja Market Flipper](docs/MARKET_FLIPPER_QUICKSTART.md)
- [Projekt i ograniczenia Market Flipper](docs/MARKET_FLIPPER_DESIGN.md)
- [Kontrakt API](docs/MARKET_API_CONTRACT.md)
- [Katalog receptur Crafting Arbitrage](docs/crafting-recipe-catalog.md)
- [Wyniki 7-dniowego pilotażu market-depth](docs/MARKET_DEPTH_PILOT_7D_RESULTS_2026-11-05.md)
