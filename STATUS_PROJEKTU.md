# Status projektu — IdleClans Market Suite

> **FEATURE FREEZE — aktywny od 2026-11-24.** Wstrzymujemy inicjowanie i implementację nowych modułów funkcjonalnych do czasu pełnej stabilizacji, zakończenia testów integracyjnych i potwierdzenia działania istniejących usług w produkcji. Dozwolone są wyłącznie `fix/*` (błędy, telemetria, połączenia read-only), `test/*` (integracja cross-module) i `docs/*` (synchronizacja dokumentacji).

**Stan na:** 2026-12-12  
**Snapshot GitHub:** weryfikacja 2026-12-12 po scaleniu PR #255 i #256. `main` wskazywał SHA `5a6de91a25112b1cc2d0152e2cc96ae6b4a2b432`. PR #255 i #256 przeszły wymagane testy na HEAD-ach `81f8e2917be12a01ed51b07b6f4cb074907e1c51` (CI #1367) oraz `e6854e1f04b228d18c95cdd9bbfb4c11ba25cb19` (CI #1366). Operacyjne joby deploy/SSH/audytów produkcyjnych pominięto; CI dla nowego SHA main i stan produkcji nie są potwierdzone.

**Aktualny stan GitHub:** [gałąź main](https://github.com/skippy91-pl/idleclans-market-scanner/commits/main), [otwarte Issues](https://github.com/skippy91-pl/idleclans-market-scanner/issues?q=is%3Aissue+is%3Aopen), [otwarte Pull Requesty](https://github.com/skippy91-pl/idleclans-market-scanner/pulls?q=is%3Apr+is%3Aopen). Linki są dynamiczne; poniższe szczegóły statusu repozytorium opisują migawkę z czasu weryfikacji.

**Ostatnie potwierdzone wdrożenie:** workflow #1340 po PR #249. PR #250–#256 scalono bez deployu; aktualny stan VPS, dashboardu i produkcyjnych baz pozostaje niezweryfikowany.

**HELM / VPS:** przy PR #255/#256 nie wykonywano SSH ani odczytu/zapisu produkcyjnych baz. Operacyjne joby CI #1366 i #1367 były pominięte.

**Źródło prawdy:** ten dokument opisuje migawkę projektu; aktualne stany Issues i PR pobieraj z dynamicznych widoków GitHub powyżej. Szczegóły interfejsów i zachowania skryptów znajdują się w [specyfikacji skryptów](docs/specs/script-specifications.md).

## 1. Bieżący stan repozytorium

| Element | Stan |
|---|---|
| Gałąź główna | `main` |
| Bazowy HEAD `main` w chwili weryfikacji | `5a6de91a25112b1cc2d0152e2cc96ae6b4a2b432` |
| Ostatnie scalone PR-y | #255 (Issue #238) i #256 (Issue #239) |
| Otwarty PR w chwili weryfikacji | Brak PR-ów z tej serii; sprawdź dynamiczny widok GitHub |
| Ostatnie potwierdzone CI PR | #1367 dla #255 i #1366 dla #256 — SUCCESS dla ich dokładnych HEAD-ów |
| Deploy / SSH / audyty produkcyjne w CI #1366–#1367 | SKIPPED |
| Bieżące Issues i PR | [dynamiczne Issues OPEN](https://github.com/skippy91-pl/idleclans-market-scanner/issues?q=is%3Aissue+is%3Aopen) · [dynamiczne PR OPEN](https://github.com/skippy91-pl/idleclans-market-scanner/pulls?q=is%3Apr+is%3Aopen) |
| Ograniczenie migawki | SHA i CI opisują stan przed scaleniem niniejszej dokumentacji; dynamiczne linki wskazują stan bieżący |

### Ostatnie scalenia

| PR | Zakres | Stan / commit |
|---|---|---|
| [#255](https://github.com/skippy91-pl/idleclans-market-scanner/pull/255) | Całkowite ilości w Journal ofert i migracja REAL→INTEGER; CI #1367 SUCCESS | Scalony; `5a6de91a25112b1cc2d0152e2cc96ae6b4a2b432` |
| [#256](https://github.com/skippy91-pl/idleclans-market-scanner/pull/256) | Test round-trip GP do granicy 2 mld; CI #1366 SUCCESS | Scalony; `2c039db685537d129381f71806b68c04799bb982` |
| [#224](https://github.com/skippy91-pl/idleclans-market-scanner/pull/224) | Diagnostyka wieku ksiąg i selekcji Crafting; CI #1268 SUCCESS | Scalony; `46cc51c05b6e84a21869a5e66152384cab9d360c` |
| [#225](https://github.com/skippy91-pl/idleclans-market-scanner/pull/225) | Równoległe runnery CI, stabilizacja Chromium, coverage i izolacja testów | Scalony; `595a811971bb263ee41f13b658802dd778a9d81d`; CI #1266 SUCCESS |
| [#228](https://github.com/skippy91-pl/idleclans-market-scanner/pull/228) | Telemetria per-book, przyczyny cache miss i deterministyczne testy długiego snapshotu | Scalony; `7736eb419dfb8ec2d6680910edabad3b612c18eb`; CI #1277 SUCCESS |
| [#230](https://github.com/skippy91-pl/idleclans-market-scanner/pull/230) | Priorytetyzacja pobierania ksiąg Crafting według marży | Scalony; `2858b6df7b7ef5b522244956ecbaaf871502ebb2` |
| [#231](https://github.com/skippy91-pl/idleclans-market-scanner/pull/231) | Ujednolicenie TTL cache składników z limitem świeżości 180 s | Scalony; `e881fb3cd2c26b809488c294dcf6ef102446a4fe`; CI #1286 SUCCESS |
| [#80](https://github.com/skippy91-pl/idleclans-market-scanner/pull/80) | Actionable TOP-5 Crafting Alert, wspólny szybki skan i cache WAL, limiter żądań | Scalony; `9c981d3096b693d105005d7f6dceaa35a4219ccf` |
| [#81](https://github.com/skippy91-pl/idleclans-market-scanner/pull/81) | Prywatny dashboard HELM, konta 6+3+3, ledger i telemetry | Scalony; `888a8413a6eee36cacb53f9bd007658935a46aad` |
| [#82](https://github.com/skippy91-pl/idleclans-market-scanner/pull/82) | Naprawa pipeline'u wdrożeniowego: pliki HELM, zależności runtime, rollback i synchronizacja jednostki | Scalony; `b7fcfee2a5503e35b91b26bc3c2e493b3f30507d` |
| [#83](https://github.com/skippy91-pl/idleclans-market-scanner/pull/83) | Rzeczywisty koszt zakupu w ledgerze, addytywna migracja SQLite, kolejność kart i telemetria czasu skanu | Scalony; `6d521dcd1b828217e914974710f79e60df470b6d` |
| [#84](https://github.com/skippy91-pl/idleclans-market-scanner/pull/84) | Dobór optymalnej, rentownej ilości dla kart okazji | Scalony; `499e941f0d34fa4772317d363af7426e820ef802` |
| [#85](https://github.com/skippy91-pl/idleclans-market-scanner/pull/85) | Zakładka Skarbiec Skippy'ego i endpoint analityki zamkniętych cykli | Scalony; `a440d03ee651eb88809d4bb5161b189e8dd29bc5` |
| [#86](https://github.com/skippy91-pl/idleclans-market-scanner/pull/86) | Optymalizacja C-lite przez granice głębokości rynku zamiast liniowego sweepu ilości | Scalony; `044301072ff4bfc6c05b706c306755631bd93aaf` |
| [#91](https://github.com/skippy91-pl/idleclans-market-scanner/pull/91) | Poprawny kierunek wyceny Flippera: zakup BID, sprzedaż ASK; wspólna wycena sizingu i tworzenia cyklu | Scalony; `4d06f8f14e460cb5321072efe841167dcca1f17a` |
| [#92](https://github.com/skippy91-pl/idleclans-market-scanner/pull/92) | Zachowanie formularza zamknięcia Ledger podczas pollingu; przywracanie draftu i czyszczenie po udanym POST | Scalony; `721d4cc2ff9c1d502a0f22c484e733541460ba2a` |
| [#93](https://github.com/skippy91-pl/idleclans-market-scanner/pull/93) | Ceny jednostkowe Buy/Sell, limit płynności pojedynczego cyklu i deduplikacja kafelków kont w Skarbcu | Scalony; `bd3b96f21bbe1f65b4284d5a561e7533317ed31f` |
| [#105](https://github.com/skippy91-pl/idleclans-market-scanner/pull/105) | Ładownia zapasów, advisor sprzedaży, izolowane tabele i interfejs mobile-first | Scalony; moduł jest na `main`; stan wdrożenia zależy od późniejszych runów |
| [#106](https://github.com/skippy91-pl/idleclans-market-scanner/pull/106) | Próba PR follow-up z nieaktualną historią gałęzi | Zamknięty bez merge; zastąpiony przez #107 |
| [#107](https://github.com/skippy91-pl/idleclans-market-scanner/pull/107) | Dopisanie `tools/helm_inventory.py` do walidacji, stage, backupu i instalacji deployu | Scalony; `a15dd71ed63ace138df4cde59d1aa262e9ee4139`; CI #796 SUCCESS |
| [#118](https://github.com/skippy91-pl/idleclans-market-scanner/pull/118) | Diagnostyka read-only `market_history.db` i fail-closed w Ładowni | Scalony; CI #818 SUCCESS |
| [#121](https://github.com/skippy91-pl/idleclans-market-scanner/pull/121) | Rejestracja issue #120 w Known Issues | Scalony; `df8caac2ee318a1b197ffe96727f50cf64a853a4` |
| [#122](https://github.com/skippy91-pl/idleclans-market-scanner/pull/122) | Wspólna ścieżka historii rynku w HELM/skanerach (issue #113) | Scalony; `2de8b7c8f4b90deb504a4345f015d89c2edd9204` |
| [#123](https://github.com/skippy91-pl/idleclans-market-scanner/pull/123) | Resolver `MARKET_HISTORY_DB_PATH` dla audytu i backupu SQLite Backup API w deployu | Scalony; `9cf45c6c9ef63f0c10439de98759ae92db486d43` |
| [#124](https://github.com/skippy91-pl/idleclans-market-scanner/pull/124) | Edycja rozliczeń zamkniętych cykli Ledger | Scalony; `c5a6919a7f510fc8a1f3dbde3a2708d379ae24b9` |
| [#125](https://github.com/skippy91-pl/idleclans-market-scanner/pull/125) | Fail-closed agregatów Target P75 i patience w Ładowni | Scalony; `f3f99c3e304f29ff80186f6692913ceff3c8e5e0` |
| [#126](https://github.com/skippy91-pl/idleclans-market-scanner/pull/126) | UX i walidacja edycji zamkniętych cykli Ledger | Scalony; `e0809dd34344876eca7d6f9b40b82cd49ef78508` |
| [#128](https://github.com/skippy91-pl/idleclans-market-scanner/pull/128) | Audyt mobilnego UI/UX dashboardu HELM | Scalony; `58fcdb92ad85ae8c6f8c6785ec63c9635b1cbc65` |
| [#129](https://github.com/skippy91-pl/idleclans-market-scanner/pull/129) | Follow-up edycji zamkniętych cykli Ledger | Scalony; `3ddf0a89fa4e1dbdcd7f923ed10ff9ff4ce239ca` |
| [#137](https://github.com/skippy91-pl/idleclans-market-scanner/pull/137) | Edycja ilości pozycji bezpośrednio na karcie Ładowni | Scalony; `36f40a22b50b762bcaf31009707d62685c705426` |
| [#138](https://github.com/skippy91-pl/idleclans-market-scanner/pull/138) | Audyt kontraktu HELM API/UI i dokumentacja techniczna/wizualna | Scalony; `d1418370370a6879105bb4cb681d2feb0404cf01` |
| [#139](https://github.com/skippy91-pl/idleclans-market-scanner/pull/139) | Stabilność pollingu, ochrona fokusu i cykl życia draftów | Scalony; `006e51d50c30772532e7222ee40f154427eff69f` |
| [#140](https://github.com/skippy91-pl/idleclans-market-scanner/pull/140) | Domykanie zasobów odświeżania, eliminacja ostrzeżeń pytest i normalizacja CRLF w testach DOM | Scalony; `b6eacbcc348b62a37de88c813a247e26907d4c2a` |
| [#141](https://github.com/skippy91-pl/idleclans-market-scanner/pull/141) | Zamykanie połączeń SQLite storage i Ładowni | Scalony; `18019053b1a178e5dd74e72e96b5c9b66e520d41` |
| [#142](https://github.com/skippy91-pl/idleclans-market-scanner/pull/142) | CAS dla przejścia cyklu BUY → SELL | Scalony; `0bdd805cb1b5ee1fa0704bceb8709f5c44076b50` |
| [#143](https://github.com/skippy91-pl/idleclans-market-scanner/pull/143) | Niezależność ekstrakcji DOM od końców linii | Zamknięty bez merge; normalizacja CRLF została uwzględniona w scalonym PR #140 |
| [#144](https://github.com/skippy91-pl/idleclans-market-scanner/pull/144) | Telemetria usług systemd oneshot i powiązanych timerów | Scalony; `51cea2efc6856b3f9cc9b35e42cfc47eb85d3be0` |
| [#145](https://github.com/skippy91-pl/idleclans-market-scanner/pull/145) | Bezpieczna korekta ilości aktywnego cyklu BUY z ochroną compare-and-swap | Scalony; `1c90622e34836743993b948f60ea87a7b30a4f07` |
| [#171](https://github.com/skippy91-pl/idleclans-market-scanner/pull/171) | Pakiet A / D1-D2: rozdzielenie kosztu prognozowanego i rzeczywistego, COGS oraz wpływów netto | Scalony; merge commit `26870ad369b7594a497de3733d6ff9e7cd6e6c23` |
| [#175](https://github.com/skippy91-pl/idleclans-market-scanner/pull/175) | Pakiet A2: hardening integralności finansowej HELM | Scalony; merge commit `bd301fa16e836be43a53589008c3c94a4abbdf2e` |
| [#179](https://github.com/skippy91-pl/idleclans-market-scanner/pull/179) | HELM D3 Stage 1: migracja `cost_source` i backfill legacy Craftingu | Scalony; `a13efd382c0594b3cc4e7dbf24def3d9d4624577` |
| [#180](https://github.com/skippy91-pl/idleclans-market-scanner/pull/180) | HELM D3 Stage 2: transakcyjny ledger BUY Flippera | Scalony; `93ede2311b9f5f01c99fc7d6aab10a454c8ec8c8` |
| [#181](https://github.com/skippy91-pl/idleclans-market-scanner/pull/181) | HELM D3 Stage 3: manual BUY, legacy reconciliation i guards zamknięcia | Scalony; `22dee82e3eec52b990675de802e504403d4be76b` |
| [#185](https://github.com/skippy91-pl/idleclans-market-scanner/pull/185) | Indeks dokumentacji i ujednolicenie bannerów statusu | Scalony; `efc1fe1e472664f9ec0774325df85ef67d5422b9` |
| [#186](https://github.com/skippy91-pl/idleclans-market-scanner/pull/186) | Drugi etap Issue #184: migracja raportów historycznych do reports/archive | Scalony; `0386815e2d05cce9e33c360d944d0e477840977c` |

## 2. CI i wdrożenie

### Ostatnie potwierdzenia CI i deployu

- **Aktualny `main`:** `5a6de91a25112b1cc2d0152e2cc96ae6b4a2b432` po scaleniu PR #255.
- **Ostatnie potwierdzone CI PR:** [#1367](https://github.com/skippy91-pl/idleclans-market-scanner/actions/runs/49031920072) SUCCESS dla HEAD #255 `81f8e2917be12a01ed51b07b6f4cb074907e1c51`; [#1366](https://github.com/skippy91-pl/idleclans-market-scanner/actions/runs/49031727732) SUCCESS dla HEAD #256 `e6854e1f04b228d18c95cdd9bbfb4c11ba25cb19`.
- Wymagane joby testowe i jakościowe przeszły; deploy, SSH i audyty produkcyjne były SKIPPED. Nie ma potwierdzenia CI dla merge SHA ani aktualnego stanu VPS.
- **Ostatni potwierdzony deploy:** workflow #1340 po PR #249. PR #250–#256 scalono bez wdrożenia.

### Bieżący stan wdrożenia

- Stan systemd, endpointu HELM, ACL Tailscale, RSS, konfiguracji runtime i danych telemetrycznych pozostaje niezweryfikowany.
- Synchronizacja dokumentacji nie odczytuje ani nie modyfikuje VPS lub produkcyjnych baz.

## 3. Architektura i decyzje produkcyjne

Repozytorium zawiera sześć aktywnych modułów, współpracujących przy zachowaniu granic księgowych:

1. **Market Scanner** — `market_scanner.py`, tryb utrzymaniowy. Produkcyjny ranking i próg marży **8%** pozostają bez zmian.
2. **Trend Analyzer** — `analyze_market_trends.py`, tryb utrzymaniowy; analizuje historię cen i publikuje raporty.
3. **Market Flipper** — narzędzia analityczne w `idleclans_market_flipper/`, klient GET-only, analiza głębokości, opcjonalne powiadomienia i lokalny dziennik ręcznych ofert.
4. **Crafting Arbitrage** — V3/V3.1 i kanoniczny katalog 168 receptur.
5. **HELM Dashboard + Skarbiec** — prywatny dashboard FastAPI, lokalny ledger cykli, konta/budżety, dane skanów, telemetry i analityka zrealizowanych cykli.
6. **HELM Ładownia** — moduł ręcznego zapasu i doradcy sprzedaży z osobnymi tabelami `player_inventory` i `player_inventory_sales` w `helm.sqlite`; scalony na `main` w PR #105, wdrożenie niepotwierdzone.

Handel pozostaje ręczny. Żaden moduł nie składa, nie edytuje, nie anuluje ani nie odbiera ofert w grze.

### Niezmienne ograniczenia

- Nie zmieniać produkcyjnego rankingu ani progu marży 8% bez odrębnej, jawnej decyzji operatora.
- Siedmiodniowy pilotaż market-depth ma werdykt **NO-GO** dla zmian produkcyjnego rankingu i progów. Samo scalenie narzędzi eksperymentalnych ani kolejny udany run automatyzacji nie odwracają tego werdyktu.
- Dane księgi są pojedynczą obserwacją. Nie są gwarancją fillu, kolejki FIFO, ETA ani prawdopodobieństwa realizacji.
- `idleclans_market_flipper/api.py` pozostaje GET-only.
- Powiadomienia Discord są osobną, jawną akcją; nie są operacją handlową.
- Nie commitować baz SQLite, logów, snapshotów, surowych odpowiedzi API, sekretów ani artefaktów runtime.

## 4. HELM — stan funkcjonalny

### Funkcje scalone na main

- Prywatny, jednoprocesowy dashboard FastAPI z responsywnym interfejsem HTML/CSS/JS, bez Node.js, bundlera i CDN.
- Bind serwera i kontrola klienta ograniczone do adresów tailnetu Tailscale. Sam adres tailnetu nie zastępuje ACL.
- Widoki **Okazje & sizing**, **Ledger cykli**, **Ładownia**, **Status & telemetry**, **Konta & budżety** i **Skarbiec Skippy'ego**.
- Osobny zapis wyników skanów, budżetów i slotów kont; odczyt telemetryczny cache i historii jest read-only.
- Ręczne tworzenie i zamykanie cykli z faktycznym przychodem netto oraz kosztem BUY potwierdzonym przez ledger; request zamknięcia nie może nadpisać kosztu źródłowego.
- HELM D3 (PR #179–#181): wersjonowana migracja schematu do wersji 4, trwałe `cost_source`, osobny append-only ledger BUY Flippera, jawny ręczny BUY i procedura uzgadniania historycznych zakupów Flipper/Crafting. Zamknięcie cyklu wymaga kompletnego, potwierdzonego ledgeru; `actual_cost_gp` z requestu jest wyłącznie asercją. Szczegóły kontraktu: [HELM API](docs/api/helm-api.md) i [SQLite storage](docs/specs/sqlite-storage.md).
- Skarbiec Skippy'ego korzysta z `GET /api/analytics`, filtrów okresu i konta, agreguje zamknięte cykle `CLOSED_FULL` i `CLOSED_PARTIAL`, a stany `ACTIVE` i `SKIPPED` raportuje oddzielnie.
- Finansowe agregacje endpointu analitycznego używają `Decimal`; wykresy są renderowane lokalnie jako inline SVG.
- Karty mogą pokazywać `max_qty` (największą ilość mieszczącą się w budżecie i widocznej głębokości) oraz `optimal_qty` (ilość z najwyższym ściśle dodatnim zyskiem netto po podatku). Gdy brak rentownej ilości, optimum wynosi 0 i rezerwacja jest wyłączona.
- C-lite Market Flipper po PR #91 kupuje po stronie BID i sprzedaje po stronie ASK; wspólny helper wyceny jest używany zarówno przy sizingu, jak i tworzeniu cyklu przez API.
- Po PR #93 pojedynczy cykl Flippera jest ograniczony minimum z limitu budżetu konta, widocznej płynności dwóch pierwszych poziomów BID/ASK oraz 15% dziennego obrotu (minimum 1 sztuka przy dodatnim obrocie). Snapshot zachowuje surowy wolumen z jawnie niezweryfikowaną jednostką. Karty pokazują `buy_unit_price_gp` i `sell_unit_price_gp` jako ceny średnie ważone dla optymalnej ilości konta; cena ASK jest brutto przed podatkiem.
- Skarbiec Skippy'ego deduplikuje kafelki kont po kanonicznym `account_id`; dla duplikatów zachowywany jest ostatni rekord agregatu.
- Po PR #92 formularz zamykania cyklu Ledger zachowuje drafty per `cycle_id` podczas pollingu co 15 sekund; draft jest usuwany dopiero po udanym POST zamknięcia cyklu.
- C-lite dla Craftingu używa granic skumulowanej głębokości wejść i wyjścia; progi ilości składników mapuje na liczbę craftów przez wyszukiwanie binarne, z uwzględnieniem zaokrągleń pośrednich ścieżki `expanded`. Zamiast liniowo przeliczać każdą ilość, ocenia punkty załamania. Test dla ilości 150 000 potwierdza optimum na granicy księgi i maksymalnie 24 wywołania quote.
- Zwykły GET dashboardu i polling nie odpytują API gry. Ręczne odświeżenie uruchamia istniejące programy CLI, sekwencyjnie, z limitem wspólnych żądań i bez automatycznego handlu.
- Ładownia zapisuje ilości i historię sprzedaży w `helm.sqlite`; katalog, podatek i księgi z cache w `cache.sqlite`; `market_history.db` jest dla tych odczytów tylko do odczytu. Wspólna zmienna `MARKET_HISTORY_DB_PATH` jest obsługiwana przez HELM, Market Scanner i Trend Analyzer; produkcyjna wartość ma wskazywać zapisywalny `StateDirectory`.

### Produkcyjna mapa baz SQLite

| Baza | Ścieżka produkcyjna | Właściciel danych / polityka |
|---|---|---|
| `market_history.db` | Domyślnie katalog projektu; produkcyjnie wspólna ścieżka `MARKET_HISTORY_DB_PATH` wewnątrz zapisywalnego `StateDirectory`. | Historia cen i skany rynku; Market Scanner/Trend Analyzer zapisują, HELM otwiera wyłącznie read-only. |
| `helm.sqlite` | `/var/lib/idleclans/helm.sqlite` | Zapis HELM: skany dashboardu, konta, ładownia i historia sprzedaży. Wspierany przez `StateDirectory=idleclans`. |
| `cache.sqlite` | `/var/lib/idleclans/cache.sqlite` | Wspólny cache skanerów i HELM, w tym katalogu, ustawień rynku i ksiąg. |
| `market_flipper.db` | `~/.idleclans-market-flipper/market_flipper.db` | Ledger ręcznych ofert/cykli Market Flippera i Craftingu; odrębny od księgowości Ładowni. |
| `notifications.db` | `~/.idleclans-market-flipper/notifications.db` | Trwały stan deduplikacji powiadomień Market Flippera. |

Ścieżki domyślne pochodzą z kodu i wersjonowanej jednostki systemd; wartości `.env` i bieżący stan plików na VPS nie były odczytywane w ramach aktualizacji dokumentacji.

### Granice wdrożenia

Issue #113: PR #118 (diagnostyka read-only i fail-closed), PR #122 (wspólny resolver `MARKET_HISTORY_DB_PATH`) oraz PR #123 (resolver ścieżki dla audytu i backup przez SQLite Backup API) są scalone.

Workflow #913 dla SHA `1c90622e...` potwierdza `SUCCESS` joba „Deploy tested main to VPS”, w tym stagingu release, backupu aktywnej bazy i instalacji skryptów z rollbackiem. Trzy joby kontrolne — bezpieczny test SSH, read-only audyt stanu skanera i read-only audyt post-deploy/historii — zostały pominięte. Z tego powodu aktualna migracja pliku `market_history.db`, spójność wartości `MARKET_HISTORY_DB_PATH` w środowisku produkcyjnym oraz stan telemetrii pozostają niepotwierdzone.

**Issue #113 pozostaje OPEN.** Nie zamykać go wyłącznie na podstawie sukcesu joba deploy. Potrzebne jest potwierdzenie read-only na hoście i poprawnej telemetrii po wdrożeniu, w ramach osobno autoryzowanej operacji.

Kod HELM, Ładowni, wspólnego resolvera historii rynku oraz diagnostyka Crafting znajdują się na `main` (`7736eb419dfb8ec2d6680910edabad3b612c18eb`). Ten SHA potwierdza stan repozytorium, nie wdrożenie. Stan procesu `helm-dashboard.service`, konfiguracja hosta, Tailscale ACL, uprawnienia baz, dostępność endpointu i pomiar RSS wymagają odrębnej, autoryzowanej weryfikacji operacyjnej.

Szczegóły architektury, endpointów i konfiguracji są w [docs/specs/helm-dashboard.md](docs/specs/helm-dashboard.md).

## 5. Crafting Arbitrage — implementacja na main

### Katalog receptur

`data/crafting_recipes.json` ma `schema_version: 1` i zawiera **168 receptur** z sześciu grup:

| Grupa | Liczba |
|---|---:|
| Carpentry | 11 |
| Smithing | 74 |
| Crafting | 34 |
| Brewing | 11 |
| Cooking | 26 |
| ItemCreation | 12 |
| **Razem** | **168** |

Pochodzenie danych, reguły kwalifikacji i ograniczenia katalogu opisuje [docs/specs/crafting-recipe-catalog.md](docs/specs/crafting-recipe-catalog.md).

### Model wyceny V3 / V3.1 oraz ścieżki produkcji

- `crafting_recipes.py` definiuje niemutowalne modele receptur, waliduje unikalność ID i nazw wyników, wartości wejść oraz acykliczność grafu receptur.
- `_expanded_recipe_plan` buduje plan osiągalnego grafu DAG. Zapotrzebowanie wspólnych półproduktów i powtarzających się pozycji jest agregowane przed zaokrągleniem liczby craftów; każdy węzeł pośredni jest zaokrąglany do pełnej partii po zebraniu zapotrzebowania od wszystkich rodziców.
- **expanded** kupuje wyłącznie surowe liście grafu. Czas i opłaty są sumowane dla wszystkich etapów, z uwzględnieniem wielkości partii oraz `output_qty`.
- **direct** kupuje bezpośrednie składniki końcowej receptury (w tym półprodukty jako gotowe towary). Czas i opłaty obejmują tylko końcowy etap.
- Każda ścieżka ma niezależne wymagania, sweep ASK/BID i limit widocznej płynności. Model nie tworzy ścieżki hybrydowej.
- `path_mode="auto"` porównuje wykonalne ścieżki instant według GP/h, a następnie zysku netto. `expanded` i `direct` wymuszają pojedynczą ścieżkę. Parametr `expand_intermediates` w trybie auto rozstrzyga wyłącznie dokładny remis.
- `CraftingArbitrageResult.feasible` oznacza pełne pokrycie koszyka wejściowego i produktu wyjściowego przez widoczną księgę. Nie oznacza dodatniego zysku.
- Dla czasu craftingu równego zero GP/h pozostaje `None` (`n/d`), a nie nieskończonością.
- V3.1 używa pięciu scenariuszy: baza, ASK składników +5%, ASK składników +10%, produkt −10%, stres łączony (+10% wejścia / −10% wyjścia). Receptura jest odporna tylko wtedy, gdy wszystkie scenariusze są wykonalne i mają dodatni zysk netto.
- C-lite HELM korzysta z tych samych ścieżek wyceny, ale dobór kandydatów do optymalizacji ilości jest ograniczony do punktów załamania widocznej głębokości.

Publiczne funkcje `evaluate_recipe(...)` i `evaluate_recipes(...)` udostępniają `path_mode`. Obecne CLI `tools/crafting_arbitrage.py` nie ma flagi `--path-mode`; jego `--mode` wybiera wariant wykonania `instant`/ `passive`/ `both`, a nie ścieżkę produkcji.

## 6. Kontrakty Market Flipper

- `api.py` pobiera ustawienia rynku, metadane przedmiotów, aktywność i głębokość księgi żądaniami GET.
- `core.py` rozdziela `reference_prices` (potencjał pasywny Top 1) od `execution_feasibility` (pokrycie ilości przez widoczne poziomy).
- `priority_passive` przesuwa BUY do `best_bid + undercut_ticks` i SELL do `best_ask - undercut_ticks`, o ile poziom pozostaje pasywny i nie przecina spreadu. Domyślne CLI to 1 tick; 0 wyłącza ten wariant.
- PnL sweepu jest nieznany, jeżeli widoczna głębokość nie pokrywa pełnej ilości po obu stronach. Nie imputować brakujących poziomów.
- `discord.py` wysyła tylko jawnie uruchomione rekomendacje/ostrzeżenia, nie zlecenia.
- `notification_state.py` przechowuje stan deduplikacji niezależnie per `(item_id, quantity)`. Cooldown i baseline przesuwają się dopiero po skutecznym POST.
- `journal.py` zapisuje ręcznie obserwowane oferty, partial fille, zmiany, anulowania, zakończenia i faktyczne rozliczenie złota. Nie zapisuje symulowanych filli.

## 7. Jakość, testy i konfiguracja

- Ostatnie kompletne kontrole PR: CI #1367 dla PR #255 i CI #1366 dla PR #256 zakończyły wymagane joby testowe i jakościowe sukcesem na dokładnych HEAD-ach. Po scaleniu nie pobrano jeszcze wyniku CI dla bieżącego SHA `main`.
- Deploy, SSH i audyty produkcyjne były `SKIPPED`; CI nie potwierdza wdrożenia ani stanu VPS.
- Blokujące narzędzia CI: `pip-audit`, Ruff, Ruff S/SIM/C4, `mypy`, `vulture`, `xenon`, pytest, Coverage.py i `py_compile`.
- Aktywny workflow `ci-deploy.yml` uruchamia `coverage run --branch -m pytest -q` i egzekwuje `coverage report --include="idleclans_market_flipper/*" --show-missing --fail-under=96`. To próg combined coverage dla wskazanego pakietu; nie jest osobną bramką procentowego branch coverage.
- Ruff format check jest raportem informacyjnym; nie uruchamiać globalnego formatowania bez osobnej zgody.
- Zależności produkcyjne znajdują się w `requirements.txt`; narzędzia deweloperskie CI są instalowane osobno.
- Nazwy zmiennych środowiskowych rozpoznawanych przez skanery: `DISCORD_WEBHOOK_URL`, `DISCORD_CRAFTING_WEBHOOK_URL`, `UPTIME_KUMA_MARKET_SCANNER_PUSH_URL`, `UPTIME_KUMA_MARKET_TRENDS_PUSH_URL`, `MIN_PROFIT_MARGIN_PCT`, `MIN_BUY_PRICE`, `MIN_DAILY_VOLUME`, `MEGA_FLIP_MARGIN_PCT`.
- HELM rozpoznaje: `HELM_BIND_HOST`, `HELM_PORT`, `HELM_BASE_URL`, `HELM_DB_PATH`, `HELM_JOURNAL_DB_PATH`, `IDLECLANS_CACHE_DB`, `MARKET_HISTORY_DB_PATH`, `HELM_SYSTEMD_UNITS`.
- Dokumentacja wymienia nazwy zmiennych, nigdy ich wartości.

Podstawowa komenda regresji: `python -m unittest discover -s tests -v`. Pełny zestaw komend CI znajduje się w [AGENTS.md](AGENTS.md).

## 8. Następny punkt pracy

### Ostatni checkpoint (2026-12-12)

- Aktualny `main`: `5a6de91a25112b1cc2d0152e2cc96ae6b4a2b432`; PR #255 i #256 scalono po zielonym CI dla dokładnych HEAD-ów.
- PR #255 (#238): CI #1367 SUCCESS dla `81f8e2917be12a01ed51b07b6f4cb074907e1c51`; wdrożeniowe, SSH i produkcyjne joby pominięto.
- PR #256 (#239): CI #1366 SUCCESS dla `e6854e1f04b228d18c95cdd9bbfb4c11ba25cb19`; Issue #239 zamknięte.
- Workflow #1340 po PR #249 pozostaje ostatnim potwierdzonym deployem. Merge #250–#256 nie wdraża zmian.
- Przed wdrożeniem migracji Journal z PR #255 należy przeprowadzić odczytowy audyt produkcyjnych kolumn `offers.quantity`, `offers.filled_quantity` i `offer_events.fill_quantity_delta`. Issue #238 zawiera komentarz z tym warunkiem. Produkcyjnej bazy nie sprawdzano.
- Aktualny widok Issues OPEN: [GitHub](https://github.com/skippy91-pl/idleclans-market-scanner/issues?q=is%3Aissue+is%3Aopen).

**FEATURE FREEZE — aktywny.** Dozwolone pozostają naprawy istniejących zachowań, testy integracyjne i synchronizacja dokumentacji. Nowe funkcje wymagają odrębnej decyzji; deploy, SSH i operacje produkcyjne wymagają jednoznacznego upoważnienia.

### Issues OPEN w chwili weryfikacji

| Issue | Zakres / warunek |
|---|---|
| [#147](https://github.com/skippy91-pl/idleclans-market-scanner/issues/147) | Import prywatnej historii wymaga odpowiedzi twórcy i zniesienia FEATURE FREEZE. |
| [#148](https://github.com/skippy91-pl/idleclans-market-scanner/issues/148) | Badanie publicznej historii rynku; payloady i licencje wymagają dalszej weryfikacji. |
| [#226](https://github.com/skippy91-pl/idleclans-market-scanner/issues/226) | Audyt SSH wymaga kompletnych zanonimizowanych danych lub osobnej autoryzacji VPS. |
| [#227](https://github.com/skippy91-pl/idleclans-market-scanner/issues/227) | Audyt Docker/containerd wymaga danych operatora lub osobnej autoryzacji VPS. |
| [#235](https://github.com/skippy91-pl/idleclans-market-scanner/issues/235) | Zaokrąglanie podatku wymaga audytu wskazanego w #153 przed zmianą finansową. |
| [#238](https://github.com/skippy91-pl/idleclans-market-scanner/issues/238) | Kod i testy scalone w PR #255; przed deployem wymagany audyt legacy danych produkcyjnej bazy. |
| [#246](https://github.com/skippy91-pl/idleclans-market-scanner/issues/246) | Ładownia per konto jest zablokowana przez FEATURE FREEZE i decyzję o danych legacy. |
| [#247](https://github.com/skippy91-pl/idleclans-market-scanner/issues/247) | Responsywność HELM; PR #252 poprawił ranking, Issue pozostaje OPEN dla pełnych kryteriów zakresu. |

Ta lista jest migawką, nie drugim dynamicznym źródłem statusu. Przed rozpoczęciem pracy odśwież [widok Issues OPEN w GitHub](https://github.com/skippy91-pl/idleclans-market-scanner/issues?q=is%3Aissue+is%3Aopen).
## 9. Dokumenty referencyjne

- [Kontrakt operacyjny agenta](AGENTS.md)
- [Plan dalszej realizacji](PLAN_REALIZACJI.md)
- [Specyfikacja skryptów](docs/specs/script-specifications.md)
- [HELM — dashboard i operacje](docs/specs/helm-dashboard.md)
- [Instrukcja Market Flipper](docs/specs/market-flipper-quickstart.md)
- [Projekt i ograniczenia Market Flipper](docs/specs/market-flipper-design.md)
- [Kontrakt API rynku](docs/api/market-api-contract.md)
- [Katalog receptur](docs/specs/crafting-recipe-catalog.md)
- [Wyniki 7-dniowego pilotażu market-depth](docs/pilots/market-depth/results-2026-11-05.md)
