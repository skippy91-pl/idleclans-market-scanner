> **Status:** AKTUALNY  
> **Zakres:** Mapa kierunków badań ekonomicznych Market Flippera i Crafting Arbitrage.  
> **Ostatnia merytoryczna zmiana:** 2026-11-23  
> **Uwaga:** dokument jest autorytatywny wyłącznie w opisanym zakresie; bieżący status projektu znajduje się w [STATUS_PROJEKTU.md](../../STATUS_PROJEKTU.md).

# Mapa dalszego rozwoju ekonomicznego — Market Flipper i crafting

Ten dokument opisuje wyłącznie kierunki badań i rozwoju. Aktualny status, wynik pilotażu oraz baseline CI znajdują się w [STATUS_PROJEKTU.md](../../STATUS_PROJEKTU.md), a obowiązujący plan w [PLAN_REALIZACJI.md](../../PLAN_REALIZACJI.md).

## 1. Market Flipper — główny kierunek

Priorytetem jest poprawa jakości oceny pasywnego spreadu, płynności, ryzyka zamrożenia kapitału i rotacji slotów. Moduł pozostaje narzędziem analitycznym i dziennikiem ręcznych ofert.

Kolejność niezależnych prac:

1. Ujednolicić offline raportowanie per unikalny `item_id`: mediana, percentyle, IQR/rozrzut i stabilność obserwacji.
2. Rozdzielić potencjał ceny od ilości dostępnej na kolejnych poziomach księgi oraz od rzeczywistych zdarzeń fill/partial fill.
3. Rozszerzyć statystyki sweepu o jawne przypadki niekompletne i powody odrzucenia.
4. Przeanalizować dane z dziennika ofert: czas zajęcia slotu, rotację kapitału i wynik netto po podatku.
5. Porównywać warianty na identycznych, zamrożonych wejściach. Nie interpretować godzinnych snapshotów jako potwierdzenia realizacji w kolejce.

Dokumenty techniczne: [projekt i ograniczenia](../../MARKET_FLIPPER_DESIGN.md), [instrukcja](../../specs/market-flipper-quickstart.md), [eksperyment progów](../../MARKET_FLIPPER_THRESHOLD_EXPERIMENT.md) i [raport wyników eksperymentu](../../MARKET_FLIPPER_THRESHOLD_EXPERIMENT_RESULTS_2026-11-12.md).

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

- [Dokument i prerejestracja](../../MARKET_DEPTH_PILOT_7D_2026-10-28.md)
- [Metodologia i pochodzenie danych](../../MARKET_DEPTH_PILOT_7D_METHODOLOGY_2026-11-05.md)
- [Raport końcowy](../../MARKET_DEPTH_PILOT_7D_RESULTS_2026-11-05.md)

Wynik i wiążąca decyzja NO-GO są podsumowane wyłącznie w [statusie projektu](../../STATUS_PROJEKTU.md).

## 6. Faza 2 — Kalibrator Skarbca (Feedback Loop)

### 6.1. Cel i status fazy

Kalibrator Skarbca ma korygować surową prognozę zysku na podstawie historycznej relacji między prognozą a wynikiem zrealizowanym. Jest to lekki, deterministyczny i celowo ostrożny **odporny estymator kurczony (robust shrinkage estimator)**, a nie model ML.

Ta sekcja opisuje specyfikację docelową. Nie oznacza rozpoczęcia implementacji, aktywacji kalibracji ani zgody na zmianę produkcyjnego rankingu.

### 6.2. Warunki wejścia do implementacji

Kod Fazy 2 może powstać dopiero po jednoczesnym spełnieniu wszystkich warunków:

1. PR #98 i PR #99 są scalone, a model księgowy obsługuje rzeczywisty koszt własny sprzedanych towarów (`cogs_gp`) oraz sprzedaż częściową (`partial-sell`).
2. Na VPS, po tych zmianach, zostanie wykonany i udokumentowany pomiar pamięci procesu HELM potwierdzający **RSS < 60 MB**.
3. Skarbiec zgromadzi minimum **20–30 zamkniętych cykli** rozliczonych według nowego modelu księgowego. Do próby wchodzą wyłącznie cykle `CLOSED_FULL` i `CLOSED_PARTIAL` zarejestrowane po migracji na `cogs_gp`.

Dane sprzed migracji nie mogą być mieszane z nową próbą ani używane do kalibracji. Jeżeli choć jeden warunek nie jest spełniony, kalibrator pozostaje nieaktywny, a prognoza nie jest korygowana na podstawie niepełnej próby.

### 6.3. Charakter modelu i źródło danych

- Źródłem obserwacji jest tabela SQLite `helm_cycles`.
- Obliczenia są wykonywane w czystym Pythonie z użyciem `Decimal`; bez bibliotek ML i bez ciężkich zależności.
- Model ma być deterministyczny: implementacja musi jawnie ustalić precyzję kontekstu `Decimal`, reguły zaokrąglania i kolejność operacji.
- Odczyt danych do kalibracji nie może modyfikować ledgeru ani produkcyjnej bazy. Kalibrator jest warstwą analityczną.
- Wszystkie obserwacje muszą należeć do nowego modelu księgowego i kwalifikujących się statusów zamknięcia. Cykl aktywny, niekompletny lub sprzed migracji nie jest obserwacją kalibracyjną.

### 6.4. Próg aktywacji — Anti-Overfitting Guard

Kalibracja jest rozpatrywana osobno dla każdej pary `(scanner, item_id)`, w kroczącym oknie:

\[
T = 30\ \text{dni}
\]

Do kohorty wchodzą wyłącznie cykle `CLOSED_FULL` i `CLOSED_PARTIAL` z nowego modelu `cogs_gp`. Dla co najmniej trzech kwalifikujących się zamkniętych cykli (\(n \ge 3\)) można uruchomić estymację. Dla \(n < 3\) współczynnik pozostaje neutralny:

\[
C = 1.00
\]

Współczynnik zaufania wyznacza się niezależnie dla każdej pary `(scanner, item_id)`; historia innego skanera ani innego przedmiotu nie może zwiększać jej próby.

**Rozróżnienie próby:** do ratio można włączyć tylko rekordy z dodatnią prognozą \(P_i > 0\). Nie wolno wyliczać ilorazu dla niedodatniego mianownika ani zastępować go zerem. Przed implementacją należy jawnie rozstrzygnąć przypadek, w którym kohorta ma co najmniej trzy zamknięte cykle, ale mniej niż trzy obserwacje z \(P_i > 0\). Specyfikacja nie definiuje osobnego fallbacku dla takiej sytuacji; do czasu rozstrzygnięcia nie wolno tworzyć sztucznych ratio ani przedstawiać takiej próby jako kompletnej.

### 6.5. Realization Ratio i odporność na outliery

Dla każdego kwalifikującego się cyklu \(i\), dla którego prognozowany zysk netto jest dodatni:

\[
P_i = \text{predicted\_profit\_gp}_i > 0
\]

oblicza się stosunek realizacji do prognozy:

\[
r_i =
\frac{\text{realized\_profit\_gp}_i}
     {\text{predicted\_profit\_gp}_i}
\]

Przed agregacją każdą obserwację poddaje się winsoryzacji do przedziału \([-1.00,\ 2.00]\):

\[
r_i^{(w)} = \min\left(2.00,\ \max(-1.00,\ r_i)\right)
\]

Dzięki temu pojedyncza skrajna strata przy małym \(P_i\) nie może nieograniczenie przesunąć estymatora.

Estymatorem centralnym jest mediana ważona:

- Dla \(n \in \{3,4\}\): mediana ważona ekonomicznie, z wagą \(w_i = \sqrt{P_i}\).
- Dla \(n \ge 5\): mediana ważona jednocześnie ekonomicznie i świeżością. Przybliżony half-life wynosi 14 dni:

\[
w_i = \sqrt{P_i}\cdot 2^{-\Delta t_i/14}
\]

gdzie \(\Delta t_i\) oznacza wiek cyklu w dniach, liczony od jego zamknięcia. W obu wariantach mediana jest liczona na winsoryzowanych obserwacjach \(r_i^{(w)}\).

Dla deterministycznego wyniku implementacja powinna sortować obserwacje rosnąco po \(r_i^{(w)}\) i wybierać pierwszą wartość, dla której skumulowana waga osiąga co najmniej 50% sumy wag. Sposób rozstrzygania pozostałych remisów musi być stabilny i niezależny od kolejności zwracania wierszy przez SQLite.

Oznaczenie \(n\) w regułach wyboru estymatora i shrinkage musi odpowiadać uzgodnionej liczbie obserwacji. Implementacja ma zachować rozróżnienie liczby zamkniętych cykli w kohorcie i liczby poprawnych ratio, zgodnie z uwagą w sekcji 6.4.

### 6.6. Shrinkage, a dopiero potem clamp

Estymator centralny \(\tilde r\) jest najpierw kurczony w kierunku neutralnego współczynnika \(1.00\). Parametr ostrożności należy dobrać w zakresie:

\[
k \in [5,\ 6]
\]

Wartość początkowa rekomendowana do implementacji: \(k = 5\).

\[
C_{\text{shrunk}}
=
1.00 + \frac{n}{n+k}\cdot(\tilde r - 1.00)
\]

Dopiero po shrinkage wynik jest przycinany do bezpiecznego przedziału:

\[
C = \min\left(1.05,\ \max(0.50,\ C_{\text{shrunk}})\right)
\]

Kolejność jest obowiązkowa: **najpierw shrinkage, potem clamp**. Nie wolno przycinać surowej mediany przed jej skurczeniem.

Skorygowana prognoza zysku netto wynosi:

\[
\hat P_{\text{adj}} = P_{\text{raw}}\cdot C
\]

gdzie \(P_{\text{raw}}\) jest surową prognozą zysku netto przed kalibracją.

### 6.7. Bezpiecznik trwale stratnych pozycji — NO_TRADE / RISK

Clamp współczynnika do minimum \(0.50\) nie może maskować przedmiotu, który historycznie przynosi straty. Dla pary `(scanner, item_id)`, przy \(n \ge 3\), należy oznaczyć pozycję jako **`NO_TRADE / RISK`**, jeżeli zachodzi co najmniej jeden warunek:

1. Estymator centralny spełnia \(\tilde r \le 0\).
2. Udział cykli ze stratą, dla których \(\text{realized\_profit\_gp}_i < 0\), przekracza 40%:

\[
\text{loss\_share}
=
\frac{\#\{i:\text{realized\_profit\_gp}_i < 0\}}
     {n}
> 0.40
\]

Flaga ryzyka ma pierwszeństwo przed clampem i korektą prognozy. Pozycja `NO_TRADE / RISK` jest wykluczona z domyślnego rankingu okazji; nie może wrócić do rankingu tylko dlatego, że współczynnik został ograniczony do \(0.50\).

### 6.8. Tempo obrotu kapitału — GP / slot-h

Ranking efektywności powinien uwzględniać medianę historycznego czasu trwania cyklu (`slot_hours`) dla danej pary `(scanner, item_id)`. Celem jest premiowanie szybkiej rotacji kapitału zamiast zamrażania GP w długich cyklach.

Wskaźnik efektywności:

\[
\text{GP / slot-h}
=
\frac{\hat P_{\text{adj}}}
     {\operatorname{median}(\text{slot\_hours})}
\]

Do mianownika wolno włączać wyłącznie prawidłowe, dodatnie pomiary czasu cyklu. Brak pomiaru pozostaje brakiem danych (`n/d`), a nie zerem. Ranking powinien uwzględniać jednocześnie skorygowany zysk netto, flagę ryzyka i tempo obrotu.

### 6.9. Granice wdrożenia i zakres decyzji

- Faza 2 nie jest zgodą na automatyczne składanie, edytowanie ani anulowanie ofert. Handel pozostaje ręczny.
- Sama specyfikacja nie upoważnia do zmiany produkcyjnego rankingu `market_scanner.py`, progu marży 8% ani innych parametrów skanera działającego w trybie utrzymaniowym.
- Implementacja wymaga osobnej zmiany kodu, testów przypadków brzegowych i pełnego CI. Należy pokryć co najmniej: próg \(n=3\), przejście \(n=4 \rightarrow 5\), winsoryzację obu krańców, świeżość, shrinkage przed clampem, obie reguły `NO_TRADE / RISK`, brak dodatniego \(P_i\), brak `slot_hours` i izolację par skaner/przedmiot.
- Przed uruchomieniem w środowisku produkcyjnym wymagane są niezależna weryfikacja matematyczna Nagathy, akceptacja Joego oraz osobny rozkaz dla każdej operacji wymagającej dostępu do VPS.

