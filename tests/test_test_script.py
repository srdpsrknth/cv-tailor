"""scripts/test.py picks the tests a change can affect, and nothing is dropped from `full`."""
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('cvtailor_test_script', ROOT / 'scripts' / 'test.py')
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)


def test_a_changed_test_file_is_selected():
    assert runner.changed_tests(['tests/test_test_script.py']) == ['tests/test_test_script.py']


def test_a_changed_module_selects_the_tests_that_mention_it():
    # `profile_store` is imported by tests/conftest.py's fixtures and by its own test file.
    selected = runner.changed_tests(['backend/services/profile_store.py'])
    assert 'tests/test_profile_store.py' in selected


def test_a_change_outside_the_code_selects_nothing():
    assert runner.changed_tests(['docs/TESTING.md', 'web/src/App.svelte']) == []


def test_quick_leaves_out_only_the_latex_tests_and_full_leaves_out_nothing(monkeypatch):
    calls = []
    monkeypatch.setattr(runner, '_pytest', lambda extra, args: calls.append((extra, args)) or 0)
    assert runner.main(['quick']) == 0
    assert runner.main(['full']) == 0
    assert calls == [(['-m', 'not requires_latex'], []), ([], [])]
