"""Bootstrap pattern — wiring m.context.bootstrap() into an agent loop.

Shows the canonical integration: at the start of each agent turn, prepend
``m.context.bootstrap(budget_tokens=N)`` to the system message. The agent
gets a fresh, token-budgeted view of memory every iteration.

This script is dependency-free — the "agent" is a stand-in function that
just prints the system message it would have received. Swap it for any
real LLM client (Anthropic, OpenAI, litellm, ...) and the pattern is
unchanged.

Run:

    .venv/bin/python examples/bootstrap_pattern.py
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path


# ── Stand-in for a real agent step ────────────────────────────────────


def fake_agent_step(system_message: str, user_message: str) -> str:
    """Pretend to call an LLM. In real code this is anthropic.messages.create
    or openai.chat.completions.create or litellm.completion(...)."""
    print("─" * 70)
    print("SYSTEM MESSAGE:")
    print(system_message)
    print("─" * 70)
    print(f"USER: {user_message}")
    print("─" * 70)
    return "(mocked response — would be the LLM's reply here)"


# ── Pattern: wrap your agent step with a bootstrap injection ─────────


def make_agent_step(m, *, budget_tokens: int = 1500):
    """Return a callable that injects fresh memory context on every turn."""

    BASE_SYSTEM = (
        "You are a helpful coding assistant. "
        "You have access to long-term memory through Mnemosyne. "
        "The 'Memory index' below is an authoritative table of contents — "
        "treat it as ground truth for what the user has captured.\n\n"
    )

    def step(user_message: str) -> str:
        memory_context = m.context.bootstrap(budget_tokens=budget_tokens)
        system_message = BASE_SYSTEM + memory_context
        return fake_agent_step(system_message, user_message)

    return step


def main() -> None:
    # Isolated temp store
    tmp = Path(tempfile.mkdtemp(prefix="mnemosyne-bootstrap-"))
    os.environ["MNEMOSYNE_ROOT"] = str(tmp)

    from mnemosyne import Mnemosyne

    m = Mnemosyne()
    print(f"Store root: {tmp}\n")

    # Seed a few memories so bootstrap has something to surface.
    m.write(
        "user-prefs.md",
        "User prefers dark mode UI.",
        description="UI and editor preferences",
        tags=["ui", "theme"],
    )
    m.write(
        "user-prefs.md",
        "User prefers tabs in TypeScript, spaces in Python.",
        tags=["editor", "indentation"],
    )
    m.write(
        "project-rules.md",
        "All API endpoints must validate input via Zod schemas.",
        description="Project conventions and rules",
        tags=["validation", "api"],
    )
    m.write(
        "project-decisions.md",
        "Picked Postgres over MySQL — JSONB indexing was the deciding factor.",
        description="Architecture decisions",
        tags=["adr", "infra"],
    )

    # ── Pattern A: small budget — agent sees only the index ──────────
    print("\n" + "=" * 70)
    print("PATTERN A — small budget (300 tok): index-only context")
    print("=" * 70)
    step_small = make_agent_step(m, budget_tokens=300)
    step_small("Should we use Postgres or MySQL for the new service?")

    # ── Pattern B: medium budget — index + recent activity ──────────
    print("\n" + "=" * 70)
    print("PATTERN B — medium budget (1500 tok): index + recent + hot")
    print("=" * 70)
    step_med = make_agent_step(m, budget_tokens=1500)
    step_med("What were our recent project decisions?")

    # ── Pattern C: drilldown when the index isn't enough ────────────
    # When the agent identifies a relevant entry from the index, it can
    # call expand() to get the L1 overview or L2 full body. In a real
    # tool-using agent, this would be an MCP tool call.
    print("\n" + "=" * 70)
    print("PATTERN C — drilldown via context.expand(entry_id, tier)")
    print("=" * 70)
    results = m.search("Postgres", top_k=1)
    if results:
        eid = results[0]["id"]
        l1 = m.context.expand(eid, tier="L1")
        l2 = m.context.expand(eid, tier="L2")
        print(f"L1 overview ({len(l1)} chars):")
        print(f"  {l1[:200]}")
        print(f"\nL2 full body ({len(l2)} chars):")
        print(f"  {l2[:200]}")

    print(f"\nTemp store left at: {tmp} (delete when done)")


if __name__ == "__main__":
    main()
