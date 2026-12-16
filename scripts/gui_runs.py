"""Kept for old notes: the same as `elevsim report --scenarios [ID ...]`."""

import sys

from elevsim.cli import main

sys.exit(main(["report", "--scenarios", *sys.argv[1:]]))
