# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT
def build(config):
    return EventBusKafka(config)


if __name__ == "__main__":
    build({})
