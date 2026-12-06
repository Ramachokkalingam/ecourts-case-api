# Container image, not a zip: ddddocr pulls in onnxruntime and OpenCV, which
# are far past the 250 MB unzipped limit for zip deploys and layers.
FROM public.ecr.aws/lambda/python:3.12

COPY pyproject.toml README.md /tmp/build/
COPY src /tmp/build/src

RUN pip install --no-cache-dir "/tmp/build[pdf,captcha]" --target "${LAMBDA_TASK_ROOT}" \
    && rm -rf /tmp/build

# boto3 is already in the Lambda Python runtime.
CMD ["ecourts_api.handler.lambda_handler"]
