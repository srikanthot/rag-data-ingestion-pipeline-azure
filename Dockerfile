FROM python:3.12-slim

RUN apt-get update \
 && apt-get install -y --no-install-recommends tesseract-ocr libgl1 \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY pyproject.toml README.md ./
COPY ragdq ./ragdq
COPY ui ./ui
RUN pip install --no-cache-dir ".[azure]"

RUN useradd --create-home app && chown -R app /app
USER app
EXPOSE 8501
# generate the sample drop and run once so the dashboard opens with data
CMD ["sh", "-c", "python -m ragdq.cli generate >/dev/null && python -m ragdq.cli run && streamlit run ui/streamlit_app.py --server.port=8501 --server.address=0.0.0.0"]
