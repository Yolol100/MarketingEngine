FROM docker.io/library/node:24-bookworm-slim@sha256:115c0283a4266dd3efe6c0cd3841738842d8fd66fb8b4fd2eebbaee2ff7d27b8 AS agent
WORKDIR /app
COPY agent/ .
COPY locks/agent-package-lock.json /app/package-lock.json
COPY locks/agent-mcp-package.json /app/packages/mcp/package.json
RUN npm ci --ignore-scripts --no-audit --no-fund && NODE_OPTIONS=--max-old-space-size=2048 npm run build && npm prune --omit=dev --ignore-scripts --no-audit --no-fund && chmod -R a+rX /app

FROM docker.io/library/python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016 AS ads
WORKDIR /app
COPY locks/ads.txt /tmp/requirements.lock
RUN pip install --no-cache-dir --only-binary=:all: -r /tmp/requirements.lock && pip check
COPY ads/ .
COPY patches/ads_v26.py /tmp/ads_v26.py
RUN python -B /tmp/ads_v26.py /app && rm /tmp/ads_v26.py && chmod -R a+rX /app

FROM docker.io/library/python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016 AS ecommerce
WORKDIR /app
COPY locks/ecommerce.txt /tmp/requirements.lock
RUN pip install --no-cache-dir --only-binary=:all: -r /tmp/requirements.lock
COPY ecommerce/ .
RUN pip install --no-cache-dir --no-deps . && pip check && chmod -R a+rX /app

FROM docker.io/library/python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016
WORKDIR /opt/marketing
COPY --from=agent /usr/local/bin/node /usr/local/bin/node
COPY --from=agent /app /opt/agent
COPY --from=ads /app /opt/ads
COPY --from=ads /usr/local/lib/python3.12/site-packages /opt/ads-deps
COPY --from=ecommerce /app /opt/ecommerce
COPY --from=ecommerce /usr/local/lib/python3.12/site-packages /opt/ecommerce-deps
COPY gateway.py ads_entry.py /opt/marketing/
COPY google_plans /opt/marketing/google_plans
COPY hosted_google /opt/marketing/hosted_google
RUN chmod -R a+rX /opt/marketing/google_plans
RUN chmod 0755 /opt/marketing && chmod 0644 /opt/marketing/gateway.py /opt/marketing/ads_entry.py
ENV HOME=/tmp PYTHONPATH=/opt/ecommerce-deps PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
RUN node --version && python -c 'from mcp import ClientSession; from mcp.server.lowlevel import Server; import google_ecommerce_mcp'
USER 65532:65532
CMD ["python","-B","/opt/marketing/gateway.py"]
