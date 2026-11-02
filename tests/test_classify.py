import pytest

from screener.classify import classify, is_environmental_claim, rate_sentence
from screener.extract import split_sentences

CASES = [
    ("This watch is carbon neutral thanks to high-quality carbon credits from forestry projects.", "OFFSET_NEUTRALITY"),
    ("We offset all remaining emissions, which makes our shipping climate neutral.", "OFFSET_NEUTRALITY"),
    ("Our new collection is eco-friendly and kind to the planet.", "GENERIC"),
    ("We offer sustainable products for a greener future.", "GENERIC"),
    ("All our products have zero environmental impact.", "OVERSTATED"),
    ("Our flagship store is fully sustainable.", "OVERSTATED"),
    ("Our offices are carbon neutral.", "NEUTRALITY_UNSUPPORTED"),
    ("We aim to become net zero by 2040.", "FUTURE_NO_PLAN"),
    ("We will make our packaging more recyclable in the coming years.", "FUTURE_NO_PLAN"),
    ("We will cut Scope 1 and 2 emissions by 50% by 2030 versus 2019, a target validated by the SBTi.", "FUTURE_WITH_PLAN"),
    ("In 2025, 78% of the electricity used in our factories came from renewable sources.", "SPECIFIC"),
    ("We reduced water use per product by 12% compared with 2022.", "SPECIFIC"),
    ("Our operations emitted 1.2 million tCO2e in 2025.", "SPECIFIC"),
    ("We are committed to protecting the environment in everything we do.", "VAGUE"),
    ("Sustainability is at the heart of our brand.", "VAGUE"),
]


@pytest.mark.parametrize("text,expected", CASES)
def test_categories(text, expected):
    assert is_environmental_claim(text), text
    assert classify(text).category == expected


@pytest.mark.parametrize("text", [
    "Climate change may increase the frequency of extreme weather events in Asia.",
    "The board met eleven times during the financial year to discuss strategy.",
    "What does net zero mean for the fashion industry?",
])
def test_not_a_claim(text):
    assert not rate_sentence(text).is_claim


def test_green_electricity_is_not_generic():
    r = classify("Our stores in Germany use green electricity supplied under long-term contracts.")
    assert r.category != "GENERIC"


def test_sentence_splitter_keeps_decimals():
    parts = split_sentences("Emissions fell by 2.5% in 2025. We aim for more, e.g. in logistics.")
    assert parts == ["Emissions fell by 2.5% in 2025.", "We aim for more, e.g. in logistics."]


def test_negated_offset_is_not_offset_neutrality():
    assert classify("Our factories are carbon neutral without using offsets.").category != "OFFSET_NEUTRALITY"
    assert classify("We do not use carbon credits to claim that our shoes are climate neutral.").category != "OFFSET_NEUTRALITY"


# --- rule fixes after the first real run (results/rule_changes.md) ---
from screener.classify import rate_sentence as _rate
from screener.extract import split_sentences, _is_heading


def test_f1_green_proper_names_are_not_generic():
    r = _rate("These solar projects were Duke Energy's first Green Source Rider projects to become operational.")
    assert r.category != "GENERIC"
    assert _rate("Our green products are kind to the planet.").category == "GENERIC"


def test_f2_net_zero_path_is_not_a_neutrality_claim():
    r = _rate("ASUS is working with value chain partners to jointly accelerate its net-zero transformation.")
    assert r.category not in ("NEUTRALITY_UNSUPPORTED", "OFFSET_NEUTRALITY")
    r = _rate("ASUS also monitors SBTi v2.0 developments on high-quality carbon credits and net-zero pathways.")
    assert r.category != "OFFSET_NEUTRALITY"
    assert _rate("Our offices are carbon neutral.").category == "NEUTRALITY_UNSUPPORTED"
    assert _rate("We offset all remaining emissions, making our shipping climate neutral.").category == "OFFSET_NEUTRALITY"


def test_f3_offsets_for_residual_emissions_only():
    r = _rate("ASUS follows the Net-Zero Standard of the SBTi, with carbon offsetting used only to address residual emissions.")
    assert r.category != "OFFSET_NEUTRALITY"


def test_f4_whole_range_with_figure_is_specific():
    r = _rate("Our new packaging modules covered the entire product series, improving transport efficiency by 25%.")
    assert r.category == "SPECIFIC"
    assert _rate("All our products are designed with the environment in mind.").category == "OVERSTATED"


def test_f5_bullets_split_sentences():
    parts = split_sentences("Targets 2025 д Reduce emissions of key suppliers by 30% by 2025 д 60% of key suppliers use renewable energy")
    assert any(p.startswith("Reduce emissions") for p in parts) and any(p.startswith("60% of key") for p in parts)


def test_f6_will_continue_is_vague_not_a_target():
    assert _rate("We will continue to monitor regulations to reduce risks to workers and the environment.").category == "VAGUE"


def test_f7_headings_are_skipped():
    assert _is_heading("Green Manufacturing and Logistics")
    assert not _is_heading("Our green products are kind to the planet.")


def test_f8_green_transition_is_not_generic():
    assert _rate("We support customers in the green transition of their operations.").category != "GENERIC"


def test_f9_company_name_counts_as_self_reference():
    s = ("In 2025, ASUS set and secured validation of a more ambitious SBTi Net-Zero target, committing to reduce "
         "Scope 1 and Scope 2 emissions by 90% by 2050.")
    assert not _rate(s).is_claim                         # without the company name: no "we/our" -> missed
    assert _rate(s, company="ASUS").category == "FUTURE_WITH_PLAN"
