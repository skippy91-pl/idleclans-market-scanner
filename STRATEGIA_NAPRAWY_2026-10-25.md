# Strategia naprawy i dalszego rozwoju — IdleClans Market Suite

**Data przeglądu:** 2026-10-25  
**Stan repozytorium ustalony na podstawie GitHuba:** najnowszy odczytany commit `main` to `389e254` z 2026-10-25.  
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

**Stan: zaktualizowano w roboczej gałęzi; czeka na przegląd w PR.**

1. Ustalić hierarchię dokumentów: `ZASADY_PROJEKTU.md` określa zaakceptowane reguły; `STATUS_PROJEKTU.md` opisuje ostatni potwierdzony stan i datę weryfikacji; `PLAN_REALIZACJI.md` zawiera aktualną checklistę; historyczne raporty i plan z 2026-10-17 nie są bieżącym monitoringiem.
2. Rozdzielić aktualny stan repozytorium (`main` z commitem `389e254`) od wersji kodu ostatnio wdrożonej na VPS (`ca310d0`). Nie twierdzić, że VPS został sprawdzony 2026-10-25; ostatnie udokumentowane sprawdzenie produkcji jest z 2026-10-20.
3. Ujednolicić zapis wyniku CI: run [39410653812](https://github.com/skippy91-pl/idleclans-market-scanner/actions/runs/39410653812) dla aktualnego wówczas `main` przeszedł testy i kompilację; log potwierdza **60 testów**. W tym przebiegu wdrożenie, SSH smoke test i audyty produkcyjne były pominięte. Osobny ręczny run [39410126841](https://github.com/skippy91-pl/idleclans-market-scanner/actions/runs/39410126841) wdrożył kod `ca310d0`.
4. Oznaczyć nieaktualne checklisty/raporty jako historyczne, poprawić numerację priorytetów oraz zachować otwarte zadania jako otwarte, jeżeli nie ma dowodu ich wykonania.
5. Zsynchronizować GitHub Issues #1 i #2 z aktualnym stanem, linkiem do tej strategii i zakresem prac pozostających do wykonania.

**Kryterium zakończenia:** status jasno podaje datę i źródło każdej weryfikacji; nie ma konfliktu między bieżącym HEAD, wdrożonym commitem i liczbą testów; historyczne ustalenia nie są przedstawiane jako bieżący stan.

## Krok 2. Uzupełnienie kontraktu API

**Status:** rzeczywiste kształty sześciu endpointów sprawdzono przez read-only probe wykonany przez użytkownika na Androidzie/Google Colab 2026-10-25. Parser comprehensive dopasowano do odpowiedzi live. Aktualna rewizja PR #23 przechodzi CI: [run 40237041787](https://github.com/skippy91-pl/idleclans-market-scanner/actions/runs/40237041787), 81 testów i `py_compile` zaliczone. Deploy, SSH smoke test i audyty VPS zostały pominięte; produkcja nie była modyfikowana.

### Wykonane
- Dodano `docs/MARKET_API_CONTRACT.md` oraz suplement konsumenta OpenAPI 3.0.3.
- Dodano syntetyczne fixture'y i offline testy kontraktowe, odróżniając je od danych przechwyconych.
- Wszystkie sześć endpointów odpowiedziało HTTP 200 w probe użytkownika.
- `prices/latest` zawiera `itemId`, `lowestSellPrice`, `dailyAveragePrice`, `lowestPriceVolume`, `highestBuyPrice`, `highestPriceVolume`.
- `summary` zawiera `tradeVolume`, `lastTradeTimestamp`, `maxTradePrice`, liczbowe tablice `prices` i `volumes`. Dostarczony Swagger potwierdza, że tablice są równoległe, ułożone oldest-first, a kubełki bez transakcji pomijane. Nadal otwarte: długość kubełka oraz dokładna metoda agregacji średniej ceny.
- `history` zawiera `timestamp`, `averagePrice`, `tradeVolume`, `highestSellPrice` i upstreamową pisownię `lowesSellPrice`.
- `comprehensive` zawiera `lowestSellPricesWithVolume` i `highestBuyPricesWithVolume`; wpis oferty to `key` (cena) i `value` (ilość). Parser uwzględnia ten format.

### Nadal otwarte
- Swagger nie definiuje szczegółowych schematów `200` dla czterech odpowiedzi PlayerMarket.
- Zakres użycia `X-Api-Key`, limity API i świeżość odpowiedzi wymagają potwierdzenia.
- Probe shape nie przechwycił pełnych payloadów, więc nie zastępuje testów kontraktowych na rzeczywistych zrzutach, jeśli zostaną dopuszczone.

## Krok 3. Deterministyczny replay offline

**Status: harness i test smoke przygotowane; rzeczywisty backtest pozostaje zablokowany do czasu pozyskania danych.**

1. Dodano `tools/replay_market_ranking.py`, który używa obecnej czystej funkcji kalkulacji okazji skanera i sortuje po `profit_raw` malejąco, a następnie `volume_24h`.
2. Dodano mały syntetyczny fixture z czasem odniesienia, ID, ceną zakupu, średnią 24h, średnią 7d, wolumenem i podatkiem. Pochodzenie jest jawnie oznaczone jako syntetyczne; SHA-256 dokładnych bajtów wejściowych trafia do raportu.
3. Harness zwraca liczbę kwalifikujących się i odrzuconych pozycji, powody odrzucenia, ranking, Top 5 oraz jawne ograniczenia. Nie wywołuje API, SQLite, stanu skanera, Discorda ani Uptime Kuma.
4. **To nie jest backtest historyczny i nie stanowi dowodu rentowności.** Repozytorium nie zawiera dozwolonego, zamrożonego szeregu historycznego z kompletem wymaganych pól. Nie kopiować aktywnej bazy produkcyjnej ani plików runtime.
5. Osobna logika kandydującego rankingu nie została zdefiniowana. Raport oznacza porównanie old-vs-new jako zablokowane; nie udajemy porównania identycznych algorytmów.
6. Rzeczywisty replay wymaga timestampowanych obserwacji z `lowestSellPrice`, `dailyAveragePrice`, średnią 7d, wolumenem i właściwą stawką podatku dla danego punktu, o ile te pola są dostępne. Braków nie uzupełniać przez zgadywanie.
7. Aktualny skaner nie egzekwuje osobno docelowego horyzontu wyjścia 12 h. Trzeba to uwzględnić przy planowaniu kandydującej logiki, zamiast udawać, że filtr już istnieje.

**Kryterium zakończenia:** infrastruktura jest gotowa do powtarzalnego smoke testu. Pełny etap pozostaje otwarty do pozyskania prawdziwego datasetu i zdefiniowania odrębnej wersji kandydującej. Raport porównawczy musi zawierać wersję kodu, SHA-256 fixture, wyniki i ograniczenia; replay cen nie dowodzi, że oferta była możliwa do realizacji.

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

1. Dokumentacja/status zaktualizowane w gałęzi roboczej; sprawdzić Issues #1/#2 przed uznaniem kroku za zamknięty.
2. Kształty API potwierdzone próbkami; parser comprehensive i kontrakt konsumenta przygotowane do review.
3. Harness działa jako smoke na danych syntetycznych; właściwy replay blokuje brak dopuszczonego szeregu historycznego i niezdefiniowany kandydat rankingu.
4. Po zebraniu danych ocenić ranking i doprecyzować stan alertów.
5. Uporządkować wspólną infrastrukturę i przygotować aktualizację workflow.
6. Dopiero po akceptacji właściciela przygotować wdrożenie i rollback.
