> **Status:** AKTUALNY  
> **Zakres:** Kanoniczne podsumowanie zakończonego pilotażu głębokości rynku, jego wyników i decyzji.  
> **Ostatnia merytoryczna zmiana:** 2026-12-06  
> **Uwaga:** dokument opisuje wyłącznie pilotaż. Bieżący stan projektu znajduje się w [STATUS_PROJEKTU.md](../../../STATUS_PROJEKTU.md).

# Market-depth — podsumowanie pilotażu i decyzje

## Status i decyzja

Pilotaż jest zakończony. **Decyzja: NO-GO dla zmian produkcyjnego rankingu i progu marży 8%.**

Wyniki potwierdzają techniczną integralność zebranego materiału, ale nie wykazują stabilnej, dodatniej rentowności strategii na późniejszym okresie obserwacji. Nie uruchamiać ponownie historycznych runbooków ani nie rozpoczynać analogicznego zbierania danych bez nowej, jawnie zatwierdzonej hipotezy.

## Przebieg

- Pierwszy runbook opisywał ograniczony, 24-godzinny eksperyment read-only z migawkami rynku. Szczegóły historycznej procedury znajdują się w [opisie pilotażu z 2026-10-27](pilot-2026-10-27.md).
- Następnie wykonano prerejestrowany, siedmiodniowy pomiar w oknie 2026-10-28T23:17:00Z–2026-11-04T23:17:00Z.
- Granice kalibracji, embargo i holdoutu nie były przesuwane po zapoznaniu się z wynikami. Szczegóły wejść, walidacji i pochodzenia danych zawiera [metodologia](methodology-2026-11-05.md).

## Wyniki siedmiodniowego pilotażu

- 161 z 161 pobranych artefaktów przeszło kontrole SHA-256, rozmiaru, CRC ZIP i manifestów.
- 161 z 161 migawek przeszło kontrolę spójności czasu; maksymalny rozrzut timestampów wspólnych endpointów wyniósł 10,18 s.
- Pięć wspólnych endpointów zwróciło HTTP 200 w 161 z 161 zbiorów.
- Spośród 2 750 odpowiedzi depth: 2 715 miało status `ok`, a 35 `partial`. Księgi częściowe wyłączono z pełnych symulacji.
- Wszystkie 54 migawki wejściowe holdoutu miały pełne 12 godzin obserwacji.
- Najlepszy wariant depth-aware wykazał 3 zyskowne wejścia q=1 na 190 wejść z późniejszą księgą; mediana najlepszego obserwowanego PnL pozostała ujemna.
- W natychmiastowym sweepie wszystkie 1 164 kompletne kombinacje miały ujemny PnL.

Pełne tabele, wyniki poszczególnych strategii i ograniczenia próby znajdują się w [raporcie końcowym](results-2026-11-05.md).

## Interpretacja i ograniczenia

1. Nie zmieniać rankingu produkcyjnego ani progu 8%.
2. Nie wdrażać wariantów Capital Velocity ani premii za ryzyko na podstawie tego zbioru.
3. Depth-aware pozostaje wyłącznie hipotezą do ewentualnych przyszłych testów offline; nie jest zatwierdzonym modelem produkcyjnym.
4. Próbkowane księgi nie dowodzą realizacji zleceń w kolejce. Obserwacje tych samych przedmiotów są zależne, a brak późniejszej księgi nie jest stratą ani zerowym wynikiem.
5. Nie obniżać progów po fakcie w celu uzyskania pozytywnego wyniku.

## Granice bezpieczeństwa

Eksperyment i replay były ograniczone do odczytu rynku i analizy offline. Nie składano zleceń, nie zmieniano rankingu ani progu 8%, nie modyfikowano crona, webhooków, baz produkcyjnych, stanu skanera ani konfiguracji VPS. Surowe snapshoty, eksporty DB i szczegółowe CSV pozostają poza repozytorium.

## Źródła scalenia

Poniższe pliki źródłowe zachowano bez usuwania. README scala ich kontekst i wskazuje bieżący wniosek; szczegółowe procedury, metodyka i wyniki pozostają w osobnych artefaktach.

| Źródło pierwotne | Zachowana ścieżka | Status źródła | Ostatnia merytoryczna zmiana |
|---|---|---|---|
| `MARKET_DEPTH_PILOT.md` | [pilot-2026-10-27.md](pilot-2026-10-27.md) | HISTORYCZNY | 2026-11-14 |
| `MARKET_DEPTH_PILOT_7D_2026-10-28.md` | [pilot-7d-2026-10-28.md](pilot-7d-2026-10-28.md) | HISTORYCZNY | 2026-11-13 |
| `MARKET_DEPTH_PILOT_7D_METHODOLOGY_2026-11-05.md` | [methodology-2026-11-05.md](methodology-2026-11-05.md) | HISTORYCZNY | 2026-11-13 |
| `MARKET_DEPTH_PILOT_7D_RESULTS_2026-11-05.md` | [results-2026-11-05.md](results-2026-11-05.md) | HISTORYCZNY | 2026-11-13 |
| `MARKET_DEPTH_PILOT_STATUS_2026-10-27.md` | [archiwalny checkpoint](../../archive/market-depth-pilot-status-2026-10-27.md) | ZASTĄPIONY | 2026-10-27 |
