FROM python:3.12-alpine
WORKDIR /app
COPY server.py /app/server.py
COPY static /app/static
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
EXPOSE 8099
CMD ["python", "/app/server.py"]
