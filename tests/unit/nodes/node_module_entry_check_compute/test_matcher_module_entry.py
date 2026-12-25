# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT
"""Command reading and entry-block reading (OMN-28348)."""

import pytest

from omnibase_core.nodes.node_module_entry_check_compute.matcher_module_entry import (
    has_entry_block,
    module_names,
)


@pytest.mark.parametrize(
    ("command", "expected"),
    [
        ("python -m a.b", ["a.b"]),
        ("uv run python -m a.b src/", ["a.b"]),
        ("env -u PYTHONPATH uv run python3.12 -m a.b", ["a.b"]),
        ("python -I -W ignore -X dev -m a.b", ["a.b"]),
        ("/usr/bin/python3 -um a.b", ["a.b"]),
        ("python -m \\\n    a.b --x", ["a.b"]),
        ("# python -m a.b", []),
        ("echo ok # python -m a.b", []),
        ("echo '#' && python -m a.b", ["a.b"]),
        ("x=${#y}; python -m a.b", ["a.b"]),
        ("bash -c 'python -m a.b'", ["a.b"]),
        ("out=$(python -m a.b)", ["a.b"]),
        ("python -m a.b;python -m c.d && true", ["a.b", "c.d"]),
        ("python -m a.${X}", ["a.${X}"]),
        ("python script.py -m a.b", []),
        ("git commit -m a.b", []),
        ("mypython -m a.b", []),
        ("python -c 'x' -m a.b", []),
        ('echo "run python -m a.b"', []),
        ("bash -e -o pipefail -c '\n  python -m a.b\n'", ["a.b"]),
        ("cat <<E\nit's\nE\npython -m a.b", ["a.b"]),
    ],
)
def test_module_names(command, expected):
    assert module_names(command) == expected


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("if __name__ == '__main__':\n    main()\n", True),
        ('if "__main__" == __name__:\n    main()\n', True),
        ("def main():\n    pass\n", False),
        ("# if __name__ == '__main__':\n", False),
        ('"""\nif __name__ == "__main__":\n"""\n', False),
        ("def f():\n    if __name__ == '__main__':\n        pass\n", False),
        ("if __name__ != '__main__':\n    pass\n", False),
        ("if __name__ == 'other':\n    pass\n", False),
    ],
)
def test_has_entry_block(source, expected):
    assert has_entry_block(source) is expected
