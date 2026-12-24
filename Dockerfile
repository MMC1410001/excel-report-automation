FROM python:3.11-slim

RUN apt-get update && apt-get install -y \
    gcc \
    libpq-dev \
    curl \
    cron \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Create logs directory for daily_sync output
RUN mkdir -p /app/logs && touch /app/logs/sync.log

# Set up nightly cron job at 2 AM.
# Uses full path to python and explicit WORKDIR so load_dotenv()
# finds /app/.env even when run by cron (which has a minimal env).
RUN echo "0 2 * * * cd /app && /usr/local/bin/python /app/daily_sync.py >> /app/logs/sync.log 2>&1" | crontab -

EXPOSE 8000

# cron daemonizes itself (forks to background, exits 0)
# then streamlit runs in foreground keeping the container alive
CMD ["bash", "-c", "cron && streamlit run main.py --server.port=8000 --server.address=0.0.0.0"]