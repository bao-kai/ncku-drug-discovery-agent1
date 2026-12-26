"""A failed replace leaves the last readable report or plan in place."""
from pathlib import Path
import sys
from types import SimpleNamespace

import pytest


def interrupt_replace(monkeypatch, destination):
    original = Path.replace

    def replace(self, target):
        if target == destination:
            raise OSError("interrupted replace")
        return original(self, target)

    monkeypatch.setattr(Path, "replace", replace)


@pytest.mark.parametrize("command,runner", [
    ("plan-query", "run_natural_language_plan_with_report"),
    ("plan-query-staged", "run_staged_plan_with_report"),
])
@pytest.mark.parametrize("fail_report", [True, False])
def test_plan_output_survives_interruption(tmp_path, monkeypatch, command, runner, fail_report):
    import agent

    plan = tmp_path / "plan.json"
    report = plan.with_suffix(".report.json")
    for path in (plan, report):
        path.write_bytes(b'{"previous":true}')
    result = SimpleNamespace(status="passed", model_dump_json=lambda indent: '{"passed":true}',
                             final_plan=SimpleNamespace(model_dump_json=lambda indent: '{"plan":1}'))
    monkeypatch.setattr(agent, runner, lambda *args: result)
    monkeypatch.setattr(sys, "argv", ["agent.py", command, "--question", "test", "--output", str(plan)])
    interrupt_replace(monkeypatch, report if fail_report else plan)
    with pytest.raises(OSError, match="interrupted replace"):
        agent.main()
    assert plan.read_bytes() == b'{"previous":true}'
    assert report.read_bytes() == (b'{"previous":true}' if fail_report else b'{"passed":true}')
    assert set(tmp_path.iterdir()) == {plan, report}


def test_staged_checkpoint_survives_interruption(tmp_path, monkeypatch):
    import staged_planner

    path = tmp_path / "checkpoint.json"
    path.write_bytes(b'{"status":"running"}')
    planner = staged_planner.StagedNaturalLanguagePlanner(object(), object())
    monkeypatch.setattr(staged_planner, "_invoke_with_deadline", lambda *args: {})
    interrupt_replace(monkeypatch, path)
    with pytest.raises(OSError, match="interrupted replace"):
        planner.run_with_report("test", checkpoint_path=path)
    assert path.read_bytes() == b'{"status":"running"}'
    assert list(tmp_path.iterdir()) == [path]
