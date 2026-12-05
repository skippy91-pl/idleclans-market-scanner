> **Status:** HISTORYCZNY  
> **Ostatnia merytoryczna zmiana:** 2026-10-25  
> Materiał historyczny lub pomocniczy; nie jest źródłem bieżącego statusu projektu. Bieżący stan: [STATUS_PROJEKTU.md](../../STATUS_PROJEKTU.md).

# Zbieranie snapshotów głębokości rynku

## Cel

Poprzedni backtest pokazał, że obserwowana cena lowest_sell nie dowodzi wykonalności arbitrażu. Skaner dotychczas zapisywał ceny i wolumen, ale nie zachowywał równoczesnych ofert kupna/sprzedaży ani ich ilości. Ta zmiana dodaje osobną, przyszłościową tabelę obserwacji, nie modyfikując istniejących kolumn price_history.

## Co jest zapisywane

Tabela market_depth_snapshots zapisuje dla maksymalnie pięciu najlepszych kandydujących okazji na udany przebieg skanera:

- czas obserwacji UTC, ID, nazwę i pozycję w rankingu;
- cenę, na której bazował skaner, średnie 24h i ważoną 7d, podatek, estymowany zysk na sztuce, estymowaną marżę i wolumen 24h;
- najlepszą ofertę sprzedaży (ask) wraz z ilością i najlepszą ofertę kupna (bid) wraz z ilością;
- różnicę ask-bid wyrażoną jako procent ask;
- sumę ilości oraz koszt wykupu pierwszych pięciu poziomów ofert sprzedaży;
- sumę ilości oraz wartość pierwszych pięciu poziomów ofert kupna.

Dla endpointu /api/PlayerMarket/items/prices/latest/comprehensive/{itemId} używany jest kształt potwierdzony w kontrakcie klienta API: pola lowestSellPricesWithVolume i highestBuyPricesWithVolume, a każdy poziom ma key (cenę) i value (ilość). Poziomy są sortowane lokalnie: ask rosnąco, bid malejąco.

## Ograniczenia i bezpieczeństwo

- Limit to pięć dodatkowych żądań GET na przebieg, po jednym na wybranego kandydata; timeout każdego żądania wynosi 5 sekund.
- Kolekcja odbywa się przed filtrem powiadomień o zmianie, więc pomiar jest zbierany nawet wtedy, gdy alert Discorda nie jest nowy.
- Błędny payload, pusta księga, brak jednej strony i błąd żądania są odróżniane. Nieobecna cena/wolumen jest zapisywana jako NULL, nigdy jako sztuczne zero.
- Tabela ma osobny indeks czasu i identyfikatora oraz retencję 30 dni, zgodną z retencją price_history.
- Nowa tabela jest tworzona przez init_db() przy zwykłym uruchomieniu skanera. Nie ma migracji ani przepisywania istniejących danych.
- Zapis jest telemetrią pomocniczą: błąd zapisu nie powinien zatrzymać głównego alertu. Nieudane pobranie księgi zapisuje status, aby widoczna była jakość pokrycia.
- estimated_profit_per_item to model oparty na średniej 24h i podatku, nie zysk wykonanej transakcji. Snapshot ofert nie rejestruje realizacji zlecenia i nie gwarantuje, że oferta pozostawała dostępna do zakończenia transakcji.
- Zmiana jest przygotowana jako kod do przeglądu. Nie uruchamia deployu, nie zmienia VPS-a i nie wysyła samodzielnie żądań do serwera z tej sesji.

## Jak użyć danych

Po wdrożeniu tej zmiany należy zebrać przynajmniej kilkanaście dni pomiarów, następnie wykonać offline analizę wykonalności: porównać candidate_buy_price z top1_sell_price, ilość kandydującą z głębokością ask, a późniejszy wynik z historycznymi snapshotami. Oddzielnie raportować przypadki depth_status != 'ok', bo brak danych nie powinien zostać uznany za zerowy spread ani za brak płynności.
