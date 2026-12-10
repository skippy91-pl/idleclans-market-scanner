# Plan realizacji — mapa dalszego rozwoju

> **FEATURE FREEZE — aktywny od 2026-11-24.** Wszystkie propozycje rozwoju funkcjonalnego poniżej są odroczone. W czasie zamrożenia realizujemy wyłącznie `fix/*`, `test/*` i `docs/*` do pełnej stabilizacji, integracji i potwierdzenia usług produkcyjnych. Bieżący stan i warunki freeze: [STATUS_PROJEKTU.md](STATUS_PROJEKTU.md).

Ten dokument opisuje wyłącznie przyszłe zadania. Bieżący stan, wdrożenie, decyzje produkcyjne i metryki znajdują się w [STATUS_PROJEKTU.md](STATUS_PROJEKTU.md). Obowiązujący kontrakt agenta znajduje się w [AGENTS.md](AGENTS.md), a specyfikacje skryptów w [docs/specs/script-specifications.md](docs/specs/script-specifications.md).

## 1. HELM — aktywacja i odbiór operacyjny

Kod dashboardu, zakładka Skarbiec Skippy'ego i endpoint analityczny są częścią repozytorium. Numery runów #647 i #913 są wyłącznie historycznymi punktami odniesienia; aktualny, ostatni potwierdzony stan CI i wdrożenia znajduje się wyłącznie w [STATUS_PROJEKTU.md](STATUS_PROJEKTU.md). Obecność kodu lub jednostki systemd w repozytorium nie potwierdza instalacji, uruchomienia ani dostępności usługi.

- Zweryfikować docelowy plik środowiskowy i wszystkie wymagane zmienne HELM bez ujawniania wartości sekretów.
- Potwierdzić prawa zapisu do katalogów baz i read-only dostęp do historii/cache zgodnie z dokumentacją.
- Sprawdzić adres bind i ACL Tailscale; nie otwierać portu w UFW ani Oracle Security List.
- Dopiero po kontroli operatora zainstalować jednostkę i uruchomić usługę osobną, jawną operacją.
- Zweryfikować dostęp z urządzenia operatora oraz zmierzyć RSS procesu. Budżet <60 MB jest celem, a nie potwierdzonym pomiarem.

Nie uruchamiać SSH, instalacji jednostki ani zmian na VPS w ramach samej pracy dokumentacyjnej.

## 2. Market Flipper — walidacja rzeczywistych realizacji

Najważniejszym zadaniem analitycznym jest wykorzystanie lokalnego dziennika `journal.py` do porównania potencjału Top 1 i `priority_passive` z ręcznie zarejestrowanymi wynikami.

- Uzupełniać kompletne cykle BUY → SELL: ilości fill/partial fill, zmiany limitu, anulowania, zakończenia i rzeczywiste zmiany salda złota.
- Obliczać zysk netto, czas zajęcia slotu i rotację kapitału wyłącznie dla zamkniętych, zbilansowanych cykli.
- Oddzielać obserwacje niekompletne i cenzurowane od zamkniętych realizacji. Nie imputować brakujących wartości.
- Porównywać wycenę Top 1 i `priority_passive` na tych samych migawkach, bez wnioskowania o FIFO, ETA lub fill probability z pojedynczej księgi.

Prace pozostają analityczne; składanie ofert jest ręczne.

## 3. Crafting Arbitrage — propozycje odroczone

### Aktualny checkpoint stabilizacyjny (2026-12-10)

- PR #224: diagnostyka wieku ksiąg i liczników selekcji.
- PR #228: telemetria per-book (wiek w chwili selekcji, czasy pobierania, agregaty min/median/p95/max), przyczyny cache miss i deterministyczna symulacja 162 sekwencyjnych ksiąg.
- PR #230: priorytetyzacja pobierania ksiąg według malejącej marży receptur; kolejność ksiąg deduplikowana według pierwszego wystąpienia.
- PR #231: wspólna stała limitu świeżości 180 s i TTL cache składników równy temu limitowi; test graniczny potwierdza hit po 179 s i miss po 181 s.
- Post-merge CI #1286 zakończyło się SUCCESS dla `main` SHA `e881fb3cd2c26b809488c294dcf6ef102446a4fe`.

Etapy 1–4 Issue #223 zostały zaimplementowane przez PR #224/#228/#230/#231. Issue pozostaje OPEN do potwierdzenia zachowania na rzeczywistym przebiegu, oceny telemetrii freshness rejection i odbioru operatora. Nie zwiększać limitu świeżości 180 s ani nie zmieniać kryteriów ekonomicznych bez dowodów i osobnej decyzji. Brak dowodów produkcyjnych: run #1286 pominął deploy, SSH i audyty produkcyjne.


V3, V3.1, katalog 168 receptur, porównanie ścieżek `expanded`/`direct` i CLI znajdują się w repozytorium. Stan ich wdrożenia należy ustalać wyłącznie na podstawie [STATUS_PROJEKTU.md](STATUS_PROJEKTU.md), nie z samej obecności kodu na `main`. Dalsze propozycje pozostają odroczone przez FEATURE FREEZE; handel nie jest automatyzowany.

### A. Bogatszy raport Discord

- Rozważyć przejście z pojedynczego tekstowego pola `content` na ustrukturyzowane embedy.
- Rozdzielić dane partii, wariant wykonania, ścieżkę produkcji, zysk netto, ROI, GP/h, Max batch, bottleneck i odporność V3.1.
- Walidować limity Discord przed wysyłką i kontrolowanie dzielić długie wyniki.
- Zachować `--dry-run` i testy bez prawdziwych webhooków.

### B. Wiele wielkości partii

- Rozważyć parametr listy wielkości partii, zachowując kompatybilność z aktualnym `--crafts`.
- Każdą wielkość partii wyceniać niezależnie przez sweep rzeczywistych poziomów ASK/BID.
- Raportować wykonalność, Max batch i bottleneck osobno dla każdej partii.
- Nie ekstrapolować ceny z Top 1 na większe ilości i nie przedstawiać nieosiągalnej partii jako wykonalnej.

### C. Walidacja katalogu i danych wejściowych

- Rejestrować pochodzenie i datę przeglądu danych receptur.
- Wychwytywać brakujące lub niehandlowalne pozycje katalogu oraz konflikty ID.
- Zachować jawne rozróżnienie braku księgi, niepełnej płynności, zerowej ceny i rzeczywistego zera.
- Utrzymywać testy DAG, wspólnych półproduktów, powtarzających się wejść, zaokrągleń partii i wymuszonych trybów `path_mode`.

## 4. Uptime Kuma — obserwacja łączności

Audyt z run #455 (2026-11-16) i audyt read-only powiązany z run #647 są historycznymi punktami odniesienia. Nie opisują bieżącej dostępności Uptime Kuma ani nie stanowią dowodu obecnej awarii. Aktualny status operacyjny i ostatnie potwierdzone wyniki znajdują się w [STATUS_PROJEKTU.md](STATUS_PROJEKTU.md).

- Przy kolejnej osobno autoryzowanej kontroli read-only sprawdzić nowe logi i odróżniać je od historycznych zdarzeń; nie uruchamiać diagnostyki produkcyjnej w ramach samej pracy dokumentacyjnej.
- Zweryfikować dostępność endpointów push przez autoryzowane środowisko operacyjne.
- Nie zapisywać wartości URL ani tokenów w dokumentacji, Issue, logach lub raportach.
- Nie zmieniać konfiguracji produkcyjnej ani workflow bez osobnego polecenia operatora.

## 5. Niezmienne ograniczenia produkcyjne

- `market_scanner.py` i `analyze_market_trends.py` pozostają w trybie utrzymaniowym.
- Ranking produkcyjny i próg marży **8%** nie są przedmiotem prac w tym planie.
- Wynik pilotażu market-depth pozostaje **NO-GO** dla zmian produkcyjnego rankingu/progów. Powrót do tego tematu wymaga nowej hipotezy, prerejestracji i jawnej decyzji operatora.
- Market Flipper i Crafting Arbitrage są narzędziami analitycznymi; handel pozostaje ręczny.
- Testy wykorzystują fixture'y, mocki, katalogi tymczasowe i bazy tymczasowe. Nie dotykają produkcyjnej bazy.
- Nie commitować logów, baz SQLite, snapshotów ani surowych danych runtime.

## Dokumenty referencyjne

- [Status projektu](STATUS_PROJEKTU.md)
- [Specyfikacja skryptów](docs/specs/script-specifications.md)
- [Instrukcja Market Flipper](docs/specs/market-flipper-quickstart.md)
- [Projekt i ograniczenia Market Flipper](docs/specs/market-flipper-design.md)
- [Kontrakt API](docs/api/market-api-contract.md)
- [Katalog receptur Crafting Arbitrage](docs/specs/crafting-recipe-catalog.md)
- [Wyniki 7-dniowego pilotażu market-depth](docs/pilots/market-depth/results-2026-11-05.md)
