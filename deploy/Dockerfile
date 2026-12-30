# The release as a container image. The same steps as deploy/build-release without an engine: deploy/steps does them.
#   docker build -f deploy/Dockerfile -t rospider-os .
#   docker run --rm -it rospider-os /opt/rospider/bin/ros ros2 launch rospider_bridge laptop.launch.py robot:=NAME
FROM ubuntu:26.04@sha256:a8417def3fc37c2d8cf513fe69ef871d415a45a27847779fae461c5047710edd AS base
COPY deploy /src/deploy
RUN /src/deploy/steps packages

FROM base AS build
COPY . /src
RUN /src/deploy/steps programs

FROM base AS release
COPY host /src/host
COPY --from=build /out /out
RUN /src/deploy/steps contents
