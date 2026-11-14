# Plan realizacji — mapa dalszego rozwoju

Ten dokument opisuje wyłącznie nadchodzące zadania. Bieżący stan, zakończone etapy Market Flipper, decyzje produkcyjne i metryki znajdują się w [STATUS_PROJEKTU.md](STATUS_PROJEKTU.md). Zasady operacyjne agenta określa [AGENTS.md](AGENTS.md).

## 1. Market Flipper — walidacja ręcznych realizacji

Wykorzystać lokalny dziennik `idleclans_market_flipper/journal.py` do porównania potencjału Top 1 i `priority_passive` z ręcznie zaobserwowanymi realizacjami.

- Zweryfikować kompletność cykli BUY → SELL, ilości fill/partial fill oraz rzeczywiste zmiany salda złota.
- Obliczać wynik netto i efektywność slotów wyłącznie dla zamkniętych, zbilansowanych cykli z potwierdzonym rozliczeniem.
- Oddzielać dane potwierdzone od brakujących; nie imputować wartości ani nie traktować symulowanego sweepu jako realizacji.
- Nie wyciągać wniosków o FIFO, pozycji w kolejce, prawdopodobieństwie fillu ani ETA z pojedynczej migawki.

Prace pozostają offline/analityczne. Handel nadal jest ręczny.

## 2. Crafting Arbitrage V3 — deterministyczny model bazowy

- Zdefiniować format danych receptur oraz graf zależności składników.
- Wyliczać pełny koszt łańcucha wejściowego, koszt craftingu i wartość wyjściową produktu końcowego.
- Rozdzielać ceny, ilości dostępne, koszty, podatek i wynik netto.
- Jawnie oznaczać brakujące ceny, niedostępne ilości i niepotwierdzoną semantykę zamiast zamieniać je na zero.
- Zapewnić deterministyczne fixture'y oraz testy bez sieci, produkcyjnej bazy i VPS.

## 3. Crafting Arbitrage V3.1 — walidacja i analiza wrażliwości

- Użyć dokładnie tych samych zamrożonych danych wejściowych co w V3.
- Zbadać wpływ zmian cen składników, ceny wyjściowej, podatku i dostępnej ilości.
- Uwzględnić ograniczenia płynności, brakujące składniki i niekompletne receptury.
- Raportować zakres wyniku, scenariusze oraz przyczyny odrzucenia, nie tylko pojedynczą wartość ROI.
- Nie zmieniać po cichu definicji metryk V3; każda różnica modelu musi być jawna i odtwarzalna.

## Dokumenty referencyjne Market Flipper

- [Instrukcja obsługi](docs/MARKET_FLIPPER_QUICKSTART.md)
- [Projekt i ograniczenia](docs/MARKET_FLIPPER_DESIGN.md)
- [Metodologia eksperymentu progów](docs/MARKET_FLIPPER_THRESHOLD_EXPERIMENT.md)
- [Wyniki eksperymentu progów](docs/MARKET_FLIPPER_THRESHOLD_EXPERIMENT_RESULTS_2026-11-12.md)

## Archiwum 7-dniowego pilotażu market-depth

Poniższe dokumenty są materiałami historycznymi. Wynik i decyzja produkcyjna **NO-GO** są podsumowane w [statusie projektu](STATUS_PROJEKTU.md).

- [Dokument i prerejestracja](docs/MARKET_DEPTH_PILOT_7D_2026-10-28.md)
- [Metodologia i pochodzenie danych](docs/MARKET_DEPTH_PILOT_7D_METHODOLOGY_2026-11-05.md)
- [Raport wyników](docs/MARKET_DEPTH_PILOT_7D_RESULTS_2026-11-05.md)
