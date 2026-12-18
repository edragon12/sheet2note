
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"
sys.path.insert(0, str(ROOT / "src"))


@pytest.fixture
def examples():
    return EXAMPLES


@pytest.fixture
def library(tmp_path):
    data = {
        "terms": [
            {"name": "Back Squat", "aliases": ["squat"],
             "links": [{"title": "Back squat video", "url": "https://example.com/back-squat"}],
             "sections": {"Standards": ["Hips below parallel", "Brace first"], "Tips": ["Brace first"]}},
            {"name": "Push-up", "aliases": ["push up"],
             "links": ["https://example.com/push-up", {"title": "Scaling", "url": "https://example.com/push-up-scaling"}],
             "scaling": ["Knee push-up"]},
            {"name": "Run", "match": "count", "links": ["https://example.com/run"]},
            {"name": "Plank", "url": "https://example.com/plank", "standards": ["Brace first", "Hips level"]},
        ]
    }
    p = tmp_path / "links.json"
    p.write_text(json.dumps(data))
    return p
