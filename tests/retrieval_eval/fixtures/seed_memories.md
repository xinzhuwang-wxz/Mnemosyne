=== FILE: user-profile.md ===
---
description: User identity and professional background
tags: ["identity"]
status: active
created: 2026-04-01
updated: 2026-04-01
entry_count: 0
needs_compact: false
---

## [2026-04-01T10:00] {id: 20260401-1000-aaa001} #identity
The user is a backend engineer with 8 years of Python experience.

## [2026-04-01T10:05] {id: 20260401-1005-aaa002} #identity
The user lives in Berlin and works remotely for a distributed team.

## [2026-04-01T10:10] {id: 20260401-1010-aaa003} #identity
The user goes by Alex and prefers they/them pronouns.

=== FILE: user-preferences.md ===
---
description: User preferences and settings
tags: ["prefs"]
status: active
created: 2026-04-01
updated: 2026-04-01
entry_count: 0
needs_compact: false
---

## [2026-04-01T11:00] {id: 20260401-1100-bbb001} #prefs
The user prefers dark mode in all editors and terminals.

## [2026-04-01T11:05] {id: 20260401-1105-bbb002} #prefs
The user wants concise responses under 200 words when asking factual questions.

## [2026-04-01T11:10] {id: 20260401-1110-bbb003} #prefs
The user dislikes excessive boilerplate and prefers minimal code scaffolding.

=== FILE: user-skills.md ===
---
description: User technical skills and expertise
tags: ["skills"]
status: active
created: 2026-04-01
updated: 2026-04-01
entry_count: 0
needs_compact: false
---

## [2026-04-01T12:00] {id: 20260401-1200-ccc001} #skills
The user is proficient in Python, Rust, and SQL with production experience in all three.

## [2026-04-01T12:05] {id: 20260401-1205-ccc002} #skills
The user has strong experience with PostgreSQL including query optimization and index design.

## [2026-04-01T12:10] {id: 20260401-1210-ccc003} #skills
The user is learning Rust and has completed the Rust Book and several small CLI projects.

=== FILE: user-habits.md ===
---
description: User work habits and routines
tags: ["habits"]
status: active
created: 2026-04-01
updated: 2026-04-01
entry_count: 0
needs_compact: false
---

## [2026-04-01T13:00] {id: 20260401-1300-ddd001} #habits
The user does a daily standup review at 9am and reviews open PRs first thing.

## [2026-04-01T13:05] {id: 20260401-1305-ddd002} #habits
The user writes in a daily notes file before starting coding to clarify intent.

## [2026-04-01T13:10] {id: 20260401-1310-ddd003} #habits
The user takes a 30-minute walk after lunch and finds it helps with afternoon focus.

=== FILE: user-goals.md ===
---
description: User goals and aspirations
tags: ["goals"]
status: active
created: 2026-04-01
updated: 2026-04-01
entry_count: 0
needs_compact: false
---

## [2026-04-01T14:00] {id: 20260401-1400-eee001} #goals
The user wants to ship Mnemosyne v0.2 by end of April 2026.

## [2026-04-01T14:05] {id: 20260401-1405-eee002} #goals
The user wants to improve Rust proficiency to the point of shipping a production Rust service in 2026.

## [2026-04-01T14:10] {id: 20260401-1410-eee003} #goals
The user wants to reduce reliance on heavyweight frameworks and build more from first principles.

=== FILE: project-mnemosyne.md ===
---
description: "Project: Mnemosyne memory system"
tags: ["project", "active"]
status: active
created: 2026-04-01
updated: 2026-04-01
entry_count: 0
needs_compact: false
---

## [2026-04-02T09:00] {id: 20260402-0900-fff001} #project
Mnemosyne is a local-first memory store for AI agents with FTS5 and optional vector search.

## [2026-04-02T09:10] {id: 20260402-0910-fff002} #decision
Decided to use SQLite FTS5 rather than a separate vector DB for BM25 search.

## [2026-04-02T09:20] {id: 20260402-0920-fff003} #convention
All memory files use the prefix convention: user-, project-, tool-, topic-, person-, org-, event-.

## [2026-04-02T09:30] {id: 20260402-0930-fff004} #convention
Entry IDs follow the format YYYYMMDD-HHMM-<hex6> to allow chronological sorting.

## [2026-04-02T09:40] {id: 20260402-0940-fff005} #decision
Relations are stored in both SQLite and a .relations.json sidecar for portability.

## [2026-04-02T09:50] {id: 20260402-0950-fff006} #fact
The v0.2 milestone targets 35 tasks across 12 phases including eval harness and CI.

=== FILE: project-dataops.md ===
---
description: "Project: DataOps pipeline tooling"
tags: ["project", "active"]
status: active
created: 2026-04-01
updated: 2026-04-01
entry_count: 0
needs_compact: false
---

## [2026-04-02T10:00] {id: 20260402-1000-ggg001} #project
DataOps is an internal ETL pipeline using Airflow, dbt, and BigQuery for analytics.

## [2026-04-02T10:10] {id: 20260402-1010-ggg002} #decision
Decided to use dbt Cloud for orchestration after evaluating Dagster and Prefect.

## [2026-04-02T10:20] {id: 20260402-1020-ggg003} #convention
All dbt models use the staging-intermediate-mart layered architecture.

## [2026-04-02T10:30] {id: 20260402-1030-ggg004} #fact
The BigQuery project uses columnar storage and partitioning on event_date for cost control.

## [2026-04-02T10:40] {id: 20260402-1040-ggg005} #decision
Adopted medallion architecture: bronze for raw ingestion, silver for cleaned, gold for marts.

## [2026-04-02T10:50] {id: 20260402-1050-ggg006} #convention
All pipeline jobs log to structured JSON and emit metrics to Prometheus.

=== FILE: project-rustcli.md ===
---
description: "Project: Rust CLI toolkit side project"
tags: ["project", "hobby"]
status: active
created: 2026-04-01
updated: 2026-04-01
entry_count: 0
needs_compact: false
---

## [2026-04-02T11:00] {id: 20260402-1100-hhh001} #project
RustCLI is a personal side project building small command-line utilities in Rust to learn the language.

## [2026-04-02T11:10] {id: 20260402-1110-hhh002} #decision
Using the clap crate for CLI argument parsing over alternatives like argh.

## [2026-04-02T11:20] {id: 20260402-1120-hhh003} #convention
Each utility lives in its own binary crate under a cargo workspace.

## [2026-04-02T11:30] {id: 20260402-1130-hhh004} #fact
First utility is a fast line counter (wc-rs) with unicode normalization support.

## [2026-04-02T11:40] {id: 20260402-1140-hhh005} #decision
Using GitHub Actions with the rust-toolchain.toml to pin nightly builds.

## [2026-04-02T11:50] {id: 20260402-1150-hhh006} #fact
The workspace has 4 crates and 92% test coverage measured by cargo-tarpaulin.

=== FILE: tool-vscode.md ===
---
description: VS Code IDE configuration and extensions
tags: ["tool"]
status: active
created: 2026-04-01
updated: 2026-04-01
entry_count: 0
needs_compact: false
---

## [2026-04-03T09:00] {id: 20260403-0900-iii001} #tool
The user's primary IDE is VS Code with the Vim keybindings extension for modal editing.

## [2026-04-03T09:05] {id: 20260403-0905-iii002} #config
VS Code is configured with the Catppuccin Mocha dark theme and JetBrains Mono font at 14pt.

=== FILE: tool-git.md ===
---
description: Git usage patterns and aliases
tags: ["tool"]
status: active
created: 2026-04-01
updated: 2026-04-01
entry_count: 0
needs_compact: false
---

## [2026-04-03T09:10] {id: 20260403-0910-jjj001} #tool
Git aliases include `lg` for a pretty log graph and `st` for a compact status view.

## [2026-04-03T09:15] {id: 20260403-0915-jjj002} #config
Default branch name is main; commit signing via GPG key is enabled for all repositories.

=== FILE: tool-sqlite.md ===
---
description: SQLite usage, FTS5, and performance tips
tags: ["tool"]
status: active
created: 2026-04-01
updated: 2026-04-01
entry_count: 0
needs_compact: false
---

## [2026-04-03T09:20] {id: 20260403-0920-kkk001} #tool
SQLite FTS5 is used for full-text search with BM25 ranking via the bm25() function.

## [2026-04-03T09:25] {id: 20260403-0925-kkk002} #config
SQLite WAL mode is enabled for concurrent read performance in Mnemosyne.

## [2026-04-03T09:30] {id: 20260403-0930-kkk003} #tip
Using PRAGMA optimize after large bulk inserts significantly improves FTS5 query speed.

=== FILE: tool-docker.md ===
---
description: Docker usage and configuration
tags: ["tool"]
status: active
created: 2026-04-01
updated: 2026-04-01
entry_count: 0
needs_compact: false
---

## [2026-04-03T09:35] {id: 20260403-0935-lll001} #tool
Docker Compose v2 is used for local development environments across all projects.

=== FILE: tool-pytest.md ===
---
description: Pytest configuration and testing patterns
tags: ["tool"]
status: active
created: 2026-04-01
updated: 2026-04-01
entry_count: 0
needs_compact: false
---

## [2026-04-03T09:40] {id: 20260403-0940-mmm001} #tool
Pytest with session-scoped fixtures is used for integration tests to reduce setup overhead.

## [2026-04-03T09:45] {id: 20260403-0945-mmm002} #pattern
The project uses tmp_path_factory for isolated store fixtures in tests.

=== FILE: tool-ruff.md ===
---
description: Ruff linter configuration
tags: ["tool"]
status: active
created: 2026-04-01
updated: 2026-04-01
entry_count: 0
needs_compact: false
---

## [2026-04-03T09:50] {id: 20260403-0950-nnn001} #tool
Ruff is configured with E, F, B, and I rule sets with line length 100.

=== FILE: tool-typer.md ===
---
description: Typer CLI framework usage
tags: ["tool"]
status: active
created: 2026-04-01
updated: 2026-04-01
entry_count: 0
needs_compact: false
---

## [2026-04-03T09:55] {id: 20260403-0955-ooo001} #tool
Typer is used for the Mnemosyne CLI with Rich for colored terminal output.

=== FILE: tool-rich.md ===
---
description: Rich library for terminal output
tags: ["tool"]
status: active
created: 2026-04-01
updated: 2026-04-01
entry_count: 0
needs_compact: false
---

## [2026-04-03T10:00] {id: 20260403-1000-ppp001} #tool
Rich is used for tables, panels, and colored output in the mnemosyne CLI commands.

=== FILE: tool-pydantic.md ===
---
description: Pydantic v2 data validation
tags: ["tool"]
status: active
created: 2026-04-01
updated: 2026-04-01
entry_count: 0
needs_compact: false
---

## [2026-04-03T10:05] {id: 20260403-1005-qqq001} #tool
Pydantic v2 is used for data validation and serialization of memory file schemas.

=== FILE: tool-uv.md ===
---
description: uv package manager usage
tags: ["tool"]
status: active
created: 2026-04-01
updated: 2026-04-01
entry_count: 0
needs_compact: false
---

## [2026-04-03T10:10] {id: 20260403-1010-rrr001} #tool
uv is used as the package manager for fast dependency resolution and virtual env management.

=== FILE: tool-github-actions.md ===
---
description: GitHub Actions CI configuration
tags: ["tool"]
status: active
created: 2026-04-01
updated: 2026-04-01
entry_count: 0
needs_compact: false
---

## [2026-04-03T10:15] {id: 20260403-1015-sss001} #tool
GitHub Actions runs tests on Python 3.11, 3.12, and 3.13 matrices on push and PR.

=== FILE: tool-pre-commit.md ===
---
description: Pre-commit hooks configuration
tags: ["tool"]
status: active
created: 2026-04-01
updated: 2026-04-01
entry_count: 0
needs_compact: false
---

## [2026-04-03T10:20] {id: 20260403-1020-ttt001} #tool
Pre-commit hooks run ruff and mypy on staged files before every commit.

=== FILE: tool-frontmatter.md ===
---
description: python-frontmatter library usage
tags: ["tool"]
status: active
created: 2026-04-01
updated: 2026-04-01
entry_count: 0
needs_compact: false
---

## [2026-04-03T10:25] {id: 20260403-1025-uuu001} #tool
python-frontmatter is used to parse YAML front matter in Mnemosyne memory files.

=== FILE: tool-anthropic.md ===
---
description: Anthropic Python SDK usage
tags: ["tool"]
status: active
created: 2026-04-01
updated: 2026-04-01
entry_count: 0
needs_compact: false
---

## [2026-04-03T10:30] {id: 20260403-1030-vvv001} #tool
The Anthropic Python SDK is used for LLM-powered memory extraction in Mnemosyne.

## [2026-04-03T10:35] {id: 20260403-1035-vvv002} #tip
Prompt caching is enabled via the anthropic SDK to reduce extraction costs on long conversations.

=== FILE: tool-openai.md ===
---
description: OpenAI SDK for embeddings backend
tags: ["tool"]
status: active
created: 2026-04-01
updated: 2026-04-01
entry_count: 0
needs_compact: false
---

## [2026-04-03T10:40] {id: 20260403-1040-www001} #tool
The OpenAI SDK is used as an optional embedding backend via the text-embedding-3-small model.

=== FILE: tool-airflow.md ===
---
description: Apache Airflow orchestration
tags: ["tool"]
status: active
created: 2026-04-01
updated: 2026-04-01
entry_count: 0
needs_compact: false
---

## [2026-04-03T10:45] {id: 20260403-1045-xxx001} #tool
Apache Airflow 2.8 is used for DataOps pipeline orchestration with the TaskFlow API.

=== FILE: person-alice.md ===
---
description: Alice Chen — tech lead and mentor
tags: ["person"]
status: active
created: 2026-04-01
updated: 2026-04-01
entry_count: 0
needs_compact: false
---

## [2026-04-04T09:00] {id: 20260404-0900-yyy001} #person
Alice Chen is the tech lead of the platform team and the user's primary technical mentor.

## [2026-04-04T09:05] {id: 20260404-0905-yyy002} #collab
Alice reviewed the Mnemosyne FTS5 design doc and suggested using bm25() weights for field boosting.

## [2026-04-04T09:10] {id: 20260404-0910-yyy003} #org
Alice works at Nexus Labs as a Staff Engineer and previously worked at CERN.

## [2026-04-04T09:15] {id: 20260404-0915-yyy004} #preference
Alice prefers async communication via GitHub comments rather than Slack for technical discussions.

=== FILE: person-bob.md ===
---
description: Bob Martinez — data engineer colleague
tags: ["person"]
status: active
created: 2026-04-01
updated: 2026-04-01
entry_count: 0
needs_compact: false
---

## [2026-04-04T10:00] {id: 20260404-1000-zzz001} #person
Bob Martinez is the lead data engineer on the DataOps project and an expert in dbt and BigQuery.

## [2026-04-04T10:05] {id: 20260404-1005-zzz002} #collab
Bob paired with the user on the dbt medallion architecture design and wrote the bronze layer models.

## [2026-04-04T10:10] {id: 20260404-1010-zzz003} #preference
Bob uses PyCharm as his primary IDE and is skeptical of AI-assisted coding tools.

=== FILE: person-carol.md ===
---
description: Carol Kim — product manager
tags: ["person"]
status: active
created: 2026-04-01
updated: 2026-04-01
entry_count: 0
needs_compact: false
---

## [2026-04-04T11:00] {id: 20260404-1100-a1a001} #person
Carol Kim is the product manager for the DataOps platform and stakeholder for the analytics mart.

## [2026-04-04T11:05] {id: 20260404-1105-a1a002} #collab
Carol provided requirements for the gold layer customer churn mart used in the DataOps project.

## [2026-04-04T11:10] {id: 20260404-1110-a1a003} #preference
Carol wants weekly status emails every Monday morning with metric summaries.

=== FILE: person-dave.md ===
---
description: Dave Thompson — open source contributor
tags: ["person"]
status: active
created: 2026-04-01
updated: 2026-04-01
entry_count: 0
needs_compact: false
---

## [2026-04-04T12:00] {id: 20260404-1200-b2b001} #person
Dave Thompson contributed a vector embedding backend PR to Mnemosyne on GitHub.

## [2026-04-04T12:05] {id: 20260404-1205-b2b002} #collab
Dave's PR introduced the pluggable EmbeddingBackend protocol and the Sentence Transformers adapter.

## [2026-04-04T12:10] {id: 20260404-1210-b2b003} #background
Dave works on ML infrastructure at a startup in Amsterdam and is active in the Python OSS community.

=== FILE: person-eve.md ===
---
description: Eve Nakamura — Rust community contact
tags: ["person"]
status: active
created: 2026-04-01
updated: 2026-04-01
entry_count: 0
needs_compact: false
---

## [2026-04-05T09:00] {id: 20260405-0900-c3c001} #person
Eve Nakamura is a Rust contributor the user met at RustConf 2025 and stays in contact with online.

## [2026-04-05T09:05] {id: 20260405-0905-c3c002} #collab
Eve reviewed the user's wc-rs crate and suggested using memmap2 for large file performance.

## [2026-04-05T09:10] {id: 20260405-0910-c3c003} #background
Eve maintains several popular Rust crates including a fast CSV parser with 3k GitHub stars.

=== FILE: topic-rust.md ===
---
description: Rust programming language notes
tags: ["topic"]
status: active
created: 2026-04-01
updated: 2026-04-01
entry_count: 0
needs_compact: false
---

## [2026-04-06T09:00] {id: 20260406-0900-d4d001} #topic
Rust's ownership system eliminates entire classes of memory safety bugs without a garbage collector.

## [2026-04-06T09:05] {id: 20260406-0905-d4d002} #tip
The borrow checker can be worked around for short-lived data by using arena allocators like bumpalo.

## [2026-04-06T09:10] {id: 20260406-0910-d4d003} #topic
Async Rust uses tokio as the de-facto runtime with async/await syntax since Rust 1.39.

=== FILE: topic-python.md ===
---
description: Python language and ecosystem notes
tags: ["topic"]
status: active
created: 2026-04-01
updated: 2026-04-01
entry_count: 0
needs_compact: false
---

## [2026-04-06T10:00] {id: 20260406-1000-e5e001} #topic
Python 3.13 introduced free-threaded mode (no GIL) as an experimental opt-in feature.

## [2026-04-06T10:05] {id: 20260406-1005-e5e002} #tip
Using __slots__ in dataclasses reduces memory overhead by 40-60% for large collections of objects.

## [2026-04-06T10:10] {id: 20260406-1010-e5e003} #topic
PEP 695 introduced the new type alias syntax `type Point = tuple[int, int]` in Python 3.12.

=== FILE: topic-sqlite.md ===
---
description: SQLite internals and FTS5 notes
tags: ["topic"]
status: active
created: 2026-04-01
updated: 2026-04-01
entry_count: 0
needs_compact: false
---

## [2026-04-06T11:00] {id: 20260406-1100-f6f001} #topic
SQLite FTS5 uses the BM25 ranking algorithm by default with configurable field weights.

## [2026-04-06T11:05] {id: 20260406-1105-f6f002} #tip
FTS5 content tables allow storing text in the main table and indexing it virtually without duplication.

## [2026-04-06T11:10] {id: 20260406-1110-f6f003} #topic
SQLite's WAL mode allows concurrent readers with a single writer without blocking on read queries.

=== FILE: topic-fts5.md ===
---
description: FTS5 full-text search details
tags: ["topic"]
status: active
created: 2026-04-01
updated: 2026-04-01
entry_count: 0
needs_compact: false
---

## [2026-04-07T09:00] {id: 20260407-0900-g7g001} #topic
FTS5 tokenizer supports unicode61 (default), ascii, and porter stemming for English text.

## [2026-04-07T09:05] {id: 20260407-0905-g7g002} #tip
The FTS5 highlight() auxiliary function returns snippets with matched terms highlighted.

## [2026-04-07T09:10] {id: 20260407-0910-g7g003} #topic
FTS5 phrase queries use double-quotes and proximity queries use NEAR with a distance parameter.

=== FILE: topic-embeddings.md ===
---
description: Vector embeddings and similarity search
tags: ["topic"]
status: active
created: 2026-04-01
updated: 2026-04-01
entry_count: 0
needs_compact: false
---

## [2026-04-07T10:00] {id: 20260407-1000-h8h001} #topic
Dense vector embeddings encode semantic meaning so similar texts cluster in high-dimensional space.

## [2026-04-07T10:05] {id: 20260407-1005-h8h002} #tip
Cosine similarity is preferred over dot product for normalized embeddings in retrieval tasks.

## [2026-04-07T10:10] {id: 20260407-1010-h8h003} #topic
Hybrid search combines BM25 keyword recall with vector semantic recall using reciprocal rank fusion.

=== FILE: topic-llm.md ===
---
description: Large language model notes
tags: ["topic"]
status: active
created: 2026-04-01
updated: 2026-04-01
entry_count: 0
needs_compact: false
---

## [2026-04-07T11:00] {id: 20260407-1100-i9i001} #topic
Claude claude-sonnet-4-6 offers high throughput with strong instruction-following for structured outputs.

## [2026-04-07T11:05] {id: 20260407-1105-i9i002} #tip
Prompt caching in Claude API reduces latency and cost for repeated system prompt prefixes.

## [2026-04-07T11:10] {id: 20260407-1110-i9i003} #topic
RAG (retrieval-augmented generation) grounds LLM responses in verified factual sources.

=== FILE: topic-dbt.md ===
---
description: dbt data transformation notes
tags: ["topic"]
status: active
created: 2026-04-01
updated: 2026-04-01
entry_count: 0
needs_compact: false
---

## [2026-04-08T09:00] {id: 20260408-0900-j0j001} #topic
dbt transforms raw warehouse data using SQL models organized into staging, intermediate, and mart layers.

## [2026-04-08T09:05] {id: 20260408-0905-j0j002} #tip
dbt tests include not_null, unique, accepted_values, and relationships for column-level data quality.

## [2026-04-08T09:10] {id: 20260408-0910-j0j003} #topic
dbt's Jinja templating enables dynamic SQL with macros, loops, and conditional logic.

=== FILE: topic-bm25.md ===
---
description: BM25 ranking algorithm notes
tags: ["topic"]
status: active
created: 2026-04-01
updated: 2026-04-01
entry_count: 0
needs_compact: false
---

## [2026-04-08T10:00] {id: 20260408-1000-k1k001} #topic
BM25 is a bag-of-words ranking function that extends TF-IDF with term saturation and length normalization.

## [2026-04-08T10:05] {id: 20260408-1005-k1k002} #tip
BM25 parameter k1 controls term frequency saturation (default 1.2) and b controls length norm (default 0.75).

=== FILE: topic-rag.md ===
---
description: Retrieval-augmented generation notes
tags: ["topic"]
status: active
created: 2026-04-01
updated: 2026-04-01
entry_count: 0
needs_compact: false
---

## [2026-04-08T11:00] {id: 20260408-1100-l2l001} #topic
RAG systems use a retriever to fetch relevant context and a generator to synthesize answers.

## [2026-04-08T11:05] {id: 20260408-1105-l2l002} #tip
Chunking strategy significantly affects RAG quality; sentence-window chunking outperforms fixed-size chunks.

## [2026-04-08T11:10] {id: 20260408-1110-l2l003} #topic
Re-ranking with a cross-encoder after initial retrieval improves RAG precision at the cost of latency.

=== FILE: org-nexuslabs.md ===
---
description: Nexus Labs employer information
tags: ["org"]
status: active
created: 2026-04-01
updated: 2026-04-01
entry_count: 0
needs_compact: false
---

## [2026-04-09T09:00] {id: 20260409-0900-m3m001} #org
Nexus Labs is a Berlin-based data infrastructure startup with 80 employees focused on developer tooling.

## [2026-04-09T09:05] {id: 20260409-0905-m3m002} #org
Nexus Labs raised a Series A of EUR 12M in 2025 to expand its platform engineering team.

## [2026-04-09T09:10] {id: 20260409-0910-m3m003} #org
Nexus Labs uses an async-first culture with documented RFCs for architectural decisions.

=== FILE: org-openai.md ===
---
description: OpenAI as vendor
tags: ["org"]
status: active
created: 2026-04-01
updated: 2026-04-01
entry_count: 0
needs_compact: false
---

## [2026-04-09T10:00] {id: 20260409-1000-n4n001} #org
OpenAI provides the text-embedding-3-small model used as an optional vector backend in Mnemosyne.

## [2026-04-09T10:05] {id: 20260409-1005-n4n002} #org
OpenAI's API rate limits are 10,000 RPM for text-embedding-3-small on the Tier 3 plan.

## [2026-04-09T10:10] {id: 20260409-1010-n4n003} #org
OpenAI raised concerns about privacy when processing memory content; self-hosted models preferred.

=== FILE: org-anthropic.md ===
---
description: Anthropic as AI provider
tags: ["org"]
status: active
created: 2026-04-01
updated: 2026-04-01
entry_count: 0
needs_compact: false
---

## [2026-04-09T11:00] {id: 20260409-1100-o5o001} #org
Anthropic provides Claude claude-sonnet-4-6 for the Mnemosyne LLM extraction pipeline.

## [2026-04-09T11:05] {id: 20260409-1105-o5o002} #org
Anthropic's prompt caching API reduces extraction costs by caching the system prompt across calls.

## [2026-04-09T11:10] {id: 20260409-1110-o5o003} #org
Anthropic has a usage policy requiring opt-in disclosure for applications that store user data.

=== FILE: org-github.md ===
---
description: GitHub as hosting and CI platform
tags: ["org"]
status: active
created: 2026-04-01
updated: 2026-04-01
entry_count: 0
needs_compact: false
---

## [2026-04-09T12:00] {id: 20260409-1200-p6p001} #org
GitHub hosts all source repositories and runs CI via GitHub Actions for the Mnemosyne project.

## [2026-04-09T12:05] {id: 20260409-1205-p6p002} #org
GitHub Dependabot is enabled for automated security updates on all Python and Rust dependencies.

## [2026-04-09T12:10] {id: 20260409-1210-p6p003} #org
GitHub Packages is used to publish the mnemosyne wheel as part of the release workflow.

=== FILE: org-dataorg.md ===
---
description: DataOrg consulting client
tags: ["org"]
status: active
created: 2026-04-01
updated: 2026-04-01
entry_count: 0
needs_compact: false
---

## [2026-04-10T09:00] {id: 20260410-0900-q7q001} #org
DataOrg is a consulting client that uses the DataOps pipeline for their customer analytics platform.

## [2026-04-10T09:05] {id: 20260410-0905-q7q002} #org
DataOrg requires GDPR-compliant data handling with anonymization in the silver layer of the dbt pipeline.

## [2026-04-10T09:10] {id: 20260410-0910-q7q003} #org
DataOrg has a quarterly data review with the user's team to validate mart accuracy and freshness.

=== FILE: event-daily-rollups.md ===
---
description: Daily activity rollups
tags: ["event", "rollup"]
status: active
created: 2026-04-13
updated: 2026-04-13
entry_count: 0
needs_compact: false
---

## [2026-04-13T18:00] {id: 20260413-1800-r8r001} #rollup
Completed initial Mnemosyne v0.2 error hierarchy and git-store foundation tasks (Tasks 1-5).

## [2026-04-14T18:00] {id: 20260414-1800-r8r002} #rollup
Finished storage invariants phase: fsck, atomic writes, and file locking (Tasks 6-9).

## [2026-04-15T18:00] {id: 20260415-1800-r8r003} #rollup
Implemented auto-sync index watching markdown directory for changes (Task 10).

## [2026-04-16T18:00] {id: 20260416-1800-r8r004} #rollup
Rewrote tiers module with L0/L1/L2 levels and warm_all CLI command (Tasks 11-13).

## [2026-04-17T18:00] {id: 20260417-1800-r8r005} #rollup
Shipped context module with bootstrap() and expand() methods for agent usage (Tasks 14-16).

## [2026-04-18T18:00] {id: 20260418-1800-r8r006} #rollup
Added provenance tracking with why() and as_of() for debugging memory lineage (Tasks 17-20).

## [2026-04-19T18:00] {id: 20260419-1800-r8r007} #rollup
Completed relations expand feature for graph traversal of memory connections (Tasks 21-22).

## [2026-04-20T18:00] {id: 20260420-1800-r8r008} #rollup
Implemented facade namespaces (context, history, relations, git) on Mnemosyne class (Tasks 23-24).

## [2026-04-21T18:00] {id: 20260421-1800-r8r009} #rollup
Added pluggable embedding backend with OpenAI and Sentence Transformers adapters (Tasks 25-26).

## [2026-04-22T18:00] {id: 20260422-1800-r8r010} #rollup
Started eval harness phase; began designing seed corpus and query fixtures (Task 27).

## [2026-04-23T18:00] {id: 20260423-1800-r8r011} #rollup
Reviewed existing FTS5 search quality on ad-hoc queries; baseline recall around 70%.

## [2026-04-24T18:00] {id: 20260424-1800-r8r012} #rollup
Wrote 30 seed memory entries across user and project categories for eval corpus.

## [2026-04-25T18:00] {id: 20260425-1800-r8r013} #rollup
Completed DataOps bronze layer dbt models and reviewed Bob's PR for the ingestion pipeline.

## [2026-04-26T18:00] {id: 20260426-1800-r8r014} #rollup
Attended Nexus Labs all-hands; Series B fundraising timeline announced for Q3 2026.

## [2026-04-27T18:00] {id: 20260427-1800-r8r015} #rollup
Finalized eval seed corpus with 60 entries and 20 queries; running bench.py baseline.

