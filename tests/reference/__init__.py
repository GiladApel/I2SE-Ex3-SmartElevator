"""Test-only Python reference oracle (ADR-0003): a literal transcription of docs/ALGORITHM.md.

The production algorithm lives once, in C++ (core/). This package generates the golden vectors
and is compared with the C++ core in differential tests. Never import it from src/.
"""
