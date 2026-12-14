# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT
class Forwarder:
    def start(self, config):
        self._bus = EventBusKafka(config)
        return KafkaTransport.from_config(config)
