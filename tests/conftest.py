"""RTL=1: every chip simulated by a test is replayed on the Verilog, comparing
the complete state in every clock (tests/replay.py)."""
import os
import pathlib
import pytest
import util


@pytest.fixture(autouse=True)
def replay_on_rtl(request):
    util.RECORDED.clear()
    yield
    if os.environ.get('RTL'):
        import replay
        for i, c in enumerate(util.RECORDED):
            replay.check(c, pathlib.Path(os.environ.get('SCRATCH', replay.ROOT / 'runs/replay')) / f'{os.getpid()}-{request.node.name}-{i}')
