# Parity checklist: Streamlit `test_ui_*` behaviours in the web UI (WP12)

> **Superseded:** Streamlit and its tests were removed on 2026-11-30. This checklist is the historical record of the 2026-11-29 parity check; the `test_ui_*` tests it names no longer exist.

ADR 0031 keeps Streamlit the default until the new UI covers every behaviour the existing `tests/test_ui_*` tests check. This is that check, made on 2026-11-29 against `ui/redesign` plus WP12.

Each row names a Streamlit test, then the test that covers the same behaviour in the new UI. "Same code" means the behaviour lives in `backend/services/app_bridge.py` or a service, which both UIs call, so the Streamlit test already covers it for both. The new UI then needs only the API route test and the screen test.

Status:
- **Covered**: a named test checks the same behaviour.
- **Changed**: the owner decided differently for the new UI, and the decision is linked.
- **N/A**: a Streamlit mechanism with no equivalent in a single-page app, such as script reruns or widget keys.
- **Fixed in WP12**: it was a gap, and this package closed it.

Paths are shortened. `api/` is `tests/test_api_v2*.py`, `e2e/` is `web/tests/e2e/` and `unit/` is `web/tests/unit/`.

## `tests/test_ui_app.py` (16)

| Streamlit test | Status | New UI equivalent |
|---|---|---|
| `test_the_app_runs_without_exception` | Covered | `e2e/layout.spec.ts` (every screen at 360–5120px, no console errors in the visual pass); `e2e/*-layout.spec.ts` per screen |
| `test_the_app_titles_itself` | Covered | `e2e/behaviour.spec.ts` "a route change sets the title and moves focus to the screen heading" |
| `test_the_app_offers_all_four_pages` | Covered | `e2e/layout.spec.ts` "every nav link usable"; `e2e/behaviour.spec.ts` "the palette has a 'Go to' entry for every screen" |
| `test_the_store_path_is_shown_so_the_user_knows_where_data_goes` | Changed | [Decision 4 (2026-11-29)](../../DECISIONS/0031-web-ui.md#amendment-2026-11-29-every-application-has-a-cv-honest-spend-no-paths-in-the-main-view): Settings says "the private store" in the main view and shows the path under a closed "Technical details". `e2e/settings-keys.spec.ts` "setup checks include fonts…", `e2e/behaviour.spec.ts` "Settings keeps local folder paths under a closed 'Technical details'", `api/test_api_v2_wp12.py::test_setup_checks_describe_folders_and_keep_paths_for_technical_details` |
| `test_the_picker_lists_the_real_profiles` | Covered | `unit/candidate.test.ts`; `e2e/behaviour.spec.ts` candidate selection tests; `api/test_api_v2.py` profile list |
| `test_the_active_profile_is_visible_at_the_top` | Covered | `e2e/layout.spec.ts` "candidate unclipped" at every width; `e2e/behaviour.spec.ts` "a remembered usable profile is restored" |
| `test_an_empty_store_is_explained_rather_than_crashing` | Covered | `e2e/behaviour.spec.ts` "no usable profile: says so and lists why" |
| `test_a_broken_profile_is_reported_not_hidden` | Covered | Same test (`?mock=none` lists the validation reason); `api/test_api_v2.py` lists unusable profiles with their reason |
| `test_the_generate_page_shows_a_job_description_box` | Covered | `e2e/newapp.spec.ts` "paste, estimate, confirm with the keyboard…" |
| `test_the_generate_button_is_disabled_until_a_posting_is_pasted` | Covered | Same test (disabled, with "Paste a posting to continue."); `unit/newapp-store.test.ts` "is blocked, with a reason…" |
| `test_the_generate_button_offers_the_optional_fields` | Covered | `e2e/newapp.spec.ts` "edited fields reach the run; layout and curated model…"; WP12 adds "Posting URL", "Posted on" and "Portal questions" (`e2e/newapp.spec.ts` "a posting from Jobs keeps its URL…") |
| `test_the_country_selector_exists_and_warns_about_headquarters` | Fixed in WP12 (test) | `unit/parity.test.ts` "the country field says it is where you would work…" |
| `test_pages_explain_they_need_a_candidate_when_none_is_configured` | Covered | `e2e/behaviour.spec.ts` "several usable profiles and no memory: nothing is chosen for you" |
| `test_the_app_does_not_call_the_llm_or_the_filesystem_directly` | Covered | The SPA talks only to `/api/v2`: `e2e/behaviour.spec.ts` "the app makes no request to any other host"; the router holds no rules: `test_web_source_rules.py` and `api/test_api_v2.py` route inventory |
| `test_the_app_does_not_hardcode_a_model_name` | Covered | `test_web_source_rules.py::test_no_pricing_table_or_price_arithmetic_in_web_src` (no priced model id in `web/src`) |
| `test_the_app_delegates_generation_to_the_bridge` | Covered | `api/test_api_v2.py` run tests (a fake `bridge.run_generation_with_progress`) and `test_a_real_offline_run_through_the_pipeline` |

## `tests/test_ui_review.py` (26)

| Streamlit test | Status | New UI equivalent |
|---|---|---|
| `test_configured_candidate_is_not_selected_without_user_action` | Covered | `e2e/behaviour.spec.ts` "several usable profiles and no memory…"; `api/test_api_v2.py` (no `CVTAILOR_PROFILE_ID` fallback) |
| `test_gui_restores_last_selected_candidate_in_a_new_session` | Covered | `e2e/behaviour.spec.ts` "a remembered usable profile is restored", "choosing remembers the id for the next visit" |
| `test_generated_review_survives_form_reruns_without_new_call` | N/A | No reruns. Opening a workspace makes no paid call: the e2e servers have no key, and `api/test_api_v2.py` reads detail with the `no_provider` fixture |
| `test_generation_opens_locally_rendered_application` | Covered | `e2e/newapp.spec.ts` "…follow the stages, and open the workspace" |
| `test_save_layout_preview_from_application` | **Fixed in WP12** | "Compare CV page breaks (free)" in Checks: `e2e/workspace-parity.spec.ts` "a balanced layout preview compares page ends and saves beside the original"; `api/test_api_v2.py` layout-preview routes |
| `test_profile_switch_clears_review_search_and_posting` | Covered | `e2e/behaviour.spec.ts` "switching clears screen state, and asks first when edits are unsaved"; `unit/newapp-store.test.ts` (drafts keyed to the candidate epoch), "ignores a hand-off made for another candidate" |
| `test_preview_switch_with_downloads_survives_repeated_reruns` | N/A | No reruns. The tabs keep their state: `e2e/workspace-review.spec.ts` "the review and document tabs follow the ARIA tabs pattern" |
| `test_retention_does_not_assign_a_search_action_button` | N/A | Streamlit widget-key retention |
| `test_retention_does_not_write_download_or_component_state` | N/A | Streamlit widget-key retention |
| `test_handoff_populates_form_without_generation` | Covered | `e2e/workspace-jobs.spec.ts` "…hands a posting to New application"; `unit/newapp-store.test.ts` hand-off tests; no run starts without the confirm group |
| `test_review_renders_legacy_explanation_state_without_paid_call` | Fixed in WP12 (test) | `unit/parity.test.ts` "a legacy tailoring explanation is shown as saved…" |
| `test_workspace_url_restores_only_the_selected_candidate` | Covered | `#workspace/<job>` is read under the selected candidate only: `api/test_api_v2.py` (applications reachable only under their profile, `test_runs_are_scoped_to_their_profile`); `e2e/behaviour.spec.ts` switching test |
| `test_workspace_reports_an_unavailable_application` | Fixed in WP12 (test) | `unit/parity.test.ts` "an application that cannot be read…"; the banner "This application could not be opened… Nothing was changed." |
| `test_failed_attempt_opens_same_workspace_with_available_download` | Covered | `e2e/newapp.spec.ts` "a failed run says what happened, what was spent and kept…"; `e2e/workspace-library.spec.ts` lists failed applications with links |
| `test_legacy_pdf_downloads_use_local_files_after_relocation` | Covered | Artifacts are served by name from the application folder: `api/test_api_v2.py` artifact whitelist tests |
| `test_failed_generation_links_to_saved_attempt` | Covered | `e2e/newapp.spec.ts` "the cost cap state is its own designed state, with the drafts that were kept" |
| `test_pdf_checks_are_explicit_and_cached_for_same_revision` | Covered | `include_quality=true` and `quality_fingerprint`: `api/test_api_v2.py` application detail; the Checks tab reads the server's figures (`e2e/workspace-layout.spec.ts` "lines spare… identical at every width") |
| `test_answers_only_works_without_tex_or_provider_key` | Changed | [Decision 2](../../DECISIONS/0031-web-ui.md#amendment-2026-11-29-every-application-has-a-cv-honest-spend-no-paths-in-the-main-view): the new UI creates no answers-only application. Legacy ones open, and their answers work with no key: `e2e/workspace-answers.spec.ts` (the server has no key). A first CV for one: `e2e/workspace-answers.spec.ts` "an answers-only application offers a first CV…", `api/test_api_v2_wp12.py` draft-cv tests |
| `test_portal_answers_draft_edit_save_and_reopen` | Covered | `e2e/workspace-answers.spec.ts` "keyboard path: add, draft with a confirm, use the draft, edit, save", "unsaved text survives a reload…" |
| `test_search_results_survive_reruns_and_handoff_does_not_generate` | Covered | `e2e/workspace-jobs.spec.ts`; `unit/jobs.test.ts` |
| `test_review_without_suggestions_shows_no_claims_panel` | Fixed in WP12 (test) | `unit/parity.test.ts` "a draft without suggestions says so and lists none" |
| `test_claims_panel_requires_a_selection_and_an_explicit_confirmation` | Covered | `e2e/workspace-review.spec.ts` (the confirm group, Esc backs out, nothing pre-selected) |
| `test_confirming_adds_only_the_selected_claim_to_the_profile_with_a_backup` | Covered | `e2e/workspace-review.spec.ts` approval 1; `e2e/workspace-revise.spec.ts` undo restores the backup; `api/test_api_v2.py` claims accept |
| `test_claim_ai_draft_requires_a_click_then_saves_only_the_edited_entry` | **Fixed in WP12** | "Draft the wording with AI from your notes (paid)" in a suggestion's editor: `e2e/workspace-parity.spec.ts` "the AI wording draft needs notes and a confirm, fills only the wording box, and records its cost"; `api/test_api_v2_wp12.py::test_a_claim_draft_records_its_cost_even_when_the_reply_is_unusable` |
| `test_approved_claim_revision_preserves_original_and_publishes_checked_exports` | Covered | `e2e/workspace-review.spec.ts` approval 2; `api/test_api_v2.py` cv-revisions (originals kept) |
| `test_dismissing_selected_claims_records_them_rejected_without_touching_the_profile` | Covered | `e2e/workspace-review.spec.ts` dismiss and Restore; `e2e/workspace-revise.spec.ts` "Restore and Undo are recorded by the server and survive a reload" |

## `tests/test_ui_app_bridge.py` (35)

The bridge is the same module for both UIs, so every one of these tests already covers the new UI's backend. The new UI adds a route test for each bridge call it uses.

| Streamlit test (grouped) | Status | New UI equivalent |
|---|---|---|
| Profile listing and labels: `test_list_profiles_reports_each_profile_with_its_name_and_role_count`, `test_a_broken_profile_is_listed_with_its_problem_not_hidden`, `test_profile_option_label_is_readable_when_usable`, `test_profile_option_label_explains_an_unusable_profile`, `test_an_empty_store_lists_nothing` | Same code, covered | `api/test_api_v2.py` profile routes; `e2e/behaviour.spec.ts` candidate tests |
| Profile id resolution: `test_an_explicit_profile_id_wins`, `test_a_malformed_profile_id_is_refused`, `test_a_well_formed_but_unknown_profile_id_is_refused`, `test_the_refusal_names_the_available_profiles`, `test_load_profile_returns_a_profile`, `test_load_profile_rejects_a_malformed_id` | Same code, covered | `api/test_api_v2.py` fail-closed profile tests (400 `invalid_profile`, 404 `unknown_profile`) |
| Configured-id fallbacks: `test_a_configured_profile_id_is_used_when_none_is_given`, `test_no_profile_anywhere_is_refused`, `test_a_blank_profile_id_falls_back_to_the_configured_one` | Changed | ADR 0003 and 0031: the API has no fallback to `CVTAILOR_PROFILE_ID`. `api/test_api_v2.py` sets the variable and checks it is never used |
| Configuration facts: `test_describe_configuration_reports_facts_only`, `test_describe_configuration_does_not_claim_generation_will_work` | Same code, covered | `api/test_api_v2_profile.py` settings and setup checks (no key returned) |
| Cost breakdown: `test_format_cost_breakdown_totals_input_and_output`, `…_reads_the_shared_pricing_module`, `…_reports_an_unpriced_model_honestly`, `…_survives_a_missing_usage`, `…_does_not_raise_on_a_broken_usage` | Same code, covered | The web UI shows the run's own recorded costs ("Cost and model"); `unit/workspace-data.test.ts`; the month total: `api/test_api_v2_wp12.py` spend tests |
| Artifacts: `test_list_artifacts_returns_nothing_for_a_missing_folder`, `test_list_artifacts_reports_name_size_and_type`, `test_list_artifacts_ignores_unrelated_files` | Same code, covered | `api/test_api_v2.py` artifact list and whitelist tests |
| Applications: `test_list_applications_returns_nothing_for_a_missing_outputs_dir`, `…_finds_folders_newest_first`, `…_reports_whether_content_is_editable`, `…_respects_the_limit`, `…_rejects_a_malformed_profile_id` | Same code, covered | `api/test_api_v2.py` application list; `api/test_api_v2_library.py`; `e2e/workspace-library.spec.ts` "lists every application… newest first" |
| Generation refusals: `test_run_generation_refuses_an_empty_job_description`, `test_run_generation_refuses_an_unknown_profile` | Same code, covered | `api/test_api_newapp.py` posting validation; `e2e/newapp.spec.ts` "refuses a pasted command and a short posting" |
| Job folders: `test_job_folder_is_none_without_a_job_id`, `…_for_a_malformed_profile_id`, `test_job_folder_carries_the_candidate_segment` | Same code, covered | `api/test_api_v2.py` job id traversal tests |
| `test_the_bridge_imports_no_ui_framework` | Same code, covered | Unchanged; the API imports the bridge, not Streamlit |

## Result

Every behaviour is Covered, Changed by an owner decision, or N/A. Two real gaps were found and fixed in WP12:
- the paid AI wording draft for a suggested addition
- the free saved-CV layout preview

Four behaviours had no web test yet, and now have one. Nothing is left open.
