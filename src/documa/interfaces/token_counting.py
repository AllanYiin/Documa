"""Compatibility import for the shared token counter and its process-wide state."""

import sys

from documa.core import token_counting

sys.modules[__name__] = token_counting
