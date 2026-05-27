# TicketLens 🔍
> Turn tickets into insights — AI-powered account support reporting for Redis TAMs & CSEs

## Stack
- **Backend**: Python 3.10+ / Flask
- **Frontend**: Vanilla HTML, CSS, JavaScript
- **Data + AI**: Glean (searches Zendesk + runs AI summaries via Glean Chat)

---

## Setup

### 1. Activate virtual environment
```bash
source .venv/bin/activate        # Mac/Linux
.venv\Scripts\activate           # Windows
```

### 2. Install dependencies
```bash
pip install httpx                # needed for get_token.py
cd backend && pip install -r requirements.txt
```

### 3. Create your .env
```bash
cp .env.example .env
```

### 4. Get your Glean token
Glean uses OAuth — no static API key needed. Run this from the project root:
```bash
python get_token.py
```
- Your browser opens → log in with Okta
- Token is automatically written to your `.env` file
- **Token expires in ~1 hour** — re-run `get_token.py` when it does

### 5. Run the app
```bash
cd backend
python app.py
# App runs at http://localhost:5000
```

---

## Token expiry
When your token expires the app will show:
> ⚠️ Glean token expired. Run `python get_token.py` then restart the app.

Just re-run `get_token.py` from the project root — it automatically updates `.env`.
Then restart `python app.py`.

---

## Project structure
```
ticketlens/
├── get_token.py             ← Run this to get your Glean OAuth token
├── backend/
│   ├── app.py               ← Flask app — all Glean API calls
│   └── requirements.txt
├── frontend/
│   ├── templates/index.html
│   └── static/
│       ├── css/style.css
│       ├── js/app.js
│       ├── fonts/
│       └── redis-icon.png
├── .env.example
└── README.md
```

---

## API endpoints
| Method | Route | Description |
|--------|-------|-------------|
| GET | `/` | Main app UI |
| GET | `/api/accounts` | Account list from Glean |
| POST | `/api/generate-report` | Full report via Glean search + chat |
| POST | `/api/ticket-details` | AI-enriched ticket table |
| GET | `/api/health` | Health + token status check |

---

## Roadmap
- **v2 (current)**: Glean-powered, volume & aging, resolution progress, AI themes, ticket detail table, Excel export
- **v3**: SLA risk flagging, Jira integration, AI recommended actions, Slack delivery
