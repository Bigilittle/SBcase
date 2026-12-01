ARG PYTHON_IMAGE=python:3.12-slim
FROM ${PYTHON_IMAGE}
WORKDIR /app
COPY wheels/ /opt/wheels/
RUN python -m pip install --no-cache-dir --no-index --find-links=/opt/wheels haas-sdk==0.2.0 lxml==6.0.2
COPY agent_runtime/ agent_runtime/
COPY agents/ agents/
COPY skill/ skill/
CMD ["python", "-m", "agent_runtime.run_sberhelp", "--help"]
