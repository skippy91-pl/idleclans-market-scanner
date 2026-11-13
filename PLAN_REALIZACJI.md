# Plan realizacji — mapa dalszego rozwoju

Ten dokument jest mapą kierunków pracy, nie rejestrem bieżącego statusu. Stan, decyzje i metryki znajdują się wyłącznie w [STATUS_PROJEKTU.md](STATUS_PROJEKTU.md). Zasady operacyjne agenta określa [AGENTS.md](AGENTS.md).

## Główny kierunek: Market Flipper

Market Flipper pozostaje głównym obszarem nowych funkcji. Prace powinny zwiększać wiarygodność oceny rentowności, głębokości rynku, płynności i rotacji kapitału.

1. **Raportowanie offline:** agregacja po unikalnych `item_id`, mediany i percentyle, rozrzut wyników, stabilność pomiędzy migawkami oraz pełne statystyki sweepu.
2. **Jakość danych i płynność:** jawne rozróżnienie ceny referencyjnej, widocznej ilości, potencjalnego wyjścia i rzeczywistego fillu.
3. **Dziennik ofert:** analiza ręcznie zarejestrowanych zdarzeń, w tym fill/partial fill, anulowania, czasu zajęcia slotu i kapitału.
4. **Walidacja:** porównywanie wariantów na tych samych, zamrożonych wejściach; żadnego wnioskowania o realizacji z samego spreadu.

Dokumenty implementacyjne: [instrukcja Market Flipper](docs/MARKET_FLIPPER_QUICKSTART.md), [projekt i ograniczenia](docs/MARKET_FLIPPER_DESIGN.md), [metodologia eksperymentu progów](docs/MARKET_FLIPPER_THRESHOLD_EXPERIMENT.md) i [wyniki eksperymentu](docs/MARKET_FLIPPER_THRESHOLD_EXPERIMENT_RESULTS_2026-11-12.md).

## Badania offline arbitrażu craftingowego

### V3 — model bazowy

- Zdefiniować reprezentację receptur i zależności składników jako jawny graf.
- Obliczać koszt wejściowy pełnego łańcucha oraz wartość wyjściową produktu końcowego na wspólnym, zamrożonym zbiorze danych.
- Oddzielnie raportować koszty, podatek, dostępne ilości i teoretyczny wynik netto.
- Oznaczać brakujące ceny, niedostępną ilość i niepotwierdzone założenia zamiast imputować je zerami.
- Zapewnić deterministyczne fixture'y i testy offline.

### V3.1 — walidacja i analiza wrażliwości

- Porównać wyniki z V3 na dokładnie tym samym wejściu.
- Sprawdzić wrażliwość wyniku na zmianę kosztów składników, ceny wyjściowej, podatku i dostępnej ilości.
- Uwzględnić ograniczenia płynności na wejściu i wyjściu oraz scenariusze niepełnego łańcucha.
- Raportować zakres wyniku i przyczyny odrzucenia, nie tylko pojedynczy ROI.
- Utrzymać badania poza produkcją; nie składać ofert ani nie automatyzować craftingu.

## Archiwum 7-dniowego pilotażu market-depth

To materiały źródłowe do wniosków historycznych, a nie aktywny backlog ani zgoda na zmianę produkcji:

- [Dokument i prerejestracja](docs/MARKET_DEPTH_PILOT_7D_2026-10-28.md)
- [Metodologia i pochodzenie danych](docs/MARKET_DEPTH_PILOT_7D_METHODOLOGY_2026-11-05.md)
- [Raport wyników](docs/MARKET_DEPTH_PILOT_7D_RESULTS_2026-11-05.md)

