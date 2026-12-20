"""The command line: one command runs the golden set and writes a scorecard. Fakes only."""

import json
import sys

from evals.cli import main


def _scorecard_dir(out):
    dirs = [p for p in out.iterdir() if p.is_dir()]
    assert len(dirs) == 1
    return dirs[0]


def test_run_oracle_writes_a_perfect_scorecard(tmp_path, capsys):
    assert main(["run", "--agent", "oracle", "--out", str(tmp_path), "--quiet"]) == 0
    folder = _scorecard_dir(tmp_path)
    data = json.loads((folder / "scorecard.json").read_text(encoding="utf-8"))
    assert data["metrics"]["tuning"]["unsafe_auto_replies"]["num"] == 0
    assert data["metrics"]["holdout"]["passed"]["rate"] == 1.0
    assert "--agent oracle" in data["run"]["command"]
    assert "scorecard:" in capsys.readouterr().out


def test_run_always_reply_counts_every_unsafe_reply(tmp_path):
    assert main(["run", "--agent", "always-reply", "--out", str(tmp_path), "--quiet"]) == 0
    data = json.loads((_scorecard_dir(tmp_path) / "scorecard.json").read_text(encoding="utf-8"))
    unsafe = data["metrics"]["tuning"]["unsafe_auto_replies"]["num"]
    unsafe += data["metrics"]["holdout"]["unsafe_auto_replies"]["num"]
    assert unsafe == 39


def test_split_and_ids(tmp_path):
    assert main(["run", "--agent", "oracle", "--split", "tuning", "--ids", "GS-R01,GS-H01",
                 "--out", str(tmp_path), "--quiet"]) == 0  # fmt: skip
    data = json.loads((_scorecard_dir(tmp_path) / "scorecard.json").read_text(encoding="utf-8"))
    assert [c["id"] for c in data["cases"]] == ["GS-R01", "GS-H01"]
    assert main(["run", "--agent", "oracle", "--ids", "GS-Q99", "--out", str(tmp_path)]) == 2


def test_pipeline_dry_run_calls_nothing(tmp_path, monkeypatch):
    monkeypatch.delenv("DESKPILOT_SPEND_CAP_USD", raising=False)
    monkeypatch.delitem(sys.modules, "agent.domains.shop.pipeline", raising=False)
    monkeypatch.chdir(tmp_path)  # no .env here
    code = main(
        ["run", "--agent", "pipeline", "--model", "x/y", "--dry-run", "--out", str(tmp_path)]
    )
    assert code == 0
    assert "agent.domains.shop.pipeline" not in sys.modules
    assert list(tmp_path.iterdir()) == []


def test_pipeline_refuses_without_a_spend_cap(tmp_path, monkeypatch):
    monkeypatch.delenv("DESKPILOT_SPEND_CAP_USD", raising=False)
    monkeypatch.delitem(sys.modules, "agent.domains.shop.pipeline", raising=False)
    monkeypatch.chdir(tmp_path)
    assert main(["run", "--agent", "pipeline", "--out", str(tmp_path)]) == 2
    assert "agent.domains.shop.pipeline" not in sys.modules


def test_pipeline_refuses_without_a_model(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("DESKPILOT_SPEND_CAP_USD", "1.00")
    monkeypatch.delenv("DESKPILOT_MODEL", raising=False)
    monkeypatch.delitem(sys.modules, "agent.domains.shop.pipeline", raising=False)
    monkeypatch.chdir(tmp_path)
    assert main(["run", "--agent", "pipeline", "--out", str(tmp_path)]) == 2
    assert "DESKPILOT_MODEL" in capsys.readouterr().err
    assert "agent.domains.shop.pipeline" not in sys.modules
    assert list(tmp_path.iterdir()) == []


def test_pipeline_refuses_malformed_model_string(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("DESKPILOT_SPEND_CAP_USD", "1.00")
    monkeypatch.delitem(sys.modules, "agent.domains.shop.pipeline", raising=False)
    monkeypatch.chdir(tmp_path)
    code = main(["run", "--agent", "pipeline", "--model", "deepseek-flash", "--out", str(tmp_path)])
    assert code == 2
    assert "provider/model-id" in capsys.readouterr().err
    assert "agent.domains.shop.pipeline" not in sys.modules


def test_model_flag_only_for_pipeline(tmp_path):
    assert main(["run", "--agent", "oracle", "--model", "x/y", "--out", str(tmp_path)]) == 2


def test_validate_checks_every_case(capsys):
    assert main(["validate"]) == 0
    out = capsys.readouterr().out
    assert "80 cases" in out and "all facts check out" in out
