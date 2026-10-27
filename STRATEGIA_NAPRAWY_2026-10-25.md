# Strategia naprawy i dalszego rozwoju — IdleClans Market Suite

**Data przeglądu:** 2026-10-27
**Stan repozytorium ustalony na podstawie GitHuba:** najnowszy odczytany commit `main` to `711e364` z 2026-10-25.  
**Stan produkcji:** audyt tylko do odczytu wykonano 2026-10-27, raport [AUDYT_ODCZYTOWY_2026-10-27.md](AUDYT_ODCZYTOWY_2026-10-27.md). Ten wynik jest migawką stanu, nie monitoringiem ciągłym.  
**Status dokumentu:** plan działań; zmiany dokumentacji z kroku 1 wymagają przeglądu i merge przez właściciela.

## Cel

Zwiększyć spójność dokumentacji, sprawdzalność kontraktu API i wiarygodność rankingu okazji, bez ryzyka dla produkcji. Skaner i analizator pozostają dwoma niezależnymi modułami, a handel pozostaje ręczny.

## Niezmienniki bezpieczeństwa

- Nie uruchamiać testów na aktywnej bazie produkcyjnej, pliku stanu ani prawdziwych webhookach.
- Nie commitować sekretów, baz SQLite, logów ani plików runtime.
- Nie zmieniać VPS, crona, bazy ani plików stanu bez odrębnej, jawnej zgody właściciela.
- Nie scalać PR-ów ani nie wdrażać samodzielnie.
- Rozróżniać: commit `main`, commit kodu wdrożonego na VPS, wynik CI i wynik audytu produkcji.
- Każdy backtest musi ujawniać źródło danych, brakujące pola i ograniczenia wnioskowania.

## Krok 1. Ujednolicenie dokumentacji i bieżącego statusu

**Status audytu:** wykonany 2026-10-27 w trybie tylko do odczytu. Wyniki są zapisane w [AUDYT_ODCZYTOWY_2026-10-27.md](AUDYT_ODCZYTOWY_2026-10-27.md). Aktualizacja tej dokumentacji jest proponowana w osobnym PR; status nie powinien być uznany za zsynchronizowany na `main`, dopóki PR nie zostanie sprawdzony i scalony.

### Potwierdzone w audycie
- Kod `market_scanner.py`, `analyze_market_trends.py` oraz `market_trend_analyzer.py` na VPS jest bajtowo zgodny z `main`; wszystkie trzy sprawdzenia składni zakończyły się sukcesem.
- Aktywna baza SQLite oraz wszystkie sprawdzone kopie zapasowe mają `PRAGMA integrity_check = ok`.
- Harmonogramy crona dla obu modułów są zachowane.
- Aktywny plik stanu istnieje w katalogu projektu; zewnętrzny `/home/ubuntu/scanner_state.json` nie istnieje.
- W ostatnim workflow CI zaliczono 108 testów i `py_compile`. Job deployu był pominięty, ponieważ wykonywano tylko audyt.

### Do dalszej weryfikacji
- Filtr logów wykazał 39 pasujących wierszy w logu skanera oraz 46 w logu analizatora, ale parser nie odczytał formatu timestampów i nie wypisał przykładów. Nie klasyfikować tych dopasowań jako potwierdzonych awarii.
- Inwentarz wykrył archiwum `idleclans-history-export-an34_tmu.zip` (944 602 bajty); jego zawartość i pochodzenie nie zostały sprawdzone.
- Aktywna tabela `price_history` zawiera 39 630 rekordów, ale nie zachowuje historycznej średniej 7d ani podatku; `market_depth_snapshots` ma 50 rekordów z takimi polami, co nie wystarcza do pełnego replayu rynku.
- Przed kolejnym wdrożeniem zaktualizować `webfactory/ssh-agent@v0.9.0` do wersji zgodnej z Node.js 24.

**Kryterium zakończenia:** aktualny status repozytorium, wynik audytu produkcyjnego i kolejne działania są spójnie opisane; żadne dane runtime ani zmiany produkcyjne nie trafiają do repozytorium.

## Krok 2. Uzupełnienie kontraktu API

**Status:** podstawowe prace nad kontraktem zostały scalone przez PR #23. Parser comprehensive jest dostosowany do rzeczywistej struktury ofert; testy offline są zielone. Audyt 2026-10-27 potwierdził zgodność wdrożonych plików z bieżącym `main`.

### Wykonane
- Dodano `docs/MARKET_API_CONTRACT.md` i suplement konsumenta OpenAPI.
- Dodano syntetyczne fixture'y i testy kontraktowe offline, odróżniając je od rzeczywistych odpowiedzi serwera.
- Z próbki użytkownika potwierdzono kształty sześciu endpointów, w tym `summary.prices`/`summary.volumes` i wpisy ofert comprehensive jako `key` (cena) oraz `value` (ilość).
- Parser uwzględnia pola `lowestSellPricesWithVolume` i `highestBuyPricesWithVolume`.

### Nadal otwarte
- Źródłowy Swagger nie określa szczegółowych schematów odpowiedzi 200 dla części endpointów PlayerMarket.
- Zakres wymogu `X-Api-Key`, limity API oraz gwarancje świeżości odpowiedzi wymagają potwierdzenia.
- Próbka shape nie była pełnym zrzutem payloadów, więc nie zastępuje testów kontraktowych na dopuszczonych rzeczywistych fixture'ach, jeśli zostaną udostępnione.

## Krok 3. Deterministyczny replay offline

**Status:** harness i test smoke są gotowe; rzeczywisty replay oraz porównanie old-vs-new pozostają otwarte.

1. `tools/replay_market_ranking.py` uruchamia obecną logikę kalkulacji okazji i sortuje po zysku netto na sztukę.
2. Syntetyczny fixture pozwala powtarzalnie sprawdzić liczbę pozycji przyjętych/odrzuconych, powody odrzucenia, ranking i Top 5. Raport zapisuje SHA-256 wejścia.
3. Harness nie wywołuje API, SQLite, stanu skanera, Discorda ani Uptime Kuma. To smoke test, nie backtest.
4. Audyt 2026-10-27 znalazł archiwum `idleclans-history-export-an34_tmu.zip` (944 602 bajty), ale jego pochodzenie i zawartość nie były sprawdzane. Najpierw potwierdzić, że dane są dopuszczone i kompletne.
5. Aktywna baza ma 39 630 wpisów `price_history` z okresu 2026-10-14–2026-10-27. Kolumny nie zawierają historycznej średniej 7d ani podatku. Tabela `market_depth_snapshots` ma 50 zapisanych rekordów z `avg_7d_price` i `tax_pct`; nie reprezentuje pełnego universe rynku.
6. Brakujących wartości nie wolno uzupełniać przez zgadywanie. Nie commitować bazy produkcyjnej, prywatnego eksportu ani raportów wygenerowanych z tych danych.
7. Po sprawdzeniu archiwum zdecydować, czy można utworzyć zamrożony dataset do pełnego replayu, czy tylko do ograniczonej analizy snapshotów.
8. Osobna logika kandydującego rankingu nie została jeszcze zdefiniowana; porównanie starej i nowej logiki jest zablokowane do czasu jej jawnego określenia.

**Kryterium zakończenia:** wersja bazowa i kandydat są porównane na identycznych, dopuszczonych wejściach, z raportem ograniczeń oraz główną miarą zysku netto na sztukę.

## Krok 4. Ranking jakości i semantyka alertów

**Priorytet: P1; po przygotowaniu replayu.**

1. Zachować zaakceptowane wartości bazowe: minimum 10 sztuk wolumenu dziennie, marża 8% do czasu kalibracji, horyzont sprzedaży do 12 godzin i maksymalnie 5 pozycji w alercie.
2. Zachować zysk netto po podatku na sztukę jako główny klucz sortowania. Nie utożsamiać marży 8% z progiem 10% służącym do ponowienia alertu.
3. Dopiero na podstawie raportu zdefiniować dynamiczny próg marży lub dodatkowy wynik jakości sygnału. Nie ustalać wag arbitralnie.
4. Logować składowe wyniku i powody odrzucenia.
5. Udokumentować rozdział punktu odniesienia ostatniego alertu (`profit_raw`) od obserwowanej ceny zakupu (`buy_price`). Punkt odniesienia zysku przesuwa się po skutecznej wysyłce; cena może być aktualizowana przy skanie bez nowego alertu.
6. Pokryć testami zmianę ceny, wzrost zysku poniżej i powyżej 10%, błąd webhooka, pusty skan oraz okazje poza Top 5.

**Kryterium zakończenia:** nowy ranking wygrywa lub przegrywa na podstawie tych samych danych i jawnych miar; zachowanie alertów odpowiada udokumentowanym decyzjom.

## Krok 5. Porządek architektury i danych

**Priorytet: P1; po ustaleniu kontraktu i ocenie danych.**

1. Zachować dwa niezależne moduły oraz dotychczasowe oddzielne harmonogramy cron, dopóki osobna analiza nie uzasadni zmiany.
2. Zaplanować wspólną konfigurację, logowanie, walidację API i warstwę dostępu do danych bez łączenia skryptów w jeden monolit.
3. Udokumentować aktywny schemat SQLite i granice odpowiedzialności tabel skanera oraz analizatora.
4. Rozważać migracje wyłącznie na kopiach testowych, z migracją w przód, testem odtwarzania i planem rollbacku.
5. Przed kolejnym wdrożeniem zaktualizować akcję `webfactory/ssh-agent` do wersji zgodnej z Node.js 24 oraz zweryfikować CI.

**Kryterium zakończenia:** oba moduły uruchamiają się niezależnie, ścieżki są deterministyczne, a ewentualna migracja jest przetestowana i odwracalna.

## Krok 6. Przygotowanie wdrożenia

**Priorytet: P2; nie jest bieżącym zadaniem.**

Wdrożenie można zaplanować dopiero po przejściu testów, replayu i przeglądu właściciela. Wymagane są: jawna zgoda, potwierdzenie wersji plików i konfiguracji, kopia zapasowa, dokładny zakres zmian, kryteria smoke testu, plan rollbacku oraz weryfikacja powdrożeniowa. Zielone CI lub merge nie stanowią zgody na wdrożenie.

## Poza zakresem

- Automatyczny zakup lub sprzedaż w grze.
- Zmiany na VPS, w cronie, bazie produkcyjnej lub plikach stanu bez osobnej, jawnej zgody.
- Przywracanie i łączenie usuniętych baz bez nowego planu i decyzji.
- Wnioskowanie o rzeczywistej rentowności wyłącznie z teoretycznej historii cen.

## Kolejność operacyjna

1. Audyt VPS z 2026-10-27 zakończył się sukcesem; szczegóły znajdują się w `AUDYT_ODCZYTOWY_2026-10-27.md`. Synchronizacja dokumentacji jest proponowana w tej gałęzi i wymaga przeglądu/merge.
2. Poprawić parser logów i sprawdzić zredagowane przykłady pasujących linii; nie traktować liczby dopasowań jako liczby awarii.
3. Zweryfikować pochodzenie i zawartość archiwum eksportu historii znalezionego w inwentarzu VPS.
4. Ustalić, czy dane pozwalają na pełny replay; odróżnić `price_history` od ograniczonej próbki `market_depth_snapshots`.
5. Zdefiniować kandydujący ranking i porównać go z bazą na tych samych, zamrożonych danych.
6. Uporządkować wspólną infrastrukturę i zaktualizować akcję SSH do wydania zgodnego z Node.js 24.
7. Dopiero po akceptacji właściciela przygotować wdrożenie oraz rollback; nie zmieniać VPS bez osobnej, jawnej zgody.
