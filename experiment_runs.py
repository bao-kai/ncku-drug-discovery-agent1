"""Isolated experiment invocations of the normal hosted workflows."""

from dataclasses import asdict
from pathlib import Path
from tempfile import mkdtemp

from model_roles import role
from run_records import save


def run_grouped(args, invoke):
    group = args.experiment_group
    if group is None:
        return args.output_dir, invoke(args.output_dir)
    if not group or not all(c.isalnum() or c in '-_' for c in group):
        raise ValueError('Experiment group must use letters, digits, underscores or hyphens')
    folder = Path(args.output_dir) / group
    folder.mkdir(parents=True, exist_ok=True)
    # Exclusive directory creation isolates both parallel runs and repeated trials.
    trial = Path(mkdtemp(dir=folder, prefix=args.command + '-'))
    output = trial / 'output'
    record = trial / 'experiment.json'
    query = args.command == 'run-query'
    roles = ('planner', 'organizer', 'diagnoser') if query else ('agent2',)
    models = {name: asdict(role(name)) for name in roles}
    if query:
        inputs = {'question': args.question}
    else:
        models['agent2']['output_mode'] = args.output_mode
        inputs = {'summary': str(Path(args.summary).resolve())}
        inputs['field_checks'] = not getattr(args, 'no_field_checks', False)
        inputs['synthesis_context'] = not getattr(args, 'no_synthesis_context', False)
        inputs['direction_checks'] = not getattr(args, 'no_direction_checks', False)
        inputs['material_inventory'] = not getattr(args, 'no_material_inventory', False)
        inputs['batch_scope'] = not getattr(args, 'no_batch_scope', False)
        inputs['subject_grounding'] = not getattr(args, 'no_subject_grounding', False)
        inputs['link_checks'] = inputs['subject_grounding'] and not getattr(args, 'no_link_checks', False)
        if getattr(args, 'research_classification', False):
            inputs['research_classification'] = True
    if getattr(args,'question_feedback',False):
        inputs['question_feedback'] = True
    if getattr(args,'question_coverage',False) or getattr(args,'question_feedback',False):
        inputs['question_coverage'] = True
    entry = dict(group=group, command=args.command, inputs=inputs, models=models, status='running')
    save(record, entry)
    try:
        result = invoke(str(output))
        report = output / 'summary.json' if query else Path(result['artifacts']) / 'report.json'
        entry.update(status=result['status'], result=str(report.relative_to(trial)))
    except BaseException as exc:
        entry.update(status='failed', error_type=type(exc).__name__)
        save(record, entry)
        raise
    save(record, entry)
    return str(output), result
