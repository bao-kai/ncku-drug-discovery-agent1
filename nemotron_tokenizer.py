"""Pinned Nemotron tokenizer for local token estimates (Agent 2 capacity checks).

One file serves Ultra 550B and Lightning 30B: tokenizer.json is byte-identical (same SHA256) in both NVIDIA HF repos.
Setup, once per clone, needs network: `python agent.py setup-tokenizer`.
Downloaded under the OpenMDW-1.1 grant into a git-ignored directory; nothing from the model repo is committed.
"""
from __future__ import annotations

import hashlib
import os
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
TOKENIZER_URL = ('https://huggingface.co/nvidia/NVIDIA-Nemotron-3-Ultra-550B-A55B-NVFP4/resolve/'
                 '02462641f13d3af838b904f48195b9bb8a1e4ebc/tokenizer.json')
TOKENIZER_SHA256 = '623c34567aebb18582765289fbe23d901c62704d6518d71866e0e58db892b5b7'
TOKENIZER_PATH = ROOT / 'model_assets' / 'nemotron_tokenizer' / 'tokenizer.json'
SETUP_COMMAND = 'python agent.py setup-tokenizer'


class TokenizerSetupError(RuntimeError):
    pass


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda: f.read(1 << 20), b''):
            digest.update(block)
    return digest.hexdigest()


def install_tokenizer(path: Path | None = None, *, url: str = TOKENIZER_URL, sha256: str = TOKENIZER_SHA256,
                      get=None) -> Path:
    """Download the commit-pinned tokenizer.json; keep it only if its SHA256 matches. Verified file present -> no download."""
    path = Path(path or TOKENIZER_PATH)
    if path.is_file() and _file_sha256(path) == sha256:
        return path
    if get is None:
        import requests
        get = requests.get
    path.parent.mkdir(parents=True, exist_ok=True)
    # Own temp file per call, same dir (atomic replace): a shared name let a concurrent run rename unverified bytes.
    fd, name = tempfile.mkstemp(prefix=path.name + '.', suffix='.partial', dir=path.parent)
    partial = Path(name)
    digest = hashlib.sha256()
    try:
        with os.fdopen(fd, 'wb') as f:
            with get(url, stream=True, timeout=(30, 300)) as response:
                response.raise_for_status()
                for block in response.iter_content(1 << 20):
                    digest.update(block)
                    f.write(block)
        if digest.hexdigest() != sha256:
            raise TokenizerSetupError(f'Downloaded tokenizer SHA256 {digest.hexdigest()} != pinned {sha256}; refused, nothing installed')
        partial.replace(path)
    finally:
        partial.unlink(missing_ok=True)
    return path


def load_token_counter(path: Path | None = None):
    """-> counter(text) -> token count. Missing package, missing file or hash mismatch -> TokenizerSetupError naming the setup command."""
    path = Path(path or TOKENIZER_PATH)
    try:
        from tokenizers import Tokenizer
    except ImportError as exc:
        raise TokenizerSetupError(f'Package tokenizers is not installed: pip install -r requirements.txt, then {SETUP_COMMAND}') from exc
    if not path.is_file():
        raise TokenizerSetupError(f'Nemotron tokenizer missing at {path}; run {SETUP_COMMAND}')
    data = path.read_bytes()  # verified bytes are the bytes loaded: no check-then-reopen gap
    if hashlib.sha256(data).hexdigest() != TOKENIZER_SHA256:
        raise TokenizerSetupError(f'Nemotron tokenizer at {path} does not match pinned SHA256 {TOKENIZER_SHA256}; run {SETUP_COMMAND}')
    tokenizer = Tokenizer.from_str(data.decode('utf-8'))
    return lambda text: len(tokenizer.encode(text, add_special_tokens=False).ids)
