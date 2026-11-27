# Psycsim (Cognition Simulation)

Psycsim runs psychology studies on simulated participants. You describe a study,
define a sample of people and the measures you care about, and an LLM role-plays
each participant through the study step by step. Each response is then scored
against your measures, and the results come back as a spreadsheet and charts.

- **Frontend:** Next.js 14 (TypeScript, Tailwind, React Flow), deployed on Vercel at [psycsim.com](https://psycsim.com)
- **Backend:** Flask API on Google Cloud Run, calling Gemini through LangChain
- **Data, auth and storage:** Supabase
- **Payments:** Stripe (prepaid credits)

---

## Contents

- [How it works](#how-it-works)
- [Features](#features)
- [Architecture](#architecture)
- [Repository layout](#repository-layout)
- [Getting started](#getting-started)
- [Environment variables](#environment-variables)
- [Database setup](#database-setup)
- [Billing and credits](#billing-and-credits)
- [Testing](#testing)
- [Deployment](#deployment)
- [Further docs](#further-docs)

---

## How it works

A simulation has four parts:

1. **Sample.** A set of attributes (age, gender, education, income, beliefs,
   and so on) with a target distribution for each: percentage splits for
   categorical attributes, and min/max/mean/SD for continuous ones. The backend
   builds personas that match those distributions exactly, not just on average:
   60% of 20 personas is exactly 12. Each attribute column is shuffled on its own
   so attributes don't correlate with each other. Personas are cached on the
   sample and rebuilt only when the distributions or the sample size change.
2. **Measures.** The constructs you score, each with a definition, a numeric
   range and value anchors. A measure can also carry questionnaire items, so it
   can be given to participants as a scale.
3. **Steps.** The study procedure, laid out as a directed graph of steps. A study
   can be a straight sequence, or it can branch into experimental conditions,
   where each branch gets a percentage of the sample. A step is either an
   open-ended instruction or a **measure node** that gives the participant a
   questionnaire.
4. **Run.** Each persona follows exactly one path from the root to a leaf. At
   each step the model gets the persona, the study introduction and every earlier
   step on that persona's path (with the answers it gave), so each response
   depends on what came before. Scale answers are snapped to the legal anchor
   values. A second LLM pass then scores every response against the measures
   attached to that step.

When a run finishes, the backend writes an Excel workbook with these sheets and
uploads it to Supabase Storage:

| Sheet | Contents |
| --- | --- |
| Summary | The full spec the run used: overview, sample characteristics, measures, step graph |
| Personas | The generated participants |
| Responses | Every persona's answer at every step |
| Metrics | Measure scores for each response |

Runs happen in a background thread. Progress is written to the `experiments`
table, and the frontend follows it through Supabase Realtime.

---

## Features

- **Dashboard.** Projects and drafts organised in folders, with live status and
  progress for running simulations.
- **Simulation builder.** A visual step-graph editor (React Flow) with branching
  conditions, sample proportions, measure nodes and validation before a run.
- **AI step generation.** Describe a study in plain language and get back a
  title, an introduction and a step graph (`/api/generate-steps`).
- **PDF import.** Upload a research paper and every empirical study in it is
  rebuilt as a runnable simulation spec, with sample, measures and steps
  (`/api/parse-pdf`).
- **Samples.** A catalog of attributes across 13 categories (demographics,
  education, work, finance, health, beliefs, technology and more), with a
  distribution editor for each one.
- **Measures library.** Create and edit measures with ranges, anchors, items and
  citations.
- **Analysis.** Charts of results, plus a Compare mode with independent t-tests
  and one-way ANOVA across conditions (`/analysis`; not yet linked in the
  sidebar).
- **Credits and billing.** Every user gets free credits, and more can be bought
  through Stripe Checkout. Each run shows a cost estimate, and the actual cost is
  charged when the run completes.
- **Sign-in.** Google One Tap, or an emailed 6-digit code (Supabase OTP).

---

## Architecture

```
┌──────────────────────┐  REST (Bearer JWT)  ┌──────────────────────────┐
│  Next.js frontend    │ ──────────────────▶ │  Flask backend           │
│  (Vercel)            │                     │  (Cloud Run, gunicorn)   │
│                      │                     │                          │
│  Supabase JS client  │                     │  LangChain → Gemini      │
│  Realtime progress   │                     │  Stripe                  │
└──────────┬───────────┘                     └────────────┬─────────────┘
           │                                              │
           │        ┌───────────────────────────┐         │
           └──────▶ │  Supabase                 │ ◀───────┘
                    │  Auth · Postgres · Storage│
                    └───────────────────────────┘
```

The frontend reads and writes most data (samples, measures, folders,
experiments) directly through Supabase with row-level security. The backend
handles anything that needs an LLM, a secret key or a trusted write: runs, step
generation, PDF parsing, charging credits and Stripe.

### API endpoints

All routes are mounted under `/api`.

| Method | Route | Purpose |
| --- | --- | --- |
| `POST` | `/evaluate` | Start a simulation run. Checks the credit balance, creates the experiment row and starts the background run. |
| `GET` | `/progress` | Get progress for a run (`task_id`, `user_id`). |
| `POST` | `/generate-steps` | Generate a title, an introduction and a step graph from a study description. |
| `POST` | `/parse-pdf` | Turn an uploaded paper (multipart `file`) into one simulation spec for each study in it. |
| `GET` | `/credits` | Get the user's balance and the pricing parameters for estimates. |
| `POST` | `/checkout` | Create a Stripe Checkout session to buy credits ($1–$10,000). |
| `GET` | `/checkout/verify` | Confirm a completed Checkout session and add the credits. |

### Supabase tables

`experiments`, `samples`, `measures`, `folders`, `tokens` (token usage and cost
for each run), `user_emails` (profiles and credit balances), `dashboard`.
Workbooks go in the `llm-responses` storage bucket.

---

## Repository layout

```
backend/
  app.py                 Flask app, API resources, billing gate, run orchestration
  utils/
    simulation.py        Runs personas down their paths and collects responses
    evaluate.py          Scores responses against measures; builds the Excel export
    prompts.py           Every prompt the backend sends (see PROMPTS_README.md)
    graph.py             Step-graph normalisation, validation, persona path assignment
    sampling.py          Builds personas that match the sample's distributions
    summary_sheet.py     The "Summary" sheet of the export
    llm.py               LangChain model factory, structured output, token usage
    pricing.py           Token rates, run fee, credit policy, cost estimates
    progress.py          Writes run progress to Supabase
  tests/                 unittest suites for pricing, sampling and the summary sheet
  Dockerfile
frontend/
  app/
    dashboard/           Projects, folders, PDF import
    simulation/          Step-graph builder and run controls
    samples/             Sample and distribution editor
    measures/            Measures library
    analysis/            Charts and statistical comparison
    account/             Credits, purchase history, Stripe return page
    components/  hooks/  utils/  data/
supabase/
  migrations/            SQL migrations (credits and billing)
```

---

## Getting started

### Prerequisites

- Node.js 18+ and npm
- Python 3.11 (matches the Docker image)
- A Supabase project
- A Google Gemini API key
- Optional, for billing: a Stripe secret key and the Supabase service-role key

### 1. Clone

```bash
git clone <repo-url>
cd Cognition-Simulation
```

### 2. Backend

```bash
cd backend
python -m venv venv
source venv/bin/activate        # Windows: venv\Scripts\activate
pip install -r requirements.txt
# create backend/.env (see below), with DEV=development
python app.py                   # serves on http://127.0.0.1:5000
```

### 3. Frontend

```bash
cd frontend
npm install
# create frontend/.env.local (see below), with NEXT_PUBLIC_DEV=development
npm run dev                     # http://localhost:3000
```

With `NEXT_PUBLIC_DEV=development`, the frontend calls the local backend at
`http://127.0.0.1:5000`. With `DEV=development`, the backend allows CORS from
`http://localhost:3000`. Without these flags, both sides use the production URLs
and origins.

---

## Environment variables

### Backend (`backend/.env`)

| Variable | Required | Purpose |
| --- | --- | --- |
| `VITE_SUPABASE_URL` | yes | Supabase project URL |
| `VITE_SUPABASE_KEY` | yes | Supabase anon key (requests run as the user, with their JWT) |
| `SUPABASE_SERVICE_ROLE_KEY` | for billing | Reads balances, charges runs and credits purchases. Never expose it to clients. |
| `GEMINI_KEY` | yes | Google Gemini API key |
| `STRIPE_SECRET_KEY` | for purchases | Stripe secret key used by Checkout |
| `DEV` | local only | Set to `development` for local CORS and the dev server |
| `PORT` | no | Port in production mode (default `8080`) |

### Frontend (`frontend/.env.local`)

| Variable | Required | Purpose |
| --- | --- | --- |
| `NEXT_PUBLIC_SUPABASE_URL` | yes | Supabase project URL |
| `NEXT_PUBLIC_SUPABASE_ANON_KEY` | yes | Supabase anon key |
| `NEXT_PUBLIC_GOOGLE_CLIENT_ID` | for Google sign-in | OAuth client ID for Google One Tap |
| `NEXT_PUBLIC_GCP_TOKEN` | production | Token sent with backend requests in production |
| `NEXT_PUBLIC_DEV` | local only | Set to `development` to use the local backend |

---

## Database setup

The billing migration is at
[`supabase/migrations/20261108000000_credits.sql`](supabase/migrations/20261108000000_credits.sql).
Run it in the Supabase SQL Editor, or with `supabase db push`. It:

- adds `user_emails.free_credits` and gives every existing and new user a
  one-time grant of $5 (500 credits)
- adds a trigger that stops clients from writing their own balance
- adds the `charge_user` and `add_paid_credits` RPCs, callable by the service
  role only
- adds `tokens.charged_amount` and `tokens.free_portion`

---

## Billing and credits

Policy lives in `backend/utils/pricing.py`:

- **$1 = 100 credits.** Every user gets **500 free credits**, and free credits
  are used first.
- A run costs the **token cost plus a flat $0.05 fee**. Tokens are priced from a
  static table: gemini-2.5-flash is $0.30 per 1M input tokens and $2.50 per 1M
  output tokens, with thinking tokens billed as output.
- Starting a run requires at least **$1 available**, after setting aside the
  estimated cost of the user's other runs that are still in progress.
- Estimates use a fit against past runs: about $0.0007 × samples × steps, plus
  $0.0004 × samples, shown as a range from 0.6× to 2×.
- Runs use 10–50 personas.

If Google changes its prices or a model is added, update `MODEL_PRICING`.

---

## Testing

```bash
cd backend
python -m unittest discover tests
```

---

## Deployment

- **Backend:** built from `backend/Dockerfile` (Python 3.11, gunicorn on port
  8080, 240 s timeout) and deployed to Google Cloud Run.
- **Frontend:** deployed on Vercel. Pushes to `main` deploy automatically.
- Production CORS allows the Vercel deployment, `psycsim.com` and `psycsim.org`
  (with and without `www`).

---

## Further docs

- [`backend/utils/PROMPTS_README.md`](backend/utils/PROMPTS_README.md): every
  prompt, who calls it and how the per-step prompt is assembled
- [`backend/README.md`](backend/README.md): backend notes
- [`frontend/README.md`](frontend/README.md): frontend notes
