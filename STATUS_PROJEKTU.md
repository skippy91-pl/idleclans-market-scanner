# Status projektu — IdleClans Market Suite

> **FEATURE FREEZE — aktywny od 2026-11-24.** Wstrzymujemy inicjowanie i implementację nowych modułów funkcjonalnych do czasu pełnej stabilizacji, zakończenia testów integracyjnych i potwierdzenia działania istniejących usług w produkcji. Dozwolone są wyłącznie `fix/*` (błędy, telemetria, połączenia read-only), `test/*` (integracja cross-module) i `docs/*` (synchronizacja dokumentacji).

**Stan na:** 2026-12-10
**Snapshot GitHub:** PR #231 scalony 2026-12-10 merge commitem `e881fb3cd2c26b809488c294dcf6ef102446a4fe`. Post-merge workflow #1286 zakończył się SUCCESS dla dokładnego SHA `e881fb3cd2c26b809488c294dcf6ef102446a4fe`. PR #230 wdrożył priorytetyzację pobierania ksiąg Crafting, a PR #231 ujednolicił TTL cache składników z limitem świeżości 180 s. Joby deploy/SSH/audytów produkcyjnych w #1286 pozostały SKIPPED.

**Aktualny `main`:** `e881fb3cd2c26b809488c294dcf6ef102446a4fe` — merge commit PR #231, scalony 2026-12-10 17:59:47 UTC. Poprzednie scalenia: PR #230 `2858b6df7b7ef5b522244956ecbaaf871502ebb2`; PR #229 `c1396277bfe79144461c1353e88eb4d447b7b3a6`; PR #228 `7736eb419dfb8ec2d6680910edabad3b612c18eb`.

**Ostatni potwierdzony CI dla `main`:** workflow #1286 `SUCCESS` dla SHA `e881fb3cd2c26b809488c294dcf6ef102446a4fe`. Joby Python/coverage, Chromium/Firefox/WebKit, static quality/HELM DOM i HELM isolation: SUCCESS. Joby deploy, SSH i audytów produkcyjnych: SKIPPED.

**Ostatni historycznie potwierdzony sukces joba deploy:** workflow #913 dla wcześniejszego SHA `1c90622e34836743993b948f60ea87a7b30a4f07`. Nie jest to dowód wdrożenia aktualnego `main`.

**HELM / VPS:** bieżący stan procesu `helm-dashboard.service`, dostępność dashboardu, stan danych telemetrycznych i konfiguracja runtime pozostają niezweryfikowane. Weryfikacja post-merge była wyłącznie GitHub-side; nie wykonywano SSH, odczytu VPS ani operacji na produkcyjnych bazach.

**Pull Requesty:** Brak otwartych PR przed niniejszą zmianą (weryfikacja GitHub 2026-12-10). Ostatnie scalenia: #231, #230, #229, #228, #225, #224. PR #229 jest scalony (`c1396277bfe79144461c1353e88eb4d447b7b3a6`).

**Otwarte Issues — ostatnia weryfikacja 2026-12-10:** #223 (Crafting freshness; etapy 1–4 wdrożone przez PR #224/#228/#230/#231, Issue nadal OPEN do odbioru telemetryki i kryteriów akceptacji), #226 (audyt SSH read-only oczekuje na kompletne dane lub osobną autoryzację), #227 (audyt Docker/containerd read-only oczekuje na wyniki). Pozostałe historyczne pozycje w dalszej części dokumentu wymagają ponownego uzgodnienia z GitHub; nie traktować ich snapshotu z 2026-12-06 jako bieżącego.

**Źródło prawdy:** wyłącznie ten dokument. Szczegóły interfejsów i zachowania skryptów znajdują się w [specyfikacji skryptów](docs/specs/script-specifications.md).

## 1. Bieżący stan repozytorium

| Element | Stan |
|---|---|
| Gałąź główna | `main` |
| Bazowy HEAD `main` | `e881fb3cd2c26b809488c294dcf6ef102446a4fe` |
| Ostatni commit | `fix(crafting): align cache TTL with freshness guard (#231)` |
| Otwarte Pull Requesty | Brak (stan na 2026-12-10) |
| Ostatni scalony PR | #231 — spójność TTL cache i limitu świeżości Crafting |
| Poprzednie scalone PR | #192 — poprawka GP/slot-hour; #191 — synchronizacja statusu; #188 i #187 — reorganizacja dokumentacji; #186 i #185 — migracja raportów i indeks; #181 — HELM D3 Stage 3 |
| Ostatni potwierdzony CI dla `main` | workflow #1286 SUCCESS dla SHA `e881fb3cd2c26b809488c294dcf6ef102446a4fe` |
| Ostatni PR dokumentacyjny | #229 — scalony (`c1396277bfe79144461c1353e88eb4d447b7b3a6`); synchronizacja po PR #231 przygotowana w niniejszym PR |
| Deploy / SSH / audyty produkcyjne w run #1286 | SKIPPED |
| Ostatnio zweryfikowane otwarte Issues | #223, #226, #227; historyczna tabela sekcji 8 wymaga dalszego triage |

### Ostatnie scalenia

| PR | Zakres | Stan / commit |
|---|---|---|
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

- **Główny commit:** `e881fb3cd2c26b809488c294dcf6ef102446a4fe` (merge PR #231).
- **CI main:** workflow #1286 `SUCCESS` dla dokładnego SHA `e881fb3cd2c26b809488c294dcf6ef102446a4fe`.
- Job „Lint, tests and syntax” oraz wszystkie kroki jakościowe zakończyły się `SUCCESS`, w tym Python suite/branch coverage, Ruff, mypy, vulture, xenon, pip-audit, HELM DOM i py_compile.
- Joby jakościowe #1286: Python/coverage, przeglądarki Chromium/Firefox/WebKit, static quality/HELM DOM i izolacja HELM — `SUCCESS`.
- Krok `Measure Ruff formatting baseline (informational)` jest informacyjny i nie stanowi blokującej bramki formatowania.
- Joby deploy, SSH i audytów produkcyjnych w #1286 zakończyły się `SKIPPED`.
- Run #1118 potwierdza jakość kodu na dokładnym SHA `main`. Nie potwierdza wdrożenia, stanu VPS, usługi HELM ani telemetryki produkcyjnej.

### Bieżący stan wdrożenia

- `main` zawiera wcześniejsze pakiety HELM oraz PR #224, #225 i #228. Ostatni merge: #228.
- W run #1277 joby SSH, audytów produkcyjnych i deployu zostały pominięte (`SKIPPED`).
- Stan `systemd`, endpointu HELM, ACL Tailscale, RSS procesu, konfiguracji runtime i danych telemetrycznych pozostaje niezweryfikowany.
- W tej weryfikacji nie wykonywano SSH, nie uruchamiano deployu ani nie odczytywano lub modyfikowano produkcyjnych baz danych.
### Market-depth pilot

Siedmiodniowe okno zbierania danych zakończyło się **2026-11-04 23:17 UTC**. Werdykt pilotażu pozostaje **NO-GO** dla zmian produkcyjnego rankingu i progów; szczegóły są w [raporcie końcowym](docs/pilots/market-depth/results-2026-11-05.md).

Przed tym housekeeping PR workflow [run #439](https://github.com/skippy91-pl/idleclans-market-scanner/actions/runs/44918617598) zakończył się statusem SUCCESS, ale bramka czasu pominęła checkout, capture i upload artefaktów. W tym PR pozostawiono wyłącznie ręczny wyzwalacz `workflow_dispatch`; ręczny dispatch jawnie omija historyczną bramkę dat pilota. Harmonogram godzinowy został usunięty. Skrypt `tools/capture_market_depth_snapshot.py` oraz jego testy regresyjne pozostają bez zmian i mogą być uruchamiane ręcznie.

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

- Ostatni potwierdzony pełny job CI dla `main`: workflow #1277 — `SUCCESS` dla SHA `7736eb419dfb8ec2d6680910edabad3b612c18eb`.
- Run #1277 wykonał kontrole CI dla `main`; wszystkie wymagane joby testowe i jakościowe zakończyły się `SUCCESS`. PR #193 został scalony po CI #1117 i Documentation integrity #33, oba `SUCCESS` dla końcowego PR HEAD `49d4d5f...`.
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

### Ostatni checkpoint (2026-12-10)

- PR #230 i #231 scalone; post-merge CI #1286 SUCCESS dla `e881fb3cd2c26b809488c294dcf6ef102446a4fe`.
- Issue #223 pozostaje OPEN: etapy 1–4 wdrożone przez PR #224/#228/#230/#231. Pozostaje potwierdzenie zachowania na rzeczywistym przebiegu, analiza telemetryki freshness rejection i odbiór operatora.
- Issues #226 i #227 pozostają zadaniami audytowymi read-only; wymagają danych operatora lub osobnej autoryzacji dostępu do VPS.
- Deploy, SSH i audyty produkcyjne w run #1286: SKIPPED. Brak nowego potwierdzenia stanu VPS lub wdrożenia SHA #231.


**FEATURE FREEZE — aktywny.** Nie planujemy nowych modułów ani rozszerzeń funkcjonalnych do czasu pełnej stabilizacji, zakończenia testów integracyjnych cross-module oraz potwierdzenia działania istniejących usług w produkcji.

Dozwolone prace w tym okresie:

1. `fix/*` — naprawa błędów, telemetrii i połączeń read-only.
2. `test/*` — testy integracyjne pomiędzy istniejącymi modułami.
3. `docs/*` — synchronizacja dokumentacji ze stanem repozytorium i wdrożeń.

### Otwarte prace i warunki domknięcia

| [#227](https://github.com/skippy91-pl/idleclans-market-scanner/issues/227) | OPEN | Odczytowo potwierdzić stan Docker Engine/containerd i kontenerów po restarcie; wymaga danych operatora lub osobnej autoryzacji VPS. |
| [#226](https://github.com/skippy91-pl/idleclans-market-scanner/issues/226) | OPEN | Uzgodnić pełne zdarzenia SSH `Accepted` i efektywną konfigurację sshd/Fail2ban; wymaga kompletnych zanonimizowanych danych lub osobnej autoryzacji VPS. |
| [#223](https://github.com/skippy91-pl/idleclans-market-scanner/issues/223) | OPEN / PARTIAL | Etapy 1–3 wykonane przez PR #224 i #228; etap 4 odroczony przez FEATURE FREEZE. Zebrać dane telemetryczne i przeprowadzić odbiór przed zamknięciem. |

Pozostałe pozycje poniżej pochodzą z wcześniejszego snapshotu i wymagają osobnego uzgodnienia z bieżącym GitHub.

| Issue | Stan | Następny warunek |
|---|---|---|
| [#162](https://github.com/skippy91-pl/idleclans-market-scanner/issues/162) | OPEN | Osobny raport i próg branch coverage; zmiana workflow wymaga osobnej zgody. |
| [#160](https://github.com/skippy91-pl/idleclans-market-scanner/issues/160) | OPEN | Zmierzyć baseline coverage i przygotować bramki dla pozostałych krytycznych modułów; zmiana workflow wymaga zgody. |
| [#157](https://github.com/skippy91-pl/idleclans-market-scanner/issues/157) | OPEN | Oznaczać księgi z odrzuconymi poziomami jako niekompletne. |
| [#154](https://github.com/skippy91-pl/idleclans-market-scanner/issues/154) | OPEN | Zweryfikować jednostkę tradeVolume przed użyciem w C-lite sizing. |
| [#153](https://github.com/skippy91-pl/idleclans-market-scanner/issues/153) | OPEN | Ujednolicić regułę zaokrąglania podatku między V3 i V3.1. |
| [#151](https://github.com/skippy91-pl/idleclans-market-scanner/issues/151) | CLOSED | Poprawka GP/slot-hour zintegrowana przez PR #192 (`a18d60e...`). |
| [#148](https://github.com/skippy91-pl/idleclans-market-scanner/issues/148) | OPEN | Badanie publicznej historii transakcji rynku IdleClans i narzędzi społeczności. |
| [#147](https://github.com/skippy91-pl/idleclans-market-scanner/issues/147) | OPEN | Automatyczny import własnej historii transakcji; funkcjonalność odroczona przez Feature Freeze. |
| [#135](https://github.com/skippy91-pl/idleclans-market-scanner/issues/135) | OPEN | Audyt bezpieczeństwa deployu i odzyskiwania usługi systemd po restarcie. |
| [#134](https://github.com/skippy91-pl/idleclans-market-scanner/issues/134) | OPEN | Audyt izolacji testów, ostrzeżeń pytest i złożoności. |
| [#131](https://github.com/skippy91-pl/idleclans-market-scanner/issues/131) | OPEN | Audyt zasobów runtime, odporności API i zachowania systemd. |
| [#130](https://github.com/skippy91-pl/idleclans-market-scanner/issues/130) | OPEN | Audyt integralności SQLite, WAL, współbieżności i CAS. |
| [#115](https://github.com/skippy91-pl/idleclans-market-scanner/issues/115) | OPEN | Potwierdzić odbiór telemetrii oneshot/timer i formalnie zamknąć Issue. |
| [#113](https://github.com/skippy91-pl/idleclans-market-scanner/issues/113) | OPEN | Potwierdzić produkcyjną ścieżkę bazy historii i telemetrykę; wymaga osobnej diagnostyki read-only. |
| [#112](https://github.com/skippy91-pl/idleclans-market-scanner/issues/112) | OPEN | Potwierdzić odbiór poprawki korekty ilości BUY z PR #145 i formalnie zamknąć Issue. |

PR #193 scalony po dwóch niezależnych werdyktach APPROVE i zielonych bramkach CI. Uwagi NOTE Nagathy obsłużone: zero-sale / positive proceeds ma wzmocniony test API, a pozostały koszt Flippera jest sprawdzany przez endpoint `/api/cycles`. Issue #173 zamknięte jako `completed` 2026-12-06 po odbiorze operatora. Audyty #130, #131, #134 i #135 pozostają kolejnymi zadaniami stabilizacyjnymi. Issue #113 nadal wymaga osobnej diagnostyki produkcyjnej read-only; zmiany workflow, diagnostyka VPS, migracje produkcyjnej bazy i deploy wymagają osobnej, jednoznacznej autoryzacji.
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
