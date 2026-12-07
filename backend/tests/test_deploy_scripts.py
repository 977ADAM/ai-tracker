import shlex
from pathlib import Path


def test_rehearsal_script_has_no_diff_markers_in_commands() -> None:
    script = Path(__file__).parents[2] / "deploy" / "rehearse.sh"

    tokens = shlex.split(script.read_text(), comments=True, posix=True)

    assert "+" not in tokens
