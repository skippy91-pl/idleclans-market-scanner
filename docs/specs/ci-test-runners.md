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
| Market Scanner, Trend Analyzer i HELM | Raport i bramka z pełnego Coverage.py JSON po tym samym przebiegu Python | Oddzielne statement/branch/combined coverage; niezależne progi combined: 81,4%, 70,5% i 79,2%. |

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

### Market Scanner, Trend Analyzer i HELM

Wszystkie trzy obszary są mierzone w tym samym pełnym przebiegu `coverage run --branch -m pytest -q`. Workflow generuje pełny raport JSON i przekazuje go do `tools/check_area_coverage.py`. Agregacja obejmuje wyłącznie wymienione moduły produkcyjne; testy i pozostałe pliki pomocnicze nie wchodzą do mianowników.

Baseline zmierzono na kodzie produkcyjnym `main` SHA `9558920956f84be95f29f3e1f7e5849a3485131e` w PR #218, workflow run #1219 (HEAD `11119e821d75c126cbc86818c082d250f2e42752`). PR nie zmieniał modułów produkcyjnych.

| Obszar | Combined baseline | Statement | Branch | Gałęzie pokryte | Brakujące gałęzie | Częściowe gałęzie | Próg combined |
|---|---:|---:|---:|---:|---:|---:|---:|
| Market Scanner | 83,42% | 86,75% | 74,34% | 113/152 | 39 | 23 | **81,4%** |
| Trend Analyzer | 72,52% | 75,44% | 64,52% | 120/186 | 66 | 38 | **70,5%** |
| HELM | 81,21% | 84,33% | 70,92% | 434/612 | 178 | 146 | **79,2%** |

Próg każdego obszaru to jego zmierzony combined baseline minus 2,0 punktu procentowego, zaokrąglony w dół do 0,1 pp. Margines ogranicza ryzyko przypadkowej, niewielkiej zmiany mianownika; nie kopiuje progu Flipper i nie stanowi celu jakościowego. Jest to dolna granica regresji, nie zachęta do obniżania obecnego wyniku.

Statement i branch coverage są publikowane niezależnie. Egzekwowana jest osobna bramka combined dla każdego obszaru. Testy regresyjne potwierdzają, że każdy obszar niezależnie blokuje wynik poniżej swojego progu oraz akceptuje wynik dokładnie na granicy.


## Zasady utrzymania

- Nie dodawać osobnego kroku `node --test tests/helm_ledger_polling.test.mjs`: ten plik jest importowany przez `tests/helm_vault_chart.test.mjs`.
- Nie wywoływać zestawów DOM z testów Pythona. Testy DOM są odpowiedzialnością runnera Node.
- Nie uruchamiać oddzielnie `python -m unittest discover` przed `pytest`. Pytest zbiera klasy `unittest.TestCase` razem z testami natywnymi pytest.
- Coverage musi obejmować ten sam kompletny przebieg Python, dlatego uruchomienie pytest odbywa się przez `coverage run --branch -m pytest -q`.
- Niezależne bramki coverage obejmują branch coverage co najmniej 93% oraz combined coverage co najmniej 96%; oba wyniki są oceniane w tym samym przebiegu CI. Dodatkowo combined coverage jest egzekwowane oddzielnie: Market Scanner ≥81,4%, Trend Analyzer ≥70,5% i HELM ≥79,2%.
- Nie sumować liczebności z wielu runnerów jako liczby unikalnych scenariuszy. Liczby raportowane przez runner odnoszą się do jego przebiegu i konwencji liczenia.

## Kontrole poza runnerami testowymi

Ruff, mypy, vulture, xenon, pip-audit oraz py_compile pozostają oddzielnymi kontrolami jakości. Ta mapa nie zmienia ich zakresu ani kolejności.

## Zakres zmian związanych z Issue #162

Zmiana dodaje niezależny raport statement/branch coverage oraz bramkę branch coverage opartą na zmierzonym baseline. Nie zmienia runnerów, triggerów, uprawnień ani deployu; dotychczasowy próg 96% combined coverage pozostaje aktywny.
