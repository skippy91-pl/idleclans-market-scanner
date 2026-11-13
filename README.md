# IdleClans Market Suite

Prywatny projekt narzędzi do analizy rynku Idle Clans. Zawiera trzy niezależnie uruchamiane moduły: **Market Scanner** (wykrywanie okazji i alerty Discord), **Trend Analyzer** (analiza historii, wskaźniki i wykresy) oraz **Market Flipper** (odczyt księgi ofert, pasywne kalkulacje BUY/SELL i ręczny dziennik ofert). Handel pozostaje ręczny.

**Bieżący status prac:** [STATUS_PROJEKTU.md](STATUS_PROJEKTU.md). Market Flipper v0.1 został wdrożony na VPS; właściciel potwierdził poprawne działanie 2026-11-09. **Od 2026-11-09 jest jedynym głównym kierunkiem aktywnego rozwoju.** Market Scanner i Trend Analyzer pozostają w trybie utrzymaniowym. Siedmiodniowy pilot głębokości rynku zakończył się wynikiem **NO-GO dla zmian produkcyjnych**; próg 8% i ranking pozostają bez zmian. [Dokument pilotażu](docs/MARKET_DEPTH_PILOT_7D_2026-10-28.md), [raport wyników](docs/MARKET_DEPTH_PILOT_7D_RESULTS_2026-11-05.md), [metodologia](docs/MARKET_DEPTH_PILOT_7D_METHODOLOGY_2026-11-05.md). Ostatni niezależny audyt read-only pozostałych elementów VPS wykonano 2026-10-27; jego zakres i ograniczenia opisuje [AUDYT_ODCZYTOWY_2026-10-27.md](AUDYT_ODCZYTOWY_2026-10-27.md).


**Nadrzędne reguły projektu:** [ZASADY_PROJEKTU.md](ZASADY_PROJEKTU.md). W razie konfliktu z wcześniejszymi założeniami obowiązuje ten dokument. Zmiany wymagają PR; merge i wdrożenie pozostają pod kontrolą właściciela.

> **Stan produkcji po sprzątaniu (potwierdzenie właściciela, 2026-10-16):** aktywne pozostają `market_trend_analyzer.py` (08:00, 11:00, 14:00, 17:00, 20:00, 23:00) i `market_scanner.py` (09:30, 12:30, 15:30, 18:30, 21:30). Trzy starsze skrypty do monitorowania kamieni milowych/statystyk oraz `/home/ubuntu/market_history.db` zostały usunięte z VPS; wpis crona dla starego analizatora jest zakomentowany. Główna baza projektu przeszła `PRAGMA integrity_check = ok`. Historyczne wyniki audytu sprzed sprzątania są zachowane w `AUDYT_BAZOWY_2026-10-16.md`.

## Ostatni audyt produkcyjny — 2026-10-27

Bazowy workflow [#40555838053](https://github.com/skippy91-pl/idleclans-market-scanner/actions/runs/40555838053) potwierdził zgodność skryptów z main, integralność aktywnej bazy i sprawdzonych kopii oraz zachowanie crona; 108 testów zakończyło się sukcesem. Uzupełniający audyt read-only [#40560022646](https://github.com/skippy91-pl/idleclans-market-scanner/actions/runs/40560022646) zaliczył 113 testów, kompilację i dodatkową inspekcję logów/eksportu; deploy został pominięty.

Logi z audytu 2026-10-27 wskazywały na powtarzające się timeouty przy Uptime Kuma PUSH. Pierwsza diagnostyka ujawniła token PUSH w logu Actions; operator potwierdził później rotację wszystkich tokenów PUSH na VPS oraz aktualizację konfiguracji środowiska. Wykonanie zostało przez operatora zweryfikowane. Wartości sekretów nie są przechowywane w repozytorium. Historyczny eksport ZIP jest osobnym źródłem: ma poprawną integralność, ale nie zawiera historycznej średniej 7d ani podatku, więc nie wspiera wiernego replayu. Niezależny, prerejestrowany pilot 7-dniowy został z kolei zakończony i opisany w [raporcie](docs/MARKET_DEPTH_PILOT_7D_RESULTS_2026-11-05.md) oraz [metodologii](docs/MARKET_DEPTH_PILOT_7D_METHODOLOGY_2026-11-05.md).


## Moduły i środowisko produkcyjne

- `market_scanner.py`: skanuje rynek i wysyła alerty o potencjalnych okazjach.
- `market_trend_analyzer.py`: plik wskazany przez produkcyjny cron do analizy trendów.
- `analyze_market_trends.py`: wersja analizatora utrzymywana w repozytorium i testowana przez CI; na VPS podczas audytu była bajtowo zgodna z plikiem `market_trend_analyzer.py`.
- Katalog projektu na VPS: `/home/ubuntu/my_project`.
- Produkcyjne środowisko Python: `/home/ubuntu/my_project/venv/bin/python`.
- Harmonogram należy sprawdzać przez `crontab -l`. Nie uruchamiaj ręcznie skryptu w tym samym czasie co cron.

Harmonogram odczytany podczas audytu:

| Zadanie | Harmonogram | Log |
|---|---|---|
| Trend Analyzer | 08:00, 11:00, 14:00, 17:00, 20:00, 23:00 | `/home/ubuntu/my_project/market_analyzer.log` |
| Market Scanner | 09:30, 12:30, 15:30, 18:30, 21:30 | `/home/ubuntu/my_project/market_scanner.log` |

Przykłady ręcznego uruchomienia na VPS (wykonują realne operacje):

```bash
cd /home/ubuntu/my_project
./venv/bin/python market_scanner.py
./venv/bin/python market_trend_analyzer.py
```

Uruchomienie skryptów może wykonywać zapytania do API, zapisywać dane i stan lokalny oraz wysyłać powiadomienia. Nie są to testy instalacji i nie należy uruchamiać ich wielokrotnie ani równolegle z cronem.

## Stan baz danych i plików runtime

### Migawka audytu po sprzątaniu — 2026-10-16

Główna baza SQLite pozostaje w `/home/ubuntu/my_project/market_history.db`. Właściciel zweryfikował ją przez Python `sqlite3` w trybie tylko do odczytu; `PRAGMA integrity_check` zwróciło `ok`.

| Tabela | Liczba rekordów po sprzątaniu |
|---|---:|
| `price_history` | 4 410 |
| `market_snapshots` | 3 281 |
| `character_snapshots` | 8 |
| `processed_milestones` | 102 |

Baza `/home/ubuntu/market_history.db` została usunięta z VPS na polecenie właściciela. Jej historyczne 7 553 rekordy `price_history` i 288 rekordów `processed_milestones` nie zostały scalone z bazą projektu. Nie zakładaj, że dane te są dostępne w głównej bazie.

Usunięto również z VPS stare pliki `idleclans_trend_analyzer.py`, `milestone_whale_watcher.py` i `my_character_stats.py`. W cronie wpis dla `idleclans_trend_analyzer.py` jest zakomentowany; pozostałe zadania zostały zachowane.

### Pliki stanu

- `/home/ubuntu/my_project/scanner_state.json` — używany przez aktualny skaner, którego ścieżka jest zakotwiczona w katalogu projektu.
- Osobny `/home/ubuntu/scanner_state.json` został usunięty przez właściciela 2026-10-17 po porównaniu SHA-256; plik w katalogu projektu pozostawiono bez zmian. Pochodzenie usuniętego pliku pozostało nieustalone. Szczegóły: `AUDYT_UZUPELNIAJACY_2026-10-17.md`.

Aktualny `market_scanner.py` i `analyze_market_trends.py` wskazują bazę przez ścieżkę względem katalogu skryptu. Nie commituj baz SQLite ani plików stanu. Zmiany produkcyjne oraz kolejne wdrożenia powinny zachowywać istniejący harmonogram i aktywną bazę, chyba że właściciel osobno zatwierdzi inną operację.

## Jak interpretować alerty rynku

Alert oznacza **kandydata do ręcznej weryfikacji**, a nie gwarantowany zysk ani rekomendację automatycznego zakupu. Przed podjęciem decyzji sprawdź co najmniej:

1. aktualne, dostępne oferty kupna i sprzedaży oraz rzeczywistą różnicę cen;
2. wolumen i płynność rynku; mała liczba transakcji może zniekształcać średnie;
3. okres, z którego pochodzą średnie ceny, i to, czy są porównywalne z aktualną ofertą;
4. podatek, koszty i możliwość sprzedaży przedmiotu po zakładanej cenie.

### Ekstremalne procenty i anomalie

Bardzo wysokie wartości procentowe, zwłaszcza przy niskiej cenie bieżącej, niskim wolumenie lub dużej rozbieżności względem średniej, mogą wynikać z nieaktualnych danych, pojedynczych transakcji albo braku płynności. Takie wartości traktuj jako **anomalię wymagającą weryfikacji**, nie jako potwierdzoną okazję.

Dokumentacja opisuje sposób interpretacji alertów; sama w sobie nie zmienia filtrów ani logiki skanera. Automatyczny handel nie jest obsługiwany.

## Wymagania i konfiguracja

- Python 3.10 lub nowszy
- Dostęp sieciowy do API Idle Clans
- Opcjonalnie webhook Discorda i URL PUSH Uptime Kuma

Konfiguracja skanera:

| Zmienna | Domyślna wartość | Znaczenie |
|---|---:|---|
| `DISCORD_WEBHOOK_URL` | brak | Webhook Discorda; bez niego skaner kończy działanie |
| `UPTIME_KUMA_MARKET_SCANNER_PUSH_URL` | brak | Opcjonalny adres PUSH Uptime Kuma |
| `MIN_PROFIT_MARGIN_PCT` | `8.0` | Minimalna marża po podatku (%) |
| `MIN_BUY_PRICE` | `50` | Minimalna cena zakupu |
| `MIN_DAILY_VOLUME` | `10` | Minimalny wolumen dobowy |
| `MEGA_FLIP_MARGIN_PCT` | `20.0` | Próg oznaczenia MEGA FLIP (%) |

## Pliki lokalne i bezpieczeństwo

- `.env` zawiera sekrety i nigdy nie powinien trafiać do repozytorium.
- `scanner_state.json` przechowuje stan poprzedniego skanowania.
- `market_history.db` zawiera lokalną historię; plików baz danych nie commitujemy.
- Nie dodawaj sekretów, webhooków, baz SQLite, logów ani plików stanu do GitHuba.
- Testy muszą używać danych tymczasowych i nie mogą łączyć się z prawdziwym API ani webhookami.
- Proces wdrożenia nie zmienia aktywnej bazy SQLite, pliku stanu ani crona. Starsza baza domowa została usunięta i nie była migrowana; nie odtwarzaj jej ani nie próbuj scalać jej danych bez nowej, jawnej decyzji właściciela.

## Testy

**Kontrakt danych rynku po stronie klienta:** [dokumentacja](docs/MARKET_API_CONTRACT.md) i [suplement OpenAPI](docs/market-api-client-contract.openapi.json). Fixture'y są syntetyczne i nie stanowią potwierdzenia rzeczywistego payloadu serwera.
Rzeczywistą próbkę kształtu odpowiedzi API pobierzesz bez modyfikacji danych przez `python tools/probe_market_api_contract.py` (instrukcja w kontrakcie).

Testy jednostkowe uruchamiaj w środowisku deweloperskim; nie uruchamiaj ich na produkcyjnej bazie ani z prawdziwymi webhookami:

```bash
python -m unittest discover -s tests -v
python -m py_compile market_scanner.py analyze_market_trends.py
```

## GitHub Actions i wdrożenie VPS

GitHub jest źródłem prawdy dla kodu. Zmiany dokumentacji powinny przechodzić przez Pull Request. PR #8 został scalony. Aktualny `.github/workflows/ci-deploy.yml` uruchamia testy przy PR, pushu do `main` i ręcznym dispatchu. Deploy jest ograniczony do ręcznego `workflow_dispatch` na `main` z `confirm_production_deploy=true`. Test SSH oraz audyty read-only wymagają osobnych inputów zgody, domyślnie wyłączonych. Merge PR-a sam w sobie nie uruchamia deployu. Każde wdrożenie wymaga także osobnej, jawnej zgody właściciela poza samym mechanizmem workflow.

W **Settings → Secrets and variables → Actions**:

- `VPS_HOST`: adres hosta VPS.
- `VPS_USER`: użytkownik SSH wdrożeniowego.
- `VPS_SSH_KEY`: dedykowany klucz prywatny SSH z dostępem do katalogu projektu.
- `VPS_KNOWN_HOSTS`: wcześniej zweryfikowany wpis klucza hosta SSH dla VPS.

Nie używaj niezweryfikowanego wyniku `ssh-keyscan` jako zaufanego klucza. Klucz hosta powinien być sprawdzony poza procesem wdrożenia.

Według logu wdrożenia z 2026-10-16 workflow:
- tworzy kopie zapasowe skryptów oraz spójną kopię aktywnej bazy SQLite przez SQLite Backup API;
- sprawdza integralność aktywnej bazy w trybie tylko do odczytu;
- instaluje `market_scanner.py` i `analyze_market_trends.py`, a ten drugi plik także pod nazwą `market_trend_analyzer.py`;
- nie modyfikuje aktywnej bazy SQLite ani `scanner_state.json` i nie zmienia harmonogramu crona.

Pliki `.env`, logi i sekrety nie są kopiowane z GitHuba. Konfiguracja produkcyjna pozostaje na VPS.


## Analiza trendów historycznych

- Narzędzie offline: `python tools/analyze_market_history_trends.py`
- Instrukcja metodologii i wyników: [docs/MARKET_HISTORY_TREND_ANALYSIS.md](docs/MARKET_HISTORY_TREND_ANALYSIS.md)
- Generuje raport Markdown, podsumowanie JSON oraz CSV z metrykami per przedmiot.
- Liczy porównania tylko dla dokładnych timestampów krańcowych; nie interpoluje brakujących punktów i pamięta, że API pomija kubełki bez transakcji.
- To analiza opisowa tygodniowych zagregowanych obserwacji, a nie historyczny backtest ani dowód możliwości realizacji arbitrażu.

## Historyczne raporty z nazwami przedmiotów

- Narzędzie offline: `python tools/enrich_market_history_names.py`
- Instrukcja, parametry i reguły walidacji: [docs/MARKET_HISTORY_NAME_ENRICHMENT.md](docs/MARKET_HISTORY_NAME_ENRICHMENT.md)
- Obsługiwane wejścia: CSV oraz CSV.GZ z kolumną `item_id`, plus lokalny zrzut metadanych JSON.
- Narzędzie nie wywołuje API, nie dotyka SQLite ani produkcyjnego stanu. Do repozytorium nie dodajemy rocznego archiwum ani raportów wygenerowanych z danych zewnętrznych.


## Market Flipper — wdrożony moduł i główny kierunek rozwoju

Niezależny, wdrożony moduł eksperymentalny do analizy pasywnego spreadu i ręcznego rejestrowania ofert. Jest obecnie głównym obszarem nowych funkcji; zmiany powinny poprawiać wiarygodność rekomendacji i ocenę ekonomiki okazji, a nie tylko zwiększać zakres kodu:

- Instrukcja uruchomienia i interpretacji: [docs/MARKET_FLIPPER_QUICKSTART.md](docs/MARKET_FLIPPER_QUICKSTART.md).
- Założenia i ograniczenia: [docs/MARKET_FLIPPER_DESIGN.md](docs/MARKET_FLIPPER_DESIGN.md).
- Skan tylko do odczytu: `python tools/market_flipper.py scan --limit 20 --quantities 1,5,10 --output market_flipper_scan.json`.
- Rekomendacje Discord dla 1 000 sztuk: `python tools/market_flipper.py scan --limit 20 --output market_flipper_scan.json --discord`.
- Dziennik ręcznych ofert: `python tools/market_flipper.py journal init`, `add-offer`, `event`, `report`.

Powiadomienie Discord pokazuje maksymalnie 5 najlepszych kwalifikujących się pozycji: nazwę przedmiotu, ilość i cenę BUY, wymagany kapitał, cenę SELL oraz szacowany zysk netto dla 1 000 sztuk po podatku. Kandydat musi mieć dodatni potencjał po podatku i widoczną ilość co najmniej 1 000 sztuk na obu najlepszych poziomach. Wysyłka pozostaje opt-in przez `--discord` i korzysta z istniejącego `DISCORD_WEBHOOK_URL`; nie wymaga nowego sekretu.

Powiadomienia są deduplikowane przez osobną bazę `~/.idleclans-market-flipper/notifications.db`: wysyłane są nowe i powracające pozycje Top 5 oraz zmiany zysku netto o co najmniej 5% względem ostatniego skutecznego alertu. Dla każdego przedmiotu obowiązuje 120-minutowy cooldown. Brak istotnych zmian oznacza brak wiadomości Discord, nie pusty raport.

Moduł używa własnego pakietu `idleclans_market_flipper` i lokalnej bazy `~/.idleclans-market-flipper/market_flipper.db`. Nie importuje skanera produkcyjnego, nie otwiera jego SQLite ani stanu i nie składa, nie edytuje, nie anuluje ani nie odbiera ofert. `tradeVolume` pozostaje surową metryką o niezweryfikowanej jednostce; moduł nie wyznacza ETA ani pozycji FIFO. Zysk z Discorda jest potencjałem pasywnej strategii Top 1, a nie gwarancją realizacji.
## Kontrakt API i replay offline

- Kontrakt konsumenta: [docs/MARKET_API_CONTRACT.md](docs/MARKET_API_CONTRACT.md)
- Ręczny probe tylko do odczytu: `python tools/probe_market_api_contract.py`
- Deterministyczny baseline replay na syntetycznym fixture: `python tools/replay_market_ranking.py`

Replay nie pobiera danych, nie otwiera SQLite i nie wysyła webhooków. Fixture jest wyłącznie testem technicznym; nie zastępuje backtestu historycznego ani porównania starego rankingu z kandydatem nowej logiki.


### Market Flipper — eksperyment progów ROI (zakończony 2026-11-12)

- Plan i metodologia: [docs/MARKET_FLIPPER_THRESHOLD_EXPERIMENT.md](docs/MARKET_FLIPPER_THRESHOLD_EXPERIMENT.md).
- Wyniki, tabele, ograniczenia i plan dalszych działań: [docs/MARKET_FLIPPER_THRESHOLD_EXPERIMENT_RESULTS_2026-11-12.md](docs/MARKET_FLIPPER_THRESHOLD_EXPERIMENT_RESULTS_2026-11-12.md).
- Przetestowano progi netto 5%, 10%, 15% oraz ilości 100, 250, 500 i 1 000 sztuk na trzech migawkach co ok. 30 minut (97 przedmiotów na migawkę). Analizator nie zgłosił błędów strukturalnych.
- Wstępny wniosek: 10% jest kandydatem do dalszej walidacji; nie zatwierdzono zmiany produkcyjnej. Wszystkie 1 164 kompletne kombinacje natychmiastowego sweepu miały ujemny PnL.
- Wyniki pokazały ograniczenia samego ROI: część rekordów z bardzo wysokim spreadem nie ma widocznej ilości dla większych zleceń. Rankingi bieżącego raportu zawierają powtórzenia item_id między migawkami i nie są rankingiem unikalnych przedmiotów.
- Eksperyment nie zmienił produkcyjnego rankingu, progów, alertów Discord, harmonogramu, baz ani VPS. Nie commituj surowych migawkowych JSON ani wyników runtime; w repozytorium przechowujemy zagregowaną dokumentację.
