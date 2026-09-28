"""Check how many nodes are in Neo4j. Returns -1 on any error.

Used by start.sh seed_if_needed() to decide whether to re-seed.
Extracted from start.sh because MSYS bash cannot pipe a heredoc through
command substitution (`count=$(python - <<EOF ... EOF)`) — the EOF marker
is not seen as a heredoc terminator but as part of the captured output,
triggering "unterminated here-document" warnings.
"""

import os
import sys

try:
    from neo4j import GraphDatabase

    d = GraphDatabase.driver(
        os.environ.get("NEO4J_URI", "bolt://localhost:27687"),
        auth=(
            os.environ.get("NEO4J_USER", "neo4j"),
            os.environ.get("NEO4J_PASSWORD", "password"),
        ),
    )
    with d.session() as s:
        rec = s.run("MATCH (n) RETURN count(n) AS c").single()
        print(rec["c"])
    d.close()
except Exception:
    print("-1")