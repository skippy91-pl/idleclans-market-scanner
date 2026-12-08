> **Status:** AKTUALNY  
> **Zakres:** Kanoniczne punkty uruchamiania testów i podział odpowiedzialności runnerów CI.  
> **Ostatnia merytoryczna zmiana:** 2026-12-08  
> **Uwaga:** dokument jest autorytatywny wyłącznie w opisanym zakresie; bieżący status projektu znajduje się w [STATUS_PROJEKTU.md](../../STATUS_PROJEKTU.md).

# Kanoniczne runnery testowe CI

## Cel

Każdy logiczny zestaw regresyjny ma jeden kanoniczny punkt uruchomienia. CI nie uruchamia ponownie tych samych klas `unittest.TestCase` osobno przez `unittest`, `pytest` i Coverage.py ani nie odpala ponownie testów DOM HELM z podprocesów Pythona.

## Mapa zestawów testowych

| Zestaw | Kanoniczny runner w CI | Zakres |
|---|---|---|
| HELM DOM | `node --test tests/helm_vault_chart.test.mjs` | Testy Vault DOM oraz importowane przez entrypoint zestawy Ledger polling i systemd status. |
| Python | `coverage run --branch -m pytest -q` | Wszystkie pliki `tests/test_*.py`, w tym klasy `unittest.TestCase` zbierane przez pytest oraz testy natywne pytest. |
| HELM real browsers | Ten sam `coverage run --branch -m pytest -q` | `tests/test_helm_browser.py` uruchamia rzeczywiste Chromium, Firefox i WebKit na lokalnym fixture; API jest przechwytywane, a geometria, hit-test, nawigacja, combobox, fokus i drafty podczas pollingu są sprawdzane bez usług zewnętrznych. |
| Statement i branch coverage Market Flipper | Raport Coverage.py JSON po tym samym przebiegu Python | Niezależne procenty statement i branch coverage, liczba brakujących i częściowo pokrytych gałęzi; osobny próg branch coverage 93%. |

## HELM — rzeczywiste silniki przeglądarek

- Testy przeglądarkowe są częścią jednego kanonicznego przebiegu `coverage run --branch -m pytest -q`; nie uruchamiaj ich ponownie osobnym poleceniem pytest.
- Test-only zależność Playwright jest przypięta w `requirements-test.txt`, który rozszerza `requirements.txt`. Nie instaluj Playwright w środowisku produkcyjnym.
- CI instaluje silniki poleceniem `python -m playwright install --with-deps chromium firefox webkit` przed testami.
- `tests/test_helm_browser.py` serwuje wyłącznie lokalny dokument HELM i przechwytuje wszystkie żądania `/api/*` przez fixture. Każde żądanie poza lokalny host jest blokowane i raportowane jako błąd testu.
- Przy awarii test zapisuje screenshot, trace Playwright i raport JSON do `artifacts/helm-browser/`; workflow publikuje je jako artefakt diagnostyczny. Katalog jest ignorowany przez Git.
- Testy weryfikują zachowanie DOM w rzeczywistych silnikach, ale nie zastępują ręcznych testów na fizycznych urządzeniach, TalkBack ani innych natywnych czytnikach ekranu.

## Niezależna polityka coverage

CI uruchamia jeden pełny przebieg `coverage run --branch -m pytest -q`. Z tego samego pomiaru generowany jest raport JSON ograniczony do `idleclans_market_flipper/*`; nie uruchamiamy testów ponownie dla poszczególnych metryk.

- **Statement coverage:** procent pokrytych instrukcji (`covered_lines / num_statements`), raportowany niezależnie.
- **Branch coverage:** procent pokrytych gałęzi (`covered_branches / num_branches`), raportowany niezależnie.
- **Brakujące gałęzie:** liczba niepokrytych wyjść gałęzi.
- **Częściowo pokryte gałęzie:** liczba instrukcji rozgałęziających, dla których nie wykonano wszystkich wyjść.
- **Combined coverage:** dotychczasowy próg co najmniej **96%** pozostaje niezależną, obowiązującą bramką.

### Baseline i próg branch coverage

Pomiar baseline wykonany na kodzie pakietu z `main` SHA `32ca26918e87bdb7fcd4b092bd557b1e7d241996` w przebiegu CI PR #211:

| Metryka | Baseline |
|---|---:|
| Statement coverage | 97,68% |
| Branch coverage | 94,15% (1610/1710) |
| Brakujące gałęzie | 100 |
| Częściowo pokryte gałęzie | 94 |
| Combined coverage | 97% |

Niezależna bramka branch coverage wynosi **93,00%**. To 1,15 punktu procentowego poniżej zmierzonego baseline, co daje ograniczony margines na zmiany struktury kodu bez akceptowania istotnej regresji. Próg jest egzekwowany przez `tools/check_branch_coverage.py` na podstawie pól Coverage.py JSON. Test regresyjny potwierdza niezerowy kod wyjścia dla wyniku poniżej progu oraz sukces na granicy 93,00%.

Statement coverage jest raportowany osobno, ale nie otrzymuje nowego progu; istniejąca bramka 96% combined coverage pozostaje aktywna i nie jest zastępowana przez próg branch coverage.

## Zasady utrzymania

- Nie dodawać osobnego kroku `node --test tests/helm_ledger_polling.test.mjs`: ten plik jest importowany przez `tests/helm_vault_chart.test.mjs`.
- Nie wywoływać zestawów DOM z testów Pythona. Testy DOM są odpowiedzialnością runnera Node.
- Nie uruchamiać oddzielnie `python -m unittest discover` przed `pytest`. Pytest zbiera klasy `unittest.TestCase` razem z testami natywnymi pytest.
- Coverage musi obejmować ten sam kompletny przebieg Python, dlatego uruchomienie pytest odbywa się przez `coverage run --branch -m pytest -q`.
- Niezależne bramki coverage obejmują branch coverage co najmniej 93% oraz combined coverage co najmniej 96%; oba wyniki są oceniane w tym samym przebiegu CI.
- Nie sumować liczebności z wielu runnerów jako liczby unikalnych scenariuszy. Liczby raportowane przez runner odnoszą się do jego przebiegu i konwencji liczenia.

## Kontrole poza runnerami testowymi

Ruff, mypy, vulture, xenon, pip-audit oraz py_compile pozostają oddzielnymi kontrolami jakości. Ta mapa nie zmienia ich zakresu ani kolejności.

## Zakres zmian związanych z Issue #162

Zmiana dodaje niezależny raport statement/branch coverage oraz bramkę branch coverage opartą na zmierzonym baseline. Nie zmienia runnerów, triggerów, uprawnień ani deployu; dotychczasowy próg 96% combined coverage pozostaje aktywny.
