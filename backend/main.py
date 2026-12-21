import json
import logging
import os

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from fastapi import FastAPI, HTTPException
from mangum import Mangum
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


handler = Mangum(app, lifespan="off")
