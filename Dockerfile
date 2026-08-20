FROM python:3.11-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY src/ ./src/

ENV HOST=0.0.0.0
ENV PORT=8000
ENV TRANSPORT=streamable-http
ENV AGENT_ROLE=all
ENV PYTHONUNBUFFERED=1

EXPOSE 8000

WORKDIR /app/src
CMD ["python", "server.py"]
