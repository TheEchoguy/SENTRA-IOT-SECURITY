FROM python:3.11-slim

WORKDIR /app/edge
COPY edge/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY edge/ ./
COPY contracts/ /app/contracts/
RUN python models/get_models.py

CMD ["python", "-m", "sentra.main", "--simulate"]
