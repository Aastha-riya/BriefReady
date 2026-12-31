"""Real Groq calls on three scenarios. Run: python check_live.py"""
import os
import sys
from pathlib import Path
from dotenv import load_dotenv
from groq import Groq
sys.path.insert(0, str(Path(__file__).parent / "backend"))
from core.pipeline import MODEL, analyse
load_dotenv()
client = Groq(api_key=os.environ["GROQ_API_KEY"], timeout=60, max_retries=5)
CASES = {
    "vague": ("Build a modern website quickly.", lambda a: len(a.ambiguities) >= 2 and sum(r.status == "MISSING" for r in a.requirements) >= 3),
    "detailed": ("Build a website with Home, About and Contact pages. The contact form must email us. "
                 "We supply all text. Deliver by 15 March.", lambda a: any(r.status == "CONFIRMED" for r in a.requirements)),
    "contradictory": ("The site must launch on 1 March. We will only send the content on 10 March, "
                      "and it must be complete at launch.", lambda a: len(a.contradictions) >= 1),
}
for name, (text, ok) in CASES.items():
    try:
        a = analyse(text, client, os.getenv("GROQ_MODEL", MODEL))
        print(f"{'PASS' if ok(a) else 'FAIL'} {name}: {len(a.requirements)} requirements, "
              f"{len(a.ambiguities)} ambiguities, {len(a.contradictions)} contradictions")
    except Exception as e:
        print(f"ERROR {name}: {type(e).__name__}: {str(e)[:200]}")
