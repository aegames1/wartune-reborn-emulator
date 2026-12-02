"""Regression for static arrival markers with no BornPoints."""
import copy
import importlib.util

import pytest

from .test_web_campaigns_0166 import BUNDLE, PATH, base, rec, templates

spec = importlib.util.spec_from_file_location('web_arrivals_0167', PATH.with_name('0167_web_arrivals.py'))
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)


def test_real_static_arrival():
    r = rec(1612)
    fixed = m.repair_record(r)
    assert fixed['nodes'][0]['BornPoints'] == '36,15'
    assert not r['nodes'][0]['BornPoints']
    assert m.prev.start_of(fixed['nodes'][0]) == [36, 15]


def test_nonarrival_not_repaired():
    r = copy.deepcopy(rec(1612))
    r['nodes'][0]['SonType'] = 2353
    with pytest.raises(m.prev.Incompatible):
        m.repair_record(r)


def test_retry_actual_map():
    r = rec(1612)
    t = templates()
    nodes = [m.prev.make_node(n) for n in r['nodes']]
    old = {'campaign': 1402, 'stages': [[1611, 1612]], 'inventado': [1612],
           'maps': {'1611': {'nodes': []}, '1612': {'nodes': nodes, 'start': [1, 1], 'fog': {}}},
           'battles': {'161202': base(1612, 2312)}, 'drops': {}}
    bundle = {**BUNDLE, 'maps': [r]}
    before = copy.deepcopy(old)
    new, report = m.retry({1402: old}, bundle, t, {(1402, 1612)})
    assert report[0]['mode'] == 'layout', report
    assert new[1402]['maps']['1612']['start'] == [36, 15]
    assert old == before
    assert new[1402]['maps']['1611'] == old['maps']['1611']
    assert new[1402]['battles']['161204']['heroes'][0]['tempId'] == 1311
    unchanged, report = m.retry({1402: old}, bundle, t, set())
    assert unchanged == {1402: old} and not report
