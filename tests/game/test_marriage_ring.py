"""Wedding ring progression and satisfaction limits."""

from types import SimpleNamespace
from typing import Any

from wartune_server.game import marriage_ring


class Templates:
    def find(self, table: str, **fields: Any) -> list[dict[str, str]]:
        assert table == "UpGradeTempInfos" and fields["Types"] == "36"
        grade = fields["Grades"]
        return [{"Data": "30", "TemplateId": str(grade * 100)}]


def test_ring_progress_and_satisfaction() -> None:
    templates = Templates()
    assert marriage_ring.advance(templates, 1, 0, 0, 50, lucky_chance=0) == (1, 30, 3)
    assert marriage_ring.advance(templates, 1, 30, 0, 1, lucky_chance=0) == (1, 30, 0)
    assert marriage_ring.advance(templates, 1, 20, 200, 1, lucky_chance=0) == (2, 0, 1)
    assert marriage_ring.advance(templates, 8, 20, 900, 50, lucky_chance=0) == (9, 0, 1)


def test_individual_ring_progress() -> None:
    from wartune_server.domain.models import MarriageState

    m = SimpleNamespace(state=MarriageState.MARRIED, couple='{"rings":{"1":{"grade":3,"gp":20}}}')
    assert marriage_ring.progress(m, 1) == (3, 20)
    assert marriage_ring.progress(m, 2) == (1, 0)
    m.state = MarriageState.DIVORCED
    assert marriage_ring.progress(m, 1) == (0, 0)


def test_cupids_blessing_rolls_per_heart() -> None:
    class HighThreshold(Templates):
        def find(self, table: str, **fields: Any) -> list[dict[str, str]]:
            return [{"Data": "5000", "TemplateId": "0"}]

    rolls = iter([0.09, 0.10, 0.99, 0.0])
    assert marriage_ring.advance(HighThreshold(), 1, 0, 0, 4, roll=lambda: next(rolls)) == (1, 100, 4)
    rolls = iter([0.05] * 50)
    assert marriage_ring.advance(HighThreshold(), 1, 0, 0, 50, roll=lambda: next(rolls)) == (1, 2000, 50)
