# Known Issues — rejestr usterek produkcyjnych i uwag UX

**Stan na:** 2026-12-12  
**Zakres:** rejestr zgłoszeń i obserwacji wymagających ponownej weryfikacji przed naprawą. Statusy zgłoszeń sprawdzono w GitHub 2026-12-12 po scaleniu PR #255 i #256; rejestr jest migawką i nie zastępuje [dynamicznego widoku otwartych Issues](https://github.com/skippy91-pl/idleclans-market-scanner/issues?q=is%3Aissue+is%3Aopen), ani nie oznacza zgody na wdrożenie.

## 🔴 Wysoki / krytyczny

| Obszar | Objaw | Powiązane zgłoszenie |
|---|---|---|
| Market Flipper — migracja Journal ilości | PR #255 wprowadza całkowite ilości i migrację schematu Journal. Migracja odrzuci legacy wartości ułamkowe bez zaokrąglania; przed deployem należy wykonać i udokumentować odczytowy audyt produkcyjnych `offers.quantity`, `offers.filled_quantity` oraz `offer_events.fill_quantity_delta`. Issue #238 pozostaje OPEN do spełnienia tego warunku. | [#238 — całkowite ilości w Journal](https://github.com/skippy91-pl/idleclans-market-scanner/issues/238) |
| HELM — telemetry `market_history.db` | PR #122 (wspólny resolver `MARKET_HISTORY_DB_PATH`) i PR #123 (resolver dla audytu/deployu oraz backup przez SQLite Backup API) są scalone. Issue #113 pozostaje OPEN: do odbioru nadal wymagają osobnej, autoryzowanej weryfikacji migracja pliku bazy na VPS, zgodność wartości `.env` i telemetryka. Nie traktować historycznego merge ani sukcesu CI jako potwierdzenia aktualnego stanu produkcji. | [#113 — market_history.db raportuje UNAVAILABLE](https://github.com/skippy91-pl/idleclans-market-scanner/issues/113) |

## 🟡 Średni — UI i ergonomia mobile (360–412 px)

| Obszar | Objaw | Powiązane zgłoszenie |
|---|---|---|
| HELM — responsywność widoków | PR #252 poprawił ranking Skarbca na szerokim desktopie. Issue #247 pozostaje OPEN, ponieważ pełna macierz responsywności wszystkich widoków nie została potwierdzona jako zakończona. | [#247 — responsywność HELM](https://github.com/skippy91-pl/idleclans-market-scanner/issues/247) |

## 🟢 Zamknięte zgłoszenia

| Obszar | Historyczna obserwacja | Status GitHub |
|---|---|---|
| Ładownia — płynność BID | Brak aktywnych ksiąg BID dla pozycji zapasu. | [#110 — CLOSED](https://github.com/skippy91-pl/idleclans-market-scanner/issues/110) |
| Ładownia — podatek rynkowy | Fallback 5% zamiast raportowanej stawki API. | [#111 — CLOSED](https://github.com/skippy91-pl/idleclans-market-scanner/issues/111) |
| Ładownia UI — przycisk sprzedaży | Ucięta etykieta przycisku na mobile. | [#114 — CLOSED](https://github.com/skippy91-pl/idleclans-market-scanner/issues/114) |
| Ładownia — agregacja Target P75 | Nieznany Target P75 agregowany jako 0 GP. | [#120 — CLOSED](https://github.com/skippy91-pl/idleclans-market-scanner/issues/120) |
| Status & Telemetry — systemd oneshot/timer | Poprawne raportowanie stanu usługi oneshot i powiązanego timera. | [#115 — CLOSED](https://github.com/skippy91-pl/idleclans-market-scanner/issues/115) |
| Ledger — korekta docelowej ilości BUY | Bezpieczna korekta ilości ACTIVE/BUY, w tym przeliczenie wymagań składników Craftingu i ochronę CAS. Implementacja oraz testy scalone w PR #145. | [#112 — CLOSED](https://github.com/skippy91-pl/idleclans-market-scanner/issues/112) |
| Market Flipper — round-trip kwot GP | Test dokładności SQLite REAL dla granicy 2 mld GP, scalony w PR #256. | [#239 — CLOSED](https://github.com/skippy91-pl/idleclans-market-scanner/issues/239) |
| Dokumentacja statusu projektu | Synchronizacja dokumentacji po PR #255 i #256. | [#241 — CLOSED](https://github.com/skippy91-pl/idleclans-market-scanner/issues/241) |

## Zasady obsługi

- W sekcjach bieżących pozostają wyłącznie zgłoszenia OPEN; zamknięte Issue są zachowane w sekcji historycznej.
- Planować powiązane poprawki w zbiorczych, przetestowanych PR-ach; nie rozszerzać zakresu poza zatwierdzone zadanie.
- Usterki dotyczące telemetrii i odczytu baz naprawiać bez zapisu do produkcyjnych baz.
- Wpisy oparte na obserwacji produkcyjnej wymagają ponownej weryfikacji przed naprawą, bo stan środowiska może się zmienić.
