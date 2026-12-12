# Phase 1 verification

The project has an isolated PostgreSQL test runner. Its fixture checks job deduplication, generated lexical documents, pgvector writes, consent and source ownership, unsupported proficiency claims, recommendation expiry and candidate deletion. The synthetic benchmark reports insertion time and a query plan with buffer use for a bounded lexical shortlist.

On this macOS arm64 workstation, PostgreSQL 18.3 is installed but the session rejected shared-memory creation during initdb. Docker socket access and TCP database connections were also denied. The SQL integration tests and benchmark have no recorded results. The runner is intended for a normal local terminal with PostgreSQL 16+ and the matching pgvector build installed.

A separate check validated Python syntax, local documentation links and both default scoring weight maps. Before moving into service development, run the SQL suite. Later load testing should use a representative distribution of active and closed jobs, skill frequencies, hybrid filters and concurrent edits. The 10,000-row synthetic query measures one lexical path and cannot establish capacity or ranking quality.
