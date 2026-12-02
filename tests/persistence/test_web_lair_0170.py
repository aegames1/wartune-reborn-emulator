"""Quest items on all three source lair waves, without modifying captured maps."""
import copy
import importlib.util

from .test_web_campaigns_0166 import PATH, base, subset, templates

spec = importlib.util.spec_from_file_location('web_lair_0170', PATH.with_name('0170_web_lair_collection.py'))
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)


def fixture():
    row = subset(1201)['maps'][0]['nodes'][1]
    node = m.prev.make_node(row)
    return {'campaign': 1102, 'stages': [[1191, 1192], [1201, 1202]], 'inventado': [1201, 1202],
            'maps': {'1191': {'nodes': []}, '1192': {'nodes': []}, '1201': {'nodes': [node], 'start': [1, 1], 'fog': {}}, '1202': {'nodes': []}},
            'battles': {'120102': base(1201, 2092)}, 'drops': {'120102': [[2100009, 3, 1.0]], '120202': [[2100009, 3, 1.0]]}}


def test_recover_lair_collection():
    old = fixture(); before = copy.deepcopy(old)
    new, reports = m.retry({1102: old}, subset(1201), templates(), {2040103, 2100009})
    assert reports[0]['mode'] == 'layout', reports
    c = new[1102]
    assert c['drops']['120106'] == [[2100009, 12, 1.0]]
    assert '120102' not in c['drops']
    assert c['drops']['120202'] == old['drops']['120202']
    assert [len(w) for w in c['battles']['120106']['reinforce']] == [4, 6]
    assert c['portals']['120104'] == 1202
    assert c['maps']['1191'] == old['maps']['1191']
    assert old == before


def test_reject_unexpected_wave():
    old = fixture(); bundle = copy.deepcopy(subset(1201))
    next(n for n in bundle['maps'][0]['nodes'] if n['Id'] == 120108)['Soldiers'] = '2092,2'
    new, reports = m.retry({1102: old}, bundle, templates(), {2040103, 2100009})
    assert reports[0]['mode'] == 'unchanged'
    assert new == {1102: old}
