"""Legacy run summary fixtures (stage_artifacts.LegacyRunSummary, schema_version 1.0): no product writer produces one
since layout 1.1, so tests that need a legacy run write it here; the legacy reader's own gate checks each fixture."""
import json
from pathlib import Path

from stage_artifacts import LegacyRunSummary, load_summary


def write_legacy_summary(document, path):
    """Write `document` as a 1.0 legacy summary; a document the legacy reader rejects raises."""
    if document.get('schema_version') != LegacyRunSummary.CURRENT:
        raise ValueError(f'A legacy summary fixture is written as schema_version {LegacyRunSummary.CURRENT!r}')
    Path(path).write_text(json.dumps(document, ensure_ascii=False, indent=2), encoding='utf-8')
    load_summary(path)
