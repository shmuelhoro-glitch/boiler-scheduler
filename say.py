"""Manual test: python say.py "is boiler on"  (needs the 3 GOOGLE_* env vars)."""
import sys
from boiler import Assistant

Assistant().say(" ".join(sys.argv[1:]) or "is boiler on")
