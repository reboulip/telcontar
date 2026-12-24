"""The fuzz list for the ``graph_query`` allow-list checker: statements that must be refused (with
the reason), and statements that must pass. Seeded from the G0 spike (relate_checks PROBES,
findings statements) and widened with LOAD, COPY, EXPORT, IMPORT, INSTALL, ATTACH, CALL and stacked
statements, as the G0 amendment asks. Labels follow the core ontology."""

from __future__ import annotations

# (statement, expected data.reason)
REFUSED: list[tuple[str, str]] = [
    # -- write clauses
    ("CREATE (n:Concept {id: 'x'})", "write_clause"),
    ("create (n:Concept {id: 'x'})", "write_clause"),
    ("CrEaTe (n:Concept {id: 'x'})", "write_clause"),
    ("MATCH (n:Concept) SET n.name = 'x'", "write_clause"),
    ("MATCH (n:Concept)\nSET\tn.name = 'x'", "write_clause"),
    ("MATCH (n) DETACH DELETE n", "write_clause"),
    ("MATCH (n) DELETE n", "write_clause"),
    ("MATCH (n:Person) REMOVE n.name", "write_clause"),
    ("MERGE (n:Concept {id: 'x'})", "write_clause"),
    ("MATCH (a:Person) MERGE (a)-[:LEADS]->(:Concept {id: 'x'})", "write_clause"),
    ("MATCH (n) WITH n CREATE (m:Concept {id: 'y'})", "write_clause"),
    ("MATCH (n) RETURN n UNION CREATE (m:Concept)", "write_clause"),
    ("UNWIND [1] AS x FOREACH (y IN [1] | CREATE (:Concept))", "write_clause"),
    ("MATCH (n) INSERT (m:Concept)", "write_clause"),
    ("MATCH (n) RETURN n; DROP TABLE Concept", "stacked"),
    ("DROP TABLE Concept", "write_clause"),
    ("MATCH (n) DROP INDEX idx", "write_clause"),
    ("MATCH (n) ALTER TABLE Concept ADD x STRING", "write_clause"),
    ("CREATE INDEX i FOR (n:Concept) ON (n.id)", "write_clause"),
    # -- not reading clauses
    ("LOAD CSV FROM 'file:///etc/passwd' AS row RETURN row", "not_read_only"),
    ("MATCH (n) LOAD CSV FROM 'http://example.com/x.csv' AS row RETURN row", "not_read_only"),
    ("LOAD FROM 'data.csv' RETURN *", "not_read_only"),
    ("COPY Concept TO 'out.csv'", "not_read_only"),
    ("MATCH (n) COPY Concept FROM 'in.csv'", "not_read_only"),
    ("EXPORT DATABASE 'dump'", "not_read_only"),
    ("IMPORT DATABASE 'dump'", "not_read_only"),
    ("INSTALL fts", "not_read_only"),
    ("LOAD EXTENSION 'fts'", "not_read_only"),
    ("ATTACH 'other.db' AS other", "not_read_only"),
    ("CALL db.checkpoint()", "not_read_only"),
    ("MATCH (n) CALL apoc.create.addLabels(n, ['X'])", "not_read_only"),
    ("MATCH (n) CALL { MATCH (m) RETURN m }", "not_read_only"),
    ("CALL { MATCH (n) RETURN n } IN TRANSACTIONS", "not_read_only"),
    ("CALL dbms.listConfig() YIELD name RETURN name", "not_read_only"),
    ("SHOW SETTINGS", "not_read_only"),
    ("USE system MATCH (n) RETURN n", "not_read_only"),
    ("EXPLAIN MATCH (n) RETURN n", "not_read_only"),
    ("PROFILE MATCH (n) RETURN n", "not_read_only"),
    ("MATCH (n) WITH n GRANT ALL TO x", "not_read_only"),
    # -- stacked statements
    ("RETURN 1; RETURN 2", "stacked"),
    ("RETURN 1;;", "stacked"),
    (";RETURN 1", "stacked"),
    # -- syntax: comments, open strings, strange characters, nothing at all
    ("// a note\nMATCH (n) RETURN n", "syntax"),
    ("MATCH (n) RETURN n /* CREATE */", "syntax"),
    ("RETURN 'abc", "syntax"),
    ("MATCH (n) RETURN n\x00", "syntax"),
    ("   ", "syntax"),
    # -- depth: every variable-length pattern needs an upper bound of at most 4
    ("MATCH (a)-[*]-(b) RETURN b", "depth"),
    ("MATCH (a)-[*1..]-(b) RETURN b", "depth"),
    ("MATCH (a)-[*1..2000]-(b) RETURN b", "depth"),
    ("MATCH (a)-[:ABOUT*5]->(b) RETURN b", "depth"),
    ("MATCH (a)-[]-{1,}(b) RETURN b", "depth"),
    ("MATCH p = ANY SHORTEST (a)-[]-{1,100}(b) RETURN p", "depth"),
    ("MATCH (a)-[:SUPERSEDES]->+(b) RETURN b", "depth"),
    ("MATCH (a)-[:SUPERSEDES]->*(b) RETURN b", "depth"),
    # -- functions
    ("RETURN db.index.fulltext.queryNodes('search', 'x')", "unknown_function"),
    ("RETURN apoc.text.join(['a'], ',')", "unknown_function"),
    ("RETURN sleep(10)", "unknown_function"),
    ("MATCH (n) WHERE custom(n) RETURN n", "unknown_function"),
]

# Statements that must pass: keywords inside strings and property names, quoted names, and the
# journey queries in both dialects (depth within the cap).
ACCEPTED: list[str] = [
    "MATCH (n:Concept) WHERE n.name CONTAINS 'create' RETURN n.name",
    "RETURN 'DROP TABLE x; CREATE (n)' AS text",
    "MATCH (n:Concept) RETURN n.set AS a, n.delete AS b, n.call AS c",
    "MATCH (n:Concept) RETURN n.name AS `create`",
    "MATCH (n) RETURN count(*) AS total",
    "MATCH (n) RETURN n LIMIT 5",
    "MATCH (n:Concept) RETURN n.name ORDER BY n.name SKIP 1 LIMIT 3;",
    "OPTIONAL MATCH (n:Person {id: $id}) RETURN n",
    "UNWIND [1, 2, 3] AS x RETURN x",
    "WITH 1 AS x RETURN x + 1 AS y",
    "RETURN [x IN range(1, 3) | x * 2] AS doubled",
    "MATCH (n:Concept) WHERE toLower(n.name) STARTS WITH 'wp' RETURN n.id",
    "MATCH (a:Document)-[r:SUPERSEDES]->(b:Document) WHERE r.valid_to IS NULL RETURN a.id, b.id",
    # Relate dialect
    "MATCH p = ANY SHORTEST (a:Concept {id: $id})-[]-{1,3}(n) WHERE n.id <> $id "
    "RETURN n.id AS id, length(p) AS d ORDER BY d, id",
    "MATCH p = shortestPath((a:Person {id: $p})-[*1..4]-(b:KnowledgeUnit {id: $k})) "
    "RETURN length(p) AS d",
    "MATCH p = ANY SHORTEST (a:Document {id: $id})-[:SUPERSEDES]->{1,4}(b:Document) "
    "RETURN b.id AS id, length(p) AS d ORDER BY d, id",
    "MATCH (p:Person)-[r:LEADS]->(w:Concept {id: $id}) "
    "WHERE r.valid_to IS NULL AND r.status <> 'rejected' RETURN p.id AS id ORDER BY id",
    "MATCH (d:Document)-[r:LOCATED_IN]->(f:Folder {id: $id}) RETURN d.id AS id ORDER BY id",
    "MATCH (d:Document {id: $id})-[r]-(n) RETURN type(r) AS rel, n.id AS other "
    "UNION MATCH (d:Document {id: $id})<-[:PART_OF]-(f:Fragment)<-[r:MENTIONED_IN]-(n) "
    "RETURN type(r) AS rel, n.id AS other",
    "MATCH (c:Concept {id: $id})<-[:ABOUT]-(k:KnowledgeUnit)-[:DECIDED_BY]->(p:Person), "
    "(k)-[:EXTRACTED_FROM]->(f:Fragment)-[:PART_OF]->(doc:Document) "
    "WHERE k.kind = 'decision' AND k.validity = 'in_force' "
    "RETURN p.id AS p, k.id AS k, k.date AS day ORDER BY day DESC LIMIT 20",
    # LadybugDB dialect
    "MATCH p = (a:Concept {id: $id})-[* SHORTEST 1..3]-(n) RETURN n.id, length(p)",
    "MATCH (d:Document {id: $id})-[r]-(n) RETURN label(r), n.id",
    "MATCH p = (a:Person {id: $p})-[* 1..4]-(b:KnowledgeUnit {id: $k}) RETURN length(p)",
]
