# PredictOps

Train a delay classifier from order history, compare model versions and inspect the strongest contributors to a score. A LangGraph workflow retrieves operational guidance. External text generation is optional.

[Run the stack](../README.md#run-it-locally) · [Prediction console](http://127.0.0.1:8000/#PredictOps) · [Training](model.py) · [Retrieval graph](assistant.py)

## Data contract

Download **Sample CSV** from the registry. The default dataset contains 720 generated rows with one-hour spacing. Use the following columns in order. Excel reads the first worksheet. Use literal values and UTC dates. Use synthetic or anonymized IDs because the version registry retains the normalized rows.

| Column | Allowed content |
| --- | --- |
| `order_id` | Unique, nonempty identifier up to 64 characters |
| `ordered_at` | ISO date-time. A missing timezone implies UTC |
| `distance_km` | 0–300 |
| `queue_depth` | 0–1,000 orders waiting at checkout time |
| `rain_mm` | 0–500 mm known at checkout |
| `promised_min` | 1–1,440 minutes agreed at checkout |
| `late` | 1 for late or 0 for on time, used only as the training label |

Accepts .csv and .xlsx up to 2 MiB and 50–5,000 rows. Both time partitions must contain both labels. Timestamps must be distinct across the split. An upload represents a complete snapshot. This version does not merge incremental data.

## How the pipeline works

1. Parse and validate, normalize timestamps and feature types, and sort by timestamp and order ID.
2. Compute a SHA-256 fingerprint of the canonical snapshot and the training module version. Uploading the same rows in another order reuses and activates the existing model. A data change or training module edit trains a new version on the next upload.
3. Fit a standard scaler and logistic regression on the oldest 80%. Evaluate the latest 20% without fitting on them. Persist the scaler parameters, coefficients and evaluation data in PostgreSQL as JSON.
4. Activate the version transactionally. Use **Activate** to roll back without retraining. Scores record the model version. The registry reports served predictions and the API exposes mean risk.
5. Use **Ask** to score the current inputs and retrieve two runbook excerpts with pgvector cosine distance over 256-dimensional hashed word features. A LangChain prompt and optional chat endpoint turn the evidence into an answer. Offline mode quotes the excerpts and score. Provider failures fall back to local retrieval.

## Check a result

On the generated sample, version one used 576 training rows and 144 evaluation rows. A local run gave precision 0.902, recall 0.793 and F1 0.844. With 19 km, 35 queued orders, 8 mm of rain and a 60-minute promise, the predicted risk was 77.8%. Changing only the promise to 90 minutes gave 2.7%. These are reproducible synthetic examples, with no evidence of accuracy on another business.

Each displayed contribution is a signed coefficient times a standardized feature. Positive contributions raise log odds relative to the baseline. They do not prove what caused a late delivery. The runbooks use lexical features, so exact terms work better than synonyms.

## Endpoints

| Method | Path under /api/v1/models | Use |
| --- | --- | --- |
| GET | /sample.csv | Download the reproducible sample |
| POST | /train | Multipart file field named `file` |
| GET | Root | Version history and aggregate statistics |
| POST | /{version}/activate | Select a prior version |
| POST | /predict | Send the four numeric inputs as JSON |
| POST | /ask | Send the inputs and a question up to 400 characters |

Configure `LLM_BASE_URL`, `LLM_MODEL` and optionally `LLM_API_KEY` on the API server. The base URL should include the provider's version prefix, if required. The client appends `/chat/completions`. The question, risk, feature contributions and excerpts leave the server only when this mode is enabled. No raw spreadsheet is sent in the prompt. Using the provider may incur charges.

Training is synchronous and bounded for a small demo. Before using business data, add retention controls, approval gates, independent evaluation, a background training queue and post-delivery label monitoring.
