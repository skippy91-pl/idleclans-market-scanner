> **Status:** HISTORYCZNY  
> **Ostatnia merytoryczna zmiana:** 2026-11-13  
> Materiał historyczny lub pomocniczy; nie jest źródłem bieżącego statusu projektu. Bieżący stan: [STATUS_PROJEKTU.md](../STATUS_PROJEKTU.md).

# Raport końcowy: audyt i walidacja 7-dniowego pilotażu głębokości rynku

**Data analizy:** 5 listopada 2026 r.  
**Zakres:** integralność eksportu, kompletność, jakość API, rekonstrukcja rankingów, kalibracja i prerejestrowany holdout.

## Werdykt wykonawczy

**Zbiór jest technicznie wiarygodny i nadaje się do ograniczonej walidacji czasowej. Wyniki nie uzasadniają jednak zmiany rankingu produkcyjnego ani progu 8%.**

- 161/161 pobranych artefaktów ma zgodny SHA-256, rozmiar, CRC ZIP i manifesty plików.
- 161/161 migawek przechodzi kontrolę spójności czasu (limit 30 s); maksimum wyniosło 10,18 s.
- Pięć wspólnych endpointów zwróciło HTTP 200 w 161/161 zbiorów.
- Holdout obejmuje 54 migawki wejściowe; każda ma pełne 12 godzin obserwacji.
- W najlepszym wariancie depth-aware odnotowano 3 zyskowne wejścia q=1 na 190 wejść z późniejszą księgą. Mediana najlepszego obserwowanego wyniku netto pozostaje ujemna.

**Decyzja: NO-GO dla zmian produkcyjnych.**

## Integralność eksportu i kompletność

| Kontrola | Wynik |
|---|---:|
| Uruchomienia harmonogramu w eksporcie | 162 |
| Uruchomienia z artefaktem | 161 |
| Uruchomienia bez artefaktu | 1 |
| Wpisy plików manifestów sprawdzone SHA-256 i rozmiarem | 3555 |
| Błędy SHA-256/rozmiaru/CRC/manifestów | 0 |
| Łączny rozmiar 161 ZIP-ów artefaktów | 84.57 MiB |

Jedyny run bez artefaktu to **#188**, utworzony 2026-11-04T23:48:35Z. Wystartował po końcu 20-minutowego grace period (2026-11-04T23:37:00Z), więc workflow poprawnie pominął capture. Nie jest to uszkodzona migawka.

## Pokrycie czasowe

| Metryka | Wynik |
|---|---:|
| Migawki | 161 |
| Zakres obserwacji | 167.19 h |
| Pokryte godzinowe koszyki | 161/168 |
| Puste koszyki | 7 |
| Mediana odstępu | 59.4 min |
| Najdłuższy odstęp | 109.3 min |
| Odstępy dłuższe niż 90 min | 8 |

Pierwsza migawka: 2026-10-28T23:42:56.471478Z. Ostatnia: 2026-11-04T22:54:06.573488Z. Puste koszyki: [103, 110, 128, 134, 151, 155, 158]. Najdłuższa luka 109,3 min oznacza, że krótkie ruchy rynku mogły zostać pominięte.

## Jakość API i ksiąg

- 805/805 odpowiedzi pięciu wspólnych endpointów miało HTTP 200.
- Z 2 750 odpowiedzi depth: **2 715 ok i 35 partial**; nie było innych statusów.
- Wystąpiło 220 unikalnych ID z co najmniej jedną przechwyconą księgą.
- Wymuszone ID 946, 367, 446, 54 i 226 wystąpiły w 161/161 migawek.
- Wszystkie 2 750 pozycji z mapy depth w manifeście mają odpowiadające rekordy market_depth w snapshotach, ze zgodnym ID, statusem i timestampem.
- 35 ksiąg częściowych dotyczyło ID 54, 832, 174 i 644. Dla ID 54 brakowało strony ask (15 przypadków); dla 832, 174 i 644 brakowało strony bid (łącznie 20 przypadków).
- Flagi uses_database, places_orders i sends_notifications nie były ustawione w żadnym przechwyceniu.

Księgi partial wyłączono z pełnych symulacji round-trip. Brakującej strony nie imputowano.

## Rekonstrukcja rankingów i kontrola implementacji

Ranking bazowy odtworzono z main przez market_scanner.calculate_opportunity, a wariant depth-aware przez tools/replay_market_ranking.py. Replay wykonano lokalnie na snapshotach, bez zapytań do API, bazy, webhooków i VPS.

### Kontrola zgodności z wcześniejszym 24-godzinnym replayem

Wszystkie osiem agregatów referencyjnych zgadza się dokładnie:

| Agregat | Odtworzone | Referencja |
|---|---:|---:|
| Wiersze wejść | 210 | 210 |
| Wiersze porównania rankingów | 402 | 402 |
| Pary z oboma rankingami | 149 | 149 |
| Awans / spadek / bez zmian | 102 / 28 / 19 | 102 / 28 / 19 |
| Wykluczone z shortlisty eksperymentalnej | 139 | 139 |

To potwierdza zgodność rekonstrukcji z wcześniejszym replayem, ale nie dowodzi przewagi strategii na holdoucie.

### Porównanie rankingów w 7-dniowym zbiorze

- Wiersze z księgą: 2 750.
- Wspólne obserwacje z pozycją w rankingu bazowym i eksperymentalnym: 935.
- W globalnym porównaniu pełnego rankingu bazowego z shortlistą depth-aware: 621 awansów, 219 spadków i 95 bez zmian. 1 063 pozycje kwalifikujące się do starego rankingu odpadły z eksperymentalnego filtra; nowych kwalifikacji poza starym rankingiem nie było.
- Na identycznym zbiorze kandydatów depth-aware: 935 obserwacji, 388 awansów, 374 spadki i 173 bez zmian.
- Mediana korelacji rang Spearmana per migawka: 0.179.
- Mediana wspólnych pozycji w top 5: 4/5 (średnio 3.65/5).

Zmiana kolejności sama w sobie nie dowodzi poprawy wyników transakcyjnych.

## Kalibracja i zamrożenie wariantów

Podział czasowy pozostał zgodny z prerejestracją; granic nie przesuwano po obejrzeniu wyników.

| Faza | Migawki |
|---|---:|
| Wejścia kalibracyjne [T0, T0+72h) | 72 |
| Ogon obserwacji kalibracji do T0+84h | 12 |
| Embargo [T0+84h, T0+96h) | 12 |
| Wejścia holdout [T0+96h, T0+156h) | 54 |
| Końcowy ogon obserwacji holdout | 11 |

Score’y obliczono wyłącznie na kalibracji i zamrożono przed holdoutem:

- **Capital Velocity:** mediana najlepszego zaobserwowanego zysku netto po podatku podzielona przez kapitał wejściowy i czas do obserwacji; ilość 1, horyzont 12 h. Score miało 75 ID.
- **Premia za ryzyko:** mediana najlepszego obserwowanego margin after tax minus maksymalny obserwowany drawdown ceny bid; score miały 64 ID.
- Ryzyko cenowe obejmuje wyłącznie dane do T0+84h. Żadna obserwacja z embargo ani holdoutu nie uczestniczyła w tworzeniu score.

Manifest podziału, zamrożone migawki i score’y zachowano w lokalnym pakiecie audytowym. Surowe dane i szczegółowe CSV nie są częścią dokumentacji w repozytorium.

## Holdout: wyniki na późniejszym okresie

Holdout obejmuje 54 migawki wejściowe. Ostatnia z nich miała obserwację wejściowej księgi 2026-11-04T10:09:24.782794Z. Jej 12-godzinny horyzont kończy się 2026-11-04T22:09:24.782794Z, a zbiór zawiera obserwacje do 2026-11-04T22:54:11.165393Z. **Wszystkie 54 migawki wejściowe holdoutu miały pełne 12 godzin obserwacji** (zapas 44,8 min dla ostatniego wejścia).

Strategie wybierały do pięciu kandydatów na migawkę. Warianty Capital Velocity i premii za ryzyko używały zamrożonych score’ów kalibracyjnych, ale tylko wśród kandydatów przechodzących aktualne filtry depth-aware.

| Strategia | q | Wybrane | Unikalne ID | Pełne wejścia | Z późniejszą księgą | Pełne wyjście | Zyskowne wejście | Hit rate* | Mediana najlepszego PnL | Mediana marży |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| legacy_top5 | 1 | 270 | 64 | 270 | 224 | 224 | 1 | 0.45% | -26 994.67 | -25.10% |
| depth_aware_top5 | 1 | 245 | 74 | 245 | 190 | 190 | 3 | 1.58% | -3 109.05 | -25.28% |
| capital_velocity_top5 | 1 | 170 | 39 | 170 | 134 | 134 | 0 | 0.00% | -4 350.00 | -19.07% |
| risk_premium_top5 | 1 | 155 | 34 | 155 | 122 | 122 | 0 | 0.00% | -4 875.26 | -20.56% |

*Hit rate liczy wybrane wejścia z przynajmniej jedną późniejszą, obserwowaną pełną księgą, na której pełne wyjście było zyskowne po podatku. Kolejne wejścia na ten sam przedmiot są zależne i nie stanowią niezależnych prób.

### Pokrycie selekcji

| Strategia | Migawki z wyborem | Migawki z pełnym top 5 | Łącznie wybrane |
|---|---:|---:|---:|
| legacy_top5 | 54 | 54 | 270 |
| depth_aware_top5 | 54 | 40 | 245 |
| capital_velocity_top5 | 53 | 14 | 170 |
| risk_premium_top5 | 53 | 9 | 155 |

Warianty CV i premii za ryzyko nie miały score dla części ID i działały wewnątrz puli depth-aware, dlatego wybierały mniej pozycji niż bazowy top 5.

### Kontrola na poziomie unikalnych ID

| Strategia | ID z pełnym wyjściem | ID z dodatnią medianą PnL | Mediana median PnL na ID | Mediana median marży na ID |
|---|---:|---:|---:|---:|
| legacy_top5 | 52 | 1 | -18 532.38 | -29.88% |
| depth_aware_top5 | 58 | 2 | -1 202.22 | -14.48% |
| capital_velocity_top5 | 30 | 0 | -1 307.00 | -14.15% |
| risk_premium_top5 | 28 | 0 | -1 394.01 | -14.15% |

### Wielkość pozycji i szok ceny wyjścia

Dla ilości 50 pełne wejście udało się w 76/270 wybranych przypadków starego top 5 oraz w 139/245 przypadków depth-aware. Pełna tabela ilości 1/5/10/50 pozostaje w lokalnym pakiecie audytowym.

Po obniżeniu przyszłych cen bid o 1%, 3% i 5% (bez zmiany ilości) liczba wejść q=1 z przynajmniej jednym zyskownym pełnym wyjściem:

| Strategia | Bez szoku | −1% | −3% | −5% |
|---|---:|---:|---:|---:|
| legacy_top5 | 1 | 1 | 1 | 1 |
| depth_aware_top5 | 3 | 2 | 2 | 2 |
| capital_velocity_top5 | 0 | 0 | 0 | 0 |
| risk_premium_top5 | 0 | 0 | 0 | 0 |

## Interpretacja i rekomendacja

1. **Nie zmieniać produkcyjnego rankingu ani progu 8%.** Wyniki holdoutu są w przeważającej części ujemne, a liczba dodatnich wejść jest zbyt mała, by twierdzić, że wariant depth-aware poprawił strategię.
2. **Nie wdrażać Capital Velocity ani premii za ryzyko.** W badanym holdoucie oba warianty miały zero zyskownych pełnych wyjść we wszystkich badanych wielkościach.
3. **Zachować depth-aware jako hipotezę do dalszych testów offline.** Miał 3 dodatnie przypadki q=1 wobec 1 w bazowym top 5, lecz mediana wyniku nadal była ujemna; po szoku ceny 1% zostały 2 przypadki.
4. **Powtórzyć walidację na kolejnym, niezależnym okresie 7–14 dni.** Utrzymać podział czasowy i 12-godzinny embargo. Poprawić niezawodność harmonogramu, ponieważ wystąpiło 7 pustych godzinowych koszyków i luka do 109 minut.
5. **Przed jakąkolwiek zmianą produkcyjną** przygotować plan wdrożenia, backup i rollback oraz uzyskać osobną zgodę właściciela.

## Ograniczenia i bezpieczeństwo

- To symulacja na zaobserwowanych poziomach księgi, a nie dowód wykonania zlecenia w kolejce.
- Księgi są próbkowane mniej więcej co godzinę; transakcje i zmiany pomiędzy snapshotami są niewidoczne.
- Te same ID wracają w wielu migawkach; powtarzane wejścia są zależne, dlatego hit rate jest opisowy, nie statystycznie niezależny.
- Zakres ksiąg to ograniczony zestaw top kandydatów oraz pięć wymuszonych ID, nie pełny spis rynku.
- Capital Velocity i premia za ryzyko to retrospektywne score’y z kalibracji, a nie modele predykcyjne.
- Nie przeprowadzono zewnętrznej replikacji na innym okresie ani na innej selekcji kandydatów.
- Replay wykonano lokalnie. Nie wysyłano zapytań do API gry, nie łączono się z VPS ani produkcyjną SQLite, nie zmieniano crona, stanu, webhooków, sekretów, alertów, rankingu ani progu 8%.
- Do repozytorium nie dodano surowych snapshotów, eksportów DB, CSV na poziomie pojedynczych ID ani artefaktów runtime.
