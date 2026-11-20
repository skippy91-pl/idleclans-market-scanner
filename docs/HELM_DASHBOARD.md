# HELM — prywatny dashboard IdleClans

HELM jest lekkim, jednoprocesowym panelem FastAPI z jednym dokumentem HTML/CSS/JS. Nie używa Node.js, npm ani zewnętrznych CDN. Czyta wyłącznie lokalne wyniki skanerów i bazy SQLite projektu. Otwarcie strony, odczyt widoków i polling co 15 sekund nie odpytują API gry.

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

Jednostka systemd czyta opcjonalny plik /etc/idleclans/helm.env. Umieść w nim tylko konfigurację, nigdy wartości webhooków:

    HELM_BIND_HOST=<adres_IP_Tailscale_serwera>
    HELM_PORT=8080
    HELM_BASE_URL=http://<adres_IP_Tailscale_serwera>:8080
    HELM_DB_PATH=/var/lib/idleclans/helm.sqlite
    HELM_JOURNAL_DB_PATH=/home/ubuntu/.idleclans-market-flipper/market_flipper.db
    IDLECLANS_CACHE_DB=/var/lib/idleclans/cache.sqlite
    MARKET_HISTORY_DB_PATH=/opt/idleclans-market-scanner/market_history.db
    HELM_SKIP_AFTER_HOURS=48
    HELM_SYSTEMD_UNITS=<lista_nazw_jednostek_oddzielona_przecinkami>

Budżety kont i liczba wolnych slotów są zapisywane lokalnie w tabeli helm_accounts; wartości początkowe slotów to 6 + 3 + 3. Budżety startują od zera i muszą być uzupełnione ręcznie. API gry nie udostępnia salda portfela konta.

Aby bieżące, zaplanowane przebiegi Crafting Alert i Market Flipper zapisywały wyniki pasywnie, dodaj `HELM_DB_PATH=/var/lib/idleclans/helm.sqlite` także do środowiska tych skryptów (np. repozytoryjnego `.env` albo ich już istniejącego `EnvironmentFile`). Sama zmienna w pliku `helm.env` jednostki HELM dotyczy procesu dashboardu i jego ręcznie uruchamianych procesów potomnych; nie zmienia środowiska oddzielnych usług cron/systemd. Użytkownik wykonujący skan musi mieć prawo zapisu do katalogu bazy.

## Uruchomienie ręczne

Po zainstalowaniu zależności projektu w jego środowisku wirtualnym:

    python -m tools.helm_dashboard_server

Bez Tailscale lub poprawnego HELM_BIND_HOST serwer nie wystartuje. Domyślny port to 8080. Nie uruchamiać z --host 0.0.0.0.

## Jednostka systemd

Plik wdrożeniowy to deploy/helm-dashboard.service. Oczekuje checkoutu w /opt/idleclans-market-scanner, środowiska w .venv i użytkownika systemowego ubuntu. Instalacja jednostki, restart serwera i konfiguracja hosta pozostają odrębną czynnością operatora. Ten etap nie zmienia UFW, Oracle Security List, cron ani istniejących jednostek.

## Widoki i API

- **Okazje & sizing:** ostatni zapisany Crafting TOP-5 i Market Flipper. C-lite używa przechowanych poziomów księgi, Decimal, budżetu konta i wartości sellTaxPercentage. `max_qty` oznacza największą ilość mieszczącą się jednocześnie w budżecie i widocznej głębokości, natomiast `optimal_qty` wybiera ilość z najwyższym ściśle dodatnim zyskiem netto po podatku. Dla Market Flipper optimum jest szukane na granicach poziomów ASK/BID (funkcja zysku jest odcinkami liniowa); dla Craftingu każda dopuszczalna wielkość jest ponownie wyceniana przez `evaluate_depth_path`. Karta pokazuje kapitał i zysk dla optimum, zachowując maksymalną ilość i zysk przy maksymalnej ilości jako kontekst. Gdy żadna ilość nie daje zysku netto `> 0`, `optimal_qty=0`, a rezerwacja jest wyłączona. Brak głębokości nie jest zamieniany w zero-płynność ani prognozę fillu.
- **Ledger cykli:** ręczne utworzenie cyklu i ręczne zamknięcie przez faktyczny wpływ GP netto, faktyczny koszt zakupu GP (`actual_cost_gp`) oraz status FULL/PARTIAL. Pole kosztu domyślnie przyjmuje zachowany koszt prognozowany (`predicted_cost_gp`), a operator zmienia je tylko przy odchyleniu ceny zakupu. Czas slotów uwzględnia liczbę zarezerwowanych slotów. Cykl starszy niż HELM_SKIP_AFTER_HOURS bez zamknięcia otrzymuje status SKIPPED i nie trafia do statystyk realizacji.
- **Status & telemetry:** liczba żądań w ostatnich 60 sekundach z tabeli wspólnego limitera, liczba ksiąg cache, aktywne lease, liczniki przebiegów zapisane przy skanie i read-only metadane market_history.db. Nazwy jednostek systemd pochodzą wyłącznie z HELM_SYSTEMD_UNITS.
- **Konta & budżety:** edycja lokalnego budżetu GP i bieżącej liczby wolnych slotów.

Endpointy wewnętrzne: GET /, GET /api/dashboard, GET /api/analytics, GET /api/accounts, PUT /api/accounts/{account_id}, GET /api/cycles, POST /api/cycles, POST /api/cycles/{cycle_id}/close, GET /api/status, GET /api/refresh, POST /api/refresh.

Wszystkie endpointy są dostępne tylko klientom, których adres źródłowy należy do tailnetu.


### Skarbiec Skippy'ego — analityka zrealizowanych cykli

Zakładka korzysta z `GET /api/analytics` z parametrami `period=7d|30d|90d|all` (domyślnie `30d`) oraz `account_id=all|main|alt1|alt2`. Endpoint czyta tabelę `helm_cycles` z `HELM_JOURNAL_DB_PATH` w trybie SQLite `mode=ro`; konto i filtry nie zmieniają zapisu danych. W tym repozytorium ledger cykli znajduje się w bazie dziennika, a nie w `HELM_DB_PATH`, który przechowuje konta oraz snapshoty skanów.

Statusy zamknięte to `CLOSED_FULL` i `CLOSED_PARTIAL`. Oba wchodzą do zrealizowanego PnL i są grupowane według `closed_at`. `ACTIVE` oraz `SKIPPED` nie wpływają na wynik, ale ich liczniki są zwracane osobno w `operational_counts`. Nieznane lub brakujące kwoty nie są zastępowane zerami: niekompletny rekord zamknięcia bez `actual_received_net_gp` jest pomijany w agregacji finansowej.

Wszystkie sumy, ROI, GP / slot-hour, dokładność prognozy i średnie finansowe endpoint liczy przy użyciu `Decimal`. Podstawą kosztu jest `actual_cost_gp`; dla historycznych cykli, w których ta kolumna pozostała `NULL` po migracji addytywnej, zachowany koszt `predicted_cost_gp` jest używany zgodnie z dotychczasową semantyką ledgeru. Przychód to zapisany faktyczny wpływ netto `actual_received_net_gp`, a prognoza to `predicted_profit_gp`. `weighted_roi_pct` oznacza łączny zysk netto podzielony przez łączny koszt; `forecast_accuracy_pct` jest ilorazem łącznego zysku zrealizowanego i prognozowanego, a nie klasyczną miarą błędu procentowego.

Frontend renderuje wykresy jako lokalne elementy inline SVG. Nie używa bibliotek, CDN ani zewnętrznych żądań przeglądarki. Wartości w warstwie API są serializowane jako tekst dziesiętny; konwersja do liczb JavaScript służy wyłącznie obliczeniu współrzędnych pikseli wykresu. Pomiar RSS i odbiór limitu poniżej 60 MB nadal wymagają weryfikacji na docelowym VPS.

## Ręczne odświeżenie skanów

Przycisk odświeżenia uruchamia istniejące programy CLI jako procesy potomne:

1. fetch_crafting_snapshot.py zapisuje snapshot tymczasowy, korzystając ze wspólnego cache.sqlite i globalnego limitera.
2. run_crafting_alert.py --skip-fetch --dry-run --helm-store wylicza TOP-5 ze snapshotu bez ponownego pobrania i bez Discord POST.
3. market_flipper.py scan --helm-store wykonuje swój dotychczasowy skan GET-only i używa tej samej bazy limitera.

Wywołania są sekwencyjne. Wspólny limiter nadal kontroluje 45 żądań na 60 sekund i mechanizm single-flight cache. Panel odrzuca równoległy drugi przebieg kodem HTTP 409. Nie wprowadzono dodatkowych endpointów API gry ani logiki automatycznego handlu. Wyniki skanów są zapisywane do osobnej bazy helm.sqlite. Normalne przebiegi CLI (cron/systemd) zapisują wyniki pasywnie, gdy w środowisku ustawiono HELM_DB_PATH; flaga --helm-store wymusza zapis dla ręcznego przebiegu. Zapis jest lokalny i nie dodaje żadnego żądania HTTP. Istniejące CLI zachowują samodzielność i działają bez konfiguracji HELM.

## Ledger — interpretacja finansowa

W ledgerze HELM pieniądze są przechowywane jako tekstowe wartości Decimal i wszystkie obliczenia są wykonywane na Decimal. `predicted_cost_gp` zachowuje koszt prognozowany zapisany przy przyjęciu okazji. Przy zamknięciu formularz przekazuje faktyczny wpływ netto oraz `actual_cost_gp`; pole kosztu jest wstępnie wypełnione prognozą, a pominięcie go w starszym kliencie API również oznacza użycie prognozy. `realized_profit_gp`, ROI i GP/slot-hour są liczone względem `actual_cost_gp`, natomiast odchylenie prognozy nadal porównuje zysk zrealizowany z pierwotnym `predicted_profit_gp`.

Przy starcie HELM `init_helm_ledger()` dodaje kolumnę `actual_cost_gp` przez `ALTER TABLE`, jeśli nie istnieje. Migracja jest addytywna i nie przelicza ani nie uzupełnia historycznych cykli: starsze zamknięte rekordy zachowują dotychczasowe wyniki, a `actual_cost_gp` pozostaje dla nich `NULL` (UI oznacza je jako rozliczone według prognozy). Tabela `helm_cycles` znajduje się w bazie wskazanej przez `HELM_JOURNAL_DB_PATH` (domyślnie `~/.idleclans-market-flipper/market_flipper.db`); `helm.sqlite` przechowuje konta i wyniki skanów. Stary dziennik ofert Market Flipper pozostaje bez zmian.

Snapshot pojedynczej księgi nie jest gwarancją wypełnienia oferty, pozycji FIFO, ETA ani prawdopodobieństwa realizacji.

## RAM i zależności

Proces jest jednokrotny (jeden worker), bez front-endowego bundlera i bez importowania Matplotlib do ścieżki serwera. Limit poniżej 60 MB jest celem projektowym, a nie potwierdzonym pomiarem na docelowym VPS. Należy zmierzyć RSS po wdrożeniu; do tego czasu nie deklarujemy spełnienia budżetu RAM.

## Testy

Testy HELM korzystają z FastAPI TestClient, adresu klienta z puli Tailscale oraz tymczasowych baz SQLite. Testy nie używają aktywnego cache, API gry, prawdziwych webhooków, prywatnego IP ani produkcyjnych DB.
