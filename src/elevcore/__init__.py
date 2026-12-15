"""Shared allocation core: runs unchanged in CPython and MicroPython (ADR-0003).

Rules: no imports outside elevcore, no floats, no '/', no f-strings, no dict/set iteration,
no recursion. All times are integer milliseconds.
"""
