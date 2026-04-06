"""WRITE_FAST_PLAY_YOUNG=1: the screenplay in one pass, for a strong text model or a quick try."""
import os

FAST_PLAY_ENV = 'WRITE_FAST_PLAY_YOUNG'


def fast_play() -> bool:
    """No script critic, editor or corrective re-asks: every check still runs and logs what it finds. Only an answer
    that would lose its scene is asked again (`enforce._enforce_lint(vital=)`)."""
    return os.getenv(FAST_PLAY_ENV, '').strip() == '1'
