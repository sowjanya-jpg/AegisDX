FROM python:3.12-slim

WORKDIR /app

# Copy the local mcp_framework library
COPY libs/mcp_framework /libs/mcp_framework

# Install local framework and dependencies
RUN pip install --no-cache-dir -e /libs/mcp_framework

# Copy connector code
COPY connectors/itsm /app

ENV PORT=8001
EXPOSE 8001

CMD ["python", "app.py"]
