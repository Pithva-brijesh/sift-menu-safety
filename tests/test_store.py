from app.store import MenuStore
from app.tagger import Dish, classify


def test_human_decision_survives_same_text_rerun_and_is_audited(tmp_path):
    store = MenuStore(tmp_path / "menu.db")
    dish = Dish("x", "Test Kitchen", "Kaju curry", "Cashew gravy, nut free according to menu.")
    store.save_run([dish], [classify(dish)], "rules-only")
    human = store.decide("x", "approve")
    assert human["source"] == "human"
    assert human["auto_approved"] is True
    assert store.audit()[0]["old_value"]["source"] == "rule"
    assert store.audit()[0]["new_value"]["source"] == "human"
    assert store.audit()[0]["created_at"]

    store.save_run([dish], [classify(dish)], "rules-only")
    assert store.get_all()[0]["source"] == "human"


def test_text_change_clears_human_override(tmp_path):
    store = MenuStore(tmp_path / "menu.db")
    original = Dish("x", "Test Kitchen", "Rice bowl", "Rice, tomato and herbs.")
    store.save_run([original], [classify(original)], "rules-only")
    store.decide("x", "approve")
    changed = Dish("x", "Test Kitchen", "Rice bowl", "Rice, tomato, herbs and cashew.")
    store.save_run([changed], [classify(changed)], "rules-only")
    tag = store.get_all()[0]
    assert tag["source"] == "rule"
    assert tag["allergens"]["nuts"] == "CONTAINS"


def test_bulk_group_requires_identical_restaurant_and_text(tmp_path):
    store = MenuStore(tmp_path / "menu.db")
    first = Dish("x", "Test Kitchen", "Rice bowl", "Rice and tomato.")
    copy = Dish("y", "Test Kitchen", "Rice bowl", "Rice and tomato.")
    other = Dish("z", "Other Kitchen", "Rice bowl", "Rice and tomato.")
    dishes = [first, copy, other]
    store.save_run(dishes, [classify(item) for item in dishes], "rules-only")
    assert store.identical_group(["x", "y"])
    assert not store.identical_group(["x", "z"])
