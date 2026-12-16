from scripts.build_release_decision import release_decision


def test_required_blocker_forces_no_go() -> None:
    outcome = release_decision(
        [
            {"id": "quality", "required": True, "status": "blocked"},
            {"id": "nas", "required": False, "status": "blocked"},
        ]
    )

    assert outcome["decision"] == "no_go"
    assert outcome["blockers"] == ["quality"]
    assert outcome["humanSignaturePresent"] is False


def test_private_local_scope_does_not_block_on_public_release_gates() -> None:
    outcome = release_decision(
        [
            {"id": "license", "category": "license", "required": True, "status": "blocked"},
            {"id": "quality", "category": "quality", "required": True, "status": "blocked"},
            {"id": "human", "category": "governance", "required": True, "status": "blocked"},
        ],
        scope="private_local",
    )

    assert outcome["decision"] == "private_local_ready"
    assert outcome["scope"] == "private_local"
    assert outcome["blockers"] == []
    assert outcome["humanSignatureRequired"] is False
    assert outcome["advisoryGates"] == ["license", "quality", "human"]
