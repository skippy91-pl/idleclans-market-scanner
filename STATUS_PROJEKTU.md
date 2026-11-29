# Status projektu — IdleClans Market Suite

> **FEATURE FREEZE — aktywny od 2026-11-24.** Wstrzymujemy inicjowanie i implementację nowych modułów funkcjonalnych do czasu pełnej stabilizacji, zakończenia testów integracyjnych i potwierdzenia działania istniejących usług w produkcji. Dozwolone są wyłącznie `fix/*` (błędy, telemetria, połączenia read-only), `test/*` (integracja cross-module) i `docs/*` (synchronizacja dokumentacji).

**Stan na:** 2026-11-29

**Aktualny `main`:** `1c90622e34836743993b948f60ea87a7b30a4f07` — merge PR #145 z 2026-11-28.

**Ostatni potwierdzony CI dla `main`:** workflow #913, run `46173594121`, SUCCESS dla SHA `1c90622e34836743993b948f60ea87a7b30a4f07`. Pełny job „Lint, tests and syntax” przeszedł: pip-audit, Ruff, kontrole bezpieczeństwa i uproszczeń, mypy, vulture, xenon, testy DOM HELM Vault/Ledger, unittest, pytest, bramkę coverage i py_compile.

**Ostatni potwierdzony deploy job:** workflow #913 dla tego samego SHA — job „Deploy tested main to VPS” zakończony SUCCESS. Etapy stagingu release, backupu aktywnej bazy i instalacji skryptów z rollbackiem zakończyły się sukcesem. Audyt bezpiecznego połączenia SSH, read-only audyt stanu skanera oraz read-only audyt post-deploy i historii zostały pominięte (SKIPPED). Sukces joba deploy nie potwierdza samodzielnie stanu usługi HELM, jej dostępności ani poprawności telemetryki po wdrożeniu.

**HELM / VPS:** aktualny stan procesu `helm-dashboard.service`, dostępność dashboardu, stan danych telemetrycznych i konfiguracja runtime pozostają niezweryfikowane. Nie wykonywano w tej sesji bezpośredniego dostępu SSH, odczytu VPS ani operacji na produkcyjnych bazach.

**Pull Requesty:** 0 otwartych. Ostatni scalony PR: #145. PR #143 został zamknięty bez merge; nie jest częścią `main`.

**Otwarte Issues:** 7 — #112, #113, #115, #130, #131, #134 i #135. PR #145 zawiera implementację korekty ilości aktywnego cyklu BUY powiązaną z #112, a PR #144 implementację telemetrii oneshot/timer powiązaną z #115; oba Issues nadal mają stan OPEN i wymagają formalnego domknięcia po weryfikacji. #113 pozostaje otwarte do potwierdzenia migracji/konfiguracji historii i telemetrii na środowisku produkcyjnym.

**Źródło prawdy:** wyłącznie ten dokument. Szczegóły interfejsów i zachowania skryptów znajdują się w [specyfikacji skryptów](docs/SCRIPT_SPECIFICATIONS.md).

## 1. Bieżący stan repozytorium

| Element | Stan |
|---|---|
| Gałąź główna | `main` |
| Bazowy HEAD `main` | `1c90622e34836743993b948f60ea87a7b30a4f07` |
| Ostatni commit | `fix(helm): safely correct active BUY cycle quantity (#145)` |
| Otwarte Pull Requesty | 0 |
| Ostatni scalony PR | #145 — bezpieczna korekta ilości aktywnego cyklu BUY |
| Ostatni potwierdzony deploy job | workflow #913 dla SHA `1c90622e...`; post-deploy audyty pominięte |
| Otwarte Issues | 7 — #112, #113, #115, #130, #131, #134, #135 |

### Ostatnie scalenia

| PR | Zakres | Stan / commit |
|---|---|---|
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

## 2. CI i wdrożenie

### Ostatnie potwierdzenia CI i deployu

- **Główny commit:** `1c90622e34836743993b948f60ea87a7b30a4f07`.
- **CI main:** workflow #913, [run #913](https://github.com/skippy91-pl/idleclans-market-scanner/actions/runs/46173594121), event `workflow_dispatch`, zakończony `SUCCESS` 2026-11-28 18:04:59 UTC.
- Job „Lint, tests and syntax” zakończył się `SUCCESS`; sukces potwierdzono dla audytu zależności pip-audit, Ruff, Ruff security/simplification, mypy, vulture, xenon, obu regresji DOM HELM, unittest, pytest, bramki coverage i py_compile.
- Job „Deploy tested main to VPS” zakończył się `SUCCESS`; kroki stage release, backup aktywnej bazy oraz instalacji skryptów z rollbackiem zakończyły się sukcesem.
- Joby „Safe SSH connectivity test”, „Read-only scanner state audit” i „Read-only post-deploy and historical-data audit” zostały pominięte (`SKIPPED`). Nie ma więc dowodu z tego runu na aktualny stan usług, dostępność HELM ani poprawność telemetryki po wdrożeniu.
- Push workflow dla tego SHA (`46172765424`) również zakończył lint/test job sukcesem; deploy i audyty zostały pominięte.
- CI PR #145: run `46167949805` zakończony `SUCCESS` przed merge. PR #145 został następnie scalony 2026-11-28 17:52:08 UTC.
- Nie podaję liczby testów ani procentu coverage bez odczytu logów zawierających wartości liczbowe. Status SUCCESS dotyczy kroków workflow, nie niezależnej oceny poprawności biznesowej.

### Bieżący stan wdrożenia

- Kod na `main` obejmuje poprawkę aktywnego cyklu BUY z PR #145.
- Workflow #913 potwierdza sukces joba dostarczającego release na VPS. Nie oznacza to automatycznie, że `helm-dashboard.service` działa i odpowiada poprawnie.
- Brak świeżego potwierdzenia stanu `systemd`, endpointu HELM, ACL Tailscale, RSS procesu i danych telemetrycznych. Odpowiednie joby audytowe w runie #913 były `SKIPPED`.
- W tej aktualizacji nie wykonywano SSH, nie uruchamiano workflow i nie odczytywano ani nie modyfikowano produkcyjnych baz danych.

### Market-depth pilot

Siedmiodniowe okno zbierania danych zakończyło się **2026-11-04 23:17 UTC**. Werdykt pilotażu pozostaje **NO-GO** dla zmian produkcyjnego rankingu i progów; szczegóły są w [raporcie końcowym](docs/MARKET_DEPTH_PILOT_7D_RESULTS_2026-11-05.md).

Przed tym housekeeping PR workflow [run #439](https://github.com/skippy91-pl/idleclans-market-scanner/actions/runs/44918617598) zakończył się statusem SUCCESS, ale bramka czasu pominęła checkout, capture i upload artefaktów. W tym PR pozostawiono wyłącznie ręczny wyzwalacz `workflow_dispatch`; ręczny dispatch jawnie omija historyczną bramkę dat pilota. Harmonogram godzinowy został usunięty. Skrypt `tools/capture_market_depth_snapshot.py` oraz jego testy regresyjne pozostają bez zmian i mogą być uruchamiane ręcznie.

## 3. Architektura i decyzje produkcyjne

## 1. Bieżący stan repozytorium

| Element | Stan |
|---|---|
| Gałąź główna | `main` |
| Bazowy HEAD `main` | `2de8b7c8f4b90deb504a4345f015d89c2edd9204` |
| Ostatni commit | merge wspólnej ścieżki historii rynku PR #122 |
| Otwarte Pull Requesty | 1 — #123 (workflow market-history path) |
| Ostatni scalony PR | #122 (wspólna ścieżka historii rynku) |
| Ostatni potwierdzony deploy | run #677 na starszym SHA; redeploy `a15dd71` niepotwierdzony |

### Ostatnie scalenia

| PR | Zakres | Stan / commit |
|---|---|---|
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
| [#105](https://github.com/skippy91-pl/idleclans-market-scanner/pull/105) | Ładownia zapasów, advisor sprzedaży, izolowane tabele i interfejs mobile-first | Scalony; moduł jest na `main`, deploy niepotwierdzony |
| [#106](https://github.com/skippy91-pl/idleclans-market-scanner/pull/106) | Próba PR follow-up z nieaktualną historią gałęzi | Zamknięty bez merge; zastąpiony przez #107 |
| [#107](https://github.com/skippy91-pl/idleclans-market-scanner/pull/107) | Dopisanie `tools/helm_inventory.py` do walidacji, stage, backupu i instalacji deployu | Scalony; `a15dd71ed63ace138df4cde59d1aa262e9ee4139`; CI #796 SUCCESS |
| [#118](https://github.com/skippy91-pl/idleclans-market-scanner/pull/118) | Diagnostyka read-only `market_history.db` i fail-closed w Ładowni | Scalony; CI #818 SUCCESS; deploy niepotwierdzony |
| [#121](https://github.com/skippy91-pl/idleclans-market-scanner/pull/121) | Rejestracja issue #120 w Known Issues | Scalony; `df8caac2ee318a1b197ffe96727f50cf64a853a4` |
| [#122](https://github.com/skippy91-pl/idleclans-market-scanner/pull/122) | Wspólna ścieżka historii rynku w HELM/skanerach (issue #113) | Scalony; `2de8b7c8f4b90deb504a4345f015d89c2edd9204` |

Listę starych branchy pominięto celowo: nie jest źródłem bieżącego statusu i szybko się dezaktualizuje.

## 2. CI i wdrożenie

### Ostatnie potwierdzenia CI i deployu

PR #107, [run #796](https://github.com/skippy91-pl/idleclans-market-scanner/actions/runs/45466767311), zakończył się SUCCESS na head `06764a940a1213a27603c8a6122e5953a7c521bb` przed merge. Przeszły lint, audyt zależności, mypy, vulture, Xenon, test DOM, unittest, pytest, coverage i kompilacja. PR #105 również miał zielony run #792 przed merge.

Ostatni potwierdzony deploy pozostaje historycznym workflow [#677](https://github.com/skippy91-pl/idleclans-market-scanner/actions/runs/44915289395) dla starszego SHA `bd3b96f21bbe1f65b4284d5a561e7533317ed31f` (2026-11-21 14:45:45 UTC). Nie jest dowodem wdrożenia aktualnego `main`.

Weryfikacja regresyjna PR #93, [run #675](https://github.com/skippy91-pl/idleclans-market-scanner/actions/runs/44914120283), zakończyła się sukcesem przed scaleniem:

- `unittest`: **571 testów**, wynik OK;
- `pytest`: SUCCESS;
- coverage pakietu `idleclans_market_flipper/*`: **97%**;
- Ruff, kontrole S/SIM/C4, mypy, vulture, Xenon, pip-audit i py_compile: SUCCESS.

Workflow `ci-deploy.yml` egzekwuje obecnie minimum **96% coverage** dla pakietu Market Flipper. Kontrakt `AGENTS.md` nadal opisuje próg 90%; rozbieżność dokumentacji jakości pozostaje poza zakresem tego housekeeping PR.

### Bieżący stan wdrożenia

- PR #105 scala moduł Ładowni do `main`; PR #107 dodał `tools/helm_inventory.py` do stagingu release, walidacji obecności, `py_compile`, backupu istniejącego pliku i atomowej instalacji z rollbackiem.
- Wcześniejsza próba deployu zakończyła smoke test błędem `ModuleNotFoundError: tools.helm_inventory`; workflow przywrócił poprzedni kod i zgłosił, że produkcyjna baza SQLite nie została zmieniona.
- Po merge PR #107 nie ma potwierdzonego uruchomienia deployu dla aktualnego `main` (`a15dd71...`). Wdrożenie i aktywność HELM na VPS pozostają niepotwierdzone.
- Run #677 dokumentuje jedynie stan hosta i pakietu z 2026-11-21. Bieżące jednostki, Tailscale ACL, dostępność dashboardu i RSS wymagają świeżej, jawnie autoryzowanej weryfikacji operacyjnej.
- Pipeline nie instaluje ani nie uruchamia `helm-dashboard.service`; dostarcza plik jednostki do katalogu projektu.
- Wdrożenie kodu nie modyfikuje aktywnych baz. Nie zmieniono UFW, Oracle Security List, Tailscale ACL, crona ani istniejących jednostek systemd.

### Market-depth pilot

Siedmiodniowe okno zbierania danych zakończyło się **2026-11-04 23:17 UTC**. Werdykt pilotażu pozostaje **NO-GO** dla zmian produkcyjnego rankingu i progów; szczegóły są w [raporcie końcowym](docs/MARKET_DEPTH_PILOT_7D_RESULTS_2026-11-05.md).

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
- Ręczne tworzenie i zamykanie cykli z faktycznym przychodem netto oraz faktycznym kosztem zakupu.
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

Kod HELM, Ładowni i wspólnego resolvera historii rynku znajduje się na `main` (`1c90622e...`). Stan procesu `helm-dashboard.service`, konfiguracja hosta, Tailscale ACL, uprawnienia baz, dostępność endpointu i pomiar RSS wymagają odrębnej weryfikacji operacyjnej.

Szczegóły architektury, endpointów i konfiguracji są w [docs/HELM_DASHBOARD.md](docs/HELM_DASHBOARD.md).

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

Pochodzenie danych, reguły kwalifikacji i ograniczenia katalogu opisuje [docs/crafting-recipe-catalog.md](docs/crafting-recipe-catalog.md).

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

- Ostatni potwierdzony pełny job CI dla `main`: workflow #913, run `46173594121`, SHA `1c90622e...` — `SUCCESS`. Obejmuje pip-audit, Ruff, kontrole bezpieczeństwa i uproszczeń, mypy, vulture, xenon, testy DOM HELM Vault/Ledger, unittest, pytest, coverage gate i py_compile.
- Job deployu w tym samym workflow #913 również zakończył się `SUCCESS`; nie oznacza to potwierdzenia stanu usługi HELM ani odbioru runtime, ponieważ trzy joby audytu połączenia, skanera i post-deploy były `SKIPPED`.
- Blokujące narzędzia CI: `pip-audit`, Ruff, Ruff S/SIM/C4, `mypy`, `vulture`, `xenon`, `unittest`, Coverage.py i `py_compile`.
- Workflow `ci-deploy.yml` egzekwuje minimum 96% coverage dla `idleclans_market_flipper/*`; `AGENTS.md` nadal dokumentuje próg 90%. Rozbieżność kontraktu i workflow pozostaje długiem dokumentacyjnym do osobnej synchronizacji.
- Ruff format check jest raportem informacyjnym; nie uruchamiać globalnego formatowania bez osobnej zgody.
- Zależności produkcyjne znajdują się w `requirements.txt`; narzędzia deweloperskie CI są instalowane osobno.
- Nazwy zmiennych środowiskowych rozpoznawanych przez skanery: `DISCORD_WEBHOOK_URL`, `DISCORD_CRAFTING_WEBHOOK_URL`, `UPTIME_KUMA_MARKET_SCANNER_PUSH_URL`, `UPTIME_KUMA_MARKET_TRENDS_PUSH_URL`, `MIN_PROFIT_MARGIN_PCT`, `MIN_BUY_PRICE`, `MIN_DAILY_VOLUME`, `MEGA_FLIP_MARGIN_PCT`.
- HELM rozpoznaje: `HELM_BIND_HOST`, `HELM_PORT`, `HELM_BASE_URL`, `HELM_DB_PATH`, `HELM_JOURNAL_DB_PATH`, `IDLECLANS_CACHE_DB`, `MARKET_HISTORY_DB_PATH`, `HELM_SKIP_AFTER_HOURS`, `HELM_SYSTEMD_UNITS`.
- Dokumentacja wymienia nazwy zmiennych, nigdy ich wartości.

Podstawowa komenda regresji: `python -m unittest discover -s tests -v`. Pełny zestaw komend CI znajduje się w [AGENTS.md](AGENTS.md).

## 8. Następny punkt pracy

**FEATURE FREEZE — aktywny.** Nie planujemy nowych modułów ani rozszerzeń funkcjonalnych do czasu pełnej stabilizacji, zakończenia testów integracyjnych cross-module oraz potwierdzenia działania istniejących usług w produkcji.

Dozwolone prace w tym okresie:

1. `fix/*` — naprawa błędów, telemetrii i połączeń read-only.
2. `test/*` — testy integracyjne pomiędzy istniejącymi modułami.
3. `docs/*` — synchronizacja dokumentacji ze stanem repozytorium i wdrożeń.

### Otwarte prace i warunki domknięcia

| Issue | Stan | Następny warunek |
|---|---|---|
| [#130](https://github.com/skippy91-pl/idleclans-market-scanner/issues/130) | OPEN | Dokończyć audyt integralności SQLite, WAL, współbieżności i CAS. |
| [#131](https://github.com/skippy91-pl/idleclans-market-scanner/issues/131) | OPEN | Dokończyć audyt zasobów runtime, odporności API i zachowania systemd. |
| [#134](https://github.com/skippy91-pl/idleclans-market-scanner/issues/134) | OPEN | Dokończyć audyt izolacji testów, ostrzeżeń pytest i złożoności. |
| [#135](https://github.com/skippy91-pl/idleclans-market-scanner/issues/135) | OPEN | Dokończyć audyt bezpieczeństwa deployu i odzyskiwania usługi systemd po restarcie. |
| [#113](https://github.com/skippy91-pl/idleclans-market-scanner/issues/113) | OPEN | Potwierdzić produkcyjną ścieżkę bazy historii i telemetrykę po wdrożeniu; audyt run #913 był pominięty. |
| [#112](https://github.com/skippy91-pl/idleclans-market-scanner/issues/112) | OPEN | Implementacja poprawki znajduje się w scalonym PR #145; potwierdzić odbiór i formalnie zamknąć Issue. |
| [#115](https://github.com/skippy91-pl/idleclans-market-scanner/issues/115) | OPEN | Implementacja telemetrii oneshot/timer znajduje się w scalonym PR #144; potwierdzić odbiór i formalnie zamknąć Issue. |

Najbliższy obszar operacyjny to zakończenie czterech audytów stabilizacyjnych (#130, #131, #134, #135) oraz niezależne, read-only potwierdzenie stanu HELM i historii rynku. Prace na VPS, migracja produkcyjnej bazy i deploy wymagają osobnego, jednoznacznego upoważnienia operatora.

## 9. Dokumenty referencyjne

- [Kontrakt operacyjny agenta](AGENTS.md)
- [Plan dalszej realizacji](PLAN_REALIZACJI.md)
- [Specyfikacja skryptów](docs/SCRIPT_SPECIFICATIONS.md)
- [HELM — dashboard i operacje](docs/HELM_DASHBOARD.md)
- [Instrukcja Market Flipper](docs/MARKET_FLIPPER_QUICKSTART.md)
- [Projekt i ograniczenia Market Flipper](docs/MARKET_FLIPPER_DESIGN.md)
- [Kontrakt API rynku](docs/MARKET_API_CONTRACT.md)
- [Katalog receptur](docs/crafting-recipe-catalog.md)
- [Wyniki 7-dniowego pilotażu market-depth](docs/MARKET_DEPTH_PILOT_7D_RESULTS_2026-11-05.md)
