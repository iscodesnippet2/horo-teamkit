import json

from hermes_teamkit import tools

CARD = dict(title="t", assignee="t-worker", purpose="p", facts="f", steps="s", done_when="d", report="r")


def _call(fn, **args):
    return json.loads(fn(args))


def test_open_card_requires_creator_and_sections(board, cfg, as_profile):
    as_profile("t-worker")
    assert not _call(tools.open_card, board=board, **CARD)["ok"]
    as_profile("t-owner")
    assert "facts" in _call(tools.open_card, board=board, **{**CARD, "facts": " "})["error"]
    assert _call(tools.open_card, board=board, **CARD)["ok"]


def test_path_card_needs_criteria(board, cfg, as_profile):
    as_profile("t-owner")
    assert not _call(tools.open_card, board=board, kind="path", **CARD)["ok"]
    made = _call(tools.open_card, board=board, kind="path", criteria={"supported": "a", "refuted": "b"}, **CARD)
    assert made["title"].startswith("路徑:")
    body = tools.build_card_body({**CARD, "criteria": {"supported": "a", "refuted": "b"}}, "path")
    assert body.index("判定條件") < body.index("完成條件")


def test_ledger_needs_evidence_and_independent_replication(board, cfg, as_profile, tmp_path):
    evidence = tmp_path / "out.txt"
    evidence.write_text("0.42")
    as_profile("t-worker")
    assert not _call(tools.ledger_add, board=board, claim="c", status="SUPPORTED", artifacts=[])["ok"]
    assert not _call(tools.ledger_add, board=board, claim="c", status="MAYBE", artifacts=[str(evidence)])["ok"]
    first = _call(tools.ledger_add, board=board, claim="c", status="SUPPORTED", artifacts=[str(evidence)])
    assert not _call(tools.ledger_add, board=board, claim="r", status="SUPPORTED", artifacts=[str(evidence)],
                     replicates=first["id"])["ok"]
    as_profile("t-replicator")
    assert _call(tools.ledger_add, board=board, claim="r", status="SUPPORTED", artifacts=[str(evidence)],
                 replicates=first["id"])["ok"]
    entries = _call(tools.ledger_query, board=board)["entries"]
    assert entries[0]["replicated"] and not entries[0]["artifacts_changed"]
    evidence.write_text("tampered")
    assert _call(tools.ledger_query, board=board)["entries"][0]["artifacts_changed"]


def test_research_tools_off_without_research(board, cfg, as_profile):
    from hermes_teamkit import config

    config.save(board, {**cfg, "research": False})
    as_profile("t-owner")
    assert not _call(tools.ledger_query, board=board)["ok"]
    assert not _call(tools.open_card, board=board, kind="path", criteria={"supported": "a", "refuted": "b"},
                     **CARD)["ok"]


def test_schemas_match_handlers():
    assert set(tools.SCHEMAS) == set(tools.HANDLERS)
    for name, schema in tools.SCHEMAS.items():
        assert schema["name"] == name
        assert set(schema["parameters"]["required"]) <= set(schema["parameters"]["properties"])
