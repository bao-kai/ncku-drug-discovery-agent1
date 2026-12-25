"""Hosted natural-language Plan -> tools -> organization -> bounded follow-up, written as one layout 1.1 run
(run_layout.RunDirectory): binding files, planner calls and plan sealed; planner report and execution checkpointed as
the manifest's working file, then sealed by the phase-end commit that names them; the organizer attempt commits its own
pair (execution_organization.organize_execution). A hard stop leaves the last commit effective."""
from time import perf_counter
import json
from uuid import uuid4
from human_entity_context import HumanConfirmedEntityContext, HumanResearchClarification

from langchain_core.messages import AIMessage
from natural_language_planner import DirectJsonPlanAgent, DirectJsonPatchAgent, NaturalLanguageResearchPlanner
from plan_execution import PlanExecutor
from execution_organization import organize_execution
from nim_inference import stream_nim_completion
from compact_error_diagnosis import diagnose_failure
from run_layout import RunDirectory
from run_records import error_record
from stage_artifacts import RunManifest, sealed_run_file

PLANNER_REPORT, PLAN, EXECUTION = 'planner.report.json', 'plan.json', 'execution.json'
CLARIFICATION, HUMAN_CONTEXT = 'research_clarification.json', 'human_confirmed_context.json'
ANALYSIS_OPERATIONS = frozenset({'stratify_target_evidence_layers', 'rank_targets'})
DELIVERY_SCOPE = 'Source inventory and references, not clinical efficacy or expert scientific approval'


class HostedPlannerModel:
    def __init__(self, client, run):
        self.client, self.run, self.calls = client, run, 0

    def invoke(self, messages, config=None):
        self.calls += 1
        prefix = f'planner_call_{self.calls}'
        self.run.seal(f'{prefix}.input.json', json.dumps(messages, ensure_ascii=False, indent=2))
        result = stream_nim_completion(self.client, 'planner', messages)
        self.run.seal(f'{prefix}.result.json', json.dumps(result, ensure_ascii=False, indent=2))
        if result['status'] != 'response_received':
            raise RuntimeError(f'Planner generation failed: {result["status"]}')
        return AIMessage(content=result['response_text'])


def _commit(run, started, edit):
    """Commit the last committed manifest as changed by edit(document); elapsed_seconds = run time so far."""
    document = run.manifest.document()
    edit(document)
    document['elapsed_seconds'] = round(perf_counter() - started, 3)
    return run.commit(document).document()


def begin_run(run, question, run_id, started, *, working, files=None,
              human_confirmed_context: HumanConfirmedEntityContext | None = None,
              research_clarification: HumanResearchClarification | None = None):
    """Seal the run's binding files, then its first commit (status running); `files` = names sealed already."""
    files = dict(files or {})
    if research_clarification is not None:
        run.seal(CLARIFICATION, research_clarification.model_dump_json(indent=2))
        files['research_clarification'] = CLARIFICATION
    if human_confirmed_context is not None:
        run.seal(HUMAN_CONTEXT, human_confirmed_context.model_dump_json(indent=2))
        files['human_confirmed_context'] = HUMAN_CONTEXT
    document = dict(schema_version=RunManifest.CURRENT, run_id=run_id, question=question, status='running',
                    elapsed_seconds=round(perf_counter() - started, 3), stages={}, files=files, material=None,
                    working=working)
    if research_clarification is not None:
        document['research_clarification'] = research_clarification.model_dump(mode='json')
    if human_confirmed_context is not None:
        document['scope_basis'] = human_confirmed_context.approval_basis
    run.commit(document)


def execute_run(run, plan, started, *, organize=True,
                human_confirmed_context: HumanConfirmedEntityContext | None = None,
                research_clarification: HumanResearchClarification | None = None):
    """PlanExecutor checkpoints execution.json (working since the previous commit); its end commits it as the base
    execution and the source-only pair (execution, no preparation), also when the execution did not complete. Status:
    not completed -> blocked_at_execution; completed and organize=False -> terminal 'completed' (the execution report's
    own status, all bare execute-plan records); else running until the organizer attempt commits."""
    if run.manifest.files.execution is not None or run.manifest.material is not None:
        # PlanExecutor writes execution.json itself: past the first commit that is sealed evidence, maybe another release.
        raise ValueError(f'{run.directory} already holds an executed run; execute the Plan as a new run')
    before = perf_counter()
    execution = PlanExecutor().run(plan, run.path(EXECUTION), run_id=run.manifest.run_id,
                                   human_confirmed_context=human_confirmed_context,
                                   research_clarification=research_clarification)
    uniprot = len(execution.get('uniprot_calls', []))

    def executed(document):
        document['stages']['execution'] = dict(status=execution['status'], calls=len(execution['calls']) + uniprot,
                                               uniprot_calls=uniprot, elapsed_seconds=round(perf_counter() - before, 3))
        document['files']['execution'] = EXECUTION
        document['delivery'] = dict(analysis_step_ids=[s['step_id'] for s in execution['steps']
                                                       if s['operation'] in ANALYSIS_OPERATIONS],
                                    scope=DELIVERY_SCOPE)
        document['material'] = dict(execution=EXECUTION, preparation=None)
        document['working'] = {}
        if execution['status'] != 'completed':
            document['status'] = 'blocked_at_execution'
        elif not organize:
            document['status'] = 'completed'
    _commit(run, started, executed)
    return execution


def organize_run(run, client, started):
    """One organizer attempt on the run's base execution; its commits carry the run's pair, files, status and
    elapsed_seconds, so nothing is committed after its final (success) commit (R2 §3.1 step 5)."""
    return organize_execution(run, client, run_started=started)


def execute_plan_run(plan, output_dir, *, organize):
    """`execute-plan --run DIR`: a saved Plan executed as a new layout 1.1 run (plan sealed into the run). Returns
    (run, start, execution); organize=True -> organize_run(run, client, start) organizes it next. The question is
    trimmed at this entry, as the planner trims its own: run question, plan and execution then agree for every reader."""
    plan = plan.model_copy(update={'original_question': plan.original_question.strip()})
    run, started = RunDirectory.create(output_dir), perf_counter()
    run.seal(PLAN, plan.model_dump_json(indent=2))
    begin_run(run, plan.original_question, str(uuid4()), started, files={'plan': PLAN},
              working={'execution': EXECUTION})
    return run, started, execute_run(run, plan, started, organize=organize)


def _run_query(run, question, client, started, *, acceptance_case=None,
               human_confirmed_context: HumanConfirmedEntityContext | None = None,
               research_clarification: HumanResearchClarification | None = None):
    run_id = str(uuid4())
    if human_confirmed_context is not None:
        human_confirmed_context = human_confirmed_context.for_run(question, run_id)
    if research_clarification is not None:
        research_clarification = research_clarification.for_run(question, run_id)
    begin_run(run, question, run_id, started, working={'planner_report': PLANNER_REPORT},
              human_confirmed_context=human_confirmed_context, research_clarification=research_clarification)
    model = HostedPlannerModel(client, run)
    planner = NaturalLanguageResearchPlanner(agent=DirectJsonPlanAgent(model), patch_agent=DirectJsonPatchAgent(model),
                                             execution_mode=True, capture_model_calls=False)
    report = planner.run_with_report(question, acceptance_case=acceptance_case,
                                     checkpoint_path=run.path(PLANNER_REPORT), max_attempts=4,
                                     human_confirmed_context=human_confirmed_context,
                                     research_clarification=research_clarification)
    if report.final_plan is not None:
        run.seal(PLAN, report.final_plan.model_dump_json(indent=2))
    evaluated = next((attempt.operation_rule_evaluation for attempt in reversed(report.attempts)
                      if attempt.operation_rule_evaluation is not None), None)

    def planned(document):
        document['stages']['planner'] = dict(status=report.status, execution_checked=report.execution_checked,
                                             calls=model.calls, elapsed_seconds=report.total_duration_seconds)
        if evaluated is not None:
            document['requirement_findings'] = [item.model_dump(mode='json') for item in evaluated.findings
                                                if item.requirement_status is not None]
        if sealed_run_file(run.path(PLANNER_REPORT)):  # the planner checkpoints only once an attempt starts
            document['files']['planner_report'] = PLANNER_REPORT
        if report.final_plan is None:
            document['working'], document['status'] = {}, 'blocked_at_planner'
        else:
            document['files']['plan'], document['working'] = PLAN, {'execution': EXECUTION}
    _commit(run, started, planned)
    if report.final_plan is None:
        return
    execution = execute_run(run, report.final_plan, started, human_confirmed_context=human_confirmed_context,
                            research_clarification=research_clarification)
    if execution['status'] == 'completed':
        organize_run(run, client, started)


def _diagnose(run, started, exception=None):
    """One diagnosis of the failed run from its last committed manifest, committed with it; returns the manifest
    document (with the diagnosis even when its commit fails)."""
    document = run.manifest.document()
    if exception is not None:
        document.update(status='workflow_error', original_error=error_record(exception))
    try:
        document['diagnosis'] = diagnose_failure(document, run.directory, exception)
    except Exception as exc:
        document['diagnosis'] = {'status': 'diagnosis_failed', 'error': error_record(exc)}
    document['elapsed_seconds'] = round(perf_counter() - started, 3)
    # Persist the original workflow status even when diagnosis itself fails.
    try:
        run.commit(document)
    except OSError:
        pass  # best effort: the last phase commit stays effective; never replace the original exception
    except ValueError:
        if exception is None:
            raise  # manifest fails its own gate: writer bug
        # Do not replace the original exception with an output-write error.
    return document


def run_query(question, client, output_dir, *, acceptance_case=None,
              human_confirmed_context: HumanConfirmedEntityContext | None = None,
              research_clarification: HumanResearchClarification | None = None):
    """Returns the run's last manifest document (summary.json)."""
    run = RunDirectory.create(output_dir)  # non-empty directory -> ValueError, outside diagnostic handling
    started = perf_counter()
    try:
        _run_query(run, question, client, started, acceptance_case=acceptance_case,
                   human_confirmed_context=human_confirmed_context, research_clarification=research_clarification)
    except Exception as exc:
        if run.manifest is not None:  # a stop before the first commit leaves no run
            _diagnose(run, started, exc)
        raise
    summary = run.manifest.document()
    if summary['status'] not in {'references_validated', 'no_material'}:
        return _diagnose(run, started)
    return summary
