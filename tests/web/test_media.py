"""Pictures and videos over the web interface, kept by the real recorder part."""

import asyncio
import io
from collections.abc import AsyncIterator

import pytest
from PIL import Image
from tests.web.fakes import ASSISTANT, KEY, Robot, until

from hexodus.wire import clock
from hexodus_robot import paths
from hexodus_robot.messages import http
from hexodus_robot.recorder.media import Media, serve

needs_video = pytest.mark.skipif(paths.video_program() is None, reason="hexodus-video is not built: tools/check cpp")


@pytest.fixture
async def recorder(robot: Robot) -> AsyncIterator[None]:
    out = io.BytesIO()
    Image.new("RGB", (64, 48), (200, 60, 20)).save(out, "JPEG", subsampling="4:2:0")

    async def look() -> None:
        while True:
            robot.camera.publish(out.getvalue(), clock.now())
            await asyncio.sleep(0.1)

    media = Media(paths.media_dir(), paths.sensor_socket("camera.sock"), lambda: 10**9)
    tasks = [asyncio.create_task(look()), asyncio.create_task(serve(media))]
    await until(paths.recorder_socket().exists)
    yield
    for task in tasks:
        task.cancel()
    await asyncio.wait(tasks)


@pytest.mark.usefixtures("recorder")
async def test_a_picture_is_taken_listed_fetched_and_deleted(robot: Robot) -> None:
    page = await robot.page()
    taken = http.MediaFile.model_validate_json((await page.post("media/picture")).content)
    listed = http.MediaList.model_validate_json((await page.get("media")).content)
    assert listed.files == [taken]
    assert listed.room == 10**9
    for address in (f"media/{taken.name}", f"media/{taken.name}/cover"):
        answer = await robot.client(KEY).get(address)
        assert answer.status_code == 200
        assert len(answer.content) == taken.bytes
        assert answer.headers["content-type"] == "image/jpeg"
        assert answer.headers["x-content-type-options"] == "nosniff"
        assert answer.headers["cache-control"] == "no-store"
    assert (await robot.client(KEY).delete(f"media/{taken.name}")).status_code == 403
    assert (await page.delete(f"media/{taken.name}", headers={"Origin": "http://evil.example"})).status_code == 403
    assert (await page.delete(f"media/{taken.name}")).status_code == 204
    assert (await page.delete(f"media/{taken.name}")).status_code == 404
    assert (await page.get(f"media/{taken.name}")).status_code == 404


@needs_video
@pytest.mark.usefixtures("recorder")
async def test_a_video_goes_on_without_the_client_that_began_it(robot: Robot) -> None:
    assistant = robot.client(ASSISTANT)
    begun = http.VideoState.model_validate_json((await assistant.post("video", json={"seconds": 60})).content)
    await assistant.aclose()
    assert begun.video
    assert begun.video.longest == 60
    page = await robot.page()
    assert (await page.post("video")).json()["error"]["code"] == "busy"

    async def goes_on() -> bool:
        now = http.VideoState.model_validate_json((await page.get("video")).content)
        assert now.video
        return now.video.seconds > 0.4

    await until(goes_on)
    ended = http.VideoState.model_validate_json((await page.post("video/end")).content)
    assert ended.video is None
    assert ended.last == http.VideoEnd(name=begun.video.name, why="asked")
    whole = await page.get(f"media/{begun.video.name}")
    assert whole.headers["content-type"] == "video/webm"
    part = await page.get(f"media/{begun.video.name}", headers={"Range": "bytes=4-9"})
    assert (part.status_code, part.content) == (206, whole.content[4:10])  # a player jumps about with this
    assert (await page.get(f"media/{begun.video.name}/cover")).headers["content-type"] == "image/jpeg"


@pytest.mark.usefixtures("recorder")
async def test_everything_is_recorded_and_only_who_signed_in_gets_it(robot: Robot) -> None:
    assistant, page = robot.client(ASSISTANT), await robot.page()
    assert (await assistant.post("recording")).json()["error"]["code"] == "not_allowed"  # it shows a home
    program = robot.client(KEY)
    begun = http.RecordingState.model_validate_json((await program.post("recording", json={"seconds": 60})).content)
    assert begun.recording
    assert begun.recording.longest == 60
    name = begun.recording.name
    assert (await page.post("recording")).json()["error"]["code"] == "busy"
    assert (await page.delete(f"media/{name}")).json()["error"]["code"] == "busy"
    assert http.RecordingState.model_validate_json((await page.get("recording")).content).recording
    assert (await assistant.post("recording/end")).json()["error"]["code"] == "not_allowed"
    ended = http.RecordingState.model_validate_json((await page.post("recording/end")).content)
    assert ended == http.RecordingState(last=http.VideoEnd(name=name, why="asked"))
    whole = await page.get(f"media/{name}")
    assert whole.content.startswith(b"\x89MCAP0")
    assert whole.headers["cache-control"] == "no-store"
    for nobody in (robot.client(), assistant):
        assert (await nobody.get(f"media/{name}")).status_code in (401, 403)
    assert (await robot.client().post("recording")).status_code == 401
    assert (await page.get(f"media/{name}/cover")).status_code == 404


@pytest.mark.usefixtures("recorder")
async def test_no_way_leads_out_of_the_folder(robot: Robot) -> None:
    (paths.media_dir().parent / "00000001-20261230T141022Z.mcap").write_bytes(b"secret")
    (paths.media_dir() / "page.html").write_bytes(b"secret")
    page = await robot.page()
    for name in (
        "..%2F00000001-20261230T141022Z.mcap",
        "../media/page.html",
        "page.html",
        "picture-000001-no-date.jpg%2F..%2Fpage.html",
        "picture-000001-no-date.jpg%00",
        "picture-000001-no-date.jpg%0A",
        "video-000001-no-date.webm.jpg",
    ):
        for method in ("GET", "DELETE"):
            answer = await page.request(method, f"media/{name}")
            assert answer.status_code in (400, 404, 405), name
            assert b"secret" not in answer.content
    assert (paths.media_dir() / "page.html").exists()


async def test_without_the_recorder_it_says_so(robot: Robot) -> None:
    page = await robot.page()
    assert (await page.get("media")).json()["error"]["code"] == "recorder_missing"
    assert (await page.post("video", json={"seconds": 0})).status_code == 400


async def test_a_robot_is_no_recording_that_is_played(robot: Robot) -> None:
    page = await robot.page()
    assert (await page.get("replay")).json()["error"]["code"] == "not_found"
    assert (await page.post("replay", json={"paused": True})).status_code == 404
