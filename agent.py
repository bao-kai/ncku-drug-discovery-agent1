"""CLI entry point for the preserved assistant and new evidence pipeline.

Each command imports its own modules inside its handler -> a legacy generation (LangChain, agent1/agent2, v1 planners)
loads only when its command runs, and a broken legacy import cannot break run-query / organize-evidence.
Annotations are strings (`from __future__ import annotations`), so the types they name need no import here.
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

from pydantic import ValidationError
from dotenv import load_dotenv
from rich.console import Console
from rich.markdown import Markdown
from uuid import uuid4
from datetime import datetime, timezone

from run_records import write_text


load_dotenv()
console = Console()


class Agent1EvidenceInputError(RuntimeError):
    """Raised when Agent 2 does not receive a valid Agent 1 run output."""

DISEASE_TARGET_PROMPT = """
You are a disease biology and target-identification specialist. Use Open Targets
tools for ontology IDs, Ensembl IDs, disease-target associations, traceable
pair-level evidence, and known drugs. Return precise, structured, source-aware
answers. Do not invent missing data.
"""

DRUG_PROPERTIES_PROMPT = """
You are a drug chemistry and pharmacology specialist. Use ChEMBL tools for ADMET,
structural, and physicochemical properties. Explain retrieved values without
turning them into clinical recommendations.
"""

SUPERVISOR_PROMPT = """
You coordinate a research-use drug discovery assistant.
- disease_target_worker handles disease IDs, target associations, pair evidence,
  and known target drugs using Open Targets.
- drug_properties_worker handles ADMET and chemical properties using ChEMBL.
Delegate only when needed and synthesize a source-aware answer. Never invent
database results or present the output as clinical advice.
"""


def build_supervisor():
    from langchain.agents import create_agent
    from langchain_core.tools import tool
    from model_factory import get_chat_model
    from tools import DISEASE_TARGET_TOOLS, DRUG_PROPERTY_TOOLS
    model = get_chat_model()
    disease_agent = create_agent(
        model=model,
        tools=DISEASE_TARGET_TOOLS,
        system_prompt=DISEASE_TARGET_PROMPT,
        name="disease-target-worker",
    )
    drug_agent = create_agent(
        model=model,
        tools=DRUG_PROPERTY_TOOLS,
        system_prompt=DRUG_PROPERTIES_PROMPT,
        name="drug-properties-worker",
    )

    @tool
    def disease_target_worker(query: str) -> str:
        """Delegate disease and target research questions to Open Targets."""
        result = disease_agent.invoke(
            {"messages": [{"role": "user", "content": query}]}
        )
        return result["messages"][-1].content

    @tool
    def drug_properties_worker(query: str) -> str:
        """Delegate drug property questions to ChEMBL."""
        result = drug_agent.invoke(
            {"messages": [{"role": "user", "content": query}]}
        )
        return result["messages"][-1].content

    return create_agent(
        model=model,
        tools=[disease_target_worker, drug_properties_worker],
        system_prompt=SUPERVISOR_PROMPT,
        name="supervisor",
    )


def run_agent(query: str) -> str:
    result = build_supervisor().invoke(
        {"messages": [{"role": "user", "content": query}]}
    )
    return result["messages"][-1].content


def run_agent1_as_json(
    disease: str,
    target: str,
    max_evidence_records: int = 500,
    with_synthesizer: bool = False,
) -> str:
    """Run Agent 1 alone and return its stable evidence JSON."""
    from agent1 import BioinformaticsEvidenceAgent, package_agent1_output
    from evidence_synthesizer import EvidenceSynthesizerSubAgent
    from expert_review import build_expert_review_view
    from schemas import DiseaseTargetInput
    request = DiseaseTargetInput(disease=disease, target=target)
    evidence = BioinformaticsEvidenceAgent().run(
        request, max_evidence_records=max_evidence_records
    )
    expert_review = build_expert_review_view(evidence)
    interpretation = None
    if with_synthesizer:
        interpretation = EvidenceSynthesizerSubAgent().run(expert_review)
    return package_agent1_output(
        evidence,
        expert_review_view=expert_review,
        model_interpretation=interpretation,
    ).model_dump_json(indent=2)


def run_target_discovery_as_json(disease: str, top_n: int = 10) -> str:
    """Run deterministic disease-only target discovery without Ollama."""
    from agent1 import BioinformaticsEvidenceAgent, package_discovery_output
    from schemas import DiseaseDiscoveryInput
    request =DiseaseDiscoveryInput(disease=disease, top_n=top_n)
    result = BioinformaticsEvidenceAgent().discover_targets(request)
    return package_discovery_output(result).model_dump_json(indent=2)


def load_agent1_evidence(path: str) -> DiseaseTargetEvidence:
    """Strictly validate metadata and evidence from a completed Agent 1 run."""
    from schemas import Agent1RunOutput
    evidence_path = Path(path)
    if not evidence_path.is_file():
        raise Agent1EvidenceInputError(
            f"Agent 1 evidence file does not exist: {evidence_path}"
        )
    try:
        payload = json.loads(evidence_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise Agent1EvidenceInputError(
            f"Agent 1 evidence file is not valid UTF-8 JSON: {exc}"
        ) from exc
    try:
        validated = Agent1RunOutput.model_validate(payload)
    except ValidationError as exc:
        raise Agent1EvidenceInputError(
            "Agent 2 requires output generated by Agent 1 with producer='agent1', "
            "a valid run_id, generated_at, and agent_1_evidence. "
            f"Validation failed: {exc}"
        ) from exc
    return validated.agent_1_evidence


def run_agent2_as_json(evidence_path: str) -> str:
    """Run Agent 2 alone using evidence previously produced by Agent 1."""
    from agent2 import TargetEvidenceInterpreterAgent
    evidence =load_agent1_evidence(evidence_path)
    interpretation = TargetEvidenceInterpreterAgent().run(evidence)
    return interpretation.model_dump_json(indent=2)


def emit_json(content: str, output_path: str | None) -> None:
    """Print JSON or save it as UTF-8 when an output path is supplied."""
    if output_path:
        path = Path(output_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        write_text(path, content + "\n")
        console.print(f"Saved JSON to {path.resolve()}")
        return
    console.print_json(content)


def discovery_output_path(
    disease: str,
    top_n: int,
    requested_output: str | None,
) -> str:
    """Generate the discovery filename from the disease input."""
    safe_disease = re.sub(r"[^A-Za-z0-9]+", "_", disease.strip()).strip("_")
    if not safe_disease:
        safe_disease = "disease"
    filename = f"{safe_disease}_top{top_n}_targets.json"
    if not requested_output:
        return filename
    requested_path = Path(requested_output)
    output_directory = (
        requested_path
        if requested_path.is_dir() or requested_path.suffix == ""
        else requested_path.parent
    )
    return str(output_directory / filename)


def plan_output_path(disease: str, requested_output: str | None) -> str:
    safe_disease = re.sub(r"[^A-Za-z0-9]+", "_", disease.strip()).strip("_")
    filename = f"{safe_disease or 'disease'}_research_plan.json"
    if not requested_output:
        return str(Path("plans") / filename)
    requested_path = Path(requested_output)
    directory = (
        requested_path
        if requested_path.is_dir() or requested_path.suffix == ""
        else requested_path.parent
    )
    return str(directory / filename)


def run_research_plan_as_json(
    disease: str,
    target: str | None,
    top_n: int,
    disease_id: str | None = None,
    target_id: str | None = None,
) -> str:
    from research_planner import Agent1ResearchPlanner
    plan = Agent1ResearchPlanner().run(
        disease, target, top_n, disease_id, target_id
    )
    return plan.model_dump_json(indent=2)


def run_natural_language_plan_with_report(
    question: str,
    acceptance_case_id: str | None = None,
    checkpoint_path: str | Path | None = None,
    max_attempts: int = 4,
    initial_plan: QueryManifestV2 | None = None,
    resume_source: str | None = None,
) -> PlannerRunReport:
    """Create and diagnose a blind QueryManifestV2 run without retrieval."""
    from natural_language_planner import NaturalLanguageResearchPlanner
    from planner_acceptance import load_acceptance_cases
    acceptance_case = None
    if acceptance_case_id:
        fixture = Path(__file__).parent / "tests" / "fixtures" / "planner_acceptance_cases.json"
        cases = {case.case_id: case for case in load_acceptance_cases(fixture)}
        if acceptance_case_id not in cases:
            raise ValueError(f"unknown acceptance case: {acceptance_case_id}")
        acceptance_case = cases[acceptance_case_id]
        if acceptance_case.question != question:
            raise ValueError(
                "--question must exactly match the selected acceptance case question"
            )
    return NaturalLanguageResearchPlanner().run_with_report(
        question,
        acceptance_case=acceptance_case,
        checkpoint_path=checkpoint_path,
        max_attempts=max_attempts,
        initial_plan=initial_plan,
        resume_source=resume_source,
    )


def run_natural_language_plan_as_json(
    question: str,
    acceptance_case_id: str | None = None,
) -> str:
    from natural_language_planner import NaturalLanguagePlannerError
    report = run_natural_language_plan_with_report(question, acceptance_case_id)
    if report.final_plan is None:
        raise NaturalLanguagePlannerError(
            "blind Plan failed hidden acceptance; inspect the diagnostic report"
        )
    return report.final_plan.model_dump_json(indent=2)


def run_staged_plan_with_report(
    question: str,
    acceptance_case_id: str | None = None,
    checkpoint_path: str | Path | None = None,
) -> StagedPlannerReport:
    """Run the reversible staged strategy/table-matching experiment."""
    from planner_acceptance import load_acceptance_cases
    from staged_planner import StagedNaturalLanguagePlanner
    acceptance_case = None
    if acceptance_case_id:
        fixture = Path(__file__).parent / "tests" / "fixtures" / "planner_acceptance_cases.json"
        cases = {case.case_id: case for case in load_acceptance_cases(fixture)}
        if acceptance_case_id not in cases:
            raise ValueError(f"unknown acceptance case: {acceptance_case_id}")
        acceptance_case = cases[acceptance_case_id]
        if acceptance_case.question != question:
            raise ValueError(
                "--question must exactly match the selected acceptance case question"
            )
    return StagedNaturalLanguagePlanner().run_with_report(
        question,
        acceptance_case=acceptance_case,
        checkpoint_path=checkpoint_path,
    )


def run_planned_agent1_as_json(
    disease: str,
    target: str | None,
    top_n: int,
    disease_id: str | None = None,
    target_id: str | None = None,
) -> str:
    from research_planner import Agent1ResearchPlanner
    from schemas import PlannedExecutionOutput
    plan = Agent1ResearchPlanner().run(
        disease, target, top_n, disease_id, target_id
    )
    output = PlannedExecutionOutput(
        run_id=uuid4(),
        generated_at=datetime.now(timezone.utc),
        research_plan=plan,
        execution_status="collection_policy_not_configured",
        executed_tools=[],
        message=(
            "Research Plan validated. Evidence retrieval did not start because "
            "safe per-source collection policies have not yet been configured."
        ),
    )
    return output.model_dump_json(indent=2)


class _MovedToAgent2Legacy(argparse.Action):
    """`agent2 --evidence/--output` = the former interpreter form -> argparse error naming its new command."""
    def __call__(self, parser, namespace, values, option_string=None):
        parser.error(f"{option_string} belongs to the legacy interpreter, now `agent2-legacy --evidence FILE "
                     "[--output FILE]`; `agent2` runs the complete-evidence workflow: --summary FILE --output-dir DIR")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="NCKU drug discovery assistant")
    subparsers = parser.add_subparsers(dest="command")

    chat = subparsers.add_parser("chat", help="Use the preserved chat assistant")
    chat.add_argument("query", nargs="+")

    agent1 = subparsers.add_parser(
        "agent1", help="Run Agent 1 evidence collection only"
    )
    agent1.add_argument("--disease", required=True)
    agent1.add_argument("--target", required=True)
    agent1.add_argument("--output", help="Optional UTF-8 JSON output path")
    agent1.add_argument(
        "--max-evidence-records",
        type=int,
        default=500,
        help="Maximum underlying clinical_precedence evidence rows (default: 500)",
    )
    agent1.add_argument(
        "--with-synthesizer",
        action="store_true",
        help="Also run the internal no-tool Evidence Synthesizer via Ollama",
    )

    discovery = subparsers.add_parser(
        "discover-targets",
        help="Find top disease-associated targets using Open Targets overall score",
    )
    discovery.add_argument("--disease", required=True)
    discovery.add_argument(
        "--top",
        type=int,
        default=10,
        choices=range(1, 101),
        metavar="1-100",
        help="Number of targets to return; v1 default is 10",
    )

    for command_name, command_help in (
        ("plan", "Use Qwen to create and validate an Agent 1 Research Plan"),
        ("agent1-planned", "Create a plan and run the policy-gated Agent 1 workflow"),
    ):
        planned = subparsers.add_parser(command_name, help=command_help)
        planned.add_argument("--disease", required=True)
        planned.add_argument(
            "--disease-id",
            help="Explicit ontology ID required when the disease name is ambiguous",
        )
        planned.add_argument("--target")
        planned.add_argument(
            "--target-id",
            help="Optional explicit Ensembl ID; requires --target",
        )
        planned.add_argument("--top", type=int, default=10, choices=range(1, 11))
        planned.add_argument(
            "--output",
            default=r"D:\NCKU_Drug_Discovery\outputs\plans",
            help="Output directory; filename is generated from --disease",
        )
    plan_query = subparsers.add_parser(
        "plan-query",
        help="Create QueryManifestV2 from a natural-language question; no retrieval",
    )
    plan_query.add_argument("--question", required=True)
    plan_query.add_argument(
        "--acceptance-case",
        help="Score against one hidden rubric and diagnose repairable failures",
    )
    plan_query.add_argument(
        "--output",
        help="Optional UTF-8 JSON file; prints to the terminal when omitted",
    )
    plan_query.add_argument(
        "--max-attempts",
        type=int,
        choices=range(1, 6),
        default=4,
        help="Maximum full-plan plus repair attempts (default: 4)",
    )
    plan_query.add_argument(
        "--resume-report",
        help=(
            "Continue from the latest promoted schema-valid candidate in an "
            "earlier diagnostic report"
        ),
    )
    staged_query = subparsers.add_parser(
        "plan-query-staged",
        help="Experimental strategy -> operation-table -> compiled Plan; no retrieval",
    )
    staged_query.add_argument("--question", required=True)
    staged_query.add_argument("--acceptance-case")
    staged_query.add_argument("--output")
    discovery.add_argument(
        "--output",
        help=(
            "Optional output location; the filename is generated from "
            "--disease and --top"
        ),
    )

    # model_roles: stdlib only -> the agent2 role stays the one source of the mode names and default.
    from model_roles import HOSTED_JSON_SCHEMA, ORDINARY_JSON, role as nim_role
    agent2_mode = nim_role('agent2').output_mode
    agent2 = subparsers.add_parser(
        "agent2", help="Agent 2 complete-evidence workflow on a saved run's summary.json (hosted NIM)"
    )
    agent2.add_argument("--no-field-checks", action="store_true", help="Disable direct citation field checks")
    agent2.add_argument("--no-direction-checks", action="store_true", help="Disable collection direction checks")
    agent2.add_argument("--no-material-inventory", action="store_true",
                        help="Use the previous synthesis input without selected inventory counts")
    agent2.add_argument("--no-batch-scope", action="store_true",
                        help="Use the previous text batch and limitation handling")
    agent2.add_argument("--no-synthesis-context", action="store_true",
                        help="Restore previous synthesis instructions and collection metadata.")
    agent2.add_argument("--no-link-checks", action="store_true",
                        help="Use the previous per-subject check across records.")
    agent2.add_argument("--no-subject-grounding", action="store_true",
                        help="Replay the previous Agent 2 behavior without subject checks for comparison")
    agent2.add_argument("--research-classification", action="store_true",
                        help="Classify native study types and extract quoted finding labels (use a separate output directory)")
    agent2.add_argument("--summary", required=True, help="summary.json of a saved Agent 1 run")
    agent2.add_argument("--output-dir", required=True, help="New directory, or one of the same material/scope/model identity (reuses completed cards); each run adds run_NNN/")
    agent2.add_argument("--output-mode", choices=(HOSTED_JSON_SCHEMA, ORDINARY_JSON), default=agent2_mode,
                        help=f"Model output mode (default: {agent2_mode}); {ORDINARY_JSON} = message-only ablation")
    # Former interpreter options: exact-match before the --output-* prefixes, so an old script stops here with a pointer.
    for legacy_option in ("--evidence", "--output"):
        agent2.add_argument(legacy_option, nargs="?", action=_MovedToAgent2Legacy, help=argparse.SUPPRESS)

    agent2_legacy = subparsers.add_parser(
        "agent2-legacy", help="Legacy Agent 2 interpretation of Agent 1 JSON (LangChain interpreter)"
    )
    agent2_legacy.add_argument("--evidence", required=True, help="Agent 1 JSON path")
    agent2_legacy.add_argument("--output", help="Optional UTF-8 JSON output path")

    evidence = subparsers.add_parser(
        "evidence", help="Run Agent 1 and Agent 2 for a disease-target pair"
    )
    evidence.add_argument("--disease", required=True)
    evidence.add_argument("--target", required=True)
    evidence.add_argument("--output", help="Optional UTF-8 JSON output path")

    execute_plan = subparsers.add_parser(
        "execute-plan", help="Execute a saved QueryManifestV2 using deterministic source bindings"
    )
    execute_plan.add_argument("--plan", required=True)
    execute_target = execute_plan.add_mutually_exclusive_group(required=True)
    execute_target.add_argument("--run", help="New empty run directory: execution (and organization) as a layout 1.1 run")
    execute_target.add_argument("--output", help="Bare execution file; --organize writes legacy files beside it")
    execute_plan.add_argument("--organize", action="store_true", help="Request hosted Organizer analysis after material delivery (--run), or legacy organization (--output)")
    organize = subparsers.add_parser("organize-evidence", help="Organize a saved V2 execution without re-fetching tools")
    organize.add_argument("--run", help="Run directory: a new organizer attempt on its base execution (a legacy run is converted to layout 1.1 first)")
    organize.add_argument("--execution", help="Bare execution file (with --output): legacy in-place organization files")
    organize.add_argument("--output")
    run_query = subparsers.add_parser("run-query", help="Hosted Planner -> tools -> Python material delivery and one-round follow-up")
    run_query.add_argument("--question", required=True)
    run_query.add_argument("--output-dir", required=True)
    agent2.add_argument("--question-feedback", action="store_true",
                        help="Assess answers, link gaps to the existing lookup round and report outcomes by question")
    for command in (run_query, agent2):
        command.add_argument("--question-coverage", action="store_true",
                             help="Plan subquestions (run-query) or assess answers without linking question gaps (agent2)")
        command.add_argument("--experiment-group",
                             help="Label an isolated run under OUTPUT_DIR/GROUP with settings and result in experiment.json")
    subparsers.add_parser("setup-tokenizer", help="Download the commit-pinned Nemotron tokenizer.json and verify its SHA256 (needed by Agent 2)")
    return parser.parse_args()


def _organize_with_nim(organize, location):
    """organize(client) -> organization report; `location` = where it was written, for the console."""
    import os
    from model_roles import nim_client
    key = os.getenv('NVIDIA_API_KEY', '').strip()
    if not key:
        raise ValueError('Set NVIDIA_API_KEY in the project .env')
    with nim_client(('organizer',), key) as client:
        result = organize(client)
    console.print(f"Organization: {result['status']}; {len(result['groups'])} groups; {location}")
    if result['status'] not in {'references_validated', 'no_material'}:
        raise SystemExit(1)


def main() -> None:
    args = parse_args()
    if args.command == 'setup-tokenizer':
        from nemotron_tokenizer import TOKENIZER_SHA256, TOKENIZER_URL, install_tokenizer
        path = install_tokenizer()
        console.print(f"Tokenizer verified (SHA256 {TOKENIZER_SHA256}): {path}\nSource: {TOKENIZER_URL}")
        return
    if args.command == 'run-query':
        import os
        from agent1_workflow import run_query
        from experiment_runs import run_grouped
        from model_roles import nim_client
        key = os.getenv('NVIDIA_API_KEY', '').strip()
        if not key:
            raise ValueError('Set NVIDIA_API_KEY in the project .env')
        with nim_client(('planner', 'organizer'), key) as client:
            options = {'question_coverage': True} if args.question_coverage else {}
            output_dir, result = run_grouped(args, lambda out: run_query(args.question, client, out, **options))
        console.print(f"{result['status']}; {output_dir}")
        organization = result.get('stages', {}).get('organization')
        if organization and organization['status'] == 'incomplete':
            console.print("Organization: incomplete")
            raise SystemExit(1)
        if result['status'] not in {'completed', 'references_validated'}:
            raise SystemExit(1)
        return
    if args.command == "organize-evidence":
        from execution_organization import organize_execution
        if args.run is not None:
            if args.execution is not None or args.output is not None:
                raise ValueError("organize-evidence takes --run DIR, or --execution FILE --output FILE")
            from run_layout import RunDirectory
            # Opened once the client exists: a legacy run is converted (Q3 a) only when an attempt can follow.
            _organize_with_nim(lambda client: organize_execution(RunDirectory.open(args.run), client),
                               Path(args.run) / 'summary.json')
            return
        if args.execution is None or args.output is None:
            raise ValueError("organize-evidence takes --run DIR, or --execution FILE --output FILE")
        if Path(args.execution).resolve() == Path(args.output).resolve():
            raise ValueError("Execution and organization report must use different files")
        from stage_artifacts import load_execution
        execution = load_execution(args.execution).document()
        _organize_with_nim(lambda client: organize_execution(execution, client, args.output,
                                                             execution_path=args.execution), args.output)
        return
    if args.command == "execute-plan":
        from schemas import QueryManifestV2
        if args.output is not None and Path(args.plan).resolve() == Path(args.output).resolve():
            raise ValueError("Plan and execution report must use different files")
        plan = QueryManifestV2.model_validate_json(Path(args.plan).read_text(encoding="utf-8"))
        if args.run is not None:
            from agent1_workflow import execute_plan_run, organize_run
            run, started, report = execute_plan_run(plan, args.run)
            output = run.directory / 'summary.json'
        else:
            from plan_execution import PlanExecutor
            output = args.output
            report = PlanExecutor().run(plan, args.output)
        status = run.manifest.status if args.run is not None else report['status']
        console.print(f"{status}: {len(report['calls'])} base calls; {output}")
        for issue in report['preflight_issues']:
            console.print(issue)
        # The appendix reads only the base execution. Preserve the overall exit status after it runs.
        if report['status'] != "completed":
            raise SystemExit(1)
        from research_comparison import plan_comparison_steps
        if args.run is not None and (args.organize or plan_comparison_steps(report)):
            _organize_with_nim(lambda client: organize_run(run, client, started), output)
        elif args.organize:
            from execution_organization import organize_execution
            organization = str(Path(args.output).with_suffix('.organization.json'))
            _organize_with_nim(lambda client: organize_execution(report, client, organization,
                                                                 execution_path=args.output), organization)
        if status != "completed":
            raise SystemExit(1)
        return
    if args.command == "plan-query-staged":
        checkpoint_path = (
            Path(args.output).with_suffix(".report.json") if args.output else None
        )
        report = run_staged_plan_with_report(
            args.question, args.acceptance_case, checkpoint_path
        )
        if args.output:
            output_path = Path(args.output)
            output_path.parent.mkdir(parents=True, exist_ok=True)
            report_path = output_path.with_suffix(".report.json")
            write_text(report_path, report.model_dump_json(indent=2))
            console.print(f"Saved diagnostics: {report_path}")
            if report.final_plan is not None:
                write_text(output_path, report.final_plan.model_dump_json(indent=2))
                console.print(f"Saved Plan: {output_path}")
        else:
            console.print_json(report.model_dump_json())
        if report.status != "passed":
            raise SystemExit(1)
        return
    if args.command == "plan-query":
        from natural_language_planner import PlannerRunReport
        try:
            checkpoint_path = (
                Path(args.output).with_suffix(".report.json")
                if args.output
                else None
            )
            initial_plan = None
            if args.resume_report:
                if checkpoint_path and Path(args.resume_report).resolve() == checkpoint_path.resolve():
                    raise ValueError("resume source and output report must use different paths")
                prior_report = PlannerRunReport.model_validate_json(
                    Path(args.resume_report).read_text(encoding="utf-8")
                )
                if prior_report.question != args.question:
                    raise ValueError("--resume-report question does not match --question")
                initial_plan = prior_report.final_plan
                if initial_plan is None:
                    initial_plan = next(
                        (
                            attempt.candidate_plan
                            for attempt in reversed(prior_report.attempts)
                            if attempt.promoted_to_repair_base
                            and attempt.candidate_plan is not None
                        ),
                        prior_report.initial_plan,
                    )
                if initial_plan is None:
                    raise ValueError(
                        "--resume-report contains no promoted schema-valid candidate"
                    )
            report = run_natural_language_plan_with_report(
                args.question,
                args.acceptance_case,
                checkpoint_path,
                args.max_attempts,
                initial_plan,
                args.resume_report,
            )
        except Exception as exc:
            error = {
                "status": "natural_language_planner_failed",
                "stage": "plan_only",
                "reason": str(exc),
                "evidence_collection_started": False,
            }
            console.print_json(json.dumps(error, ensure_ascii=False))
            raise SystemExit(1) from exc
        content = (
            report.final_plan.model_dump_json(indent=2)
            if report.final_plan is not None
            else None
        )
        if args.output:
            output_path = Path(args.output)
            output_path.parent.mkdir(parents=True, exist_ok=True)
            report_path = output_path.with_suffix(".report.json")
            write_text(report_path, report.model_dump_json(indent=2))
            console.print(f"Saved diagnostics: {report_path}")
            if content is not None:
                write_text(output_path, content)
                console.print(f"Saved Plan: {output_path}")
        else:
            console.print_json(report.model_dump_json(indent=2))
        if report.status != "passed":
            raise SystemExit(1)
        return
    if args.command in {"plan", "agent1-planned"}:
        from query_opentargets import EntityResolutionError
        from research_planner import ResearchPlannerError
        try:
            content = (
                run_research_plan_as_json(
                    args.disease,
                    args.target,
                    args.top,
                    args.disease_id,
                    args.target_id,
                )
                if args.command == "plan"
                else run_planned_agent1_as_json(
                    args.disease,
                    args.target,
                    args.top,
                    args.disease_id,
                    args.target_id,
                )
            )
        except Exception as exc:
            failure_stage = (
                "agent1_research_planner"
                if isinstance(exc, ResearchPlannerError)
                else "verified_entity_resolution_or_planner_initialization"
            )
            error = {
                "status": "research_planner_failed",
                "stage": failure_stage,
                "reason": str(exc),
                "evidence_collection_started": False,
            }
            if isinstance(exc, EntityResolutionError):
                error["resolution_status"] = "ambiguous"
                error["entity"] = exc.entity
                error["query"] = exc.query
                error["candidates"] = exc.candidates
            console.print_json(json.dumps(error, ensure_ascii=False))
            raise SystemExit(2) from exc
        emit_json(content, plan_output_path(args.disease, args.output))
        return
    if args.command == "discover-targets":
        output_path = discovery_output_path(args.disease, args.top, args.output)
        emit_json(
            run_target_discovery_as_json(args.disease, args.top),
            output_path,
        )
        return
    if args.command == "agent1":
        emit_json(
            run_agent1_as_json(
                args.disease,
                args.target,
                args.max_evidence_records,
                args.with_synthesizer,
            ),
            args.output,
        )
        return
    if args.command == "agent2":
        import os
        from agent2_nim import NimAgent2Adapter
        from agent2_workflow import Agent2EvidenceWorkflow
        from experiment_runs import run_grouped
        from model_roles import nim_client
        key = os.getenv('NVIDIA_API_KEY', '').strip()
        if not key:
            raise ValueError('Set NVIDIA_API_KEY in the project .env')
        with nim_client(('agent2',), key) as client:
            adapter = NimAgent2Adapter(client, output_mode=args.output_mode)
            workflow = Agent2EvidenceWorkflow(adapter, research_classification=args.research_classification, question_coverage=args.question_coverage, question_feedback=args.question_feedback, subject_grounding=not args.no_subject_grounding,
                                              material_inventory=not args.no_material_inventory, batch_scope=not args.no_batch_scope,
                                              synthesis_context=not args.no_synthesis_context,
                                              link_checks=not args.no_link_checks, field_checks=not args.no_field_checks, direction_checks=not args.no_direction_checks)
            output_dir, report = run_grouped(args, lambda out: workflow.run_saved(args.summary, out))
        console.print(f"{report['status']}; {output_dir}; {Path(report['artifacts']) / 'report.json'}",
                      markup=False, highlight=False)  # paths may hold [..]: never Rich markup
        if report['status'] != 'completed_selected_scope':
            raise SystemExit(1)
        return
    if args.command == "agent2-legacy":
        try:
            content = run_agent2_as_json(args.evidence)
        except Agent1EvidenceInputError as exc:
            console.print(f"[bold red]AGENT1_EVIDENCE_REQUIRED:[/bold red] {exc}")
            raise SystemExit(2) from exc
        emit_json(content, args.output)
        return
    if args.command == "evidence":
        from evidence_pipeline import pipeline_as_json
        emit_json(pipeline_as_json(args.disease, args.target), args.output)
        return
    if args.command == "chat":
        console.print(Markdown(run_agent(" ".join(args.query))))
        return
    console.print(
        "Use `python agent.py discover-targets --disease \"...\" --top 10`, "
        "`python agent.py agent1 --disease \"...\" --target \"...\"`, "
        "`python agent.py agent2 --summary \"run/summary.json\" --output-dir \"agent2_out\"`, "
        "`python agent.py agent2-legacy --evidence \"agent1.json\"`, or "
        "`python agent.py evidence --disease \"...\" --target \"...\"`."
    )


if __name__ == "__main__":
    main()
