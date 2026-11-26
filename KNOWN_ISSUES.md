# Known Issues — rejestr usterek produkcyjnych i uwag UX

**Stan na:** 2026-11-26  
**Zakres:** zgłoszenia potwierdzone podczas weryfikacji produkcyjnej i testów UX. Rejestr służy do grupowania prac naprawczych w ramach FEATURE FREEZE; sam wpis nie oznacza zgody na wdrożenie ani zmianę zachowania produkcji.

## 🔴 Wysoki / krytyczny

| Obszar | Objaw | Powiązane zgłoszenie |
|---|---|---|
| HELM — telemetry `market_history.db` | PR #122 wprowadził wspólny resolver `MARKET_HISTORY_DB_PATH`. PR #123 przygotowuje usunięcie blokady workflow CI: audyt i backup mają korzystać ze ścieżki z `.env`, domyślnej `/var/lib/idleclans/market_history.db` i fallbacku do legacy lokalizacji, a spójny backup wykonuje SQLite Backup API. Po scaleniu #123 do zamknięcia #113 pozostanie jednorazowa migracja pliku bazy na VPS, ustawienie zgodnej wartości `.env`, uruchomienie autoryzowanego deployu i potwierdzenie telemetryki. | [#113 — market_history.db raportuje UNAVAILABLE](https://github.com/skippy91-pl/idleclans-market-scanner/issues/113) |
| Ładownia — płynność BID | Pine plank i Spruce plank mają historię cen (jakość OK, N=36) i potencjał P75, ale wycena teraz oraz `Q_max` / `Q_sellable` wynoszą 0 z powodu braku aktywnych ksiąg BID w cache. Zweryfikować odświeżanie pozycji z `player_inventory` i cykl życia cache. | [#110 — Brak aktywnych ksiąg BID dla zapasów](https://github.com/skippy91-pl/idleclans-market-scanner/issues/110) |
| Ładownia — agregacja Target P75 | Kafelek „Potencjał Target P75” pokazuje `0 GP`, gdy pozycje zapasu nie mają wiarygodnego P75 (`HISTORY_UNAVAILABLE` / `N=n/d`). Backend pomija nieznane składowe, ale serializuje sumę częściową jako liczbę; analogicznie zaniżony może być „Zysk z cierpliwości”. | [#120 — Niedostępny Target P75 agregowany jako 0 GP](https://github.com/skippy91-pl/idleclans-market-scanner/issues/120) |
| Ładownia — podatek rynkowy | UI pokazuje fallback 5%, gdy raportowana stawka API gry i rekordów `helm_cycles` wynosi 1%. Zweryfikować zasilanie i TTL cache `sellTaxPercentage`; fallback 5% ma być stosowany wyłącznie przy braku danych. | [#111 — Cache podatku pokazuje fallback 5% zamiast stawki API 1%](https://github.com/skippy91-pl/idleclans-market-scanner/issues/111) |

## 🟡 Średni — UI i ergonomia mobile (360–412 px)

| Obszar | Objaw | Powiązane zgłoszenie |
|---|---|---|
| Status & Telemetry — systemd oneshot | Usługi wyzwalane timerami są pokazywane jako `INACTIVE` między przebiegami. Oczekiwane jest uwzględnienie stanu powiązanego `.timer` oraz wyniku ostatniego uruchomienia (`ExecMainStatus`). | [#115 — Fałszywe INACTIVE dla usług systemd oneshot + timer](https://github.com/skippy91-pl/idleclans-market-scanner/issues/115) |
| Ładownia UI — przycisk sprzedaży | Etykieta `✓ sprzedaj` ucina ostatnią literę w prawej, 48-pikselowej kolumnie akcji. Pełna etykieta ma mieścić się na ekranach 360–412 px. | [#114 — Etykieta przycisku sprzedawania ucina się na mobile](https://github.com/skippy91-pl/idleclans-market-scanner/issues/114) |
| Ledger UX — ilość otwartego cyklu | Brakuje bezpiecznej korekty docelowej ilości cyklu w fazie BUY po pomyłce. Korekta ma atomowo aktualizować `quantity` oraz odpowiadające `ingredients_json[].required_qty`, zachowując spójność cyklu i rezerwacji slotów. | [#112 — Brak bezpiecznej edycji ilości otwartego cyklu w fazie BUY](https://github.com/skippy91-pl/idleclans-market-scanner/issues/112) |

## Zasady obsługi

- Zgłoszenia pozostają otwarte do czasu naprawy i weryfikacji.
- Planować powiązane poprawki w zbiorczych, przetestowanych PR-ach; nie rozszerzać zakresu poza zatwierdzone zadanie.
- Usterki dotyczące telemetrii i odczytu baz naprawiać bez zapisu do produkcyjnych baz.
- Wpisy oparte na obserwacji produkcyjnej wymagają ponownej weryfikacji przed naprawą, bo stan środowiska może się zmienić.
