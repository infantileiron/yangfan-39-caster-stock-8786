from src.business.demo import demo_rows
from tests.conftest import auth, setup_dataset, shift


def test_shift_returns_at_most_twelve_and_splits_arms(client):
    dataset, reviewer = setup_dataset(client)
    response = shift(client, reviewer, dataset["id"], "2026-12-02")
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["created"] is True
    assert len(body["samples"]) <= 12
    reasons = [item["reason"] for item in body["samples"]]
    assert reasons.count("risk") + reasons.count("random") == len(body["samples"])
    assert reasons.count("random") >= 5
    assert body["estimator"]["type"] in {"heuristic", "logistic"}
    assert body["estimate"]["status"] == "insufficient"


def test_rerun_of_same_shift_returns_frozen_sample(client):
    dataset, reviewer = setup_dataset(client)
    first = shift(client, reviewer, dataset["id"], "2026-12-02").json()
    second = shift(client, reviewer, dataset["id"], "2026-12-02").json()
    assert second["created"] is False
    assert second["id"] == first["id"]
    assert second["samples"] == first["samples"]
    # A different shift key draws from the never-picked pool, not the same rows.
    third = shift(client, reviewer, dataset["id"], "2026-12-03").json()
    assert third["created"] is True
    first_ids = {item["sample_id"] for item in first["samples"]}
    third_ids = {item["sample_id"] for item in third["samples"]}
    assert not first_ids & third_ids


def test_verdicts_drive_estimate_and_late_verdicts_train_next_shift(client):
    dataset, reviewer = setup_dataset(client)
    opened = shift(client, reviewer, dataset["id"], "day-1").json()
    random_ids = [item["sample_id"] for item in opened["samples"] if item["reason"] == "random"]
    risk_ids = [item["sample_id"] for item in opened["samples"] if item["reason"] == "risk"]

    # Before the random arm is resolved the estimate must refuse to guess.
    assert opened["estimate"]["status"] == "insufficient"

    for index, sample_id in enumerate(random_ids):
        response = client.post(
            f"/api/audits/shifts/{opened['id']}/verdicts", headers=reviewer,
            json={"sample_id": sample_id, "incorrect": index < 2, "note": "核对实物"},
        )
        assert response.status_code == 200, response.text
    for sample_id in risk_ids[:2]:
        client.post(
            f"/api/audits/shifts/{opened['id']}/verdicts", headers=reviewer,
            json={"sample_id": sample_id, "incorrect": True, "note": "风险层"},
        )

    final = client.get(f"/api/audits/shifts/{opened['id']}", headers=reviewer).json()
    estimate = final["estimate"]
    assert estimate["status"] == "ok"
    assert estimate["random_checked"] == len(random_ids)
    assert estimate["random_flagged"] == 2
    # Risk-arm flags must never leak into the extrapolation.
    assert estimate["rate"] == round(2 / len(random_ids), 4)
    assert estimate["pending_verdicts"] == len(opened["samples"]) - len(random_ids) - 2
    assert set(final["pending"]) == {
        item["sample_id"] for item in final["samples"] if item["verdict"] is None
    }
    assert len(final["pending"]) == estimate["pending_verdicts"]

    # The next shift trains on everything verified so far, including late rows.
    next_shift = shift(client, reviewer, dataset["id"], "day-2").json()
    assert next_shift["estimator"]["training_records"] == len(random_ids) + 2
    assert next_shift["estimator"]["type"] == "logistic"
    assert next_shift["estimator"]["trained_on"] == len(random_ids) + 2


def test_late_verdict_is_folded_into_next_training_only(client):
    dataset, reviewer = setup_dataset(client)
    first = shift(client, reviewer, dataset["id"], "day-1").json()
    second = shift(client, reviewer, dataset["id"], "day-2").json()
    frozen = [item["sample_id"] for item in second["samples"]]

    # A verdict lands for the earlier shift after the later shift was frozen.
    late_id = first["samples"][0]["sample_id"]
    client.post(
        f"/api/audits/shifts/{first['id']}/verdicts", headers=reviewer,
        json={"sample_id": late_id, "incorrect": True, "note": "迟到核查"},
    )
    still = client.get(f"/api/audits/shifts/{second['id']}", headers=reviewer).json()
    assert [item["sample_id"] for item in still["samples"]] == frozen
    assert still["estimate"]["pending_verdicts"] == len(frozen)

    third = shift(client, reviewer, dataset["id"], "day-3").json()
    assert third["estimator"]["training_records"] == 1
    assert third["estimator"]["late_records"] == 1


def test_verdict_must_belong_to_shift_sample(client):
    dataset, reviewer = setup_dataset(client)
    opened = shift(client, reviewer, dataset["id"], "day-1").json()
    response = client.post(
        f"/api/audits/shifts/{opened['id']}/verdicts", headers=reviewer,
        json={"sample_id": "not-a-sample", "incorrect": False, "note": ""},
    )
    assert response.status_code == 422


def test_verdict_cannot_be_recorded_twice(client):
    dataset, reviewer = setup_dataset(client)
    opened = shift(client, reviewer, dataset["id"], "day-1").json()
    sample_id = opened["samples"][0]["sample_id"]
    body = {"sample_id": sample_id, "incorrect": False, "note": ""}
    assert client.post(f"/api/audits/shifts/{opened['id']}/verdicts", headers=reviewer, json=body).status_code == 200
    assert client.post(f"/api/audits/shifts/{opened['id']}/verdicts", headers=reviewer, json=body).status_code == 409


def test_roles_and_limits(client):
    dataset, reviewer = setup_dataset(client)
    analyst = auth(client, "analyst")
    viewer = auth(client, "viewer")
    assert shift(client, analyst, dataset["id"], "x").status_code == 403
    assert shift(client, viewer, dataset["id"], "x").status_code == 403
    assert shift(client, reviewer, dataset["id"], "x", max_samples=13).status_code == 422
    assert shift(client, reviewer, "0" * 36, "x").status_code == 404


def test_new_export_does_not_resample_settled_reports(client):
    dataset, reviewer = setup_dataset(client)
    first = shift(client, reviewer, dataset["id"], "day-1").json()
    settled = first["samples"][0]
    client.post(
        f"/api/audits/shifts/{first['id']}/verdicts", headers=reviewer,
        json={"sample_id": settled["sample_id"], "incorrect": True, "note": ""},
    )
    # A next-day export re-ships the same history under fresh sample ids.
    renamed = [
        {**row, "sample_id": f"EXPORT2-{index:04}"} for index, row in enumerate(demo_rows())
    ]
    next_dataset, _ = setup_dataset(client, name="次日导出.csv", rows=renamed)
    reopened = shift(client, reviewer, next_dataset["id"], "day-2").json()
    assert (settled["sku"], settled["day"]) not in {
        (item["sku"], item["day"]) for item in reopened["samples"]
    }
    assert all(item["sample_id"].startswith("EXPORT2-") for item in reopened["samples"])


def test_small_dataset_marks_estimate_unavailable(client):
    rows = [
        {"sample_id": "a1", "sku": "QF-75B", "kind": "领用", "day": "2026-11-01", "used": 2,
         "on_hand": None, "on_order": None, "reserved": None},
        {"sample_id": "a2", "sku": "QF-75B", "kind": "领用", "day": "2026-11-02", "used": 0,
         "on_hand": None, "on_order": None, "reserved": None},
        {"sample_id": "a3", "sku": "QF-75B", "kind": "领用", "day": "2026-11-03", "used": 4,
         "on_hand": None, "on_order": None, "reserved": None},
    ]
    dataset, reviewer = setup_dataset(client, name="小样本.csv", rows=rows)
    body = shift(client, reviewer, dataset["id"], "day-1").json()
    assert len(body["samples"]) == 3
    assert body["estimate"]["status"] == "insufficient"
    assert body["estimate"]["estimated_missed"] is None
