"""``tct install`` and ``tct uninstall``: connect telcontar to an AI runtime, and take it back.

Writes the runtime's MCP server entry and the skills, merging into the existing config file with a
backup, and records every change in a manifest so that uninstall removes exactly that. See
``runtimes.py`` for the formats this knows and how far they were checked.
"""
