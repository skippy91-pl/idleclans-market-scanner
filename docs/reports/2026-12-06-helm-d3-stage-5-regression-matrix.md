> **Status:** AKTUALNY
> **Zakres:** Macierz odbioru regresji HELM D3 / Issue #172 — 20 przypadków bazowych i 20 przypadków aneksu.
> **Ostatnia merytoryczna zmiana:** 2026-12-06
> **Weryfikacja:** [GitHub Actions #1091](https://github.com/skippy91-pl/idleclans-market-scanner/actions/runs/47624633680) zakończył się SUCCESS dla HEAD `bfeda486052e4fc1ec36916deb2415ff24e31aba`, w tym nowej regresji Craftingu.

# HELM D3 — Etap 5: macierz regresji

## Punkt kontrolny

- Repozytorium: `skippy91-pl/idleclans-market-scanner`
- Issue: [#172](https://github.com/skippy91-pl/idleclans-market-scanner/issues/172)
- Stan bazowy przed PR: `d583060fe1b1115b374cccb60ede3187f5be0d70`
- Ostatni CI bazowego `main`: [run #1090](https://github.com/skippy91-pl/idleclans-market-scanner/actions/runs/47623715016) — SUCCESS. Job testowy PASS; joby deploy/SSH/audyt produkcyjny SKIPPED.
- Etap 4: [PR #183](https://github.com/skippy91-pl/idleclans-market-scanner/pull/183) scalony 2026-12-05; audyt Bilby'ego dla HEAD `40e01106344b8d4790742df63eff3c380d22c253` zakończony `PASS_WITH_NOTES`.
- Zakres tego PR: jedna brakująca regresja testowa oraz niniejsza dokumentacja. Bez zmian kodu produkcyjnego, API, schematu, workflow, progów CI ani danych.

## Zasady interpretacji

Każdy przypadek ma wskazany test regresyjny. Nie ma pozycji `NOT APPLICABLE`.

**Uwaga dotycząca pochodzenia listy:** aktualna treść Issue #172 odwołuje się do 20 pierwotnych przypadków w dawnej sekcji 8, ale bieżący opis Issue nie zawiera już tej listy, a dostępna oś czasu GitHub nie udostępnia poprzednich wersji body. Dlatego pozycje B01–B20 są jawną rekonstrukcją i normalizacją 20 przypadków bazowych z zatwierdzonego kontraktu Etapu 0 ([komentarz #7390422022](https://github.com/skippy91-pl/idleclans-market-scanner/issues/172#issuecomment-7390422022)) oraz planu etapów ([komentarz #7389907323](https://github.com/skippy91-pl/idleclans-market-scanner/issues/172#issuecomment-7389907323)); nie są przedstawiane jako dosłowny odpis historycznej listy. Pozycje A01–A20 odpowiadają 20 punktom aneksu ([komentarz #7413775826](https://github.com/skippy91-pl/idleclans-market-scanner/issues/172#issuecomment-7413775826)).

## A. 20 przypadków bazowych

| ID | Wymaganie / zachowanie | Dowód testowy | Status |
|---|---|---|---|
| B01 | Wersjonowanie HELM jest niezależne od historycznego `PRAGMA user_version`. | [test_new_and_legacy_journal_schema_versions_are_separate](../../tests/test_helm_provenance_migration.py) | COVERED |
| B02 | Pusta baza migruje do HELM v5 bez zmiany wersji starszego dziennika. | [test_empty_database_migrates_to_schema_v5_without_changing_user_version](../../tests/test_helm_flipper_buy_ledger.py) | COVERED |
| B03 | Legacy Flipper bez zdarzeń BUY pozostaje `UNKNOWN`; agregaty nie są dowodem proweniencji. | [test_migration_preserves_legacy_flipper_aggregates_as_unknown](../../tests/test_helm_flipper_buy_ledger.py) | COVERED |
| B04 | Backfill Craftingu wymaga transz, poprawnych wartości i dokładnej zgodności sum; brak dowodu pozostawia UNKNOWN. | [test_legacy_backfill_requires_provenance_evidence_and_exact_sum](../../tests/test_helm_provenance_migration.py) | COVERED |
| B05 | Backfill jest idempotentny i nie nadpisuje już potwierdzonego źródła. | [test_backfill_is_idempotent_and_preserves_existing_source](../../tests/test_helm_provenance_migration.py) | COVERED |
| B06 | Niedozwolone `cost_source`, nieobsługiwana przyszła wersja i wadliwe metadane wersji są odrzucane fail-closed. | [test_unknown_cost_source_is_rejected_by_schema_constraint](../../tests/test_helm_provenance_migration.py); [test_future_helm_schema_version_is_rejected_without_downgrade](../../tests/test_helm_provenance_migration.py); [test_invalid_helm_schema_version_metadata_is_rejected_without_changes](../../tests/test_helm_provenance_migration.py) | COVERED |
| B07 | Migracja zachowuje integralność SQLite i relacje FK. | [test_migration_preserves_foreign_key_and_database_integrity](../../tests/test_helm_provenance_migration.py); [test_migration_is_idempotent_and_keeps_foreign_key_integrity](../../tests/test_helm_flipper_buy_ledger.py) | COVERED |
| B08 | Pojedynczy BUY Flippera dopisuje zdarzenie i aktualizuje agregaty dokładnie. | [test_one_fill_creates_one_event_and_updates_exact_aggregates](../../tests/test_helm_flipper_buy_ledger.py) | COVERED |
| B09 | Wielokrotne fille sumują ilość i koszt dziesiętny bez arytmetyki float. | [test_multiple_fills_sum_quantity_and_decimal_cost_without_float](../../tests/test_helm_flipper_buy_ledger.py) | COVERED |
| B10 | Potwierdzony BUY o koszcie zero jest różny od legacy NULL/0 bez dowodu, które pozostają UNKNOWN. | [test_zero_cost_is_a_known_fill_not_missing_data](../../tests/test_helm_flipper_buy_ledger.py); [test_legacy_zero_and_null_costs_remain_unknown_without_fill_rows](../../tests/test_helm_flipper_buy_ledger.py) | COVERED |
| B11 | Identyczny klucz idempotencji jest bezpiecznym retry, a zmieniony payload powoduje konflikt. | [test_repeated_idempotency_key_with_same_payload_is_a_safe_retry](../../tests/test_helm_flipper_buy_ledger.py); [test_same_idempotency_key_with_different_payload_is_a_conflict](../../tests/test_helm_flipper_buy_ledger.py) | COVERED |
| B12 | Błąd po insercie zdarzenia BUY wycofuje zdarzenie i agregat. | [test_failure_after_event_insert_rolls_back_the_event_and_aggregate](../../tests/test_helm_flipper_buy_ledger.py) | COVERED |
| B13 | Konflikt CAS nie pozostawia dopisanego zdarzenia BUY. | [test_cas_conflict_rolls_back_inserted_event](../../tests/test_helm_flipper_buy_ledger.py) | COVERED |
| B14 | Źródła MANUAL i OBSERVED dają `MIXED`; zakupy Craftingu pozostają transzami składników, nie ledgerem Flippera. | [test_manual_and_observed_events_derive_mixed_provenance](../../tests/test_helm_flipper_buy_ledger.py); [test_crafting_buys_remain_in_component_tranches](../../tests/test_helm_flipper_buy_ledger.py) | COVERED |
| B15 | Zwykły BUY respektuje fazę, limit ilości, walidację danych i chronologię. | [test_invalid_quantity_and_decimal_costs_are_rejected](../../tests/test_helm_flipper_buy_ledger.py); [test_missing_inactive_and_sell_phase_cycles_cannot_receive_new_fills](../../tests/test_helm_flipper_buy_ledger.py); [test_quantity_limit_is_enforced_without_partial_insert](../../tests/test_helm_flipper_buy_ledger.py); [test_fill_chronology_rejects_before_cycle_and_future_timestamps](../../tests/test_helm_flipper_buy_ledger.py) | COVERED |
| B16 | MANUAL_BUY wymaga poprawnych pól i reason, dotyczy wyłącznie Flippera, nie przekracza pozostałej ilości i jest idempotentny. | [test_manual_buy_records_flipper_entry_and_exact_retry](../../tests/test_helm_flipper_buy_ledger.py); [test_manual_buy_rejects_invalid_fields_wrong_scanner_and_overfill](../../tests/test_helm_flipper_buy_ledger.py); [test_database_rejects_manual_event_without_reason](../../tests/test_helm_flipper_buy_ledger.py); [test_manual_buy_api_validates_records_and_retries_idempotently](../../tests/test_helm_dashboard.py) | COVERED |
| B17 | Częściowy reconcile Flippera nie promuje UNKNOWN; kompletne uzgodnienie jest audytowalne, idempotentne i umożliwia close. | [test_flipper_reconcile_partial_remains_unknown_then_finalizes_and_closes](../../tests/test_helm_flipper_buy_ledger.py); [test_flipper_reconcile_conflict_and_incomplete_finalization_roll_back](../../tests/test_helm_flipper_buy_ledger.py) | COVERED |
| B18 | Reconcile Craftingu jest przypisany do składników i nie finalizuje niekompletnego lub niespójnego zestawu. | [test_crafting_reconcile_is_component_scoped_auditable_and_complete_only_when_balanced](../../tests/test_helm_multicomponent.py); [test_crafting_reconcile_rejects_unassigned_component_conflicting_key_and_incomplete_close](../../tests/test_helm_multicomponent.py); [test_crafting_reconcile_rejects_cost_mismatch_after_quantities_are_complete](../../tests/test_helm_multicomponent.py) | COVERED |
| B19 | Close wyprowadza koszt z potwierdzonego BUY ledgeru/transz; UNKNOWN, brak kosztu lub mismatch są odrzucane. | [test_flipper_close_rejects_missing_or_empty_confirmed_ledger](../../tests/test_helm_flipper_buy_ledger.py); [test_crafting_close_cost_uses_tranches_and_rejects_mismatched_aggregate](../../tests/test_helm_flipper_buy_ledger.py); [test_flipper_close_rejects_request_cost_different_from_recorded_buy_fills](../../tests/test_helm_dashboard.py); [test_close_api_rejects_missing_actual_buy_cost](../../tests/test_helm_dashboard.py) | COVERED |
| B20 | Endpoint korekty działa, a legacy edit-closed nie może bezpośrednio zmienić kosztu po korekcie. | [test_cycle_cost_adjustment_endpoint_and_post_adjustment_edit](../../tests/test_helm_dashboard.py); [test_legacy_edit_cannot_rescale_crafting_buy_tranches](../../tests/test_helm_cost_adjustments.py) | COVERED |

## B. 20 przypadków aneksu

| ID | Wymaganie / zachowanie | Dowód testowy | Status |
|---|---|---|---|
| A01 | Powtórzenie identycznego idempotency key/payload nie tworzy drugiej korekty. | [test_flipper_adjustments_are_append_only_idempotent_and_rebuild_metrics](../../tests/test_helm_cost_adjustments.py); [test_manual_buy_records_flipper_entry_and_exact_retry](../../tests/test_helm_flipper_buy_ledger.py) | COVERED |
| A02 | Ten sam klucz z innym payloadem powoduje konflikt, bez drugiego wpisu. | [test_flipper_adjustments_are_append_only_idempotent_and_rebuild_metrics](../../tests/test_helm_cost_adjustments.py); [test_manual_buy_payload_conflict_does_not_append_second_event](../../tests/test_helm_flipper_buy_ledger.py) | COVERED |
| A03 | MANUAL_BUY ponad pozostały limit ilości jest odrzucany. | [test_manual_buy_rejects_invalid_fields_wrong_scanner_and_overfill](../../tests/test_helm_flipper_buy_ledger.py) | COVERED |
| A04 | MANUAL_BUY dla cyklu Crafting jest odrzucany. | [test_manual_buy_rejects_invalid_fields_wrong_scanner_and_overfill](../../tests/test_helm_flipper_buy_ledger.py) | COVERED |
| A05 | Historyczny Flipper można uzgodnić kompletnym zestawem dowodów; źródło przechodzi z UNKNOWN na potwierdzone. | [test_flipper_reconcile_partial_remains_unknown_then_finalizes_and_closes](../../tests/test_helm_flipper_buy_ledger.py); [test_closed_legacy_flipper_cycle_can_reconcile_without_rewriting_pnl](../../tests/test_helm_flipper_buy_ledger.py) | COVERED |
| A06 | Częściowe reconcile nie pozwala zamknąć cyklu. | [test_flipper_reconcile_partial_remains_unknown_then_finalizes_and_closes](../../tests/test_helm_flipper_buy_ledger.py) | COVERED |
| A07 | Reconcile Craftingu zapisuje transze z poprawnym przypisaniem składników. | [test_crafting_reconcile_is_component_scoped_auditable_and_complete_only_when_balanced](../../tests/test_helm_multicomponent.py) | COVERED |
| A08 | Nieprzypisany składnik, konflikt klucza lub przedwczesna finalizacja są odrzucane. | [test_crafting_reconcile_rejects_unassigned_component_conflicting_key_and_incomplete_close](../../tests/test_helm_multicomponent.py) | COVERED |
| A09 | Czas zdarzenia jest rozdzielony od czasu rejestracji. | [test_v4_migration_separates_historical_event_time_from_record_time](../../tests/test_helm_provenance_migration.py); [test_observed_crafting_buy_rejects_invalid_chronology_and_records_both_times](../../tests/test_helm_multicomponent.py) | COVERED |
| A10 | Brak znanego historycznego czasu zakupu pozostaje jawny; czas rejestracji nadal istnieje. | [test_flipper_reconcile_promotes_known_zero_but_preserves_null_before_completion](../../tests/test_helm_flipper_buy_ledger.py); [test_crafting_reconcile_is_component_scoped_auditable_and_complete_only_when_balanced](../../tests/test_helm_multicomponent.py) | COVERED |
| A11 | UNKNOWN bez kompletnego reconcile nie przechodzi close; zamknięty legacy rekord bez actual cost nie może zostać sfinalizowany reconcile. | [test_flipper_close_rejects_missing_or_empty_confirmed_ledger](../../tests/test_helm_flipper_buy_ledger.py); [test_closed_legacy_cycle_without_cost_cannot_be_finalized_by_reconcile](../../tests/test_helm_flipper_buy_ledger.py) | COVERED |
| A12 | Korekta Craftingu nie zmienia źródłowych transz BUY i poprawnie przelicza COGS. | [test_crafting_adjustment_preserves_component_cogs_and_buy_tranches](../../tests/test_helm_cost_adjustments.py) | COVERED |
| A13 | Wielokrotne korekty Craftingu budują ciąg old/new/delta/COGS, odtwarzają efektywny koszt i nie zmieniają transz BUY. | [test_crafting_multiple_adjustments_rebuild_effective_cost_and_preserve_buy_tranches](../../tests/test_helm_cost_adjustments.py) | ADDED IN THIS PR — CI #1091 SUCCESS |
| A14 | Korekta nie może wprowadzić ujemnego kosztu ani ujemnego COGS. | [test_adjustment_validation_and_audit_insert_failure_roll_back](../../tests/test_helm_cost_adjustments.py); [test_crafting_adjustment_preserves_component_cogs_and_buy_tranches](../../tests/test_helm_cost_adjustments.py) | COVERED |
| A15 | Brak reason blokuje korektę. | [test_adjustment_validation_and_audit_insert_failure_roll_back](../../tests/test_helm_cost_adjustments.py) | COVERED |
| A16 | Błąd INSERT wpisu audytowego wycofuje całą korektę oraz projekcję cyklu. | [test_adjustment_validation_and_audit_insert_failure_roll_back](../../tests/test_helm_cost_adjustments.py) | COVERED |
| A17 | Snapshot CAS i rowcount zapobiegają zapisowi na nieaktualnym stanie. | [test_adjustment_write_enforces_snapshot_cas_and_update_rowcount](../../tests/test_helm_cost_adjustments.py); [test_adjustment_expected_state_is_validated_when_replaying_history](../../tests/test_helm_cost_adjustments.py) | COVERED |
| A18 | Migracja v4→v5 może zostać uruchomiona ponownie i nadal chroni append-only ledger. | [test_cost_adjustment_ledger_migrates_from_v4_and_is_append_only](../../tests/test_helm_provenance_migration.py) | COVERED |
| A19 | Legacy `actual_cost_gp=0` przy dodatniej ilości bez dowodu pozostaje UNKNOWN; jawny zero-cost BUY po reconcile zachowuje wartość zero. | [test_legacy_zero_and_null_costs_remain_unknown_without_fill_rows](../../tests/test_helm_flipper_buy_ledger.py); [test_flipper_reconcile_promotes_known_zero_but_preserves_null_before_completion](../../tests/test_helm_flipper_buy_ledger.py) | COVERED |
| A20 | Legacy `actual_cost_gp IS NULL` przy dodatniej ilości pozostaje nierozpoznane; reconcile bez istniejącego kosztu nie legalizuje zamkniętego cyklu. | [test_legacy_zero_and_null_costs_remain_unknown_without_fill_rows](../../tests/test_helm_flipper_buy_ledger.py); [test_closed_legacy_cycle_without_cost_cannot_be_finalized_by_reconcile](../../tests/test_helm_flipper_buy_ledger.py) | COVERED |

## Ustalenia odbioru

1. **39 z 40 pozycji miało testy przed tą zmianą.** Zidentyfikowany brak to wyłącznie A13: wielokrotna korekta kosztu Craftingu w jednym cyklu. Istniał test pojedynczej korekty Craftingu oraz test wielokrotnych korekt Flippera, ale nie sprawdzano łańcucha wielu korekt Craftingu.
2. Dodano dedykowany test A13. Nie zmieniano logiki produkcyjnej ani metodologii COGS.
3. Nie ma przypadków oznaczonych `NOT APPLICABLE`.
4. BILBY-183-006 pozostaje zaakceptowaną notą rozszerzającą istniejący przypadek kontroli `filled_quantity`; nie zwiększa macierzy do 41 pozycji.
5. Opcjonalny symetryczny test Flippera pozostaje poza blockerami zgodnie z decyzją odnotowaną w Issue #172.

## Granice weryfikacji

- Test nowej regresji musi przejść w pełnym workflow GitHub Actions dla dokładnego HEAD PR.
- CI bazowego `main` (#1090) nie obejmuje nowego testu.
- Poprzedni audyt Bilby'ego dotyczył finalnego HEAD PR #183, a nie niniejszego test-only PR. Wymagany jest odrębny przegląd macierzy/testu przed końcowym odbiorem.
- Deploy, SSH, odczyt/zapis produkcyjnych baz i audyty runtime nie należą do Etapu 5; nie były wykonywane.
