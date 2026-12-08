> **Status:** AKTUALNY  
> **Zakres:** Standard klasyfikowania, opisywania, przeglądu i odbioru GitHub Pull Requestów w repozytorium.  
> **Ostatnia merytoryczna zmiana:** 2026-12-08  
> **Uwaga:** dokument jest autorytatywny wyłącznie w opisanym zakresie; bieżący status projektu znajduje się w [STATUS_PROJEKTU.md](../../STATUS_PROJEKTU.md).

# GitHub Pull Request Management — Fleet Operations Protocol

## 1. Mission Briefing

Pull Request (PR) jest propozycją konkretnej zmiany w repozytorium. Opisuje **co zmieniono, dlaczego, jak to zweryfikowano, jakie ryzyko pozostaje i jak bezpiecznie wycofać zmianę**.

PR nie wymaga powiązanego Issue. Nie twórz sztucznego Issue wyłącznie po to, aby wypełnić pole w szablonie.

Stosuj PR dla:
- napraw, zmian testowych i synchronizacji dokumentacji;
- zmian wymagających przeglądu, kontroli CI lub formalnego śladu odbioru;
- małych, samodzielnych prac, które nie wymagają osobnego procesu planowania w Issue.

Przed utworzeniem PR sprawdź otwarte PR-y, aktywne Issues, bazowy branch i aktualny SHA `main`. Unikaj duplikowania istniejącej pracy.

## 2. Pull Request Classification

Każdy PR powinien otrzymać:
1. dokładnie jedną etykietę rodzaju zmiany;
2. dokładnie jedną etykietę ryzyka;
3. zero lub więcej etykiet wpływu specjalnego, jeśli są uzasadnione.

Etykiety PR są niezależne od etykiet Issue. Nie kopiuj automatycznie etykiet Issue na PR. PR klasyfikuje faktycznie dostarczaną zmianę, nie pierwotny problem.

### 2.1. Rodzaj zmiany — dokładnie jedna etykieta

| Etykieta | Znaczenie |
|---|---|
| `pr-fix` | Naprawa błędu, regresji lub nieprawidłowego zachowania. |
| `pr-feature` | Nowa funkcjonalność. W czasie FEATURE FREEZE niedozwolona bez odrębnej decyzji operatora. |
| `pr-refactor` | Zmiana struktury kodu bez zamierzonej zmiany kontraktu lub zachowania. |
| `pr-docs` | Dokumentacja, specyfikacje, instrukcje lub opisy operacyjne. |
| `pr-tests` | Testy, fixture'y, harnessy i mechanizmy weryfikacji bez zmian produkcyjnego zachowania. |
| `pr-maintenance` | Utrzymanie techniczne, aktualizacja zależności lub konfiguracji poza workflow/deploy. |

Jeżeli PR łączy niezależne rodzaje zmian, rozdziel go na mniejsze PR-y. Etykieta opisuje dominujący, rzeczywisty zakres, a nie listę wszystkich plików.

### 2.2. Ryzyko — dokładnie jedna etykieta

| Etykieta | Kryterium |
|---|---|
| `risk-low` | Ograniczony, łatwo odwracalny wpływ; brak zmian danych, kontraktów publicznych, bezpieczeństwa i zachowania runtime. |
| `risk-medium` | Zmiana zachowania istniejącej funkcji, istotnego przepływu danych, interfejsu lub integracji, z kontrolowanym zakresem i testami. |
| `risk-high` | Potencjalny wpływ na integralność danych, bezpieczeństwo, kompatybilność, wiele modułów, produkcyjne operacje lub trudny rollback. |

Ryzyko opisuje potencjalny skutek błędu, a nie rozmiar diffu, liczbę commitów ani poziom pewności autora. Przy wątpliwościach wybierz wyższy poziom i wyjaśnij przyczynę w PR.

### 2.3. Oznaczenia wpływu — opcjonalne

| Etykieta | Kiedy stosować |
|---|---|
| `breaking-change` | Zmiana łamie kompatybilność API, CLI, formatu danych lub zachowania, na którym polegają konsumenci. |
| `security-sensitive` | Zmiana dotyczy granic zaufania, autoryzacji, sekretów, walidacji wejścia lub zabezpieczeń. |
| `workflow-change` | PR modyfikuje GitHub Actions, workflow, triggery, joby, uprawnienia lub reguły CI/deploy. |

Nie dodawaj oznaczeń specjalnych „na zapas”. Wymagają krótkiego uzasadnienia w sekcji Risk Assessment.

## 3. Label Assignment Protocol

1. Ustal faktyczny rodzaj zmiany i przypisz dokładnie jedną etykietę `pr-*`.
2. Oceń potencjalny skutek błędu i przypisz dokładnie jedną etykietę `risk-*`.
3. Dodaj tylko uzasadnione oznaczenia wpływu.
4. Sprawdź, czy etykiety są zgodne z zakresem diffu i treścią PR.
5. Zweryfikuj, że klasyfikacja nie sugeruje zgód, których operator nie udzielił.

### 3.1. Status review i CI

Nie twórz ręcznie etykiet `review-approved`, `review-changes-requested`, `ci-passing`, `ci-failing` ani `ci-not-run`.

Powody:
- GitHub posiada natywne stany recenzji PR i wymagane status checks.
- Etykiety ręczne mogą być nieaktualne po nowym commicie, zmianie review lub ponownym uruchomieniu CI.
- `APPROVED` review nie zastępuje wymaganych status checks, a zielone CI nie jest akceptacją merytoryczną.
- Brak statusu lub brak runu należy opisać jako brak weryfikacji, a nie oznaczać jako sukces.

W PR podawaj SHA, dla którego wykonano weryfikację. Przed odbiorem sprawdź, czy CI i wymagane review odnoszą się do aktualnego HEAD PR.

### 3.2. Relacja z Issue — opcjonalna

PR może istnieć bez powiązanego Issue. Brak Issue nie blokuje utworzenia, przeglądu, akceptacji ani scalenia PR.

Gdy Issue istnieje:
- `Closes #NNN` — gdy scalenie PR ma automatycznie zamknąć Issue;
- `Refs #NNN` — gdy PR jest powiązany, ale nie powinien zamknąć Issue;
- można wskazać wiele odnośników, jeśli zakres rzeczywiście ich dotyczy.

Gdy Issue nie istnieje:
- pozostaw sekcję powiązań jako `Brak`;
- krótkie uzasadnienie jest zalecane, ale nieobowiązkowe;
- nie twórz sztucznego Issue wyłącznie dla formalnego powiązania.

### 3.3. FEATURE FREEZE i uprawnienia

FEATURE FREEZE obowiązuje zgodnie z [AGENTS.md](../../AGENTS.md) i [STATUS_PROJEKTU.md](../../STATUS_PROJEKTU.md). W czasie freeze:
- dozwolone są wyłącznie zakresy `fix/*`, `test/*` i `docs/*` zgodne z aktywnymi ograniczeniami;
- nowa funkcjonalność nie może zostać przemycona jako refaktoryzacja lub utrzymanie;
- zmiany workflow, triggerów, jobów, uprawnień CI i zasad deployu wymagają odrębnej autoryzacji poziomu B;
- deploy, SSH, operacje produkcyjne i modyfikacje produkcyjnych baz wymagają odrębnego, jednoznacznego polecenia operatora;
- PR nie nadaje dodatkowych uprawnień, a jego scalenie samo w sobie nie jest zgodą na deploy.

## 4. Pull Request Structure — Mission Briefing

Tytuł powinien krótko opisywać rezultat i używać języka polskiego. Prefiks typu `[FIX]`, `[TEST]` lub `[DOCS]` jest opcjonalny. Nie powielaj w tytule wszystkich etykiet.

Opis PR powinien zawierać poniższe sekcje. Dla małych zmian można skrócić szczegóły, ale nie wolno pomijać zakresu, weryfikacji, ryzyka ani zasad bezpieczeństwa.

### Mission Summary
- Cel i powód zmiany.
- Krótki opis rezultatu.
- Powiązane Issue albo jawna informacja, że PR jest samodzielny.

### Changes Manifest
- Lista najważniejszych zmienionych plików/obszarów i uzasadnienie.
- Zmiany świadomie wyłączone z zakresu.

### Technical Details
- Istotne decyzje implementacyjne lub dokumentacyjne.
- Wpływ na kompatybilność, dane, API, UI i integracje.
- Migracje i kolejność operacji, jeśli występują.

### Verification Report
- Testy i kontrole, komendy oraz rzeczywiste wyniki.
- Linki do runów CI i SHA, którego dotyczą.
- Jawna lista kontroli niewykonanych i powodów.
- Nie deklaruj testu jako zaliczonego, jeśli go nie uruchomiono lub nie ma dowodu wyniku.

### Risk Assessment
- Etykieta ryzyka i uzasadnienie.
- Możliwe skutki uboczne oraz ograniczenia.
- Nieweryfikowane założenia i pozostałe ryzyka.

### Security Check
- Potwierdzenie, że diff nie zawiera sekretów ani danych runtime.
- Wpływ na granice zaufania, walidację, autoryzację i zależności.
- Oznaczenie `security-sensitive`, jeśli dotyczy.

### Rules of Engagement
- Potwierdzenie zgodności z FEATURE FREEZE.
- Wymagane zgody i operacje wyłączone z zakresu.
- Jawne potwierdzenie, że nie wykonano nieautoryzowanego deployu, SSH ani operacji produkcyjnych.

### Deployment Impact
- `Brak` dla zmian bez wpływu na wdrożenie.
- W przeciwnym razie opisz wymagane kroki i zależności. Nie traktuj opisu jako autoryzacji deployu.

### Rollback Plan
- Sposób wycofania zmiany lub przywrócenia poprzedniego zachowania.
- Dla zmian czysto dokumentacyjnych wystarczy `Revert commit / PR`.
- Dla migracji danych opisz bezpieczną ścieżkę kompatybilności i ograniczenia rollbacku. Nie zakładaj, że odwrócenie migracji jest bezstratne.

### Acceptance Checklist
- [ ] Zakres diffu odpowiada celowi PR.
- [ ] Etykieta typu zmiany i ryzyka są przypisane.
- [ ] Powiązane Issue wskazano albo jawnie oznaczono jako brak.
- [ ] Wymagane testy i kontrole wykonano na aktualnym HEAD.
- [ ] Review i wymagane status checks są zakończone.
- [ ] Dokumentacja i odnośniki są zsynchronizowane.
- [ ] Nie wykonano operacji poza autoryzowanym zakresem.

## 5. Review and Merge Protocol

- Autor sprawdza diff, listę plików, sekrety, zakres i etykiety przed oznaczeniem PR jako gotowego do review.
- Recenzent ocenia poprawność, regresje, bezpieczeństwo, testy, zgodność z Issue (jeśli istnieje) i jakość dokumentacji.
- Wszystkie wymagane uwagi muszą zostać rozstrzygnięte. Nierozwiązane wątki blokujące pozostają jawne.
- Review i CI muszą dotyczyć aktualnego SHA PR. Nowy commit może wymagać ponownego review lub CI zgodnie z regułami repo.
- Merge wykonuje wyłącznie uprawniony operator po spełnieniu kryteriów i wymaganych zgodach. Brak blokującego CI nie jest sam w sobie zgodą na merge.
- Nie zmieniaj reguł branch protection ani workflow w ramach zwykłego PR dokumentacyjnego.

## 6. Mission Success Criteria — odbiór PR

PR jest gotowy do odbioru, gdy:
1. zakres zmian jest zgodny z opisem i dozwolony przez FEATURE FREEZE;
2. dokładnie jedna etykieta rodzaju zmiany i dokładnie jedna etykieta ryzyka są przypisane;
3. relacja z Issue jest opisana, ale może mieć wartość `Brak`;
4. wymagane testy, kontrole i review zakończyły się powodzeniem na aktualnym SHA;
5. ryzyka, ograniczenia i rollback są opisane adekwatnie do zmiany;
6. dokumentacja i linki są poprawne;
7. nie wykonano operacji wykraczających poza autoryzowany zakres.

## 7. After-Action Report

Po scaleniu zachowaj zwięzły ślad: wynik odbioru, merge commit, istotne ograniczenia i wymagane działania następcze. Nie deklaruj deployu ani zmiany stanu produkcji bez niezależnego potwierdzenia.
