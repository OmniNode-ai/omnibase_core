# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT

"""Unit tests for checker_normalization_symmetry.

Detects producer/consumer topic-normalization asymmetry — specifically the
OMN-9215 class where a producer emits ``.send(TopicBase.X.strip(), ...)`` while
the consumer does ``.subscribe([TopicBase.X])`` unchanged, leading to dispatcher
key drift.

Minimum viable scope (OMN-9333):
    * `.strip()` asymmetry on TopicBase.X arguments to send/subscribe/handler_for.
    * OMN-9339 Pydantic model field-set symmetry.
    * OMN-9340 casefold/lower/upper case-normalization symmetry.
    * Follow-up filed: OMN-9341 (contract YAML).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from omnibase_core.validation import checker_normalization_symmetry as checker
from omnibase_core.validation.checker_normalization_symmetry import (
    NormalizationSymmetryChecker,
    scan_source_tree,
)

pytestmark = pytest.mark.unit


RED_PRODUCER_SOURCE = '''
"""Producer that strips whitespace off the topic before emit — OMN-9215 pattern."""
from omnibase_core.topics import TopicBase


class _Producer:
    def emit(self) -> None:
        topic = TopicBase.SESSION_STARTED.strip()
        self._bus.send(topic, {"foo": "bar"})
'''

RED_CONSUMER_SOURCE = '''
"""Consumer that subscribes to the raw TopicBase value — no strip."""
from omnibase_core.topics import TopicBase


class _Consumer:
    def register(self) -> None:
        self._bus.subscribe([TopicBase.SESSION_STARTED])
'''


GREEN_SYMMETRIC_STRIP_SOURCE = '''
"""Both sides strip — symmetric, validator should pass."""
from omnibase_core.topics import TopicBase


class _Producer:
    def emit(self) -> None:
        topic = TopicBase.SESSION_STARTED.strip()
        self._bus.send(topic, {})


class _Consumer:
    def register(self) -> None:
        self._bus.subscribe([TopicBase.SESSION_STARTED.strip()])
'''


GREEN_SYMMETRIC_RAW_SOURCE = '''
"""Neither side strips — symmetric, validator should pass."""
from omnibase_core.topics import TopicBase


class _Producer:
    def emit(self) -> None:
        self._bus.send(TopicBase.SESSION_STARTED, {})


class _Consumer:
    def register(self) -> None:
        self._bus.subscribe([TopicBase.SESSION_STARTED])
'''


RED_CASE_NORMALIZATION_SOURCE = '''
"""Producer lowercases the topic while consumer keeps the raw TopicBase value."""
from omnibase_core.topics import TopicBase


class _Producer:
    def emit(self) -> None:
        self._bus.send(TopicBase.SESSION_STARTED.lower(), {})


class _Consumer:
    def register(self) -> None:
        self._bus.subscribe([TopicBase.SESSION_STARTED])
'''


GREEN_CASE_NORMALIZATION_TEMPLATE = '''
"""Both sides apply the same case normalization transform."""
from omnibase_core.topics import TopicBase


class _Producer:
    def emit(self) -> None:
        self._bus.send(TopicBase.SESSION_STARTED.{transform}(), {{}})


class _Consumer:
    def register(self) -> None:
        self._bus.subscribe([TopicBase.SESSION_STARTED.{transform}()])
'''


PYDANTIC_RED_MODELS_SOURCE = """
from pydantic import BaseModel


class ProducerEnvelope(BaseModel):
    event_id: str
    payload: str
    trace_id: str


class ConsumerEnvelope(BaseModel):
    event_id: str
    payload: str
    received_at: str
"""


PYDANTIC_RED_PRODUCER_SOURCE = """
from omnibase_core.topics import TopicBase
from models import ProducerEnvelope as M


class _Producer:
    def emit(self) -> None:
        event = M(event_id="evt-1", payload="payload", trace_id="trace-1")
        self._bus.send(TopicBase.SESSION_STARTED, event)
"""


PYDANTIC_RED_CONSUMER_SOURCE = """
from omnibase_core.topics import TopicBase
from models import ConsumerEnvelope


class _Consumer:
    def register(self) -> None:
        self._bus.subscribe(TopicBase.SESSION_STARTED, ConsumerEnvelope)
"""


PYDANTIC_GREEN_MODELS_SOURCE = """
from pydantic import BaseModel


class SharedEnvelope(BaseModel):
    event_id: str
    payload: str
    trace_id: str
"""


PYDANTIC_GREEN_PRODUCER_SOURCE = """
from omnibase_core.topics import TopicBase
from models import SharedEnvelope as ProducerEnvelope


class _Producer:
    def emit(self) -> None:
        self._bus.send(
            TopicBase.SESSION_STARTED,
            ProducerEnvelope(event_id="evt-1", payload="payload", trace_id="trace-1"),
        )
"""


PYDANTIC_GREEN_CONSUMER_SOURCE = """
from omnibase_core.topics import TopicBase
from models import SharedEnvelope as ConsumerEnvelope


class _Consumer:
    def register(self) -> None:
        self._bus.subscribe(TopicBase.SESSION_STARTED, ConsumerEnvelope)
"""


def _write_fixture(tmp_path: Path, name: str, source: str) -> Path:
    path = tmp_path / name
    path.write_text(source)
    return path


class TestNormalizationSymmetryChecker:
    def test_flags_omn9215_whitespace_asymmetry(self, tmp_path: Path) -> None:
        _write_fixture(tmp_path, "producer.py", RED_PRODUCER_SOURCE)
        _write_fixture(tmp_path, "consumer.py", RED_CONSUMER_SOURCE)

        issues = scan_source_tree(tmp_path)

        assert len(issues) == 1, f"expected one asymmetry finding, got: {issues}"
        issue = issues[0]
        assert "SESSION_STARTED" in issue.message
        assert "strip" in issue.message.lower()
        assert "producer" in issue.message.lower()
        assert "consumer" in issue.message.lower()

    def test_passes_when_both_sides_strip(self, tmp_path: Path) -> None:
        _write_fixture(tmp_path, "symmetric_strip.py", GREEN_SYMMETRIC_STRIP_SOURCE)

        issues = scan_source_tree(tmp_path)

        assert issues == [], f"unexpected findings on symmetric-strip fixture: {issues}"

    def test_passes_when_neither_side_strips(self, tmp_path: Path) -> None:
        _write_fixture(tmp_path, "symmetric_raw.py", GREEN_SYMMETRIC_RAW_SOURCE)

        issues = scan_source_tree(tmp_path)

        assert issues == [], f"unexpected findings on symmetric-raw fixture: {issues}"

    def test_passes_when_no_topicbase_refs(self, tmp_path: Path) -> None:
        _write_fixture(
            tmp_path,
            "unrelated.py",
            "def f() -> int:\n    return 42\n",
        )

        issues = scan_source_tree(tmp_path)

        assert issues == []

    def test_ignores_producer_only_files(self, tmp_path: Path) -> None:
        """Producer emits with strip but no consumer anywhere — no asymmetry to flag."""
        _write_fixture(tmp_path, "producer_only.py", RED_PRODUCER_SOURCE)

        issues = scan_source_tree(tmp_path)

        assert issues == []

    def test_checker_visitor_records_topic_uses(self) -> None:
        """The ast.NodeVisitor records producer and consumer topic uses per file."""
        import ast

        tree = ast.parse(RED_PRODUCER_SOURCE)
        checker = NormalizationSymmetryChecker("producer.py")
        checker.visit(tree)

        assert len(checker.topic_uses) == 1
        use = checker.topic_uses[0]
        assert use.role == "producer"
        assert use.topic_name == "SESSION_STARTED"
        assert use.normalizations == ("strip",)

    def test_scope_isolation_prevents_cross_function_binding_reuse(
        self, tmp_path: Path
    ) -> None:
        """A topic binding in one function must not resolve in a sibling function."""
        source = """
from omnibase_core.topics import TopicBase

class _Handler:
    def setup(self) -> None:
        topic = TopicBase.SESSION_STARTED.strip()
        self._bus.send(topic, {})

    def teardown(self) -> None:
        # `topic` is not defined here; should NOT inherit from setup()
        self._bus.subscribe([TopicBase.SESSION_STARTED])
"""
        _write_fixture(tmp_path, "scope_test.py", source)
        issues = scan_source_tree(tmp_path)
        # Both sides use SESSION_STARTED; producer strips, consumer does not —
        # correctly flagged. Key assertion: the issue references teardown's consumer,
        # not a phantom binding carried over from setup.
        assert len(issues) == 1
        issue = issues[0]
        assert "SESSION_STARTED" in issue.message

    def test_divergent_pair_reporting_picks_actual_mismatch(
        self, tmp_path: Path
    ) -> None:
        """Issue message should cite the actually divergent producer+consumer pair."""
        source = """
from omnibase_core.topics import TopicBase

class _Mixed:
    def produce_strip(self) -> None:
        self._bus.send(TopicBase.SESSION_STARTED.strip(), {})

    def consume_raw(self) -> None:
        self._bus.subscribe([TopicBase.SESSION_STARTED])
"""
        _write_fixture(tmp_path, "mixed.py", source)
        issues = scan_source_tree(tmp_path)
        assert len(issues) == 1
        issue = issues[0]
        # The reported producer normalizations must be the divergent one (strip)
        assert "strip" in issue.message.lower()

    def test_flags_case_normalization_asymmetry(self, tmp_path: Path) -> None:
        _write_fixture(tmp_path, "case_normalization.py", RED_CASE_NORMALIZATION_SOURCE)

        issues = scan_source_tree(tmp_path)

        assert len(issues) == 1
        issue = issues[0]
        assert "transform asymmetry" in issue.message.lower()
        assert "lower" in issue.message
        assert "SESSION_STARTED" in issue.message

    @pytest.mark.parametrize("transform", ["casefold", "lower", "upper"])
    def test_passes_when_both_sides_use_same_case_transform(
        self, tmp_path: Path, transform: str
    ) -> None:
        _write_fixture(
            tmp_path,
            f"symmetric_{transform}.py",
            GREEN_CASE_NORMALIZATION_TEMPLATE.format(transform=transform),
        )

        issues = scan_source_tree(tmp_path)

        assert issues == []

    def test_flags_pydantic_schema_field_set_asymmetry(self, tmp_path: Path) -> None:
        _write_fixture(tmp_path, "models.py", PYDANTIC_RED_MODELS_SOURCE)
        _write_fixture(tmp_path, "producer.py", PYDANTIC_RED_PRODUCER_SOURCE)
        _write_fixture(tmp_path, "consumer.py", PYDANTIC_RED_CONSUMER_SOURCE)

        issues = scan_source_tree(tmp_path)

        assert len(issues) == 1
        issue = issues[0]
        assert "pydantic schema field-set asymmetry" in issue.message.lower()
        assert "ProducerEnvelope" in issue.message
        assert "ConsumerEnvelope" in issue.message
        assert "producer.py" in issue.message
        assert "consumer.py" in issue.message
        assert "trace_id" in issue.message
        assert "received_at" in issue.message

    def test_passes_when_both_sides_use_same_pydantic_model(
        self, tmp_path: Path
    ) -> None:
        _write_fixture(tmp_path, "models.py", PYDANTIC_GREEN_MODELS_SOURCE)
        _write_fixture(tmp_path, "producer.py", PYDANTIC_GREEN_PRODUCER_SOURCE)
        _write_fixture(tmp_path, "consumer.py", PYDANTIC_GREEN_CONSUMER_SOURCE)

        issues = scan_source_tree(tmp_path)

        assert issues == []


class TestOnlyCarriersAreParsed:
    """OMN-26925: the scan parses the files that can carry a finding, with the same verdict."""

    @staticmethod
    def _parsed(monkeypatch: pytest.MonkeyPatch) -> list[str]:
        parsed: list[str] = []
        original = checker.parse_source_module

        def recording(root: Path, path: Path, source: str) -> checker.SourceModule:
            parsed.append(path.name)
            module = original(root, path, source)
            assert module is not None
            return module

        monkeypatch.setattr(checker, "parse_source_module", recording)
        return parsed

    @staticmethod
    def _whole_tree(root: Path) -> list[checker.SymmetryFinding]:
        """The verdict with every file parsed, which is what the hook gave before."""
        return checker.scan_source_modules(
            [
                module
                for path in sorted(root.rglob("*.py"))
                if (
                    module := checker.parse_source_module(
                        root, path, path.read_text(encoding="utf-8")
                    )
                )
                is not None
            ]
        )

    def test_a_tree_with_no_paired_topic_parses_only_the_topic_files(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _write_fixture(tmp_path, "producer.py", RED_PRODUCER_SOURCE)
        _write_fixture(tmp_path, "models.py", PYDANTIC_RED_MODELS_SOURCE)
        _write_fixture(tmp_path, "unrelated.py", "def other() -> None: ...\n")
        assert self._whole_tree(tmp_path) == []
        parsed = self._parsed(monkeypatch)

        assert scan_source_tree(tmp_path) == []

        assert parsed == ["producer.py"]

    def test_a_schema_finding_needs_only_the_models_a_use_names(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _write_fixture(tmp_path, "consumer.py", PYDANTIC_RED_CONSUMER_SOURCE)
        _write_fixture(tmp_path, "models.py", PYDANTIC_RED_MODELS_SOURCE)
        _write_fixture(
            tmp_path,
            "other_models.py",
            "from pydantic import BaseModel\n\n\nclass Unused(BaseModel):\n    a: int\n",
        )
        _write_fixture(tmp_path, "producer.py", PYDANTIC_RED_PRODUCER_SOURCE)
        whole = self._whole_tree(tmp_path)
        parsed = self._parsed(monkeypatch)

        assert scan_source_tree(tmp_path) == whole
        assert len(whole) == 1

        assert parsed == ["consumer.py", "producer.py", "models.py"]
