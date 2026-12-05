> **Status:** HISTORYCZNY  
> **Ostatnia merytoryczna zmiana:** 2026-11-13  
> Materiał historyczny lub pomocniczy; nie jest źródłem bieżącego statusu projektu. Bieżący stan: [STATUS_PROJEKTU.md](../STATUS_PROJEKTU.md).

# Market Flipper — wyniki eksperymentu progów ROI (2026-11-12)

**Status:** eksperyment zakończony; dokumentacja wyników i plan kolejnego etapu
**Zakres:** archiwalny eksperyment offline; ta notatka nie jest bieżącym checkpointem repozytorium.
**Zakres pomiaru:** 3 migawki, odstęp 30 minut, 100-elementowy limit skanu, progi 5/10/15%, ilości 100/250/500/1 000 szt.

## 1. Streszczenie wykonawcze

- Zebrano trzy kompletne migawki rynku i przeprowadzono analizę offline. Raport JSON nie zawiera błędów strukturalnych.
- Próg 10% jest najlepszym **kandydatem do dalszej walidacji**, a nie zatwierdzonym progiem produkcyjnym: zachowuje większą liczbę kwalifikujących się pozycji niż 15%, jednocześnie poprawiając medianę pasywnego ROI względem 5%.
- Wszystkie 1 164 kompletne obserwacje natychmiastowego sweepu (po deduplikacji wymiaru progu) miały ujemny PnL. W tej próbce natychmiastowe kupno po ASK i natychmiastowa sprzedaż po BID nie były opłacalne po podatku.
- Wysokie ROI nie oznacza dostępności dużej ilości. Raw piranha, Porcini, Blueberry i Diamond amulet ilustrują, dlaczego należy zawsze uwzględniać widoczną ilość na obu najlepszych poziomach.
- Nie zmieniono produkcyjnego rankingu, progów Discord, harmonogramów, baz ani konfiguracji VPS. Wynik jest materiałem badawczym.

## 2. Zbiór danych i kontrola jakości

| Parametr | Wynik |
|---|---:|
| Migawki | 3 |
| Czas migawki 1 (UTC) | 2026-11-12 18:51:10.529 |
| Czas migawki 2 (UTC) | 2026-11-12 19:21:10.705 |
| Czas migawki 3 (UTC) | 2026-11-12 19:51:10.957 |
| Odstęp | ok. 30 minut |
| Przedmioty w pojedynczej migawce | 97 |
| Unikalne item_id w całym oknie | 101 |
| Wiersze observations w JSON | 3 492 |
| Wiersze danych w CSV | 3 492 |
| Błędy strukturalne analizatora | 0 |

Pliki JSON i CSV zawierają ten sam zestaw 3 492 obserwacji. Każda bazowa obserwacja przedmiot/migawka/ilość jest powielona dla trzech wartości progu ROI. Dlatego obliczenia sweepu należy deduplikować po (snapshot_index, item_id, quantity): daje to 1 164 niezależne kombinacje, czyli 291 na każdą testowaną ilość. Nie należy traktować trzech progów jako trzech niezależnych pomiarów rynku.

Pliki wejściowe pozostają artefaktami runtime poza repozytorium. Skróty SHA-256 dostarczonych plików:

- results.json (2 934 912 bajtów): 13a7ebaa44c47c65661a595115970143beade7f2614e4c2f8c4f08efe42bd670
- results.csv (450 803 bajtów): 5f0f9e6498450fdc5e59b542b87b6dec974fb6ba86a7cd3521a7e37ecdb9f061

## 3. Wyniki pasywnego BUY → SELL

Scenariusz pasywny wylicza potencjalny zysk po podatku przy założeniu zakupu po najlepszym BID i późniejszej sprzedaży po najlepszym ASK. Kwalifikacja dla ilości wymaga, aby widoczny najlepszy poziom BUY i SELL pokrywał całą ilość. Nie modeluje to kolejki FIFO, prawdopodobieństwa realizacji, czasu oczekiwania ani konkurencji.

| ROI min. | Ilość | Obserwacje kwalifikujące | Unikalne ID | ID kwalifikujące w każdej z 3 migawek | Mediana ROI | Mediana potencjalnego zysku | Mediana kapitału |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 5% | 100 | 221 | 81 | 66 | 27,92% | 3 804,00 | 11 900,00 |
| 5% | 250 | 212 | 79 | 61 | 27,64% | 9 516,25 | 29 750,00 |
| 5% | 500 | 195 | 78 | 52 | 27,35% | 18 305,00 | 59 500,00 |
| 5% | 1 000 | 174 | 72 | 46 | 27,92% | 38 090,00 | 123 000,00 |
| 10% | 100 | 201 | 76 | 58 | 29,64% | 3 908,00 | 10 000,00 |
| 10% | 250 | 193 | 74 | 54 | 29,82% | 9 770,00 | 26 500,00 |
| 10% | 500 | 178 | 73 | 47 | 29,82% | 19 527,50 | 50 250,00 |
| 10% | 1 000 | 158 | 67 | 41 | 30,26% | 40 955,00 | 109 000,00 |
| 15% | 100 | 167 | 61 | 49 | 33,14% | 3 936,00 | 8 900,00 |
| 15% | 250 | 160 | 59 | 46 | 33,63% | 10 238,75 | 23 500,00 |
| 15% | 500 | 147 | 58 | 40 | 33,61% | 19 680,00 | 47 000,00 |
| 15% | 1 000 | 130 | 54 | 34 | 33,76% | 44 580,00 | 94 000,00 |

Kolumna „ID kwalifikujące w każdej z 3 migawek” jest bardziej rygorystyczna niż liczba unikalnych ID w całym zbiorze: przedmiot musiał spełnić próg ROI i pokrycie ilości w każdej migawce. Przykładowo dla 1 000 szt. próg 10% daje 41 takich powtarzalnych ID; próg 15% daje 34, a próg 5% daje 46.

### Porównanie progów dla 1 000 sztuk

- 5%: 174 kwalifikujące obserwacje, 72 ID w całym zbiorze, 46 ID we wszystkich trzech migawkach; mediana ROI 27,92%, mediana zysku 38 090, mediana kapitału 123 000.
- 10%: 158 obserwacji, 67 ID, 41 ID we wszystkich migawkach; mediana ROI 30,26%, mediana zysku 40 955, mediana kapitału 109 000.
- 15%: 130 obserwacji, 54 ID, 34 ID we wszystkich migawkach; mediana ROI 33,76%, mediana zysku 44 580, mediana kapitału 94 000.

Próg 15% dostarcza wyższej mediany ROI i potencjalnego zysku, lecz ogranicza liczbę kandydatów. Próg 5% daje większy zasięg, ale niższą medianę ROI. Próg 10% jest sensownym kompromisem do następnego testu, ale jedna godzina danych nie uzasadnia zmiany ustawień produkcyjnych.

## 4. Kandydaci spełniający próg 10% i ilość 1 000 w każdej migawce

Poniższa lista jest deduplikowana po item_id i obejmuje tylko przedmioty, które w każdej z trzech migawek spełniały próg 10% oraz widoczne pokrycie 1 000 sztuk na obu najlepszych poziomach. Wartości są medianami z trzech obserwacji, a zakres pokazuje minimum–maksimum ROI.

| ID | Przedmiot | Mediana ROI | Zakres ROI | Mediana kapitału | Mediana potencjalnego zysku |
|---:|---|---:|---:|---:|---:|
| 28 | Tin ore | 241,00% | 241,00–241,00% | 9 000 | 21 690 |
| 32 | Silver ore | 206,90% | 206,90–206,90% | 30 000 | 62 070 |
| 828 | common_clay_core | 153,00% | 153,00–153,00% | 117 000 | 179 010 |
| 14 | Raw salmon | 144,41% | 144,41–147,50% | 32 000 | 46 210 |
| 164 | Cooked cod | 126,29% | 126,29–126,29% | 56 000 | 70 720 |
| 114 | Cooked meat | 110,38% | 110,38–110,38% | 40 000 | 44 150 |
| 30 | Iron ore | 103,82% | 103,82–301,82% | 17 000 | 17 650 |
| 38 | Gold bar | 66,74% | 66,74–68,47% | 57 000 | 38 040 |
| 263 | Platinum arrow | 64,38% | 64,38–64,38% | 53 000 | 34 120 |
| 138 | Onion | 53,45% | 53,45–53,45% | 20 000 | 10 690 |

To nadal lista kandydatów na podstawie widocznego top-of-book, a nie dowód, że kapitał da się zainwestować i odzyskać po wskazanych cenach. Iron ore ma szczególnie duży rozrzut ROI (103,82–301,82%) i wymaga osobnej kontroli przyczyny zmiany.

## 5. Wysokie ROI kontra rzeczywiste pokrycie ilości

Kilka przykładów pokazuje, dlaczego samo sortowanie po ROI jest niewystarczające:

| Przedmiot | Obserwowany ROI | Ograniczenie widocznej ilości | Wniosek |
|---|---:|---|---|
| Raw piranha (ID 159) | 560,00% | Najlepszy ASK: 525, 525 i 25 szt. w kolejnych migawkach | Nie pokrywa 1 000 szt. w żadnej migawce; w trzeciej nie pokrywa nawet 100 szt. |
| Porcini (ID 125) | 335,60% | Najlepszy ASK: 297 szt. w każdej migawce | Pokrywa 100 i 250 szt., ale nie 500 ani 1 000 szt. |
| Blueberry (ID 122) | 320,75% w pierwszej, 296,00% później | Najlepszy ASK: 123 425, następnie 38 i 38 szt. | Duży rozmiar był dostępny tylko w pierwszej migawce; nie jest stabilnym kandydatem 1 000 szt. |
| Diamond amulet (ID 375) | 77,80% | Najlepszy BID: 1 szt. w każdej migawce | Nie spełnia pokrycia żadnej testowanej ilości od 100 szt. |
| ignis_heartwood (ID 913) | ok. 14,20% | Najlepszy ASK: 214, 788 i 1 177 szt. | Pokrycie 1 000 szt. występuje dopiero w trzeciej migawce; rekord o wysokim nominalnym zysku nie jest stabilną okazją 1 000 szt. |

Próg ilościowy opiera się na widocznej wielkości najlepszych poziomów. Nie modeluje kolejki, pozycji oferty, częściowych filli ani tego, czy poziom utrzyma się do czasu złożenia oferty.

## 6. Wyniki natychmiastowego sweepu

Sweep symuluje natychmiastowy zakup przez poziomy ASK, a następnie natychmiastową sprzedaż przez poziomy BID, z podatkiem sprzedawcy. To nie jest scenariusz pasywnego market-makingu; jest to test, czy natychmiastowe przejście przez bieżącą księgę ma dodatni PnL.

| Ilość | Kompletne kombinacje (3 migawki × 97 ID) | Dodatni PnL | Ujemny PnL | Mediana ROI sweep | Mediana PnL sweep |
|---:|---:|---:|---:|---:|---:|
| 100 | 291 | 0 | 291 | -18,93% | -3 586 |
| 250 | 291 | 0 | 291 | -18,93% | -8 965 |
| 500 | 291 | 0 | 291 | -20,61% | -17 930 |
| 1 000 | 291 | 0 | 291 | -20,81% | -35 860 |

Łącznie: 1 164 z 1 164 kompletnych kombinacji sweep miało ujemny PnL; żadna nie osiągnęła zera ani dodatniego wyniku. W tej próbce nie ma podstaw do strategii natychmiastowego kupna i natychmiastowej odsprzedaży. Ujemny sweep nie obala pasywnego scenariusza, ponieważ ten zakłada późniejszy fill po cenach BID/ASK; pokazuje jednak koszt natychmiastowego przekroczenia spreadu po obu stronach.

## 7. Poprawki analizatora — schema v2

Pierwotne raportowanie miało dwa ograniczenia: rankingi Top 10 sortowały pojedyncze obserwacje, więc ten sam item_id mógł zajmować kilka pozycji, a sweep pokazywał jedynie liczbę kompletnych przypadków i medianę PnL. Poprawki offline rozwiązują oba problemy:

1. Rankingi Top 10 są deduplikowane po item_id, osobno dla każdej kombinacji progu ROI i ilości. Każdy przedmiot zajmuje najwyżej jedną pozycję w rankingu.
2. Ranking nominalnego zysku sortuje po medianie potencjalnego zysku netto z kwalifikujących się migawek; ranking ROI sortuje po medianie ROI kwalifikujących się migawek.
3. Agregat przedmiotu zawiera liczbę migawek obecności, liczbę migawek z poprawnymi danymi oraz liczbę migawek, w których przedmiot spełnił jednocześnie próg ROI i pokrycie ilości. Raportuje medianę, minimum i maksimum ROI, medianę/minimum/maksimum potencjalnego zysku oraz medianę wymaganego kapitału.
4. Statystyki sweepu są niezależne od progu ROI i deduplikowane po (snapshot_index, item_id, quantity). Pokazują kompletne/niekompletne przypadki, liczbę dodatnich/zerowych/ujemnych PnL, medianę ROI i PnL oraz minima i maksima.
5. Brakujące i niekompletne dane nadal nie są zamieniane na zero. Zero PnL klasyfikowane jest z tolerancją 1e-9. Analizator odrzuca również niefinitywne progi ROI (NaN/Infinity).
6. Eksport observations do CSV pozostaje szczegółowy: nadal zawiera wszystkie wiersze obserwacji per migawka, item_id, próg i ilość. Nowe agregaty są dostępne w JSON i czytelnym raporcie Markdown.

Nowy raport JSON ma schema_version=2 i dodaje item_aggregates oraz sweep_summaries. Nie zmienia to semantyki danych wejściowych ani obliczeń produkcyjnych. Testy regresji obejmują deduplikację rankingu, mediany i zakresy ROI, rozróżnienie obecności od kwalifikacji oraz rozkład sweep PnL.

## 8. Plan działania

### Etap 1 — poprawa raportowania offline

**Status: wykonano w PR #43.**

- Rankingi zostały zdeduplikowane po item_id i używają median per przedmiot zamiast powtarzających się obserwacji.
- JSON zawiera agregaty per item_id/próg/ilość: obecność, kwalifikacje, medianę/minimum/maksimum ROI oraz statystyki potencjalnego zysku i kapitału.
- Sweep jest raportowany niezależnie od progu: kompletność, dodatnie/zerowe/ujemne PnL, mediany i zakresy ROI/PnL.
- Dodano regresje dla deduplikacji, agregacji, pokrycia ilości i rozkładu sweepu.
- Zmiany są offline-only; produkcyjny skaner, progi, Discord, harmonogramy, SQLite i VPS nie zostały zmienione.

### Etap 2 — dłuższa obserwacja rynku

- Wykonać osobny, 24-godzinny pomiar z migawką co 2 godziny (13 migawek łącznie, T+0 do T+24h), utrzymując limit 100 i ilości 100/250/500/1 000.
- Maksymalny budżet wynosi do ok. 1 300 zapytań depth dla 13 skanów przy pełnym limicie 100; skany wykonywać sekwencyjnie, bez równoległego obciążania API i z poszanowaniem 429/throttlingu.
- Zachować timestampy, błędy i oryginalne JSON. Nie zastępować brakujących danych zerami. Zapisać każdy pomiar w nowym katalogu uruchomienia.
- Powtórzyć analizę progów 5/10/15%; sprawdzić, czy kandydaci z listy q=1 000 utrzymują sygnał w różnych porach, a nie tylko w jednym oknie.

### Etap 3 — ręczna walidacja realizacji

- Po dłuższym pomiarze wybrać niewielką listę pozycji z powtarzalnym ROI i pokryciem właściwej ilości.
- Dla wybranych pozycji prowadzić ręczny, ograniczony test BUY → SELL i rejestrować każdą ofertę oraz zdarzenia fill/partial fill/cancel w lokalnym dzienniku Market Flippera.
- Porównać rzeczywisty czas realizacji, częściowe wypełnienia, kapitał zajęty i PnL netto po podatku z potencjałem wyliczonym z migawki.
- Nie automatyzować składania, edycji, anulowania ani odbierania ofert. Nie wysyłać dodatkowych alertów bez osobnej decyzji.

### Etap 4 — decyzja produkcyjna

- Próg 10% traktować jako hipotezę bazową do następnej walidacji, a 5% i 15% jako warianty porównawcze.
- Nie zmieniać obecnego progu produkcyjnego ani rankingu Discord na podstawie tego godzinnego eksperymentu.
- Zmianę produkcyjną rozważyć dopiero po dłuższej obserwacji i ręcznym pomiarze realizacji; wymaga osobnego PR, CI, decyzji właściciela i osobnego deployu.

## 9. Granice i bezpieczeństwo

- Eksperyment korzystał z odczytów rynku GET-only; Discord był wyłączony.
- Analizator działa offline; nie wykonuje zapytań sieciowych, nie otwiera SQLite i nie wysyła webhooków.
- Nie zmieniono produkcyjnego rankingu, progów, Discorda, crona, baz, plików stanu ani konfiguracji VPS.
- JSON i CSV z wynikami nie są commitowane do repozytorium. Dokumentacja zawiera zagregowane wyniki oraz SHA-256 dostarczonych artefaktów.

## 10. Powiązane dokumenty

- Plan eksperymentu: [MARKET_FLIPPER_THRESHOLD_EXPERIMENT.md](MARKET_FLIPPER_THRESHOLD_EXPERIMENT.md)
- Instrukcja Flippera: [MARKET_FLIPPER_QUICKSTART.md](MARKET_FLIPPER_QUICKSTART.md)
- Założenia i ograniczenia modułu: [MARKET_FLIPPER_DESIGN.md](MARKET_FLIPPER_DESIGN.md)
