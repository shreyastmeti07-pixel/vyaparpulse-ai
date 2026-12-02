# VyaparPlus Pro

AI-assisted POS, GST billing, Udhaar/Khata, supplier management, expense/profit tracking, and demand forecasting web app built for Indian small businesses (kirana stores, supermarts, and hotels/cafes).

## Features
- **Shopkeeper-Friendly POS & GST Billing**: Tap products, scan barcodes via camera or manual entry, split CGST/SGST automatically, print receipts, download PDFs, and share bills on WhatsApp.
- **Udhaar / Khata Ledger**: Track customer credit sales, record partial/full payments, view outstanding balances, and send one-tap WhatsApp reminders.
- **Voice POS & Supplier Bill OCR**: Speak billing or restock commands in English, Hindi, or Hinglish; scan wholesale supplier bills from photos with fuzzy catalog matching and low-confidence review.
- **Demand & Expiry Intelligence**: 7-day PyTorch LSTM demand forecasting with honest simple-moving-average fallback and confidence badges, plus batch and expiry alerts.
- **Suppliers, Expenses, Profit & Reports**: Track supplier payables, daily/weekly/monthly net profit, daily closing cash drawer reports, top/slow-moving items, and GSTR-1 style CSV/PDF exports with HSN codes & GSTIN.
- **Roles, Multilingual UI & Offline PWA**: Owner/Cashier quick PIN switch, English/Hindi UI (with extensible Kannada, Tamil, Telugu, Marathi translation files), light/dark theme, and installable offline-capable PWA.

## Architecture Overview
- **Frontend (`index.html`, `static/js/*.js`, `static/i18n/*.json`, `static/sw.js`)**: Mobile-first Tailwind UI with modular vanilla JS (`core.js`, `auth.js`, `pos.js`, `business.js`, `ai.js`), Chart.js visualization, Service Worker offline bill queueing, and a cold-start wake-up indicator.
- **Backend (`main.py`, `routers/*.py`)**: FastAPI application split into `auth`, `pos`, `business`, and `ai` routers, with bcrypt password hashing, sliding-window rate limiting, input validation, CORS, and security headers.
- **AI & Utilities (`lstm_engine.py`, `ai_utils.py`, `pdf_utils.py`)**: PyTorch LSTM demand forecaster (with honest moving-average fallback), Hinglish/English fuzzy catalog matcher, and zero-dependency PDF 1.4 generator.
- **Persistence (`database.py`, `models.py`, `migrations.py`, `seeder.py`)**: SQLAlchemy ORM supporting hosted PostgreSQL (`DATABASE_URL`), Render Persistent Disk (`RENDER_DISK_PATH`), or local SQLite, with idempotent versioned schema migrations.

## Local Setup

1. **Create and activate a virtual environment**
   ```bash
   python -m venv venv
   # Windows PowerShell:
   .\venv\Scripts\Activate.ps1
   # macOS/Linux:
   source venv/bin/activate
   ```

2. **Install dependencies**
   ```bash
   pip install -r requirements.txt
   ```

3. **Configure environment variables** (copy `.env.example` to `.env` or export in shell)
   - `GROQ_API_KEY`: Groq API key for LLM Voice POS, Vision OCR, and Shop Assistant (local fallbacks work for voice/chat if unset).
   - `TWOFACTOR_API_KEY`: 2Factor.in API key for real +91 SMS/Voice OTP during owner registration.
   - `DATABASE_URL`: Optional PostgreSQL URL (e.g., Render Postgres).
   - `RENDER_DISK_PATH`: Optional persistent disk mount path (e.g., `/var/data`) for SQLite persistence.
   - `ALLOWED_ORIGINS`: Comma-separated allowed CORS origins.

4. **Run the server**
   ```bash
   uvicorn main:app --reload --port 8000
   ```
   Open `http://localhost:8000` in your browser.

## Running Tests
```bash
pytest -v
```

## Render Deployment & Keep-Warm
- `render.yaml` configures a persistent disk at `/var/data` (`RENDER_DISK_PATH=/var/data`) and health checks on `/api/health`.
- While the app is open in a browser, it pings `/api/health` every 9 minutes; you can also point a free uptime monitor at `https://<your-app>.onrender.com/api/health` to minimize cold starts.
