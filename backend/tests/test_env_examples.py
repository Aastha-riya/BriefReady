"""The example files list every setting the code reads, and hold no real secrets."""
import re
from pathlib import Path

ROOT = Path(__file__).parents[2]


def names(path):
    return set(re.findall(r"^([A-Z_]+)=", (ROOT / path).read_text(), re.M))


def test_backend_examples_cover_every_setting():
    code = "".join(p.read_text() for p in (ROOT / "backend/api").rglob("*.py"))
    used = set(re.findall(r'config\.get\("([A-Z_]+)"', code)) | {"ALLOWED_ORIGINS"}
    assert names("backend/.env.example") == names("backend/.env.production.example") == used


def test_frontend_examples_cover_every_setting():
    code = "".join(p.read_text() for p in (ROOT / "frontend/src").rglob("*.ts*"))
    used = set(re.findall(r"import\.meta\.env\.(VITE_[A-Z_]+)", code))
    assert names("frontend/.env.example") == names("frontend/.env.production.example") == used


def test_examples_hold_no_secrets():
    for path in [".env.example", "supabase/env.example", "backend/.env.example", "backend/.env.production.example",
                 "frontend/.env.example", "frontend/.env.production.example"]:
        text = (ROOT / path).read_text()
        assert not re.search(r"gsk_\w{10}|sb_secret_|GOCSPX-|eyJ[\w-]{20}", text), path
        assert not re.search(r"^\w*(KEY|SECRET)=.+$", text, re.M), path
