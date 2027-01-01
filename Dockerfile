# The web page, built with Node. Only the finished files go into the app.
FROM node:26-slim AS page
WORKDIR /page
COPY webapp/frontend/package.json webapp/frontend/package-lock.json ./
RUN npm ci
COPY webapp/frontend .
RUN npm run build

FROM python:3.14-slim
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app

COPY requirements.txt constraints.txt ./
RUN pip install -r requirements.txt -c constraints.txt
COPY . .
COPY --from=page /page/dist webapp/frontend/dist

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=10s --start-period=40s \
    CMD python -c "import urllib.request as r; r.urlopen('http://localhost:8000/')"

# 0.0.0.0 is needed inside a container. docker-compose.yml then publishes the port to
# this computer only, because without HTTPS passwords would travel unencrypted.
CMD ["python", "webapp/server.py", "--host", "0.0.0.0", "--no-browser"]
