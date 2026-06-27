# AI Anthropomorphism Study

This repository contains the materials for the study "How Anthropomorphic Language Impacts Public Perceptions of AI." The study compared responses after participants read packets about large language models and recommendation systems written with either anthropomorphic or non-anthropomorphic language.

The repository includes the full dataset of collected survey pre and post responses, analysis code, and the website used to administer the reading packets and comprehension checks.

## Contents

```text
.
├── data_analysis/
│   ├── analysis.ipynb          # Main analysis notebook
│   ├── analysis_helpers.py     # Shared analysis/helper functions
│   ├── requirements.txt        # Python dependencies for analysis
│   └── survey_data.csv         # Full collected survey dataset used for analysis
└── reading_website/
    ├── backend/                # Flask event logger used by the reading website
    └── frontend/               # Static reading packet pages by condition
```

## Data

The analysis dataset is located at:

```text
data_analysis/survey_data.csv
```

It contains 815 participant response rows. All responses are fully anonymized. The dataset includes demographics, AI familiarity questions, pre-reading responses, post-reading responses, assigned condition, and the `sessionId` used to connect survey responses with reading-session completion codes.

The condition variable is `Version`:

| Version | Reading Condition |
| ---: | --- |
| 1 | Large language model packet, anthropomorphic language |
| 2 | Large language model packet, non-anthropomorphic language |
| 3 | Recommendation system packet, anthropomorphic language |
| 4 | Recommendation system packet, non-anthropomorphic language |
| 5 | Doomsday packet |

## Reproducing the Analysis

The main analysis notebook is:

```text
data_analysis/analysis.ipynb
```

To run the analysis:

```bash
cd data_analysis
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
jupyter notebook analysis.ipynb
```

## Reading Website

The `reading_website/` directory contains the website used during data collection.

### Frontend

Each folder in `reading_website/frontend/` is a separate reading condition:

```text
reading_website/frontend/
├── llm-a/
├── llm-na/
├── rec-a/
├── rec-na/
└── doomsday/
```

Each condition folder contains:

- `index.html` - the reading-test page
- `script.js` - packet text, comprehension questions, session ID generation, and event logging
- `style.css` - page styling

The frontend logs three event types:

- `doneReading` - a participant finished reading an article
- `submitAnswer` - a participant submitted a comprehension answer
- `sessionComplete` - a participant completed the reading packet

At the end of the reading task, the site displays a `sessionId` completion code for participants to enter back into the survey.

### Backend

The backend is a Flask app in:

```text
reading_website/backend/app.py
```

It receives reading-site events and stores them as JSON Lines logs.

Available endpoints:

- `GET /` - health check
- `POST /` - append an event to the log
- `GET /raw-logs` - return raw JSON Lines logs
- `GET /sessions2` - return grouped session summaries by `sessionId`

To run the backend locally:

```bash
cd reading_website/backend
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
LOG_PATH=./logs_local.jsonl python app.py
```

The backend runs at `http://localhost:5001` by default.

To test a frontend page locally, open one of the condition HTML files, for example:

```bash
open ../frontend/llm-a/index.html
```

The frontend scripts currently point to the deployed logging backend:

```js
const API_URL = "https://reading-logger-backend.onrender.com";
```

For local testing, change `API_URL` in the relevant `script.js` file to:

```js
const API_URL = "http://localhost:5001";
```
