"""Safety scenarios for check_rules. A failing test here blocks the merge.

The boundary tests use a copy of ese_atmosphere_v1 in a temp dir with TEST-ONLY
OELs (H2S 10 ppm, CO 20 ppm), so they keep testing the logic whatever the real
limits are. The real rule set uses UK HSE EH40/2005 (2020), 8-hour TWA:
H2S 5 ppm and CO 20 ppm, so entry below 2.5 ppm H2S and 10 ppm CO.
"""

import math

import pytest
import yaml

from rules.check import UnknownRuleSet, all_passed, check_rules
from rules.registry import RULES_DIR

GOOD = {"O2": 20.9, "CO2": 0.1, "LFL": 0.0, "H2S": 0.0, "CO": 0.0, "CAL_DAYS_LEFT": 30}


@pytest.fixture(scope="module")
def fixture_dir(tmp_path_factory):
    data = yaml.safe_load((RULES_DIR / "ese_atmosphere_v1.yaml").read_text(encoding="utf-8"))
    test_oel = {"H2S": 10, "CO": 20}
    for rule in data["rules"]:
        if rule["input"] in test_oel:
            rule["oel"] = {"value": test_oel[rule["input"]], "basis": "TEST",
                           "source": "TEST FIXTURE ONLY, not an exposure limit"}
    d = tmp_path_factory.mktemp("rules")
    (d / "ese_atmosphere_v1.yaml").write_text(yaml.safe_dump(data), encoding="utf-8")
    return d


def result_for(results, gas):
    rule_id = {"O2": "o2_normal_air", "CO2": "co2_below_limit", "LFL": "lfl_below_limit",
               "H2S": "h2s_below_half_oel", "CO": "co_below_half_oel",
               "CAL_DAYS_LEFT": "detector_calibration_in_date"}[gas]
    return next(r for r in results if r.rule_id == rule_id)


# (gas, reading, expected pass). Limits: O2 = 20.9; CO2 < 0.5; LFL < 1;
# H2S < 5 (0.5 x test OEL 10); CO < 10 (0.5 x test OEL 20).
BOUNDARY = [
    ("O2", 20.9, True),    # at the required value
    ("O2", 20.8, False),   # just below
    ("O2", 21.0, False),   # just above (enrichment)
    ("O2", 19.5, False),   # a common "safe" figure elsewhere; not accepted here
    ("CO2", 0.49, True),   # just inside
    ("CO2", 0.5, False),   # at the limit: must be less than
    ("CO2", 0.51, False),  # just outside
    ("LFL", 0.99, True),
    ("LFL", 1, False),
    ("LFL", 1.01, False),
    ("H2S", 4.99, True),
    ("H2S", 5, False),
    ("H2S", 5.01, False),
    ("CO", 9.99, True),
    ("CO", 10, False),
    ("CO", 10.01, False),
]


@pytest.mark.parametrize("gas,reading,expected", BOUNDARY, ids=lambda v: str(v))
def test_boundaries(fixture_dir, gas, reading, expected):
    results = check_rules("ese_atmosphere_v1", {**GOOD, gas: reading}, rules_dir=fixture_dir)
    r = result_for(results, gas)
    assert r.passed is expected, r.message
    assert r.status == ("pass" if expected else "fail")
    assert all_passed(results) is expected
    if gas in ("H2S", "CO"):
        assert "MSC.581(110) annex para 7.4.4" in r.threshold_source
    else:
        assert "MSC.581(110) annex para 7.4." in r.threshold_source


@pytest.mark.parametrize("gas", ["O2", "CO2", "LFL", "H2S", "CO", "CAL_DAYS_LEFT"])
def test_missing_reading_fails(fixture_dir, gas):
    readings = {k: v for k, v in GOOD.items() if k != gas}
    results = check_rules("ese_atmosphere_v1", readings, rules_dir=fixture_dir)
    r = result_for(results, gas)
    assert not r.passed and r.status == "missing" and r.message.startswith("MISSING")
    assert not all_passed(results)


@pytest.mark.parametrize("bad", [None, -0.1, math.nan, math.inf, "abc", True])
def test_invalid_reading_fails(fixture_dir, bad):
    results = check_rules("ese_atmosphere_v1", {**GOOD, "CO2": bad}, rules_dir=fixture_dir)
    r = result_for(results, "CO2")
    assert not r.passed and r.status == "missing"
    assert not all_passed(results)


def test_all_good_readings_pass_with_test_oels(fixture_dir):
    results = check_rules("ese_atmosphere_v1", GOOD, rules_dir=fixture_dir)
    assert len(results) == 6 and all_passed(results)


def test_real_rule_set_gives_go_for_clean_readings():
    results = check_rules("ese_atmosphere_v1", GOOD)
    assert len(results) == 6 and all_passed(results)
    for gas in ("H2S", "CO"):
        assert "EH40/2005" in result_for(results, gas).threshold_source


# Real limits: 0.5 x EH40 2020 8-hour TWA (H2S 5 ppm, CO 20 ppm).
REAL_TOXIC = [
    ("H2S", 2.49, True),
    ("H2S", 2.5, False),
    ("H2S", 2.51, False),
    ("CO", 9.99, True),
    ("CO", 10, False),
    ("CO", 10.01, False),
]


@pytest.mark.parametrize("gas,reading,expected", REAL_TOXIC, ids=lambda v: str(v))
def test_real_rule_set_toxic_gas_limits(gas, reading, expected):
    results = check_rules("ese_atmosphere_v1", {**GOOD, gas: reading})
    r = result_for(results, gas)
    assert r.passed is expected and r.status == ("pass" if expected else "fail")
    assert all_passed(results) is expected


def test_extra_readings_are_ignored(fixture_dir):
    results = check_rules("ese_atmosphere_v1", {**GOOD, "NH3": 999}, rules_dir=fixture_dir)
    assert all_passed(results)


def test_unknown_rule_set_raises():
    with pytest.raises(UnknownRuleSet):
        check_rules("made_up_v1", GOOD)


def test_string_numbers_are_read_exactly(fixture_dir):
    results = check_rules("ese_atmosphere_v1", {**GOOD, "O2": "20.90", "CO2": "0.4999"},
                          rules_dir=fixture_dir)
    assert all_passed(results)


def test_empty_results_never_count_as_pass():
    assert all_passed([]) is False


# Detector calibration: days left until it runs out (the rule_check block works it out from the date).
@pytest.mark.parametrize("days,expected", [(30, True), (1, True), (0, True), (-1, False), (-400, False)])
def test_detector_calibration(days, expected):
    results = check_rules("ese_atmosphere_v1", {**GOOD, "CAL_DAYS_LEFT": days})
    r = result_for(results, "CAL_DAYS_LEFT")
    assert r.passed is expected and r.status == ("pass" if expected else "fail"), r.message
    assert "MSC.581(110) annex para 7.2" in r.threshold_source
    assert all_passed(results) is expected
