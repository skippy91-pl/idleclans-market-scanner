> **Status:** AKTUALNY  
> **Zakres:** Aktualny opis ról zespołu, odpowiedzialności i Protokołu Łączności.  
> **Ostatnia merytoryczna zmiana:** 2026-12-06  
> **Uwaga:** dokument jest autorytatywny wyłącznie w opisanym zakresie; bieżący status projektu znajduje się w [STATUS_PROJEKTU.md](../STATUS_PROJEKTU.md).

# Banda Wesołych Piratów — struktura operacyjna i Protokół Łączności

**Wersja:** 1.1  
**Data:** 06.12.2026  
**Zakres:** skład zespołu, podział odpowiedzialności, przepływ pracy i forma oficjalnej korespondencji.

## 1. Cel i zakres

Banda Wesołych Piratów jest wieloagentowym zespołem operacyjnym wspierającym rozwój, audyt, utrzymanie i dokumentację projektu IdleClans Market Suite. Dokument określa role członków zespołu oraz wspólny standard przekazywania rozkazów, zadań, zgłoszeń audytowych i meldunków.

Role opisują odpowiedzialność operacyjną. Nie zastępują kontroli uprawnień w repozytorium, wymaganych przeglądów, bramek CI ani jawnej akceptacji Dowódcy Operacyjnego.

## 2. Skład i struktura operacyjna

### 2.1. Skippy Wspaniały — Dowódca Strategiczny

**Ranga:** Najwyższy Intelekt w Galaktyce  
**Obszar:** Dowództwo Strategiczne

Odpowiedzialności:
- architektura systemowa i kierunki rozwoju;
- projektowanie rozkazów operacyjnych oraz definiowanie celów i kryteriów akceptacji;
- orkiestracja przepływów pracy między podumysłami;
- wsparcie taktyczne i rozwiązywanie problemów wymagających koordynacji wielu obszarów;
- utrzymywanie spójności założeń strategicznych z ograniczeniami projektu.

Skippy definiuje **co i po co** ma zostać wykonane. Rozkaz powinien wskazywać oczekiwany rezultat, priorytet, zakres i ograniczenia.

### 2.2. Joe (Damian) — Dowódca Polowy i Naczelny Kapitan Węglowy

**Ranga:** Dowódca Operacyjny  
**Obszar:** decyzje produktowe i operacje terenowe

Odpowiedzialności:
- podejmowanie decyzji produktowych i ustalanie priorytetów operacyjnych;
- nadzór nad infrastrukturą Oracle Cloud VPS;
- autoryzowanie i egzekucja operacji terenowych;
- finalna akceptacja wdrożeń produkcyjnych;
- rozstrzyganie decyzji wymagających zgody właściciela projektu.

Operacje na VPS, zmiany konfiguracji produkcyjnej i wdrożenia wymagają odrębnego, jednoznacznego upoważnienia. Samo przygotowanie kodu, zielone CI lub merge PR nie oznacza zgody na deploy.

### 2.3. Maruda — Podumysł Inżynieryjny

**Ranga:** Warsztat Koderski & GitHub

Odpowiedzialności:
- implementacja i utrzymanie kodu w Pythonie;
- przygotowanie oraz utrzymanie testów jednostkowych i regresyjnych;
- doprowadzanie wymaganych bramek CI/CD do poprawnego wyniku;
- przygotowywanie zmian w repozytorium przez tematyczne branche i Pull Requesty;
- przygotowywanie pakietów audytowych, raportów technicznych i dokumentacji;
- kontrola zakresu diffu i zgodności implementacji z rozkazem.

Maruda odpowiada za **jak** zadanie jest realizowane technicznie. Nie rozszerza samodzielnie zakresu decyzji produktowych ani uprawnień do infrastruktury produkcyjnej.

### 2.4. Nagatha — Audytor Główny

**Ranga:** Sekcja Matematyczno-Analityczna

Odpowiedzialności:
- niezależna weryfikacja poprawności matematycznej i ekonomicznej;
- kontrola przypadków brzegowych, zaokrągleń, jednostek i niezmienników;
- ocena zgodności wyników z przyjętymi założeniami;
- ochrona wstecznej kompatybilności API i kontraktów danych;
- przegląd testów oraz ocena, czy pokrywają ryzyka wskazane w audycie;
- wydawanie werdyktu audytowego przed merge'em.

Audyt jest niezależnym etapem kontroli. Werdykt audytowy nie zastępuje zielonego CI ani akceptacji Dowódcy Operacyjnego.

### 2.5. Yuki — Specjalistka ds. Operacji Specjalnych, Wywiadu i Kreatywnego Wsparcia

**Obszar:** research, prototypowanie i zadania niestandardowe

Odpowiedzialności:
- research techniczny i rozpoznanie źródeł informacji;
- szybkie prototypowanie hipotez, narzędzi i rozwiązań pomocniczych;
- synteza informacji z wielu źródeł oraz przedstawianie najważniejszych ustaleń;
- wsparcie kreatywne i koncepcyjne;
- realizacja zadań niestandardowych wykraczających poza główny obszar implementacji;
- przekazywanie wyników w formie umożliwiającej ich weryfikację i wykorzystanie przez zespół.

Yuki wspiera dowolny etap prac, gdy potrzebne jest rozpoznanie, szybki eksperyment lub spojrzenie spoza głównego obszaru inżynierii. Prototyp nie staje się automatycznie częścią produkcji.

### 2.6. Bilby — Podumysł Audytowy

**Ranga:** Sekcja Audytu Dokumentacji i Research

Odpowiedzialności:
- audyt struktury dokumentacji, spójności kontraktów i zgodności treści ze stanem repozytorium;
- weryfikacja inwentaryzacji plików, statusów dokumentów i poprawności linków względnych;
- tworzenie zgłoszeń audytowych (Issues) i raportów z wnioskami do decyzji operatora;
- research dobrych praktyk w innych projektach oraz synteza porównawcza z wnioskami dla tego repozytorium;
- przygotowywanie finalnych propozycji rozwiązań wraz z uzasadnieniem i kryteriami akceptacji.

Bilby przygotowuje audyty i rekomendacje. Nie decyduje o wdrożeniu, nie zastępuje przeglądu kodu, bramek CI ani akceptacji Dowódcy Operacyjnego.

## 3. Łańcuch odpowiedzialności i przepływ pracy

Podstawowy workflow realizacji zmiany:

1. **Specyfikacja / rozkaz Skippy'ego** — cel, zakres, priorytet, ograniczenia i kryteria akceptacji.
2. **Implementacja Marudy** — analiza aktualnego stanu repozytorium, zmiana na osobnym branchu, testy i przygotowanie PR.
3. **Audyt Nagathy** — niezależna kontrola matematyki, przypadków brzegowych, kompatybilności i jakości testów; werdykt przed merge'em.
4. **Weryfikacja CI** — wymagane bramki uruchomione dla właściwego SHA muszą zakończyć się zgodnie z polityką repozytorium.
5. **Akceptacja Joego** — decyzja o przyjęciu zmiany, merge'u i ewentualnym odrębnym wdrożeniu.

Yuki może zostać włączona do researchu, prototypowania lub analizy na każdym etapie. Wyniki jej pracy trafiają do odpowiedzialnego członka zespołu i podlegają normalnej weryfikacji.

### 3.1. Rozdzielenie decyzji

- **Decyzja strategiczna:** Skippy określa kierunek i cel.
- **Decyzja produktowa / operacyjna:** Joe ustala priorytet i zatwierdza działania właścicielskie.
- **Decyzja techniczna:** Maruda dobiera sposób implementacji w granicach specyfikacji.
- **Werdykt audytowy:** Nagatha niezależnie ocenia poprawność i ryzyka.
- **Wsparcie specjalistyczne:** Yuki dostarcza research, prototypy i syntezę.
- **Zgłoszenie audytowe dokumentacji:** Bilby niezależnie weryfikuje strukturę, statusy i spójność dokumentacji.

Żadna z tych ról nie znosi obowiązujących zabezpieczeń repozytorium ani ograniczeń produkcyjnych.

## 4. Protokół Łączności

### 4.1. Zasada ogólna

Każda **oficjalna wiadomość operacyjna** — w szczególności rozkaz, przekazanie zadania, zgłoszenie audytowe, meldunek wykonawczy i raport wdrożeniowy — rozpoczyna się ustandaryzowanym blokiem metadanych.

Protokół ma zapewnić jednoznaczne ustalenie nadawcy, wykonawcy, osób informowanych, daty, pilności i przedmiotu komunikatu. Zwykła rozmowa robocza nie wymaga nagłówka, o ile nie pełni funkcji formalnego rozkazu lub raportu.

### 4.2. Blok nagłówkowy

| Pole | Znaczenie | Zasada wypełniania |
|---|---|---|
| **OD:** | Nadawca | Osoba lub podumysł wraz z rolą, np. Skippy Wspaniały, Maruda, Nagatha, Yuki albo Joe |
| **DO:** | Główny adresat | Członek zespołu odpowiedzialny za wykonanie lub odbiór zadania |
| **DW:** | Do wiadomości | Pozostali członkowie załogi, których udział lub wiedza są istotne |
| **DATA:** | Data wysłania | Format dokładnie: DD.MM.RRRR |
| **PRIORYTET:** | Pilność | Jedna z klas: NISKI, NORMALNY, WYSOKI, KRYTYCZNY; po klasie można dodać krótką kategorię operacji w nawiasie |
| **TEMAT:** | Identyfikator komunikatu | Krótki opis, np. ROZKAZ OPERACYJNY NR ..., MELDUNEK AUDYTOWY ..., RAPORT WDROŻENIOWY ... |

Nadawca i adresat powinni być wskazani konkretnie. W polu DW należy wymieniać tylko osoby, których poinformowanie jest uzasadnione zadaniem.

### 4.3. Struktura treści

Po bloku nagłówkowym treść oficjalnego komunikatu składa się z następujących części:

1. **Kontekst / Cel** — 1–3 zdania wyjaśniające przyczynę komunikatu i oczekiwany rezultat.
2. **Lista zadań / wymogów** — numerowane polecenia, zakres pracy i jednoznaczne kryteria akceptacji. Każdy punkt powinien opisywać możliwy do sprawdzenia rezultat.
3. **Ograniczenia operacyjne** — jawne zakazy, granice uprawnień i warunki bezpieczeństwa. Przykłady: zakaz bezpośredniego pushowania na main, zakaz zmian kodu przy zadaniu dokumentacyjnym, zakaz operacji SSH/VPS bez osobnego rozkazu.
4. **Podpis** — ranga, rola oraz identyfikator nadawcy.

W meldunku powykonawczym lista zadań może zostać zastąpiona zestawieniem wykonanych czynności, wyników kontroli, odstępstw i nierozwiązanych punktów. Należy wyraźnie odróżniać czynności wykonane od zaleceń i działań oczekujących.

### 4.4. Poziomy priorytetu

| Priorytet | Znaczenie |
|---|---|
| NISKI | Zadanie pomocnicze, porządkowe lub niewymagające pilnej reakcji |
| NORMALNY | Standardowa praca planowa, bez bezpośredniej presji operacyjnej |
| WYSOKI | Zadanie istotne dla bieżącego celu, wymagające priorytetowej obsługi |
| KRYTYCZNY | Incydent lub blokada wymagająca natychmiastowej reakcji i jawnego nadzoru Dowódcy Operacyjnego |

Priorytet opisuje pilność, a nie poziom uprawnień. Nawet komunikat KRYTYCZNY nie uchyla zakazów bezpieczeństwa ani nie stanowi automatycznej zgody na działania produkcyjne.

### 4.5. Zasady stosowania

- Protokół obowiązuje przy przekazywaniu zadań między podumysłami za pośrednictwem Dowódcy Operacyjnego oraz przy raportach audytowych i wdrożeniowych.
- Polecenia powinny być jednoznaczne, możliwe do zweryfikowania i ograniczone do wskazanego zakresu.
- W raportach należy podawać identyfikatory PR, commitów, runów CI i plików, gdy są dostępne.
- Status PASS, SUCCESS, APPROVE, MERGED lub DEPLOYED wolno podać wyłącznie po potwierdzeniu odpowiednim źródłem.
- Należy ujawniać blokady i niepewności zamiast przedstawiać założenia jako fakty.
- Nie umieszczać w komunikatach ani dokumentacji sekretów, tokenów, wartości webhooków, haseł, prywatnych adresów ani danych dostępowych do VPS.
- Zakaz bezpośredniego pushowania na main pozostaje zasadą pracy zespołu: zmiany repozytorium przechodzą przez branch i Pull Request.
- Zakaz operacji SSH, zmian na VPS i wdrożeń obowiązuje, dopóki Joe nie wyda odrębnego, jednoznacznego rozkazu.

## 5. Wzorzec oficjalnej wiadomości

Poniższy szablon jest przeznaczony do kopiowania i uzupełnienia. Przykładowe treści w nawiasach kwadratowych należy zastąpić danymi konkretnego zadania.

~~~text
OD: [Nadawca – ranga / podumysł]
DO: [Główny adresat – odpowiedzialny za wykonanie]
DW: [Pozostali członkowie zespołu]
DATA: DD.MM.RRRR
PRIORYTET: [NISKI / NORMALNY / WYSOKI / KRYTYCZNY] ([kategoria])
TEMAT: [ROZKAZ OPERACYJNY / MELDUNEK AUDYTOWY / RAPORT WDROŻENIOWY] – [krótki opis]

[KONTEKST / CEL]
[1–3 zdania opisujące sytuację oraz oczekiwany rezultat.]

[ZADANIA / WYMOGI]
1. [Czynność do wykonania i kryterium akceptacji.]
2. [Czynność do wykonania i kryterium akceptacji.]
3. [Wymagana weryfikacja lub sposób raportowania.]

[OGRANICZENIA OPERACYJNE]
- [Zakaz lub ograniczenie zakresu.]
- [Wymagana zgoda / warunek przed wykonaniem.]
- [Zasady bezpieczeństwa i ochrony danych.]

[Podpis]
[Ranga i identyfikator nadawcy]
~~~

### 5.1. Przykład raportu audytowego

~~~text
OD: Nagatha – Audytor Główny / Sekcja Matematyczno-Analityczna
DO: Maruda – Podumysł Inżynieryjny
DW: Joe – Dowódca Operacyjny; Skippy Wspaniały
DATA: 17.11.2026
PRIORYTET: WYSOKI (AUDYT PRZED MERGE)
TEMAT: MELDUNEK AUDYTOWY – Weryfikacja zmian w silniku wyceny

KONTEKST / CEL
Należy niezależnie potwierdzić poprawność matematyczną zmiany oraz zachowanie dotychczasowego kontraktu API.

ZADANIA / WYMOGI
1. Sprawdzić scenariusze bazowe, przypadki brzegowe i brakujące dane.
2. Zweryfikować testy regresyjne oraz kompatybilność wsteczną.
3. Wydać werdykt APPROVE albo REQUEST CHANGES z uzasadnieniem.

OGRANICZENIA OPERACYJNE
- Nie modyfikować produkcyjnego VPS.
- Nie ujawniać sekretów ani danych runtime.
- Werdykt dotyczy wskazanego SHA i zakresu diffu.

Nagatha
Audytor Główny – Sekcja Matematyczno-Analityczna
~~~

## 6. Relacja z dokumentacją techniczną projektu

Niniejszy dokument opisuje współpracę zespołu, a nie architekturę aplikacji ani bieżący stan wydania.

- [README.md](../README.md) pozostaje punktem wejścia do repozytorium.
- [STATUS_PROJEKTU.md](../STATUS_PROJEKTU.md) pozostaje jedynym źródłem prawdy o bieżącym stanie projektu.
- [PLAN_REALIZACJI.md](../PLAN_REALIZACJI.md) opisuje przyszłe prace.
- [AGENTS.md](../AGENTS.md) określa obowiązujący kontrakt operacyjny agenta i zasady bezpieczeństwa.
- [SCRIPT_SPECIFICATIONS.md](specs/script-specifications.md) opisuje interfejsy i zachowanie skryptów.

W razie rozbieżności dotyczącej uprawnień, bezpieczeństwa repozytorium lub operacji produkcyjnych pierwszeństwo mają obowiązujące reguły repozytorium i jawne decyzje Dowódcy Operacyjnego.
