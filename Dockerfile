# Transmute on Fly.io: Next app + Python pipeline in one image. data/ lives on a Fly volume.
FROM node:22-bookworm-slim

RUN apt-get update \
 && apt-get install -y --no-install-recommends python3 python3-venv ca-certificates \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Python: standard library plus the Anthropic SDK (used when ANTHROPIC_API_KEY is set).
COPY requirements.txt ./
RUN python3 -m venv /opt/py && /opt/py/bin/pip install --no-cache-dir -r requirements.txt
ENV PYTHON=/opt/py/bin/python3 PATH=/opt/py/bin:$PATH

COPY package.json package-lock.json ./
RUN npm ci

COPY . .
# Build without `npm run build`: that would re-run the Scryfall index on every build step below anyway.
RUN npx next build --turbopack

# Scryfall data downloads once, here, instead of on every start. Then data/ becomes the seed for the volume.
RUN python3 pipeline/fetch.py && python3 pipeline/api.py refresh \
 && mv data /app/seed && mkdir data

ENV NODE_ENV=production PORT=8080
EXPOSE 8080
CMD ["sh", "scripts/fly-start.sh"]
