# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT
def short(row: dict[str, str]) -> str:
    return row.get("sha", "")[:12]
