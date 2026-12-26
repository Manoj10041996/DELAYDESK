"""Policy search: Handbook v5 and the regulation texts, never the superseded handbook."""
import pytest

from starter.policy import POLICY_FILES, search_policy


def search(query):
    return search_policy.invoke({"query": query})


def test_only_documents_in_force_are_searchable():
    assert sorted(POLICY_FILES) == ["cjeu_case_digest.md", "claims_handbook_v5.md", "commission_guidelines_2024.md", "eu261_regulation.md"]


@pytest.mark.parametrize("query, section", [
    ("officer sign-off threshold total payout", "8."),
    ("meal cap alcohol", "7."),
    ("exactly 180 minutes arrival delay", "4.1"),
    ("cancellation notice 14 days", "4.3"),
    ("great-circle distance amount per passenger", "5."),
    ("IBAN checksum", "9."),
    ("staff ticket award miles", "3.3"),
    ("section 6", "6."),
])
def test_the_right_handbook_section_comes_first(query, section):
    assert search(query)["handbook"][0]["section"].startswith(section)


def test_regulation_and_case_law_are_listed_separately():
    result = search("bird strike")
    assert any("C-315/15" in hit["section"] for hit in result["regulation"])
    assert all(hit["source"] != "claims_handbook_v5.md" for hit in result["regulation"])


def test_no_match_is_explicit():
    assert search("zzzz") == {"query": "zzzz", "found": False, "handbook": [], "regulation": []}
