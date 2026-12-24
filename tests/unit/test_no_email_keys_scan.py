"""Repository scan: the quota, auth and worker code never keys anything by e-mail (Requirements 2.6, 4.12).

Every ``.py`` file under ``server/quotas/``, ``server/auth/`` and ``server/workers/`` is parsed. The scan fails on:

* a SQL string where ``email`` follows ``WHERE``, ``AND``, ``OR``, ``ON``, ``JOIN``, ``GROUP BY``, ``INDEX``, ``UNIQUE``
  or ``PRIMARY KEY`` (a filter, a join, a grouping or an index on the e-mail);
* a subscript or ``.get(...)`` whose key is an e-mail value, a dict literal keyed by one, and a comparison or ``in``
  test with an e-mail value on either side.

Writing an e-mail as a label (an ``INSERT`` column, a response field, ``update["user_email"] = ...``) is allowed. The
only exemption is the admin allowlist of the Panel sign-in (``server/auth/sso.py``): Panel administrators are not
quota subjects and sign in by e-mail on the admin listener (requirements, Introduction).
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCANNED = ("server/quotas", "server/auth", "server/workers")

# (file, function) pairs that may compare an e-mail: the Panel admin allowlist, not a quota subject.
EXEMPT = {("server/auth/sso.py", "authorize")}

_SQL_KEY = re.compile(
    r"\b(WHERE|AND|OR|ON|JOIN|GROUP\s+BY|INDEX|UNIQUE|PRIMARY\s+KEY)\b[^;]*?\b\w*email\w*\b", re.IGNORECASE
)
_SQL_HINT = re.compile(r"\b(SELECT|UPDATE|DELETE|INSERT|CREATE|ALTER)\b", re.IGNORECASE)
_EMAIL_NAME = re.compile(r"(^|_)e?mails?($|_)|email", re.IGNORECASE)


def _is_email(node: ast.AST) -> bool:
    """A name or attribute that holds an e-mail value (``email``, ``user_email``, ``x.owner_email``).

    An upper-case constant (``EMAIL_HEADER``) names a header or a setting, not an e-mail value.
    """
    if isinstance(node, ast.Name):
        return not node.id.isupper() and bool(_EMAIL_NAME.search(node.id))
    if isinstance(node, ast.Attribute):
        return bool(_EMAIL_NAME.search(node.attr))
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in ("lower", "strip"):
        return _is_email(node.func.value)
    return False


def _is_trivial(node: ast.AST) -> bool:
    """``None`` or ``""``: testing whether a label is present decides no identity."""
    return isinstance(node, ast.Constant) and node.value in (None, "")


def _findings(path: Path, root: Path = ROOT) -> list[str]:
    rel = path.relative_to(root).as_posix()
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=rel)
    out: list[str] = []
    functions: dict[int, str] = {}
    for fn in ast.walk(tree):
        if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for inner in ast.walk(fn):
                if hasattr(inner, "lineno"):
                    functions.setdefault(inner.lineno, fn.name)

    def report(node: ast.AST, what: str) -> None:
        if (rel, functions.get(node.lineno, "")) not in EXEMPT:
            out.append(f"{rel}:{node.lineno}: {what}")

    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and _SQL_HINT.search(node.value):
            if _SQL_KEY.search(node.value):
                report(node, "SQL filters, joins, groups or indexes by e-mail")
        elif isinstance(node, ast.Subscript) and isinstance(node.ctx, ast.Load) and _is_email(node.slice):
            report(node, "subscript keyed by an e-mail")
        elif (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr in ("get", "pop", "setdefault")
            and node.args
            and _is_email(node.args[0])
        ):
            report(node, "lookup keyed by an e-mail")
        elif isinstance(node, ast.Dict) and any(k is not None and _is_email(k) for k in node.keys):
            report(node, "dict keyed by an e-mail")
        elif isinstance(node, ast.Compare):
            sides = [node.left, *node.comparators]
            if any(_is_email(s) for s in sides) and not any(_is_trivial(s) for s in sides):
                report(node, "comparison with an e-mail")
    return out


def _files() -> list[Path]:
    return sorted(p for d in SCANNED for p in (ROOT / d).rglob("*.py") if "__pycache__" not in p.parts)


def test_the_scanned_directories_have_python_files():
    assert len(_files()) >= 10


def test_no_quota_auth_or_worker_code_keys_by_email():
    findings = [f for path in _files() for f in _findings(path)]
    assert findings == [], "\n".join(findings)


def test_the_scan_catches_each_kind_of_email_key(tmp_path):
    sample = tmp_path / "server" / "quotas" / "bad.py"
    sample.parent.mkdir(parents=True)
    sample.write_text(
        "def f(rows, email, user):\n"
        "    q = 'SELECT * FROM t ' 'WHERE lower(email) = :e'\n"
        "    j = 'SELECT 1 FROM a JOIN b ON b.owner_email = a.email'\n"
        "    x = rows[email]\n"
        "    y = rows.get(user.email)\n"
        "    z = {email: 1}\n"
        "    return user.owner_email == email\n",
        encoding="utf-8",
    )
    ok = tmp_path / "server" / "quotas" / "ok.py"
    ok.write_text(
        "def g(conn, record, update):\n"
        "    conn.execute('INSERT INTO t (user_id, email) VALUES (:u, :e)', {'e': record.email})\n"
        "    update['user_email'] = record.email\n"
        "    return record.email is None or record.email == ''\n",
        encoding="utf-8",
    )
    assert len(_findings(sample, tmp_path)) == 6
    assert _findings(ok, tmp_path) == []
