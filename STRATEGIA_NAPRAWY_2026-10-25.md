# Strategia naprawy i dalszego rozwoju — IdleClans Market Suite

**Data przeglądu:** 2026-10-25  
**Stan repozytorium ustalony na podstawie GitHuba:** najnowszy odczytany commit `main` to `fb9315a` z 2026-10-20.  
**Stan produkcji:** ostatnia udokumentowana weryfikacja VPS i wdrożenia pochodzi z 2026-10-20; ten dokument nie stanowi nowego audytu VPS.  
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

**Stan: przygotowywane w tej gałęzi; do przeglądu przed merge.**

1. Ustalić hierarchię dokumentów: `ZASADY_PROJEKTU.md` określa zaakceptowane reguły; `STATUS_PROJEKTU.md` opisuje ostatni potwierdzony stan i datę weryfikacji; `PLAN_REALIZACJI.md` zawiera aktualną checklistę; historyczne raporty i plan z 2026-10-17 nie są bieżącym monitoringiem.
2. Rozdzielić aktualny stan repozytorium (`main` z commitem `fb9315a`) od wersji kodu ostatnio wdrożonej na VPS (`ca310d0`). Nie twierdzić, że VPS został sprawdzony 2026-10-25; ostatnie udokumentowane sprawdzenie produkcji jest z 2026-10-20.
3. Ujednolicić zapis wyniku CI: run [39410653812](https://github.com/skippy91-pl/idleclans-market-scanner/actions/runs/39410653812) dla aktualnego wówczas `main` przeszedł testy i kompilację; log potwierdza **60 testów**. W tym przebiegu wdrożenie, SSH smoke test i audyty produkcyjne były pominięte. Osobny ręczny run [39410126841](https://github.com/skippy91-pl/idleclans-market-scanner/actions/runs/39410126841) wdrożył kod `ca310d0`.
4. Oznaczyć nieaktualne checklisty/raporty jako historyczne, poprawić numerację priorytetów oraz zachować otwarte zadania jako otwarte, jeżeli nie ma dowodu ich wykonania.
5. Zsynchronizować GitHub Issues #1 i #2 z aktualnym stanem, linkiem do tej strategii i zakresem prac pozostających do wykonania.

**Kryterium zakończenia:** status jasno podaje datę i źródło każdej weryfikacji; nie ma konfliktu między bieżącym HEAD, wdrożonym commitem i liczbą testów; historyczne ustalenia nie są przedstawiane jako bieżący stan.

## Krok 2. Uzupełnienie kontraktu API

**Priorytet: P0; rozpoczęte w PR.** Dokument `docs/MARKET_API_CONTRACT.md`, sześć syntetycznych fixture'ów w `tests/fixtures/market_api/` i testy w `tests/test_market_api_contract.py` zostały przygotowane w gałęzi `docs/api-contract-and-fixtures-2026-10-25`. Fixture'y są wyraźnie oznaczone jako syntetyczne: nie udało się pozyskać wiarygodnej odpowiedzi JSON upstream w ramach tej pracy, więc nie deklarujemy ich jako przechwyconych payloadów.

### Wykonane w gałęzi
- Spisano 6 endpointów używanych przez oba moduły oraz minimalne pola konsumowane przez kod.
- Opisano potwierdzone przez Swagger schematy `MarketSettingsInfo` i `ItemMetadata`, a także braki schematów odpowiedzi rynku.
- Dodano fixture'y dla ustawień podatku, katalogu, cen latest, podsumowania 1d, historii 7d i głębokości ofert.
- Dodano offline testy wykonywane na funkcjach parsujących i obliczeniach obu modułów; nie są wykonywane prawdziwe żądania API.

### Nadal nierozstrzygnięte
- Swagger nie definiuje dokładnego schematu odpowiedzi `200` dla cen latest/history/summary/comprehensive.
- Analyzer odczytuje `summary["prices"]`, lecz opis Swaggera nie potwierdza dokładnej nazwy tego pola. To ryzyko zgodności, a nie fakt rozstrzygnięty przez fixture testowy.
- Schemat `ApiKey` (`X-Api-Key`) istnieje w Swaggerze, ale nie ma globalnych ani przypisanych operacjom reguł security. Nie ustalono, które endpointy wymagają klucza.

**Kryterium zakończenia:** testy kontraktu konsumenta przechodzą offline i otwarte rozbieżności upstream są jawnie opisane. Pełne potwierdzenie kontraktu serwera wymaga rzeczywistej, dopuszczonej próbki odpowiedzi albo pełniejszej oficjalnej specyfikacji.

1. Udokumentować endpointy używane przez oba moduły, ich metody, query/path parameters, przykładowe odpowiedzi JSON i wymagane pola.
2. Uzupełnić OpenAPI o `servers`, `operationId`, jednoznaczne schematy odpowiedzi (w szczególności pola cen, historii, wolumenu i głębokości rynku), kody błędów oraz jednoznaczne wymagania uwierzytelnienia.
3. Uzgodnić semantykę danych: jednostki, kolejność rekordów historycznych, okresy pomiaru, wartości opcjonalne i kryteria świeżości.
4. Zamrozić poprawne i błędne odpowiedzi API jako fixture oraz dodać testy kontraktowe bez sieci.
5. Zachować obsługę błędów fail-closed dla krytycznych wejść, np. nieznanej stawki podatku lub nieprawidłowych danych cenowych.

**Kryterium zakończenia:** kod, testy i dokumentacja używają tego samego kontraktu; nieznane formaty odpowiedzi nie są po cichu interpretowane jako prawidłowe dane.

## Krok 3. Deterministyczny replay offline

**Priorytet: P0; warunek oceny rankingu.**

1. Zidentyfikować dozwolone źródła danych historycznych. Nie kopiować produkcyjnej bazy ani plików runtime do repozytorium.
2. Przygotować zamrożony fixture z czasem obserwacji, ID przedmiotu, ceną zakupu, średnią 24h, średnią 7d, wolumenem i stawką podatku, o ile te wartości są dostępne.
3. Zapisać pochodzenie i SHA-256 fixture. Brakujących pól nie odtwarzać na podstawie zgadywania.
4. Oddzielić czystą funkcję rankingu od pobierania API, SQLite, stanu alertów i webhooków.
5. Uruchomić starą i nową logikę na dokładnie tych samych wejściach. Zablokować sieć, użyć katalogów tymczasowych i atrap wszystkich efektów ubocznych.
6. Porównać liczbę zaakceptowanych i odrzuconych okazji, ranking Top 5/10, szacowany zysk netto na sztukę, marżę, wolumen, świeżość danych oraz jawne powody odrzucenia.
7. Opisać ograniczenia: historyczne ceny nie dowodzą, że ofertę dało się faktycznie kupić i sprzedać po tych cenach.

**Kryterium zakończenia:** powtarzalny raport porównawczy zawiera wersję kodu, hash fixture, wyniki i ograniczenia. Test syntetyczny nie jest traktowany jako substytut replayu.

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

1. Ujednolicić dokumentację i status oraz zsynchronizować Issues.
2. Uzupełnić kontrakt API i dodać testy kontraktowe.
3. Przygotować i wykonać deterministyczny replay offline.
4. Ocenić ranking i doprecyzować stan alertów.
5. Uporządkować wspólną infrastrukturę i przygotować aktualizację workflow.
6. Dopiero po akceptacji właściciela przygotować wdrożenie i rollback.
