# Uzupełnienie audytu produkcji: plik stanu skanera

**Data:** 2026-10-17  
**Zakres:** wyłącznie odczyt audytowy i udokumentowanie decyzji właściciela. Nie jest to zgoda na wdrożenie ani zmiany innych elementów produkcji.

## Ustalenia

- Aktywny skaner to `/home/ubuntu/my_project/market_scanner.py`.
- Kod aktywnego skanera ustawia `STATE_FILE = PROJECT_DIR / "scanner_state.json"`, więc używany plik stanu znajduje się w katalogu projektu: `/home/ubuntu/my_project/scanner_state.json`.
- Cron skanera uruchamia skrypt z katalogu projektu o 09:30, 12:30, 15:30, 18:30 i 21:30.
- W audycie wykryto również osobny plik `/home/ubuntu/scanner_state.json`. Miał rozmiar 245 bajtów, modyfikację 2026-10-16 18:30:03 +0200 i SHA-256 `3256d78d75c47342f11b77f39bbc8bf7d2cfd64cba151a6bb9e3ec6ec6af9d9d`.
- Oba pliki stanu miały różne rozmiary, sumy kontrolne i zestawy kluczy. Nie były identycznymi kopiami.
- W przeszukanych aktywnych skryptach i konfiguracji nie znaleziono odwołania do zewnętrznej ścieżki. Dopasowania do względnej nazwy `scanner_state.json` znalezione w kopiach backupów nie dowodzą aktywnego użycia.
- Audyt nie wykazał dopasowanych usług/timerów systemd ani procesów skanera w chwili pomiaru. To obserwacja punktowa, a nie dowód braku wszelkich możliwych odwołań.

## Decyzja i wykonanie

Właściciel jawnie zdecydował o usunięciu zewnętrznego pliku `/home/ubuntu/scanner_state.json`.

Przed usunięciem potwierdzono, że SHA-256 pliku nadal odpowiadała wartości z audytu. Następnie właściciel wykonał na VPS:

```bash
rm -- /home/ubuntu/scanner_state.json
```

Kontrola po operacji zwróciła:

```
OK: PLIK USUNIETY
```

Plik `/home/ubuntu/my_project/scanner_state.json` pozostawiono bez zmian. Nie zmieniano kodu skanera, crona, bazy SQLite ani konfiguracji wdrożenia.

## GitHub i przyszłe wdrożenia

- Na domyślnej gałęzi `main` plik `scanner_state.json` nie istnieje; próba pobrania go przez GitHub Contents API zwróciła `404 Not Found`.
- `.gitignore` zawiera wpisy `scanner_state.json` i `scanner_state.json.tmp`.
- Wyszukiwanie kodu w repozytorium nie zwróciło wyników dla `scanner_state.json`.
- Na podstawie aktualnej zawartości `main` nie ma pliku, który deploy mógłby przywrócić bezpośrednio z tej gałęzi. Nie przeprowadzono pełnego audytu wszystkich historycznych commitów ani każdej możliwej ścieżki kopiowania w skrypcie wdrożeniowym, więc nie należy twierdzić, że wykluczono wszystkie scenariusze odtworzenia pliku.

## Status i ograniczenia

- **Zewnętrzny plik stanu:** usunięty na VPS, zgodnie z decyzją właściciela.
- **Aktywny plik stanu w katalogu projektu:** zachowany.
- **Kod, baza danych, cron i wdrożenie:** bez zmian w ramach tej operacji.
- **Pochodzenie zewnętrznego pliku:** nieustalone.
- **Testy izolacji:** nadal do audytu. Należy potwierdzić, że testy/replay używają tymczasowej bazy, nie wykonują prawdziwych wywołań API i nie wysyłają webhooków Discorda.

Ten dokument zapisuje wynik i granice audytu. Sam w sobie nie autoryzuje merge ani wdrożenia produkcyjnego.
