"""The player still reads recordings that were made before the project was called Hexodus."""

from pathlib import Path

from mcap.reader import make_reader
from mcap.writer import Writer
from tests.recorder.test_everything import folder as folder  # a fixture
from tests.replay.test_replay import file as file

from hexodus_robot.replay.recorded import BEFORE, Recorded


def test_a_recording_from_before_the_rename_is_played(file: Path) -> None:
    old = file.with_name("old.mcap")
    with file.open("rb") as there, old.open("wb") as new:
        reader, writer = make_reader(there), Writer(new)
        writer.start()
        for one in reader.iter_metadata():
            writer.add_metadata(one.name.replace("hexodus", BEFORE), one.metadata)
        channels = dict[int, int]()
        for schema, channel, message in reader.iter_messages():
            if channel.id not in channels:
                assert schema
                kind = writer.register_schema(schema.name.replace("hexodus", BEFORE), schema.encoding, schema.data)
                channels[channel.id] = writer.register_channel(channel.topic, channel.message_encoding, kind)
            writer.add_message(channels[channel.id], message.log_time, message.data, message.publish_time)
        writer.finish()
    assert b"hexodus" not in old.read_bytes()
    with Recorded(file) as recorded, Recorded(old) as before:
        assert before.sensors == recorded.sensors
        assert len(list(before.moments(before.begin))) == len(list(recorded.moments(recorded.begin)))
