FROM python:3.11.18-slim-bookworm@sha256:ef56ae98435cc40d8a27020b0b32a9941515acd5840f0fba34858bb34dd362d1
RUN sed -i 's|http://deb.debian.org|https://deb.debian.org|g' /etc/apt/sources.list.d/debian.sources \
    && apt-get update \
    && apt-get install -y --no-install-recommends dbus-x11 libayatana-appindicator3-1 libgtk-3-0 \
         libsecret-1-0 libcurl4 libgl1-mesa-dri xvfb x11vnc novnc websockify gnome-keyring \
    && rm -rf /var/lib/apt/lists/*
RUN apt-get update \
    && apt-get install -y --no-install-recommends libegl1 libegl-mesa0 libgles2 \
    && rm -rf /var/lib/apt/lists/*
RUN --mount=type=bind,from=vendor,source=sota.deb,target=/tmp/sota.deb,readonly \
    echo 'eb60b5ab526e48e2e2aaff2e3cc2b129590b6de39a9b671da671a6acd91a985e  /tmp/sota.deb' | sha256sum -c - \
    && dpkg-deb -x /tmp/sota.deb / \
    && groupadd --gid 65532 b22-sota \
    && useradd --uid 65532 --gid b22-sota --create-home b22-sota
COPY start.sh /usr/local/bin/sota-gui-test
USER 65532:65532
ENV DISPLAY=:88 LIBGL_ALWAYS_SOFTWARE=1 GDK_BACKEND=x11 XDG_RUNTIME_DIR=/tmp/sota-run
ENTRYPOINT ["/bin/bash", "/usr/local/bin/sota-gui-test"]
