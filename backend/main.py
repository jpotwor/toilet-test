import json
import logging
import os

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from fastapi import FastAPI, HTTPException
from mangum import Mangum
from pydantic import BaseModel, Field
from starlette.responses import JSONResponse

app = FastAPI()
logger = logging.getLogger(__name__)


@app.get("/")
def read_json() -> JSONResponse:
    bucket = os.environ.get("S3_BUCKET")
    if not bucket:
        raise HTTPException(status_code=503, detail="S3 bucket is not configured")

    try:
        client = boto3.client(
            "s3",
            config=Config(connect_timeout=2, read_timeout=4, retries={"total_max_attempts": 1}),
        )
        response = client.get_object(Bucket=bucket, Key="data.json")
        with response["Body"] as body:
            data = json.load(body)
    except (BotoCoreError, ClientError, OSError, UnicodeDecodeError, json.JSONDecodeError):
        logger.exception("Could not read the JSON object from S3")
        raise HTTPException(status_code=503, detail="JSON data is unavailable") from None
    return JSONResponse(content=data)


class UtteranceInput(BaseModel):
    utterance: str = Field(min_length=1)


@app.post("/utterances", status_code=201)
def add_utterance(item: UtteranceInput) -> dict[str, str]:
    bucket = os.environ.get("S3_BUCKET")
    if not bucket:
        raise HTTPException(status_code=503, detail="S3 bucket is not configured")

    client = boto3.client(
        "s3",
        config=Config(connect_timeout=2, read_timeout=4, retries={"total_max_attempts": 1}),
    )
    for _ in range(3):
        try:
            response = client.get_object(Bucket=bucket, Key="data.json")
            with response["Body"] as body:
                data = json.load(body)
            if not isinstance(data, list) or not all(isinstance(entry, dict) for entry in data):
                raise HTTPException(status_code=409, detail="data.json must contain a list of objects")
            data.append({"utterance": item.utterance})
            client.put_object(
                Bucket=bucket,
                Key="data.json",
                Body=json.dumps(data, ensure_ascii=False).encode("utf-8"),
                ContentType="application/json",
                IfMatch=response["ETag"],
            )
            return {"utterance": item.utterance}
        except ClientError as exc:
            if exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode") in (409, 412):
                continue
            logger.exception("Could not update the JSON object in S3")
            raise HTTPException(status_code=503, detail="JSON data is unavailable") from None
        except (BotoCoreError, OSError, UnicodeDecodeError, json.JSONDecodeError):
            logger.exception("Could not update the JSON object in S3")
            raise HTTPException(status_code=503, detail="JSON data is unavailable") from None
    raise HTTPException(status_code=409, detail="Concurrent update, please retry")


handler = Mangum(app, lifespan="off")
