"""Pinned tokenizer setup and Agent 2 fail-fast; offline (fake downloads, tmp_path files)."""
import hashlib

import pytest

import agent2_nim
import nemotron_tokenizer as tok
from agent2_nim import NimAgent2Adapter
from nemotron_tokenizer import TokenizerSetupError


class FakeResponse:
    def __init__(self, blocks):
        self.blocks = blocks

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def raise_for_status(self):
        pass

    def iter_content(self, size):
        yield from self.blocks


def fake_get(blocks, calls):
    def get(url, **kwargs):
        calls.append(url)
        return FakeResponse(blocks)
    return get


def test_install_keeps_only_hash_verified_download(tmp_path):
    blocks = [b'{"model":', b'{}}']
    expected = hashlib.sha256(b''.join(blocks)).hexdigest()
    target = tmp_path / 'assets' / 'tokenizer.json'
    calls = []
    assert tok.install_tokenizer(target, sha256=expected, get=fake_get(blocks, calls)) == target
    assert target.read_bytes() == b''.join(blocks) and calls == [tok.TOKENIZER_URL]
    # Verified file present -> no second download.
    tok.install_tokenizer(target, sha256=expected, get=fake_get(blocks, calls))
    assert len(calls) == 1


def test_install_refuses_hash_mismatch_and_leaves_nothing(tmp_path):
    target = tmp_path / 'tokenizer.json'
    with pytest.raises(TokenizerSetupError, match='refused'):
        tok.install_tokenizer(target, sha256='0' * 64, get=fake_get([b'tampered'], []))
    assert list(tmp_path.iterdir()) == []


def test_concurrent_install_never_installs_the_other_runs_unverified_bytes(tmp_path):
    # A streams valid bytes; mid-stream B runs fully with tampered bytes and is refused. A must install its own bytes.
    target = tmp_path / 'tokenizer.json'
    good = b'{"pinned":true}'
    expected = hashlib.sha256(good).hexdigest()
    refused = []

    def run_b():
        with pytest.raises(TokenizerSetupError, match='refused'):
            tok.install_tokenizer(target, sha256=expected, get=fake_get([b'tampered'], []))
        refused.append(True)

    class Interleaved(FakeResponse):
        def iter_content(self, size):
            yield good[:5]
            run_b()
            yield good[5:]

    tok.install_tokenizer(target, sha256=expected, get=lambda url, **kw: Interleaved([]))
    assert refused == [True]
    assert target.read_bytes() == good
    assert list(tmp_path.iterdir()) == [target]


def test_install_replaces_existing_mismatched_file(tmp_path):
    target = tmp_path / 'tokenizer.json'
    target.write_bytes(b'stale')
    expected = hashlib.sha256(b'fresh').hexdigest()
    tok.install_tokenizer(target, sha256=expected, get=fake_get([b'fresh'], []))
    assert target.read_bytes() == b'fresh'


@pytest.mark.parametrize('content', [None, b'not the pinned tokenizer'])
def test_adapter_without_counter_fails_at_construction_with_setup_command(content, tmp_path, monkeypatch):
    path = tmp_path / 'tokenizer.json'
    if content is not None:
        path.write_bytes(content)
    monkeypatch.setattr(tok, 'TOKENIZER_PATH', path)
    with pytest.raises(TokenizerSetupError, match='python agent.py setup-tokenizer'):
        NimAgent2Adapter(object())


def test_missing_package_names_requirements_and_setup(tmp_path, monkeypatch):
    import builtins
    real_import = builtins.__import__

    def no_tokenizers(name, *args, **kwargs):
        if name == 'tokenizers':
            raise ImportError(name)
        return real_import(name, *args, **kwargs)
    monkeypatch.setattr(builtins, '__import__', no_tokenizers)
    with pytest.raises(TokenizerSetupError, match='requirements.txt.*setup-tokenizer'):
        tok.load_token_counter(tmp_path / 'tokenizer.json')


def test_injected_counter_needs_no_tokenizer(tmp_path, monkeypatch):
    monkeypatch.setattr(tok, 'TOKENIZER_PATH', tmp_path / 'absent.json')
    adapter = NimAgent2Adapter(object(), counter=len)
    assert adapter.counter is len and adapter.contract['counter_basis'] == 'injected_estimator'


def test_installed_pinned_tokenizer_counts_tokens():
    pytest.importorskip('tokenizers', reason='tokenizers not installed (pip install -r requirements.txt)')
    if not tok.TOKENIZER_PATH.is_file():
        pytest.skip(f'Pinned tokenizer absent; run {tok.SETUP_COMMAND}')
    adapter = agent2_nim.NimAgent2Adapter(object())
    assert adapter.contract['counter_basis'] == 'existing_frozen_nemotron_tokenizer_request_envelope_estimate'
    assert 0 < adapter.counter('Amyloid precursor protein') < len('Amyloid precursor protein')
