> **Status:** AKTUALNY  
> **Zakres:** Kanoniczne punkty uruchamiania testów i podział odpowiedzialności runnerów CI.  
> **Ostatnia merytoryczna zmiana:** 2026-12-01  
> **Uwaga:** dokument jest autorytatywny wyłącznie w opisanym zakresie; bieżący status projektu znajduje się w [STATUS_PROJEKTU.md](../../STATUS_PROJEKTU.md).

# Kanoniczne runnery testowe CI

## Cel

Każdy logiczny zestaw regresyjny ma jeden kanoniczny punkt uruchomienia. CI nie uruchamia ponownie tych samych klas `unittest.TestCase` osobno przez `unittest`, `pytest` i Coverage.py ani nie odpala ponownie testów DOM HELM z podprocesów Pythona.

## Mapa zestawów testowych

| Zestaw | Kanoniczny runner w CI | Zakres |
|---|---|---|
| HELM DOM | `node --test tests/helm_vault_chart.test.mjs` | Testy Vault DOM oraz importowane przez entrypoint zestawy Ledger polling i systemd status. |
| Python | `coverage run --branch -m pytest -q` | Wszystkie pliki `tests/test_*.py`, w tym klasy `unittest.TestCase` zbierane przez pytest oraz testy natywne pytest. |
| Branch coverage Market Flipper | Raporty Coverage.py po tym samym przebiegu Python | Raport szczegółowy `crafting_depth.py` oraz twardy próg co najmniej 96% dla `idleclans_market_flipper/*`. |

## Zasady utrzymania

- Nie dodawać osobnego kroku `node --test tests/helm_ledger_polling.test.mjs`: ten plik jest importowany przez `tests/helm_vault_chart.test.mjs`.
- Nie wywoływać zestawów DOM z testów Pythona. Testy DOM są odpowiedzialnością runnera Node.
- Nie uruchamiać oddzielnie `python -m unittest discover` przed `pytest`. Pytest zbiera klasy `unittest.TestCase` razem z testami natywnymi pytest.
- Coverage musi obejmować ten sam kompletny przebieg Python, dlatego uruchomienie pytest odbywa się przez `coverage run --branch -m pytest -q`.
- Raporty coverage, ich zakres oraz próg 96% pozostają bramką CI.
- Nie sumować liczebności z wielu runnerów jako liczby unikalnych scenariuszy. Liczby raportowane przez runner odnoszą się do jego przebiegu i konwencji liczenia.

## Kontrole poza runnerami testowymi

Ruff, mypy, vulture, xenon, pip-audit oraz py_compile pozostają oddzielnymi kontrolami jakości. Ta mapa nie zmienia ich zakresu ani kolejności.

## Zakres zmian związanych z Issue #165

Zmiana konsoliduje uruchamianie testów. Nie usuwa scenariuszy z suite DOM ani Python, nie zmienia reguł triggerów, uprawnień, deployu ani progu coverage.
