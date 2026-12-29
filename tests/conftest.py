"""Offline suite: no socket requests; existing cases default to missing UniProt data."""
import os
import socket
import pytest
# Keep frozen Ultra fixtures independent of a local CLI selection.
os.environ['NIM_AGENT2_MODEL'] = 'ultra'
import query_uniprot


@pytest.fixture(autouse=True)
def offline_sources(monkeypatch):
    attempts=[]
    def denied(*args,**kwargs):
        attempts.append(True)
        raise AssertionError('Offline tests must mock research/model HTTP before opening a socket')
    monkeypatch.setattr(socket.socket,'connect',denied)
    monkeypatch.setattr(socket.socket,'connect_ex',denied)
    monkeypatch.setattr(socket,'create_connection',denied)
    monkeypatch.setattr(socket,'getaddrinfo',denied)
    monkeypatch.setattr(query_uniprot,'lookup_target',lambda mention,**kwargs:dict(
        status='not_found',entries=[],raw_pages=[{'results':[]}],source='uniprot',
        source_url='https://rest.uniprot.org/uniprotkb/search',retrieved_at='2026-11-24T00:00:00+00:00',
        isoform_list_state='not_obtained',error=None))
    yield
    assert not attempts,'An offline test attempted network access'
