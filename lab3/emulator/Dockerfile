FROM python:3.12-slim

WORKDIR /app
ENV PYTHONUNBUFFERED=1

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY emulator.py config.example.json ./

RUN useradd --create-home emulator
USER emulator

CMD ["python", "emulator.py"]
