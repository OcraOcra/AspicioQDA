"""Frozen Windows GUI entry point matching ``python -m aspicioqda.ui`` (Stage A14.2)."""

import sys

from aspicioqda.ui.app import main

if __name__ == "__main__":
    sys.exit(main(sys.argv))
