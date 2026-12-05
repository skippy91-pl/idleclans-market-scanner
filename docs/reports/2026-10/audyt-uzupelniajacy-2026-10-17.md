> **Status:** HISTORYCZNY  
> **Ostatnia merytoryczna zmiana:** 2026-10-17  
> Raport lub artefakt historyczny; opisuje wyłącznie wskazany okres i nie jest źródłem bieżącego statusu projektu. Bieżący stan: [STATUS_PROJEKTU.md](../../../STATUS_PROJEKTU.md).

# Uzupełnienie audytu produkcji: plik stanu skanera

**Data:** 2026-10-17  
**Zakres:** wyłącznie odczyt audytowy i udokumentowanie decyzji właściciela. Nie jest to zgoda na wdrożenie ani zmiany innych elementów produkcji.

## Ustalenia

- Aktywny skaner to `[ścieżka serwera pominięta]`.
- Kod aktywnego skanera ustawia `STATE_FILE = PROJECT_DIR / "scanner_state.json"`, więc używany plik stanu znajduje się w katalogu projektu: `[ścieżka serwera pominięta]`.
- Cron skanera uruchamia skrypt z katalogu projektu o 09:30, 12:30, 15:30, 18:30 i 21:30.
- W audycie wykryto również osobny plik `[ścieżka serwera pominięta]`. Miał rozmiar 245 bajtów, modyfikację 2026-10-16 18:30:03 +0200 i SHA-256 `[historyczny skrót SHA-256 pominięty]`.
- Oba pliki stanu miały różne rozmiary, sumy kontrolne i zestawy kluczy. Nie były identycznymi kopiami.
- W przeszukanych aktywnych skryptach i konfiguracji nie znaleziono odwołania do zewnętrznej ścieżki. Dopasowania do względnej nazwy `scanner_state.json` znalezione w kopiach backupów nie dowodzą aktywnego użycia.
- Audyt nie wykazał dopasowanych usług/timerów systemd ani procesów skanera w chwili pomiaru. To obserwacja punktowa, a nie dowód braku wszelkich możliwych odwołań.

## Decyzja i wykonanie

Właściciel jawnie zdecydował o usunięciu zewnętrznego pliku `[ścieżka serwera pominięta]`.

Przed usunięciem potwierdzono, że SHA-256 pliku nadal odpowiadała wartości z audytu. Następnie właściciel wykonał na VPS:

```bash
rm -- [ścieżka serwera pominięta]
```

Kontrola po operacji zwróciła:

```
OK: PLIK USUNIETY
```

Plik `[ścieżka serwera pominięta]` pozostawiono bez zmian. Nie zmieniano kodu skanera, crona, bazy SQLite ani konfiguracji wdrożenia.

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
