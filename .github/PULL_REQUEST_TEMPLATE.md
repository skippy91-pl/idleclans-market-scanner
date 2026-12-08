---
name: "Mission Briefing — Pull Request"
about: "Opisz zmianę, ryzyko i weryfikację zgodnie z Fleet Operations Protocol."
title: ""
assignees: ""
---

## Mission Summary

**Cel i powód zmiany:**

**Rezultat:**

**Powiązane Issue:** Brak / `Refs #...` / `Closes #...`

**Uzasadnienie braku powiązania (opcjonalnie):**

## Changes Manifest

- `path/to/file` — opis zmiany i powód
- 

**Poza zakresem:**

## Technical Details

**Decyzje techniczne / dokumentacyjne:**

**Wpływ na API, UI, dane, kompatybilność lub integracje:**

**Migracje / kolejność operacji:**

## Verification Report

**Zweryfikowany SHA:**

**Wykonane testy i kontrole:**
- [ ] Testy jednostkowe / regresyjne
- [ ] Ruff / mypy / vulture / xenon (jeśli dotyczy)
- [ ] Pozostałe kontrole właściwe dla zakresu

**Wyniki i linki do CI:**

**Niewykonane kontrole i powód:**

## Risk Assessment

**Poziom ryzyka i uzasadnienie:**

**Możliwe skutki uboczne:**

**Ryzyka / założenia nieweryfikowane:**

## Security Check

- [ ] Diff nie zawiera sekretów, tokenów, webhooków ani danych runtime.
- [ ] Oceniono wpływ na walidację, autoryzację i granice zaufania.
- [ ] Zależności i ich wpływ oceniono, jeśli zostały zmienione.

## Rules of Engagement

- [ ] Zakres jest zgodny z aktywnym FEATURE FREEZE.
- [ ] Nie zmieniono workflow, triggerów, jobów, uprawnień CI ani deployu bez osobnej autoryzacji poziomu B.
- [ ] Nie wykonano nieautoryzowanego deployu, SSH ani operacji na produkcyjnych danych.

**Wymagane zgody / ograniczenia:**

## Deployment Impact

Brak / opis wpływu i wymaganych, osobno autoryzowanych działań:

## Rollback Plan

Sposób wycofania zmiany lub przywrócenia poprzedniego zachowania:

## Acceptance Checklist

- [ ] Diff odpowiada celowi PR i nie zawiera niezamierzonych plików.
- [ ] Przypisano dokładnie jedną etykietę typu `pr-*`.
- [ ] Przypisano dokładnie jedną etykietę ryzyka `risk-*`.
- [ ] Dodano tylko uzasadnione etykiety wpływu specjalnego.
- [ ] Issue wskazano albo jawnie oznaczono jako brak.
- [ ] Testy, review i wymagane status checks dotyczą aktualnego SHA.
- [ ] Pozostałe ryzyka i ograniczenia są opisane.

Pełne definicje etykiet i procedury znajdują się w [GitHub Pull Request Management](https://github.com/skippy91-pl/idleclans-market-scanner/blob/main/docs/specs/github-pull-request-management.md).
