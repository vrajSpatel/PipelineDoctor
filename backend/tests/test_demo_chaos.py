"""End to end on the real demo: generator + shipped YAML config + chaos commands.

For every chaos command, the matching check must fail after the pipeline breaks
and pass again after the undo. Time is simulated, so this runs in seconds.
"""

from datetime import datetime, timedelta

import pytest
from sqlalchemy import func, select

from demo import chaos
from demo.generator import OrderGenerator
from demo.shop_schema import orders, shop_engine
from pipeline_doctor.config import load_config
from pipeline_doctor.models import Incident
from pipeline_doctor.runner import Runner
from pipeline_doctor.settings import REPO_ROOT
from pipeline_doctor.sources import SourceRegistry

START = datetime(2026, 1, 7, 12, 0)  # Wednesday noon UTC, a busy hour


class Demo:
    def __init__(self, tmp_path, store, monkeypatch):
        url = f"sqlite:///{tmp_path / 'shop.db'}"
        monkeypatch.setenv("SHOP_DATABASE_URL", url)
        self.engine = shop_engine(url)
        self.gen = OrderGenerator(self.engine, base_per_minute=40, seed=42)
        self.gen.ensure_schema()
        self.gen.seed(hours=1, now=START)
        self.now = START
        cfg = load_config(REPO_ROOT / "config" / "pipeline_doctor.yaml")
        self.runner = Runner(cfg, store, SourceRegistry({"shop": url}),
                             clock=lambda: self.now_aware())
        self.store = store

    def now_aware(self):
        from datetime import UTC

        return self.now.replace(tzinfo=UTC)

    def minute(self, load: bool = True) -> dict[str, str]:
        """Advance one minute: the pipeline loads a batch, then the checks run."""
        self.now += timedelta(minutes=1)
        if load:
            self.gen.tick(self.now)
        return {o.check_name: o.status for o in self.runner.run_table("shop.orders")}


@pytest.fixture
def demo(tmp_path, store, monkeypatch):
    d = Demo(tmp_path, store, monkeypatch)
    for _ in range(8):  # warm up: volume needs 5 loads of history
        status = d.minute()
    assert set(status.values()) == {"pass"}, status
    yield d
    d.engine.dispose()


def test_seed_and_tick_write_data(tmp_path, monkeypatch):
    engine = shop_engine(f"sqlite:///{tmp_path / 's.db'}")
    gen = OrderGenerator(engine, seed=1)
    gen.ensure_schema()
    assert gen.seed(hours=0.5, now=START) > 0
    assert gen.seed(hours=0.5, now=START) == 0  # only seeds an empty database
    result = gen.tick(START + timedelta(minutes=1))
    assert result.orders > 10
    with engine.connect() as conn:
        latest = conn.execute(select(func.count()).where(
            orders.c.loaded_at == START + timedelta(minutes=1))).scalar_one()
    assert latest == result.orders
    engine.dispose()


def test_chaos_status_and_reset(demo):
    chaos.run("stall", engine=demo.engine)
    chaos.run("drop-column", engine=demo.engine)
    state = chaos.status(demo.engine)
    assert state["stall"] and state["drop-column"] and not state["null-flood"]
    chaos.reset(demo.engine)
    assert not any(chaos.status(demo.engine).values())
    assert "already" in chaos.run("drop-column", undo=True, engine=demo.engine)


@pytest.mark.parametrize("command", list(chaos.COMMANDS))
def test_each_failure_is_caught_and_resolves(demo, command):
    target = chaos.COMMANDS[command].check
    chaos.run(command, engine=demo.engine)

    load = command != "stall"
    detected = False
    for _ in range(4):
        status = demo.minute(load=load)
        if status[target] == "fail":
            detected = True
            break
    assert detected, f"{command}: {target} never failed ({status})"

    chaos.run(command, undo=True, engine=demo.engine)
    status = demo.minute()
    assert status[target] == "pass", f"{command}: {target} still failing after undo ({status})"

    with demo.store.session() as s:
        incidents = s.execute(
            select(Incident).where(Incident.check_name == target)
        ).scalars().all()
    assert len(incidents) == 1
    assert incidents[0].status == "resolved"
