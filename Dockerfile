FROM python:3.13-slim
WORKDIR /app
RUN pip install --no-cache-dir kopf==1.45.2 kubernetes==37.0.3 \
    && pip uninstall -y pip
COPY dormouse.py .
USER 10001
ENV PYTHONDONTWRITEBYTECODE=1 BACKUP_DIR=/backups
CMD ["kopf", "run", "dormouse.py", "--all-namespaces", "--standalone"]