# Known Issues — rejestr usterek produkcyjnych i uwag UX

**Stan na:** 2026-12-08  
**Zakres:** rejestr zgłoszeń i obserwacji wymagających ponownej weryfikacji przed naprawą. Status każdego Issue został sprawdzony w GitHub 2026-12-08; rejestr nie zastępuje bieżącego statusu projektu ani nie oznacza zgody na wdrożenie.

## 🔴 Wysoki / krytyczny

| Obszar | Objaw | Powiązane zgłoszenie |
|---|---|---|
| HELM — telemetry `market_history.db` | PR #122 (wspólny resolver `MARKET_HISTORY_DB_PATH`) i PR #123 (resolver dla audytu/deployu oraz backup przez SQLite Backup API) są scalone. Issue #113 pozostaje OPEN: do odbioru nadal wymagają osobnej, autoryzowanej weryfikacji migracja pliku bazy na VPS, zgodność wartości `.env` i telemetryka. Nie traktować historycznego merge ani sukcesu CI jako potwierdzenia aktualnego stanu produkcji. | [#113 — market_history.db raportuje UNAVAILABLE](https://github.com/skippy91-pl/idleclans-market-scanner/issues/113) |

## 🟡 Średni — UI i ergonomia mobile (360–412 px)

| Obszar | Objaw | Powiązane zgłoszenie |
|---|---|---|
| Status & Telemetry — systemd oneshot | Usługi wyzwalane timerami są pokazywane jako `INACTIVE` między przebiegami. Oczekiwane jest uwzględnienie stanu powiązanego `.timer` oraz wyniku ostatniego uruchomienia (`ExecMainStatus`). | [#115 — Fałszywe INACTIVE dla usług systemd oneshot + timer](https://github.com/skippy91-pl/idleclans-market-scanner/issues/115) |


## 🟢 Zamknięte zgłoszenia

| Obszar | Historyczna obserwacja | Status GitHub |
|---|---|---|
| Ładownia — płynność BID | Brak aktywnych ksiąg BID dla pozycji zapasu. | [#110 — CLOSED](https://github.com/skippy91-pl/idleclans-market-scanner/issues/110) |
| Ładownia — podatek rynkowy | Fallback 5% zamiast raportowanej stawki API. | [#111 — CLOSED](https://github.com/skippy91-pl/idleclans-market-scanner/issues/111) |
| Ładownia UI — przycisk sprzedaży | Ucięta etykieta przycisku na mobile. | [#114 — CLOSED](https://github.com/skippy91-pl/idleclans-market-scanner/issues/114) |
| Ładownia — agregacja Target P75 | Nieznany Target P75 agregowany jako 0 GP. | [#120 — CLOSED](https://github.com/skippy91-pl/idleclans-market-scanner/issues/120) |
| Ledger — korekta docelowej ilości BUY | Bezpieczna korekta ilości ACTIVE/BUY, w tym przeliczenie wymagań składników Craftingu i ochronę CAS. Implementacja oraz testy scalone w PR #145. | [#112 — CLOSED](https://github.com/skippy91-pl/idleclans-market-scanner/issues/112) |

## Zasady obsługi

- W sekcjach bieżących pozostają wyłącznie zgłoszenia OPEN; zamknięte Issue są zachowane w sekcji historycznej.
- Planować powiązane poprawki w zbiorczych, przetestowanych PR-ach; nie rozszerzać zakresu poza zatwierdzone zadanie.
- Usterki dotyczące telemetrii i odczytu baz naprawiać bez zapisu do produkcyjnych baz.
- Wpisy oparte na obserwacji produkcyjnej wymagają ponownej weryfikacji przed naprawą, bo stan środowiska może się zmienić.
