"""Tableaux Grafana (section 15.2) : chaque requête utilise une métrique qui existe vraiment."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

SOURCE = Path("src/aegis/monitoring/metrics.py").read_text(encoding="utf-8")
BOARDS = sorted(Path("monitoring/grafana/dashboards").glob("*.json"))


@pytest.mark.req("ENF-16")
def test_three_dashboards_use_known_metrics() -> None:
    assert len(BOARDS) == 3
    known = set(re.findall(r'"(aegis_\w+)"', SOURCE))
    for board in BOARDS:
        for panel in json.loads(board.read_text(encoding="utf-8"))["panels"]:
            for target in panel["targets"]:
                for name in re.findall(r"aegis_\w+", target["expr"]):
                    assert re.sub(r"_(bucket|count|sum)$", "", name) in known, (board.name, name)
