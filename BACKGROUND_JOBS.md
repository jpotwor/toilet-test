# Deploy and test background vocabulary processing

After a successful POST, the API returns the quick reply and sends the query
ID to a private Lambda using asynchronous invocation. The worker links the
definition, then generates questions if it created a term. Lambda handles event
delivery and retries.

## GitHub setup

In the repository, open **Settings → Secrets and variables → Actions**.

| Tab | Name | Value |
| --- | --- | --- |
| Secrets | `OPENAI_API_KEY` | OpenAI project API key shared by the API and worker |
| Secrets | `TURSO_AUTH_TOKEN` | Turso database token with schema and write access |
| Secrets | `AUTH_SECRET_KEY` | Existing API token signing key |
| Variables | `TURSO_DATABASE_URL` | Turso database URL |
| Variables | `AWS_DEPLOY_ROLE_ARN` | Existing GitHub Actions AWS role ARN |
| Variables | `OPENAI_MODEL` | Optional model override. Defaults to `gpt-6.2-sol` |
| Variables | `OPENAI_MAX_CONCURRENCY` | Optional positive worker limit. Defaults to `4` |

Keep existing values if the API already deploys successfully. The worker uses
the same Turso and OpenAI credentials. The workflow packages the category file,
creates the pending jobs table, and deploys both functions in the existing
`hello-fastapi` stack in `eu-central-1` when the change reaches `main`.

SAM grants the API execution role permission to invoke the worker. If your
GitHub deployment role is restricted, extend its existing CloudFormation
deployment permissions to the worker Lambda, its execution role, and its
async invocation settings. In particular, allow Lambda function creation and
updates, `lambda:PutFunctionEventInvokeConfig`, management of the SAM-generated
IAM roles and policies, and `iam:PassRole` for the worker execution role.
Credentials used for manual replay need `lambda:InvokeFunction` on the worker.

## Smoke test

1. In Insomnia, sign in and send an authenticated `POST /queries` for a new
   term. Confirm that HTTP 201 contains the quick reply. Save the returned
   query ID. The POST response has a null `term_id`.
2. Run `GET /queries` after processing and look for the linked `term_id`.
   Inspect the `terms` and `questions` tables in Turso. For a newly created
   term, expect two single-choice and two multiple-choice questions.
3. In CloudFormation, open the stack's **Outputs** and copy
   `QueryWorkerName`. In CloudWatch Logs, look under
   `/aws/lambda/<QueryWorkerName>` for completion and errors. If the event was
   rejected before acceptance, look in the API Lambda logs for the query ID.

## Replay a pending query

Use the deployed worker name and saved query ID. A 202 response means Lambda
accepted the event. Check CloudWatch for the processing result.

```bash
aws lambda invoke --region eu-central-1 \
  --function-name '<QueryWorkerName>' \
  --invocation-type Event \
  --cli-binary-format raw-in-base64-out \
  --payload '{"query_id":"<saved-query-uuid>"}' /tmp/query-replay.json
```

A completed job is safe to replay. An incomplete job resumes from its saved
term and questions. For local Uvicorn, run `make init-db` and then `make run`.
The local API starts processing after sending the response. The two Make
commands remain available for manual backfills.
