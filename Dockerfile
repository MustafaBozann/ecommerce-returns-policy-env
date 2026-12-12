FROM python:3.11-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONHASHSEED=0
WORKDIR /app
COPY pyproject.toml README.md ./
COPY env ./env
COPY verifier ./verifier
COPY exploits ./exploits
COPY tasks ./tasks
COPY tests ./tests
COPY conftest.py ./
RUN pip install --no-cache-dir -e ".[dev]"
RUN useradd --create-home runner
USER runner
CMD ["pytest"]
