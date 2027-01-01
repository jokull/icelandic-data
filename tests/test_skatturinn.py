import asyncio

import pytest

from scripts import skatturinn


def test_company_lookup_rejects_blank_search_form():
    with pytest.raises(RuntimeError, match="blank search form"):
        skatturinn._company_name_from_page(
            '<form action="/fyrirtaekjaskra/leit"><input name="kt"></form>',
            "5402062010",
        )


def test_company_lookup_extracts_name_and_validates_kennitala():
    html = "<h1>Festi hf. (540206-2010)</h1>"
    assert skatturinn._company_name_from_page(html, "5402062010") == "Festi hf."


def test_company_lookup_rejects_terms_page():
    with pytest.raises(RuntimeError, match="unexpected company page"):
        skatturinn._company_name_from_page(
            "<h1>Notkunarskilmálar fyrir leitarvélar</h1>", "5402062010"
        )


def test_chain_omits_unavailable_owner_kennitala(monkeypatch):
    async def fake_get_company_info(kennitala):
        return skatturinn.Company(
            kennitala=kennitala,
            name="Example ehf.",
            beneficial_owners=[
                skatturinn.Owner(
                    name="Owner Without KT",
                    birth_year_month="1980-JANÚAR",
                ),
                skatturinn.Owner(
                    name="Owner With KT",
                    kennitala="010180-1234",
                ),
            ],
        )

    monkeypatch.setattr(skatturinn, "get_company_info", fake_get_company_info)

    chain = asyncio.run(skatturinn.map_ownership_chain("5012043070"))

    assert "kennitala" not in chain["owners"][0]
    assert chain["owners"][0]["birth_year_month"] == "1980-JANÚAR"
    assert chain["owners"][1]["kennitala"] == "0101801234"
