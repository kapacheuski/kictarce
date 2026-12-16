import asyncio
import shutil
from pathlib import Path

from app.events import EventHub, watch_projects
from app.service import ProjectManager

FIXTURE = Path(__file__).resolve().parents[2] / "fixtures" / "minimal"


def test_watcher_emits_project_changed(tmp_path):
    project_dir = tmp_path / "minimal_copy"
    shutil.copytree(FIXTURE, project_dir)
    manager = ProjectManager([tmp_path])
    hub = EventHub()

    async def run():
        q = await hub.subscribe()
        stop = asyncio.Event()
        task = asyncio.create_task(watch_projects(manager, hub, stop))
        try:
            # Give watchfiles a moment to register the watch.
            await asyncio.sleep(0.7)
            sch = project_dir / "minimal.kicad_sch"
            sch.write_text(sch.read_text() + "\n")
            event = await asyncio.wait_for(q.get(), timeout=5.0)
            return event
        finally:
            stop.set()
            task.cancel()
            try:
                await task
            except (asyncio.CancelledError, Exception):
                pass
            await hub.unsubscribe(q)

    event = asyncio.run(run())
    assert event["event"] == "project.changed"
    assert event["data"]["projectId"] == "minimal_copy"
    assert "minimal.kicad_sch" in event["data"]["changedFiles"]
    assert event["data"]["revision"]
