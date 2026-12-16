import json

from solaceo_autonomous.cycle import DISTILLED_TRAIN_SET, distilled_train_sets


def test_distilled_train_sets_adds_registered_generated_sets(tmp_path):
    reg = tmp_path / "registry.jsonl"
    rows = [
        {"event": "dataset_registered", "dataset_id": "solaceo-distilled-gen-20261214T020000"},
        {"event": "dataset_registered", "dataset_id": "solaceo-challenge-v8"},
        {"event": "dataset_registered", "dataset_id": "solaceo-distilled-gen-20261213T150000"},
        {"event": "dataset_registered", "dataset_id": "solaceo-distilled-hardneg-20261213T142533"},
        {"event": "run_recorded", "dataset_id": "solaceo-distilled-gen-20261299T000000"},
    ]
    reg.write_text("\n".join(json.dumps(r) for r in rows) + "\n")
    assert distilled_train_sets(reg) == [DISTILLED_TRAIN_SET, "solaceo-distilled-gen-20261213T150000",
                                         "solaceo-distilled-gen-20261214T020000",
                                         "solaceo-distilled-hardneg-20261213T142533"]


def test_distilled_train_sets_on_real_registry_starts_with_original():
    assert distilled_train_sets()[0] == DISTILLED_TRAIN_SET
