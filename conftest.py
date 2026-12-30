import sys
import os

# Ensure the project root is on sys.path so `core` can be imported from tests/
sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "backend"))
