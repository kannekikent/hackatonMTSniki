FROM python:3.11.18-slim-bookworm@sha256:ef56ae98435cc40d8a27020b0b32a9941515acd5840f0fba34858bb34dd362d1
COPY proxy.py /app/proxy.py
USER 65532:65532
ENTRYPOINT ["python", "-I", "-B", "/app/proxy.py"]
