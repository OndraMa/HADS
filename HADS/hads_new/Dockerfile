FROM python:3.12-alpine
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
RUN apk add --no-cache tzdata || true
WORKDIR /app
COPY app/ /app/
CMD ["python3", "-m", "hads"]
