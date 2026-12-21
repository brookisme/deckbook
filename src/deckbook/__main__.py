"""
Main

``python -m deckbook``: the same as the ``deckbook`` command.

License: BSD 3-Clause
"""
#
# IMPORTS
#
import sys

from deckbook.cli import main


if __name__ == '__main__':
    sys.exit(main())
