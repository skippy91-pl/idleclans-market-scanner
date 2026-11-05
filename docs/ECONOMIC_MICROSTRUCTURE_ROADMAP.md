# Kierunek rozwoju ekonomicznego i mikrostrukturalnego skanera rynku

**Status:** propozycja kierunku rozwoju po audycie ekonomicznym PR #28, nie specyfikacja zatwierdzona do produkcji.  
**Zakres:** wyłącznie raporty i eksperymenty offline do czasu przejścia kryteriów walidacji.  
**Powiązane elementy:** `market_scanner.py`, `tools/replay_market_ranking.py`, `tools/capture_market_depth_snapshot.py`, `tools/analyze_market_depth_pilot.py`, [checkpoint pilotażu](MARKET_DEPTH_PILOT_STATUS_2026-10-27.md).

## Aktualizacja po pilotażu 7-dniowym — 2026-11-05

Etapy A–C zostały wykonane w ograniczonym, prerejestrowanym zakresie. Wyniki szczegółowe: [raport pilotażu](MARKET_DEPTH_PILOT_7D_RESULTS_2026-11-05.md), [metodologia](MARKET_DEPTH_PILOT_7D_METHODOLOGY_2026-11-05.md) i [dokument pilotażu](MARKET_DEPTH_PILOT_7D_2026-10-28.md).

- **Etap A — zbiór i jakość:** zakończony. 161/161 artefaktów zweryfikowano; 161 migawek pokryło 167,19 h. Pozostało 7 pustych godzinowych koszyków i maksymalna luka 109,3 min.
- **Etap B — raport offline:** zakończony dla tego zbioru. Odtworzono ranking bazowy i depth-aware, wykonano metryki ekonomiczne dla ilości 1/5/10/50, analizę ryzyka i szoki cen wyjścia 1/3/5%. Kontrola zgodności z wcześniejszym 24-godzinnym replayem przeszła dla wszystkich ośmiu agregatów.
- **Etap C — kalibracja/holdout:** zakończony dla jednego okresu. Zastosowano niezmienne granice T0, 12-godzinne embargo i 54 migawki wejściowe holdoutu z kompletnym horyzontem obserwacji.
- **Etap D — produkcja:** niezatwierdzony. Wyniki holdoutu nie uzasadniają zmiany rankingu ani progu 8%. Capital Velocity i premia za ryzyko miały zero zyskownych pełnych wyjść w holdoucie. Depth-aware miał 3 dodatnie wejścia q=1 wobec 1 w bazowym top 5, ale mediana najlepszego wyniku netto była ujemna.

### Bieżąca decyzja

**NO-GO dla zmian produkcyjnych.** Zachować ranking i próg 8%. Depth-aware może być kontynuowany wyłącznie offline. Capital Velocity i premia za ryzyko nie powinny być wdrażane na podstawie obecnych wyników.

### Następny krok badawczy

Zebrać nowy, niezależny okres 7–14 dni z lepszą ciągłością harmonogramu, zachować podział czasowy i co najmniej 12 godzin embargo, a następnie powtórzyć ocenę zamrożonych wariantów. Nie stroić score’ów na holdoucie i nie traktować godzinnych snapshotów jako dowodu realizacji zlecenia w kolejce.

## Główny wniosek

Obecny skaner ocenia okazje na podstawie ceny, zysku nominalnego po podatku, marży, wolumenu i filtrów jakości. Replay wzbogaca analizę o widoczną głębokość arkusza, symulację wypełnienia i walidację czasową. To jeszcze nie jest model oczekiwanej wartości ekonomicznej: nie zna rzeczywistego czasu realizacji oferty, nie mierzy pozycji w kolejce, nie modeluje w sposób empiryczny wpływu naszej oferty na zachowanie innych graczy i nie może identyfikować wash tradingu wyłącznie z zagregowanych średnich.

**Zasada projektowa:** najpierw gromadzić i oceniać dane, następnie tworzyć alternatywne rankingi w trybie offline, a zmiany zachowania produkcyjnego rozważać dopiero po walidacji poza próbą kalibracyjną. Próg produkcyjny 8%, istniejący ranking, alerty, baza i wdrożenie pozostają bez zmian w ramach tego planu.

## 1. Co już jest zaadresowane

- Podatek jest uwzględniany przy obliczaniu zysku.
- Produkcyjny skaner ma minimalny próg marży 8%, filtr minimalnej ceny i wolumenu oraz filtr skoku średniej 24h względem 7d.
- Replay symuluje zakup po poziomach ask i sprzedaż po poziomach bid dla ilości 1, 5 i 10, weryfikuje pełne/niepełne wypełnienie oraz nie przypisuje pełnego PnL przy niewystarczającej głębokości.
- Walidacja capture obejmuje identyfikatory przedmiotów, zgodność top-of-book z tablicą poziomów i spójność czasową; opcjonalna bramka wieku wykorzystuje najstarszą wymaganą obserwację i wykrywa przyszłe timestampy.
- Pilotaż analizuje późniejsze próbki księgi kupna i szuka pełnego, hipotetycznego wyjścia z dodatnim wynikiem po podatku w ciągu 12 godzin.

Te mechanizmy poprawiają higienę danych i symulację wyceny. Same w sobie nie gwarantują wypełnienia zlecenia, nie szacują pozycji w kolejce i nie dowodzą, że przyszła cena referencyjna jest realizowalna.

## 2. Metryki ekonomiczne do dodania w raporcie eksperymentalnym

### 2.1 Capital Velocity i koszt alternatywny

Raportować co najmniej:
- zysk nominalny po podatku na pełny hipotetyczny cykl;
- kapitał wymagany do pełnego wejścia oraz maksymalny kapitał zaangażowany;
- czas od hipotetycznego wejścia do pierwszego zaobserwowanego pełnego, rentownego wyjścia;
- prostą efektywność kapitału w czasie: `zysk netto / (kapitał zaangażowany × czas utrzymania)`;
- prawdopodobieństwo i wskaźnik obserwowanych pełnych wyjść w 1h, 6h i 12h, z jawnie podanym mianownikiem, liczbą kompletnych obserwacji i cenzurowanymi oknami;
- porównanie bazowego rankingu z rankingiem opartym o efektywność kapitału.

Wskaźnik Capital Velocity jest porównawczą metryką, a nie samodzielną prognozą. Nie annualizować wyniku bez walidowanego modelu rotacji i ryzyka. Nie zakładać, że kapitał może być obracany bez przerw ani że każde osiągnięcie ceny daje fill.

### 2.2 Market impact i wielkość zlecenia

- Porównać pełny koszt wejścia i wartość wyjścia dla ilości 1, 5, 10 i 50, ale tylko wtedy, gdy capture zawiera wystarczającą głębokość do policzenia całej ilości.
- Jeśli widoczna głębokość nie obejmuje pełnej ilości, oznaczyć wynik jako niekompletny i nie ekstrapolować poziomów.
- Raportować średnią cenę wykonania, ilość wypełnioną/niewypełnioną, liczbę zużytych poziomów, udział wielkości pozycji w obserwowanym wolumenie oraz zmianę PnL względem wielkości 1.
- Dodać scenariusze cenowe: spadek wyjścia o 1%, 3% i 5%, a także undercutting o jeden tick, tylko jeśli minimalny krok cenowy jest potwierdzony.
- Nie nazywać tego modelem pełnej elastyczności popytu. Bez danych o zdarzeniach rynkowych to analiza scenariuszowa, a nie identyfikacja przyczynowej reakcji innych graczy.

### 2.3 Zmienność i ryzyko trzymania zapasu

Dla każdej pozycji, jeśli dostępny szereg czasowy ma wystarczającą jakość, obliczać:
- zmienność zmian ceny w określonym horyzoncie;
- maksymalne obsunięcie ceny oraz najgorszą zmianę w 24h i 7d;
- zmienność spreadu i głębokości;
- wskaźniki płynności i ryzyko braku pełnego wyjścia w 12h.

Następnie porównać alternatywne, eksperymentalne progi: stałe 8% oraz próg z premią za zmienność i ryzyko płynności. Nie dobierać wag na tej samej próbce, na której ogłaszany jest sukces. Jeżeli dane są zbyt rzadkie lub nierówne czasowo, zwrócić status niewystarczającej jakości danych zamiast wiarygodnie wyglądającej liczby.

### 2.4 Jakość ceny i odporność na manipulacje

- Kontynuować stosowanie niższej z dostępnych średnich jako konserwatywnej referencji w eksperymentalnym replayu oraz istniejącego filtra anty-pump w produkcji.
- Jeśli źródło danych pozwala, dodać medianę, percentyle/IQR, odchylenie średniej od mediany i testy anomalii cenowych.
- Zestawiać zmianę ceny ze zmianą wolumenu i głębokości; oznaczać nagłe rozbieżności.
- Jeśli API zapewnia tylko zagregowane średnie/wolumen, jawnie opisać tę granicę. Nie twierdzić, że wykrywamy wash trading, transakcje między powiązanymi kontami lub spoofing bez danych transakcyjnych i informacji pozwalających takie zachowanie zidentyfikować.
- Wyniki powinny rozróżniać: anomalię wykrytą, sygnał podejrzany oraz brak danych wystarczających do oceny.

### 2.5 Prawdopodobieństwo realizacji jako maker

- Na początek raportować zmiany spreadu, ceny, głębokości i wolumenu między migawkami oraz obserwowany czas do pierwszego późniejszego poziomu wyjścia.
- Rozdzielić zdarzenia „cena osiągnęła poziom” i „pełne wyjście było widoczne w migawce” od „nasze zlecenie rzeczywiście zostało wypełnione”.
- Model prawdopodobieństwa fillu i czasu oczekiwania wdrażać dopiero, gdy będą dostępne dane o realizacjach, kolejności/zajętości kolejki lub wystarczające obserwacje pozwalające walidować zastępczy model.
- Przy samych migawkach godzinowych wyniki opisywać jako częstość zaobserwowanych warunków, nie jako prawdopodobieństwo rzeczywistej realizacji w kolejce.

## 3. Kolejność implementacji

### Etap A — zakończyć i ocenić 24-godzinny pilot
- [ ] Zweryfikować kompletność zaplanowanych przebiegów, artefaktów, manifestów, SHA-256, błędów HTTP/payload i zakresów timestampów.
- [ ] Podać liczbę kompletnych snapshotów i poprawnych ksiąg oraz jawnie oznaczyć braki.
- [ ] Wygenerować istniejące raporty pilotażu dla ilości 1, 5 i 10; nie przechowywać surowych artefaktów w Git.
- [ ] Ustalić, czy jakość próbek uzasadnia rozszerzenie zbierania do 7–14 dni.

### Etap B — osobny PR: raport ekonomiczny offline
- [ ] Dodać Capital Velocity, kapitał wejścia, czas obserwowanego wyjścia i podsumowanie sukcesu po 1h/6h/12h, z obsługą brakujących/cenzurowanych obserwacji.
- [ ] Dodać scenariusze market impact dla ilości 1/5/10/50 tylko przy wystarczającej głębokości i scenariusze zmiany ceny wyjścia.
- [ ] Dodać metryki zmienności, obsunięcia i jakości ceny tam, gdzie dane wejściowe uzasadniają obliczenia.
- [ ] Raportować obok siebie ranking bazowy, Capital Velocity i wariant z premią za ryzyko; nie zmieniać rankingu produkcyjnego.
- [ ] Pokryć testami przypadki braku poziomów, niepełnego fillu, zbyt małej liczby punktów, nierównych timestampów, braków przyszłych obserwacji i niepoprawnych wartości.

### Etap C — kalibracja i walidacja
- [ ] Oddzielić okres kalibracji od późniejszego okresu walidacyjnego.
- [ ] Porównywać rankingi na tych samych snapshotach oraz mierzyć liczbę kompletnych hipotetycznych wejść i wyjść, czas realizacji, wynik po podatku i ograniczenia pokrycia.
- [ ] Unikać traktowania powtarzających się kohort jednego przedmiotu jako niezależnych transakcji.
- [ ] Opisać zakres niepewności i wyniki negatywne; nie wybierać modelu wyłącznie po najlepszym wyniku punktowym.

### Etap D — decyzja o ewentualnej zmianie produkcyjnej
- [ ] Dopiero po wystarczającej walidacji zdecydować, czy ranking powinien uwzględniać Capital Velocity i dynamiczny próg ryzyka.
- [ ] Zachować czytelne powody odrzucenia i możliwość porównania z rankingiem bazowym.
- [ ] Wymagać osobnej jawnej zgody właściciela, kopii zapasowej i instrukcji rollbacku przed zmianą VPS.
- [ ] Nie włączać automatycznego handlu ani automatycznego wdrożenia.

## 4. Kryteria dojrzałości

Nie uznawać nowego modelu za gotowy, dopóki:
1. dane wystarczają do policzenia metryk i błędy/niekompletne obserwacje są jawne;
2. ranking eksperymentalny został porównany z bazowym na identycznych wejściach;
3. wyniki zachowują sens w odrębnym okresie walidacyjnym;
4. raport rozróżnia potencjalny zysk, zaobserwowane warunki wyjścia i rzeczywistą realizację;
5. wpływ na produkcję jest odrębnie zatwierdzony.

## 5. Poza zakresem tej propozycji

- Modyfikacja produkcyjnego rankingu lub progu 8%.
- Wdrożenie na VPS, zmiany crona, produkcyjnej SQLite, stanu lub kanałów powiadomień.
- Automatyczne składanie ofert albo handel.
- Deklarowanie wykrywania wash tradingu/spoofingu bez odpowiednich danych.
- Prognozowanie fillu z pewnością, której migawki godzinowe nie zapewniają.
