# Zasady projektu IdleClans Market Scanner

**Status:** reguły właściciela projektu, zatwierdzone 2026-10-17  
**Repozytorium:** `skippy91-pl/idleclans-market-scanner`

Ten dokument jest nadrzędnym punktem odniesienia dla sposobu pracy, bezpieczeństwa, rankingu i alertów. W razie konfliktu z wcześniejszymi założeniami lub dokumentacją obowiązuje ten dokument. Zmiana reguł wymaga jawnej decyzji właściciela.

## 1. Uprawnienia i tryb pracy

- Dozwolone samodzielnie: audyt statyczny, analiza kodu i dokumentacji, lokalne testy izolowane na danych syntetycznych oraz przygotowywanie zmian na osobnej gałęzi i w Pull Requeście.
- Nie wolno samodzielnie scalać PR-ów ani zmieniać produkcji.
- Każde wdrożenie na VPS wymaga jawnej zgody właściciela. Przejście CI, utworzenie PR-a ani samo scalenie nie zastępuje tej zgody.
- Nie uruchamiać produkcyjnych skryptów ręcznie tylko po to, by je przetestować. Skaner i analizator mogą wywoływać API, zapisywać dane i stan oraz wysyłać alerty.
- Nie umieszczać w repozytorium sekretów, pliku `.env`, baz SQLite, logów ani plików stanu.
- Wyniki przeglądu statycznego należy odróżniać od testów rzeczywiście uruchomionych. Nie deklarować testów jako wykonanych bez ich uruchomienia i wyniku.

## 2. Testy na VPS

Testy na VPS są dostępne wyłącznie po **jawnej zgodzie właściciela określającej zakres**. Zgoda na diagnostykę nie jest zgodą na wdrożenie.

Po takiej zgodzie można wykonać uzgodnione, ograniczone działania, np.:
- odczyt logów i metadanych;
- sprawdzenie wersji Pythona, zależności, uprawnień i konfiguracji;
- testy integracyjne w zakresie wskazanym przez właściciela;
- testy na osobnej kopii bazy i danych syntetycznych.

Zasady bezpieczeństwa:
- Domyślnie używać środowiska izolowanego, syntetycznych danych i kopii tymczasowych.
- Nie modyfikować aktywnej bazy, plików stanu, crona, konfiguracji ani zależności produkcyjnych bez osobnej, jawnej zgody na konkretną zmianę.
- Nie wysyłać prawdziwych alertów Discord w ramach testów. Używać atrapy webhooka lub innego uzgodnionego mechanizmu przechwytującego.
- Nie uruchamiać skanera lub analizatora na aktywnej bazie, jeśli test może zapisywać dane lub zmieniać stan.
- Nie uruchamiać ręcznie zadania, które może nakładać się na harmonogram crona.
- Nie traktować flagi `--dry-run` ani nazwy skryptu jako dowodu bezpieczeństwa bez weryfikacji kodu.

## 3. Bazy danych i pliki stanu

- Jedyna aktywna baza: `/home/ubuntu/my_project/market_history.db`.
- Nie scalać jej z innymi bazami i nie przywracać starszych danych bez osobnego planu oraz jawnej zgody właściciela.
- Nie usuwać ani nie modyfikować drugiego `scanner_state.json`. Jego pochodzenie należy najpierw ustalić na podstawie kodu i dokumentacji dostępnych lokalnie.
- Odczyt pliku lub metadanych bezpośrednio na VPS wymaga zgody zgodnej z zasadami dostępu do VPS.
- Dane produkcyjne, pliki stanu i logi nie mogą trafiać do commitów.
- Nie zakładać, że kod w repozytorium jest identyczny z produkcyjnym, dopóki zgodność nie zostanie sprawdzona w ramach zatwierdzonej procedury.

## 4. Cel i filtry rankingu

Głównym kluczem rankingu jest **maksymalny szacowany zysk netto po podatku na sztukę**. Ranking nie gwarantuje realizacji zysku.

Warunki kwalifikacji:
- Minimalny wolumen: **10 sztuk dziennie**.
- Minimalna marża: zachować obecny próg **8%** do czasu kalibracji na historii.
- Horyzont sprzedaży: szacowana sprzedaż w ciągu maksymalnie **12 godzin**.
- Stosować filtry ryzyka i odrzucać okazje z brakującymi, nieaktualnymi lub niespójnymi danymi.
- Dopiero po przejściu filtrów okazje porządkować przede wszystkim według szacowanego zysku netto na sztukę.

Horyzont 12 godzin jest limitem szacunkowym, nie gwarancją sprzedaży. Próg 8% jest filtrem marży, a nie progiem istotnej zmiany używanym do ponawiania alertów.

## 5. Alerty Discord

- Wysyłać maksymalnie **5** okazji w jednym cyklu (właściciel wybrał zachowanie top 5).
- Nie ma minimalnej liczby alertów: wysyłać tylko okazje, które przejdą filtry. Jeśli kwalifikuje się jedna, wysłać jedną; jeśli żadna, nie wysyłać żadnej.
- Ponawiać alert dla tej samej okazji, gdy cena zakupu spadnie albo szacowany zysk netto na sztukę wzrośnie o co najmniej **10%** względem wartości z poprzedniego skutecznie wysłanego alertu.
- Dla wzrostu zysku liczyć zmianę względną: `(nowy zysk netto - poprzedni zysk netto) / poprzedni zysk netto`. Próg 10% dotyczy powtórnego alertu i jest odrębny od filtra marży 8%.
- Starsze wpisy `scanner_state.json` przechowujące wyłącznie cenę nadal działają dla alertów przy spadku ceny. Ponieważ nie zawierają zysku z poprzedniego alertu, próg 10% zaczyna obowiązywać dla danej okazji po pierwszym skutecznym alercie zapisującym nowy punkt odniesienia.
- Wysyłka testowa nie może docierać na prawdziwy kanał Discord.
- Stan informujący o wysłanym alercie aktualizować dopiero po potwierdzonej wysyłce; obsługiwać błędy webhooka i duplikaty.

## 6. Zmiany algorytmu i historyczny replay

Przed zmianą rankingu należy:
1. Zamrozić wejściowy zbiór danych i warunki porównania.
2. Uruchomić starą i nową logikę na tych samych danych.
3. Przygotować raport porównawczy obejmujący co najmniej szacowany zysk netto, liczbę okazji, marże, wolumen, szacowany czas sprzedaży, wyniki filtrów ryzyka oraz powody odrzucenia.
4. Opisać ograniczenia replayu. Historyczne ceny nie dowodzą, że konkretną ofertę można było faktycznie kupić i sprzedać po założonych cenach.
5. Przedstawić wyniki do oceny właścicielowi.

Replay ma być izolowany: bez aktywnej bazy produkcyjnej, prawdziwego API i prawdziwych webhooków. Nie wdrażać nowego rankingu przed oceną wyników i jawną zgodą właściciela na wdrożenie.

## 7. Pull Requesty i wdrożenia

- Przygotowywać zmiany na osobnych gałęziach i przez PR.
- Nie scalać PR-ów samodzielnie.
- Każde wdrożenie wymaga osobnej, jawnej zgody właściciela.
- Przed wdrożeniem wymagane są testy, kopia zapasowa, plan rollbacku i weryfikacja zakresu zmiany.
- Przed zmianą zasad wdrożenia sprawdzić aktualny workflow na `main`. W konfiguracji zweryfikowanej 2026-10-20 push/merge uruchamia testy, a deploy wymaga osobnego ręcznego dispatchu z potwierdzeniem oraz jawnej zgody właściciela.

**Stan workflow zweryfikowany na `main` 2026-10-20:** PR #8 został scalony. Plik `.github/workflows/ci-deploy.yml` uruchamia testy przy PR, pushu do `main` i ręcznym `workflow_dispatch`. Job deploy ma warunek: dispatch ręczny na `refs/heads/main` oraz `confirm_production_deploy=true`. Smoke test SSH i audyty read-only wymagają osobnych inputów, domyślnie `false`. Sam push/merge do `main` nie spełnia warunku joba deploy. To opis konfiguracji workflow; każde wdrożenie nadal wymaga osobnej, jawnej zgody właściciela. PR #8 nie stanowi potwierdzenia, że deploy został wykonany.

## 8. Parametry wymagające doprecyzowania przed implementacją

- Szczegóły raportowania replayu: porównywać szacowany zysk netto na sztukę jako główną miarę, a braki danych i ograniczenia opisać jawnie.
- Dokładna definicja zysku netto i lista uwzględnianych opłat/kosztów zgodna z aktualnym modelem.
- Metoda szacowania czasu sprzedaży i zachowanie przy niewystarczających danych.
- Okres historii i szczegółowa metodologia replayu, utrzymywane stałe w porównaniu starej i nowej logiki.

Nie wymyślać tych wartości bez analizy kodu i danych oraz bez jawnej decyzji tam, gdzie potrzebny jest wybór właściciela.

## 9. Poza zakresem

- Automatyczny zakup lub sprzedaż w grze.
- Samodzielne scalanie PR-ów.
- Wdrożenia bez jawnej zgody właściciela.
- Modyfikacje aktywnej bazy, plików stanu, crona lub konfiguracji produkcyjnej bez osobnej zgody.
- Łączenie baz bez odrębnego planu i zatwierdzenia.
