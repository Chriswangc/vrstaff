# VRstaff

**An enterprise operations agent platform for industrial equipment and customer operations.**

[中文](README.md) · [Source and issues](https://gitee.com/chris-wanganta/vrstaff) · [Architecture](docs/architecture.md) · [Security](SECURITY.md)

![VRstaff overview](site/assets/screens/overview.png)

VRstaff connects two operating domains in one workspace. Equipment operations covers assets, alarms, mechanisms and maintenance work orders. Customer operations covers customers, leads, opportunities, contracts, payments and delivery. Both share identity, permissions, tasks, approvals and audit.

The platform keeps model interpretation separate from deterministic controls:

- answers leave through the safety boundary with citations and output checks;
- side effects enter through ActionBus, with risk levels, idempotency, approval and domain guards;
- task status comes from a state machine;
- safety interlocks are read independently from ontology rules and approval;
- post-execution checks compare expected effects with observed state.

## Run locally

Requirements: Python 3.11+, Node.js 20+, Docker, and PostgreSQL 17 with pgvector. Neo4j is optional for graph queries.

~~~bash
git clone https://gitee.com/chris-wanganta/vrstaff.git
cd vrstaff
cp backend/.env.example backend/.env
# Set JWT_SECRET_KEY. LLM_API_KEY enables live model calls.
bash start.sh
~~~

Open <http://localhost:3100>. API documentation is available at <http://localhost:18000/docs>.

The repository includes an idempotent synthetic demo dataset for both operating domains:

~~~bash
cd backend
python scripts/seed_demo.py
~~~

## Verification status

The project uses three statements: **exercised**, **additional setup required**, and **not yet verified**.

| Capability | Status |
|---|---|
| Deterministic action guards, approval denials, interlocks and post-checks | Exercised by local suites |
| Offline golden sets and mechanism evaluation | Exercised by local suites |
| Independent review suite (offline wiring) | Exercised by local suites |
| Live model evaluation | Requires LLM_API_KEY |
| Live independent review | Requires REVIEW_LLM_PROVIDER and REVIEW_LLM_API_KEY |
| Vector retrieval and reranking | Requires local BGE model files |
| Quality on live model providers | Not yet verified in this repository |

Exact commands and current evidence are linked from the [Chinese README](README.md), [documentation index](docs/README.md), and [implementation ledger](docs/baseline/slice1-implementation-status.md).

## Architecture

~~~text
Frontend workspace
  └─ FastAPI modules
       └─ L4 app/agent      3-node kernel, orchestration, ActionBus, tasks, validation
       └─ L3 app/knowledge  retrieval, knowledge graph, mechanism evaluation
       └─ L2 app/ontology   contracts, rules, alignment, snapshots
       └─ L1 app/data       equipment, alarms, work orders, state, interlocks
~~~

Dependencies point downward and are checked by tests. Domain vocabulary, rules, mechanisms and tools live in declarative packs, currently [equipment_ops](packs/equipment_ops/).

## Contribute

Read [CONTRIBUTING.md](CONTRIBUTING.md), report vulnerabilities through [SECURITY.md](SECURITY.md), and follow [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md). The project is released under the [MIT License](LICENSE).
