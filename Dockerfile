# The demo behind the "Try the demo" picture in the README, run by mybinder.org. See docs/development/demo.md.
# .github/workflows/demo.yml adds the digest of the current stable image: Binder builds again only when this file changes.
FROM ghcr.io/fl-grtg/filigree:stable@sha256:147fc3acf7c954a1429892b821d270f8d97a5f1b59fa61f28b3f00fddc24bc52
USER root
ARG NB_USER=jovyan
ARG NB_UID=1000
ENV USER=${NB_USER} NB_UID=${NB_UID} HOME=/home/${NB_USER}
# Binder starts Jupyter as UID 1000, and Jupyter starts the editor. Bytecode is compiled here: every visitor starts cold.
COPY requirements.txt /opt/demo/
RUN useradd -m -u ${NB_UID} ${NB_USER} \
 && python3 -m venv /opt/jupyter \
 && /opt/jupyter/bin/pip install --no-cache-dir -r /opt/demo/requirements.txt \
 && python3 -m compileall -q /app/backend
ENV PATH=/opt/jupyter/bin:$PATH
COPY demo.py sample /opt/demo/
COPY jupyter_server_config.py /opt/jupyter/etc/jupyter/
WORKDIR ${HOME}
USER ${NB_USER}
ENTRYPOINT []
HEALTHCHECK NONE
CMD ["jupyter", "notebook", "--ip=0.0.0.0", "--port=8888"]
