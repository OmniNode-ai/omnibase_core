# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT
def main(config):
    bus = EventBusKafka(config)
    handler = HandlerDelegateSkill()
    return bus, handler
