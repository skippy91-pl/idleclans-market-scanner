> **Status:** HISTORYCZNY  
> **Ostatnia merytoryczna zmiana:** 2026-10-17  
> Raport lub artefakt historyczny; opisuje wyłącznie wskazany okres i nie jest źródłem bieżącego statusu projektu. Bieżący stan: [STATUS_PROJEKTU.md](../../../STATUS_PROJEKTU.md).

# Raport testów i plan replay historycznego

**Data:** 17 października 2026  
**Zakres:** lokalne testy i dokumentacja; bez zmian produkcyjnych.

## Wyniki walidacji

- `python -m unittest discover -s tests -v`: **46 testów zaliczonych**.
- `python -m py_compile market_scanner.py analyze_market_trends.py`: **zaliczone**.
- CI: [przebieg weryfikacyjny](https://github.com/skippy91-pl/idleclans-market-scanner/actions/runs/39022721464).
- Testy używają atrap odpowiedzi i katalogów tymczasowych. Nie wysyłają żądań do prawdziwego API ani webhooków.
- Zadania SSH i deploy w workflow zostały pominięte.
- Dodano reguły ignorowania `items_cache.json` i `top_opportunity_chart.png`, czyli artefaktów generowanych przez analizator.

## Problemy i rozwiązania

1. **Nieustalony status dwóch plików stanu na VPS.** Kod skanera wskazuje na `scanner_state.json` w katalogu projektu, ale to nie ustala pochodzenia `[ścieżka serwera pominięta]`. Nie odczytywano serwera bez osobnej zgody.  
   **Rozwiązanie:** wykonać później jawnie zatwierdzony, tylko do odczytu audyt obu plików i sprawdzić ścieżkę używaną przez aktywny proces/cron. Niczego nie usuwać ani nie nadpisywać.

2. **Obecny zapis historii skanera nie zawiera wszystkich wejść potrzebnych do wiernego replay.** Tabela `price_history` zapisuje cenę najniższej oferty, średnią 24h i wolumen, ale nie zapisuje historycznej średniej 7d ani historycznej stawki podatku. Nie można więc uczciwie odtworzyć rankingu tak, jak został obliczony w danym momencie, korzystając wyłącznie z tych kolumn.  
   **Rozwiązanie:** przed replay pozyskać zatwierdzony, zamrożony zestaw wejściowych odpowiedzi/danych z wymaganymi polami. Nie odczytywać produkcyjnej bazy ani nie zmieniać jej schematu w ramach tego PR.

## Plan bezpiecznego replay

1. Przygotować fixture offline zawierający co najmniej: czas obserwacji, ID przedmiotu, najniższą cenę, średnią 24h, średnią 7d, wolumen 24h i podatek. Dodać metadane świeżości oraz źródła danych, jeżeli są dostępne.
2. Zamrozić fixture i zapisać jego SHA-256. Nie commitować produkcyjnej bazy, sekretów ani prywatnych plików runtime.
3. Oddzielić czyste obliczenia rankingu od pobierania API, zapisu DB, stanu i wysyłki Discord.
4. Uruchomić starą i nową logikę na dokładnie tym samym fixture w katalogu tymczasowym. Zablokować sieć i zastąpić wszystkie wyjścia zewnętrzne atrapami.
5. Porównać liczbę zaakceptowanych okazji, Top 10, szacowany zysk netto po podatku na sztukę, marżę, wolumen i oszacowany czas sprzedaży.
6. Odrzucać rekordy brakujące, nieprawidłowe lub zbyt stare. Kryteria biznesowe do walidacji: wolumen co najmniej 10 szt./dzień, marża co najmniej 8% i szacowany horyzont sprzedaży do 12 godzin.
7. Zdefiniować przed analizą próg „istotnego wzrostu zysku netto” dla ponownego alertu Discord. Do czasu decyzji nie kodować arbitralnego progu.
8. Opublikować różnice i ograniczenia jako raport. Nie zmieniać rankingu produkcyjnego ani nie wdrażać bez osobnej zgody.

## Granice wykonanych prac

Nie zmieniano kodu produkcyjnego, VPS, crona, produkcyjnej bazy ani plików stanu. Ten dokument opisuje plan replay, nie wynik replayu.
