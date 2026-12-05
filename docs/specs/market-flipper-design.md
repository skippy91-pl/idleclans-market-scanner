> **Status:** HISTORYCZNY  
> **Ostatnia merytoryczna zmiana:** 2026-11-21  
> Materiał historyczny lub pomocniczy; nie jest źródłem bieżącego statusu projektu. Bieżący stan: [STATUS_PROJEKTU.md](../../STATUS_PROJEKTU.md).

# Idle Clans Market Flipper — propozycja projektu

**Status dokumentu:** pierwotna specyfikacja projektowa v0.1, przygotowana przed pełną implementacją modułu. Pierwsze wdrożenie Market Flipper na VPS zostało odnotowane 2026-11-09; aktualny kod i kontrakty opisują repozytorium oraz [specyfikacja skryptów](script-specifications.md). Bieżący stan wydania znajduje się w [STATUS_PROJEKTU.md](../../STATUS_PROJEKTU.md). Moduł pozostaje poza krytyczną ścieżką Market Scanner i nie wykonuje transakcji.  
**Wersja dokumentu:** 0.1 (historyczna baza projektowa)  
**Data:** 2026-11-09  
**Zakres:** pierwotny projekt niezależnego modułu analitycznego; handel pozostaje ręczny

## 1. Streszczenie

Market Flipper ma wskazywać przedmioty, dla których istnieje sensowna możliwość pasywnego przechwycenia spreadu pomiędzy ofertą kupna i sprzedaży. Zamiast prognozować przyszłą cenę na podstawie długiej historii, moduł ma analizować aktualną księgę ofert, podatek, widoczną głębokość, aktywność rynku oraz rzeczywiste wyniki własnych ofert.

Najważniejsza zmiana względem podejścia predykcyjnego:

- skaner ocenia **potencjał transakcji**, a nie obiecuje jej realizacji;
- kolejka i widoczna głębokość służą do oceny presji konkurencyjnych ofert, ale nie są traktowane jako dokładny model FIFO;
- czas realizacji pochodzi z własnego dziennika ofert, a nie z arbitralnej prognozy;
- ranking oparty na zysku na slot na godzinę może być używany dopiero po zgromadzeniu wystarczających danych o rzeczywistych realizacjach.

Dokument opisuje moduł eksperymentalny. Od 2026-11-09 Market Flipper jest głównym kierunkiem aktywnego rozwoju całego projektu; Market Scanner i Trend Analyzer pozostają w trybie utrzymaniowym. Ta decyzja nie zatwierdza zmiany ich rankingu produkcyjnego ani reguł z ZASADY_PROJEKTU.md.

### Aktualny priorytet rozwoju

1. **Wiarygodność rekomendacji:** walidacja świeżości i spójności bieżących danych, jawne ilości na poziomach BUY/SELL oraz czytelne powody kwalifikacji i odrzucenia.
2. **Płynność i ryzyko kapitału:** rozróżnienie potencjalnego spreadu od ilości realnie widocznej, monitorowanie trwałości warunków w kolejnych skanach oraz mierzenie kapitału i czasu zajęcia slotu na podstawie rzeczywiście zarejestrowanych zdarzeń.
3. **Weryfikacja wyników:** wykorzystywanie lokalnego dziennika do ręcznego rejestrowania ofert i realizacji; nie wyprowadzać prawdopodobieństwa fillu ani ETA z samej pojedynczej migawki.
4. **Jakość alertów:** utrzymać deduplikację i oceniać użyteczność sygnałów, nie maksymalizować liczby wiadomości.

Nie obniżać filtrów tylko po to, aby generować więcej rekomendacji. Negatywny wynik pilotażu głębokości rynku nie jest powodem do zmiany progu 8% Market Scannera ani do automatycznego wznawiania osobnego programu mikrostrukturalnego.

## 2. Cel i mierzalny rezultat

Celem jest dostarczenie krótkiej listy kandydatów do ręcznego handlu, z odpowiedzią na cztery pytania:

1. Jaki potencjalny zysk netto pozostaje po podatku?
2. Ile ilości można obsłużyć na podstawie widocznych poziomów ofert?
3. Jak duża konkurencja stoi przed naszą hipotetyczną ofertą?
4. Czy własne, historycznie zrealizowane oferty wskazują, że podobna okazja faktycznie rotuje?

Docelowy rezultat to nie prognoza ceny. To ranking jakości okazji oraz raport rzeczywistej skuteczności własnych ofert.

## 3. Zakres i granice

### W zakresie

- odczyt bieżących cen, ofert kupna i sprzedaży, głębokości oraz ustawień rynku;
- wyliczanie potencjalnej marży po podatku;
- analiza ilości na najlepszych poziomach i ilości na poziomach lepszych od naszej hipotetycznej ceny;
- orientacyjny wskaźnik presji kolejki, z jawnymi ograniczeniami;
- lokalny dziennik własnych ofert BUY/SELL i zdarzeń ich realizacji;
- raporty zrealizowanego zysku, czasu zajęcia slotu i rotacji kapitału;
- ręczny, małoskalowy pilotaż i walidacja semantyki danych.

### Poza zakresem

- automatyczne składanie, zmienianie, anulowanie lub odbieranie ofert w grze;
- automatyczne zakupy i sprzedaż;
- zmiana obecnego rankingu Market Scanner;
- zmiana progu produkcyjnego 8% ani limitów alertów Market Scannera;
- modyfikacja VPS, crona, produkcyjnej bazy SQLite, plików stanu, webhooków albo sekretów;
- przewidywanie przyszłej ceny, ML, wykrywanie spoofingu lub modelowanie nieudokumentowanej kolejności FIFO;
- uznawanie symulowanego fillu za rzeczywistą transakcję.

## 4. Fakty dotyczące rynku i kontraktu API

Poniższe punkty opierają się na publicznej dokumentacji API Idle Clans oraz dokumentacji Player Market. Szczegóły kontraktu po stronie klienta znajdują się także w repozytorium w docs/MARKET_API_CONTRACT.md.

### 4.1 Ustawienia rynku

Endpoint GET /api/Configuration/market-settings udostępnia między innymi:

- sellTaxPercentage — podatek pobierany od sprzedającego po zakończonej transakcji;
- maxOfferSlotsFree — łączny limit slotów ofert kupna i sprzedaży dla konta bez premium;
- maxOfferSlotsPremium — łączny limit slotów ofert kupna i sprzedaży dla konta premium.

Sloty kupna i sprzedaży współdzielą jeden limit. Wartości są konfigurowalne po stronie serwera, dlatego aplikacja ma je pobierać, a nie wpisywać na stałe.

### 4.2 Głębokość rynku

Endpoint GET /api/PlayerMarket/items/prices/latest/comprehensive/{itemId} udostępnia:

- do 10 najniższych ofert sprzedaży wraz z ilościami;
- do 10 najwyższych ofert kupna wraz z ilościami;
- średnie ceny z okresów 1d, 7d i 30d;
- trade volume z ostatnich 24 godzin.

W repozytorium format poziomów został opisany jako rekord z ceną i ilością. Klient musi walidować pola, dodatniość cen i ilości, kolejność poziomów, ID przedmiotu oraz kompletność odpowiedzi.

Odpowiedź comprehensive jest migawką bieżących ofert. Nie jest gwarancją, że te same ilości pozostaną dostępne w chwili składania własnej oferty.

### 4.3 Zachowanie Player Market

Dokumentacja Player Market opisuje mechanizm, w którym rynek próbuje znaleźć najlepszą dostępną transakcję. Przykładowo wystawienie sprzedaży po cenie niższej niż najlepsza istniejąca oferta kupna może zakończyć się wykonaniem po lepszej cenie. Podobna zasada jest opisana dla ofert kupna.

To ważne dla dziennika: cena limitu wpisana przy tworzeniu oferty nie może być automatycznie uznana za rzeczywistą cenę realizacji. Do obliczenia wyniku trzeba użyć faktycznej kwoty i ilości kupionej/sprzedanej.

Wiki podaje również, że przedmioty i złoto z zakończonych lub częściowo zrealizowanych ofert trzeba odebrać ręcznie. Wpis historii handlu może pojawić się dopiero po zakończeniu lub anulowaniu oferty, dlatego historia gry nie wystarcza do dokładnego śledzenia częściowych filli w czasie rzeczywistym.

### 4.4 Informacje, których nie wolno zakładać

Publiczny kontrakt nie potwierdza:

- dokładnej kolejności realizacji ofert o identycznej cenie, w tym reguły FIFO;
- naszej dokładnej pozycji w kolejce;
- czasu oczekiwania do realizacji konkretnej oferty;
- prawdopodobieństwa pełnego lub częściowego fillu;
- dostępności kompletnego, aktualizowanego w czasie rzeczywistym feedu własnych ofert i ich częściowych realizacji.

Dane o dziennym trade volume są użytecznym sygnałem aktywności, ale przed użyciem ich jako liczby sprzedanych sztuk na godzinę należy zweryfikować jednostkę i sposób agregacji. Nazwa pola nie jest specyfikacją jednostki.

## 5. Model potencjalnej okazji

Nie jest to arbitraż natychmiastowy. Strategia polega na wystawieniu cierpliwych ofert po obu stronach rynku i próbie przechwycenia spreadu. Natychmiastowe kupno po ask i natychmiastowa sprzedaż po bid zwykle oznacza przecięcie spreadu w niekorzystną stronę, jeszcze przed podatkiem.

Niech:

- B — najlepsza aktualna oferta kupna;
- A — najniższa aktualna oferta sprzedaży;
- t — aktualny podatek sprzedającego wyrażony jako procent;
- p_buy — nasza planowana cena zakupu;
- p_sell — nasza planowana cena sprzedaży.

### 5.1 Spread referencyjny

Jeżeli obie strony księgi istnieją i są poprawne:

    spread_pct = (A - B) / B * 100

Spread to tylko odległość między najlepszymi widocznymi ofertami. Nie jest prognozą zysku ani dowodem, że nasza oferta zostanie zrealizowana.

### 5.2 Potencjalny zysk netto na sztuce

    net_profit_per_item = p_sell * (1 - t / 100) - p_buy

    net_margin_pct = net_profit_per_item / p_buy * 100

Obliczenie zakłada, że obie strony naszej strategii zostaną zrealizowane po zakładanych cenach. W raporcie musi być oznaczone jako potencjalne, dopóki nie ma rzeczywistych filli.

### 5.3 Potencjalny zysk dla ilości

Dla ilości q należy rozdzielić dwie kalkulacje:

1. **Pasywny potencjał Top 1:** hipotetyczny BUY po najlepszym bid i SELL po najlepszym ask. Potencjalny wynik netto jest liniowo przemnożony przez q, ale ilość na najlepszych poziomach jest pokazywana osobno. To nie jest symulacja fillu.
2. **Natychmiastowy sweep widocznej księgi:** symulacja zakupu q przez kolejne poziomy ask i sprzedaży q przez kolejne poziomy bid. Dla każdej strony raport pokazuje ilość możliwą do obsłużenia i średnią cenę widocznego fillu. PnL po podatku jest wyliczany tylko wtedy, gdy obie strony pokrywają całe q.

Jeżeli widoczna głębokość nie pokrywa pełnej ilości po jednej ze stron, raport pokazuje ilość możliwą do obsłużenia i brakującą, a wynik pełnej transakcji pozostawia jako NULL. Nie wolno imputować brakującej ilości po hipotetycznej cenie.

Sweep jest symulacją opartą na pojedynczej sekwencyjnej migawce, a nie dowodem, że transakcja zostałaby wykonana po tych cenach. Pasywny potencjał Top 1 i natychmiastowy sweep są odrębnymi wskaźnikami.

## 6. Analiza kolejki i głębokości

### 6.1 Co mierzymy

Dla hipotetycznej oferty BUY po cenie p_buy:

- lepsza konkurencja po stronie kupna: suma widocznych ilości ofert kupna po cenie wyższej niż p_buy;
- ilość na tym samym poziomie ceny: widoczna ilość ofert kupna dokładnie po p_buy;
- głębokość na gorszych poziomach: ilości po cenie niższej niż p_buy.

Dla hipotetycznej oferty SELL po cenie p_sell:

- lepsza konkurencja po stronie sprzedaży: suma widocznych ilości ofert sprzedaży po cenie niższej niż p_sell;
- ilość na tym samym poziomie ceny: widoczna ilość ofert sprzedaży dokładnie po p_sell;
- głębokość na gorszych poziomach: ilości po cenie wyższej niż p_sell.

To są ilości widoczne w chwili odczytu. Nie identyfikują właścicieli ofert ani ich kolejności czasowej.

### 6.2 Queue Pressure

Proponowany wskaźnik roboczy ma pokazać, jak duża widoczna ilość stoi przed naszą hipotetyczną ceną w relacji do obserwowanej aktywności rynku.

Przykładowa postać po zweryfikowaniu jednostek aktywności:

    queue_pressure = visible_quantity_ahead / verified_traded_quantity_per_hour

Wynik może być prezentowany jako presja kolejki lub względny wskaźnik trudności realizacji. Nie należy nazywać go przewidywanym czasem realizacji, dopóki niezależna walidacja nie potwierdzi takiej interpretacji.

Warunki użycia:

- nie liczyć czasu realizacji z tradeVolume, dopóki nie są znane jego jednostka i sposób agregacji;
- jeżeli aktywność jest wyrażona liczbą transakcji, nie dzielić przez nią ilości ofert tak, jakby była liczbą sztuk;
- uwzględniać, że odpowiedź pokazuje najwyżej 10 poziomów i może nie zawierać całej konkurencji;
- oznaczać osobno brakujące poziomy, brak jednej strony rynku i nieaktualne dane;
- nie zakładać kolejności FIFO na poziomie tej samej ceny.

### 6.3 Prezentacja zamiast pozornej precyzji

Pierwsza wersja powinna prezentować konkretne obserwacje, np. ilość lepszych ofert i ilość na tym samym poziomie, oraz etykietę presji: niska / średnia / wysoka / nieznana. Progi etykiet wymagają kalibracji na danych z pilotażu.

Wskaźnik nie powinien zwracać ETA w minutach ani godzinach przed zebraniem rzeczywistych danych o realizacjach.

## 7. Ranking kandydatów

Ranking ma przechodzić przez kolejne warstwy, zamiast sortować wszystkie przedmioty wyłącznie po szerokości spreadu.

### 7.1 Bramka jakości danych

Odrzucić lub oznaczyć jako nieznane, gdy:

- brakuje jednej strony rynku;
- cena lub ilość jest zerowa, ujemna, niefinitywna albo ma niepoprawny typ;
- odpowiedź dotyczy innego itemId;
- dane przekraczają uzgodniony limit świeżości;
- zakres czasowy odczytów jest zbyt szeroki, aby traktować je jako jedną migawkę;
- ustawienia rynku lub podatek są niedostępne.

### 7.2 Bramka ekonomiczna

Dla wybranej ilości q obliczyć potencjalny zysk po podatku z uwzględnieniem głębokości. Odrzucić ujemny potencjalny wynik. Pozostałe kandydatury oznaczyć wielkością potencjalnego zysku i marży.

Próg 8% pozostaje regułą obecnego skanera. Nie jest automatycznie zatwierdzony jako filtr nowego Market Flipper. Ewentualny próg eksperymentalny musi być parametrem pilotażu i nie może zmieniać produkcji.

### 7.3 Warstwa płynności i kolejki

Dla każdej strony pokazać:

- ilość na najlepszym poziomie;
- ilość na poziomach lepszych od planowanej ceny;
- ilość na tym samym poziomie;
- widoczną głębokość dla testowanych ilości;
- 24h trade volume wraz z adnotacją o stanie weryfikacji semantyki;
- orientacyjną klasę presji kolejki.

### 7.4 Kolejność rankingu w wersji początkowej

Przed zebraniem danych o własnych realizacjach kolejność powinna uwzględniać:

1. poprawność i świeżość danych;
2. dodatni potencjalny zysk netto po podatku;
3. obsługiwalną ilość po obu stronach;
4. głębokość i presję konkurencyjnych ofert;
5. obserwowaną aktywność rynku.

Na tym etapie nie należy sortować według zysku na slot na godzinę, ponieważ czas realizacji nie jest jeszcze znany.

## 8. Rotacja slotów i kapitału

Oferty BUY i SELL współdzielą limit slotów. Sama marża na sztuce nie pokazuje, czy warto blokować jeden z ograniczonych slotów.

### 8.1 Profit per Slot per Hour

Po zebraniu własnych danych:

    profit_per_slot_hour =
        realized_net_profit / total_active_slot_hours

Licznik obejmuje wyłącznie zrealizowany zysk netto. Mianownik jest sumą czasu, przez który sloty były faktycznie zajęte przez oferty składające się na daną operację.

Dla ofert częściowo zrealizowanych należy zapisać osobno czas pierwszego fillu i czas pełnej realizacji. Niezakończone operacje są obserwacjami cenzurowanymi i nie mogą być traktowane jak pełne, zakończone cykle.

Wynik powinien być liczony najpierw per zakończony cykl, a dopiero potem agregowany dla przedmiotu lub strategii. Nie należy dzielić potencjalnego zysku przez wymyślony czas.

### 8.2 Rotacja kapitału

Opcjonalna druga metryka:

    profit_per_gold_hour =
        realized_net_profit / capital_committed_gold_hours

Ma pokazywać koszt alternatywny zamrożonego kapitału. Jest to metryka uzupełniająca, nie zamiennik wyniku na slot.

### 8.3 Wymagane rozróżnienia

Raport musi odróżniać:

- czas do pierwszej częściowej realizacji;
- czas do pełnej realizacji zakupu;
- czas do pełnej realizacji sprzedaży;
- czas całego cyklu BUY → SELL;
- czas zajęcia slotu;
- czas zamrożenia kapitału;
- czas od zakończenia oferty do odebrania złota/przedmiotów, jeżeli właściciel zdecyduje się go mierzyć.

## 9. Dziennik własnych ofert

Dziennik jest kluczowym źródłem danych do oceny rzeczywistej płynności. Powinien być prowadzony lokalnie, bez uzależnienia od tego, czy publiczne API udostępnia feed własnych ofert.

### 9.1 Minimalne zdarzenia

Każda oferta jest rejestrowana jako sekwencja zdarzeń:

- LISTED — wystawienie oferty;
- PARTIAL_FILL — częściowa realizacja;
- PRICE_CHANGED — zmiana ceny;
- CANCELLED — anulowanie;
- COMPLETED — pełna realizacja;
- COLLECTED — odebranie złota lub przedmiotów.

Dla zdarzenia należy zapisywać czas, stronę BUY/SELL, cenę limitu, ilość całkowitą, przyrost ilości zrealizowanej, faktyczną kwotę złota oraz ilość pozostałą.

Wartości, których użytkownik nie zna, pozostają NULL. Nie wolno odtwarzać brakującego czasu fillu z samego końcowego wpisu historii.

### 9.2 Pola dziennika

Minimalne pola rekordu oferty:

| Pole | Znaczenie |
|---|---|
| offer_id | Lokalny identyfikator oferty |
| cycle_id | Identyfikator cyklu BUY → SELL |
| item_id | ID przedmiotu |
| side | BUY albo SELL |
| listed_at | Czas wystawienia |
| limit_price | Cena limitu |
| quantity_total | Ilość wystawiona |
| filled_quantity | Ilość zrealizowana |
| first_fill_at | Czas pierwszego fillu |
| completed_at | Czas pełnej realizacji lub anulowania |
| cancelled_at | Czas anulowania, jeżeli dotyczy |
| actual_gold_delta | Rzeczywisty przyrost/ubytek złota |
| status | ACTIVE, PARTIAL, COMPLETED, CANCELLED |
| note | Opcjonalna notatka operatora |

Dla częściowych filli wymagany jest osobny strumień zdarzeń, aby nie nadpisywać historii pojedynczym końcowym stanem.

### 9.3 Dziennik a historia gry

Ponieważ historia handlu może nie pokazywać otwartej, częściowo zrealizowanej oferty, dziennik powinien umożliwiać ręczne dopisywanie zdarzeń. Po zakończeniu oferty można uzgodnić dziennik z końcową historią gry.

Nie należy deklarować automatycznego śledzenia filli, dopóki nie zostanie potwierdzony odpowiedni endpoint i jego semantyka.

## 10. Proponowany podział danych lokalnych

Projekt może użyć oddzielnej bazy SQLite lub osobnego zestawu tabel w wyraźnie odseparowanej bazie eksperymentalnej. Wybór miejsca przechowywania wymaga decyzji przed implementacją. Nie należy używać produkcyjnej bazy Market Scanner.

Proponowane encje:

### market_observations

- item_id;
- captured_at;
- bid_levels i ask_levels jako znormalizowane dane poziomów;
- average_price_1d, average_price_7d, average_price_30d;
- trade_volume_1d wraz z oknem i statusem weryfikacji jednostki;
- sell_tax_percentage;
- max_offer_slots_free i max_offer_slots_premium;
- timestampy pobrania poszczególnych endpointów;
- hash danych wejściowych i status walidacji.

### offer_cycles

- cycle_id;
- item_id;
- planned_quantity;
- started_at i ended_at;
- realized_net_profit;
- active_slot_hours;
- committed_gold_hours;
- status i powód zamknięcia.

### offer_events

- event_id;
- offer_id i cycle_id;
- event_type;
- event_at;
- side;
- limit_price;
- quantity_total;
- filled_quantity_delta;
- actual_gold_delta;
- remaining_quantity;
- source i note.

### Zasady przechowywania

- nie commitować bazy SQLite, logów, eksportów z konta ani surowych danych runtime;
- nie przechowywać sekretów ani danych uwierzytelniających;
- testy korzystają z tymczasowej bazy i syntetycznych fixture'ów;
- dane osobiste lub identyfikatory konta nie są potrzebne do podstawowego rankingu.

## 11. Proponowany interfejs raportu

Każdy kandydat powinien pokazywać co najmniej:

| Pole | Opis |
|---|---|
| Item | Nazwa i ID przedmiotu |
| Best bid / qty | Najwyższa oferta kupna i widoczna ilość |
| Best ask / qty | Najniższa oferta sprzedaży i widoczna ilość |
| Spread | Różnica Top 1 przed podatkiem |
| Tax | Aktualna stawka sprzedającego |
| Net potential | Potencjalny zysk netto na sztuce i dla q |
| Depth coverage | Ilość obsługiwana po obu stronach |
| Queue pressure | Widoczna presja konkurencji lub UNKNOWN |
| Trade volume | Surowa wartość i status semantyki |
| Own fill history | Liczba własnych cykli i wyniki, jeżeli istnieją |
| Slot/hour | Rzeczywisty wynik tylko dla wystarczającej próbki |
| Recommendation | BUY / SELL / WAIT / SKIP jako etykieta analityczna |

Etykieta BUY/SELL oznacza jedynie kierunek rozważanej ręcznej oferty. Nie uruchamia żadnej akcji w grze.

## 12. Pilotaż i walidacja

### Etap A — walidacja kontraktu

1. Potwierdzić pola odpowiedzi comprehensive i market-settings na aktualnej próbce API.
2. Zapisać surową wartość tradeVolume oraz porównać ją z rzeczywistą aktywnością w wybranych przedmiotach.
3. Rozstrzygnąć, czy tradeVolume oznacza liczbę sztuk, wartość/ilość agregowaną, czy liczbę zdarzeń/transakcji w danym kontrakcie.
4. Potwierdzić zachowanie cen wykonania i price improvement na małych, ręcznych transakcjach.
5. Nie zakładać FIFO ani dokładnej pozycji kolejki bez dowodu.

### Etap B — obserwacja rynku

- czas trwania: 3–7 dni jako pierwszy ograniczony pilot;
- próbka: orientacyjnie 10–20 kandydatów z różnymi spreadami i poziomami aktywności;
- częstotliwość obserwacji: ograniczona, uzgodniona przed uruchomieniem i zgodna z limitami API;
- zachować migawki i manifest poza repozytorium;
- rejestrować brakujące próbki, błędy i nieaktualne odpowiedzi;
- nie składać zleceń automatycznie.

### Etap C — małe, ręczne oferty testowe

Właściciel sam wybiera wielkość i limit zaangażowanego kapitału. Dla każdej oferty prowadzić dziennik zdarzeń. Nie zwiększać skali tylko dlatego, że spread na ekranie jest szeroki.

### Etap D — ocena

Raport pilotażu powinien podawać:

- odsetek kandydatów z kompletną księgą;
- rozkład spreadu i potencjalnej marży po podatku;
- głębokość dostępna dla q=1/5/10 lub innych z góry ustalonych ilości;
- udział ofert z jakąkolwiek realizacją;
- czas do pierwszego i pełnego fillu;
- udział pełnych, częściowych, anulowanych i nadal otwartych ofert;
- zrealizowany zysk netto;
- zysk na slot na godzinę dla zakończonych cykli;
- zysk na gold-hour, jeśli dziennik ma wystarczające dane;
- błędy lub niezgodności w semantyce tradeVolume.

Brak realizacji w krótkim oknie nie oznacza automatycznie trwałej niepłynności. Otwarta oferta na końcu pilotażu jest obserwacją cenzurowaną, a nie zakończoną stratą.

## 13. Kryteria akceptacji przed implementacją produkcyjną

Moduł może przejść z etapu dokumentacji do implementacji po spełnieniu następujących warunków:

- [ ] kontrakt market-settings i comprehensive zweryfikowany na aktualnej odpowiedzi;
- [ ] semantyka tradeVolume opisana, jednostka potwierdzona albo wskaźnik jawnie ograniczony do surowej aktywności;
- [ ] obliczenia podatku, spreadu i zysku pokryte testami syntetycznymi;
- [ ] obsługa niepełnej głębokości i brakującej strony rynku pokryta testami;
- [ ] dziennik zachowuje częściowe fill'e i pełną historię zdarzeń;
- [ ] metryki czasu i profit-per-slot-hour liczone tylko z odpowiednich zdarzeń;
- [ ] testy nie dotykają produkcyjnej bazy, VPS, crona ani webhooków;
- [ ] istnieje raport z ręcznego pilotażu z ograniczeniami i wynikami;
- [ ] właściciel zatwierdził odrębnie zakres implementacji.

Zmiana produkcyjnego rankingu wymaga dodatkowo porównania na tych samych danych, niezależnej oceny wyników oraz osobnej, jawnej decyzji właściciela. Samo ukończenie pilotażu Market Flipper nie jest zgodą na zmianę rankingu.

## Opcjonalne raportowanie Discord

Moduł udostępnia jawnie wywoływane powiadomienia webhookiem i korzysta z istniejącej konfiguracji `DISCORD_WEBHOOK_URL`. Wysyłka nadal wymaga flagi CLI `--discord`; bez niej nie jest wykonywany request do Discorda.

- Treść obejmuje maksymalnie 5 rekomendacji dla 1 000 sztuk; `--discord-max-items` pozwala ustawić limit od 1 do 10.
- Kandydat musi mieć dodatni potencjał po podatku oraz co najmniej 1 000 sztuk na obu najlepszych poziomach BUY i SELL.
- Każda pozycja pokazuje nazwę/ID, ilość i cenę BUY, wymagany kapitał, cenę SELL oraz potencjalny zysk netto dla 1 000 sztuk.
- Deduplikacja wysyła wyłącznie nowe pozycje bieżącego Top 5, powroty po wypadnięciu z Top 5 oraz istotne zmiany zysku netto.
- Próg istotnej zmiany wynosi domyślnie 5% względem ostatniego skutecznie wysłanego alertu; zmiana cen BUY/SELL jest zgłaszana, jeżeli powoduje zmianę potencjalnego zysku netto o co najmniej ten próg.
- Cooldown wynosi domyślnie 120 minut dla każdego przedmiotu. Nowe/powracające zdarzenie pozostaje oczekujące podczas cooldownu, jeśli pozycja nie wypadnie ponownie z Top 5.
- Brak zdarzeń oznacza brak POST i brak pustej wiadomości. Zniknięcie rekomendacji nie generuje alertu.
- Trwały stan znajduje się w osobnej bazie `~/.idleclans-market-flipper/notifications.db`, niezależnej od dziennika ofert i produkcyjnej bazy Market Scannera.
- Cooldown oraz punkt odniesienia zysku są aktualizowane dopiero po skutecznej odpowiedzi webhooka. Parametry można zmienić przez `--discord-change-threshold-pct`, `--discord-cooldown-minutes` i `--discord-state-db`.
- Wzmianki Discord są wyłączone. Raport JSON jest zapisywany przed próbą wysyłki; testy używają mocków i nie wykonują prawdziwych POST.

Powiadomienie jest prezentacją potencjału pasywnej strategii Top 1, a nie sygnałem do wykonania transakcji. Moduł nie składa, nie edytuje, nie anuluje ani nie odbiera ofert w grze.
## 14. Kolejność realizacji — zakres historycznej wersji v0.1

Poniższa tabela rejestruje pierwotną kolejność i stan realizacji koncepcji v0.1. Nie jest bieżącym backlogiem; aktualne zadania znajdują się w [PLAN_REALIZACJI.md](../../PLAN_REALIZACJI.md).

| Priorytet | Zadanie | Stan realizacji v0.1 |
|---|---|---|
| 1 | Zweryfikować jednostkę tradeVolume i ograniczenia API | Otwarte; raw tradeVolume jest używane wyłącznie do sortowania kandydatów |
| 2 | Zdefiniować model migawki i testy obliczeń | Zrobione dla syntetycznych danych i odczytu API |
| 3 | Zbudować skaner spreadu i głębokości offline | Zaimplementowane i wdrożone: GET-only, Top 1 i sweep do 10 zwróconych poziomów |
| 4 | Dodać Queue Pressure jako wskaźnik opisowy | Zaimplementowane dla widocznych ilości na najlepszej cenie; bez FIFO i ETA |
| 5 | Zbudować lokalny dziennik ofert | Zaimplementowany: ręczne zdarzenia i częściowe fille |
| 6 | Przeprowadzić ręczny pilot 3–7 dni | Oczekuje na obserwacje i ręczne wpisy właściciela |
| 7 | Obliczyć profit per slot per hour | Wzór i walidacja księgowa zaimplementowane; wymaga rzeczywistych, kompletnych cykli |
| 8 | Przedstawić wyniki właścicielowi | Po pilotażu |

## 15. Zależności i zgodność z istniejącym projektem

- ZASADY_PROJEKTU.md pozostaje dokumentem nadrzędnym.
- docs/MARKET_API_CONTRACT.md pozostaje punktem odniesienia dla aktualnego klienta API.
- docs/ECONOMIC_MICROSTRUCTURE_ROADMAP.md pozostaje wcześniejszym planem badań mikrostruktury. Ten dokument proponuje prostszą, odrębną ścieżkę eksperymentalnego Market Flipper i nie kasuje wcześniejszych wyników ani ograniczeń.
- Wyniki wcześniejszego pilotażu depth-aware nie stanowią dowodu, że pasywne oferty zostaną zrealizowane. Nowa hipoteza wymaga własnego dziennika i osobnej walidacji.
- Dotychczasowy Market Scanner i Trend Analyzer pozostają bez zmian.
- Wdrożony moduł ma izolowane dane i testy oraz pozostaje narzędziem GET-only/read-only poza krytyczną ścieżką istniejącego Market Scanner.

## 16. Źródła

1. Oficjalna dokumentacja API Idle Clans: https://query.idleclans.com/api-docs/index.html
   - market-settings;
   - PlayerMarket comprehensive prices;
   - PlayerMarket summary i history.
2. Dokumentacja Player Market w Idle Clans Wiki: https://idleclans.wiki/w/Player_market
   - oferty kupna i sprzedaży;
   - zachowanie best-deal / price improvement;
   - ręczne odbieranie przedmiotów i złota;
   - opóźnienie wpisu historii dla częściowo zrealizowanych ofert.
3. Repozytorium: docs/MARKET_API_CONTRACT.md.
4. Repozytorium: docs/ECONOMIC_MICROSTRUCTURE_ROADMAP.md.
5. Repozytorium: ZASADY_PROJEKTU.md.

Dokumentację Wiki należy traktować jako opis mechaniki gry, a nie formalny kontrakt API. W razie rozbieżności z rzeczywistym zachowaniem gry/API trzeba zapisać obserwację, zweryfikować ją i zaktualizować dokumentację.
