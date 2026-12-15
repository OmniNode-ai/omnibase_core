# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT
class Poller:
    def __init__(self, handler, bus):
        self._handler = handler
        self._bus = bus

    def poll(self, request):
        return self._handler.handle(request)
