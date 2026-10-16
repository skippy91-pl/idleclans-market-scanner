# IdleClans Market Suite

Prywatny projekt narzędzi do analizy rynku Idle Clans. Zawiera dwa niezależnie uruchamiane moduły: **Market Scanner** (wykrywanie okazji i alerty Discord) oraz **Trend Analyzer** (analiza historii, wskaźniki i wykresy). Handel pozostaje ręczny.

> **Stan bazowy produkcji (audyt 2026-10-16):** cron użytkownika `ubuntu` uruchamia `market_trend_analyzer.py` o 08:00, 11:00, 14:00, 17:00, 20:00 i 23:00 oraz `market_scanner.py` o 09:30, 12:30, 15:30, 18:30 i 21:30. Na VPS pliki `market_trend_analyzer.py` i `analyze_market_trends.py` miały identyczną sumę SHA-256 podczas audytu. Wdrożenie kodu nie zmienia crona ani danych produkcyjnych. **Nie wykonano migracji baz ani plików stanu.**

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

Podczas audytu 2026-10-16 znaleziono dwie odrębne bazy SQLite:

| Baza | Tabele i liczba rekordów | Integralność |
|---|---|---|
| `/home/ubuntu/my_project/market_history.db` | `price_history`: 3 778; `market_snapshots`: 3 281; `processed_milestones`: 102; `character_snapshots`: 8 | `PRAGMA integrity_check = ok` |
| `/home/ubuntu/market_history.db` | `price_history`: 7 553; `processed_milestones`: 288 | `PRAGMA integrity_check = ok` |

W tym audycie nie znaleziono wspólnych kluczy `item_id + timestamp` w `price_history` ani wspólnych `milestone_id` w `processed_milestones`. Nie oznacza to samo w sobie, że jedna baza jest zbędna; mogą zawierać niezależne okresy lub zestawy danych.

Znaleziono także dwa pliki stanu:

- `/home/ubuntu/my_project/scanner_state.json` — używany przez aktualny skaner, którego ścieżka jest zakotwiczona w katalogu projektu.
- `/home/ubuntu/scanner_state.json` — inny zestaw stanu; jego pochodzenie i dalsze zastosowanie nie zostały potwierdzone.

**Nie usuwaj, nie nadpisuj ani nie łącz tych baz lub plików stanu bez osobnego planu migracji, kopii zapasowych i testów na kopiach.** Obie bazy przeszły kontrolę integralności, ale nie jest to dowód kompletności danych ani ich wzajemnej zamienności.

Aktualny `market_scanner.py` i `analyze_market_trends.py` wskazują bazę przez ścieżkę względem katalogu skryptu. Inne skrypty obecne na VPS, m.in. `idleclans_trend_analyzer.py`, `milestone_whale_watcher.py` i `my_character_stats.py`, deklarują względną ścieżkę `market_history.db`. Względne ścieżki zależą od katalogu roboczego procesu. W odczytanym cronie nie znaleziono zadań dla tych trzech skryptów; nie wyklucza to uruchomień ręcznych ani innych mechanizmów.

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
- Proces wdrożenia nie zmienia aktywnej bazy SQLite, pliku stanu ani crona. Migracja danych ze starszej bazy wymaga osobnej procedury i testu na kopiach.

## Testy

Testy jednostkowe uruchamiaj w środowisku deweloperskim; nie uruchamiaj ich na produkcyjnej bazie ani z prawdziwymi webhookami:

```bash
python -m unittest discover -s tests -v
python -m py_compile market_scanner.py analyze_market_trends.py
```

## GitHub Actions i wdrożenie VPS

GitHub jest źródłem prawdy dla kodu. Zmiany dokumentacji powinny przechodzić przez Pull Request. Sprawdź workflow przed scaleniem zmian w `main`, ponieważ push do `main` może uruchomić wdrożenie na VPS, jeśli wymagane sekrety GitHub Actions są skonfigurowane.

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
