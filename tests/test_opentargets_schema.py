"""Every Open Targets query constant vs the pinned release's introspection snapshot; release pin + meta check.

Snapshot + responses: tests/fixtures/opentargets_2612/ (probe records: endpoint, request, HTTP status, response).
Validator = the GraphQL validation rules a query constant can break: field/argument existence, required arguments,
literal and variable types incl. nullability and defaults (spec "All Variable Usages Are Allowed"), input-object
fields, enum values, defined/unused variables, leaf vs object selections. No fragments or directives: none are used.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

import query_opentargets as ot

FIXTURES = Path(__file__).parent / 'fixtures' / 'opentargets_2612'


def _probe(name):
    return json.loads((FIXTURES / f'{name}.json').read_text(encoding='utf-8'))


_SCHEMA = _probe('introspection')['response']['data']['__schema']
_TYPES = {t['name']: t for t in _SCHEMA['types']}
# Introspection meta-fields are implicit (not listed on Query); only `__type` is used here.
_META_FIELDS = {'__type': {'name': '__type', 'args': [{'name': 'name', 'defaultValue': None, 'type': {
    'kind': 'NON_NULL', 'name': None, 'ofType': {'kind': 'SCALAR', 'name': 'String', 'ofType': None}}}],
    'type': {'kind': 'OBJECT', 'name': '__Type', 'ofType': None}}}

# Query constants still written for the legacy 26.09 schema, with their exact errors on 26.12. An entry is removed by
# the change that ports the query; a new or changed error fails here.
LEGACY_SHAPED = {
    'PAIR_EVIDENCE_QUERY': {
        '.disease.evidences: unknown argument enableIndirect',
        '.disease.evidences: unknown argument size',
        '.disease.evidences: unknown argument cursor',
        '.disease.evidences: argument datasourceIds: variable $datasourceIds [String!] not allowed for [Datasource!]',
        '.disease.evidences.cursor: unknown field on EvidencePage',
        '.disease.evidences.rows.pubMedCentralIds: unknown field on Evidence'},
}


# --- parser -------------------------------------------------------------------------------------------------------

_TOKEN = re.compile(r'\s+|,|#[^\n]*|(\.\.\.|[!$():=@\[\]{}|]|-?\d+\.\d+(?:[eE][+-]?\d+)?|-?\d+|"(?:[^"\\]|\\.)*"|'
                    r'[_A-Za-z][_0-9A-Za-z]*)')


def _tokens(text):
    out, pos = [], 0
    while pos < len(text):
        match = _TOKEN.match(text, pos)
        assert match, f'unparsable query text at {text[pos:pos + 20]!r}'
        if match.group(1):
            out.append(match.group(1))
        pos = match.end()
    return out


class _Parser:
    def __init__(self, text):
        self.t, self.i = _tokens(text), 0

    def peek(self):
        return self.t[self.i] if self.i < len(self.t) else None

    def take(self, expected=None):
        token = self.peek()
        assert token is not None and (expected is None or token == expected), f'expected {expected}, got {token}'
        self.i += 1
        return token

    def operation(self):
        if self.peek() == 'query':
            self.take()
            if self.peek() not in ('(', '{'):
                self.take()  # operation name
        variables = {}
        if self.peek() == '(':
            self.take('(')
            while self.peek() != ')':
                self.take('$')
                name = self.take()
                self.take(':')
                var_type = self.type_ref()
                default = None
                if self.peek() == '=':
                    self.take('=')
                    default = self.value()
                variables[name] = (var_type, default)
            self.take(')')
        selection = self.selection_set()
        assert self.peek() is None, f'trailing tokens from {self.peek()}'
        return variables, selection

    def type_ref(self):
        if self.peek() == '[':
            self.take('[')
            inner = ('LIST', self.type_ref())
            self.take(']')
        else:
            inner = ('NAMED', self.take())
        if self.peek() == '!':
            self.take('!')
            return ('NON_NULL', inner)
        return inner

    def value(self):
        token = self.take()
        if token == '$':
            return ('var', self.take())
        if token == '[':
            items = []
            while self.peek() != ']':
                items.append(self.value())
            self.take(']')
            return ('list', items)
        if token == '{':
            fields = {}
            while self.peek() != '}':
                name = self.take()
                self.take(':')
                fields[name] = self.value()
            self.take('}')
            return ('object', fields)
        if token.startswith('"'):
            return ('string', token)
        if re.fullmatch(r'-?\d+', token):
            return ('int', token)
        if re.fullmatch(r'-?\d+\.\d+(?:[eE][+-]?\d+)?', token):
            return ('float', token)
        if token in ('true', 'false'):
            return ('boolean', token)
        if token == 'null':
            return ('null', token)
        return ('enum', token)

    def selection_set(self):
        self.take('{')
        fields = []
        while self.peek() != '}':
            assert self.peek() not in ('...', '@'), 'fragments/directives unsupported by this validator'
            name = self.take()
            if self.peek() == ':':
                self.take(':')
                name = self.take()  # alias -> field name
            args = {}
            if self.peek() == '(':
                self.take('(')
                while self.peek() != ')':
                    arg = self.take()
                    self.take(':')
                    args[arg] = self.value()
                self.take(')')
            children = self.selection_set() if self.peek() == '{' else None
            fields.append((name, args, children))
        self.take('}')
        return fields


# --- validation ---------------------------------------------------------------------------------------------------

def _ref(type_ref):
    """Introspection type ref -> parser shape."""
    if type_ref['kind'] == 'NON_NULL':
        return ('NON_NULL', _ref(type_ref['ofType']))
    if type_ref['kind'] == 'LIST':
        return ('LIST', _ref(type_ref['ofType']))
    return ('NAMED', type_ref['name'])


def _show(ref):
    return {'NON_NULL': lambda r: _show(r[1]) + '!', 'LIST': lambda r: f'[{_show(r[1])}]',
            'NAMED': lambda r: r[1]}[ref[0]](ref)


def _named(ref):
    while ref[0] != 'NAMED':
        ref = ref[1]
    return ref[1]


def _fits(variable, location):
    """Spec AreTypesCompatible: variable type usable where `location` is expected (nullability already relaxed)."""
    if location[0] == 'NON_NULL':
        return variable[0] == 'NON_NULL' and _fits(variable[1], location[1])
    if variable[0] == 'NON_NULL':
        return _fits(variable[1], location)
    if location[0] == 'LIST' or variable[0] == 'LIST':
        return location[0] == variable[0] == 'LIST' and _fits(variable[1], location[1])
    return variable[1] == location[1]


def _variables_in(val):
    if val[0] == 'var':
        return {val[1]}
    items = val[1] if val[0] == 'list' else val[1].values() if val[0] == 'object' else []
    return set().union(*map(_variables_in, items))


def validate(query):
    """Errors of one operation against the snapshot, as path-prefixed strings."""
    variables, selection = _Parser(query).operation()
    errors, used, typed = [], set(), set()
    for name, (var_type, _) in variables.items():
        kind = (_TYPES.get(_named(var_type)) or {}).get('kind')
        if kind not in ('SCALAR', 'ENUM', 'INPUT_OBJECT'):
            errors.append(f'variable ${name}: {_show(var_type)} is not an input type of the schema')
        else:
            typed.add(name)

    def value(where, val, location, location_default):
        if val[0] == 'var':
            used.add(val[1])
            if val[1] not in variables:
                errors.append(f'{where}: undefined variable ${val[1]}')
                return
            var_type, var_default = variables[val[1]]
            if location[0] == 'NON_NULL' and var_type[0] != 'NON_NULL':
                if (var_default is None or var_default[0] == 'null') and not location_default:
                    errors.append(f'{where}: variable ${val[1]} {_show(var_type)} not allowed for {_show(location)}')
                    return
                location = location[1]
            if not _fits(var_type, location):
                errors.append(f'{where}: variable ${val[1]} {_show(var_type)} not allowed for {_show(location)}')
            return
        if location[0] == 'NON_NULL':
            if val[0] == 'null':
                errors.append(f'{where}: null for {_show(location)}')
            else:
                value(where, val, location[1], False)
            return
        if val[0] == 'null':
            return
        if location[0] == 'LIST':
            for item in (val[1] if val[0] == 'list' else [val]):  # input coercion: one item -> list of one
                value(where, item, location[1], False)
            return
        named = _TYPES[location[1]]
        if named['kind'] == 'SCALAR':
            accepted = {'Int': {'int'}, 'Float': {'int', 'float'}, 'String': {'string'}, 'ID': {'string', 'int'},
                        'Boolean': {'boolean'}}.get(named['name'])
            if accepted is not None and val[0] not in accepted:
                errors.append(f'{where}: {val[0]} literal for {named["name"]}')
        elif named['kind'] == 'ENUM':
            if val[0] != 'enum' or val[1] not in {e['name'] for e in named['enumValues']}:
                errors.append(f'{where}: {val[1]} is not a {named["name"]} value')
        elif named['kind'] == 'INPUT_OBJECT':
            if val[0] != 'object':
                errors.append(f'{where}: {val[0]} literal for input {named["name"]}')
                return
            spec = {f['name']: f for f in named['inputFields']}
            for field, field_value in val[1].items():
                if field not in spec:
                    errors.append(f'{where}: unknown input field {named["name"]}.{field}')
                else:
                    value(f'{where}.{field}', field_value, _ref(spec[field]['type']),
                          spec[field]['defaultValue'] is not None)
            for field, f in spec.items():
                if f['type']['kind'] == 'NON_NULL' and f['defaultValue'] is None and field not in val[1]:
                    errors.append(f'{where}: missing required input field {named["name"]}.{field}')

    def select(fields, type_name, path):
        parent = _TYPES[type_name]
        for name, args, children in fields:
            where = f'{path}.{name}'
            field = next((f for f in parent.get('fields') or [] if f['name'] == name), None)
            if field is None and type_name == _SCHEMA['queryType']['name']:
                field = _META_FIELDS.get(name)
            if field is None:
                errors.append(f'{where}: unknown field on {type_name}')
                continue
            spec = {a['name']: a for a in field['args']}
            for arg, arg_value in args.items():
                if arg not in spec:
                    errors.append(f'{where}: unknown argument {arg}')
                    used.update(_variables_in(arg_value))
                else:
                    value(f'{where}: argument {arg}', arg_value, _ref(spec[arg]['type']),
                          spec[arg]['defaultValue'] is not None)
            for arg, a in spec.items():
                if a['type']['kind'] == 'NON_NULL' and a['defaultValue'] is None and arg not in args:
                    errors.append(f'{where}: missing required argument {arg}')
            child = _named(_ref(field['type']))
            leaf = _TYPES[child]['kind'] in ('SCALAR', 'ENUM')
            if children is None and not leaf:
                errors.append(f'{where}: object {child} needs a selection')
            elif children is not None and leaf:
                errors.append(f'{where}: leaf {child} takes no selection')
            elif children is not None:
                select(children, child, where)

    for name, (var_type, default) in variables.items():
        # Spec: a default is a constant (no variable reference, nested ones included) -> checked before value(), which
        # would mark the referenced variable used. Spec "Values of Correct Type": a constant default is an input value
        # of the variable's own type.
        refs = _variables_in(default) if default is not None else set()
        if refs:
            errors.append(f'variable ${name}: default is not constant: ' + ', '.join(f'${r}' for r in sorted(refs)))
        elif default is not None and name in typed:
            value(f'variable ${name}: default', default, var_type, False)
    select(selection, _SCHEMA['queryType']['name'], '')
    errors.extend(f'variable ${name}: defined but unused' for name in variables if name not in used)
    return set(errors)


QUERIES = {name: getattr(ot, name) for name in dir(ot)
           if name.endswith('_QUERY') and isinstance(getattr(ot, name), str)}


def test_every_query_constant_is_collected():
    # Guards the collection itself: a rename to another suffix would silently drop a query from validation.
    assert {'SEARCH_QUERY', 'DISEASE_IDENTITY_QUERY', 'TARGET_IDENTITY_QUERY', 'DISEASE_ALIAS_QUERY',
            'TARGET_ALIAS_QUERY', 'DISEASE_SCOPE_QUERY', 'DISEASE_TARGET_ASSOCIATION_QUERY',
            'DISEASE_TARGET_PAIR_QUERY', 'KNOWN_DRUGS_QUERY', 'TRACTABILITY_QUERY', 'PROTEIN_IDS_QUERY',
            'BASELINE_EXPRESSION_QUERY', 'PAIR_EVIDENCE_QUERY', 'TYPE_INTROSPECTION_QUERY'} <= set(QUERIES)


@pytest.mark.parametrize('name', sorted(QUERIES))
def test_query_constant_is_valid_on_the_pinned_release(name):
    assert validate(QUERIES[name]) == LEGACY_SHAPED.get(name, set())


@pytest.mark.parametrize('name', sorted(QUERIES))
def test_query_constant_selects_release_meta_at_the_root(name):
    _, selection = _Parser(QUERIES[name]).operation()
    meta = [children for field, _, children in selection if field == 'meta']
    assert len(meta) == 1
    selected = {field: children for field, _, children in meta[0]}
    assert 'dataNamespace' in selected
    assert {field for field, _, _ in selected['dataVersion']} == {'year', 'month', 'revision'}


def test_snapshot_is_the_pinned_release():
    # The validator is only meaningful against the pinned release's own schema.
    meta = _probe('meta')
    assert meta['endpoint'] == ot.ENDPOINT
    assert ot.meta_release(meta['response']['data']['meta']) == (ot.DATA_VERSION, ot.DATA_NAMESPACE)
    for name in ('introspection', 'search', 'identity', 'associations'):
        assert _probe(name)['http_status'] == 200 and 'errors' not in _probe(name)['response']
    for name in ('identity', 'associations'):
        assert ot.meta_release(_probe(name)['response']['data']['meta']) == (
            (('year', '26'), ('month', '12'), ('revision', '')), 'platform2612')
    assert ot.DATA_RELEASE == '26.12'


def test_validator_rejects_legacy_search_variable_type():
    # The legacy declaration the 26.12 server still accepted (probe 02): schema-wrong, so caught offline.
    legacy = _probe('search')['request']['query']
    assert validate(legacy) == {
        '.search: argument entityNames: variable $entityNames [String!] not allowed for [EntityType!]'}


@pytest.mark.parametrize('query,error', [
    ('query { target(ensemblId: 1) { id } }', '.target: argument ensemblId: int literal for String'),
    ('query($id: String) { target(ensemblId: $id) { id } }',
     '.target: argument ensemblId: variable $id String not allowed for String!'),
    ('query($id: [String!]) { search(queryString: "x", entityNames: $id) { total } }',
     '.search: argument entityNames: variable $id [String!] not allowed for [EntityType!]'),
    ('query { search(queryString: "x", entityNames: [protein]) { total } }',
     '.search: argument entityNames: protein is not a EntityType value'),
    ('query { search(queryString: "x", page: {offset: 0}) { total } }',
     '.search: argument page: unknown input field Page.offset'),
    ('query { target { id } }', '.target: missing required argument ensemblId'),
    ('query($id: String!) { meta { name } }', 'variable $id: defined but unused'),
    ('query { target(ensemblId: $id) { id } }', '.target: argument ensemblId: undefined variable $id'),
    ('query { target(ensemblId: "x") }', '.target: object Target needs a selection'),
    ('query { meta { name { x } } }', '.meta.name: leaf String takes no selection'),
    ('query($p: Pagination) { meta { name } }', 'variable $p: Pagination is not an input type of the schema'),
    ('query($i: Int = "bad") { search(queryString: "x", page: {index: $i, size: 1}) { total } }',
     'variable $i: default: string literal for Int'),
    ('query($id: String! = null) { target(ensemblId: $id) { id } }', 'variable $id: default: null for String!'),
    ('query($id: String = $id) { target(ensemblId: $id) { id } }', 'variable $id: default is not constant: $id'),
    ('query($i: Int!, $p: Page = {index: $i, size: 1}) { search(queryString: "x", page: $p) { total } }',
     'variable $p: default is not constant: $i'),
    ('query($i: Int!, $p: [String!] = ["x", $i]) { search(queryString: "x") { total } }',
     'variable $p: default is not constant: $i'),
])
def test_validator_catches_each_rule(query, error):
    # Failure-only paths of the validator, each broken once, so a pass above is not a validator that accepts all.
    assert error in validate(query)


def test_validator_accepts_nullable_variable_with_default_in_non_null_position():
    # Spec allows it; Target.ensemblId (String!) has no default of its own, so the variable default alone makes it
    # valid. Without the default the same usage is rejected.
    assert validate('query($id: String = "ENSG") { target(ensemblId: $id) { id } }') == set()
    assert validate('query($id: String) { target(ensemblId: $id) { id } }') == {
        '.target: argument ensemblId: variable $id String not allowed for String!'}
    assert validate('query($id: String = null) { target(ensemblId: $id) { id } }') == {
        '.target: argument ensemblId: variable $id String not allowed for String!'}


def _search_page(query):
    _, selection = _Parser(query).operation()
    args = next(args for field, args, _ in selection if field == 'search')
    return {k: v[1] for k, v in args['page'][1].items()}


def test_search_requests_the_legacy_candidate_pool_explicitly():
    # 26.12 default page is 10 (Query.search page default in the snapshot); the candidate pool stays 25.
    search = next(f for f in _TYPES['Query']['fields'] if f['name'] == 'search')
    assert next(a for a in search['args'] if a['name'] == 'page')['defaultValue'] == '{index: 0, size: 10}'
    assert _search_page(ot.SEARCH_QUERY) == {'index': '0', 'size': '25'}


# --- release check in _graphql --------------------------------------------------------------------------------------

class _Response:
    status_code = 200

    def __init__(self, payload):
        self.payload = payload
        self.text = json.dumps(payload)

    def json(self):
        return self.payload

    def raise_for_status(self):
        pass


def _serve(monkeypatch, payload, sent=None):
    def request(method, verb, url, audit=None, **kwargs):
        if sent is not None:
            sent.append((url, kwargs['json']))
        return _Response(payload)
    monkeypatch.setattr(ot, 'request', request)


def test_pinned_release_response_passes_and_keeps_meta(monkeypatch):
    sent = []
    payload = _probe('identity')['response']
    _serve(monkeypatch, payload, sent)
    data = ot._graphql(ot.DISEASE_IDENTITY_QUERY, {'efoId': 'MONDO_0004975'})
    assert data == payload['data']  # meta stays in the raw response: each saved call names its own release
    assert sent == [('https://api.2612.platform.opentargets.org/graphql',
                     {'query': ot.DISEASE_IDENTITY_QUERY, 'variables': {'efoId': 'MONDO_0004975'}})]


def _with_meta(**changes):
    payload = json.loads(json.dumps(_probe('identity')['response']))
    meta = payload['data']['meta']
    for key, value in changes.items():
        if value is None:
            meta.pop(key)
        elif key == 'dataVersion':
            for component, component_value in value.items():
                if component_value is None:
                    meta[key].pop(component)
                else:
                    meta[key][component] = component_value
        else:
            meta[key] = value
    return payload


@pytest.mark.parametrize('payload', [
    _with_meta(dataNamespace='platform2703'),
    _with_meta(dataVersion={'month': '09'}),
    _with_meta(dataVersion={'revision': '1'}),  # a data revision is another release
    _with_meta(dataVersion={'month': '', 'revision': '12'}),  # joins to "26.12" too: components compared, not a join
    _with_meta(dataVersion={'revision': None}),  # String! in the schema: absent is no release, not an empty revision
    _with_meta(dataVersion={'year': 26}),  # non-string component: never coerced
    _with_meta(dataNamespace=None),
    {'data': {k: v for k, v in _probe('identity')['response']['data'].items() if k != 'meta'}},
    {'data': None},
])
def test_release_mismatch_or_unnamed_release_fails_closed(monkeypatch, payload):
    _serve(monkeypatch, payload)
    with pytest.raises(ot.OpenTargetsError, match='data release mismatch'):
        ot._graphql(ot.DISEASE_IDENTITY_QUERY, {'efoId': 'MONDO_0004975'})


def test_legacy_chat_drug_tool_fails_closed_on_a_longer_collection(monkeypatch):
    # Probe 10: count 15 with the 26.12 default page of 10 rows; the tool never answers from the truncated list.
    payload = _probe('drugs')['response']
    sent = []
    _serve(monkeypatch, payload, sent)
    with pytest.raises(ot.OpenTargetsError, match='native count 15 exceeds the 10 rows'):
        ot.get_known_drugs_associated_with_target('ENSG00000133703', 'MONDO_0005233')
    assert sent[0][1]['variables'] == {'ensemblId': 'ENSG00000133703', 'pageIndex': 0, 'pageSize': 500}


def _drug_page(edit):
    """Probe 10's 10 rows as one whole collection (count 10, row ids added: the probe selected none), then `edit`."""
    payload = json.loads(json.dumps(_probe('drugs')['response']))
    collection = payload['data']['target']['drugAndClinicalCandidates']
    collection['count'] = 10
    for i, row in enumerate(collection['rows']):
        row['id'] = f'row-{i}'
    edit(payload['data']['target'], collection)
    return payload


def test_legacy_chat_drug_tool_answers_a_consistent_whole_page(monkeypatch):
    _serve(monkeypatch, _drug_page(lambda target, collection: None))
    rows = ot.get_known_drugs_associated_with_target('ENSG00000133703', 'MONDO_0005233')
    assert len(rows) == 10 and {r['drug_name'] for r in rows} >= {'SOTORASIB', 'ADAGRASIB'}


@pytest.mark.parametrize('edit, error', [
    (lambda target, collection: target.update(id='ENSG_OTHER'), "target identity mismatch ('ENSG_OTHER')"),
    (lambda target, collection: collection.update(count=9), '10 rows exceed the native count 9'),
    (lambda target, collection: collection['rows'][3].update(id='row-0'), 'repeated row id'),
    (lambda target, collection: collection['rows'][3].pop('id'), 'row without native id'),
    (lambda target, collection: collection.update(count='10'), 'invalid page'),
    (lambda target, collection: target.pop('drugAndClinicalCandidates'), 'invalid page'),
])
def test_legacy_chat_drug_tool_rejects_an_inconsistent_page(monkeypatch, edit, error):
    # Same page checks as the executor pager; before, only count > rows was checked.
    _serve(monkeypatch, _drug_page(edit))
    with pytest.raises(ot.OpenTargetsError, match=re.escape(error)):
        ot.get_known_drugs_associated_with_target('ENSG00000133703', 'MONDO_0005233')
