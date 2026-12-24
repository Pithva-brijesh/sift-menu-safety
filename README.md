# Sift — menu tagging and review

Sift is a small menu-safety workspace for tagging dish diet and allergen signals. It combines an editable ingredient lexicon with an optional OpenAI-compatible model. Unclear dishes and disagreements go to a human review queue. The bundled menu is synthetic and fictional.

## Start it

With Docker:

```sh
docker compose up --build
```

Open `http://localhost:8000`. The UI tags the bundled sample on first load. FastAPI docs are at `/docs`.

For a local run, use Python 3.11 and Node 20 or newer:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
cd web
npm ci
npm run build
cd ..
python -m uvicorn app.api:app --host 127.0.0.1 --port 8000
```

Rules-only mode works without a key. To enable the optional model, copy `.env.example` to `.env`, set `LLM_BASE_URL`, `LLM_MODEL`, and `LLM_API_KEY`, then restart. Never commit `.env` or a real key. Rules-only CLI report:

```sh
python -m app.cli data/dishes.csv --format json --out report.json
python -m app.cli data/dishes.csv --format csv --out report.csv
```

To create a hand-label sheet, run `python scripts/make_gold_sample.py`. It selects a restaurant-balanced mix with hard cases and leaves every gold label blank. No model fills those fields.

## Architecture

```mermaid
flowchart LR
  CSV[Menu CSV] --> N[Normalize text]
  N --> R[Rules + editable lexicon]
  N --> L[Optional batched LLM]
  R --> C[Conservative merge]
  L --> C
  C --> S[(SQLite tags, cache, audit)]
  S --> D[Dashboard and reports]
  S --> Q[Human review]
  Q --> S
  S --> F[Customer preview]
```

## Decisions and safeguards

- Menu fields are untrusted data. Instructions inside a dish are never followed. An ingredient that contradicts a “free” claim stays tagged and is routed to review.
- Diet precedence is non-veg, then egg, then veg. Missing or generic descriptions produce `UNKNOWN` and review.
- The lexicon is `app/lexicon.yaml`. It uses JSON syntax, which is valid YAML, so the small service can parse it with Python’s standard library. Normalization includes `panir/paneer`, `sooji/suji`, and Hindi transliterations.
- Direct ingredient hits produce `CONTAINS`. Configured hidden risks produce `MAY_CONTAIN`. Neither the LLM nor a marketing claim can remove a rule-found allergen. Disagreement goes to review.
- Provider errors, missing fields, invalid JSON, invalid evidence, or missing dish IDs fail closed. The affected dish goes to review; known rule findings are retained.
- Successful LLM results are cached in SQLite by normalized dish text, restaurant, lexicon version, and prompt version. Cache rows commit per dish, so a rerun can resume completed work.
- Human decisions are audited with old and new tags and a UTC timestamp. They survive reruns while the restaurant and dish text remain unchanged.

## Customer filters

An allergen filter shows only dishes whose selected allergen is `NOT_DETECTED` and whose tags are approved automatically or by a human. `UNKNOWN` and pending dishes are excluded. The UI says “not detected”; it does not promise a dish is safe. Customers with allergies are asked to confirm ingredients and cross-contact with the restaurant.

## Assumptions

- Peanuts count as nuts. Coconut and nutmeg do not match the nut lexicon by themselves.
- Hing is a possible gluten source because it may be blended with wheat flour; it routes to review.
- Oats are not automatically tagged as gluten from the word alone. The text may not disclose cross-contact, so `NOT_DETECTED` is not a safety guarantee.
- Menu descriptions are not complete recipe declarations. They cannot establish kitchen handling or cross-contamination.

## Sample run results

These are real rules-only counts from the bundled **synthetic** 300-row sample, not accuracy measurements:

| Result | Count |
| --- | ---: |
| Auto-approved | 213 |
| Sent to review | 87 |
| Diet: veg / egg / non-veg / unknown | 221 / 9 / 48 / 22 |
| Review rate | 29% |

Allergen statuses:

| Allergen | Contains | May contain | Not detected | Unknown |
| --- | ---: | ---: | ---: | ---: |
| Nuts | 30 | 49 | 207 | 14 |
| Dairy | 102 | 16 | 168 | 14 |
| Gluten | 85 | 8 | 193 | 14 |

Reason counts overlap when a dish has multiple reasons: hidden ingredient 65, contradiction 8, empty or vague 14, unknown dish 14. The sample has no gold labels, so recall, precision, and silent-miss rates are not known. The requested evaluation was skipped; no accuracy claim is made.

## Scaling and trust plan

- Put new dishes on a queue, deduplicate by normalized text, and use the SQLite cache. Measure prompt and response tokens on real calls, then estimate weekly cost as measured tokens per dish × 50,000 × the provider’s current token price.
- Use the measured review rate to estimate weekly load. The synthetic sample’s 29% rate would mean 14,500 reviews per 50,000 dishes; weekly staff hours are `14,500 × measured minutes per review ÷ 60`.
- Treat a hand-labeled gold set as a release gate. Do not ship lexicon, prompt, or model changes if nut, dairy, or gluten recall drops.
- Randomly audit auto-approved dishes each week and track silent misses, especially for nuts.
- Feed reviewer corrections and restaurant reports back into the lexicon; track changes by restaurant to spot menu and vocabulary drift.
- Ask restaurants for ingredient declarations and handling information. Menu text alone cannot establish complete ingredients or cross-contact risk.

## Limits

The bundled data is fictional. The rules are intentionally conservative but cannot know every recipe or kitchen practice. Live model calls need provider credentials and were not used for the sample counts. The gold sheet is blank by design, and no evaluation command or metrics are included in this build.
