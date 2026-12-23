"""ChEMBL REST queries retained from the original project with timeouts."""

from __future__ import annotations

import re

import requests
from source_http import request, record_failure


CHEMBL_ENDPOINT = "https://www.ebi.ac.uk/chembl/api/data"
TIMEOUT_SECONDS = 30


def _get(path: str, params: dict | None = None) -> dict:
    attempts = []
    try:
        response = request(requests.get, 'GET', f"{CHEMBL_ENDPOINT}/{path}",
            audit=attempts, params=params, timeout=TIMEOUT_SECONDS)
        response.raise_for_status()
        return response.json()
    except (requests.RequestException, ValueError) as exc:
        record_failure(attempts, exc)
        raise


# On-demand native records, fetched only for ChEMBL IDs already resolved from source
# records (mechanism/target/activity pages). Each request = one page; the caller owns
# paging (no automatic follow). Fields: ChEMBL 37 schema_documentation.txt
# (ACTIVITIES, ASSAYS, DRUG_INDICATION) + chembl_data_web_services docs.
# kind -> resource path, page list key, allowed ID filters, record identity field.
PAGE_LIMIT = 20  # same first-page policy as the existing ChEMBL/CT.gov/Europe PMC calls
ON_DEMAND = {
    'activities': dict(tool='get_activities', path='activity.json', key='activities',
        filters=('molecule_chembl_id', 'target_chembl_id', 'assay_chembl_id'),
        identity='activity_id'),
    'assays': dict(tool='get_assays', path='assay.json', key='assays',
        filters=('assay_chembl_id',), identity='assay_chembl_id'),
    # Endpoint aggregates on the parent molecule: query with parent ChEMBL IDs.
    'drug_indications': dict(tool='get_drug_indications', path='drug_indication.json', key='drug_indications',
        filters=('molecule_chembl_id',), identity='drugind_id'),
}
_CHEMBL_ID = re.compile(r'CHEMBL\d+')


def native_ids(records, field: str) -> list[str]:
    """Sorted unique ChEMBL IDs a source record set itself carries in `field`."""
    return sorted({r[field] for r in records
                   if isinstance(r.get(field), str) and _CHEMBL_ID.fullmatch(r[field])})


def page_request(kind: str, ids: dict[str, list[str]], offset: int = 0) -> dict:
    """`_get` kwargs for one page of `kind`, filtered by resolved native IDs.

    ids: filter field -> ChEMBL IDs, ANDed across fields, OR (`__in`) within one.
    No IDs -> ValueError: an empty filter would fetch an unrelated global page.
    Ordered by the identity field so offset pages are stable; not an evidence ranking.
    """
    spec = ON_DEMAND[kind]
    if not ids or set(ids) - set(spec['filters']):
        raise ValueError(f'{kind} filters must be a non-empty subset of {spec["filters"]}')
    params = {}
    for field, values in sorted(ids.items()):
        values = sorted(set(values))
        if not values or not all(isinstance(v, str) and _CHEMBL_ID.fullmatch(v) for v in values):
            raise ValueError(f'{kind}.{field} needs resolved ChEMBL IDs, got {values!r}')
        params[f'{field}__in'] = ','.join(values)
    if not isinstance(offset, int) or isinstance(offset, bool) or offset < 0:
        raise ValueError(f'Invalid offset {offset!r}')
    params.update(order_by=spec['identity'], limit=PAGE_LIMIT, offset=offset, format='json')
    return {'path': spec['path'], 'params': params}


def read_page(kind: str, request_args: dict, raw) -> dict:
    """Validate one native page against its request; records returned untouched.

    status 'empty' = valid page, total_count 0 (source holds no matching record);
    malformed page or a record outside the requested IDs -> ValueError, distinct
    from both empty and a transport failure (raised by `_get`).
    """
    spec = ON_DEMAND[kind]
    meta = raw.get('page_meta') if isinstance(raw, dict) else None
    rows = raw.get(spec['key']) if isinstance(raw, dict) else None
    if not isinstance(meta, dict) or not isinstance(rows, list):
        raise ValueError(f'Malformed ChEMBL {kind} page')
    total, offset, limit = meta.get('total_count'), meta.get('offset'), meta.get('limit')
    if not all(isinstance(v, int) and not isinstance(v, bool) and v >= 0 for v in (total, offset, limit)):
        raise ValueError(f'Malformed ChEMBL {kind} page_meta')
    params = request_args['params']
    if offset != params['offset'] or len(rows) > min(limit, PAGE_LIMIT) or (rows and offset + len(rows) > total):
        raise ValueError(f'ChEMBL {kind} page_meta contradicts request or records')
    if (not rows and offset < total) or (meta.get('next') and offset + len(rows) >= total):
        raise ValueError(f'ChEMBL {kind} page contradicts total_count')
    wanted = {k[:-4]: set(v.split(',')) for k, v in params.items() if k.endswith('__in')}
    for row in rows:
        if not isinstance(row, dict) or row.get(spec['identity']) in (None, ''):
            raise ValueError(f'ChEMBL {kind} record without {spec["identity"]}')
        if any(row.get(field) not in ids for field, ids in wanted.items()):
            raise ValueError(f'ChEMBL {kind} record outside requested IDs')
    more = bool(meta.get('next')) or offset + len(rows) < total
    return {'status': 'success' if rows else 'empty' if total == 0 else 'past_end',
            'records': rows, 'total_count': total, 'offset': offset, 'returned': len(rows),
            'truncated': more, 'next_offset': offset + len(rows) if more and rows else None}


def _find_chembl_id(drug_name: str) -> tuple[str, str] | tuple[None, None]:
    for params in [
        {"pref_name__iexact": drug_name.upper(), "format": "json", "limit": 1},
        {
            "molecule_synonyms__molecule_synonym__iexact": drug_name,
            "format": "json",
            "limit": 1,
        },
    ]:
        molecules = _get("molecule", params).get("molecules", [])
        if molecules:
            molecule = molecules[0]
            return (
                molecule["molecule_chembl_id"],
                molecule.get("pref_name") or drug_name,
            )
    return None, None


def get_admet_properties(drug_name: str) -> dict | None:
    chembl_id, preferred_name = _find_chembl_id(drug_name)
    if not chembl_id:
        return None
    molecule = _get(f"molecule/{chembl_id}", {"format": "json"})
    props = molecule.get("molecule_properties") or {}
    return {
        "chembl_id": chembl_id,
        "drug_name": preferred_name,
        "max_phase": molecule.get("max_phase"),
        "oral": molecule.get("oral"),
        "parenteral": molecule.get("parenteral"),
        "topical": molecule.get("topical"),
        "black_box_warning": molecule.get("black_box_warning"),
        "withdrawn": molecule.get("withdrawn_flag"),
        "alogp": props.get("alogp"),
        "psa": props.get("psa"),
        "hbd": props.get("hbd"),
        "hba": props.get("hba"),
        "num_ro5_violations": props.get("num_ro5_violations"),
        "ro3_pass": props.get("ro3_pass"),
        "qed_weighted": props.get("qed_weighted"),
        "np_likeness_score": props.get("np_likeness_score"),
        "rtb": props.get("rtb"),
    }


def get_structural_physicochemical_properties(drug_name: str) -> dict | None:
    chembl_id, preferred_name = _find_chembl_id(drug_name)
    if not chembl_id:
        return None
    molecule = _get(f"molecule/{chembl_id}", {"format": "json"})
    props = molecule.get("molecule_properties") or {}
    structures = molecule.get("molecule_structures") or {}
    return {
        "chembl_id": chembl_id,
        "drug_name": preferred_name,
        "molecule_type": molecule.get("molecule_type"),
        "molecular_formula": props.get("full_molformula"),
        "molecular_weight": props.get("full_mwt"),
        "mw_freebase": props.get("mw_freebase"),
        "heavy_atoms": props.get("heavy_atoms"),
        "aromatic_rings": props.get("aromatic_rings"),
        "rotatable_bonds": props.get("rtb"),
        "chirality": molecule.get("chirality"),
        "canonical_smiles": structures.get("canonical_smiles"),
        "standard_inchi_key": structures.get("standard_inchi_key"),
        "first_approval": molecule.get("first_approval"),
        "atc_classifications": molecule.get("atc_classifications"),
    }
