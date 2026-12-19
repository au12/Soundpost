"""Issues: the plain-words findings Soundpost reports.

Every issue has a stable `code` (documented in docs/checks.md), a severity,
a one-line title, a detail sentence with the real numbers, and a `fix` that
says what to change in the model.

Severity:
  error    the pockets can't be made; nothing is exported
  warning  exported, but look at this first
  info     something Soundpost did or noticed; no action needed
  good     a check that passed and is worth saying so
"""
from __future__ import annotations

SEVERITIES = ("error", "warning", "info", "good")


def issue(
    code: str,
    severity: str,
    title: str,
    detail: str = "",
    fix: str = "",
    *,
    where: list[float] | None = None,
    actions: list[dict] | None = None,
    data: dict | None = None,
) -> dict:
    assert severity in SEVERITIES, severity
    out: dict = {"code": code, "severity": severity, "title": title, "detail": detail, "fix": fix}
    if where is not None:
        out["where"] = [round(float(c), 3) for c in where]
    if actions:
        out["actions"] = actions
    if data:
        out["data"] = data
    return out


def worst(issues: list[dict]) -> str:
    """'fail' if any error, 'warn' if any warning, else 'ok'."""
    sev = {i["severity"] for i in issues}
    if "error" in sev:
        return "fail"
    if "warning" in sev:
        return "warn"
    return "ok"


def mm(v: float, digits: int = 2) -> str:
    """Format a length: 1.2 -> '1.20 mm'."""
    return f"{v:.{digits}f} mm"


def plural(n: int, word: str, many: str | None = None) -> str:
    return f"{n:,} {word if n == 1 else (many or word + 's')}"
