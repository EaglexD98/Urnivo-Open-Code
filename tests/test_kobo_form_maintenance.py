import copy

import pytest

from scripts.generate_kobo_xlsform import build_survey, build_choices
from scripts.simplify_kobo_form import simplified_content, check_content
from tests.helpers import candidates_frame, master_frame


def previous_asset():
    rows = []
    for index, row in enumerate(build_survey(candidates_frame()).to_dict('records')):
        row['type'] = row['type'].split()[0] if row['type'].startswith('select_one') else row['type'].replace(' ', '_')
        row['label'], row['hint'] = [row['label']], [row['hint']]
        row['$kuid'] = str(index)
        row['$xpath'] = 'group/' + row['name']
        rows.append(row)
    rows.append({'name': 'ausentes', 'type': 'integer', 'required': True, 'label': ['Ausentes']})
    return {'content': {'survey': rows, 'translations': [None],
                        'settings': {'id_string': 'original'},
                        'choices': build_choices(master_frame()).to_dict('records')}}


def test_simplification_preserves_capture_identity_and_choices():
    asset = previous_asset()
    original = copy.deepcopy(asset)
    content = simplified_content(asset, candidates_frame())
    check_content({'content': content}, candidates_frame(), master_frame())
    assert asset == original
    assert content['choices'] == original['content']['choices']
    assert content['settings'] == original['content']['settings']
    assert 'ausentes' not in {row.get('name') for row in content['survey']}
    old_rows = {row['name']: row for row in original['content']['survey']}
    for row in content['survey']:
        assert row.get('$xpath') == old_rows.get(row.get('name', ''), {}).get('$xpath')
    assert not {'numero_acta', 'numero_control'} & {row.get('name') for row in content['survey']}


def test_simplification_refuses_to_remove_unreviewed_questions():
    asset = previous_asset()
    asset['content']['survey'].append({'name': 'extra_question', 'type': 'text'})
    with pytest.raises(ValueError, match='adicionales'):
        simplified_content(asset, candidates_frame())
