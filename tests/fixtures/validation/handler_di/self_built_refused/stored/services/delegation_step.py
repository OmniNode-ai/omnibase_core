# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT
class Poller:
    def __init__(self):
        self._handler = None

    def poll(self, request):
        if self._handler is None:
            self._handler = HandlerDelegateSkill()
        return self._handler.handle(request)
