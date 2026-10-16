# IdleClans Market Suite

Prywatny projekt narzędzi do analizy rynku Idle Clans. Zawiera dwa niezależnie uruchamiane moduły: **Market Scanner** (wykrywanie okazji i alerty Discord) oraz **Trend Analyzer** (analiza historii, wskaźniki i wykresy). Handel pozostaje ręczny.

> **Status produkcyjny (2026-10-16):** wersja z gałęzi `main` została wdrożona na VPS przez GitHub Actions. Produkcyjny cron uruchamia `market_scanner.py` oraz `market_trend_analyzer.py`; plik `analyze_market_trends.py` pozostaje w repozytorium jako osobny wariant analizatora. Wdrożenie kodu nie zmieniło crona, aktywnej bazy SQLite ani `scanner_state.json`. Nie wykonano migracji danych.

## Moduły i środowisko produkcyjne

- `market_scanner.py`: skanuje rynek i wysyła alerty o potencjalnych okazjach.
- `market_trend_analyzer.py`: analizuje historię cen i publikuje raport trendów.
- `analyze_market_trends.py`: wariant analizatora utrzymywany i testowany w repozytorium; nie jest aktualnie plikiem wskazanym przez cron.
- Na VPS katalog projektu: `/home/ubuntu/my_project`.
- Produkcyjne środowisko Python: `/home/ubuntu/my_project/venv/bin/python`. Uruchamianie przez systemowe `/usr/bin/python3` może nie znaleźć bibliotek zainstalowanych w `venv`.
- Harmonogram produkcyjny należy sprawdzić przez `crontab -l`; nie należy uruchamiać ręcznie skryptu w tym samym czasie co cron.

Przykłady ręcznego uruchomienia na VPS (wykonują realne operacje):

```bash
cd /home/ubuntu/my_project
./venv/bin/python market_scanner.py
./venv/bin/python market_trend_analyzer.py
```

Uruchomienie skryptów może wykonywać zapytania do API, zapisywać dane i stan lokalny oraz wysyłać powiadomienia. Nie są to testy instalacji i nie należy uruchamiać ich wielokrotnie ani równolegle z cronem.

## Jak interpretować alerty rynku

Alert oznacza **kandydata do ręcznej weryfikacji**, a nie gwarantowany zysk ani rekomendację automatycznego zakupu. Przed podjęciem decyzji sprawdź co najmniej:

1. aktualne, dostępne oferty kupna i sprzedaży oraz rzeczywistą różnicę cen;
2. wolumen i płynność rynku; mała liczba transakcji może zniekształcać średnie;
3. okres, z którego pochodzą średnie ceny, i to, czy są porównywalne z aktualną ofertą;
4. podatek, koszty i możliwość sprzedaży przedmiotu po zakładanej cenie.

### Ekstremalne procenty i anomalie

Bardzo wysokie wartości procentowe, zwłaszcza przy niskiej cenie bieżącej, niskim wolumenie lub dużej rozbieżności względem średniej, mogą wynikać z nieaktualnych danych, pojedynczych transakcji albo braku płynności. Przykład z raportu produkcyjnego z 2026-10-16: pozycja **Cape** pokazała ofertę sprzedaży 52 monet, średnią 24-godzinną około 5,44 mln i szacowany zysk ponad 5,38 mln monet na sztuce przy wolumenie 43 sztuk. Tak duża rozbieżność powinna być traktowana jako **anomalia wymagająca weryfikacji**, nie jako potwierdzona okazja.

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
- Produkcyjna baza i stan skanera nie są modyfikowane przez proces wdrożenia. Migracja danych ze starszej bazy wymaga osobnej procedury i testu na kopiach.

## Testy

Testy jednostkowe nie wywołują API ani webhooków. GitHub Actions uruchamia je dla Pull Requestów i zmian w `main`:

```bash
python -m unittest discover -s tests -v
python -m py_compile market_scanner.py analyze_market_trends.py market_trend_analyzer.py
```

## GitHub Actions i wdrożenie VPS

GitHub jest źródłem prawdy dla kodu. Zmiany trafiają przez Pull Request do `main`; GitHub Actions uruchamia testy i kontrolę składni. Poprawny push do `main` uruchamia wdrożenie na VPS, jeśli wymagane sekrety GitHub Actions są skonfigurowane.

W **Settings → Secrets and variables → Actions**:

- `VPS_HOST`: adres hosta VPS.
- `VPS_USER`: użytkownik SSH wdrożeniowego.
- `VPS_SSH_KEY`: dedykowany klucz prywatny SSH z dostępem do katalogu projektu.
- `VPS_KNOWN_HOSTS`: wcześniej zweryfikowany wpis klucza hosta SSH dla VPS.

Nie używaj niezweryfikowanego wyniku `ssh-keyscan` jako zaufanego klucza. Klucz hosta powinien być sprawdzony poza procesem wdrożenia.

Po udanym CI wdrożenie:
- tworzy kopię zapasową skryptów oraz spójną kopię aktywnej bazy SQLite przez SQLite Backup API;
- sprawdza integralność aktywnej bazy w trybie tylko do odczytu;
- podmienia skrypty atomowo, plik po pliku, i w razie błędu próbuje przywrócić poprzednie wersje skryptów;
- nie modyfikuje aktywnej bazy SQLite ani `scanner_state.json` i nie zmienia harmonogramu crona.

Pliki `.env`, logi i sekrety nie są kopiowane z GitHuba. Konfiguracja produkcyjna pozostaje na VPS.
