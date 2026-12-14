FROM python:3.12-alpine
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
# Demo CVE: an unused dependency with known, fixed vulnerabilities.
RUN pip install --no-cache-dir requests==2.19.1
COPY app ./app
ARG APP_VERSION=unknown
ENV APP_VERSION=${APP_VERSION}
USER 10001:10001
EXPOSE 8000
CMD ["python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
