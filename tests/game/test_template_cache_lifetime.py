"""Template-derived item caches must not keep retired catalogs alive."""
import gc
import weakref

from wartune_server.game import bag
from wartune_server.templates.repository import GameTemplates


def test_item_caches_do_not_retain_catalog() -> None:
    templates = GameTemplates({})
    ref = weakref.ref(templates)
    assert bag._bands(templates) == {}
    assert bag.random_skill_pool(templates) == []
    del templates
    gc.collect()
    assert ref() is None


def test_item_caches_are_catalog_specific() -> None:
    def catalog(skill: int) -> GameTemplates:
        return GameTemplates({
            "SkillTempInfos": [{"TemplateId": str(skill), "Grades": "1"}],
            "SkillPropertyTempInfos": [{"TemplateId": str(skill)}],
        })

    first, second = catalog(70101), catalog(70201)
    assert bag.random_skill_pool(first) == [70101]
    assert bag.random_skill_pool(second) == [70201]
    assert bag._bands(first) == {701: [[70101]]}
    assert bag._bands(second) == {702: [[70201]]}
