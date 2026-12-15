# Psycsim Backend

Flask API deployed on Google Cloud Run. It runs simulations (for signed-in
users and guests), scores the responses, generates study steps from a
description, parses PDFs into studies, serves the editable prompts, and
handles credits and Stripe checkout. Gemini is called through LangChain, and
results and progress are stored in Supabase.

The [root README](../README.md) covers the architecture, every environment
variable, the database setup and billing in full.

## Layout

- `app.py`: the Flask app and every `/api/*` endpoint.
- `utils/simulation.py`: runs each persona down its path through the step graph.
- `utils/evaluate.py`: scores the responses and writes the results workbook.
- `utils/prompts.py`: every prompt the backend sends (see
  [`utils/PROMPTS_README.md`](utils/PROMPTS_README.md)).
- `utils/graph.py`, `utils/sampling.py`: the step-graph maths and persona generation.
- `utils/llm.py`, `utils/pricing.py`: model access, prompt caching and token pricing.
- `utils/guest.py`: guest-mode rate limits and in-memory run storage.
- `utils/summary_sheet.py`, `utils/progress.py`: the workbook's Summary sheet and progress updates.

## API endpoints

All under `/api`:

| Endpoint | Purpose |
| --- | --- |
| `POST /evaluate`, `GET /progress` | Start a signed-in run and follow its progress |
| `POST /guest/evaluate`, `GET /guest/progress`, `POST /guest/discard`, `GET /guest/quota` | The same for guests |
| `POST /generate-steps` | Turn a plain-language study description into a step graph |
| `POST /parse-pdf` | Extract the studies in a research paper |
| `GET /prompts` | The default editable prompts |
| `GET /credits`, `POST /checkout`, `GET /checkout/verify` | Credit balance and Stripe purchases |

## Development

```bash
pip install -r requirements.txt
python app.py
```

Run the tests with `python -m unittest discover tests`.

## Deployment

The Dockerfile builds a Python 3.11 image and runs the app with Gunicorn on
port 8080 with a 4-minute timeout, for Cloud Run.
