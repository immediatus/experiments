"""Put model/ on sys.path so tests import tally the way reproduce.py does."""
import os
import sys

MODEL = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'model')
if MODEL not in sys.path:
    sys.path.insert(0, MODEL)
