"""Run the first prepared evidence group against NVIDIA's hosted NIM endpoint."""

from __future__ import annotations

import json
import os
from pathlib import Path

from dotenv import load_dotenv

from evidence_models import EvidencePreparation
from evidence_organizer import run_prepared_group
from evidence_verification import verify_evidence_result
from model_roles import nim_client


PROJECT_ROOT = Path(__file__).resolve().parent
INPUT_PATH = PROJECT_ROOT / "outputs/evidence_preparation/APP_ready_for_source_material_20261107.json"
OUTPUT_PATH = PROJECT_ROOT / "outputs/evidence_organization/APP_nim_group_1.json"


def main() -> None:
    # Fill NVIDIA_API_KEY in this project's .env; do not put the key in this file.
    load_dotenv(PROJECT_ROOT / ".env")
    api_key = os.getenv("NVIDIA_API_KEY", "").strip()
    if not api_key:
        raise SystemExit(f"Fill NVIDIA_API_KEY in {PROJECT_ROOT / '.env'} before running.")
    try:
        import openai  # noqa: F401  (nim_client imports it lazily)
    except ImportError as exc:
        raise SystemExit("Install dependencies: .venv\\Scripts\\python.exe -m pip install -r requirements.txt") from exc
    try:
        preparation = EvidencePreparation.model_validate_json(INPUT_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise SystemExit(f"Cannot load prepared evidence: {exc}") from exc
    if not preparation.model_inputs:
        raise SystemExit("No prepared evidence group is available.")

    group_id = preparation.model_inputs[0].group_id
    print(f"Calling NVIDIA NIM for evidence group 1/{len(preparation.model_inputs)}: {group_id}", flush=True)
    # One selected group only; SDK retries and per-operation timeout come from the organizer role.
    with nim_client(('organizer',), api_key) as client:
        result = run_prepared_group(preparation, group_id, client)
    result["prepared_input_file"] = str(INPUT_PATH)
    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_PATH.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    verification = verify_evidence_result(preparation, result)
    verification_path = OUTPUT_PATH.with_suffix(".verification.json")
    verification_path.write_text(json.dumps(verification, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Status: {result['status']}\nSaved result: {OUTPUT_PATH}")
    print(f"Source-support review: {verification['status']}\nSaved verification: {verification_path}")
    if result["status"] != "references_validated" or verification["status"] == "failed":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
