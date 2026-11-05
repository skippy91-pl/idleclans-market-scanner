# Siedmiodniowy pilot głębokości rynku

**Status:** zakończony; audyt zbioru i prerejestrowana walidacja czasowa wykonane 2026-11-05. Wyniki: [raport końcowy](MARKET_DEPTH_PILOT_7D_RESULTS_2026-11-05.md), metodologia: [pochodzenie i metodologia](MARKET_DEPTH_PILOT_7D_METHODOLOGY_2026-11-05.md).

## Harmonogram

- Okno UTC: **2026-10-28 23:17:00Z – 2026-11-04 23:17:00Z** (168 godzin).
- Harmonogram: co godzinę, w 17. minucie.
- Dopuszczalne opóźnienie ostatniego uruchomienia: do 20 minut.
- Oczekiwanie: około 168–169 slotów harmonogramu; rzeczywista liczba użytecznych migawek zależy od opóźnień Actions, błędów API i jakości odpowiedzi.
- Job timeout: 10 minut; artefakty przechowywane 14 dni.

Okno jest stałe, aby podział czasowy był określony przed analizą. Jeśli pierwsze uruchomienie zostanie pominięte, nie przesuwamy ręcznie granic po obejrzeniu wyników. Odnotujemy lukę, a ocenę oprzemy na rzeczywistych timestampach.

## Zakres i izolacja

Każda migawka pobiera pięć wspólnych endpointów oraz głębokość księgi dla maksymalnie 20 najwyżej sklasyfikowanych kandydatów i dodatkowych ID `946, 367, 446, 54, 226` (bez duplikatów). Pobieranie korzysta wyłącznie z HTTP GET.

Workflow:
- nie składa zleceń i nie wysyła powiadomień;
- nie otwiera ani nie zapisuje produkcyjnej SQLite;
- nie odczytuje ani nie modyfikuje stanu skanera;
- nie zmienia rankingu produkcyjnego ani progu **8%**;
- nie łączy modułów skanera i analizatora;
- nie zapisuje surowych snapshotów ani eksportów DB w Git.

Każdy run publikuje prywatny artefakt z plikami odpowiedzi, snapshotem, manifestem i wewnętrznym ZIP-em diagnostycznym. Podsumowanie Actions pokazuje wyłącznie zagregowane informacje o jakości, bez nazw przedmiotów, ID, cen i surowych body odpowiedzi.

## Z góry ustalony podział kalibracja / embargo / holdout

Podział jest określony względem planowanego początku (T_0 =) **2026-10-28 23:17Z** i nie będzie przesuwany na podstawie wyników:

| Okres | Granice UTC | Rola |
|---|---|---|
| Kalibracja, kohorta wejść | ([T_0, T_0+72h)), do 2026-10-31 23:17Z | Analiza i zamrożenie wariantów; brak dostrajania po obejrzeniu holdoutu |
| Dokończenie obserwacji kalibracji | do (T_0+84h), 2026-11-01 11:17Z | Pełny 12-godzinny horyzont wyjścia dla ostatnich wejść kalibracyjnych |
| Embargo | ([T_0+84h, T_0+96h)), do 2026-11-01 23:17Z | 12 godzin przerwy między końcem obserwacji kalibracji a początkiem holdoutu |
| Holdout, kohorta wejść | ([T_0+96h, T_0+156h)), do 2026-11-04 11:17Z | Ocena zamrożonych wariantów na późniejszym okresie |
| Końcowe obserwacje wyjścia | do (T_0+168h), 2026-11-04 23:17Z | Dokończenie 12-godzinnego horyzontu holdoutu; ostatnie 12 h nie tworzy nowej kohorty wejść |

Analiza ma porównywać bazowy ranking, Capital Velocity i warianty premii za ryzyko na tych samych kwalifikujących się kohortach. Warianty i reguły wykluczania muszą być zamrożone przed odczytem metryk holdout. Powtarzające się obserwacje tych samych przedmiotów są zależne, więc raport powinien podawać liczby unikalnych przedmiotów i rozdzielać wyniki na poziomie transakcji oraz przedmiotu.

Jeśli dostępne timestampy nie pozwolą zachować powyższego rozdziału albo dane będą zbyt rzadkie, holdout oznaczymy jako niewystarczający. Nie będziemy zastępować go wynikiem z tej samej próbki ani nazywać retrospektywnej symulacji dowodem realnej wykonalności transakcji.

## Kontrole jakości po zebraniu

1. Pobrać wszystkie artefakty przed upływem 14-dniowej retencji.
2. Sprawdzić CRC ZIP-ów, SHA-256 i długości plików z manifestów.
3. Sprawdzić odstępy między migawkami, rozrzut timestampów pięciu wspólnych endpointów oraz luki czasowe.
4. Liczyć osobno wyniki księgi `ok`, `partial`, `empty`, błędy HTTP i błędy payloadu. Brak księgi lub brak późniejszej obserwacji to stan nieznany, nie automatyczna strata.
5. Wykonać oficjalny replay offline i testy braku wycieku danych z przyszłości przed wyliczeniem holdoutu.
6. Nie zmieniać produkcyjnego rankingu ani progu 8% bez osobnego przeglądu i jawnej zgody właściciela.

## Budżet Actions

Limit joba ustawiono na 10 minut. Przy maksymalnie 169 slotach teoretyczna górna granica dla samego pilota wynosi 1690 minut. Rzeczywiste zużycie powinno być niższe, ale wykorzystanie jest współdzielone z innymi workflowami repozytorium, więc po pierwszej dobie trzeba sprawdzić rzeczywisty czas pracy. Dokumentacja GitHub: [rozliczanie GitHub Actions](https://docs.github.com/en/billing/concepts/product-billing/github-actions).

**Ważne:** publikacja artefaktu nie oznacza automatycznie, że próbka jest kompletna ani że analiza jest gotowa. Najpierw walidacja i replay offline, dopiero potem wnioski.


## Wynik pilotażu — 2026-11-05

- W eksporcie znaleziono 162 uruchomienia harmonogramu; 161 miało artefakt, jeden run (#188) wystartował po 20-minutowym grace period i prawidłowo pominął capture.
- 161/161 artefaktów przeszło kontrolę SHA-256, rozmiaru, CRC ZIP oraz manifestów. Sprawdzono 3 555 wpisów plików.
- Zarejestrowano 161 migawek w 167,19 h; 161/168 godzinowych koszyków pokrytych, 7 pustych. Mediana odstępu 59,4 min, maksimum 109,3 min.
- Pięć wspólnych endpointów: 805/805 HTTP 200. Księgi: 2 715 ok, 35 partial.
- Prerejestrowany podział zachowano: 72 migawki wejść kalibracyjnych, 12 migawek ogona kalibracji, 12 embargo, 54 migawki wejść holdoutu i 11 migawek końcowego ogona obserwacji.
- Wszystkie 54 wejścia holdoutu miały pełne 12-godzinne okno obserwacji.
- Wyniki nie uzasadniają zmiany rankingu produkcyjnego ani progu 8%. Capital Velocity i premia za ryzyko nie wykazały zyskownych pełnych wyjść w holdoucie. Depth-aware pozostaje hipotezą offline, nie zatwierdzoną strategią.

Surowe artefakty i dane per ID pozostają poza repozytorium.
