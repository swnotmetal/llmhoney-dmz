FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY common.py web_api.py git_svc.py mail_svc.py erp_svc.py controller.py telemetry_svc.py guide_strategies.py /app/
COPY policy /app/policy

USER 65532:65532
EXPOSE 8000
