import subprocess

from hermes_teamkit import gate, hooks, review

PASS = "python3 -c 'pass'"
FAIL = "python3 -c 'print(\"FAILED tests/test_x.py::test_a\"); raise SystemExit(1)'"


def repo(path):
    subprocess.run(["git", "init", "-q", "-b", "main", str(path)], check=True)
    (path / "test_x.py").write_text("def test_a():\n    pass\n\n\ndef test_b():\n    pass\n")
    (path / "x.py").write_text("A = 1\n")
    subprocess.run(["git", "-C", str(path), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(path), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "x"],
                   check=True)
    return subprocess.run(["git", "-C", str(path), "rev-parse", "HEAD"], capture_output=True, text=True,
                          check=True).stdout.strip()


def test_no_checks_or_other_tools_skip_gate(tmp_path):
    assert gate.evaluate("kanban_complete", {"checks": []}, "t1", str(tmp_path)) is None
    assert gate.evaluate("terminal", {"checks": [PASS]}, "t1", str(tmp_path)) is None


def test_failing_check_blocks_with_stable_fingerprint(tmp_path):
    first = gate.evaluate("kanban_complete", {"checks": [PASS, FAIL]}, "t1", str(tmp_path))
    again = gate.evaluate("kanban_request_review", {"checks": [FAIL]}, "t1", str(tmp_path))
    assert first["result"] == "fail" and first["check"] == FAIL and "test_a" in first["tail"]
    assert first["fingerprint"] == again["fingerprint"]
    assert gate.evaluate("kanban_complete", {"checks": [PASS]}, "t1", str(tmp_path))["result"] == "pass"


def test_waiver_skips_gate(tmp_path):
    assert gate.evaluate("kanban_complete", {"checks": [FAIL], "gate_waivers": ["t1"]}, "t1", str(tmp_path)) is None


def test_silencing_is_caught(tmp_path):
    base = repo(tmp_path)
    cfg = {"checks": [PASS], "gate_base": base}
    assert gate.evaluate("kanban_complete", cfg, "t1", str(tmp_path))["result"] == "pass"
    (tmp_path / "x.py").write_text("A = 1  # noqa\n")
    assert gate.evaluate("kanban_complete", cfg, "t1", str(tmp_path))["result"] == "silenced"
    (tmp_path / "x.py").write_text("A = 1\n")
    (tmp_path / "test_x.py").write_text("def test_a():\n    pass\n")
    record = gate.evaluate("kanban_complete", cfg, "t1", str(tmp_path))
    assert record["result"] == "silenced" and "2 個變成 1 個" in record["problems"][0]
    (tmp_path / "test_x.py").write_text("def test_a():\n    pass\n\n\ndef test_b():\n    pass\n")
    (tmp_path / "conftest.py").write_text("")
    assert "conftest.py" in gate.evaluate("kanban_complete", cfg, "t1", str(tmp_path))["problems"][0]
    (tmp_path / "conftest.py").unlink()
    (tmp_path / "new_test.py").write_text("import pytest\n\n\n@pytest.mark.skip\ndef test_c():\n    pass\n")
    assert "new_test.py" in gate.evaluate("kanban_complete", cfg, "t1", str(tmp_path))["problems"][0]


def test_pre_tool_call_blocks_and_logs(board, cfg, as_profile, monkeypatch, tmp_path):
    from hermes_teamkit import config

    config.save(board, {**cfg, "checks": [FAIL]})
    monkeypatch.setenv("HERMES_KANBAN_BOARD", board)
    monkeypatch.setenv("HERMES_KANBAN_TASK", "t_9")
    monkeypatch.setenv("HERMES_KANBAN_WORKSPACE", str(tmp_path))
    as_profile("t-worker")
    blocked = hooks.pre_tool_call("kanban_complete", {"summary": "done"})
    assert blocked["action"] == "block" and "閘門" in blocked["message"]
    config.save(board, {**cfg, "checks": [PASS]})
    assert hooks.pre_tool_call("kanban_request_review", {})["action"] == "modify"
    kinds = [e["type"] for e in review.read_events(board)]
    assert kinds == ["gate_fail", "gate_pass"]
