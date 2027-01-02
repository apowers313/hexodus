"""What the web program asks of the recorder: pictures, videos and recordings of everything.

One request, one answer, and the end.
"""

from typing import Annotated, Literal

from pydantic import Field

from hexodus.wire.messages.common import Code, Maybe, Message, Request
from hexodus_robot.messages.http import (
    MediaFile,
    MediaList,
    MediaName,
    NewRecording,
    NewVideo,
    RecordingState,
    VideoState,
)


class ListMedia(Request):
    t: Literal["list"]


class TakePicture(Request):
    t: Literal["picture"]


class RecordVideo(NewVideo):
    t: Literal["video"]


class EndVideo(Request):
    t: Literal["end_video"]


class AskVideo(Request):
    t: Literal["video_state"]


class RecordEverything(NewRecording):
    t: Literal["recording"]


class EndRecording(Request):
    t: Literal["end_recording"]


class AskRecording(Request):
    t: Literal["recording_state"]


class DeleteMedia(Request):
    t: Literal["delete"]
    name: MediaName


MediaRequest = Annotated[
    ListMedia
    | TakePicture
    | RecordVideo
    | EndVideo
    | AskVideo
    | RecordEverything
    | EndRecording
    | AskRecording
    | DeleteMedia,
    Field(discriminator="t"),
]


class MediaDone(Message):
    """Holds what was asked for; nothing after `delete`."""

    t: Literal["done"]
    list: Maybe[MediaList] = None
    file: Maybe[MediaFile] = None
    video: Maybe[VideoState] = None
    recording: Maybe[RecordingState] = None


class MediaRefused(Message):
    t: Literal["refused"]
    error: Code
    message: str


MediaAnswer = Annotated[MediaDone | MediaRefused, Field(discriminator="t")]
