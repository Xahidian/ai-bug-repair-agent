"""AI Bug-Repair Agent v0.1 — procedural, test-grounded, open models only.

Pipeline: reproduce -> localise -> propose -> apply -> validate
-> feedback (max 3 rounds) -> report. No free-form agent, no raw
shell for the model. See README.md and the research design in
workspace/research_notes/intelligent-bug-repair-agent-research-20261209-2217/report.md
"""

__version__ = "0.1.1"
__all__ = ["__version__"]
