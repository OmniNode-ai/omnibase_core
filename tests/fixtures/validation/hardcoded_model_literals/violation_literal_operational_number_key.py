# SPDX-FileCopyrightText: 2025 OmniNode.ai Inc.
# SPDX-License-Identifier: MIT
def ask(client, url):
    return client.get(url, params={"per_page": 100})
