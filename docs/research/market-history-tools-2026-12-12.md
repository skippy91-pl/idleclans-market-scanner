# Publiczna historia rynku Idle Clans — rozpoznanie narzędzi

> **Status:** CZĘŚCIOWY  
> **Zakres:** Rozpoznanie publicznych danych historii rynku i narzędzi społeczności (Issue #148).  
> **Ostatnia merytoryczna zmiana:** 2026-12-12  
> **Uwaga:** Brak surowych odpowiedzi JSON i pełnego audytu kodu Dee/Sentinel. To rozpoznanie nie jest kontraktem API ani zgodą na implementację.

## Wnioski

Oficjalne Query API udostępnia publiczną, zagregowaną historię rynku, nie kompletny strumień wszystkich transakcji z identyfikatorem i stronami transakcji. Dokumentacja wskazuje endpointy per-item i bulk oraz okresy 1d, 7d, 30d i 1y. Kompaktowy endpoint summary zwraca sumaryczny wolumen, czas ostatniej transakcji, najwyższą cenę pojedynczej transakcji oraz równoległe tablice średniej ceny i wolumenu per bucket w kolejności oldest-first. Buckety bez transakcji są pomijane. Do przeglądu rynku summary jest lepsze niż pobieranie pełnej historii każdego itemu: dokumentacja podaje orientacyjnie ~110 KB versus ~1.2 MB dla okna 1d.

Niepotwierdzone pozostają: jednostka wolumenu (sztuki czy transakcje), dokładne granice/długości bucketów, granice okresu i strefa, korekty historyczne, nullable/missing fields, limity, 429/retry-after i trwałość cache. Swagger pokazuje „No sample”; użyte narzędzie nie udostępniło surowych odpowiedzi endpointów JSON. Nie wykonano masowych odczytów API ani nie zapisano danych.

## Oficjalne endpointy według dokumentacji

| Endpoint | Opis | Okresy/uwagi |
|---|---|---|
| `GET /api/PlayerMarket/items/prices/history/{itemId}` | Szczegółowa historia jednego przedmiotu. | `1d`, `7d`, `30d`, `1y`; default `1d`. |
| `GET /api/PlayerMarket/items/prices/history` | Historia wszystkich handlowanych itemów w jednym żądaniu, grupowana po ID i cache'owana. | Te same okresy. |
| `GET /api/PlayerMarket/items/prices/summary` | Kompaktowe summary z wolumenem, ostatnim trade, max price i równoległymi tablicami bucketów. | Puste buckety są pomijane; nie imputować ich jako zera. |
| `GET /api/PlayerMarket/items/volume/history` | Ranking wolumenu. | 1d dostępne bez klucza; dłuższe okresy wymagają trusted API key; limit 1–10. |

## Porównanie narzędzi społeczności

| Narzędzie | Potwierdzone informacje | Ograniczenia audytu |
|---|---|---|
| [Dee IdleClans Helper](https://discord.com/discovery/applications/1569644838012325968) | Katalog Discord opisuje odczytowego bota z cenami, wykresami 1d/7d/30d/1y, alertami i digestem; wspólny snapshot co 2 minuty. Katalog deklaruje MIT. | Wskazane w Issue repozytorium i pliki źródłowe nie były dostępne do potwierdzenia repo URL, branch/SHA, LICENSE i kodu ingestu. Brak kopiowania i wniosków o kontrakcie ponad API. |
| Sentinel | Wątek [oficjalnego Discorda](https://discord.com/topics/926047380263030806) wspomina narzędzie zbierające publiczną historię trade'ów i obliczające zarobki. | Nie udało się potwierdzić jednoznacznego repo, SHA, kodu ani licencji. Wcześniejsza obserwacja Issue o restrykcyjnej licencji nie jest niezależnie zweryfikowana; bez reuse. |
| [Clanlytics](https://github.com/TheSirLancelot/clanlytics) | Publiczny explorer/client oficjalnego Query API; README wymienia rynek i endpoint snapshotów `latest`; baza historycznych snapshotów jest planowana. | Widoczna lista plików nie zawierała LICENSE, zatem licencja niezweryfikowana. README nie potwierdza historycznego feedu trade'ów. |
| [Idle Clans Companion](https://github.com/Lucidkniight/IdleClansCompanion) | README deklaruje aktualny order book, średnie 1/7/30d, wolumen 24h i wykres historii 24h. | Repozytorium deklaruje MIT. Opis produktu nie potwierdza retencji surowych trade'ów ani dokładnej semantyki bucketów. Porównanie funkcjonalne, bez reuse. |
| [Idle Clans Hub](https://github.com/karolhas/idle-clans-hub) | README deklaruje market analysis, profit finder i market history na publicznych danych. | README deklaruje MIT; retencja i źródło wykresu niezweryfikowane. |
| [IdleMMOTools methodology](https://idlemmotools.com/methodology/) | Opis 7-dniowej historii mówi o próbkach uporządkowanych, ale bez timestampów; to ostrzega przed przypisywaniem czasu bez kontraktu API. | Źródło wtórne, nie specyfikacja API. |

Nie kopiować kodu tylko dlatego, że repo jest publiczne. Potwierdzić SHA i licencję plików przed ewentualnym reuse. Rozdzielać order-book snapshoty, zagregowane historyczne buckety i szczegółowy trade jako osobne modele.

## Dobre wzorce i rekomendacje

- Używać oficjalnego read-only API i oddzielać agregaty rynkowe od prywatnych danych konta oraz akcji na zleceniach.
- Dla przeglądu całego rynku preferować bulk summary; pełną historię pobierać dla konkretnych itemów.
- Przechowywać oddzielnie czas pobrania i czas źródłowego zdarzenia/bucketu; nie wyprowadzać timestampów z indeksu.
- Brakujące buckety pozostawiać jako brak danych; walidować długości i kolejność równoległych tablic.
- Dodać cache i limiter; bounded retry na 429/5xx/timeouts dopiero po potwierdzeniu limitów i semantyki Retry-After.
- Surowy payload wersjonować i hashować; idempotentnego klucza nie ustalać przed poznaniem identyfikatora/czasu bucketu w realnej odpowiedzi.
- Nie traktować aktualnych ASK/BID jako zrealizowanej ceny transakcyjnej.

## Pozostałe warunki Issue #148

Issue pozostaje OPEN. Do domknięcia potrzebne są: zanonimizowane odpowiedzi JSON dla porównywalnych itemów/periodów, potwierdzenie semantyki wolumenu i bucketów, zachowania 429/limitów, SHA/licencji źródeł Dee i Sentinel, dokładny model retencji tooli oraz pomiar rozmiaru/requests. Bez tych dowodów nie podejmuję ADR ani zmian implementacyjnych.

## Źródła

- [Oficjalna dokumentacja Query API](https://query.idleclans.com/api-docs/index.html)
- [Aktualizacja Player Market/Public API na Wiki](https://idleclans.wiki/w/index.php/6/19/2024_-_%27Player_market_overhaul%2C_Leaderboard_rework%2C_Public_API%27)
- [Player market na Wiki](https://idleclans.wiki/w/Player_market)
- [Dee — katalog Discord](https://discord.com/discovery/applications/1569644838012325968)
- [Wzmianka o Sentinel — oficjalny Discord](https://discord.com/topics/926047380263030806)
- [Clanlytics](https://github.com/TheSirLancelot/clanlytics), [Idle Clans Companion](https://github.com/Lucidkniight/IdleClansCompanion), [Idle Clans Hub](https://github.com/karolhas/idle-clans-hub), [IdleMMOTools methodology](https://idlemmotools.com/methodology/)
