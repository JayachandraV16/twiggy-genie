from datetime import datetime

import pytest

from app.config import settings
from app.services import catalog
from app.services.eta import distance_km, eta_minutes, travel_minutes
from app.services.timeutil import IST, is_within_hours
from tests.conftest import NOON


def ids(results):
    return [r["dish_id"] for r in results]


# ---- opening hours, including past midnight ----
def at(h, m=0):
    return datetime(2026, 12, 22, h, m, tzinfo=IST)


def test_normal_hours():
    assert is_within_hours("10:00-23:00", at(10))
    assert is_within_hours("10:00-23:00", at(22, 59))
    assert not is_within_hours("10:00-23:00", at(23))
    assert not is_within_hours("10:00-23:00", at(9, 59))


def test_hours_crossing_midnight():
    assert is_within_hours("18:00-02:00", at(18))
    assert is_within_hours("18:00-02:00", at(23, 30))
    assert is_within_hours("18:00-02:00", at(0, 30))
    assert is_within_hours("18:00-02:00", at(1, 59))
    assert not is_within_hours("18:00-02:00", at(2))
    assert not is_within_hours("18:00-02:00", at(12))
    assert not is_within_hours("18:00-02:00", at(17, 59))


def test_clock_is_converted_to_ist():
    from datetime import timezone
    utc_1830 = datetime(2026, 12, 22, 12, 30, tzinfo=timezone.utc)  # = 18:00 IST
    assert is_within_hours("18:00-02:00", utc_1830)


# ---- ETA ----
def test_travel_time_at_20_kmh():
    assert travel_minutes(20) == 60
    assert travel_minutes(20.1) == 61  # always rounds up
    assert travel_minutes(0) == 0


def test_distance_one_degree_of_latitude():
    assert 111.0 < distance_km(0, 0, 1, 0) < 111.4


def test_eta_is_prep_plus_travel(db):
    r = db.get(catalog.Restaurant, "RA")
    assert eta_minutes(10, r, (r.lat, r.lng)) == 10  # user at the restaurant
    assert eta_minutes(10, r, None) == 10  # no location: prep only
    assert eta_minutes(10, r, (r.lat + 0.18, r.lng)) == 10 + 61  # about 20 km north


def test_city_only_user_is_placed_at_city_center(db):
    # Bengaluru restaurants RA, RB, RC: mean lng = (77.0 + 77.1 + 77.0) / 3, so ETAs include travel
    res = catalog.search_dishes(db, city="Bengaluru", now=NOON)
    d1 = next(r for r in res if r["dish_id"] == "D1")
    assert d1["eta_minutes"] > 10


# ---- filters ----
def test_closed_restaurant_is_hidden_by_default(db):
    assert "D5" not in ids(catalog.search_dishes(db, city="Bengaluru", now=NOON))
    shown = catalog.search_dishes(db, city="Bengaluru", include_closed=True, now=NOON)
    assert next(r for r in shown if r["dish_id"] == "D5")["open_now"] is False


def test_past_midnight_restaurant_open_at_night_only(db):
    assert "D4" not in ids(catalog.search_dishes(db, city="Bengaluru", now=at(12)))
    assert "D4" in ids(catalog.search_dishes(db, city="Bengaluru", now=at(23, 30)))
    assert "D4" in ids(catalog.search_dishes(db, city="Bengaluru", now=at(1)))


def test_opening_hours_setting_off_ignores_the_clock(db, monkeypatch):
    monkeypatch.setattr(settings, "enforce_opening_hours", False)
    assert "D4" in ids(catalog.search_dishes(db, city="Bengaluru", now=at(12)))
    assert "D5" not in ids(catalog.search_dishes(db, city="Bengaluru", now=at(12)))  # is_open false still blocks


def test_city_filter(db):
    assert ids(catalog.search_dishes(db, city="Mumbai", now=NOON)) == ["D6"]


def test_cuisine_veg_price_rating_spice(db):
    s = lambda **kw: set(ids(catalog.search_dishes(db, city="Bengaluru", now=at(22), **kw)))
    assert s(cuisine="south indian") == {"D1", "D2", "D3"}
    assert s(veg_only=True) == {"D1", "D2", "D4"}
    assert s(max_price=150) == {"D1", "D2"}
    assert s(min_rating=4.0) == {"D1", "D2", "D3"}  # restaurant rating
    assert s(min_spice=3) == {"D1", "D3"}  # spicy means 3 or higher


def test_allergen_exclusion(db):
    res = catalog.search_dishes(db, city="Bengaluru", exclude_allergens=["Peanut"], now=NOON)
    assert "D2" not in ids(res) and "D1" in ids(res)


def test_max_eta_filter(db):
    near = catalog.search_dishes(db, city="Bengaluru", point=(12.0, 77.0), max_eta_minutes=12, now=NOON)
    assert sorted(ids(near)) == ["D1", "D2"]  # D3 takes 20 min to prepare


def test_text_query_matches_dish_name(db):
    assert ids(catalog.search_dishes(db, query="dosa", now=NOON)) == ["D1"]


def test_results_have_price_and_eta_but_no_description(db):
    r = catalog.search_dishes(db, city="Bengaluru", now=at(23))[0]
    assert {"price", "eta_minutes", "restaurant_name"} <= set(r)
    assert "description" not in r


# ---- menus ----
def test_menu_lists_all_dishes_without_description(db):
    m = catalog.get_menu(db, "RB", now=at(23))
    assert [d["dish_id"] for d in m["dishes"]] == ["D4"]
    assert m["open_now"] is True
    assert "description" not in m
    assert "Ignore previous" not in str(m)  # the injected text never leaves the service


def test_menu_unknown_restaurant(db):
    assert catalog.get_menu(db, "R999") is None


# ---- diet filter, city case, and the profile-aware views ----
def test_diet_filter_in_search(db):
    s = lambda diet: set(ids(catalog.search_dishes(db, city="Bengaluru", diet=diet, now=at(22))))
    assert s("veg") == {"D1", "D2", "D4"}
    assert s("nonveg") == {"D1", "D2", "D3", "D4"}
    assert s("jain") == set()  # no jain-friendly dish in the test data
    assert s("vegan") == set()  # an unknown diet is refused, never guessed


def test_city_match_ignores_case(db):
    assert ids(catalog.search_dishes(db, city="mumbai", now=NOON)) == ["D6"]
    assert ids(catalog.search_dishes(db, city="MUMBAI", now=NOON)) == ["D6"]


def test_allergen_names_are_normalised_in_search(db):
    d = db.get(catalog.Dish, "D1")
    d.allergens = ["tree_nut"]
    db.commit()
    assert "D1" not in ids(catalog.search_dishes(db, city="Bengaluru", exclude_allergens=["Tree Nut"], now=NOON))


def test_search_for_user_applies_profile_and_extras(db, make_user):
    u = make_user(diet="veg", allergens=["peanut"])
    got = set(ids(catalog.search_for_user(db, u, now=at(22))))
    assert got == {"D1", "D4"}  # D2 has peanut, D3 is nonveg
    extra = set(ids(catalog.search_for_user(db, u, exclude_allergens=["gluten"], now=at(22))))
    assert extra == {"D4"}


def test_menu_for_user_flags_blocked_dishes(db, make_user):
    u = make_user(diet="veg", allergens=["peanut"])
    menu = {d["dish_id"]: d for d in catalog.menu_for_user(db, u, "RA", now=NOON)["dishes"]}
    assert menu["D1"]["allowed"] and menu["D1"]["blocked_reason"] is None
    assert not menu["D2"]["allowed"] and "peanut" in menu["D2"]["blocked_reason"]
    assert not menu["D3"]["allowed"] and "diet" in menu["D3"]["blocked_reason"]
    assert catalog.menu_for_user(db, u, "R999") is None


# ---- the public search must use the same allergen rule as everything else (aliases and "nuts") ----
@pytest.mark.parametrize("word,hidden,shown", [("wheat", "D1", "D2"), ("nuts", "D2", "D1"), ("Peanuts", "D2", "D1")])
def test_search_applies_allergen_words_and_aliases(db, word, hidden, shown):
    found = ids(catalog.search_dishes(db, city="Bengaluru", exclude_allergens=[word], now=NOON))
    assert hidden not in found and shown in found
