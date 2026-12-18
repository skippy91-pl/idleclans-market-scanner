> **Status:** AKTUALNY  
> **Zakres:** Opis architektury, widoków, operacji i granic bezpieczeństwa dashboardu HELM.  
> **Ostatnia merytoryczna zmiana:** 2026-12-18  
> **Uwaga:** dokument jest autorytatywny wyłącznie w opisanym zakresie; bieżący status projektu znajduje się w [STATUS_PROJEKTU.md](../../STATUS_PROJEKTU.md).

# HELM — prywatny dashboard IdleClans

HELM jest lekkim, jednoprocesowym panelem FastAPI z jednym dokumentem HTML/CSS/JS. Nie używa Node.js, npm ani zewnętrznych CDN. Czyta wyłącznie lokalne wyniki skanerów i bazy SQLite projektu. Otwarcie strony, odczyt widoków i polling co 15 sekund nie odpytują API gry.

Bieżący stan repozytorium i wdrożenia jest prowadzony w [STATUS_PROJEKTU.md](../../STATUS_PROJEKTU.md). Opisane niżej instrukcje nie oznaczają, że usługa systemd jest automatycznie instalowana lub uruchamiana przez pipeline.

Pełny kontrakt HTTP opisuje [specyfikacja HELM API](../api/helm-api.md), a prostsze omówienie tras, JSON i skutków operacji zawiera [wizualny przewodnik Barney'a](../api/helm-api-barney.md).

## Wspólny filtr konta — Okazje i Ledger

Trzy przyciski kont w nagłówku HELM sterują jednym lokalnym wyborem konta dla widoków **Okazje & sizing** i **Ledger cykli**. Przy braku wyboru oba widoki pokazują dane wszystkich kont; wybór `main`, `alt1` albo `alt2` ogranicza jednocześnie karty okazji do wyceny tego konta oraz cykle Ledgera do rekordów z tym samym `account_id`.

- Kliknięcie aktywnego przycisku ponownie wyłącza filtr. Chip filtra w Okazjach albo Ledgerze również czyści wspólny wybór.
- Skrót z kafla zajętości slotów w widoku Konta & budżety ustawia ten sam wybór i otwiera Ledger.
- Skarbiec Skippy'ego zachowuje niezależny filtr konta, a formularze budżetów nadal edytują wybrane konto niezależnie od filtra.
- Wybór obowiązuje w bieżącym dokumencie strony; nie jest zapisywany jako ustawienie konta ani wysyłany jako osobne żądanie API.
- Polling co 15 sekund aktualizuje oferty, cykle i metryki kont bez kasowania wyboru. Ochrona DOM nadal obowiązuje podczas aktywnego fokusu, edycji sizingu i rozwiniętych podglądów.

## Granice bezpieczeństwa

- Serwer wiąże socket wyłącznie z adresem Tailscale z zakresu IPv4 CGNAT używanego przez Tailscale albo z prefiksu ULA Tailscale IPv6.
- Domyślnie adres jest pobierany poleceniem tailscale ip -4, jeżeli istnieje interfejs tailscale0. Zmienna HELM_BIND_HOST jest dozwolonym, walidowanym override dla adresu należącego do tailnetu.
- 0.0.0.0, wildcard, loopback, hostname i publiczny adres IP są odrzucane. Brak tailscale0 i brak prawidłowego override kończy start czytelnym błędem.
- Middleware odrzuca każde żądanie, którego adres klienta nie należy do prefiksu Tailscale.
- Tailscale ACL powinien ograniczać port HELM do urządzeń operatora. Nie otwierać portu w UFW ani Oracle Cloud Security List. Ten projekt nie zmienia żadnej reguły firewalla.
- Swagger i dokumentacja OpenAPI aplikacji są wyłączone. Odpowiedzi API nie zawierają webhooków ani wartości zmiennych sekretów.
- Uvicorn działa z jednym workerem. Background scan ma pojedynczy executor i blokadę single-flight.

Sam adres tailnetu nie zastępuje ACL. Dostęp do panelu należy ograniczyć również po stronie polityki Tailscale.

## Konfiguracja środowiska

Jednostka systemd korzysta z lokalnego pliku `.env` wskazanego w `deploy/helm-dashboard.service`. Umieść w nim wyłącznie konfigurację HELM; nie kopiuj do dokumentacji ani logów wartości webhooków, tokenów ani innych sekretów:

    HELM_BIND_HOST=<adres_IP_Tailscale_serwera>
    HELM_PORT=8080
    HELM_BASE_URL=http://<adres_IP_Tailscale_serwera>:8080
    HELM_DB_PATH=<lokalna_ścieżka_do_bazy_HELM>
    HELM_JOURNAL_DB_PATH=<lokalna_ścieżka_do_bazy_dziennika>
    IDLECLANS_CACHE_DB=<lokalna_ścieżka_do_cache>
    MARKET_HISTORY_DB_PATH=<wspólna_bezwzględna_ścieżka_do_historii_rynku>
    HELM_SYSTEMD_UNITS=<lista_nazw_jednostek_oddzielona_przecinkami>

Budżety kont i limity slotów są zapisywane lokalnie w tabeli helm_accounts; wartości początkowe limitów to 6 + 3 + 3. Wolne sloty nie są ręcznie edytowane ani przechowywane jako źródło prawdy: `max(0, max_slots - aktywne_rezerwacje_ledgeru)`. Budżety startują od zera i muszą być uzupełnione ręcznie. API gry nie udostępnia salda portfela konta.

`MARKET_HISTORY_DB_PATH` jest wspólne dla HELM, `market_scanner.py` i
`analyze_market_trends.py`. Wszystkie trzy procesy muszą odczytywać dokładnie
ten sam plik. Na hoście z aktywnym sandboxem systemd ustaw ścieżkę wewnątrz
zapisywalnego `StateDirectory=idleclans`, a nie w katalogu aplikacji objętym
`ReadOnlyPaths`. Normalny odczyt WAL może wymagać plików sidecar `-wal` i
`-shm`; nie zastępuj tego ustawieniem `immutable=1`. Domyślna ścieżka katalogu
projektu pozostaje używana, gdy zmienna nie jest ustawiona.

Zmiana produkcyjnej lokalizacji wymaga przeniesienia spójnej bazy przez SQLite
Backup API i osobno autoryzowanego przełączenia konfiguracji. Nie kopiuj
aktywnego pliku `.db` bez uwzględnienia WAL/SHM.

Aby bieżące, zaplanowane przebiegi Crafting Alert i Market Flipper zapisywały wyniki pasywnie, dodaj tę samą wartość `HELM_DB_PATH` także do środowiska tych skryptów (np. lokalnego `.env` albo ich już istniejącego `EnvironmentFile`). Zmienna w pliku środowiskowym jednostki HELM dotyczy procesu dashboardu i jego ręcznie uruchamianych procesów potomnych; nie zmienia środowiska oddzielnych usług cron/systemd. Użytkownik wykonujący skan musi mieć prawo zapisu do katalogu bazy.

## Uruchomienie ręczne

Po zainstalowaniu zależności projektu w jego środowisku wirtualnym:

    python -m tools.helm_dashboard_server

Bez Tailscale lub poprawnego HELM_BIND_HOST serwer nie wystartuje. Domyślny port to 8080. Nie uruchamiać z --host 0.0.0.0.

## Jednostka systemd

Plik wdrożeniowy to `deploy/helm-dashboard.service`. Wskazuje on katalog roboczy projektu, lokalny plik `.env` i interpreter z istniejącego środowiska wirtualnego. Przed instalacją operator musi porównać te ustawienia z rzeczywistym układem hosta; dokumentacja nie powiela prywatnych ścieżek VPS. Pipeline synchronizuje plik jednostki do katalogu projektu, ale **nie instaluje jej do systemd, nie włącza i nie uruchamia**. Instalacja jednostki, konfiguracja hosta i restart serwera pozostają odrębną czynnością operatora. Ten etap nie zmienia UFW, Oracle Security List, cron ani istniejących jednostek.

Jednostka ustawia `WorkingDirectory=/home/ubuntu/my_project`, `StateDirectory=idleclans`, `ProtectSystem=strict` i `ReadOnlyPaths=/home/ubuntu/my_project`. Produkcyjna mapa baz oraz ich granice zapisu są w [docs/SQLITE_STORAGE.md](sqlite-storage.md). Domyślna ścieżka historii jest obliczana względem położenia `tools/helm_dashboard_storage.py`, a nie bieżącego `WorkingDirectory`; `MARKET_HISTORY_DB_PATH` może ją nadpisać.

## Widoki i API

- **Okazje & sizing:** ostatni zapisany Crafting TOP-5 i Market Flipper. C-lite używa przechowanych poziomów księgi, Decimal, budżetu konta i wartości `sellTaxPercentage`. Stepper ilości wywołuje `POST /api/opportunities/quote` z debounce 200 ms; endpoint ponownie wycenia poziomy BID/ASK Flippera lub dokładną ścieżkę głębokości Craftingu. Chip Craftingu pokazuje koszt wsadu na jednostkę produktu wyjściowego, a `Kopiuj plan` używa całkowitego kosztu wsadu. `max_qty` oznacza największą ilość mieszczącą się jednocześnie w budżecie i widocznej głębokości, natomiast `optimal_qty` wybiera ilość z najwyższym ściśle dodatnim zyskiem netto po podatku. Dla Market Flipper zakup jest wyceniany po stronie BID (`highestBuyPricesWithVolume`, od najwyższej ceny), a sprzedaż po stronie ASK (`lowestSellPricesWithVolume`, od najniższej ceny), po czym podatek `sellTaxPercentage` jest odejmowany od przychodu. Optimum jest szukane na granicach widocznych poziomów księgi; to wycena referencyjna pasywnej strategii, nie gwarancja realizacji zlecenia. Dla Craftingu `_crafting_optimal_candidates` buduje kandydatów z `1`, `max_qty` oraz granic skumulowanej głębokości ASK każdego wymaganego wejścia i BID produktu (`cumulative` i `cumulative + 1`). Progi wyrażone w jednostkach składników są mapowane na pierwszą liczbę craftów, która osiąga dany próg, przez wyszukiwanie binarne; obejmuje to skokowe zapotrzebowanie ścieżki `expanded`. Pozwala to ominąć liniowe przeliczanie wszystkich ilości od 1 do maksimum. Karta pokazuje kapitał i zysk dla optimum, zachowując maksymalną ilość i zysk przy maksymalnej ilości jako kontekst. Gdy żadna ilość nie daje zysku netto `> 0`, `optimal_qty=0`, a rezerwacja jest wyłączona. Brak głębokości nie jest zamieniany w zero-płynność ani prognozę fillu.
- **Ledger cykli:** ręczne utworzenie cyklu; BUY i SELL rejestrowane przez podanie faktycznej ilości oraz łącznej kwoty GP. Endpoint `POST /api/cycles/{cycle_id}/record-sale` atomowo rozpoczyna SELL, zapisuje append-only zdarzenie, oblicza COGS i automatycznie zamyka cykl po sprzedaży całej dostępnej ilości. Częściowa sprzedaż pozostawia pozostały wolumen i koszt w aktywnym cyklu. Identyczny retry jest idempotentny. Dla aktywnego cyklu w fazie BUY dostępny jest zwijany formularz `Korekta planu BUY`: operator może zmienić docelową liczbę craftów/sztuk, a zapis wywołuje `POST /api/cycles/{cycle_id}/edit-buy-plan` z `expected_quantity` jako warunkiem CAS. UI ogranicza ilość do dodatniej liczby całkowitej nie mniejszej niż `filled_quantity`; serwer dodatkowo sprawdza zakupy każdego składnika Craftingu i atomowo aktualizuje plan oraz `required_qty`. Formularz nie jest renderowany po przejściu do SELL. Draft korekty jest zachowywany per `cycle_id` podczas pollingu i czyszczony po zapisie lub anulowaniu. Koszt przesłany w żądaniu zamknięcia jest wyłącznie asercją zgodności z ledgerem; rozbieżność lub `cost_source=UNKNOWN` blokuje zamknięcie (HTTP 422). Rozwinięta nota zakończonego cyklu udostępnia `Edytuj rozliczenie` dla statusów `CLOSED_FULL`, `CLOSED_PARTIAL` i `SKIPPED`. Dla cykli z korektami edycja pól pozakosztowych pozostaje dostępna; zmiana sprzedanej ilości przelicza COGS z pierwotnego BUY oraz sumy append-only korekt. `filled_quantity` pozostaje zgodne z potwierdzonym ledgerem BUY, a bezpośrednia zmiana `actual_cost_gp` jest blokowana (HTTP 409). Korekta kosztu jest osobnym zdarzeniem API `POST /api/cycles/{cycle_id}/adjust-cost`, wymagającym oczekiwanego kosztu, nowej kwoty, uzasadnienia i klucza idempotencji. W cyklach Crafting źródłem kosztu pozostają niezmienne transze BUY składników. Manual BUY, reconcile i korekta kosztu są dostępne przez API, bez dedykowanych formularzy w dashboardzie; formularz zamknięcia pokazuje blokadę, gdy źródło kosztu jest UNKNOWN lub ledger niekompletny. Draft formularza jest zachowywany per `cycle_id` podczas pollingu dashboardu co 15 sekund i czyszczony po zapisie lub anulowaniu. Czas slotów uwzględnia liczbę zarezerwowanych slotów. Cykle ACTIVE nie wygasają automatycznie i nie mają limitu wieku. Karta pokazuje ostrzeżenia informacyjne po 24 godzinach, 48 godzinach i 7 dniach, liczone od rozpoczęcia cyklu; ostrzeżenia nie zmieniają statusu ani rezerwacji. Operator może ręcznie pominąć aktywny cykl przyciskiem „Pomiń cykl” po potwierdzeniu. Pominięcie zachowuje zarejestrowany postęp BUY/SELL i zwalnia sloty.
- **Status & telemetry:** liczba żądań w ostatnich 60 sekundach z tabeli wspólnego limitera, liczba ksiąg cache, aktywne lease, liczniki przebiegów zapisane przy skanie i read-only metadane market_history.db. Metryki Crafting obejmują `batch_count` oraz `batch_diagnostics` (czas partii, księgi, receptury, HTTP, cache hits, 429 i świeżość); karty przebiegów pokazują czas partii i liczbę świeżych ksiąg. Nazwy jednostek systemd pochodzą wyłącznie z HELM_SYSTEMD_UNITS.
- **Ładownia:** ręczny, zagregowany stan pozycji; profil rekomendacji (`FAST CASH`, `BALANCED`, `PATIENT`); osobna wycena pokrycia widocznymi poziomami BID oraz referencyjna średnia ważona wolumenem z historii kubełków. Doradca wskazuje `SELL_NOW`, `LIST_AND_WAIT`, `HOLD` lub `INSUFFICIENT_DATA` z kodami uzasadnienia, jakością danych i kierunkiem trendu. Progi profili są deterministycznymi heurystykami i nie są skalibrowanymi prawdopodobieństwami. Kubełki są agregatami, a nie pojedynczymi transakcjami: nie wolno z nich wyprowadzać percentyli transakcji, fill probability ani ETA. Relacja stanu do wolumenu jest wyłącznie wskaźnikiem skali. Worker odświeża historię GET-em nie częściej niż co 6 godzin; zachowuje do 7 dni kubełków z kolejnych odpowiedzi `period=1d`, więc trend może mieć status `WARMING_UP` w okresie zbierania próbek. Statusy `OK`, `PARTIAL`, `MISSING`, `ERROR` i `STALE` pozostają jawne i niekompletna/błędna odpowiedź nie staje się aktualną wyceną. Profil dobiera rekomendację, ale nie wykonuje automatycznych zleceń. Karta pokazuje wskazaną akcję, jej uzasadnienie, BID netto, ASK konkurencji, średnie bieżącego i wcześniejszego okresu oraz ograniczenia danych; kwota przy ASK nie jest prognozą wpływów. Zapis sprzedaży i Undo pozostają ręczne. Rozwijany panel `✎ Edytuj stan` ustawia dokładną ilość przez `POST /api/inventory/upsert`; korekta nie tworzy rekordu sprzedaży. `✓ sprzedaj` zapisuje znane wpływy netto do `player_inventory_sales`; wpływy nie są kosztem, COGS, ROI ani PnL. Ustawienie ilości na `0` usuwa rekord z `player_inventory`; historia sprzedaży pozostaje zachowana. Undo dodaje cofniętą ilość do bieżącego zapasu (lub odtwarza rekord, jeśli został usunięty). Zapas/sprzedaże należą do `helm.sqlite`; historia rynku jest osobnym cache. `net_sales_receipts_gp` raportuje znane wpływy netto. Brak świeżej księgi lub wiarygodnej historii jest wyświetlany jawnie; pusta Ładownia zachowuje sumy `"0"`. Karta pojedynczej pozycji pokazuje najpierw nazwę i rekomendację, ilość oraz pokrycie BID, krótkie uzasadnienie, cztery główne metryki, wiarygodny trend i wiek księgi; profil, jakość, statusy historii i pozostałe dane są dostępne w zwijanych szczegółach. Wartość netto wg BID obejmuje wyłącznie widoczną, pokrytą część po podatku i nie jest gwarancją realizacji. Trend i pokrycie historii mają maksymalnie jedno miejsce po przecinku, ceny maksymalnie dwa, a brakujące wartości pozostają `n/d`. `INSUFFICIENT_DATA` jest prezentowane jako `Brak rekomendacji`, odrębnie od ręcznej akcji sprzedaży.
### Ładownia — harmonogram odświeżania cache

Worker Ładowni działa co 60 sekund i nie zmienia TTL księgi BID (300 s) ani historii (6 h). Każdy przebieg wybiera maksymalnie 4 pozycje. Kolejność jest deterministyczna: najpierw pozycje z uzbrojonym alertem, następnie po najstarszym czasie danych, a przy remisie po `item_id`. Limit partii pozostawia rezerwę dla pozostałych klientów wspólnego limitera API (45 żądań w 60 sekund); limiter nadal jest jedynym mechanizmem rezerwacji żądań.

Księgi i historia mają niezależne liczniki błędów oraz terminy retry: 1, 2, 5, 10 i maksymalnie 15 minut. Dla HTTP 429 żądanie zasobu jest zwracane bez ponawiania w kliencie HTTP, aby harmonogram mógł respektować pełny `Retry-After` (z limitem 15 minut). Sukces zeruje licznik. Nieudana próba zachowuje ostatnią poprawną migawkę i jej timestamp; księga pozostaje `stale`, a historia `ERROR`. Odpowiedź historii `PARTIAL` jest traktowana jak nieudane odświeżenie: nie scala częściowych kubełków, nie przesuwa timestampu ani licznika ostatnich dobrych danych, zapisuje `InvalidResponse` i używa tego samego backoffu. Poprawna pusta lista pozostaje `MISSING`, jest sukcesem pobrania i nie uruchamia retry błędu. `PARTIAL` i `ERROR` blokują rekomendacje zależne od historii, a nieświeża lub niepoprawna księga blokuje rekomendacje oparte na księdze. Cache księgi jest walidowany ponownie przy odczycie; niepoprawna struktura którejkolwiek strony ma status `invalid`. `GET /api/inventory` ujawnia per-zasób `refresh_status` z jawnym stanem `IN_PROGRESS` (oraz ostatnią próbą, następnym retry, liczbą błędów i bezpieczną kategorią błędu). `refresh_telemetry` liczy oczekujące, odświeżone, pominięte przez backoff i nieudane pozycje, a nie zasoby. Pusta lista historii oznacza poprawny brak próbek (`MISSING`); payload zawierający wyłącznie niepoprawne wiersze ma status `ERROR` i uruchamia retry. Polling UI pozostaje read-only i nie wywołuje API gry.

Żądanie alertów ze skanu Flippera jest umieszczane w procesowej kolejce FIFO przed próbą uzyskania blokady single-flight. Kolizja blokady nie gubi żądania: aktywny lub kolejny przebieg workera drenuje do 4 alertów z aktualnego cache, bez wymuszania dodatkowego GET. Pozycje z nieświeżą księgą albo historią `PARTIAL`/`ERROR` pozostają w kolejce do kolejnej próby odświeżenia. Kolejka jest pamięciowa i działa w ramach pojedynczego procesu HELM; po restarcie nowy skan ponownie dodaje uzbrojone pozycje.

- **Konta & budżety:** edycja lokalnego budżetu GP i limitu slotów; zajętość oraz dostępność są wyliczane z aktywnych rezerwacji Ledgeru. Tapnięcie statusu `Zajęte / Wolne` filtruje Ledger według konta.

Endpointy wewnętrzne: GET /, GET /api/dashboard, GET /api/analytics, GET /api/accounts, PUT /api/accounts/{account_id}, POST /api/opportunities/quote, GET /api/cycles, POST /api/cycles, POST /api/cycles/{cycle_id}/edit-buy-plan, POST /api/cycles/{cycle_id}/partial-fill, POST /api/cycles/{cycle_id}/manual-buy, POST /api/cycles/{cycle_id}/reconcile-buy, POST /api/cycles/{cycle_id}/skip, POST /api/cycles/{cycle_id}/sell, POST /api/cycles/{cycle_id}/close, POST /api/cycles/{cycle_id}/edit-closed, POST /api/cycles/{cycle_id}/adjust-cost, GET /api/status, GET /api/refresh, POST /api/refresh.

Moduł Ładowni udostępnia również `GET /api/inventory`, `POST /api/inventory/upsert`, `POST /api/inventory/sell` i `POST /api/inventory/undo-sale`.

Wszystkie endpointy są dostępne tylko klientom, których adres źródłowy należy do tailnetu.


### Skarbiec Skippy'ego — analityka zrealizowanych cykli

Zakładka korzysta z `GET /api/analytics` z parametrami `period=7d|30d|90d|all` (domyślnie `30d`) oraz `account_id=all|main|alt1|alt2`. Endpoint czyta tabelę `helm_cycles` z `HELM_JOURNAL_DB_PATH` w trybie SQLite `mode=ro`; konto i filtry nie zmieniają zapisu danych. W tym repozytorium ledger cykli znajduje się w bazie dziennika, a nie w `HELM_DB_PATH`, który przechowuje konta oraz snapshoty skanów.

Statusy zamknięte to `CLOSED_FULL` i `CLOSED_PARTIAL`. Do rzeczywistego PnL wchodzą wyłącznie rekordy z nie-null `actual_received_net_gp` i nie-null `cogs_gp`; `cogs_gp="0"` jest prawidłową, znaną wartością. `actual_cost_gp` opisuje koszt nabycia i nie jest fallbackiem dla COGS. Rekordy bez COGS, ale ze znanym wpływem netto, pozostają widoczne w wpływach i są zliczane jako `uncosted_cycles_count`; nie wchodzą do PnL, ROI, win rate ani GP / slot-hour. Rekordy bez znanego wpływu trafiają do `missing_proceeds_count`. `ACTIVE` i `SKIPPED` pozostają poza realizowanymi KPI.

Metryka GP / slot-hour zachowuje `slot_hours=NULL` jako brak danych. Do licznika i mianownika trafiają te same kosztowane cykle, których czas nie jest `NULL`; zysk cyklu bez czasu nie jest doliczany do tej metryki, ale pozostaje w pozostałych KPI PnL/ROI. Znane `slot_hours=0` jest prawidłową, kwalifikującą się wartością: cykl zwiększa licznik cykli z dostępnym czasem i wnosi swój zysk do licznika GP/slot-hour, dodając zero do sumy czasu. Gdy łączna suma czasu nie jest dodatnia, wskaźnik pozostaje nieokreślony (`null`), nawet jeśli próba jest kompletna. API ujawnia `slot_hours_eligible_cycles_count`, `slot_hours_missing_cycles_count` i `gp_per_slot_hour_sample_complete` dla agregatu, źródła, konta i przedmiotu. Dashboard rozróżnia brak próby, próbę niekompletną oraz kompletną próbę bez dodatniego mianownika; przy brakujących czasach pokazuje liczbę wyłączonych cykli.

Wszystkie obliczenia finansowe endpointu wykonuje przy użyciu `Decimal`. `total_net_proceeds_gp` obejmuje wszystkie znane faktyczne wpływy `actual_received_net_gp`. Historyczne `total_revenue_gp` zachowuje dotychczasową semantykę costed-only i jest równoważne `costed_net_proceeds_gp`; nowa suma nie zmienia po cichu istniejącego pola. `uncosted_net_proceeds_gp` pokazuje wpływy z cykli bez COGS, a suma obu populacji uzgadnia się z `total_net_proceeds_gp`. `total_net_profit_gp`, `total_cost_gp`, ROI, win rate, GP / slot-hour, średni czas cyklu i forecast accuracy są liczone wyłącznie dla cykli kosztowanych. `closed_count` zachowuje dotychczasową semantykę liczby kosztowanych cykli; `total_closed_count` liczy wszystkie zamknięte cykle. Coverage po liczbie cykli i po wpływach używa jawnych mianowników i zwraca null przy zerowym mianowniku. `operational_counts.forecast_only_count` pozostaje aliasem zgodności dla `uncosted_cycles_count`.

`daily_net_gp` i `cumulative_net_gp` nadal oznaczają PnL cykli kosztowanych. Osobne pola `daily_net_proceeds_gp`, `cumulative_net_proceeds_gp`, `daily_uncosted_net_proceeds_gp` i `cumulative_uncosted_net_proceeds_gp` pokazują wpływy niezależnie od COGS. Analogiczne sumy i liczniki kompletności są dostępne w `by_source`, `by_account` i `top_items`. `actual_received_net_gp` oznacza wpływ netto/proceeds w grze, nie księgowy przychód IFRS. `weighted_roi_pct` oznacza łączny zysk netto z cykli o dodatnim COGS podzielony przez ich łączny COGS. Cykle z potwierdzonym `cogs_gp=0` pozostają w PnL i coverage, ale są wyłączone z licznika i mianownika ROI; liczą się w `zero_cogs_cycles_count`, a cykle kwalifikujące się do ROI w `roi_eligible_cycles_count`. `forecast_accuracy_pct` pozostaje ilorazem łącznego zysku zrealizowanego i prognozowanego, a nie klasyczną miarą błędu procentowego.

Frontend renderuje wykresy jako lokalne elementy inline SVG. Nie używa bibliotek, CDN ani zewnętrznych żądań przeglądarki. Wartości w warstwie API są serializowane jako tekst dziesiętny; konwersja do liczb JavaScript służy wyłącznie obliczeniu współrzędnych pikseli wykresu. Pomiar RSS i odbiór limitu poniżej 60 MB nadal wymagają weryfikacji na docelowym VPS.

## Ręczne odświeżenie skanów

Przycisk odświeżenia uruchamia istniejące programy CLI jako procesy potomne:

1. run_crafting_alert.py --helm-store --skip-discord wykonuje pobranie ksiąg i wycenę w tym samym procesie. Każda partia jest oceniana natychmiast po pobraniu, zanim rozpocznie się kolejna.
2. market_flipper.py scan --helm-store wykonuje swój dotychczasowy skan GET-only i używa tej samej bazy limitera.

Wywołania są sekwencyjne. Wspólny limiter nadal kontroluje 45 żądań na 60 sekund, pacing 1.35 s ±10% i mechanizm single-flight cache; granice partii nie resetują żadnego z tych mechanizmów. Każda receptura trafia do partii wraz z pełnym zestawem węzłów DAG wymaganych przez ścieżki direct/expanded. Wycena ponownie odrzuca księgi starsze niż 180 s lub pozbawione wiarygodnego znacznika czasu. Panel odrzuca równoległy drugi przebieg kodem HTTP 409. Nie wprowadzono dodatkowych endpointów API gry ani logiki automatycznego handlu. Wyniki skanów i szczegółowe metryki partii są zapisywane do osobnej bazy helm.sqlite. `--skip-discord` wyłącza wyłącznie webhook; nie pomija pobierania, wyceny ani zapisu. Normalne przebiegi CLI (cron/systemd) zapisują wyniki pasywnie, gdy w środowisku ustawiono HELM_DB_PATH; flaga --helm-store wymusza zapis dla ręcznego przebiegu. Zapis jest lokalny i nie dodaje żadnego żądania HTTP. Istniejące CLI zachowują samodzielność i działają bez konfiguracji HELM.

## Ledger — interpretacja finansowa

W ledgerze HELM kwoty są przechowywane jako tekstowe wartości Decimal, a obliczenia finansowe używają `Decimal`. `predicted_cost_gp` pozostaje prognozą. `actual_cost_gp` jest agregatem kosztu nabycia BUY, natomiast `cogs_gp` jest kosztem przypisanym do sprzedanej ilości; koszt niesprzedanego zapasu nie jest automatycznie kosztem sprzedaży. `"0"` jest znaną wartością; `null` oznacza brak wartości, a `cost_source=UNKNOWN` oznacza brak dowodu pochodzenia kosztu, nawet jeśli historyczny agregat `actual_cost_gp` jest nie-null.

### Pochodzenie i zapis BUY

HELM Ledger używa wersjonowanego schematu HELM v7. `helm_cycles.cost_source` przechowuje jedno z jawnych źródeł: `FLIPPER_BUY_FILLS`, `CRAFTING_BUY_TRANCHES`, `MANUAL_BUY`, `MIXED` albo `UNKNOWN`. Historyczne źródło nie jest wyprowadzane z samego `actual_cost_gp` ani z wartości `filled_quantity`.

Dla zwykłego Flippera każde BUY jest osobnym, append-only zdarzeniem w `helm_flipper_buy_fills`. Zwykły partial fill zapisuje `OBSERVED_FILL`; ręczny BUY przez `POST /api/cycles/{cycle_id}/manual-buy` zapisuje `MANUAL_ENTRY` i wymaga dodatniej ilości, nieujemnego decimal string kosztu (jawne zero jest prawidłowe), czasu zdarzenia ISO-8601 z offsetem, uzasadnienia i klucza idempotencji. Insert zdarzenia oraz aktualizacja agregatów `filled_quantity`, `actual_cost_gp` i `cost_source` są wykonywane atomowo w `BEGIN IMMEDIATE` z compare-and-swap. Identyczny retry jest no-op; ponowne użycie klucza z innym payloadem jest konfliktem.

Crafting nadal zapisuje osobne transze składników w `helm_buy_tranches`; nie są one kopiowane do tabeli Flippera. Migracja v4 rozdziela czas zdarzenia `bought_at` od czasu rejestracji `recorded_at`. Stare `bought_at` nie dowodzi rzeczywistego czasu zakupu, dlatego migracja przenosi je do `recorded_at`, a nowe `bought_at` pozostawia jako SQL `NULL`.

### Uzgadnianie historii i zamknięcie cyklu

`POST /api/cycles/{cycle_id}/reconcile-buy` jest jawną operacją operatora dla historycznych cykli z `cost_source=UNKNOWN`. Każdy wpis wymaga ilości, kosztu, uzasadnienia, źródła dowodu i klucza idempotencji; czas zdarzenia jest opcjonalny i pozostaje `NULL`, jeśli nie jest znany. Flipper zapisuje zdarzenia `LEGACY_RECONCILIATION`; Crafting zapisuje transze przypisane do konkretnego składnika z proweniencją `LEGACY_RECONCILIATION`.

Reconcile częściowy (`complete=false`) dopisuje dowody, ale nie promuje `cost_source` i nie odblokowuje zamknięcia. Finalizacja (`complete=true`) jest dozwolona dopiero po uzgodnieniu ilości oraz sum Decimal z historycznymi agregatami; dla Craftingu ilości składników muszą również wspierać zarejestrowaną liczbę wyprodukowanych craftów. Przy zamkniętym cyklu istniejący `actual_cost_gp` musi już być zapisany i zgodny z ledgerem; reconcile nie przelicza historycznego PnL. Identyczny retry nie tworzy duplikatu, a zmieniony payload pod tym samym kluczem powoduje konflikt.

Zamknięcie cyklu korzysta wyłącznie z potwierdzonego ledgeru Flippera albo kompletnego ledgeru transz Craftingu. `actual_cost_gp` przesłany w `POST /api/cycles/{cycle_id}/close` jest opcjonalną asercją: jeśli różni się od sumy ledgeru, API zwraca HTTP 422 i wycofuje transakcję. Brak ledgeru, niekompletna proweniencja lub `cost_source=UNKNOWN` również blokują zamknięcie. Koszt prognozowany nigdy nie zastępuje kosztu rzeczywistego.

### Ponowne otwieranie i korekty zamkniętych cykli

`POST /api/cycles/{cycle_id}/reopen` ponownie otwiera wyłącznie cykle
`CLOSED_FULL` i `CLOSED_PARTIAL`. Operacja zachowuje niezmienne zdarzenia
BUY/SELL, dotychczasowe ilości i wpływy, przełącza cykl do fazy BUY, resetuje
cel SELL oraz czyści pochodne metryki zamknięcia. Status ACTIVE ponownie
rezerwuje slot. Nowe zakupy i sprzedaże dopisują się do istniejących historii,
a wpływy netto są sumowane. Każde otwarcie pozostawia append-only wpis w
`helm_cycle_reopen_events`; poprzednie okresy zamknięcia nie są zaliczane do
czasu zajęcia slotów.

Cykle z wpisami `helm_cost_adjustments` pozostają zablokowane dla ponownego
otwarcia, ponieważ snapshoty korekt odnoszą się do konkretnego zamkniętego
stanu. `SKIPPED` również pozostaje stanem terminalnym.

### Korekty kosztu zamkniętych cykli

`POST /api/cycles/{cycle_id}/adjust-cost` dopisuje korektę całego cyklu do append-only tabeli `helm_cost_adjustments`. Każdy wpis przechowuje old/new/delta kosztu i COGS, reason, source, identyfikator operacji oraz snapshot `expected_state`. Zapis audytu i aktualizacja projekcji cyklu są atomowe; identyczny retry jest no-op, a zmieniony payload pod tym samym kluczem powoduje HTTP 409.

`POST /api/cycles/{cycle_id}/edit-closed` zachowuje edycję pól pozakosztowych także po korektach. Zmiana `sold_quantity` przelicza COGS z potwierdzonego źródłowego BUY oraz sumy delt korekt, według aktualnego udziału sprzedanego outputu. `filled_quantity` pozostaje zakotwiczone w niezmiennym ledgerze BUY. Bezpośrednia zmiana lub wyczyszczenie `actual_cost_gp` przez ten endpoint jest blokowane (HTTP 409); koszt zmienia wyłącznie `adjust-cost`. Uszkodzony łańcuch korekt, niezgodny snapshot lub projekcja COGS blokują edycję fail-closed. Przejście do `SKIPPED` czyści metryki realizacji, ale zachowuje efektywny koszt i historię korekt; powrót do statusu realizowanego odbudowuje COGS z ledgeru.

Manual BUY, reconcile i korekta kosztu są operacjami API; dokument HTML dashboardu nie zawiera dedykowanego formularza dla tych tras. UI informuje operatora o blokadzie zamknięcia, gdy koszt ma źródło UNKNOWN lub ledger jest niekompletny.

Snapshot pojedynczej księgi nie jest gwarancją wypełnienia oferty, pozycji FIFO, ETA ani prawdopodobieństwa realizacji.
## RAM i zależności

Proces jest jednokrotny (jeden worker), bez front-endowego bundlera i bez importowania Matplotlib do ścieżki serwera. Limit poniżej 60 MB jest celem projektowym, a nie potwierdzonym pomiarem na docelowym VPS. Należy zmierzyć RSS po wdrożeniu; do tego czasu nie deklarujemy spełnienia budżetu RAM.

## Znane luki telemetryczne — plan Etapu 0

- `market_history_status()` i `tools/helm_inventory.py::percentiles()` korzystają ze wspólnego `connect_read_only()`, który buduje URI przez `Path.as_uri()`, nie tworzy pliku i zamyka połączenia po odczycie.
- Błędy odczytu historii są odróżniane od braku próbek: telemetryka zwraca bezpieczny typ/kod błędu SQLite bez ścieżki pliku, a Ładownia otrzymuje `HISTORY_UNAVAILABLE` i nie generuje rekomendacji sprzedaży zależnych od percentyli.
- Poprawka jest przygotowana w gałęzi `fix/issue-113-readonly-history-telemetry`; do czasu read-only weryfikacji VPS nie można potwierdzić, czy produkcyjny błąd wynika z WAL/sidecarów, praw dostępu czy konfiguracji ścieżki. Nie używać `immutable=1` ani nie modyfikować produkcyjnych plików `-wal` / `-shm`.
- Jeśli historia jest w WAL, SQLite wymaga dostępnych plików `-wal` / `-shm` albo możliwości ich utworzenia (względnie trybu immutable); sandbox `ReadOnlyPaths` może więc powodować błąd mimo poprawnego `mode=ro`. Najpierw trzeba potwierdzić journal mode, obecność i prawa plików sidecar oraz dokładny wyjątek.
- `systemd_unit_status()` pobiera obecnie wyłącznie `ActiveState` jednostek z `HELM_SYSTEMD_UNITS`. Dla okresowego `Type=oneshot` `inactive` pomiędzy uruchomieniami nie jest samo w sobie awarią; obecna warstwa nie odczytuje powiązanego timera ani wyniku ostatniego wykonania.

Konkretny plan diagnostyki i kryteria rozróżnienia `WAITING / OK` od `FAILED` są w [docs/HELM_TELEMETRY_REMEDIATION_PLAN.md](helm-telemetry-remediation-plan.md). Opis jest analizą, nie zmianą kodu aplikacji ani potwierdzeniem stanu VPS.

## Testy

Testy HELM korzystają z FastAPI TestClient, adresu klienta z puli Tailscale oraz tymczasowych baz SQLite. Testy nie używają aktywnego cache, API gry, prawdziwych webhooków, prywatnego IP ani produkcyjnych DB.


## Standard UX/UI dla HELM (mobile first)

Ten standard dotyczy wszystkich sześciu widoków: Okazje & sizing, Ledger cykli, Status & telemetry, Konta & budżety, Skarbiec Skippy'ego oraz Ładownia. Każda zmiana interfejsu powinna zachować istniejące identyfikatory DOM, selektory używane przez testy i kontrakty API.

### 1. Ergonomia mobilna i prawo Fittsa

- Widok bazowy testujemy przy szerokości viewportu **360 px**, a następnie 390 px i 412 px. Dokument nie może powodować poziomego przewijania całego viewportu; zawartość tabel ma przechodzić w układ kart, a filtry i nawigacja mogą się zawijać.
- Główne przyciski, akcje kart, nawigacja, filtry i kontrolki rozwijania mają cel dotykowy co najmniej **44 × 44 px**. Odstęp między sąsiadującymi akcjami wynosi co najmniej **8 px**.
- Akcje destrukcyjne lub finansowo istotne (sprzedaż, cofnięcie, zamknięcie cyklu) muszą być wizualnie odseparowane od akcji pomocniczych; nie wolno opierać bezpieczeństwa wyłącznie na kolorze.
- Formularze mobilne układają etykiety nad polami, nie mogą wymuszać stałej szerokości ani ściskać wartości liczbowych. Kwoty zachowują jednostkę GP, polski separator dziesiętny i grupowanie tysięcy.

### 2. Heurystyki Nielsena i język operatorski

- Każde żądanie z opóźnieniem pokazuje czytelny stan: trwa, zakończono, brak danych lub błąd. Komunikaty powinny wskazywać następny bezpieczny krok.
- Używamy spójnych polskich nazw działań i metryk. Stan aktywny, ostrzeżenie, błąd i brak danych muszą być rozróżnialne tekstem lub ikoną, nie tylko barwą.
- **`n/d` nie oznacza zera.** Brak próbki, niedostępna księga lub błąd odczytu pozostają jawnie nieznane; prawidłowe zero jest prezentowane jako `0`. Jednostki i kontekst liczb są widoczne przy wartości.
- Przyciski zablokowane muszą wyjaśniać przyczynę. Akcja podstawowa ma jeden, spójny styl; pomocnicza i destrukcyjna nie konkurują z nią wizualnie.

### 3. Hierarchia wizualna i prawo Millera

- Długie widoki grupujemy w krótkie, nazwane sekcje. Formularze Ledgeru dzielimy na logiczne grupy, a szczegóły i noty pozostają zwijane, dopóki operator ich nie otworzy.
- Karty okazji eksponują najpierw przedmiot, rentowną ilość, kapitał i zysk. Szczegóły receptury, zakupów i wyceny nie powinny wypierać podstawowej decyzji z pierwszego ekranu.
- Tabele o wielu kolumnach zmieniają się na wąskim ekranie w czytelne wiersze-karty z etykietami pól. Nie maskujemy przepełnienia przez obcinanie kwot lub jednostek.
- Zachowujemy ustaloną semantykę kategorii Crafting/Flipper, hierarchię przycisków i format liczb pomiędzy zakładkami.

### 4. WCAG w ciemnym motywie i odporność na polling

- Zwykły tekst utrzymuje kontrast co najmniej **4,5:1** względem tła, a duży tekst co najmniej **3:1**. Wartości `--muted` i `--dim` sprawdzamy na tle `--surface` oraz `--surface-elevated`; fokus klawiatury ma widoczny obrys.
- Wszystkie interaktywne elementy obsługują `:focus-visible`, a animacje respektują `prefers-reduced-motion`.
- Polling dashboardu co **15 sekund** nie może zastępować elementu zawierającego aktywny fokus (`input`, `select`, `textarea`, `button`, `summary` oraz kontrolki z `tabindex` innym niż `-1`) ani czyścić niezapisanych draftów. Poza formularzem można odświeżać dane, ale rozwinięte akordeony, zaznaczenia i przewinięcie nie mogą znikać bez działania operatora.
- Renderer powinien pomijać niezmieniony payload, zamiast bez potrzeby przebudowywać cały DOM. Sygnatura Skarbca obejmuje payload oraz aktywne filtry okresu i konta, więc zmiana filtra wymusza świeży render także przy identycznej odpowiedzi API. Błąd ładowania Skarbca lub Kont unieważnia odpowiednią sygnaturę, aby kolejna próba mogła odtworzyć widok.
- Regresje dotyczące fokusu, draftów, rozwiniętych szczegółów, stref dotyku i wąskich tabel pokrywamy testami DOM.

Standard jest częścią przeglądu każdego PR zmieniającego HELM. Nie upoważnia do zmiany obliczeń, semantyki API, danych księgowych ani konfiguracji produkcyjnej.


## Polityka precyzji Decimal i uzgadnianie kosztu

- Kwoty GP pozostają decimal stringami w API i tekstowymi wartościami Decimal w ledgerze. Parsowanie Decimal(str(value)) zachowuje cyfry dostarczone w stringu; pola pieniężne nie przechodzą przez float w krytycznej ścieżce HELM.
- Nie ustalono potwierdzonego przez upstream najmniejszego quantum GP. HELM nie wykonuje więc kwantyzacji kwot GP do dwóch miejsc ani do całych GP. Moduły journal/Dashboard korzystają z kontekstu Decimal 28 cyfr znaczących i ROUND_HALF_EVEN; crafting_arbitrage.py jawnie ustawia te same wartości. To kontekst obliczeniowy, nie reguła walutowa.
- Dla Flippera COGS jest proporcją potwierdzonego kosztu BUY i sprzedanej ilości. Pozostały koszt inventory jest wyliczany jako koszt źródłowy minus sprzedany COGS. Dla Craftingu koszt zużytych składników jest wyliczany z faktycznych transz i wyprodukowanej ilości, a następnie dzielony na sprzedany i pozostały output. Przy pełnej sprzedaży alokacja zwraca dokładnie koszt źródłowy/zużyty, bez operacji mnożenia i dzielenia, które mogłyby zmienić ostatnie cyfry. Testy kontrolują uzgodnienie sum bez wymuszania arbitralnej skali.
- Transze helm_buy_tranches są niezmiennym dowodem źródłowych zakupów. D3 zastąpił wcześniejszą koncepcję mutowania/reskalowania transz ledgerem append-only helm_cost_adjustments; korekty aktualizują projekcję kosztu i COGS, nie historię BUY.
- Dwa miejsca po przecinku w KPI procentowych, GP/slot-hour i formatterze UI są prezentacją. Podatek Crafting używa odrębnej reguły ROUND_HALF_UP do całych GP; jej ujednolicenie pozostaje poza zakresem #173 (Issue #153).
- Szczegółowa macierz 40 wymagań integracyjnych #173 oraz mapowanie do testów znajduje się w [raporcie regresji Issue #173](../reports/2026-12-06-helm-issue-173-regression-matrix.md).
