"""Python native cards, textual positions and strict stage contracts for one Agent2."""
import re
from copy import deepcopy
from typing import Annotated,Any,ClassVar,Literal
from pydantic.json_schema import SkipJsonSchema
from pydantic import PrivateAttr, ValidationError, model_validator
from pydantic import BaseModel,ConfigDict,Field,StrictInt,WithJsonSchema,field_validator
from agent2_nim import digest
from research_classification import EVIDENCE_TYPES
from schemas import AnswerStatus, EvidenceConsistency


class StageModel(BaseModel):
    model_config=ConfigDict(extra='forbid',str_strip_whitespace=True)


class TextFinding(StageModel):
    subject: str | None = None
    conditions: str | None = None
    result: str | None = None
    limitations: str | None = None
    quotes: dict[str,str] = Field(min_length=1)


class UnitDisposition(StageModel):
    status: Literal['read','irrelevant','unprocessed']
    account: str = Field(min_length=1)


# Hosted extraction wire: one disposition per unit in one map -> grammar lists every batch unit exactly once.
# Three disjoint maps cannot be made disjoint + complete by the hosted grammar (2026-12-24 live: every unit in accounts,
# some again in irrelevant). decode() -> Extraction; validate_extraction still runs on it.
# No class docstring: pydantic would send it to the model as the schema description.
class ExtractionWire(StageModel):
    dispositions: dict[str,UnitDisposition]
    findings: list[TextFinding] = Field(default_factory=list)
    absent: list[Annotated[str,Field(min_length=1)]] = Field(default_factory=list)

    @field_validator('dispositions',mode='before')
    @classmethod
    def _canonical_unit_keys(cls,value):
        # str_strip_whitespace would fold ' T1_0' into 'T1_0' -> a second disposition silently replaces the first.
        if isinstance(value,dict) and any(not isinstance(k,str) or k!=k.strip() for k in value):
            raise ValueError('Disposition keys must be exact unit ids')
        return value

    def decode(self, schema=None):
        groups={status:{} for status in ('read','irrelevant','unprocessed')}
        for key,disposition in self.dispositions.items():groups[disposition.status][key]=disposition.account
        return (schema or Extraction)(accounts=groups['read'],findings=self.findings,absent=self.absent,
                          irrelevant=groups['irrelevant'],unprocessed=groups['unprocessed'])


class Extraction(StageModel):
    hosted_wire: ClassVar[type[StageModel]]=ExtractionWire  # ClassVar -> not a field, plain schema bytes unchanged.
    accounts: dict[str,str]
    findings: list[TextFinding] = Field(default_factory=list)
    # Batch-level: what the read units do not contain for the question (no unit owns an absence -> not in accounts).
    # Audit only: never a finding, span, claim or citation, never sent to synthesis (one batch's absence != the material's).
    absent: list[Annotated[str,Field(min_length=1)]] = Field(default_factory=list)
    irrelevant: dict[str,str] = Field(default_factory=dict)
    unprocessed: dict[str,str] = Field(default_factory=dict)


class ClaimSubject(StageModel):
    id: str = Field(min_length=1)
    kind: Literal['gene','isoform','target','drug','disease','study','unknown']
    label: str | None = None


class CitationUse(StageModel):
    comparison_scope: Literal['comparable','different','unclear'] | None = None
    link_id: str = Field(min_length=1)
    applies_to: list[StrictInt] = Field(min_length=1)
    role: Literal['support','contradict','background','indirect','comparison','unconfirmed']


class ResearchClaim(StageModel):
    support_decision: Literal['supported','unsupported','needs_review']
    support_reason: str = Field(min_length=1)
    statement: str = Field(min_length=1)
    subjects: list[ClaimSubject] = Field(min_length=1)
    evidence: list[CitationUse] = Field(min_length=1)
    limitations: list[str]


class UnusedBatch(StageModel):
    references: dict[str,Literal[True]] = Field(min_length=1)
    reason: str = Field(min_length=1)
    status: Literal['not_selected','read_irrelevant','unprocessed'] = 'not_selected'


class OriginalReadback(StageModel):
    record_id: str
    field_path: str
    start: int = Field(ge=0)
    end: int = Field(gt=0)


class ResearchNeed(StageModel):
    collection_direction: SkipJsonSchema[str | None] = Field(default=None, exclude_if=lambda v: v is None)

    def direction_error(self, directions):
        expected = {d for ref in self.references for d in directions.get(ref, [])}
        if self.collection_direction is not None:
            if self.request_id is not None or expected != {self.collection_direction}:
                return 'collection_direction_mismatch'
        elif expected and self.request_id is None:
            return 'collection_direction_unspecified'
        return None

    request_id: str | None = None
    requested_material: str = Field(min_length=1)
    reason: str = Field(min_length=1)
    references: dict[str,Literal[True]] = Field(default_factory=dict)

    def rejection(self, nodes, options):
        if not set(self.references) <= nodes:
            return 'unknown_reference'
        if self.request_id is None:
            return None
        option = options.get(self.request_id)
        if not option:
            return 'unknown_request_id'
        if not (option['from_question'] or set(option['nodes']).intersection(self.references)):
            return 'unrelated_reference'
        return None


class Synthesis(StageModel):
    _rejected_summary_claims: list[dict] = PrivateAttr(default_factory=list)
    _rejected_requests: list[dict] = PrivateAttr(default_factory=list)

    @classmethod
    def from_reply(cls, data, payload):
        """Isolate invalid proposals and unsupported summary selections. Saved graph validation stays strict."""
        rows = data.get('evidence_requests', [])
        rejected, accepted = [], []
        if not isinstance(rows, list):
            rejected.append(dict(index=None, reason='invalid_list'))
            rows = []
        nodes = set(payload.get('nodes', {}))
        options = payload.get('followup_options', {})
        for index, row in enumerate(rows):
            try:
                need = ResearchNeed.model_validate(row)
            except ValidationError:
                reason = 'invalid_request'
            else:
                reason = need.rejection(nodes, options) or need.direction_error(payload.get('collection_directions', {}))
            if reason:
                rejected.append(dict(index=index, reason=reason))
            else:
                accepted.append(need)
        result = cls.model_validate(dict(data, evidence_requests=accepted))
        result._rejected_requests = rejected
        # Leave unknown IDs for strict reference validation, including on graph replay.
        for cid in list(result.summary_claims):
            claim = result.claims.get(cid)
            if claim is not None and claim.support_decision != 'supported':
                result._rejected_summary_claims.append(dict(claim_id=cid, support_decision=claim.support_decision))
                del result.summary_claims[cid]
        return result

    claims: dict[str,ResearchClaim]
    summary_claims: dict[str,Literal[True]] = Field(default_factory=dict)
    not_used: list[UnusedBatch] = Field(default_factory=list)
    readbacks: dict[str,OriginalReadback] = Field(default_factory=dict)
    evidence_requests: list[ResearchNeed] = Field(default_factory=list)


class ClassifiedSynthesis(Synthesis):
    label_instruction: ClassVar[str] = (
        'Use study_types, finding_labels and inherited scope_checks only as interpretation context. '
        'Within each node, same_scope_check_in_this_node is a JSON Pointer to an identical scope check '
        'in that node. Apply the referenced check in place, without counting it as independent evidence. '
        'Compare study design, settings and evidence types for the same subject and endpoint before judging '
        'support or contradiction. Explain relevant differences or unknown comparability in support_reason '
        'and limitations. Retain original roles. Do not treat contrary findings as support when citing a child. '
        'A registration alone gives no outcome. Missing or undetermined labels do not '
        'establish absence. Never rank, cite, or decide support solely from labels. ')


class QuestionAssessment(StageModel):
    question_id: str = Field(min_length=1)
    answer_status: AnswerStatus
    evidence_consistency: EvidenceConsistency
    reason: str = Field(min_length=1)
    gap: str | None = Field(min_length=1)
    claim_ids: list[str]


class AssessedSynthesis(Synthesis):
    question_assessments: list[QuestionAssessment]

    @model_validator(mode='wrap')
    @classmethod
    def isolate_assessment_errors(cls, data, handler):
        # Keep the wire strict. A broken assessment block alone must not discard
        # valid claims or requests. Exact question coverage rejects the empty list.
        try:
            return handler(data)
        except ValidationError as exc:
            if not isinstance(data, dict) or any(e['loc'][:1] != ('question_assessments',)
                                                 for e in exc.errors()):
                raise
            return handler(dict(data, question_assessments=[]))

    assessment_instruction: ClassVar[str] = (
        'Assess every question_coverage item exactly once in the context of the original question. '
        'Give a reason for both axes. Addressed means fully answered, partly_addressed leaves part open, '
        'not_addressed lacks an answer. Give the remaining gap for any incomplete answer, otherwise null. '
        'Separately report consistent, conflicting or unclear evidence for comparable subjects and endpoints. '
        'A fully explained conflict may answer the question. Use unclear for insufficient or incomparable evidence. '
        'Cite claim_ids from your own claims, never node IDs, steps or retrieval status. '
        'A full answer needs a supported claim. Partial answers need a supported or needs_review claim. '
        'Not addressed cannot cite supported claims. Without citations use not_addressed and unclear. '
        'For conflicting cite a claim with comparable opposing evidence on the same subject, including inherited opposition. '
        'Do not label comparable opposition consistent. Gaps are not lookup requests. '
        'Step and lookup indices refer to python_availability.plan_status and plan_lookup_gaps. '
        'Availability is not an answer. Missing records never establish absence. ')


class AssessedClassifiedSynthesis(AssessedSynthesis):
    label_instruction: ClassVar[str] = ClassifiedSynthesis.label_instruction


class FeedbackAssessment(QuestionAssessment):
    request_ids: Annotated[Any, WithJsonSchema({'type':'array','items':{'type':'string'}})] = Field(default_factory=lambda: None)


class FeedbackSynthesis(AssessedSynthesis):
    question_assessments: list[FeedbackAssessment]
    feedback_instruction: ClassVar[str] = (
        'For an incomplete item, if a matching followup_option can fill its gap, propose it in '
        'evidence_requests with relevant references and explain how it would help, unless already '
        'selected in pending_research_needs. List those same '
        'request_ids on the item. A lookup can serve several questions. Use [] for addressed items '
        'or when no option matches. Never invent identifiers. A lookup alone cannot answer a question. ')


class ClassifiedFeedbackSynthesis(FeedbackSynthesis):
    label_instruction: ClassVar[str] = ClassifiedSynthesis.label_instruction


def leaves(value,path=''):
    if isinstance(value,dict) and value:
        for k,v in value.items():yield from leaves(v,path+'/'+k.replace('~','~0').replace('/','~1'))
    elif isinstance(value,list) and value:
        for i,v in enumerate(value):yield from leaves(v,path+'/'+str(i))
    else:yield path,value


def state(value):
    if value is None:return 'null'
    if value is False:return 'false'
    if isinstance(value,(int,float)) and not isinstance(value,bool) and value==0:return 'zero'
    if value in ('',[],{}):return 'empty'
    return 'value'


def meaning(path):
    name=path.rsplit('/',1)[-1]
    if name in ('score','datasourceScores'):return 'Source database association support; not confidence, probability or efficacy.'
    if name in ('maximumClinicalStage','maxClinicalStage','max_phase'):return 'Native maximum stage at its original drug/record scope; not every indication stage.'
    if name=='median':return 'Native expression median; retain source method/unit and existing Python comparison scope.'
    if name=='unit':return 'Source native measurement unit, not a converted unit.'
    if path.startswith('/diseases/'):return 'Native drug disease-list entry; no per-disease phase is supplied by this list.'
    if name=='value':return 'Native flag/value at its named source field; false is not missing.'
    return 'Native source field at this exact position; meaning is limited to the source label and scope.'


def text_role(kind,path):
    """Native schema roles only, never a judgment of biomedical relevance."""
    key=path.rsplit('/',1)[-1]
    if kind=='publication_record':
        if path in {'/title','/abstractText','/fullText','/fullTextXML','/body'}:return 'research_text'
        bibliographic={'id','source','doi','pmid','pmcid','affiliation','authMan','authorIdList','authorList',
            'authorString','chemicalList','citedByCount','commentCorrectionList','dataLinksTagsList','dateOfCompletion',
            'dateOfCreation','dateOfRevision','electronicPublicationDate','epmcAuthMan','firstIndexDate',
            'firstPublicationDate','fullTextIdList','fullTextReceivedDate','fullTextUrlList','grantsList','hasBook',
            'hasData','hasDbCrossReferences','hasEvaluations','hasLabsLinks','hasPDF','hasReferences','hasSuppl',
            'hasTMAccessionNumbers','hasTextMinedTerms','inEPMC','inPMC','isOpenAccess','journalInfo','keywordList',
            'language','license','meshHeadingList','nihAuthMan','pageInfo','pubModel','pubTypeList','pubYear',
            'publicationStatus','subsetList','tmAccessionTypeList'}
        return 'native_field' if path.split('/')[1] in bibliographic else 'unclassified'
    if kind=='study_record':
        narrative={'briefTitle','officialTitle','title','briefSummary','detailedDescription','description',
            'eligibilityCriteria','studyPopulation','genderDescription','whyStopped','measure','timeFrame',
            'interventionModelDescription','maskingDescription','recruitmentDetails','preAssignmentDetails',
            'populationDescription','limitationsAndCaveats','comments','comment','otherAnalysisDescription',
            'estimateDescription','nonInferiorityComment','otherDetails','accessCriteria','groupDescription','pValueComment'}
        if key in narrative:return 'research_text'
        native={'nctId','id','fullName','class','name','type','overallStatus','lastKnownStatus','studyType',
            'observationalModel','timePerspective','retention','sex','minimumAge','maximumAge','samplingMethod',
            'affiliation','role','facility','city','country','state','zip','ipdSharing','versionHolder','term','domain',
            'allocation','interventionModel','primaryPurpose','masking','label','url','acronym','pmid','citation',
            'phone','email','status','unpostedResponsibleParty','groupId','numSubjects','units','value','paramType',
            'unitOfMeasure','reportingStatus','dispersionType','spread','lowerLimit','upperLimit','frequencyThreshold',
            'organSystem','assessmentType','organization','typeAbbrev','filename','targetDuration',
            'investigatorFullName','investigatorTitle','investigatorAffiliation','phoneExt','denomUnitsSelected',
            'sourceVocabulary','restrictionType','link','nonInferiorityType','pValue','statisticalMethod','paramValue',
            'ciPctValue','ciNumSides','ciLowerLimit','ciUpperLimit'}
        if key in native or key.endswith('Date') or key=='date':return 'native_field'
        if key.isdigit() and any('/'+p+'/' in path for p in ('conditions','keywords','stdAges','phases','otherNames',
                'armGroupLabels','interventionNames','removedCountries','whoMasked','groupIds','enrollmentTypes','infoTypes')):return 'native_field'
    return 'unclassified'


def fact_index(entries):
    """Index existing values once: shared record fields + complete native rows."""
    context=[];rows=[]
    for index,entry in enumerate(entries):
        # entries_at preserves list rows whole; scalar labels share record context.
        if entry.get('native_row'):
            rows.append([index])
        else:context.append(index)
    groups=([context] if context else [])+rows
    return {f'F{i}':dict(entry_indices=indices,context_fact='F0' if context and i else None)
            for i,indices in enumerate(groups)}


def fact_items(card):
    """Materialize one model view; stored facts contain locators, not value copies."""
    return [dict(native_fact=dict(id=fid,fields=[deepcopy(card['native_entries'][i]) for i in fact['entry_indices']],
        context_fact=fact['context_fact'])) for fid,fact in card['facts'].items()]


CLASSIFICATION_CONTRACT = 'claim_labels_v2'
NATIVE_STUDY_TYPES = ('original_research', 'review', 'systematic_review', 'meta_analysis',
               'trial_registration', 'database_record', 'undetermined')
RESEARCH_SETTINGS = ('human', 'animal_in_vivo', 'ex_vivo', 'in_vitro', 'in_silico')


def _label_schema(vocabulary):
    # Constrain generation, but leave individual label validation to Python after finding validation.
    return WithJsonSchema(dict(type='array', items=dict(type='object', additionalProperties=False,
        required=['label', 'unit_id', 'quote'], properties=dict(
            label=dict(type='string', enum=list(vocabulary)), unit_id=dict(type='string'), quote=dict(type='string')))))


class ClassifiedFinding(TextFinding):
    # Require explicit arrays when generating, tolerate omissions when reading model replies.
    model_config = ConfigDict(json_schema_extra={'required': ['quotes', 'evidence_types', 'settings']})
    evidence_types: Annotated[Any, _label_schema(EVIDENCE_TYPES)] = Field(default_factory=list)
    settings: Annotated[Any, _label_schema(RESEARCH_SETTINGS)] = Field(default_factory=list)


class ClassifiedWire(ExtractionWire):
    findings: list[ClassifiedFinding] = Field(default_factory=list)

    def decode(self):
        return super().decode(ClassifiedExtraction)


class ClassifiedExtraction(Extraction):
    hosted_wire: ClassVar[type[StageModel]] = ClassifiedWire
    findings: list[ClassifiedFinding] = Field(default_factory=list)
    label_instruction: ClassVar[str] = (
        'For each finding, supply evidence_types and settings arrays. Use only explicit evidence for that finding. '
        'Each label needs a unit_id and the shortest sufficient verbatim quote from a read unit of the same record in this batch. '
        'Registration alone does not establish clinical evidence. Labels are interpretations, not support decisions. '
        'A different sentence may establish the setting. Do not infer from publication type or other records. '
        'Use [] when not established here; this does not imply absence. ')


_PUBLICATION_TYPES = {
    'review': 'review', 'review-article': 'review', 'systematic review': 'systematic_review',
    'systematic-review': 'systematic_review', 'meta-analysis': 'meta_analysis', 'clinical trial': 'original_research',
    'network meta-analysis': 'meta_analysis',
    'randomized controlled trial': 'original_research', 'controlled clinical trial': 'original_research',
}


_NON_ORIGINAL_TAGS = {
    'editorial', 'comment', 'letter', 'news', 'published erratum', 'retraction notice',
    'retraction of publication', 'clinical trial protocol',
}


def native_study_types(material):
    """Classify the record only. Pointers are relative to the selected material, not the model input."""
    raw, source = material['raw_record'], material['source']
    values = []
    types = set()
    reason = 'unrecognized_record'
    if source == 'europe_pmc':
        container = raw.get('pubTypeList')
        tags = container.get('pubType') if isinstance(container, dict) else None
        reason = 'missing_publication_type'
        if tags is not None and not isinstance(tags, list):
            values.append(dict(pointer='/raw_record/pubTypeList/pubType', value=deepcopy(tags)))
            reason = 'invalid_publication_type_shape'
        generic_research = False
        suppress_generic = False
        for i, value in enumerate(tags if isinstance(tags, list) else []):
            values.append(dict(pointer=f'/raw_record/pubTypeList/pubType/{i}', value=deepcopy(value)))
            if not isinstance(value, str) or not value.strip():
                continue
            reason = 'insufficient_publication_type'
            tag = value.strip().casefold()
            if tag == 'research-article':
                generic_research = True
            elif tag in _NON_ORIGINAL_TAGS:
                suppress_generic = True
            elif tag in _PUBLICATION_TYPES:
                types.add(_PUBLICATION_TYPES[tag])
            elif re.fullmatch(r'clinical trial, phase (i|ii|iii|iv)', tag):
                types.add('original_research')
        if generic_research and suppress_generic:
            reason = 'conflicting_publication_types'
        elif generic_research and not types.intersection({'review', 'systematic_review', 'meta_analysis'}):
            types.add('original_research')
    elif source == 'clinicaltrials_gov':
        protocol = raw.get('protocolSection')
        identification = protocol.get('identificationModule') if isinstance(protocol, dict) else None
        nct = identification.get('nctId') if isinstance(identification, dict) else None
        if isinstance(nct, str) and nct.strip():
            types.add('trial_registration')
            values.append(dict(pointer='/raw_record/protocolSection/identificationModule/nctId', value=nct))
        reason = 'missing_trial_identifier'
    elif source in ('open_targets', 'chembl'):
        types.add('database_record')
        values.append(dict(pointer='/source', value=source))
    return dict(study_types=[t for t in NATIVE_STUDY_TYPES if t in types] or ['undetermined'],
                native_values=values, undetermined_reason=None if types else reason)


def compact_labels(finding):
    classification = finding.get('classification')
    if not isinstance(classification, dict) or any(not isinstance(classification.get(k), dict)
                                                   for k in LABEL_VOCABULARIES):
        raise ValueError('Missing finding classification')
    return {axis: list(classification[axis]) for axis in LABEL_VOCABULARIES}


def native_kind(material):
    raw=material['raw_record']
    if 'score' in raw and 'target' in raw:kind='disease_target_association'
    elif 'tractability' in raw:kind='native_tractability'
    elif 'median' in raw and 'unit' in raw:kind='native_expression'
    elif 'drug' in raw:kind='native_drug_candidate'
    elif 'molecule_chembl_id' in raw:kind='native_mechanism'
    elif 'protocolSection' in raw:kind='study_record'
    elif material['source']=='europe_pmc':kind='publication_record'
    else:kind='other_source_record'
    return kind


def native_card(record_id,material,reference, *, research_classification=False):
    raw=material['raw_record']
    kind=native_kind(material)
    structured=kind.startswith('native_') or kind=='disease_target_association'
    drug=raw.get('drug') or {}
    anchors=dict(native_target_id=material.get('native_target_id'),
        drug={k:deepcopy(drug[k]) for k in ('id','name','drugType','maximumClinicalStage') if k in drug},
        record_maximum_stage=raw.get('maxClinicalStage',raw.get('max_phase')),
        mechanism_drug_id=raw.get('molecule_chembl_id'),native_unit=raw.get('unit'),
        native_method=raw.get('datatypeId'),group_scopes=deepcopy(material.get('group_scopes',{})),
        scope_note='Maximum phase is not each listed disease phase; unbound/parent-gene/background stays at its original scope.')
    texts=[]
    # Available narrative fields, not a required biomedical checklist. Bibliography,
    # cities/addresses, identifiers and native categorical labels stay Python facts.
    unclassified=[]
    # Structured source records are already facts, not a request for model copying.
    if not structured:
        for path,value in leaves(raw):
            if isinstance(value,str) and value:
                role=text_role(kind,path)
                if role=='research_text':texts.append(dict(record_id=record_id,field_path=path,start=0,end=len(value),text=value))
                elif role=='unclassified':unclassified.append(dict(field_path=path,characters=len(value),status='unclassified_not_text_analyzed'))
    text_paths={t['field_path'] for t in texts}
    entries=[]
    def entries_at(node,path=''):
        if path in text_paths:
            entries.append(dict(pointer=path,meaning=meaning(path),text_characters=len(node),value_state=state(node),
                                value_location='Original text retained locally and processed through position-linked text units'))
        elif isinstance(node,dict) and node:
            for key,value in node.items():entries_at(value,path+'/'+key.replace('~','~0').replace('/','~1'))
        elif isinstance(node,list) and node:
            # Each list entry is atomic (e.g. an indication or outcome table entry).
            for index,value in enumerate(node):
                entries.append(dict(pointer=path+'/'+str(index),meaning=meaning(path+'/'+str(index)),
                                    value=deepcopy(value),value_state=state(value),native_row=isinstance(value,dict)))
        else:entries.append(dict(pointer=path,meaning=meaning(path),value=deepcopy(node),value_state=state(node)))
    entries_at(raw)
    card=dict(record_id=record_id,kind=kind,source=material['source'],anchors=anchors,
              native_entries=entries,facts=fact_index(entries),reference=deepcopy(reference),findings=[],unclassified_text_fields=unclassified,
              text_status='not_required' if not texts else 'pending')
    if research_classification:
        card['study_classification'] = native_study_types(material)
    return card,texts


def quote_positions(text,quote):
    """Every (start, end) in text matching quote with each whitespace run equal to any non-empty run.

    Models copy line breaks unreliably (live Q6 batch 1: source `\\n`, quote `\\n\\n`); words, punctuation and their
    order must still match exactly. The caller stores text[start:end], so a span quote is always source bytes.
    Overlapping matches kept: ambiguity is preserved, never resolved by guessing.
    """
    words=quote.split()
    if not words:return []
    pattern=re.compile(r'\s+'.join(map(re.escape,words)));found=[];offset=0
    while (match:=pattern.search(text,offset)):
        found.append((match.start(),match.end()));offset=match.start()+1
    return found


def _quote_spans(unit, quote):
    return [dict(record_id=unit['record_id'], field_path=unit['field_path'],
                 start=unit['start'] + start, end=unit['start'] + end, quote=unit['text'][start:end])
            for start, end in quote_positions(unit['text'], quote)]


LABEL_VOCABULARIES = {'evidence_types': EVIDENCE_TYPES, 'settings': RESEARCH_SETTINGS}


def _classify_finding(finding, record_id, units, accounts):
    classified = dict(evidence_types={}, settings={}, rejected=[])
    for field, vocabulary in LABEL_VOCABULARIES.items():
        if field not in finding.model_fields_set:
            classified['rejected'].append(dict(field=field, reason='missing_field'))
            continue
        items = getattr(finding, field)
        if not isinstance(items, list):
            classified['rejected'].append(dict(field=field, reason='expected_list'))
            continue
        for i, item in enumerate(items):
            reason = 'invalid_label_shape'
            if (isinstance(item, dict) and set(item) == {'label', 'unit_id', 'quote'}
                    and all(isinstance(v, str) for v in item.values())):
                label, key, quote = item['label'], item['unit_id'], item['quote']
                if label not in vocabulary:
                    reason = 'unknown_label'
                elif key not in units:
                    reason = 'outside_batch'
                elif key not in accounts:
                    reason = 'unit_not_read'
                elif units[key]['record_id'] != record_id:
                    reason = 'different_record'
                elif not any(c.isalnum() for c in quote) or not (spans := _quote_spans(units[key], quote)):
                    reason = 'quote_not_found'
                else:
                    saved = classified[field].setdefault(label, [])
                    for span in spans:
                        if span not in saved:
                            saved.append(span)
                    continue
            classified['rejected'].append(dict(field=field, index=i, reason=reason))
    return classified


def validate_extraction(response,units):
    by_id={u['unit_id']:u for u in units}
    groups=[response.accounts,response.irrelevant,response.unprocessed]
    ids=[key for group in groups for key in group]
    if len(ids)!=len(set(ids)) or set(ids)!=by_id.keys():
        raise ValueError('Text read/irrelevant/unprocessed dispositions must cover exactly this batch once')
    if any(not text.strip() for group in groups for text in group.values()):
        raise ValueError('Empty textual account is not a valid mechanical coverage record')
    result=[]
    for finding in response.findings:
        spans=[]
        for key,quote in finding.quotes.items():
            if key not in by_id or not quote:raise ValueError('Unknown text reference or empty quote')
            if key not in response.accounts:raise ValueError('A finding cannot cite an irrelevant or unprocessed unit')
            matches = _quote_spans(by_id[key], quote)
            if not matches:raise ValueError('Quote is not a substring of its original text unit (whitespace runs aside)')
            spans.extend(matches)  # Preserve ambiguity, never guess which identical phrase was intended.
        row=finding.model_dump(exclude={'quotes', 'evidence_types', 'settings'});row['spans']=spans;result.append(row)
        if len({s['record_id'] for s in spans})!=1:
            raise ValueError('One extracted finding cannot mix different source records; comparison is a later stage')
        if isinstance(finding, ClassifiedFinding):
            row['classification'] = _classify_finding(finding, spans[0]['record_id'], by_id, response.accounts)
    return result


def exact_findings(rows):
    # Absolute finding positions identify overlapping copies. Classification never creates a new finding.
    unique = {}
    for row in rows:
        key = digest({k: v for k, v in row.items() if k != 'classification'})
        if key not in unique:
            unique[key] = deepcopy(row)
        elif 'classification' in row:
            saved = unique[key]['classification']
            for field in ('evidence_types', 'settings'):
                for label, spans in row['classification'][field].items():
                    target = saved[field].setdefault(label, [])
                    target.extend(span for span in spans if span not in target)
            for item in row['classification']['rejected']:
                if item not in saved['rejected']:
                    saved['rejected'].append(deepcopy(item))
    for row in unique.values():
        if 'classification' in row:
            for field, vocabulary in LABEL_VOCABULARIES.items():
                labels = row['classification'][field]
                row['classification'][field] = {k: labels[k] for k in vocabulary if k in labels}
    return list(unique.values())


def source_links(materials):
    groups={}
    for rid,m in materials.items():
        raw=m['raw_record'];values=[]
        if m['source']=='europe_pmc':
            if raw.get('doi'):values.append(('DOI',raw['doi']))
            if raw.get('source')=='MED' and raw.get('id'):values.append(('PMID',raw['id']))
        nct=((raw.get('protocolSection') or {}).get('identificationModule') or {}).get('nctId')
        if nct:values.append(('NCT',nct))
        for kind,value in values:groups.setdefault((m['source'],kind,str(value)),[]).append(rid)
    return [dict(source=s,id_type=t,native_id=i,record_ids=ids,
                 meaning='Exact same-source identifier link only; reports/versions retained; study independence unconfirmed')
            for (s,t,i),ids in groups.items() if len(ids)>1]
