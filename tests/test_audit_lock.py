from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "audit_lock.py"

if not SCRIPT.exists():
    pytest.skip("only in the repository", allow_module_level=True)

spec = importlib.util.spec_from_file_location("audit_lock", SCRIPT)
assert spec is not None
assert spec.loader is not None
audit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(audit)


@pytest.fixture(autouse=True)
def accepted(monkeypatch):
    monkeypatch.setattr(audit, "ACCEPTED", {"old==1.0"})


def test_every_version_is_checked_whatever_python_it_is_for():
    lock = """\
filelock==4.1.0 ; python_full_version == '3.10.*' \\
    --hash=sha256:aa
    # via virtualenv
filelock==4.4.1 ; python_full_version >= '3.11' \\
    --hash=sha256:bb
idna==3.21 \\
    --hash=sha256:cc
"""
    assert audit.batches(lock) == [
        ["filelock==4.1.0", "idna==3.21"],
        ["filelock==4.4.1"],
    ]


def test_a_line_it_cannot_check_is_an_error():
    with pytest.raises(ValueError, match="not an exact version"):
        audit.batches("idna>=3\n")


def test_accepted_versions_pass():
    assert audit.judge({"old==1.0": {"CVE-1"}}) == ([], ["old==1.0"])


def test_other_vulnerable_versions_fail():
    problems, _ = audit.judge({"old==1.0": {"CVE-1"}, "new==2.0": {"CVE-2"}})
    assert problems == ["new==2.0: CVE-2"]


def test_malware_fails_even_in_an_accepted_version():
    problems, accepted = audit.judge({"old==1.0": {"CVE-1", "MAL-2"}})
    assert problems == ["old==1.0: CVE-1, MAL-2"]
    assert accepted == []


def test_an_accepted_version_no_longer_needed_fails():
    assert audit.judge({}) == (["old==1.0: remove it from ACCEPTED"], [])
