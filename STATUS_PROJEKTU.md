# Status projektu — IdleClans Market Suite

**Stan na:** 2026-11-14  
**Ostatni audytowany stan kodu na `main`:** `cec4251a7e64f2610f65f3fa16d18f63a970b5e4`  
**Źródło prawdy:** wyłącznie ten dokument. Starsze checkpointy w Issues, planach i raportach historycznych nie opisują bieżącego stanu.

## Bieżący stan repozytorium i ostatnie kamienie milowe

| PR | Zakres | Stan | Commit scalający |
|---|---|---|---|
| [#27](https://github.com/skippy91-pl/idleclans-market-scanner/pull/27) | Izolacja testów i kontrakt klienta API | Scalony | `d79266305cdcd144c4fce27973fbb3261f8ec483` |
| [#35](https://github.com/skippy91-pl/idleclans-market-scanner/pull/35) | Raport i metodologia 7-dniowego pilotażu market-depth | Scalony | `735d07ac1d7ec175112409da8344893b01ff2618` |
| [#48](https://github.com/skippy91-pl/idleclans-market-scanner/pull/48) | Informacyjne baseline Ruff Format i branch coverage w CI | Scalony squash | `f998b2d00e3ccde10a5bd49ceac15bcbf348f00b` |
| [#49](https://github.com/skippy91-pl/idleclans-market-scanner/pull/49) | Konsolidacja dokumentacji i handoffu agenta | Scalony squash | `2cdf3f1f714949c2572e243ebbbc871244557299` |
| [#50](https://github.com/skippy91-pl/idleclans-market-scanner/pull/50) | Rozszerzenie testów API/core i branch coverage | Scalony squash | `66deef548eeda762759b7ecb2d9e6e964bd5f93b` |
| [#51](https://github.com/skippy91-pl/idleclans-market-scanner/pull/51) | Ocena wykonalności realizacji i widocznej płynności Market Flippera | Scalony squash | `cf07b4e6f29fc289ecfde769bbaa6fc7080a17e1` |
| [#52](https://github.com/skippy91-pl/idleclans-market-scanner/pull/52) | Synchronizacja dokumentacji po PR #51 | Scalony squash | `257e6597da0e74e627c46078be214a1bbb315cd1` |
| [#53](https://github.com/skippy91-pl/idleclans-market-scanner/pull/53) | Status płynności w powiadomieniach i analiza progów | Scalony squash | `2b1b41495dcc4172f185fa015944cc729a3e07f9` |
| [#54](https://github.com/skippy91-pl/idleclans-market-scanner/pull/54) | Domknięcie przepływu CLI Market Flipper i ilości powiadomień Discord | Scalony squash | `f991f3af01ca857dcbbd6ab58a12d83106b97cfc` |
| [#55](https://github.com/skippy91-pl/idleclans-market-scanner/pull/55) | Priorytetowe pozycjonowanie pasywne Market Flipper (Undercut ±tick) | Scalony squash | `a91ae6d7b622e86704476b4ba1368b78b16e2556` |
| [#56](https://github.com/skippy91-pl/idleclans-market-scanner/pull/56) | Synchronizacja dokumentacji po PR #55 | Scalony squash | `c125430104cf1d81cdcfbc11f04d6ee3d0282af6` |
| [#58](https://github.com/skippy91-pl/idleclans-market-scanner/pull/58) | Fundament danych i walidacja grafu receptur Crafting Arbitrage | Scalony squash | `c10f7bd6640288221b89bc78b38bac2d3b22ab81` |
| [#59](https://github.com/skippy91-pl/idleclans-market-scanner/pull/59) | Silnik deterministycznej wyceny Crafting Arbitrage V3 | Scalony squash | `cec4251a7e64f2610f65f3fa16d18f63a970b5e4` |
| [#60](https://github.com/skippy91-pl/idleclans-market-scanner/pull/60) | Analiza wrażliwości V3.1 i offline CLI Crafting Arbitrage | Otwarty, CI weryfikuje 9 bramek | — |

PR #49 uporządkował hierarchię dokumentów i protokół pracy agenta. PR #50 zwiększył pokrycie testami parserów i analizy księgi. PR #51 dodał ocenę wielopoziomowej głębokości i natychmiastowego sweepu. PR #52 zsynchronizował dokumentację po PR #51, PR #53 wdrożył stan powiadomień per przedmiot/ilość oraz analizę progów świadomą widocznej płynności, a PR #54 domknął przepływ ilości rekomendacji przez CLI, migawkę, stan i payload Discord. PR #55 dodał priorytetowe pozycjonowanie pasywne `Undercut ±tick`: `priority_passive` wycenia BUY po `best_bid + undercut_ticks` i SELL po `best_ask - undercut_ticks`, zachowując Top 1 jako bazę. PR #55 został scalony squash. PR #56 zsynchronizował dokumentację po PR #55 i został scalony squash na `c125430104cf1d81cdcfbc11f04d6ee3d0282af6`, który stanowi ostatni audytowany stan kodu.

Etap 1 Crafting Arbitrage został scalony w PR #58 na `main` jako `c10f7bd6640288221b89bc78b38bac2d3b22ab81`. Katalog `data/crafting_recipes.json` zawiera 10 podstawowych receptur tartacznych od `Spruce plank` do `Magical plank`; moduł `crafting_recipes.py` zapewnia niemutowalne modele, walidację grafu i rozwijanie zapotrzebowania z zaokrąglaniem partii pośrednich. Test `tests/test_holdout_guard.py` skanuje aktywny pakiet i blokuje odwołania do ścieżek `holdout`.

Etap 2 Crafting Arbitrage V3 został scalony squash w PR #59 na `main` jako `cec4251a7e64f2610f65f3fa16d18f63a970b5e4`. Silnik wycenia zamrożone księgi ofert w wariantach `instant` i `passive`, uwzględnia koszty craftingu, podatek, wielopoziomowy sweep ASK/BID, maksymalną wykonalną partię, wąskie gardło, `net_profit`, `roi_pct` i `gp_per_hour`. Testy obejmują sweep, płynność i determinizm; analiza V3.1 i CLI została domknięta w bieżącym PR #60.

Etap 3 Crafting Arbitrage V3.1 + CLI jest realizowany w PR #60 na gałęzi `feat/crafting-arbitrage-v3-1-cli`. Moduł `crafting_sensitivity.py` udostępnia pięć deterministycznych scenariuszy, skaluje ASK składników i BID/ASK produktu na kopii migawki oraz uznaje recepturę za odporną wyłącznie przy pełnej wykonalności i dodatnim zysku netto we wszystkich scenariuszach. Offline CLI `tools/crafting_arbitrage.py` obsługuje tryby `instant`, `passive` i `both`, raport tabelaryczny, pięć scenariuszy V3.1 oraz JSON. Testy obejmują pięć scenariuszy, nadpisanie podatku, niezmienność migawki, testy integracyjne CLI i dwa niezmienniki Hypothesis. Lokalny branch-coverage `crafting_sensitivity.py` wynosi 100%; status 9 bramek CI jest śledzony w PR #60. PR pozostaje otwarty i nie jest scalony.

Katalog `data/crafting_recipes.json` został rozszerzony do dokładnie 36 receptur: 11 tartacznych, 10 hutniczych, 7 z rodziny `Leather gear` i 8 mikstur `Brewing`. Dodano `Ignis heartwood` (1 `Ignis log`, 1 wynik, 131.25 s); pole `crafting_fee` pozostaje równe 0 przy założeniu aktywnego ulepszenia `Plank bargain` na Tier 3, które redukuje koszt zadań Carpentry o 100% (bazowy koszt `Ignis heartwood` wynosi 175 gp). Źródło: [Idle Clans Wiki — Carpentry](https://idleclans.wiki/w/Carpentry); testy sprawdzają dokładną liczbę, składniki i czas receptury oraz przejście całego katalogu przez `evaluate_recipes(...)`.

## Niezmienne decyzje produkcyjne

- `market_scanner.py` i `analyze_market_trends.py` pozostają w trybie utrzymaniowym.
- Ranking produkcyjny i próg marży `8%` pozostają bez zmian. Ich modyfikacja wymaga osobnej, wyraźnej decyzji operatora.
- 7-dniowy pilot market-depth zakończył się decyzją **NO-GO** dla zmian produkcyjnych. Wynik pilotażu nie stanowi zgody na zmianę rankingu, progu 8% ani wznowienie programu pilotażowego.
- Market Flipper jest głównym kierunkiem rozwoju. Rekomendacje opisują potencjał i warunki widoczne w migawce, nie gwarantowany fill. Handel pozostaje ręczny.
- Samo scalenie PR-a nie jest zgodą na wdrożenie, uruchomienie workflow deployu ani kontakt z VPS.

## Kontrakty danych i modułu Market Flipper

### Market Scanner / Trend Analyzer

Kontrakt `get_comprehensive_depth_and_capital()` w `analyze_market_trends.py`, utrwalony testami w PR #27, rozróżnia brak danych od prawidłowo pustej księgi:

- błąd transportu, HTTP, JSON lub nieprawidłowa struktura: `None`, prezentowane jako `n/d`;
- prawidłowa odpowiedź zawierająca puste listy ofert: metryki `0`;
- nie wolno zastępować awarii transportu/serwera zerowymi cenami, wolumenem ani kapitałem.

### Market Flipper

- `idleclans_market_flipper/api.py` pobiera dane rynku żądaniami GET. Moduł nie składa, nie edytuje, nie anuluje ani nie odbiera ofert.
- `core.py` zachowuje kompatybilne pola raportu i rozdziela `reference_prices` (pasywne ceny referencyjne Top 1, surowy spread i potencjał po podatku) od `quantity_scenarios[*].execution_feasibility`.
- `quantity_scenarios[*].priority_passive` (bieżąca gałąź rozwojowa) dodaje wycenę pasywnego pozycjonowania `best_bid + undercut_ticks` / `best_ask - undercut_ticks` bez modyfikowania `reference_prices`. Wariant jest jawnie niewykonalny dla `undercut_ticks == 0`, niepełnej księgi lub spreadu zbyt wąskiego; przy dodatnim spreadzie oblicza wymagany kapitał, przychód po 1%/ustawionym podatku, `net_profit`, `net_roi_pct` i `profitable`.
- `execution_feasibility` ocenia wszystkie zwrócone poziomy ASK dla wejścia i BID dla wyjścia. Raportuje `sufficient_visible_liquidity`, `liquidity_limited` albo `incomplete_book`, widoczne i brakujące ilości, fill ratio oraz VWAP.
- PnL sweepu jest podawany tylko przy pełnym pokryciu żądanej ilości po obu stronach. Jedna sekwencyjna migawka nie jest prawdopodobieństwem fillu, gwarancją realizacji, pozycją FIFO, ETA ani zrealizowaną transakcją.
- `discord.py` kwalifikuje nowe raporty do rekomendacji tylko przy dodatnim potencjale pasywnego Top 1 i wystarczającej widocznej płynności dla wymaganej ilości. Ograniczone i niekompletne księgi trafiają do osobnego ostrzeżenia, nie do listy rekomendacji. Zachowana jest obsługa starszych raportów bez nowych pól.
- Dla `priority_passive` Discord zachowuje Top 1 jako główny plan i dodaje wyłącznie linię porównawczą dla wariantu wykonalnego i zyskownego; wąski spread lub nieopłacalność po podatku są oznaczane tekstowo. Brak nowego pola w starszych raportach nie zmienia ich renderowania.
- `notification_state.py` utrzymuje tabelę `recommendation_state_v2` z kluczem `(item_id, quantity)`, status płynności, aktywność, oczekujące zdarzenie, czas ostatniego skutecznego alertu i bazowy zysk. Migracja v1 przypisuje stare rekordy do domyślnej ilości i statusu `legacy_top1`. Ograniczona/niekompletna płynność nie uruchamia cooldownu; czas i baseline przesuwają się dopiero po potwierdzonym POST Discord.
- `thresholds.py` analizuje `reference_prices` i `execution_feasibility` offline. Nowe raporty wymagają `sufficient_visible_liquidity`, pełnego pokrycia ilości oraz zgodnego `requested_quantity`; historyczne raporty bez `execution_feasibility` zachowują regułę Top 1. Wyniki obejmują statusy, fill ratio, VWAP i agregację per snapshot/item/ilość.
- `journal.py` zapisuje wyłącznie ręcznie zaobserwowane zdarzenia ofert i rzeczywiste zmiany salda złota. Symulowany sweep ani szacowany PnL nie są księgowane jako realizacja.

## Jakość i CI

Weryfikacja zmian PR #55: [GitHub Actions CI #348](https://github.com/skippy91-pl/idleclans-market-scanner/actions), HEAD gałęzi PR przed scaleniem, wynik **success**. Pełny zestaw regresyjny wykonał **307 testów** `unittest`; `ruff check` i kompilacja przeszły. Metryki Coverage.py: `core.py` — 100% branch coverage (216 instrukcji, 96 gałęzi, bez niepokrytych i częściowo pokrytych gałęzi); `discord.py` — 91% Cover (184 instrukcje, 84 gałęzie); `tools/market_flipper.py` — 98% Cover (143 instrukcje, 38 gałęzi). Kolumna Cover łączy pokrycie instrukcji i gałęzi; tylko metryka `core.py` jest tu raportowana jako branch coverage.

PR #56 został scalony squash na `main` jako `c125430104cf1d81cdcfbc11f04d6ee3d0282af6`. GitHub Actions [run #352](https://github.com/skippy91-pl/idleclans-market-scanner/actions/runs/43590110586) został uruchomiony zdarzeniem `workflow_dispatch` dla tego SHA i zakończył się wynikiem **success**. Job `Lint, tests and syntax` wykonał 307 testów `unittest`, `ruff check` i kompilację modułów. Job `Deploy tested main to VPS` zakończył się **success**. Udane były również `Read-only scanner state audit` oraz `Read-only post-deploy and historical-data audit`. `Safe SSH connectivity test` został pominięty (`skipped`); nie był warunkiem udanego deployu. Run #352 jest źródłem potwierdzenia wdrożenia na VPS z 2026-11-14.

| Metryka / moduł | Wynik | Interpretacja |
|---|---:|---|
| Testy regresyjne | **307** | Pełny zestaw `unittest`, CI #352 success |
| `core.py` | 100% branch coverage | 216 instrukcji, 96 gałęzi; 0 niepokrytych i częściowo pokrytych gałęzi |
| `discord.py` | 91% Cover | 184 instrukcje, 84 gałęzie; Coverage.py łączy instrukcje i gałęzie |
| `tools/market_flipper.py` | 98% Cover | 143 instrukcje, 38 gałęzi; Coverage.py łączy instrukcje i gałęzie |
| Ruff | `ruff==0.17.5`, `E/F/I/B/UP` | `ruff check` przechodzi |
| Ruff — aktywny kod | `S/SIM/C4` w `idleclans_market_flipper/` i `tools/`; `SIM/C4` w `tests/` | Dodatkowe kontrole bezpieczeństwa i uproszczeń |
| mypy | `--ignore-missing-imports idleclans_market_flipper tools` | Statyczna kontrola typów aktywnych modułów |
| vulture | `idleclans_market_flipper tools --min-confidence 80` | Kontrola potencjalnie martwego kodu; świadome wyjątki przez whitelistę |
| Hypothesis | `tests/test_market_flipper_properties.py` | Pięć testów własnościowych generujących przypadki dla zysku, spreadu, płynności i determinizmu |
| Xenon | `--max-absolute C --max-modules B --max-average B idleclans_market_flipper tools/market_flipper.py` | Blokujące limity złożoności aktywnego kodu |
| pip-audit | `pip-audit -r requirements.txt` | Blokujący audyt luk zależności produkcyjnych |
| Coverage.py | `coverage report --include="idleclans_market_flipper/*" --fail-under=90` | Blokujący próg pokrycia pakietu: minimum 90% |
| Ruff Format | 17 plików do formatowania | Globalny raport `ruff format --check .` jest informacyjny i nieblokujący; nie wykonuj masowego formatowania |

Raport `ruff format --check .` wskazuje 17 pozostałych historycznie nieformatowanych plików (15 testów i 2 chronione moduły). Jest to baseline informacyjny, a nie blokująca bramka CI. Nie należy wykonywać masowego formatowania w ramach niezwiązanego zadania.

CI instaluje narzędzia deweloperskie niezależnie od `requirements.txt`: `ruff==0.17.5`, `coverage`, `mypy`, `vulture`, `hypothesis`, `xenon` i `pip-audit`; plik `requirements.txt` pozostaje wyłącznie listą zależności produkcyjnych. Poza globalnym `ruff check` aktywne katalogi przechodzą rozszerzone reguły `S/SIM/C4` (kod) oraz `SIM/C4` (testy); `mypy` i `vulture` obejmują `idleclans_market_flipper/` oraz `tools/`. `pip-audit -r requirements.txt` audytuje zależności produkcyjne, a Xenon egzekwuje limity złożoności `C/B/B` wyłącznie w pakiecie `idleclans_market_flipper/` oraz aktywnym CLI `tools/market_flipper.py`; archiwalne i audytowe skrypty w pozostałej części `tools/` są poza tym strażnikiem. `tests/test_market_flipper_properties.py` używa Hypothesis do generowania przypadków dla niezmienników silnika. Coverage.py uruchamia pełny zestaw z pomiarem gałęzi i blokuje CI, gdy `coverage report --include="idleclans_market_flipper/*" --fail-under=90` nie osiąga 90%. Lokalny sandbox nie ma dostępu do sieci ani DNS; pełne bramki wykonuje GitHub Actions.

## Dokumenty źródłowe pilotażu

- [Dokument i prerejestracja 7-dniowego pilotażu](docs/MARKET_DEPTH_PILOT_7D_2026-10-28.md)
- [Metodologia i pochodzenie wyników](docs/MARKET_DEPTH_PILOT_7D_METHODOLOGY_2026-11-05.md)
- [Raport końcowy i werdykt NO-GO](docs/MARKET_DEPTH_PILOT_7D_RESULTS_2026-11-05.md)

## Punkt startowy dla kolejnej sesji (Handoff)

Przed rozpoczęciem każdego zadania agent ponownie wykonuje protokół z [AGENTS.md](AGENTS.md).

1. **Market Flipper — walidacja ręcznych realizacji:** porównać potencjał Top 1 i wariant priorytetowy `priority_passive` z rzeczywistymi zdarzeniami z `journal.py`, wykorzystując wyłącznie ręcznie przekazane fille i rzeczywiste zmiany złota. Nie wyciągać wniosków o FIFO, ETA ani fill probability z pojedynczej migawki.
2. **Crafting Arbitrage V3/V3.1 — rozwój offline:** V3 i V3.1 wraz z CLI są przygotowane/realizowane przez PR #59 i #60. Dalsze prace pozostają offline, bez automatycznego handlu; PR #60 czeka na komplet zielonych bramek CI i jawny przegląd przed ewentualnym scaleniem.

Niezmienne decyzje produkcyjne pozostają bez zmian: **NO-GO** dla modyfikacji rankingu produkcyjnego i progu marży `8%` oraz dla wznowienia pilotażu market-depth bez nowej hipotezy i jawnej decyzji operatora. Handel Market Flipperem pozostaje ręczny.

Gałąź `feat/crafting-snapshot-workflow` dodaje izolowany workflow `.github/workflows/crafting-snapshot-check.yml` oraz skrypt pobierający wyłącznie publiczne księgi ofert GET dla przedmiotów wymaganych przez katalog 36 receptur.
Workflow jest uruchamiany wyłącznie ręcznie, korzysta z katalogu tymczasowego `/tmp/ic_crafting_probe` i nie odczytuje ani nie modyfikuje zasobów produkcyjnych.

Uruchomienie workflow snapshotowego #43646593644 na `main` zakończyło się błędem `ModuleNotFoundError: No module named 'idleclans_market_flipper'` podczas uruchamiania skryptu fetchującego z katalogu tymczasowego. Przygotowana poprawka dodaje bootstrap katalogu runtime do `sys.path` oraz offline test uruchomienia CLI spoza katalogu roboczego repozytorium.


Weryfikacja Idle Clans Wiki potwierdziła, że `Basilisk scale` (#832), `Basilisk scale coat` (#834), `Ignis log` (#912), `Ignis heartwood` (#913), `Otherworldly ore` (#926) i `Otherworldly bar` (#927) mają `Tradeable: Yes`; katalog zachowuje wszystkie 36 receptur, a `Ignis heartwood` wymaga trzech `Ignis log`.
Gałąź `fix/crafting-item-ids-and-metadata` dodaje opcjonalne numeryczne identyfikatory do receptur, poprawia nazwę wejścia `Normal log` oraz pozwala fetcherowi ostrzegać i pomijać brakujące lub niedostępne księgi, zachowując migawkę pozostałych przedmiotów.

## 2026-11-15 — Pełny katalog receptur Crafting Arbitrage

Gałąź `feat/complete-crafting-catalog-168` rozszerza katalog z 36 do **168 zweryfikowanych receptur** z sześciu grup konfiguracji gry:

| Grupa konfiguracji | Receptury |
|---|---:|
| Carpentry | 11 |
| Smithing | 74 |
| Crafting | 34 |
| Brewing | 11 |
| Cooking | 26 |
| ItemCreation (Item creation / Invocation) | 12 |
| **Razem** | **168** |

Źródłem identyfikatorów, składników, ilości wyniku i czasów bazowych jest publiczny eksport Clanlytics `items.json` + `tasks.json` (eksport repozytorium z 2026-05-26). Rekordy nowszych/istotnych receptur sprawdzono dodatkowo względem stron Idle Clans Wiki dostępnych 2026-11-15. Każdy wynik i każdy składnik w katalogu ma jawny `ItemId`; walidacja dopuszcza prawidłowe ID `0` (Spruce log).

Zasady kwalifikacji:
- uwzględniono aktywne zadania, których `ItemReward` wskazuje istniejący przedmiot z flagami `CanNotBeTraded=false` i `Discontinued=false`;
- pominięto 4 wyłączone zadania Crafting, 12 wyłączonych zadań Brewing, 7 operacji Refinement station bez wyniku rynkowego (`ItemReward=-1`) oraz 1 niehandlowalny wynik Primeval fangblade;
- zachowano 4 receptury, których składnikami są komponenty niehandlowalne (Citadel components #971–973 i Silhenik's seal #982). Fetcher nie pobiera dla nich ksiąg, jeśli bieżące API oznaczy je jako niehandlowalne;
- zachowano 18 natychmiastowych receptur Smithing. Dla czasu 0 wynik GP/hour jest teraz `None` / `n/d`, a nie nieskończoność lub dzielenie przez zero;
- koszt złota Carpentry nadal wynosi 0 przy istniejącym założeniu aktywnego ulepszenia Plank bargain Tier 3 (100% redukcji kosztu); bez tego ulepszenia model wymaga korekty ustawień;
- poprawiono Platinum bar: 3 Platinum ore + 3 Coal ore.

Fetcher Crafting snapshot sprawdza teraz zarówno `tradeable`, jak i `discontinued` z publicznego `GET /api/Items/metadata`; nie próbuje pobierać ksiąg dla przedmiotów wycofanych. Nie zmieniono Market Flippera, rankingu produkcyjnego ani progu marży 8%. Nie uruchomiono wdrożenia ani workflow deploy.

Dokumentacja pochodzenia i ograniczeń: [docs/crafting-recipe-catalog.md](docs/crafting-recipe-catalog.md).

**Stan weryfikacji:** GitHub Actions run #43700501511 na HEAD `7263646138fedeb31b0b40119504b95f56bdcdc7` zakończył się **success**. Pełny zestaw wykonał 362 testy `unittest`; coverage pakietu `idleclans_market_flipper` wyniósł 96% (moduły `core.py`, `crafting_arbitrage.py`, `crafting_recipes.py` i `crafting_sensitivity.py` mają 100%). Ruff, rozszerzone reguły bezpieczeństwa, mypy, vulture, Xenon, pip-audit i kompilacja modułów przeszły. Joby wdrożeniowe i audytowe pozostały pominięte dla PR. Lokalnego checkoutu nie było, więc testy wykonano i zweryfikowano wyłącznie w GitHub Actions.

Fetcher snapshot ponawia do dwóch razy pobranie pojedynczej księgi po przejściowym błędzie HTTP (429/5xx) lub sieciowym; opóźnienie retry jest parametrem wstrzykiwanym i testy offline używają wartości 1 ms. Natychmiastowe receptury Smithing zachowują `craft_time_seconds: 0`, a ich `GP/h` pozostaje `n/d` (`None`), zgodnie z Idle Clans Wiki.

Skrypt `tools/run_crafting_alert.py` umożliwia lokalną wycenę katalogu receptur na podstawie migawki rynku i analizy wrażliwości V3.1, z wyborem wariantów `instant`/`passive`, progów GP/h oraz trybem `--dry-run` bez żądań HTTP.
Raport Discord obejmuje wyłącznie receptury odporne we wszystkich scenariuszach V3.1, z dodatnim zyskiem netto i wymaganym GP/h; webhook jest pobierany z `DISCORD_CRAFTING_WEBHOOK_URL` z fallbackiem do `DISCORD_WEBHOOK_URL`.

Workflow `ci-deploy.yml` rozszerzono o selektywne dołączanie runtime’u Crafting Arbitrage: trzech skryptów z `tools/` oraz katalogu receptur `data/crafting_recipes.json`, wraz z kompilacją i kontrolą JSON przed instalacją oraz testami CLI po wdrożeniu.
Backup i rollback obejmują te cztery pliki osobno, bez kopiowania całych katalogów ani naruszania pozostałych danych runtime; wdrożenie nie modyfikuje baz `.db`, `.env`, logów, cron ani usług `systemd` głównego skanera.

## Roadmap — Crafting Arbitrage i alerty Discord

Poniższe kamienie milowe są planem dalszego rozwoju modułów `tools/run_crafting_alert.py` i `tools/crafting_arbitrage.py`. Opisują przyszłe prace; nie oznaczają, że wymienione funkcje są już zaimplementowane.

### Etap A — Migracja raportów Discord z tekstu na bogate karty (`embeds`)

Obecny `tools/run_crafting_alert.py` buduje pojedynczą wiadomość tekstową w polu `content` i wysyła ją przez webhook Discord. W tym etapie raport zostanie przeniesiony do ustrukturyzowanego pola `embeds`, z wyglądem spójnym wizualnie z alertami głównego skanera rynku.

Zakres:
- wydzielenie czytelnych sekcji dla wariantów realizacji `instant` i `passive`;
- osobne, jednoznacznie opisane pola dla zysku netto na partię, `ROI`, `GP/h`, `Max batch` oraz wąskiego gardła (`Bottleneck`);
- zachowanie oznaczenia odporności okazji `V3.1 = yes` i kontekstu wyceny, tak aby karta nie sugerowała pewności dla wariantu, który nie przeszedł analizy wrażliwości;
- obsługa pustego wyniku i większej liczby okazji bez utraty czytelności.

Implementacja musi walidować limity API Discorda przed wysłaniem: maksymalnie 10 embedów w jednej wiadomości, 25 pól w pojedynczym embedzie, 256 znaków nazwy pola, 1024 znaki wartości pola, 256 znaków tytułu, 4096 znaków opisu oraz 6000 znaków łącznego tekstu embedów w wiadomości. Raport powinien dzielić wyniki na kolejne embedy lub kontrolowanie pomijać nadmiarowe pozycje z jawną informacją o skróceniu; nie może polegać na odrzuceniu payloadu przez API.

### Etap B — Wielowariantowa wycena dużych partii (500 i 1000 sztuk zamiast wyłącznie 10)

Obecny interfejs CLI udostępnia pojedynczy parametr `--crafts` z domyślną wartością `10`. Etap rozszerzy raportowanie o wiele rozmiarów partii w jednym uruchomieniu, na przykład `--batch-sizes 500,1000`, z zachowaniem dotychczasowej wyceny 10 sztuk jako wariantu bazowego.

Dla każdej okazji oznaczonej `V3.1 = yes` silnik powinien:
- wyliczyć rzeczywistą głębokość księgi ofert i koszt realizacji dla każdego rozmiaru partii z użyciem `VWAP`, a nie ekstrapolacji najlepszej ceny z pierwszego poziomu arkusza;
- pokazać osiągalny `Max batch` oraz wynik wyceny osobno dla 500 i 1000 sztuk;
- wskazać próg wyczerpania płynności na szczycie arkusza, czyli wielkość partii, przy której dostępna ilość najlepszych ofert przestaje wystarczać i realizacja przechodzi na kolejne poziomy cenowe;
- jawnie oznaczyć brak wystarczającej głębokości księgi lub niepełne dane, zamiast przedstawiać nieosiągalną partię jako wykonalną.

CLI powinno przyjmować i walidować listę dodatnich rozmiarów partii, zachować kompatybilność z istniejącym `--crafts` oraz jednoznacznie rozdzielać wyniki według rozmiaru partii i trybu `instant`/`passive`. Każdy wariant nadal podlega filtrowaniu odporności V3.1, dodatniego zysku netto i progów GP/h; raport nie może mieszać wyników liczonych dla różnych wielkości partii.

