FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY app ./app
COPY data ./data
COPY tests ./tests
COPY pytest.ini .

RUN useradd --create-home --uid 10001 appuser
USER appuser

EXPOSE 8000 8001
CMD ["uvicorn", "app.data_plane.api:app", "--host", "0.0.0.0", "--port", "8000"]
