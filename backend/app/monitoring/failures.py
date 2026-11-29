"""Name where and how something failed, never what it held.

Exception messages can carry receipt text, SQL values or provider payloads, so
logs get only types, code locations and numeric HTTP statuses.
"""

import traceback
from pathlib import Path

_PACKAGE_ROOT = Path(__file__).resolve().parents[1]


def _frame_text(frame: traceback.FrameSummary) -> str:
    path = Path(frame.filename)
    if path.is_relative_to(_PACKAGE_ROOT):
        name = f"app/{path.relative_to(_PACKAGE_ROOT)}"
    else:
        name = path.name
    return f"{name}:{frame.lineno}:{frame.name}"


def failure_site(error: BaseException) -> str:
    """The last app frame, then the innermost frame when it lies elsewhere."""
    frames = traceback.extract_tb(error.__traceback__)
    if not frames:
        return "unknown"
    ours = [f for f in frames if Path(f.filename).is_relative_to(_PACKAGE_ROOT)]
    sites = [_frame_text(ours[-1])] if ours else []
    if not ours or ours[-1] is not frames[-1]:
        sites.append(_frame_text(frames[-1]))
    return " > ".join(sites)


def failure_cause(error: BaseException) -> str | None:
    """The root exception that `raise ... from None` wrappers hide from tracebacks."""
    root, depth = error, 0
    while depth < 10 and (nested := root.__cause__ or root.__context__) is not None:
        root, depth = nested, depth + 1
    if root is error:
        return None
    status = getattr(root, "code", None)
    kind = type(root).__qualname__
    if isinstance(status, int) and not isinstance(status, bool):
        kind = f"{kind}:{status}"
    return f"{kind} at {failure_site(root)}"
