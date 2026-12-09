import json

from solaceo_autonomous import operations


def test_logreg_on_embeddings_groups_and_separates(tmp_path):
    rows = []
    for g in range(6):
        rows.append({"text": f"listen {g}", "strategy": "reflective_listening", "pair_id": f"p{g}"})
        rows.append({"text": f"plan {g}", "strategy": "action_planning", "pair_id": f"p{g}"})
    path = tmp_path / "d.jsonl"
    path.write_text("\n".join(json.dumps(r) for r in rows))

    def encoder(texts):
        return [[1.0, 0.1 * i] if t.startswith("listen") else [0.0, 1.0 + 0.1 * i] for i, t in enumerate(texts)]

    result = operations.OPERATIONS["embedding_logreg_grouped_v1"](path, encoder=encoder)
    assert result["model_id"] == "minilm-logreg-v1-grouped"
    assert result["metrics"]["accuracy"] == 1.0
    assert set(result["models"]) == {"minilm-logreg-v1-grouped", "minilm-logreg-v1"}
