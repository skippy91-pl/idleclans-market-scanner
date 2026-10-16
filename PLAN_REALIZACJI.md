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

## Ustalone założenia strategii

Na podstawie odpowiedzi właściciela:

- Priorytet: bezpieczniejsze okazje, z naciskiem na stabilność danych i ograniczanie podejrzanych sygnałów.
- Typowy kapitał: średni; czas sprzedaży: kilka godzin.
- Podstawowy ranking: najwyższy szacowany zysk w monetach na sztuce, po podatku.
- Minimalna marża: dynamiczna, zależna od przedmiotu i ryzyka; nie ustalono jeszcze wzoru ani progów.
- Minimalny wolumen: 10 sztuk dziennie jako obecny próg startowy.
- Discord: do 10 okazji, ale tylko jeśli przejdą filtry jakości; limit nie oznacza obowiązku wysłania 10 sygnałów.
- Powtórny alert: gdy cena zakupu spadnie lub okazja rzeczywiście się poprawi.
- Historia odniesienia: 7 dni.
- Dane historyczne i ograniczenia API: do sprawdzenia; nie zakładać, że baza SQLite zawiera wystarczającą historię.
- Walidacja nowego rankingu: porównanie starego i nowego wyniku na tym samym zapisanym zbiorze danych.
- VPS pozostaje bez zmian. Nie wdrażać bez osobnej, jawnej zgody.

## Etap 0: Potwierdzenie punktu bazowego

**Priorytet: blokujący dla oceny na danych historycznych**

- [x] Przywrócić `market_scanner.py` dokładnie z przesłanego pliku pobranego z VPS i potwierdzić zgodność treści po zapisie w GitHubie.
- [ ] Zidentyfikować i udokumentować różnice; nie nadpisywać działającej produkcji.
- [ ] Zidentyfikować zmienne konfiguracyjne, endpointy API oraz formaty odpowiedzi na podstawie specyfikacji API i kodu.
- [ ] Ustalić, czy baza SQLite i plik stanu istnieją na VPS, jaki mają rozmiar i jak długo przechowują dane. Nie pobierać sekretów.
- [ ] Udokumentować cron, częstotliwość i lokalizację logów bez zmiany konfiguracji VPS.
- [ ] Potwierdzić, że testy i replay historyczny nie łączą się z API i nie wysyłają prawdziwych webhooków.

**Kryterium zakończenia:** znany punkt bazowy oraz potwierdzona dostępność i jakość danych do porównania.

## Etap 1: Testy i bezpieczeństwo obliczeń

- [x] Dodać testy walidacji liczb, brakujących danych i wartości niepoprawnych.
- [x] Sprawdzić obliczenia zysku po podatku i marży na przykładach kontrolnych.
- [x] Dodać testy progów ceny, wolumenu i marży oraz filtra skoków cenowych i brakującej historii.
- [ ] Dodać testy nieprawidłowych odpowiedzi API, błędów sieci i braku danych, używając atrap.
- [ ] Potwierdzić pełny zestaw testów w czystym środowisku repozytorium.

**Kryterium zakończenia:** testy przechodzą bez usług zewnętrznych i bez skutków ubocznych.

## Etap 2: Ocena jakości i ranking okazji

- [ ] Zdefiniować jawny wynik jakości sygnału, ale zachować zysk netto na sztuce jako główny klucz rankingu.
- [ ] Wprowadzić dynamiczny próg marży na podstawie stabilności ceny, jakości historii i ryzyka skoku. Konkretne wagi i progi ustalić dopiero po analizie danych.
- [ ] Zachować minimum 10 sztuk wolumenu dziennie jako filtr początkowy; sprawdzić, czy API mierzy wolumen w sposób porównywalny dla wszystkich przedmiotów.
- [ ] Wykorzystać historię 7d do wykrywania anomalii; nie uznawać samej średniej 7d za dowód stabilności.
- [ ] Odrzucać sygnały z brakującymi, nieaktualnymi lub niespójnymi danymi.
- [ ] Logować powód odrzucenia i składowe wyniku, by można było audytować ranking.
- [ ] Porównać stary i nowy ranking na tym samym zbiorze danych historycznych.
- [ ] Ocenić nie tylko teoretyczny zysk, ale także liczbę sygnałów, częstotliwość fałszywych okazji i dostępność historii.

**Kryterium zakończenia:** ranking deterministyczny, wyjaśnialny i porównany ze starą wersją na tych samych danych.

## Etap 3: Alerty Discord i duplikaty

- [ ] Wysyłać maksymalnie 10 najlepszych okazji; wysyłać mniej, gdy tylko tyle przejdzie filtry jakości.
- [ ] Dla każdej okazji pokazywać zysk po podatku, marżę, cenę zakupu, średnią 24h i 7d, wolumen oraz ostrzeżenie o ryzyku, gdy ma zastosowanie.
- [ ] Ponawiać alert, gdy cena zakupu spadnie lub wynik jakości poprawi się o ustalony próg.
- [ ] Ustalić, jak zapobiegać duplikatom, nie gubiąc poprawionych okazji po restarcie skanera.
- [ ] Zapisywać stan dopiero po potwierdzonej wysyłce i obsługiwać błędy webhooka.

**Kryterium zakończenia:** Discord pokazuje do 10 użytecznych, niskiego ryzyka sygnałów bez zbędnych powtórek.

## Etap 4: Test historyczny i decyzja o wdrożeniu

- [ ] Zbudować replay na zapisanych danych z zamrożonym zestawem wejściowym; bez API, bazy produkcyjnej i webhooków.
- [ ] Uruchomić starą i nową logikę na tych samych danych i porównać wyniki.
- [ ] Raportować liczbę okazji, rozkład szacowanego zysku, marże, odrzucone sygnały i powody odrzucenia.
- [ ] Udokumentować ograniczenia testu: replay cen nie dowodzi, że konkretna oferta została faktycznie kupiona lub sprzedana.
- [ ] Przygotować kopię zapasową, instrukcję rollbacku i dokładny plan wdrożenia.
- [ ] Uzyskać osobną, jawną zgodę właściciela przed jakąkolwiek zmianą na VPS.

**Kryterium zakończenia:** wyniki historyczne są porównywalne i udokumentowane; produkcja pozostaje bez zmian do uzyskania zgody.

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
