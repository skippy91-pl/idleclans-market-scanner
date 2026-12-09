> **Status:** AKTUALNY
> **Zakres:** Kanoniczne punkty uruchamiania testów, kontroli jakości i podział odpowiedzialności runnerów CI.
> **Ostatnia merytoryczna zmiana:** 2026-12-09
> **Uwaga:** dokument opisuje kontrakt runnerów. Bieżący stan projektu znajduje się w [STATUS_PROJEKTU.md](../../STATUS_PROJEKTU.md).

# Kanoniczne runnery testowe CI

## Cel

Każdy logiczny zestaw regresyjny ma jeden kanoniczny punkt uruchomienia. CI nie uruchamia ponownie tych samych klas `unittest.TestCase` osobno przez `unittest`, `pytest` i Coverage.py. Testy izolacji uruchamiają kontrolowane scenariusze podprocesowe, a testy przeglądarkowe są odseparowane od pomiaru coverage modułów Python.

## Mapa jobów

| Job | Kanoniczny runner | Zakres |
|---|---|---|
| `quality` | Ruff, mypy, vulture, xenon, pip-audit, Node `node --test tests/helm_vault_chart.test.mjs`, `py_compile` | Kontrole statyczne, audyt zależności, HELM DOM i składnia modułów produkcyjnych. |
| `test` | `pytest -n 2 --dist=loadfile --cov --cov-branch -q --durations=20` | Główny zestaw Python oraz wszystkie pięć bramek coverage z jednego pomiaru scalonego z dwóch workerów. Pomija wyłącznie dwa pliki browser i test-orchestrator izolacji. |
| `browser-tests` | `pytest -q tests/test_helm_browser.py tests/test_helm_touch_targets.py` | Rzeczywiste Chromium, Firefox i WebKit; touch-target harness uruchamia dodatkowo Chromium z CDP. |
| `helm-isolation` | `pytest -q tests/test_helm_test_environment_isolation.py` | Oba scenariusze izolacji HELM: UTC z normalną kolejnością oraz America/Los_Angeles z odwróconą kolejnością kolekcji i innym working directory. |

Wszystkie cztery joby są niezależne i uruchamiają się równolegle. Joby SSH, audytów produkcyjnych, deployu i instalacji narzędzia HELM wymagają sukcesu wszystkich czterech jobów. Ich dotychczasowe warunki uruchomienia i potwierdzenia pozostają bez zmian.

## HELM — rzeczywiste silniki przeglądarek

- Testy przeglądarkowe nie są częścią głównego przebiegu coverage Python i nie są uruchamiane ponownie przez inne joby.
- Test-only zależność Playwright jest przypięta w `requirements-test.txt`; Playwright nie jest instalowany w środowisku produkcyjnym.
- Job browser instaluje i zachowuje wszystkie trzy silniki: `chromium`, `firefox` i `webkit`.
- Cache `~/.cache/ms-playwright` jest kluczowany przez system operacyjny, wersję Playwright oraz hashe `requirements.txt`, `requirements-test.txt`, `requirements-offline.txt` i `pyproject.toml`.
- Touch-target harness wskazuje bezpośrednio executable Chromium z instalacji Playwright przez `CHROME_BIN`. Uruchomienie CDP oczekuje na rzeczywistą gotowość endpointu HTTP/WebSocket, a nie tylko na utworzenie pliku `DevToolsActivePort`.
- `tests/test_helm_browser.py` serwuje lokalny dokument HELM i przechwytuje wszystkie żądania `/api/*` przez fixture. Żądania poza lokalny host są blokowane i raportowane jako błąd testu.
- Przy awarii testy zapisują screenshot, trace Playwright i raport JSON do `artifacts/helm-browser/`; workflow publikuje je jako artefakt diagnostyczny.
- Testy nie zastępują ręcznych testów na fizycznych urządzeniach, TalkBack ani innych natywnych czytnikach ekranu.

## HELM — izolacja środowiska

`tests/test_helm_test_environment_isolation.py` jest osobnym jobem, ponieważ sam test uruchamia pełne podzestawy HELM w podprocesach. Zachowuje dwa scenariusze akceptacyjne:

1. `TZ=UTC`, kanoniczna kolejność modułów i osobny tymczasowy working directory.
2. `TZ=America/Los_Angeles`, odwrócona kolejność modułów i odwrócona kolejność kolekcji pytest.

Oba scenariusze uruchamiają podzestawy z ostrzeżeniami traktowanymi jako błędy. Test orchestratora jest wyłączony z głównego zestawu, ale moduły HELM nadal są normalnie testowane w głównym przebiegu Python.

## Niezależna polityka coverage

Główny job wykonuje jeden pełny przebieg testów Python przez `pytest-xdist` z dwoma workerami (`-n 2`) i dystrybucją `loadfile`. Wszystkie testy z jednego pliku pozostają w jednym workerze, co ogranicza ryzyko kolizji zasobów i zachowuje lokalną kolejność testów. `pytest-cov` zbiera i scala pomiary workerów przed oceną bramek. Jawny zakres źródeł Coverage.py znajduje się w `[tool.coverage.run]` w `pyproject.toml`:

- `idleclans_market_flipper`
- `market_scanner`
- `analyze_market_trends`
- `tools.helm_dashboard`
- `tools.helm_dashboard_storage`
- `tools.helm_dashboard_server`
- `tools.helm_inventory`

Z tego samego pomiaru generowane są raporty JSON dla Flippera oraz wszystkich trzech obszarów. `pytest-cov` automatycznie scala dane workerów xdist przed wygenerowaniem raportów; nie uruchamiamy testów ponownie dla poszczególnych metryk.

### Market Flipper

- **Statement coverage:** procent pokrytych instrukcji.
- **Branch coverage:** procent pokrytych gałęzi.
- **Brakujące gałęzie:** liczba niepokrytych wyjść gałęzi.
- **Częściowo pokryte gałęzie:** liczba instrukcji rozgałęziających, dla których nie wykonano wszystkich wyjść.
- **Combined coverage:** dotychczasowy próg co najmniej **96%** pozostaje niezależną bramką.
- Niezależny próg branch coverage wynosi **93,00%**.

Pomiar baseline na kodzie pakietu z `main` SHA `32ca26918e87bdb7fcd4b092bd557b1e7d241996`, CI PR #211:

| Metryka | Baseline |
|---|---:|
| Statement coverage | 97,68% |
| Branch coverage | 94,15% (1610/1710) |
| Brakujące gałęzie | 100 |
| Częściowo pokryte gałęzie | 94 |
| Combined coverage | 97% |

### Market Scanner, Trend Analyzer i HELM

Wszystkie trzy obszary są mierzone w tym samym raporcie Coverage.py JSON. Agregacja obejmuje wyłącznie wymienione moduły produkcyjne; testy i pozostałe pliki pomocnicze nie wchodzą do mianowników.

Baseline zmierzono na kodzie produkcyjnym `main` SHA `9558920956f84be95f29f3e1f7e5849a3485131e`, PR #218, workflow run #1219:

| Obszar | Combined baseline | Statement | Branch | Gałęzie pokryte | Brakujące gałęzie | Częściowe gałęzie | Próg combined |
|---|---:|---:|---:|---:|---:|---:|---:|
| Market Scanner | 83,42% | 86,75% | 74,34% | 113/152 | 39 | 23 | **81,4%** |
| Trend Analyzer | 72,52% | 75,44% | 64,52% | 120/186 | 66 | 38 | **70,5%** |
| HELM | 81,21% | 84,33% | 70,92% | 434/612 | 178 | 146 | **79,2%** |

Próg każdego obszaru to jego zmierzony combined baseline minus 2,0 punktu procentowego, zaokrąglony w dół do 0,1 pp. Jest to dolna granica regresji, nie cel jakościowy. Statement i branch coverage są publikowane niezależnie; egzekwowana jest osobna bramka combined dla każdego obszaru.

### Kryterium zachowania baseline

Jawny zakres `source` nie może zmienić wyników żadnej z pięciu bramek. Porównanie jest akceptowane wyłącznie po wygenerowaniu raportów z pełnego przebiegu CI na tym samym SHA. W razie różnicy wyników nie obniżać progów ani nie maskować brakujących modułów; ustalić różnicę mianownika i poprawić zakres pomiaru.

## Cache i zależności

- Każdy job Python używa `actions/setup-python` z `cache-dependency-path` obejmującym cztery manifesty: `requirements.txt`, `requirements-test.txt`, `requirements-offline.txt`, `pyproject.toml`.
- Job browser cache'uje `~/.cache/ms-playwright` według OS, Playwright 1.65.3 i hashy tych samych manifestów.
- `pip-audit` audytuje oba manifesty zależności: `requirements-test.txt` i `requirements-offline.txt`. Pierwszy zawiera zależności produkcyjne przez `-r requirements.txt`.

## Zasady utrzymania

- Nie dodawać osobnego kroku `node --test tests/helm_ledger_polling.test.mjs`: ten plik jest importowany przez `tests/helm_vault_chart.test.mjs`.
- Nie uruchamiać oddzielnie `python -m unittest discover` przed `pytest`. Pytest zbiera klasy `unittest.TestCase` razem z testami natywnymi pytest.
- Nie uruchamiać testów przeglądarkowych ani testu-orchestratora izolacji ponownie w głównym przebiegu Python.
- Coverage musi obejmować wszystkie moduły z jawnego zakresu źródeł w jednym przebiegu. Nie dzielić coverage na niezależne raporty testowe ani nie sumować ręcznie wyników workerów.
- Niezależne bramki coverage obejmują branch coverage co najmniej 93%, combined coverage co najmniej 96% dla Flippera oraz combined coverage co najmniej 81,4%, 70,5% i 79,2% dla pozostałych obszarów.
- `pytest --durations=20` publikuje profil 20 najwolniejszych testów Python w logu CI.
- Równoległość `pytest-xdist` jest osobnym etapem optymalizacji po potwierdzeniu stabilności rozdzielonych runnerów i nie może zmienić wyników coverage ani izolacji zasobów.

## Kontrole poza runnerami testowymi

Ruff, Ruff security/simplification, mypy, vulture, xenon, pip-audit, Node HELM DOM i py_compile są egzekwowane w jobie `quality`. Nie zmienia to zakresu ani progów istniejących kontroli.
