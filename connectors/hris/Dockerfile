FROM python:3.12-slim

WORKDIR /app

# Copy the local mcp_framework library
COPY libs/mcp_framework /libs/mcp_framework

# Install local framework and dependencies
RUN pip install --no-cache-dir -e /libs/mcp_framework

# Copy connector code
COPY connectors/hris /app

ENV PORT=8002
EXPOSE 8002

CMD ["python", "app.py"]
