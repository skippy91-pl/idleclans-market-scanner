# Mapa dalszego rozwoju ekonomicznego — Market Flipper i crafting

Ten dokument opisuje wyłącznie kierunki badań i rozwoju. Aktualny status, wynik pilotażu oraz baseline CI znajdują się w [STATUS_PROJEKTU.md](../STATUS_PROJEKTU.md), a obowiązujący plan w [PLAN_REALIZACJI.md](../PLAN_REALIZACJI.md).

## 1. Market Flipper — główny kierunek

Priorytetem jest poprawa jakości oceny pasywnego spreadu, płynności, ryzyka zamrożenia kapitału i rotacji slotów. Moduł pozostaje narzędziem analitycznym i dziennikiem ręcznych ofert.

Kolejność niezależnych prac:

1. Ujednolicić offline raportowanie per unikalny `item_id`: mediana, percentyle, IQR/rozrzut i stabilność obserwacji.
2. Rozdzielić potencjał ceny od ilości dostępnej na kolejnych poziomach księgi oraz od rzeczywistych zdarzeń fill/partial fill.
3. Rozszerzyć statystyki sweepu o jawne przypadki niekompletne i powody odrzucenia.
4. Przeanalizować dane z dziennika ofert: czas zajęcia slotu, rotację kapitału i wynik netto po podatku.
5. Porównywać warianty na identycznych, zamrożonych wejściach. Nie interpretować godzinnych snapshotów jako potwierdzenia realizacji w kolejce.

Dokumenty techniczne: [projekt i ograniczenia](MARKET_FLIPPER_DESIGN.md), [instrukcja](MARKET_FLIPPER_QUICKSTART.md), [eksperyment progów](MARKET_FLIPPER_THRESHOLD_EXPERIMENT.md) i [raport wyników eksperymentu](MARKET_FLIPPER_THRESHOLD_EXPERIMENT_RESULTS_2026-11-12.md).

## 2. Crafting Arbitrage V3 — model offline

Cel V3 to deterministyczny model porównawczy pełnego łańcucha craftingu. W pierwszej kolejności należy ustalić format danych receptur, graf zależności składników, koszt pozyskania wejść, koszt craftingu oraz wartość wyjściową produktu końcowego. Wynik ma być rozbity na składniki kosztu i przychodu, podatek, dostępne ilości i wynik netto.

Model musi jawnie oznaczać brak danych lub niepotwierdzoną semantykę. Nie wolno traktować brakującej ceny jako zera ani wyprowadzać możliwości realizacji wyłącznie z teoretycznej wyceny.

## 3. Crafting Arbitrage V3.1 — odporność modelu

V3.1 ma korzystać z tego samego, zamrożonego wejścia co V3 i sprawdzać odporność wniosków. Zakres badania:

- wrażliwość wyniku na ceny składników i produktu końcowego;
- wpływ podatku, dostępnej ilości i ograniczeń płynności;
- niekompletne receptury i brakujące składniki;
- porównanie scenariusza bazowego z konserwatywnymi wariantami wyceny;
- raportowanie zakresu wyniku i powodów odrzucenia.

V3.1 nie może po cichu zmieniać definicji metryk V3. Każda różnica modelu musi zostać opisana i odtworzona na tych samych danych.

## 4. Granice badań

- V3 i V3.1 są badaniami offline. Bez zapytań sieciowych z lokalnego sandboxa, bez produkcyjnej bazy i bez VPS.
- Nie składać, nie edytować, nie anulować ani nie odbierać ofert.
- Nie zmieniać produkcyjnego rankingu Market Scanner ani progu 8%.
- Nie commitować surowych snapshotów, baz, logów ani artefaktów runtime. W repozytorium umieszczać wyłącznie kod, testy i zagregowane wyniki dopuszczone do publikacji.
- Weryfikować każdy wniosek na danych wejściowych o znanym pochodzeniu i jawnych ograniczeniach.

## 5. Dokumenty 7-dniowego pilotażu market-depth

Materiały pozostają archiwum zakończonego badania:

- [Dokument i prerejestracja](MARKET_DEPTH_PILOT_7D_2026-10-28.md)
- [Metodologia i pochodzenie danych](MARKET_DEPTH_PILOT_7D_METHODOLOGY_2026-11-05.md)
- [Raport końcowy](MARKET_DEPTH_PILOT_7D_RESULTS_2026-11-05.md)

Wynik i wiążąca decyzja NO-GO są podsumowane wyłącznie w [statusie projektu](../STATUS_PROJEKTU.md).
