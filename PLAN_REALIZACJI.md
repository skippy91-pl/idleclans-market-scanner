# Plan realizacji projektu: IdleClans Market Scanner

## Cel

Rozwijać skaner rynku Idle Clans tak, aby lepiej identyfikował opłacalne i wiarygodne okazje oraz wysyłał na Discorda krótką listę najlepszych sygnałów.

Projekt obejmuje wyłącznie skaner. Handel pozostaje ręczny. Każde wdrożenie na VPS wymaga jawnej zgody właściciela.

## Niezmienniki bezpieczeństwa

- VPS pozostaje środowiskiem produkcyjnym i nie jest modyfikowany w ramach prac rozwojowych bez osobnej zgody.
- Nie uruchamiać testów na produkcyjnej bazie danych, pliku stanu ani prawdziwych webhookach.
- Nie umieszczać w repozytorium pliku `.env`, sekretów, bazy SQLite ani plików stanu.
- Nie włączać automatycznego handlu ani automatycznego wdrażania.
- Każde wdrożenie musi mieć kopię zapasową, instrukcję wycofania i ręczne zatwierdzenie.
- Nie zakładać, że wersja kodu w repozytorium jest identyczna z plikiem z VPS, dopóki nie zostanie to sprawdzone.

## Etap 0: Potwierdzenie punktu bazowego

**Priorytet: blokujący dla zmian funkcjonalnych**

- [x] Przywrócić `market_scanner.py` dokładnie z przesłanego pliku pobranego z VPS i potwierdzić zgodność treści po zapisie w GitHubie.
- [ ] Zidentyfikować i udokumentować różnice; nie nadpisywać działającej produkcji.
- [ ] Ustalić aktualne zmienne konfiguracyjne, format danych API oraz używane endpointy.
- [ ] Udokumentować sposób uruchamiania przez cron, częstotliwość i lokalizację logów bez zmieniania konfiguracji VPS.
- [ ] Ustalić, które pliki i dane są trwałe: konfiguracja, baza SQLite, plik stanu.
- [ ] Potwierdzić, że lokalne testy nie wykonują połączeń z API ani wysyłek webhooków.

**Kryterium zakończenia:** znana i udokumentowana wersja bazowa; produkcja pozostaje bez zmian.

## Etap 1: Podstawowe testy i bezpieczeństwo obliczeń

- [ ] Dodać lub poprawić testy walidacji liczb, brakujących danych i wartości niepoprawnych.
- [ ] Sprawdzić obliczenia zysku po podatku i marży na przykładach kontrolnych.
- [ ] Dodać testy progów minimalnej ceny, wolumenu i marży.
- [ ] Dodać testy filtra skoków cenowych oraz brakującej historii.
- [ ] Sprawdzić zachowanie przy błędzie API i nieprawidłowym formacie odpowiedzi.
- [ ] Używać danych testowych i atrap połączeń; testy nie mogą wysyłać prawdziwych wiadomości.

**Kryterium zakończenia:** podstawowe testy przechodzą lokalnie, bez usług zewnętrznych i bez skutków ubocznych.

## Etap 2: Lepsza ocena i ranking okazji

- [ ] Zdefiniować kryteria rankingu: szacowany zysk po podatku, wolumen, stabilność ceny i jakość historii.
- [ ] Odróżnić zysk na sztuce od potencjalnej płynności rynku; nie przedstawiać wolumenu jako gwarancji sprzedaży.
- [ ] Odrzucać sygnały z brakującymi, nieaktualnymi lub niespójnymi danymi.
- [ ] Zweryfikować filtr gwałtownych zmian ceny na przykładach historycznych.
- [ ] Dodać czytelne powody zaakceptowania lub odrzucenia okazji, przynajmniej w logach.
- [ ] Porównać wyniki nowego rankingu z dotychczasową logiką na tym samym zestawie danych.

**Kryterium zakończenia:** ranking jest deterministyczny, uzasadniony i nie obniża jakości danych wejściowych.

## Etap 3: Jakość powiadomień Discord

- [ ] Wysyłać tylko najlepsze okazje zgodnie z ustalonym rankingiem.
- [ ] Pokazywać cenę zakupu, średnią cenę odniesienia, szacowany zysk po podatku, marżę i wolumen.
- [ ] Oznaczać sygnały o podwyższonym ryzyku lub niepewności danych.
- [ ] Ograniczyć duplikaty i niepotrzebne powiadomienia między kolejnymi uruchomieniami crona.
- [ ] Obsłużyć błędy webhooka bez zapisywania fałszywego stanu sukcesu.

**Kryterium zakończenia:** wiadomość jest zwięzła, czytelna i zawiera dane potrzebne do ręcznej decyzji.

## Etap 4: Weryfikacja przed wdrożeniem

- [ ] Uruchomić testy jednostkowe lokalnie.
- [ ] Sprawdzić składnię i konfigurację na środowisku testowym.
- [ ] Zweryfikować wynik na zapisanych lub przykładowych danych bez prawdziwych webhooków.
- [ ] Przygotować podsumowanie zmian oraz znanych ograniczeń.
- [ ] Przygotować kopię zapasową plików produkcyjnych, konfiguracji, bazy i stanu.
- [ ] Przygotować dokładną procedurę wdrożenia i rollbacku.
- [ ] Uzyskać ręczną zgodę właściciela przed każdą zmianą na VPS.

**Kryterium zakończenia:** wdrożenie ma sprawdzony plan, kopię zapasową, rollback i jawne zatwierdzenie. Bez zgody nie wykonuje się wdrożenia.

## Zasady pracy w GitHubie

- Zmiany są rozwijane w repozytorium `skippy91-pl/idleclans-market-scanner`.
- Preferowany przez właściciela tryb pracy to bezpośrednie commity na `main`; mimo tego każda większa zmiana powinna być mała, opisana i przetestowana przed wdrożeniem.
- Nie commitować sekretów, lokalnych danych ani plików runtime.
- Nie konfigurować automatycznego wdrażania na VPS.
- Każdy ukończony etap powinien mieć krótki opis zmian i wynik testów.

## Poza zakresem

- Automatyczny zakup lub sprzedaż w grze.
- Automatyczne wdrażanie na VPS.
- Zmiany w innych projektach lub usługach.
- Zmiany w działającej produkcji bez osobnego zatwierdzenia.

## Kolejność priorytetów

1. Potwierdzenie kodu bazowego.
2. Testy obliczeń i walidacji.
3. Ranking oraz filtrowanie jakości sygnałów.
4. Ulepszenia Discorda i ograniczenie duplikatów.
5. Ręczna weryfikacja, kopia zapasowa i zatwierdzone wdrożenie.
