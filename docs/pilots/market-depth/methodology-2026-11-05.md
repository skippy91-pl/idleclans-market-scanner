> **Status:** HISTORYCZNY  
> **Ostatnia merytoryczna zmiana:** 2026-11-13  
> Materiał historyczny lub pomocniczy; nie jest źródłem bieżącego statusu projektu. Bieżący stan: [STATUS_PROJEKTU.md](../../../STATUS_PROJEKTU.md).

# Metodologia i pochodzenie wyników: pilot 7-dniowy

## Źródło danych

- Repozytorium: skippy91-pl/idleclans-market-scanner.
- Workflow: market-depth-pilot.yml.
- Okno zarejestrowane w eksporcie: 2026-10-28T23:00:00Z – 2026-11-05T00:00:00Z.
- Plik wejściowy: market-depth-export_20261105_131332.zip.
- SHA-256 zewnętrznego ZIP: 3a1665be6edf16135a4704b57024c740843df8f93f8980964a4aa1149677d48c.
- 162 rekordy uruchomień; 161 archiwów artefaktów ze statusem VERIFIED; jeden run bez artefaktu po grace period.
- 3 555 wpisów plików z manifestów artefaktów sprawdzono pod kątem rozmiaru i SHA-256. Brak rozbieżności.
- Wszystkie archiwa przeszły CRC. Wszystkie 2 750 rekordów depth w manifeście miały odpowiadające obiekty market_depth w migawkach z tym samym ID, statusem i timestampem.

## Granice czasowe z prerejestracji

T0 = 2026-10-28T23:17:00Z.

| Kohorta | Przedział |
|---|---|
| Kalibracja wejść | [T0, T0+72h) |
| Obserwacja kalibracji | do T0+84h |
| Embargo | [T0+84h, T0+96h) |
| Holdout wejść | [T0+96h, T0+156h) |
| Końcowa obserwacja holdoutu | do T0+168h |

Granice nie zostały przesunięte po zapoznaniu się z wynikami. W holdoucie zarejestrowano 54 migawki wejściowe. Najpóźniejsza obserwacja księgi miała 12-godzinny horyzont kończący się o 2026-11-04T22:09:24.782794Z; końcowa obserwacja zbioru sięgała 2026-11-04T22:54:11.165393Z.

## Odtworzenie logiki rankingów

- Ranking bazowy odtworzono na podstawie market_scanner.calculate_opportunity z main, z zachowaniem filtrów i klucza sortowania.
- Ranking depth-aware odtworzono na podstawie tools/replay_market_ranking.py z main.
- Wypełnienie wejścia symulowano wyłącznie na zaobserwowanych sell_levels; wyjście wyłącznie na późniejszych buy_levels.
- Badane ilości: 1, 5, 10 i 50. Nie ekstrapolowano poza zarejestrowane poziomy.
- Podatek przy wyjściu pochodził z migawki z obserwacji wyjścia.
- Księgi częściowe nie były używane do pełnego round-trip.

### Test zgodności implementacji

Rekonstrukcję rankingów sprawdzono na wcześniejszych 24 archiwach pilot_run1.zip–pilot_run24.zip. Wszystkie osiem agregatów referencyjnych zgadza się dokładnie: 210 wierszy wejść, 402 wiersze porównania, 149 par z oboma rankingami, awanse/spadki/bez zmian 102/28/19 i 139 wykluczeń. Wynik zapisano w lokalnym replay_reproduction_check.json.

## Model kalibracyjny i strategie testowe

Score’y tworzono wyłącznie z danych kalibracyjnych, z obserwacją do T0+84h. Żaden rekord z embargo ani holdoutu nie wszedł do kalibracji.

- **Capital Velocity:** mediana najlepszego zaobserwowanego PnL netto / (kapitał wejściowy × liczba godzin do tej obserwacji), dla ilości 1 i horyzontu 12h.
- **Premia za ryzyko:** mediana najlepszego zaobserwowanego margin after tax minus maksymalny drawdown obserwowanej ceny bid, wyłącznie w kalibracji.
- **Holdout selection:** maksymalnie top 5 na migawkę. legacy_top5 używał starego rankingu wśród przechwyconych pełnych ksiąg. depth_aware_top5 używał rankingu depth-aware. Warianty Capital Velocity i premii za ryzyko były ograniczone do aktualnych kandydatów depth-aware z dostępnym, zamrożonym scorem.
- W konsekwencji warianty CV i risk-premium miały mniej niż 5 pozycji w części migawek.

## Definicje wyników

- **Pełne wejście:** cała żądana ilość mieściła się na zarejestrowanych ask poziomach.
- **Pełne wyjście:** cała ilość mieściła się na późniejszych, zarejestrowanych bid poziomach.
- **Najlepszy PnL:** maksimum PnL netto po podatku spośród pełnych wyjść zaobserwowanych w horyzoncie 12h.
- **Zyskowne wejście:** co najmniej jedna późniejsza pełna obserwacja bid pozwoliła na dodatni wynik netto.
- **Hit rate:** zyskowne wejścia / wejścia z co najmniej jedną późniejszą prawidłową księgą.
- **Unikalne ID:** mediany wyników wejść są najpierw agregowane per przedmiot; to ogranicza nadmierne ważenie często obserwowanych ID.
- **Szok cenowy:** ceny wszystkich przyszłych poziomów bid obniżone równomiernie o 1%, 3% lub 5%, bez zmiany ilości.

## Zastrzeżenia

To symulacja na próbkowanych księgach, nie dowód wykonania zlecenia w kolejce. Dane są godzinowe i ograniczone do top kandydatów plus pięciu wymuszonych ID. Powtarzane obserwacje tego samego ID są zależne i nie mogą być traktowane jak niezależne transakcje. Capital Velocity i premia za ryzyko są heurystykami retrospektywnymi, nie prognozami. Nie przeprowadzono zewnętrznej replikacji na innym okresie ani na innej selekcji kandydatów.

## Zakres bezpieczeństwa

Replay nie wykonywał żadnych zapytań sieciowych ani operacji na VPS, produkcyjnej SQLite, plikach stanu, cronie, Discord, Uptime Kuma czy sekretach. Ranking produkcyjny i próg 8% nie były zmieniane. Do repozytorium nie dodano surowych snapshotów, eksportów DB, CSV na poziomie pojedynczych ID ani artefaktów runtime.

## Artefakty zamrożenia poza repozytorium

- validation_split_manifest.csv — wszystkie 161 migawek z przypisaną fazą i niezmiennymi granicami T0.
- frozen_calibration_snapshots.csv — 84 migawki wejść kalibracyjnych oraz ich 12-godzinny ogon obserwacyjny.
- frozen_holdout_snapshots.csv — 54 migawki kohorty wejściowej holdoutu.
- calibration_item_scores.csv — zamrożone score’y Capital Velocity i premii za ryzyko, stworzone przed odczytem wyników holdoutu.

Pliki mają sumy SHA-256 zapisane w summary.json lokalnego pakietu audytowego. Surowe księgi pozostają w oryginalnym, przekazanym archiwum; nie są publikowane w Git.
