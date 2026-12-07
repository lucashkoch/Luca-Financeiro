"""Parser regressions found in the 1.8.0 review."""
import pytest

from app.assistant import heuristic_parse

ACCOUNTS = [
    {"id": 1, "name": "Nubank", "account_type": "checking"},
    {"id": 2, "name": "Caixa", "account_type": "checking"},
    {"id": 3, "name": "Revolut", "account_type": "checking"},
    {"id": 4, "name": "Conta da mãe", "account_type": "savings"},
    {"id": 5, "name": "Reserva de emergência", "account_type": "savings"},
    {"id": 6, "name": "Tesouro", "account_type": "investment"},
]


def parse(text):
    return heuristic_parse(text, ACCOUNTS, 1)


@pytest.mark.parametrize("text,origin,destination", [
    ("transferi 500 da nubank para a caixa", "Nubank", "Caixa"),
    ("mandei 100 pra revolut da caixa", "Caixa", "Revolut"),
    ("passei 30 da caixa pra nubank", "Caixa", "Nubank"),
    ("transferi 50 pra conta da mãe da nubank", "Nubank", "Conta da mãe"),
    ("transferi 100 para caixa", "Nubank", "Caixa"),            # origin = default account
    ("guardei 200 na reserva de emergência", "Nubank", "Reserva de emergência"),
    ("apliquei 1000 no tesouro", "Nubank", "Tesouro"),
    ("investi 500 no tesouro pela caixa", "Caixa", "Tesouro"),
])
def test_transfer_direction_follows_prepositions(text, origin, destination):
    result = parse(text)
    assert result["kind"] == "transfer" and result["ready"], result
    assert (result["from_account_name"], result["to_account_name"]) == (origin, destination)


def test_transfer_with_only_an_origin_still_asks_for_destination():
    result = parse("transferi 100 da caixa")
    assert result["kind"] == "transfer" and not result["ready"]
    assert "conta de destino" in result["missing_fields"]


def test_installments_imply_credit_even_without_saying_it():
    result = parse("comprei um tênis de 600 reais em 3 vezes")
    assert (result["payment_method"], result["installments_total"], result["description"]) == ("credit", 3, "tênis")


def test_refund_words_are_income_unless_an_outflow_verb_is_used():
    assert parse("estorno de 50 no nubank")["kind"] == "income"
    assert parse("recebi estorno de 20")["kind"] == "income"
    assert parse("cashback de 12 na caixa")["kind"] == "income"
    assert parse("paguei 50 de estorno")["kind"] == "expense"


@pytest.mark.parametrize("text,description", [
    ("pix de 30 pro joão", "joão"),
    ("paguei 200 no boleto do condomínio", "condomínio"),
    ("almoço 32 dia 10", "almoço"),
])
def test_descriptions_drop_leftover_connectors_and_dates(text, description):
    assert parse(text)["description"] == description


def test_fuel_station_is_classified_as_vehicle():
    assert parse("gastei cinquenta reais no posto")["category"] == "Veículo"
