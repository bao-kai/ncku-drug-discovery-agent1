"""Strict JSON-object parsing for recorded model responses: one object, no duplicate keys, no NaN/Infinity."""
import json
import re


def parse_json_object(text):
    """One complete JSON object, optionally enclosed in one complete fence."""
    text = text.strip()
    if text.startswith('```'):
        match = re.fullmatch(r'```(?:json)?[ \t]*\r?\n([\s\S]*?)\r?\n```', text)
        if not match:
            raise ValueError('Expected one complete JSON fence')
        text = match.group(1)
    def unique(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError('Duplicate JSON key: ' + key)
            result[key] = value
        return result
    def invalid_constant(value):
        raise ValueError('Invalid JSON constant: ' + value)
    proposal = json.loads(text, object_pairs_hook=unique, parse_constant=invalid_constant)
    if not isinstance(proposal, dict):
        raise ValueError('Expected one JSON object')
    return proposal
