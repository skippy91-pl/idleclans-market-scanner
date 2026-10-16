# IdleClans Market Scanner

Prywatny skaner rynku Idle Clans. Analizuje ceny, wolumen i historię rynku, szacuje zysk po podatku i wysyła najlepsze okazje na Discorda. Opcjonalnie wysyła sygnał PUSH do Uptime Kuma.

## Wymagania

- Python 3.10 lub nowszy
- Dostęp sieciowy do API Idle Clans
- Opcjonalnie webhook Discorda i URL PUSH Uptime Kuma

## Uruchomienie lokalne

1. Utwórz środowisko wirtualne:

   ```bash
   python -m venv .venv
   ```

2. Aktywuj je:

   - Linux/macOS: `source .venv/bin/activate`
   - Windows PowerShell: `.venv\\Scripts\\Activate.ps1`

3. Zainstaluj zależności:

   ```bash
   python -m pip install -r requirements.txt
   ```

4. Skopiuj `.env.example` do `.env` i uzupełnij tylko te wartości, których używasz.
5. Uruchom skaner:

   ```bash
   python market_scanner.py
   ```

## Konfiguracja

| Zmienna | Domyślna wartość | Znaczenie |
|---|---:|---|
| `DISCORD_WEBHOOK_URL` | brak | Webhook Discorda; bez niego skaner kończy działanie |
| `UPTIME_KUMA_MARKET_SCANNER_PUSH_URL` | brak | Opcjonalny adres PUSH Uptime Kuma |
| `MIN_PROFIT_MARGIN_PCT` | `8.0` | Minimalna marża po podatku (%) |
| `MIN_BUY_PRICE` | `50` | Minimalna cena zakupu |
| `MIN_DAILY_VOLUME` | `10` | Minimalny wolumen dobowy |
| `MEGA_FLIP_MARGIN_PCT` | `20.0` | Próg oznaczenia MEGA FLIP (%) |

## Pliki lokalne i bezpieczeństwo

- `.env` zawiera sekrety i nigdy nie powinien trafiać do repozytorium.
- `scanner_state.json` przechowuje stan poprzedniego skanowania.
- `market_history.db` zawiera lokalną historię cen.
- Powyższe pliki są wykluczone przez `.gitignore`.
- Nie dodawaj kopii bazy, logów, tokenów ani webhooków do GitHuba.
- Nie uruchamiaj skryptu na środowisku produkcyjnym wyłącznie po to, by sprawdzić instalację. Uruchomienie skanera wykonuje zapytania do API, zapisuje lokalną bazę i może wysłać wiadomość na Discorda.

## Testy

Testy jednostkowe nie wywołują API ani webhooków:

```bash
python -m unittest discover -s tests -v
```

Kontrola składni:

```bash
python -m py_compile market_scanner.py
```

## Status projektu

To bezpieczny punkt startowy. Skrypt bazowy został zachowany bez refaktoryzacji funkcjonalnej. Przed większymi zmianami należy dodać testy regresyjne dla kolejnych reguł skanowania i obsługi błędów.
