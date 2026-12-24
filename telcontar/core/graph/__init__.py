"""The knowledge graph of a base: a projection of its records, queried with Cypher (ADR-35).

Nothing here imports a graph engine at module level: the engine packages load when a store opens
one, so the MCP server starts without them.
"""
