> **Status:** AKTUALNY  
> **Zakres:** Instrukcja obsługi CLI Market Flipper, skanu GET-only, powiadomień i dziennika.  
> **Ostatnia merytoryczna zmiana:** 2026-12-12
> **Uwaga:** dokument jest autorytatywny wyłącznie w opisanym zakresie; bieżący status projektu znajduje się w [STATUS_PROJEKTU.md](../../STATUS_PROJEKTU.md).

# Market Flipper — instrukcja obsługi

**Wersja instrukcji:** 0.1.0  
**Zakres:** obsługa CLI Market Flipper, skanu GET-only, powiadomień i lokalnego dziennika. Bieżący status repozytorium i wdrożenia jest utrzymywany w [STATUS_PROJEKTU.md](../../STATUS_PROJEKTU.md).

## Co robi moduł

- wykonuje wyłącznie żądania HTTP GET do publicznego API Idle Clans;
- pobiera ustawienia rynku, katalog przedmiotów i podsumowanie aktywności 1d;
- wybiera ograniczoną liczbę przedmiotów do pobrania szczegółowej księgi ofert;
- oblicza spread Top 1 i potencjalny zysk pasywnego BUY po najlepszym bid oraz SELL po najlepszym ask, po podatku sprzedawcy;
- oblicza dodatkowy wariant pasywnego pozycjonowania `priority_passive`: BUY po `best_bid + undercut_ticks` i SELL po `best_ask - undercut_ticks`, domyślnie z przesunięciem o jeden tick; wariant nie przecina spreadu i oddzielnie raportuje wykonalność oraz zysk po podatku;
- pokazuje ilości na najlepszych poziomach i widoczną konkurencję na tej samej cenie;
- zapisuje raport JSON, bez zapisywania surowych odpowiedzi API;
- opcjonalnie wysyła do Discorda maksymalnie 5 rekomendacji dla ilości docelowej, domyślnie 1 000 sztuk; ilość można ustawić przez `--discord-quantity`, a wysyłkę uruchamia wyłącznie jawna flaga `--discord`, używając istniejącego webhooka skonfigurowanego dla skanera;
- udostępnia osobny lokalny dziennik ręcznie obserwowanych ofert i zdarzeń.

Moduł nie składa, nie edytuje, nie anuluje ani nie odbiera ofert. Nie importuje market_scanner.py, nie otwiera market_history.db i nie czyta scanner_state.json. Powiadomienia Discord są domyślnie wyłączone; po jawnym dodaniu `--discord` trafiają na ten sam webhook i do tego samego kanału co alerty dotychczasowych skryptów.

## Wymagania

- Python 3.10 lub nowszy;
- zależność requests z głównego requirements.txt;
- dostęp HTTPS do query.idleclans.com.

Instalacja zależności z katalogu repozytorium:

    python -m pip install -r requirements.txt

## Skan rynku

Domyślnie skrypt analizuje maksymalnie 20 przedmiotów wybranych po surowej wartości tradeVolume z summary 1d:

    python tools/market_flipper.py scan --limit 20 --quantities 1,5,10 --output market_flipper_scan.json

Przykład mniejszego odczytu:

    python tools/market_flipper.py scan --limit 5 --quantities 1,3

Parametr --limit ma zakres 1–100. Skan wykonuje trzy żądania bazowe i do limit dodatkowych żądań comprehensive. Między pobraniami ksiąg stosowana jest krótka przerwa. Błędy pojedynczego przedmiotu są raportowane, pozostałe poprawne pozycje mogą zostać zwrócone.

Raport zawiera między innymi:

- best_bid_price i best_ask_price wraz z widocznymi ilościami;
- reference_prices — jawne ceny referencyjne Top 1, surowy spread przed podatkiem oraz potencjalny wynik pasywnego BUY/SELL;
- net_profit_per_unit i net_margin_pct — potencjalny wynik pasywnych zleceń po cenach Top 1, bez założenia o ich realizacji;
- quantity_scenarios — scenariusze pasywnego Top 1 i ocena głębokości dla każdej żądanej ilości;
- `quantity_scenarios[*].priority_passive` — ceny priorytetowe, kapitał, przychód i zysk netto po podatku, ROI, `viable`, `profitable` oraz przyczyna odrzucenia wariantu;
- visible_ask_levels i visible_bid_levels — wszystkie zwrócone poziomy księgi (do 10 na stronę) oraz ich widoczne sumy ilości;
- immediate_book_sweep — symulacja przejścia po poziomach ask przy zakupie i bid przy sprzedaży; podaje osobne wypełnienie, VWAP wejścia/wyjścia i PnL tylko dla pełnego sweepu po obu stronach;
- execution_feasibility — status `sufficient_visible_liquidity`, `liquidity_limited` albo `incomplete_book`, wypełnione i brakujące ilości, VWAP oraz ograniczające strony;
- queue_pressure — ilości widoczne na najlepszej cenie, bez twierdzenia o FIFO lub pozycji w kolejce;
- surowe trade_volume_1d_raw.

### Interpretacja i ograniczenia

1. Zysk Top 1 jest potencjałem pasywnej strategii: zakłada BUY po best bid i SELL po best ask. Nie jest prognozą ani symulatorem prawdopodobieństwa fillu.
2. top_level_covers_quantity nadal opisuje wyłącznie ilość na najlepszych poziomach. Nowe execution_feasibility sprawdza łączną ilość wszystkich zwróconych poziomów po stronie ASK (wejście) i BID (wyjście).
3. sufficient_visible_liquidity oznacza jedynie, że obie strony widocznej księgi w tej migawce pokrywają zadaną ilość. Nie potwierdza pasywnej realizacji: nie modeluje kolejki, FIFO, anulowań ani zmian księgi.
4. liquidity_limited oznacza, że obie strony istnieją, ale co najmniej jedna nie pokrywa całej ilości. incomplete_book oznacza brak jednej lub obu stron. Brakujące ilości, ceny i PnL pozostają jawnie nieznane, a nie zamieniane na zera.
5. estimated_entry_price i estimated_exit_price są VWAP z natychmiastowego marketable sweepu: zakup przechodzi po ask, a sprzedaż po bid. To inny scenariusz niż pasywne BUY/SELL po Top 1 i dlatego może wykazać stratę nawet przy dodatnim pasywnym spreadzie.
6. execution_feasibility używa wyłącznie widocznych poziomów z jednej migawki. Nie jest prawdopodobieństwem ani gwarancją fillu i nie jest zapisem zrealizowanej transakcji. PnL sweepu jest podawany tylko wtedy, gdy obie strony pokrywają całą ilość.
7. Ilość na tej samej cenie jest widoczną konkurencją. Reguła pierwszeństwa ofert o tej samej cenie nie jest potwierdzona, więc aplikacja nie podaje pozycji FIFO ani ETA.
8. `tradeVolume` w summary `1d` oznacza liczbę sztuk przedmiotu będących przedmiotem obrotu w ostatnich 24 godzinach. Jednostkę potwierdza live weryfikacja opisana w [DATA-PROVENANCE Dee IdleClans Market](https://github.com/letiendat1002/dee-idleclans-market/blob/6c0abc4607b79a34c6d1f87de5deeefefa6e39c1/docs/DATA-PROVENANCE.md); próbka API z 2026-12-12 miała `tradeVolume` równy sumie kubełków `volumes`. HELM C-lite może ograniczyć pojedynczy cykl do 15% dodatniego wolumenu z ostatniej doby, dodatkowo ograniczonego budżetem i widoczną głębokością. To ograniczenie ilościowe nie prognozuje fillu ani czasu realizacji; nieznana jednostka nie jest używana jako limit.
9. API zwraca maksymalnie 10 poziomów na stronę. To nie musi być pełna księga.
10. Odczyty są wykonywane sekwencyjnie, a nie jako atomowa migawka.

### Priorytet pasywny Undercut ±tick

Model Top 1 pozostaje bazowym, niezmienionym punktem odniesienia: kupno po najlepszym BID `N`, sprzedaż po najlepszym ASK `M`, kapitał i potencjalny zysk netto po podatku. Dla każdej ilości w `quantity_scenarios` moduł dodatkowo oblicza `priority_passive`:

- `priority_buy_price = best_bid_price + undercut_ticks`;
- `priority_sell_price = best_ask_price - undercut_ticks`;
- `required_capital = priority_buy_price × quantity`;
- `net_profit = priority_sell_price × quantity × (1 − sell_tax_percentage / 100) − required_capital`;
- `net_roi_pct = net_profit / required_capital × 100`.

Flaga `--undercut-ticks` jest dostępna w podkomendzie `scan`. Domyślnie wynosi `1`, a wartość `2` przesuwa obie strony o dwa ticki. Wartość `0` wyłącza wariant priorytetowy, ale nie zmienia ani nie wyłącza planu Top 1.

Przykłady:

```bash
# Domyślny wariant ±1 tick
python tools/market_flipper.py scan --limit 20 --quantities 1,5,10

# Wariant ±2 ticki
python tools/market_flipper.py scan --limit 20 --quantities 1,5,10 --undercut-ticks 2

# Wyłącznie bazowy Top 1, bez wariantu priorytetowego
python tools/market_flipper.py scan --limit 20 --quantities 1,5,10 --undercut-ticks 0
```

Wariant jest niewykonalny (`viable: false`) i nie otrzymuje wyliczonego zysku, gdy księga nie ma obu stron (`incomplete_book`) albo `priority_buy_price >= priority_sell_price` (`spread_too_narrow`). To zabezpieczenie zapobiega ręcznemu wpisaniu ceny, która zrównałaby się z ofertą sprzedaży lub przecięła spread.

Jeżeli spread pozostaje dodatni, model wylicza wynik po podatku. Wariant może być wykonalny, ale nieopłacalny: wtedy `viable: true`, `profitable: false`, a `reason: non_positive_after_tax`. Nie należy traktować samej flagi `viable` jako potwierdzenia zysku. Dla `undercut_ticks: 0` powód ma wartość `disabled`.

Przykład dla BID 100, ASK 169, ilości 1 000 i podatku 1%: priorytetowy BUY 101, SELL 168, kapitał 101 000, przychód brutto 168 000, przychód po podatku 166 320 i zysk netto 65 320 (ROI 64,67%). Ceny i zysk Top 1 pozostają równolegle dostępne w `reference_prices`.

## Opcjonalna integracja z Discordem

Integracja wysyła jeden embed z maksymalnie 5 rekomendacjami dla ilości docelowej. Domyślna ilość to **1 000 sztuk**; zmienia ją `--discord-quantity`. Każda pozycja pokazuje wyłącznie:
- nazwę przedmiotu;
- ile kupić i po jakiej cenie (najlepszy BUY bid);
- wymagany kapitał;
- po ile wystawić sprzedaż (najlepszy SELL ask);
- szacowany zysk netto dla wybranej ilości po podatku sprzedawcy.

Plan Top 1 pozostaje główną rekomendacją. Gdy wariant `priority_passive` dla tej samej ilości jest wykonalny i zyskowny po podatku, embed dodaje krótką linię porównawczą `Priorytet ±N` z cenami BUY/SELL, wymaganym kapitałem i zyskiem netto. Przy zbyt wąskim spreadzie lub nieopłacalności po podatku pokazuje ostrzeżenie zamiast zachęcać do ręcznego wpisania ceny. Dla starych raportów bez pola `priority_passive` zachowuje dotychczasowy wygląd.

Dla nowych raportów do rekomendacji trafiają przedmioty z dodatnim wynikiem pasywnego Top 1 i statusem `sufficient_visible_liquidity` dla ilości wskazanej przez `--discord-quantity`. Ocena obejmuje wszystkie zwrócone poziomy ASK i BID, a nie tylko najlepszy poziom. Jeżeli `--discord` jest aktywne, CLI automatycznie dodaje ilość docelową do `--quantities`, gdy jeszcze jej tam nie ma, dzięki czemu scenariusz jest obecny w migawce. Pozycje są sortowane malejąco według pasywnego zysku netto na sztukę. Ograniczone i niekompletne księgi trafiają do osobnego pola ostrzegawczego, wyraźnie oznaczonego jako brak rekomendacji do realizacji. Starsze raporty bez `execution_feasibility` zachowują poprzednią walidację ilości Top 1.

Zysk netto dla ilości docelowej q jest liczony jako `(cena SELL × (1 − podatek sprzedawcy / 100) − cena BUY) × q`. Wartość jest potencjalna i zakłada realizację obu pasywnych zleceń po pokazanych cenach. Parametr `--discord-quantity` wybiera q dla rekomendacji i stanu powiadomień; przy `--discord` q jest automatycznie dodawane do listy scenariuszy migawki `--quantities`.

### Wykrywanie zmian i ochrona przed spamem

Sama flaga `--discord` nie wysyła już raportu przy każdym przebiegu. Przed wysłaniem rekomendacje są porównywane z trwałym stanem zapisanym w osobnej bazie SQLite:

`~/.idleclans-market-flipper/notifications.db` (tabela `recommendation_state_v2`, klucz złożony `(item_id, quantity)`)

Powiadomienie obejmuje wyłącznie pozycje z bieżącego Top N kwalifikujących się rekomendacji (`--discord-max-items`). Stan jest niezależny dla każdej pary `(item_id, quantity)`, więc różne ilości nie współdzielą deduplikacji ani cooldownu. Dla nowych raportów kandydat musi mieć dodatni potencjał pasywnego Top 1 oraz status `sufficient_visible_liquidity` i pokrycie ilości `--discord-quantity` na podstawie wszystkich zwróconych poziomów ASK i BID, nie tylko poziomów Top 1. Pozycje z `liquidity_limited` lub `incomplete_book` są raportowane jako ostrzeżenia, a nie rekomendacje do realizacji. Starsze raporty bez `execution_feasibility` zachowują walidację widocznej ilości Top 1. Dopiero kwalifikujące się rekomendacje są poddawane deduplikacji i cooldownowi oraz mogą wywołać następujące zdarzenia:

- **Nowa okazja** — przedmiot po raz pierwszy pojawia się w bieżącym Top 5.
- **Powrót okazji** — przedmiot wraca do Top 5 po co najmniej jednym skanie, w którym był poza nim.
- **Istotna zmiana** — potencjalny zysk netto na sztuce zmienia się o co najmniej 5% względem wartości z ostatniego skutecznie wysłanego powiadomienia. Zmiany cen BUY/SELL są więc sygnałem tylko wtedy, gdy powodują taką zmianę opłacalności.

Obowiązuje osobny **120-minutowy cooldown dla każdego przedmiotu**. Nowa lub powracająca okazja wykryta w trakcie cooldownu pozostaje oczekująca i zostanie zgłoszona po jego wygaśnięciu, o ile nadal znajduje się w Top 5. Istotna zmiana jest oceniana ponownie przy każdym skanie względem ostatniego skutecznego alertu. Zniknięcie pozycji z Top 5 nie generuje wiadomości.

Gdy nie ma nowych, powracających ani istotnie zmienionych pozycji, skrypt nie wysyła pustego embeda ani żadnego POST do Discorda. Po nieudanej wysyłce stan ostatniego skutecznego alertu nie jest przesuwany, więc zdarzenie może zostać ponowione przy następnym skanie. Po poprawnej odpowiedzi webhooka aktualizowany jest cooldown i próg odniesienia. Stan pozostaje zachowany po restarcie VPS.

Domyślne parametry można nadpisać:

```bash
python tools/market_flipper.py scan --limit 20 --output market_flipper_scan.json --discord \
  --discord-quantity 1000 --discord-change-threshold-pct 5 --discord-cooldown-minutes 120 --undercut-ticks 1
```

Ścieżkę bazy stanu można zmienić przez `--discord-state-db`. Nie należy usuwać tej bazy podczas normalnej pracy, ponieważ wyzerowałoby to historię deduplikacji i następny skan mógłby ponownie zgłosić wszystkie bieżące rekomendacje.

Pasywna rekomendacja nadal zakłada kupno po najlepszym bidzie i późniejszą sprzedaż po najlepszym asku. Dodatkowy VWAP sweepu opisuje odrębny scenariusz natychmiastowego przecięcia księgi, a nie cenę pasywnego fillu. Widoczna ilość nie gwarantuje realizacji ani nie określa pozycji FIFO lub czasu oczekiwania. Embed nie pinguję ról/użytkowników i wyłącza dozwolone wzmianki Discord.

Market Flipper korzysta z tej samej zmiennej `DISCORD_WEBHOOK_URL`, którą odczytują `market_scanner.py` i `analyze_market_trends.py`. CLI ładuje `.env` z katalogu repozytorium przez `python-dotenv`, tak jak dotychczasowe skrypty. Nie trzeba tworzyć nowej zmiennej ani kopiować sekretu.

Linux/macOS (gdy webhook jest już zapisany w repozytoryjnym `.env`):

    python tools/market_flipper.py scan --limit 20 --quantities 1,5,10 --output market_flipper_scan.json --discord

PowerShell (alternatywnie, gdy zmienna jest ustawiana w bieżącej sesji):

    $env:DISCORD_WEBHOOK_URL = "<adres istniejącego webhooka>"
    python tools/market_flipper.py scan --limit 20 --quantities 1,5,10 --output market_flipper_scan.json --discord

Uwaga: z flagą `--discord` Market Flipper wysyła raport do tego samego kanału Discord, co dotychczasowy skaner.

Wybierz inną ilość docelową bez rozjazdu pomiędzy migawką, stanem powiadomień i payloadem:

    python tools/market_flipper.py scan --limit 20 --quantities 1,5,10 --discord --discord-quantity 250

CLI automatycznie dopisze `250` do scenariuszy migawki, jeżeli nie występuje już na liście `--quantities`.

Opcjonalnie ogranicz liczbę pozycji na Discordzie:

    python tools/market_flipper.py scan --limit 20 --discord --discord-max-items 5

Zachowanie:
- Bez `--discord` nie jest wykonywany żaden request do Discorda i zmienna webhooka nie jest wymagana.
- Z `--discord` brak `DISCORD_WEBHOOK_URL` zatrzymuje komendę przed rozpoczęciem skanu.
- Najpierw zapisywany jest lokalny raport JSON, potem wysyłane jest pojedyncze powiadomienie.
- Jeżeli wysyłka się nie powiedzie, raport lokalny pozostaje. CLI zwraca błąd i nie ponawia automatycznie POST, aby nie ryzykować duplikatów.
- Webhook nie jest drukowany ani umieszczany w raporcie.
- Testy używają mocków HTTP; nie wysyłają rzeczywistych wiadomości.

Żądania do Idle Clans pozostają wyłącznie GET. Jedyny POST w tym przepływie jest kierowany do jawnie skonfigurowanego webhooka Discord.

## Analiza progów offline

CLI analizuje jeden lub wiele wcześniej zapisanych raportów JSON z komendy `scan`. Nie wykonuje żądań sieciowych, nie otwiera bazy dziennika ani bazy powiadomień. Raport zawiera poziomy JSON, Markdown i CSV:

```bash
python tools/analyze_flipper_thresholds.py \
  --input market_flipper_scan_1.json \
  --input market_flipper_scan_2.json \
  --thresholds 5,10,15 \
  --quantities 100,250,500,1000 \
  --output-prefix reports/flipper_thresholds
```

Powstaną pliki `reports/flipper_thresholds.json`, `.md` i `.csv`. Wartości progów muszą być unikalnymi, skończonymi procentami nieujemnymi, a ilości unikalnymi dodatnimi liczbami całkowitymi. Migawki muszą zawierać `captured_at_utc` i metadane podatku wymagane przez analizator. Braki i niekompletna płynność pozostają jawnie oznaczone; nie są zamieniane na zera.

## Dziennik ręcznych ofert

Baza domyślnie znajduje się poza repozytorium w katalogu domowym użytkownika: .idleclans-market-flipper/market_flipper.db. Można podać inną ścieżkę przez --db.

Inicjalizacja:

    python tools/market_flipper.py journal init

Rejestracja oferty BUY:

    python tools/market_flipper.py journal add-offer --offer-id buy-001 --cycle-id cycle-001 --item-id 42 --side BUY --price 100 --quantity 2

Rejestracja częściowej realizacji:

    python tools/market_flipper.py journal event --offer-id buy-001 --type PARTIAL_FILL --fill-quantity 1 --actual-gold-delta -100 --note "Jedna sztuka zrealizowana"

Zakończenie pełnego wypełnienia pozostałej ilości:

    python tools/market_flipper.py journal event --offer-id buy-001 --type COMPLETED --fill-quantity 1 --actual-gold-delta -100

Anulowanie oferty z częściową realizacją:

    python tools/market_flipper.py journal event --offer-id buy-001 --type CANCELLED

Po wykonaniu analogicznego SELL z tym samym cycle-id raport cykli można wyświetlić tak:

    python tools/market_flipper.py journal report

Zdarzenia można oznaczyć czasem --event-at / --listed-at jako ISO-8601 z offsetem, np. 2026-11-09T18:30:00+01:00. Bez argumentu używany jest bieżący czas UTC.

### Rozliczenia i Profit per Slot per Hour

W actual_gold_delta wpisuj faktyczną zmianę salda złota:

- BUY: ujemny koszt złota;
- SELL: dodatni wpływ złota już po podatku.

Kwotę tej samej zmiany wpisuj tylko raz. Można ją dodać do zdarzenia fill albo do COLLECTED, kiedy znana jest ostateczna kwota odebrana z rynku. Zdarzenia COLLECTED mogą być rejestrowane również po zamknięciu oferty.

Dziennik pozostaje niezależny od prognoz order booka: zapisuje ręcznie zaobserwowane zdarzenia i rzeczywiste zmiany salda, a nie symulowane fill'e ani szacowany PnL.

profit_per_slot_hour jest wyliczany wyłącznie wtedy, gdy:

- wszystkie oferty w cyklu są zamknięte;
- łączna ilość BUY jest równa ilości SELL i jest większa od zera;
- każda oferta z realizacją ma wpisaną przynajmniej jedną rzeczywistą zmianę złota;
- czas zajęcia slotów jest dodatni.

Pozostałe cykle są oznaczone np. open_offers, not_round_tripped albo settlement_missing. Wartości nie są imputowane.

## Testy

Testy są całkowicie syntetyczne i nie wykonują żądań sieciowych:

    python -m unittest tests.test_market_flipper -v
    python -m unittest discover -s tests -v
    python -m py_compile idleclans_market_flipper/*.py tools/market_flipper.py tools/analyze_flipper_thresholds.py

Nie dodawaj lokalnej bazy dziennika, raportów rynkowych ani eksportów konta do Git.
