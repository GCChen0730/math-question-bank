"""Phase 2 protocol retirement: execution entries are sealed, read paths survive.

The retired splitting protocols must not start new model requests or regenerate
question text. Their top-level execution entries now raise a fixed RuntimeError
as the first statement, while local read/replay helpers remain usable. This file
is the shared guard for that contract and for the production entry in main.py.
"""
import ast
import importlib
import inspect
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
PREFIX = "protocol retired:"

# (module, attribute, canonical entry name used in the retirement message)
SEALED = [
    ("pdf_legacy_parse", "execute_legacy_pdf_parse", "execute_legacy_pdf_parse"),
    ("pdf_split_parallel", "request_pdf_parallel_split", "request_pdf_parallel_split"),
    ("pdf_full_context_split", "request_full_context_pdf_split", "request_full_context_pdf_split"),
    ("document_project_parse", "run_project_legacy_parse", "run_project_legacy_parse"),
    ("document_project_parse", "parse_project_legacy_pdf", "run_project_legacy_parse"),
    ("document_project_draft", "execute_pdf_local_draft", "execute_pdf_local_draft"),
    ("document_project_pipeline", "parse_project_pdf", "parse_project_pdf"),
    ("pdf_local_request", "request_pdf_local_structure", "request_pdf_local_structure"),
]

SEALED_MODULES = sorted({module for module, _, _ in SEALED})
SEALED_NAMES = {attr for _, attr, _ in SEALED} | {canonical for _, _, canonical in SEALED}

# Local, deterministic read/replay helpers that must stay available.
READ_ENTRIES = [
    ("pdf_page_fragments", "validate_pdf_page_fragments"),
    ("pdf_fragment_draft", "prepare_pdf_fragment_draft"),
    ("pdf_fragment_sources", "prepare_pdf_fragment_sources"),
    ("pdf_fragment_sources", "invalidate_pdf_fragment_derivation"),
    ("pdf_local_draft", "prepare_pdf_local_draft"),
    ("pdf_local_structure", "prepare_pdf_local_structure"),
    ("pdf_local_structure", "build_pdf_local_structure_messages"),
    ("pdf_local_structure", "adopt_pdf_local_structure_response"),
    ("pdf_local_request", "validate_cached_pdf_local_result"),
    ("pdf_full_context_split", "full_context_pdf_split_eligibility"),
    ("pdf_split_parallel", "pdf_split_request_slot"),
    ("pdf_ocr_protocol_recovery", "restore_pdf_protocol_pages"),
    ("pdf_transcription_checkpoint", "restore_project_pdf_transcription_witnesses"),
]


def _dummy_arguments(func):
    """Build arguments so a function body runs even if it takes required args."""
    args, kwargs = [], {}
    for parameter in inspect.signature(func).parameters.values():
        if parameter.kind in (parameter.VAR_POSITIONAL, parameter.VAR_KEYWORD):
            continue
        if parameter.default is not parameter.empty:
            continue
        if parameter.kind is parameter.KEYWORD_ONLY:
            kwargs[parameter.name] = None
        else:
            args.append(None)
    return args, kwargs


def _call_with_dummy(func):
    args, kwargs = _dummy_arguments(func)
    return func(*args, **kwargs)


def _is_retired(exc):
    return isinstance(exc, RuntimeError) and str(exc).startswith(PREFIX)


@pytest.mark.parametrize("module_name,attr,canonical", SEALED)
def test_execution_entry_raises_retirement(module_name, attr, canonical):
    func = getattr(importlib.import_module("mathbank." + module_name), attr)
    with pytest.raises(RuntimeError) as excinfo:
        _call_with_dummy(func)
    assert str(excinfo.value) == "{} {}.{}".format(PREFIX, module_name, canonical)


def test_legacy_alias_is_the_same_sealed_entry():
    from mathbank.document_project_parse import parse_project_legacy_pdf, run_project_legacy_parse
    assert parse_project_legacy_pdf is run_project_legacy_parse


@pytest.mark.parametrize("module_name,attr", READ_ENTRIES)
def test_read_entry_is_not_sealed(module_name, attr):
    func = getattr(importlib.import_module("mathbank." + module_name), attr)
    try:
        _call_with_dummy(func)
    except RuntimeError as exc:
        if _is_retired(exc):
            pytest.fail("read path was sealed: {}.{} -> {}".format(module_name, attr, exc))
    except Exception:
        # Producing an error for placeholder input still proves the body, not a
        # retirement guard, is the first thing that runs.
        pass


def test_legacy_parse_cache_read_and_replay_still_works(tmp_path):
    from mathbank.document_projects import DocumentProjectStore
    from mathbank.document_project_parse import LegacyParseCache

    store = DocumentProjectStore(tmp_path / "projects")
    project_id = store.create(b"%PDF-retirement-read", "retirement.pdf", {}, {})["project_id"]
    sha = store.get(project_id)["source_sha256"]
    binding = {"source_document_sha256": sha}
    cache = LegacyParseCache(store, project_id, binding, "fingerprint", None,
                             {"cache_errors": []}, lambda: None)

    assert cache._load("accepted", "final") is None
    assert cache._save("accepted", "final", {"questions": []}) is True
    assert cache._load("accepted", "final") == {"questions": []}


def _call_targets(tree):
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Name):
                yield func.id
            elif isinstance(func, ast.Attribute):
                yield func.attr


def test_main_entry_never_calls_a_sealed_execution_entry():
    tree = ast.parse((ROOT / "main.py").read_text(encoding="utf-8"))
    offenders = sorted({name for name in _call_targets(tree) if name in SEALED_NAMES})
    assert offenders == []


def test_run_pdf_parsing_task_body_does_not_reference_sealed_modules():
    tree = ast.parse((ROOT / "main.py").read_text(encoding="utf-8"))
    task = next(node for node in ast.walk(tree)
                if isinstance(node, ast.FunctionDef) and node.name == "run_pdf_parsing_task")
    referenced = set()
    for node in ast.walk(task):
        if isinstance(node, ast.Name):
            referenced.add(node.id)
        elif isinstance(node, ast.Attribute):
            referenced.add(node.attr)
    assert referenced.isdisjoint(set(SEALED_MODULES))
