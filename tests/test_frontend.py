from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_friend_entry_form_keeps_essentials_and_hides_optional_fields():
    html = (ROOT / "app/static/index.html").read_text(encoding="utf-8")
    assert 'id="friend-entry-form"' in html
    assert 'class="friend-extra-fields" id="friend-entry-options"' in html
    assert 'Prazo, lembrete e observações' in html
    assert 'name="person_name"' in html
    assert 'name="direction"' in html
    assert 'name="description"' in html
    assert 'name="amount"' in html


def test_dates_are_directly_editable_in_brazilian_format():
    html = (ROOT / "app/static/index.html").read_text(encoding="utf-8")
    js = (ROOT / "app/static/app.js").read_text(encoding="utf-8")
    assert 'type="date"' not in html
    assert html.count('class="date-br"') == 12  # + cancel installments (1.8.7) + bulk date (1.9.0)
    assert 'inputmode="numeric"' in html
    assert 'placeholder="dd/mm/aaaa"' in html
    assert 'data-default-today' in html
    assert 'function formatDateDigits' in js
    assert 'function dateInputToISO' in js
    assert 'function isoDateToBR' in js


def test_modal_footer_actions_do_not_inherit_close_icon_dimensions():
    css = (ROOT / "app/static/styles.css").read_text(encoding="utf-8")
    assert '.modal-header>.close-modal{' in css
    assert '.modal-footer>.btn{' in css
    assert '.modal-footer>.btn-light{' in css
    assert '.close-modal{width:29px' not in css


def test_telegram_settings_panel_and_local_auto_start_scripts_exist():
    html = (ROOT / "app/static/index.html").read_text(encoding="utf-8")
    js = (ROOT / "app/static/app.js").read_text(encoding="utf-8")
    assert "Luca no Telegram" in html
    assert 'id="telegram-status"' in html
    assert 'id="telegram-user-status"' in html
    assert "api('/telegram/status')" in js
    assert (ROOT / "instalar_inicio_automatico.bat").exists()
    assert (ROOT / "remover_inicio_automatico.bat").exists()
    assert (ROOT / "scripts/install_startup.ps1").exists()
    assert (ROOT / "scripts/remove_startup.ps1").exists()
    assert (ROOT / "app/service.py").exists()


def test_no_whatsapp_adapter_remains_in_current_settings_or_configuration():
    html = (ROOT / "app/static/index.html").read_text(encoding="utf-8").casefold()
    env = (ROOT / ".env.example").read_text(encoding="utf-8").casefold()
    assert "whatsapp" not in html
    assert "wa_access_token" not in env
    assert "telegram_bot_token" in env


def test_dark_theme_is_default_and_theme_toggle_is_available():
    html = (ROOT / "app/static/index.html").read_text(encoding="utf-8")
    js = (ROOT / "app/static/app.js").read_text(encoding="utf-8")
    css = (ROOT / "app/static/styles.css").read_text(encoding="utf-8")
    assert '<html lang="pt-BR" data-theme="dark">' in html
    assert 'id="theme-toggle"' in html
    assert "localStorage.getItem('luca-theme')" in html
    assert "localStorage.setItem(\'luca-theme\',next)" in js
    assert ':root[data-theme="dark"]' in css
    assert ':root[data-theme="light"]' in css


def test_theme_toggle_repaints_canvas_charts_with_theme_tokens():
    js = (ROOT / "app/static/app.js").read_text(encoding="utf-8")
    css = (ROOT / "app/static/styles.css").read_text(encoding="utf-8")
    assert "function cssVar(name" in js
    assert "--chart-grid" in js
    assert "--chart-center" in js
    assert "renderDashboard().catch" in js
    assert "renderReports().catch" in js
    assert "--chart-grid:#2a354b" in css


def test_personal_care_category_is_available_in_transaction_selectors():
    js = (ROOT / "app/static/app.js").read_text(encoding="utf-8")
    assistant = (ROOT / "app/assistant.py").read_text(encoding="utf-8")
    assert "Cuidados pessoais" in js
    assert '"Cuidados pessoais"' in assistant


def test_navigation_uses_requested_names_and_no_global_quick_add():
    html = (ROOT / "app/static/index.html").read_text(encoding="utf-8")
    assert "Devendo / A receber" in html
    assert "Limites mensais" in html
    assert 'data-page="cards"' not in html
    topbar = html.split('<header class="topbar">', 1)[1].split('</header>', 1)[0]
    assert 'data-modal="transaction-modal"' not in topbar
    assert 'data-modal="transaction-modal"' in html.split('id="page-transactions"', 1)[1].split('</section>', 1)[0]


def test_transaction_filters_offer_month_year_and_custom_range():
    html = (ROOT / "app/static/index.html").read_text(encoding="utf-8")
    js = (ROOT / "app/static/app.js").read_text(encoding="utf-8")
    assert 'id="tx-period-mode"' in html
    assert '<option value="year">Ano</option>' in html
    assert '<option value="range">Intervalo</option>' in html
    assert "params.set('start_date'" in js and "params.set('end_date'" in js


def test_settings_include_default_payment_methods_and_user_invites():
    html = (ROOT / "app/static/index.html").read_text(encoding="utf-8")
    assert 'id="payment-method-list"' in html
    assert 'id="add-payment-method"' in html
    assert 'id="users-panel"' in html
    assert 'id="create-user-invite"' in html


def test_account_toolbar_and_transaction_date_filters_are_well_scoped():
    html = (ROOT / "app/static/index.html").read_text(encoding="utf-8")
    js = (ROOT / "app/static/app.js").read_text(encoding="utf-8")
    css = (ROOT / "app/static/styles.css").read_text(encoding="utf-8")
    tx_page = html.split('id="page-transactions"', 1)[1].split('</section>', 1)[0]
    assert 'data-modal="transaction-modal"' in tx_page
    assert html.count('data-modal="transaction-modal"') == 1
    assert 'class="accounts-actions"' in html
    assert 'id="open-transfer"' in html
    assert 'option value="month"' in html and 'option value="year"' in html
    assert 'option value="range"' in html and 'option value="all"' in html
    assert 'id="tx-start-date"' in html and 'id="tx-end-date"' in html
    assert "dateInputToISO($('#tx-start-date').value)" in js
    assert '.accounts-actions{' in css
    assert 'font-family:var(--font-ui)' in css


def test_dashboard_includes_friends_receivable_and_payable_cards():
    html = (ROOT / "app/static/index.html").read_text(encoding="utf-8")
    js = (ROOT / "app/static/app.js").read_text(encoding="utf-8")
    assert 'id="stat-friend-receivable"' in html
    assert 'id="stat-friend-payable"' in html
    assert "summary.friend_receivable_total" in js and "summary.friend_payable_total" in js


def test_appearance_settings_offer_font_scale_density_and_persist_per_profile():
    html = (ROOT / "app/static/index.html").read_text(encoding="utf-8")
    js = (ROOT / "app/static/app.js").read_text(encoding="utf-8")
    css = (ROOT / "app/static/styles.css").read_text(encoding="utf-8")
    assert 'id="appearance-font"' in html and 'value="Space Grotesk"' in html
    assert 'id="appearance-scale"' in html and 'value="1.2"' in html
    assert 'id="appearance-density"' in html and 'value="compact"' in html
    assert "font_family:$('#appearance-font').value" in js
    assert "function applyAppearance(prefs={})" in js
    assert "--font-ui" in css and "--ui-scale" in css and 'data-density="compact"' in css


def test_savings_and_investments_area_uses_existing_account_types():
    html = (ROOT / "app/static/index.html").read_text(encoding="utf-8")
    js = (ROOT / "app/static/app.js").read_text(encoding="utf-8")
    assert 'data-page="investments"' in html
    assert 'id="page-investments"' in html
    assert 'id="savings-accounts"' in html and 'id="investment-accounts"' in html
    assert "api('/investments/overview')" in js
    assert 'data-invest-transfer-to' in js and 'data-invest-transfer-from' in js
    assert "não duplica seu patrimônio" in html


def test_recurring_submit_captures_form_before_async_request():
    js = (ROOT / "app/static/app.js").read_text(encoding="utf-8")
    recurring_handler = js.split("$('#recurring-form').addEventListener('submit'", 1)[1].split("// Friend-to-friend", 1)[0]
    assert "const f=e.currentTarget,d=formObject(f)" in recurring_handler
    assert "closeModal(f)" in recurring_handler
    assert "closeModal(e.currentTarget)" not in recurring_handler
    assert "function closeModal(el){if(!el||typeof el.closest!=='function')return;" in js


def test_category_catalog_and_default_payment_controls_exist():
    html = (ROOT / "app/static/index.html").read_text(encoding="utf-8")
    js = (ROOT / "app/static/app.js").read_text(encoding="utf-8")
    assert 'data-page="categories"' in html
    assert 'id="category-name"' in html
    assert 'id="category-list"' in html
    assert 'id="default-account"' in html
    assert 'id="default-payment-method"' in html
    assert 'default_payment_method_id' in js
    assert 'prepareNewTransactionForm()' in js



def test_account_defaults_and_archived_account_management_are_visible():
    html = (ROOT / "app/static/index.html").read_text(encoding="utf-8")
    js = (ROOT / "app/static/app.js").read_text(encoding="utf-8")
    assert 'id="archived-accounts-panel"' in html
    assert 'id="archived-accounts-list"' in html
    assert 'data-restore-account' in js
    assert 'data-permanent-delete-account' in js
    assert "function applyNewEntryDefaults()" in js
    assert "usable.find(a=>a.is_default&&a.active)" in js


def test_only_selected_payment_method_is_marked_as_default_in_settings():
    js = (ROOT / "app/static/app.js").read_text(encoding="utf-8")
    assert "m.is_default?'Usada automaticamente nos novos lançamentos'" in js
    assert "m.is_default?'<span class=\"default-method-tag\">PADRÃO ATUAL</span>'" in js
    assert "data-set-default-payment-method" in js


def test_modal_only_closes_when_pointer_starts_and_ends_on_backdrop():
    js = (ROOT / "app/static/app.js").read_text(encoding="utf-8")
    assert "pointerStartedOnBackdrop" in js
    assert "backdrop.addEventListener('pointerdown'" in js
    assert "backdrop.addEventListener('pointerup'" in js
    assert "backdrop.addEventListener('pointercancel'" in js
    assert "const shouldClose=pointerStartedOnBackdrop&&event.target===backdrop" in js


def test_recurring_rules_can_be_edited_from_the_interface():
    html = (ROOT / "app/static/index.html").read_text(encoding="utf-8")
    js = (ROOT / "app/static/app.js").read_text(encoding="utf-8")
    assert 'name="editing_id" value=""' in html.split('id="recurring-form"', 1)[1].split('</form>', 1)[0]
    assert "data-edit-recurring" in js
    assert "async function openRecurringEdit" in js
    assert "method:'PATCH'" in js
    assert "api(`/recurring/${editingId}`" in js


def test_friend_person_report_filter_and_print_are_available():
    html = (ROOT / "app/static/index.html").read_text(encoding="utf-8")
    js = (ROOT / "app/static/app.js").read_text(encoding="utf-8")
    css = (ROOT / "app/static/styles.css").read_text(encoding="utf-8")
    assert 'id="friend-person-filter"' in html
    assert 'id="friend-person-report-content"' in html
    assert 'id="friend-print-report"' in html
    assert "function renderFriendPersonReport" in js
    assert "window.print()" in js
    assert "data-select-friend" in js
    assert "body.print-friend-report" in css
    assert ".friends-page-toolbar" in css


def test_luca_brand_assets_are_used_in_app_login_and_favicon():
    html = (ROOT / "app/static/index.html").read_text(encoding="utf-8")
    auth_html = (ROOT / "app/static/auth.html").read_text(encoding="utf-8")
    assert 'src="/static/luca-mark.png?v=1.9.0"' in html
    assert 'src="/static/luca-mark.png?v=1.9.0"' in html
    assert 'src="/static/luca-logo-full.png?v=1.9.0"' in auth_html
    assert 'href="/static/luca-mark.png?v=1.9.0"' in html
    assert 'href="/static/luca-mark.png?v=1.9.0"' in auth_html
    for asset in ("luca-mark.png", "luca-logo-full.png"):
        path = ROOT / "app/static" / asset
        assert path.is_file() and path.stat().st_size > 1000


def test_telegram_branding_assets_and_configuration_are_packaged():
    env = (ROOT / ".env.example").read_text(encoding="utf-8")
    assert "TELEGRAM_PROFILE_PHOTO_ENABLED=1" in env
    assert "TELEGRAM_PROFILE_PHOTO_PATH=branding/luca-telegram-avatar.jpg" in env
    avatar = ROOT / "branding/luca-telegram-avatar.jpg"
    original = ROOT / "branding/luca-logo-original.png"
    assert avatar.is_file() and original.is_file()
    assert avatar.stat().st_size < 500_000


def test_dashboard_recent_transactions_exclude_future_dated_entries():
    js = (ROOT / "app/static/app.js").read_text(encoding="utf-8")
    dashboard = js.split("async function renderDashboard()", 1)[1].split("function drawDailyChart", 1)[0]
    # Apply the cutoff on the API query so future rows do not consume the six-row limit.
    assert "api(`/transactions?limit=6&end_date=${todayISO()}`)" in dashboard
    assert "const todayISO = ()" in js


def test_installments_form_labels_the_entered_value_as_per_installment_and_group_edit_is_available():
    html = (ROOT / "app/static/index.html").read_text(encoding="utf-8")
    js = (ROOT / "app/static/app.js").read_text(encoding="utf-8")
    assert 'id="tx-amount-label"' in html
    assert 'id="tx-installment-help"' in html
    assert 'id="tx-edit-group-help"' in html
    assert "Valor de cada parcela (R$)" in js
    assert "f.dataset.editGroup='true'" in js
    assert "d.apply_to_installment_group=true" in js


def test_accounts_credit_summary_uses_statement_labels_and_future_due_dates():
    html = (ROOT / "app/static/index.html").read_text(encoding="utf-8")
    js = (ROOT / "app/static/app.js").read_text(encoding="utf-8")
    assert 'id="credit-summary"' in html
    assert 'id="credit-future-periods"' in html
    assert "'Fatura fechada'" in js and "'Fatura aberta'" in js and 'current_status' in js
    assert 'Faturas seguintes' in js
    assert 'Total comprometido' in js
    assert 'credit_statement_overview' in js
    assert 'current_closing_date' in js


def test_statement_modal_displays_recurring_forecasts_and_recurring_payment_method():
    html = (ROOT / "app/static/index.html").read_text(encoding="utf-8")
    js = (ROOT / "app/static/app.js").read_text(encoding="utf-8")
    recurring_table = html[html.index('id="recurring-table"')-450:html.index('id="recurring-table"')]
    assert '<th>FORMA DE PAGAMENTO</th>' in recurring_table
    assert 'payment_method_display' in js
    assert 'not_yet_charged_total' in js  # 1.9.0: summary splits charged vs. not yet charged
    assert 'PREVISTO' in js
    assert 'is_forecast' in js


def test_transaction_list_offers_safe_duplicate_action_and_duplicate_form_behavior():
    html = (ROOT / "app/static/index.html").read_text(encoding="utf-8")
    js = (ROOT / "app/static/app.js").read_text(encoding="utf-8")
    assert 'id="tx-duplicate-help"' in html
    assert 'title="Duplicar lançamento"' in js
    assert 'data-duplicate-tx="${t.id}"' in js
    assert "!t.is_opening_balance" in js
    assert "async function openTransactionDuplicate(transactionId)" in js
    assert "f.editing_id.value=''" in js
    assert "f.installments_total.value=1" in js
    assert 'name="installments_remaining"' not in html
    assert 'name="installment_start_number"' not in html
    assert "f.occurred_at.value=isoDateToBR(todayISO())" in js
    assert "O grupo original e as demais parcelas não serão duplicados" in js
    assert "selected.is_opening_balance" in js


def test_financial_productivity_features_are_available_in_ui():
    html = (ROOT / "app/static/index.html").read_text(encoding="utf-8")
    js = (ROOT / "app/static/app.js").read_text(encoding="utf-8")
    assert 'id="tx-page-prev"' in html
    assert 'id="tx-page-next"' in html
    assert 'id="tx-category-filter"' in html
    assert "api('/transactions/page?'" in js
    assert 'id="monthly-review-card"' in html
    assert "api(`/monthly-review?period=" in js
    assert 'id="split-modal"' not in html and "data-split-tx" not in js  # split UI was removed in 1.8.7
    assert "data-toggle-recurring" in js
    assert "include_inactive=true" in js
    assert "CSV" in js


def test_transaction_form_hides_advanced_fields_by_default():
    html = (ROOT / "app/static/index.html").read_text(encoding="utf-8")
    js = (ROOT / "app/static/app.js").read_text(encoding="utf-8")
    assert 'id="tx-advanced-details"' in html
    assert '<summary>Mais opções</summary>' in html
    assert "$('#tx-advanced-details').open=false" in js


def test_recurring_rows_support_pause_and_resume_status():
    html = (ROOT / "app/static/index.html").read_text(encoding="utf-8")
    js = (ROOT / "app/static/app.js").read_text(encoding="utf-8")
    assert 'id="recurring-count-note"' in html
    assert 'STATUS</th>' in html
    assert "Pausar" in js and "Reativar" in js
    assert "body:JSON.stringify({active:!active})" in js


def test_transaction_edit_and_duplicate_load_selected_row_not_only_latest_thousand():
    js = (ROOT / "app/static/app.js").read_text(encoding="utf-8")
    assert "api(`/transactions/${transactionId}`)" in js
    assert "api(`/transactions/${edit.dataset.editTx}`)" in js
    assert "api(`/transactions/${selected.id}/installments`)" in js
    assert "A divisão por categorias não é copiada automaticamente" in js


def test_installment_form_uses_only_quantity_and_amount_mode():
    html = (ROOT / "app/static/index.html").read_text(encoding="utf-8")
    assert 'name="installments_total"' in html
    assert 'name="installment_amount_mode"' in html
    assert 'value="purchase_total">Valor total da compra' in html
    assert 'value="per_installment">Valor de cada parcela' in html
    assert 'name="installments_remaining"' not in html
    assert 'name="installment_start_number"' not in html


def test_transaction_history_has_payment_method_filter_wired_to_paginated_api():
    html = (ROOT / "app/static/index.html").read_text(encoding="utf-8")
    js = (ROOT / "app/static/app.js").read_text(encoding="utf-8")
    assert 'id="tx-payment-filter"' in html
    assert "Todas as formas</option>" in html  # shortened in 1.9.0 so it fits the filter grid
    assert "function fillPaymentMethodFilter()" in js
    assert "params.set('payment_method_id'" in js
    assert "#tx-payment-filter" in js


def test_web_assistant_preview_discloses_learned_category_suggestion():
    js = (ROOT / "app/static/app.js").read_text(encoding="utf-8")
    assert "if(parsed.category_learning)" in js
    assert "Categoria aprendida de uma correção sua anterior." in js
    assert "lançamento semelhante" in js
