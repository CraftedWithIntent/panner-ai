"""Exercise name selection from the CLI through reporting without real HTTP calls."""

import json
from unittest.mock import patch
from xml.etree import ElementTree

import httpx
import pytest
from typer.testing import CliRunner

from panner_ai.cli import app


@pytest.fixture
def suite(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    path = tmp_path / "suite.yaml"
    path.write_text(
        """name: example
description: offline test suite
agent_url: https://example.org
test_cases:
  - name: login_smoke
    payload: {id: 1}
    assertions: []
  - name: slow
    payload: {id: 2}
    assertions: []
  - name: smoke_cart
    payload: {id: 3}
    assertions: []
"""
    )
    return ["run", str(path)]


def test_substring_filter_limits_requests_reports_and_baseline(suite, tmp_path):
    (tmp_path / "baseline.json").write_text('{"slow": 1, "login_smoke": 1, "smoke_cart": 0}')
    with patch("httpx.AsyncClient.post", return_value=httpx.Response(200, json={})) as post:
        result = CliRunner().invoke(app, [*suite, "--filter", "smoke", "-r", "terminal,json"])

    assert result.exit_code == 0, result.output
    assert [call.kwargs["json"] for call in post.await_args_list] == [{"id": 1}, {"id": 3}]
    assert "Passed: 2/2" in result.output
    assert "slow" not in result.output
    report = json.loads((tmp_path / "results.json").read_text())
    assert [case["test_name"] for case in report["test_reports"]] == ["login_smoke", "smoke_cart"]
    assert report["baseline_delta"] == {"login_smoke": 0, "smoke_cart": 1}


def test_regex_filter_reports_selected_failure(suite, tmp_path):
    (tmp_path / "baseline.json").write_text('{"slow": 1}')
    with patch("httpx.AsyncClient.post", return_value=httpx.Response(503, json={})) as post:
        result = CliRunner().invoke(app, [*suite, "--filter", "^sl.*w$", "-r", "terminal,junit"])

    assert result.exit_code == 1
    post.assert_awaited_once()
    assert post.await_args.kwargs["json"] == {"id": 2}
    assert "Failed: 1/1" in result.output
    tree = ElementTree.parse(tmp_path / "junit-results.xml")
    case, = tree.findall(".//testcase")
    assert case.get("name") == "slow"
    assert case.find("failure") is not None


@pytest.mark.parametrize("pattern, error", [("[", "Invalid --filter"), ("missing", "No test cases")])
def test_unusable_filter_fails_before_network_access(suite, pattern, error):
    with patch("httpx.AsyncClient") as client:
        result = CliRunner().invoke(app, [*suite, "--filter", pattern])

    assert result.exit_code != 0
    assert error in result.output
    client.assert_not_called()
