import json

from ctower.cli import main


def test_run_text_and_json(capsys):
    assert main(["run", "--scenario", "healthy"]) == 0
    assert "none (all indicators healthy)" in capsys.readouterr().out
    assert main(["run", "--scenario", "crisis", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["planned"] and data["recommendations"][0]["id"] == "R-01"


def test_decide_flag_enforces_roles(capsys):
    assert (
        main(
            [
                "run",
                "--scenario",
                "crisis",
                "--decide",
                "R-07:approve:pd1",
                "--decide",
                "R-07:approve:ec1",
            ]
        )
        == 0
    )
    out = capsys.readouterr().out
    assert "cannot decide R-07" in out and "approved (executive_committee)" in out


def test_tools_and_audit(capsys):
    assert main(["tools"]) == 0
    assert out_lines(capsys) >= 11
    assert main(["audit"]) == 0
    assert "chain intact: True" in capsys.readouterr().out


def out_lines(capsys):
    return len([line for line in capsys.readouterr().out.splitlines() if line.strip()])
