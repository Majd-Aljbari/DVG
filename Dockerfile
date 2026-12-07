FROM python:3.12-slim

WORKDIR /workspace
COPY requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
RUN mkdir -p app/generated && touch app/generated/__init__.py \
    && python -m grpc_tools.protoc -Iproto --python_out=app/generated --grpc_python_out=app/generated proto/article_condition_service.proto

ENV PYTHONPATH="/workspace/app/generated:/workspace"
ENV DATABASE_PATH="/data/returns.sqlite3"
CMD ["uvicorn", "app.rest_api:app", "--host", "0.0.0.0", "--port", "8000"]
