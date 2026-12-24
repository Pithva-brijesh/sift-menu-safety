from app.llm import Prediction, SQLiteCache, combine, tag_with_llm
from app.tagger import Diet, Dish, Status, classify


def prediction(dish, diet=Diet.VEG, nuts=Status.NOT_DETECTED, dairy=Status.NOT_DETECTED,
               gluten=Status.NOT_DETECTED, evidence=None):
    return Prediction(
        dish_id=dish.dish_id,
        diet=diet,
        allergens={"nuts": nuts, "dairy": dairy, "gluten": gluten},
        evidence=evidence or {"nuts": [], "dairy": [], "gluten": []},
        missing_information=[],
    )


class FakeClient:
    def __init__(self, factory):
        self.factory = factory
        self.calls = 0

    def predict_batch(self, dishes):
        self.calls += 1
        return [self.factory(item) for item in dishes]


def test_rule_contains_cannot_be_removed_by_llm():
    dish = Dish("x", "Test Kitchen", "Paneer bowl", "Paneer with tomato.")
    model = prediction(dish, dairy=Status.NOT_DETECTED)
    tag = combine(classify(dish), model, dish)
    assert tag.allergens["dairy"] == "CONTAINS"
    assert "RULE_LLM_DISAGREE" in tag.review_reasons
    assert not tag.auto_approved


def test_disagreement_keeps_more_cautious_diet_and_routes_to_review():
    dish = Dish("x", "Test Kitchen", "Chicken bowl", "Chicken and rice.")
    tag = combine(classify(dish), prediction(dish, diet=Diet.VEG), dish)
    assert tag.diet == "NON_VEG"
    assert "RULE_LLM_DISAGREE" in tag.review_reasons


def test_bad_evidence_fails_closed(tmp_path):
    dish = Dish("x", "Test Kitchen", "Paneer bowl", "Paneer with tomato.")
    client = FakeClient(lambda item: prediction(
        item, dairy=Status.CONTAINS,
        evidence={"nuts": [], "dairy": ["secret milk"], "gluten": []},
    ))
    tag = tag_with_llm([dish], client, SQLiteCache(tmp_path / "cache.db"))[0]
    assert tag.allergens["dairy"] == "CONTAINS"  # rule evidence survives
    assert tag.allergens["nuts"] == "UNKNOWN"
    assert "LLM_FAILED" in tag.review_reasons
    assert not tag.auto_approved


def test_provider_failure_fails_closed(tmp_path):
    class BrokenClient:
        def predict_batch(self, dishes):
            raise TimeoutError("offline")

    dish = Dish("x", "Test Kitchen", "Paneer bowl", "Paneer with tomato.")
    tag = tag_with_llm([dish], BrokenClient(), SQLiteCache(tmp_path / "cache.db"))[0]
    assert tag.allergens["dairy"] == "CONTAINS"
    assert tag.allergens["nuts"] == "UNKNOWN"
    assert "LLM_FAILED" in tag.review_reasons


def test_sqlite_cache_avoids_second_provider_call_and_reuses_duplicate_text(tmp_path):
    cache = SQLiteCache(tmp_path / "cache.db")
    first = Dish("x", "Test Kitchen", "Rice bowl", "Rice and tomato.")
    second = Dish("y", "Test Kitchen", "Rice bowl", "Rice and tomato.")
    client = FakeClient(lambda item: prediction(item))
    result = tag_with_llm([first], client, cache)
    assert result[0].auto_approved
    second_result = tag_with_llm([second], client, cache)
    assert second_result[0].dish_id == "y"
    assert client.calls == 1


def test_cache_rechecks_evidence_after_normalization(tmp_path):
    cache = SQLiteCache(tmp_path / "cache.db")
    first = Dish("x", "Test Kitchen", "Paneer bowl", "Rice and tomato.")
    variant = Dish("y", "Test Kitchen", "Panir bowl", "Rice and tomato.")
    client = FakeClient(lambda item: prediction(
        item, dairy=Status.CONTAINS,
        evidence={"nuts": [], "dairy": [item.dish_name.split()[0]], "gluten": []},
    ))
    tag_with_llm([first], client, cache)
    tag_with_llm([variant], client, cache)
    assert client.calls == 2
