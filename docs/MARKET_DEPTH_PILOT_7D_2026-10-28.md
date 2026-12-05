> **Status:** HISTORYCZNY  
> **Ostatnia merytoryczna zmiana:** 2026-11-13  
> Materiał historyczny lub pomocniczy; nie jest źródłem bieżącego statusu projektu. Bieżący stan: [STATUS_PROJEKTU.md](../STATUS_PROJEKTU.md).

# Siedmiodniowy pilot głębokości rynku

**Status:** zakończony; wynik negatywny względem przyjętego celu kwalifikacji okazji. Analiza właściciela wykazała, że żaden przedmiot nie przeszedł przyjętego progu rentowności/kwalifikacji. Pilot nie dostarczył kandydata uzasadniającego rozwój osobnego rankingu Market Scannera.

## Wynik końcowy — 2026-11-09

- Szczegółowy audyt danych i prerejestrowanej walidacji: [raport końcowy](MARKET_DEPTH_PILOT_7D_RESULTS_2026-11-05.md) oraz [metodologia i pochodzenie](MARKET_DEPTH_PILOT_7D_METHODOLOGY_2026-11-05.md).
- Właściciel przeanalizował wyniki siedmiodniowego pilotażu
- Wniosek dotyczy tego konkretnego okna, zbioru obserwacji i zastosowanych kryteriów. Nie dowodzi, że każda strategia handlu na rynku Idle Clans jest z definicji nieopłacalna; oznacza, że pilot nie wykazał wystarczająco dobrych kandydatów według przyjętej metody.
- Nie przedłużać pilotażu ani nie rozpoczynać kolejnego analogicznego zbierania danych automatycznie. Nie obniżać progu tylko po to, by wymusić pojawienie się rekomendacji.
- Dalsze prace nad głębokością/ekonomiką rynku są wstrzymane jako osobny kierunek. Można do nich wrócić wyłącznie po sformułowaniu nowej, testowalnej hipotezy, która bezpośrednio poprawi Market Flippera.
- Wynik nie zmienia produkcyjnego rankingu, progu 8%, alertów, crona ani konfiguracji VPS. Surowe artefakty i raporty pozostają poza repozytorium.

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

**Uwaga metodologiczna:** historyczne sekcje tego dokumentu opisują wcześniej ustaloną metodę zbierania i walidacji. Nie są już aktywną checklistą do ponownego uruchomienia pilotażu. Końcowy wniosek z 2026-11-09 znajduje się w sekcji „Wynik końcowy” powyżej.
