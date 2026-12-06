> **Status:** AKTUALNY
> **Zakres:** Crosswalk 40 wymagań integracyjnych Issue #173, kontrakt Decimal i uzasadnione wyjątki względem D3.
> **Ostatnia merytoryczna zmiana:** 2026-12-06
> **Weryfikacja końcowego PR HEAD:** GitHub Actions #1117 SUCCESS i Documentation integrity #33 SUCCESS dla SHA `49d4d5fd0bc78fcbec380f5f6ac9e2fc0ff44e6b`. Testy: 805 passed, 517 subtests passed; coverage pakietu `idleclans_market_flipper`: 97% (4229 statements, 98 missed, 1710 branches, 94 partial); `crafting_depth.py`: 97%; `journal.py`: 95%. Post-merge main CI #1118 i Documentation integrity #34 SUCCESS dla merge commit `f971a96093872db97cd8e86c8e684feed75ce2d8`. Wcześniejsze #1114/#30 i #1115/#31 odnoszą się do wcześniejszych SHA.

# HELM — Issue #173: macierz integracyjna i kontrakt Decimal

## 1. Polityka precyzji — ustalenia

### Fakty źródłowe

1. Dostarczony swagger.json ma OpenAPI 3.0.1. MarketSettingsInfo.sellTaxPercentage ma typ number/float, a ItemMetadata.baseValue ma typ integer/int32.
2. Dokumentacja kontraktu rynku wskazuje, że odpowiedzi cenowe nie mają pełnych schematów HTTP 200. Fixture'y w tests/fixtures/market_api/ są syntetyczne, a nie surowymi próbkami z serwera.
3. Kod HELM parsuje wartości ledgeru przez Decimal(str(value)), przechowuje kwoty jako tekst i serializuje Decimal do JSON string.
4. Krytyczna ścieżka kosztu HELM nie konwertuje kwot Decimal do float. Konwersje float w journal.py dotyczą starszego dziennika ofert, a nie ledgeru kosztów HELM. compute_gp_per_hour() zwraca float dla historycznego interfejsu GP/hour, nie dla kwot COGS.
5. Moduły journal/Dashboard używają kontekstu Decimal 28 cyfr znaczących i ROUND_HALF_EVEN; crafting_arbitrage.py jawnie ustawia te same wartości przez getcontext(). Dzielenie może więc zwrócić skończone przybliżenie dla ilorazu okresowego. To zachowanie arytmetyki Decimal, nie dowód na skalę GP.

### Decyzja kontraktowa

- Quantum GP: NIEUSTALONE. Dostępne źródła nie dowodzą najmniejszej jednostki GP. Nie przyjmować dwóch miejsc ani całych GP jako ogólnej skali ledgeru.
- Kwantyzacja kwot ledgeru: BRAK. Nie kwantyzować kwot wejściowych, BUY, COGS, inventory, korekt ani sum agregacyjnych do arbitralnego quantum.
- Precyzja obliczeniowa: bieżący runtime Decimal, 28 cyfr znaczących, ROUND_HALF_EVEN dla operacji wymagających zaokrąglenia kontekstowego. Jest to ustawienie obliczeniowe Pythona, nie reguła ekonomiczna gry.
- Serializacja: decimal string; null pozostaje brakiem, "0" pozostaje znanym zerem.
- Prezentacja: API KPI kwantyzuje procenty i GP/slot-hour do 0.01; UI formatuje kwoty do dwóch miejsc. Te granice nie modyfikują wartości źródłowej.
- Podatek: istniejący ROUND_HALF_UP do całych GP w crafting_depth.tax() jest osobnym kontraktem. Issue #153 pozostaje poza zakresem #173.

### Inwarianty

source_buy_cost = sold_cogs + remaining_inventory_cost

source_crafting_cost = component_inventory_cost + finished_goods_inventory_cost + sold_cogs

Dla korekt kosztu: suma źródłowego BUY pozostaje niezmienna; projekcja kosztu efektywnego jest równa kosztowi źródłowemu plus zatwierdzone delty append-only. Nie zmieniać źródłowych transz BUY. Przy pełnej sprzedaży COGS zwraca dokładnie pełny koszt źródłowy/zużyty; nie wykonuje mnożenia i dzielenia przez tę samą ilość.

## 2. Macierz 40 wymagań Issue #173

Statusy: COVERED = istnieje test z asercjami; ADAPTED = zachowanie zastąpiono architekturą D3 i wskazano test następczy; NOT APPLICABLE = mechanizm nie istnieje w aktualnej architekturze, z uzasadnieniem.

| ID | Wymagane zachowanie | Lokalizacja testu | Status | Działanie / uwaga |
|---|---|---|---|---|
| A01 | BUY 10/100, SELL 10 → COGS 100 | test_two_click_cycle_uses_decimal_and_slot_hours; test_actual_purchase_cost_recalculates_profit_roi_and_slot_hour | COVERED | Pełny koszt BUY i COGS |
| A02 | BUY 10/100, SELL 4 → COGS 40, zapas 60 | test_partial_sell_auto_close_allocates_cost_for_partial_output; test_multiple_component_tranches_sum_cogs_and_bound_available_output; test_partial_flipper_close_exposes_remaining_inventory_through_cycles_api | COVERED | Sold COGS i pozostały koszt potwierdzone także przez endpoint `/api/cycles` |
| A03 | SELL 0/proceeds 0 → COGS 0 bez fikcyjnej straty; dodatnie proceeds przy SELL 0 są odrzucane | test_ledger_partial_close_zero_elapsed_and_zero_forecast; test_analytics_weighted_roi_excludes_zero_cogs_profit_but_keeps_realized_pnl; test_partial_close_rejects_zero_sold_quantity_with_positive_proceeds | COVERED | Zero jest znaną wartością; API fail-closed dla proceeds bez sprzedanej ilości |
| A04 | Partial BUY i SELL proporcjonalnie do rzeczywistej ilości | test_partial_buy_cogs_uses_actual_filled_quantity_not_planned_quantity | COVERED | Ilość planowana nie zastępuje fill |
| A05 | Faza BUY/SELL nie zmienia alokacji | test_flipper_manual_close_allocates_cogs_in_buy_and_sell_phases | COVERED | Obie ścieżki fazowe |
| A06 | Sprzedaż powyżej ilości kupionej jest odrzucana | test_partial_manual_close_quantity_contract; test_sell_transition_validation_and_zero_output_protection | COVERED | Fail closed |
| A07 | Zero COGS nie dzieli przez zero w ROI | test_analytics_weighted_roi_excludes_zero_cogs_profit_but_keeps_realized_pnl | COVERED | Zero COGS wyłączone z mianownika ROI |
| A08 | Cost omitted/equal/mismatch: ledger jest źródłem prawdy | test_flipper_close_rejects_request_cost_different_from_recorded_buy_fills; test_close_api_rejects_missing_actual_buy_cost | COVERED | Mismatch 422, brak zapisu |
| A09 | UNKNOWN nie jest uznawany za potwierdzony koszt | test_flipper_reconcile_partial_remains_unknown_then_finalizes_and_closes; test_analytics_legacy_actual_cost_without_cogs_remains_uncosted | COVERED | UNKNOWN i brak COGS nie są zerem |
| A10 | Manual BUY wymaga ilości i reason | test_manual_buy_api_validates_records_and_retries_idempotently | COVERED | Walidacja i idempotencja |
| B11 | Jednoskładnikowy Crafting | test_single_ingredient_defaults_id_and_supports_non_one_to_one_ratio | COVERED | Rzeczywiste transze |
| B12 | Wieloskładnikowy Crafting | test_multiple_component_tranches_sum_cogs_and_bound_available_output | COVERED | Suma kosztów składników |
| B13 | Niepełny BUY komponentów i częściowy output | test_crafting_reconcile_rejects_unassigned_component_conflicting_key_and_incomplete_close | COVERED | Brak pokrycia blokuje close |
| B14 | Partial SELL i pozostały output | test_multiple_component_tranches_sum_cogs_and_bound_available_output | COVERED | Sold COGS i finished goods |
| B15 | NULL cache przy kompletnych transzach | test_component_close_uses_recorded_tranches_when_cost_cache_is_missing | COVERED | Odtworzenie agregatu z ledgeru |
| B16 | Cache niezgodny z sumą transz powoduje rollback | test_crafting_close_cost_uses_tranches_and_rejects_mismatched_aggregate; test_crafting_reconcile_rejects_cost_mismatch_after_quantities_are_complete | COVERED | Brak cichej naprawy |
| B17 | Rescale jednej/wielu transz, przypadki zerowe i rollback | test_crafting_multiple_adjustments_rebuild_effective_cost_and_preserve_buy_tranches; test_legacy_edit_cannot_rescale_crafting_buy_tranches | NOT APPLICABLE | Funkcja rescale nie istnieje w D3; testy zastępcze potwierdzają append-only korekty i niezmienność transz. Nie odtwarzać usuniętej funkcji. |
| B18 | Brak transz blokuje realizowane zamknięcie | test_component_close_rejects_missing_actual_buy_cost; test_flipper_close_rejects_missing_or_empty_confirmed_ledger | COVERED | Brak źródła nie jest zerem |
| C19 | Znane proceeds + COGS trafiają do PnL | test_analytics_aggregates_realized_values_and_operational_counts | COVERED | KPI i stare klucze |
| C20 | Znane proceeds + brak COGS trafiają do uncosted | test_analytics_separates_costed_uncosted_and_missing_proceeds; test_analytics_legacy_actual_cost_without_cogs_remains_uncosted | COVERED | Bez PnL/ROI |
| C21 | Brak proceeds + znany koszt nie tworzy PnL | test_analytics_separates_costed_uncosted_and_missing_proceeds | COVERED | missing_proceeds_count |
| C22 | Zero proceeds i zero COGS są znanym zerem | test_analytics_weighted_roi_excludes_zero_cogs_profit_but_keeps_realized_pnl; test_analytics_gp_per_slot_hour_known_zero_is_complete_and_adds_profit | COVERED | Zero nie jest NULL |
| C23 | Legacy Flipper actual_cost bez COGS pozostaje uncosted | test_analytics_legacy_actual_cost_without_cogs_remains_uncosted | COVERED | Bez fallbacku actual_cost → COGS |
| C24 | Legacy Flipper promowany wyłącznie po pełnym reconcile | test_closed_legacy_flipper_cycle_can_reconcile_without_rewriting_pnl; test_flipper_reconcile_partial_remains_unknown_then_finalizes_and_closes | COVERED | Jawna proweniencja i zgodność sum |
| C25 | Legacy Crafting bez COGS pozostaje uncosted | test_legacy_crafting_proceeds_without_cogs_remain_uncosted | COVERED | Nowy test analityczny |
| C26 | Addytywność totals/by_source/by_account/top_items/daily_series | test_analytics_separates_costed_uncosted_and_missing_proceeds; test_analytics_aggregates_are_additive_across_sources_accounts_items_and_days | COVERED | Nowy cross-check wszystkich agregacji |
| C27 | Filtry daty i konta obejmują proceeds i PnL identycznie | test_analytics_period_and_account_filters_are_applied | COVERED | Wspólna populacja |
| C28 | Zerowy mianownik coverage zwraca NULL | test_analytics_empty_state_has_zero_realized_metrics; test_analytics_separates_costed_uncosted_and_missing_proceeds | COVERED | Coverage nieokreślone przy pustym mianowniku |
| C29 | Uncosted nie wpływa na win rate, ROI, GP/slot-hour i forecast accuracy | test_uncosted_proceeds_do_not_enter_profit_roi_or_productivity_kpis | COVERED | Nowy test izoluje populację |
| C30 | Stary klient zachowuje istniejące klucze API | test_analytics_aggregates_realized_values_and_operational_counts; test_existing_analytics_response_keys_remain_available | COVERED | Asercja kompatybilności |
| D31 | Migracja schematu pre-D3 | test_v4_migration_separates_historical_event_time_from_record_time; test_migration_preserves_legacy_flipper_aggregates_as_unknown | COVERED | Historia bez dowodu pozostaje UNKNOWN |
| D32 | Powtórna migracja/startup jest idempotentna | test_backfill_is_idempotent_and_preserves_existing_source; test_migration_is_idempotent_and_keeps_foreign_key_integrity | COVERED | Bez duplikatów |
| D33 | Fill Flippera i agregat aktualizują się atomowo | test_failure_after_event_insert_rolls_back_the_event_and_aggregate; test_cas_conflict_rolls_back_inserted_event | COVERED | Rollback eventu i agregatu |
| D34 | Retry nie duplikuje BUY fill | test_repeated_idempotency_key_with_same_payload_is_a_safe_retry; test_same_idempotency_key_with_different_payload_is_a_conflict | COVERED | Idempotency key |
| D35 | Korekta append-only i aktualizacja cyklu są atomowe | test_flipper_adjustments_are_append_only_idempotent_and_rebuild_metrics; test_adjustment_validation_and_audit_insert_failure_roll_back | COVERED | Audit i stan cyklu |
| D36 | CAS korekty nie zostawia wpisu audytowego | test_adjustment_write_enforces_snapshot_cas_and_update_rowcount | COVERED | CAS i rowcount |
| D37 | Błąd walidacji/close/edit wycofuje transakcję | test_adjustment_validation_and_audit_insert_failure_roll_back; test_crafting_reconciliation_compare_and_swap_conflict_rolls_back_tranche | COVERED | Rollback całej operacji |
| D38 | FK do nieistniejącego cycle_id jest odrzucany | test_ledger_enforces_flipper_foreign_key_and_append_only_rows; test_migration_preserves_foreign_key_and_database_integrity | COVERED | Foreign key i integrity check |
| D39 | 0/NULL/brak klucza/UNKNOWN są rozróżniane | test_legacy_zero_and_null_costs_remain_unknown_without_fill_rows; test_zero_cost_is_a_known_fill_not_missing_data; test_unknown_cost_source_is_rejected_by_schema_constraint | COVERED | Stany odrębne |
| D40 | API/DOM rozróżnia COGS, BUY, proceeds i UNKNOWN | test_helm_ui_separates_predicted_and_actual_close_cost; test_partial_close_analytics_uses_allocated_actual_cogs | COVERED | Kontrakt i prezentacja |

## 3. Zachowanie macierzy D3

Macierz D3 B01–B20 oraz A01–A20 pozostaje odrębnym zestawem 40 przypadków z raportu 2026-12-06-helm-d3-stage-5-regression-matrix.md. Nie zmieniać jej identyfikatorów ani nie zastępować macierzą #173. Ten raport mapuje dodatkowe 40 wymagań integracyjnych Issue #173.

## 4. Zakres zmian i weryfikacja

- Testy dodane dla precyzji wejścia/serializacji, kontekstu Decimal, alokacji okresowej i pełnej alokacji Flipper/Crafting, legacy Crafting bez COGS, addytywności agregacji, izolacji uncosted KPI i kompatybilności kluczy. Naprawiono rzeczywistą utratę ostatnich cyfr przy pełnej alokacji COGS.
- Dokumentacja API i Dashboardu opisuje brak potwierdzonego quantum GP, bieżący kontekst arytmetyczny, osobne reguły prezentacji oraz immutable BUY tranches / append-only cost adjustments.
- Nie zmieniano definicji COGS, PnL, ROI, źródeł kosztu, schematu SQLite ani workflow CI.
- **Wynik CI końcowego PR HEAD:** 805 testów Python PASS, 517 subtestów PASS, 85.10 s. Coverage całego pakietu `idleclans_market_flipper`: 97% (4229 statements, 98 missed, 1710 branches, 94 partial); `crafting_depth.py`: 97%; `journal.py`: 95%. Próg CI 96% dla pakietu spełniony.
- **Kontrole PASS:** pip-audit, Ruff, Ruff Security/Simplification, mypy, vulture, xenon, HELM DOM, py_compile oraz Documentation integrity #33 dla końcowego PR HEAD. Post-merge main CI #1118 i Documentation integrity #34 również SUCCESS. Joby SSH, audytów produkcyjnych i deployu były `SKIPPED`.
- **Macierz:** 40 wymagań; 39 COVERED, 1 NOT APPLICABLE (B17: dawny rescale transz zastąpiony architekturą D3 append-only).
- **Audyt niezależny:** Nagatha i Yuki wydały `APPROVE` dla dokładnego SHA `8d30a71e2ffa087c02cd5a6719997d229c26cfe6`; bez ustaleń BLOCKER/MAJOR. Obie uwagi NOTE obsłużono: test API zero-sale / positive proceeds rozszerzono o brak zapisu proceeds, COGS i PnL, a nowy test `test_partial_flipper_close_exposes_remaining_inventory_through_cycles_api` weryfikuje pozostały koszt przez GET `/api/cycles`. Follow-up przeszedł CI #1117 i Documentation integrity #33. PR #193 scalony merge commitem `f971a96093872db97cd8e86c8e684feed75ce2d8`; Issue #173 zamknięte jako `completed` 2026-12-06 po formalnym odbiorze operatora. Zamknięcie Pakietu C nie stanowi potwierdzenia wdrożenia ani gotowości środowiska produkcyjnego.
