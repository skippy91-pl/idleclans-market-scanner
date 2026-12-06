# Known Issues — rejestr usterek produkcyjnych i uwag UX

**Stan na:** 2026-12-06  
**Zakres:** rejestr zgłoszeń i obserwacji wymagających ponownej weryfikacji przed naprawą. Status każdego Issue został sprawdzony w GitHub 2026-12-06; rejestr nie zastępuje bieżącego statusu projektu ani nie oznacza zgody na wdrożenie.

## 🔴 Wysoki / krytyczny

| Obszar | Objaw | Powiązane zgłoszenie |
|---|---|---|
| HELM — telemetry `market_history.db` | PR #122 wprowadził wspólny resolver `MARKET_HISTORY_DB_PATH`. PR #123 przygotowuje usunięcie blokady workflow CI: audyt i backup mają korzystać ze ścieżki z `.env`, domyślnej `/var/lib/idleclans/market_history.db` i fallbacku do legacy lokalizacji, a spójny backup wykonuje SQLite Backup API. Po scaleniu #123 do zamknięcia #113 pozostanie jednorazowa migracja pliku bazy na VPS, ustawienie zgodnej wartości `.env`, uruchomienie autoryzowanego deployu i potwierdzenie telemetryki. | [#113 — market_history.db raportuje UNAVAILABLE](https://github.com/skippy91-pl/idleclans-market-scanner/issues/113) |

## 🟡 Średni — UI i ergonomia mobile (360–412 px)

| Obszar | Objaw | Powiązane zgłoszenie |
|---|---|---|
| Status & Telemetry — systemd oneshot | Usługi wyzwalane timerami są pokazywane jako `INACTIVE` między przebiegami. Oczekiwane jest uwzględnienie stanu powiązanego `.timer` oraz wyniku ostatniego uruchomienia (`ExecMainStatus`). | [#115 — Fałszywe INACTIVE dla usług systemd oneshot + timer](https://github.com/skippy91-pl/idleclans-market-scanner/issues/115) |
| Ledger UX — ilość otwartego cyklu | Brakuje bezpiecznej korekty docelowej ilości cyklu w fazie BUY po pomyłce. Korekta ma atomowo aktualizować `quantity` oraz odpowiadające `ingredients_json[].required_qty`, zachowując spójność cyklu i rezerwacji slotów. | [#112 — Brak bezpiecznej edycji ilości otwartego cyklu w fazie BUY](https://github.com/skippy91-pl/idleclans-market-scanner/issues/112) |

## 🟢 Zamknięte zgłoszenia

| Obszar | Historyczna obserwacja | Status GitHub |
|---|---|---|
| Ładownia — płynność BID | Brak aktywnych ksiąg BID dla pozycji zapasu. | [#110 — CLOSED](https://github.com/skippy91-pl/idleclans-market-scanner/issues/110) |
| Ładownia — podatek rynkowy | Fallback 5% zamiast raportowanej stawki API. | [#111 — CLOSED](https://github.com/skippy91-pl/idleclans-market-scanner/issues/111) |
| Ładownia UI — przycisk sprzedaży | Ucięta etykieta przycisku na mobile. | [#114 — CLOSED](https://github.com/skippy91-pl/idleclans-market-scanner/issues/114) |
| Ładownia — agregacja Target P75 | Nieznany Target P75 agregowany jako 0 GP. | [#120 — CLOSED](https://github.com/skippy91-pl/idleclans-market-scanner/issues/120) |

## Zasady obsługi

- W sekcjach bieżących pozostają wyłącznie zgłoszenia OPEN; zamknięte Issue są zachowane w sekcji historycznej.
- Planować powiązane poprawki w zbiorczych, przetestowanych PR-ach; nie rozszerzać zakresu poza zatwierdzone zadanie.
- Usterki dotyczące telemetrii i odczytu baz naprawiać bez zapisu do produkcyjnych baz.
- Wpisy oparte na obserwacji produkcyjnej wymagają ponownej weryfikacji przed naprawą, bo stan środowiska może się zmienić.
