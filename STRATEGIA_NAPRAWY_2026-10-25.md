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

**Status: kontrakt konsumenta i testy offline przygotowane w [PR #22](https://github.com/skippy91-pl/idleclans-market-scanner/pull/22); PR otwarty, nie scalony.** Ostatni zakończony CI run [40234618995](https://github.com/skippy91-pl/idleclans-market-scanner/actions/runs/40234618995) zaliczył 70 testów i kompilację składniową. Bieżący commit zawiera późniejsze korekty suplementu OpenAPI i dodatkowe asercje, dla których nie pojawił się jeszcze nowy przebieg CI; struktura OpenAPI i ograniczenia `exclusiveMinimum` zostały sprawdzone przez osobną walidację pliku. Zmiany nie modyfikują kodu runtime.

### Wykonane w PR #22
- Dodano `docs/MARKET_API_CONTRACT.md` z sześcioma endpointami, polami konsumowanymi przez oba moduły, zasadami walidacji i otwartymi kwestiami.
- Dodano `docs/market-api-client-contract.openapi.json`: suplement OpenAPI 3.0.3 po stronie konsumenta z `servers`, sześcioma `operationId` i schematami oczekiwanymi przez kod. Dla czterech nieudokumentowanych odpowiedzi PlayerMarket zastosowano `x-upstream-schema-present: false`; plik nie udaje oficjalnej gwarancji serwera.
- Dodano sześć syntetycznych fixture'ów dla ustawień rynku, metadanych, latest prices, summary 1d, history 7d i comprehensive depth.
- Dodano `tests/test_market_api_contract.py`, które testuje odpowiedzi na funkcjach parsujących i obliczeniach klienta, strukturę suplementu OpenAPI i minimalne pola fixture'ów. Testy nie wysyłają żądań sieciowych ani webhooków.
- Zachowano jednoznaczną etykietę: fixture'y są syntetyczne, nie przechwycone z API. Zielone testy sprawdzają zgodność klienta z przykładowym kształtem, nie gwarantują formatu odpowiedzi serwera.

### Nierozstrzygnięte kwestie upstream
- Dostarczony Swagger ma schematy dla `MarketSettingsInfo` i `ItemMetadata`, ale odpowiedzi `200` dla `latest`, `history`, `summary` i `comprehensive` nie mają szczegółowych schematów.
- Analyzer odczytuje `summary["prices"]`; opis Swaggera wspomina równoległe tablice średniej ceny i wolumenu, ale nie podaje ich nazw. Rzeczywisty payload nie został potwierdzony w tej pracy, więc to pozostaje ryzykiem zgodności.
- Schemat `ApiKey` (`X-Api-Key`) jest zdefiniowany, ale nie ma reguł security globalnie ani na operacjach; lista chronionych endpointów oraz limity API nadal wymagają potwierdzenia.

**Kryterium zakończenia etapu dokumentacyjnego:** testy klienta przechodzą offline i nierozstrzygnięte elementy kontraktu serwera są jawnie opisane. Pełne potwierdzenie zgodności upstream nadal wymaga dopuszczonej, rzeczywistej próbki odpowiedzi lub pełniejszej oficjalnej specyfikacji.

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
