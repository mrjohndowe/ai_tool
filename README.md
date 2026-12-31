# AI Tool

An integrated, local-first business and product-planning workspace by Dowe Technologies LLC. Both the desktop application and browser companion use one SQLite database. No packages, API subscriptions or internet access are required.

## Start on Windows

Double-click `launch-desktop.bat` for the desktop application or `launch-web.bat` for the browser server. You can also run the following commands manually.

```powershell
Set-Location 'J:\.gitClones\ai_tool'
python app.py

```

Click **Open web companion** inside the desktop application, or independently launch the local web server:

```powershell
python web.py

```

Open `http://127.0.0.1:8765/` in your browser. Use `--db PATH` with either program to select a different SQLite database; the default is `data/workspace.sqlite3`. Both programs must use the same database path to share records. The web server is intentionally bound to loopback only; it is not designed for public hosting or remote multi-user authentication. External websites can be saved as a shortcut, not automatically synchronized.

## Modules

### Ask AI — free-form input

The desktop and browser now open in **Ask AI**. Enter a question, calculation, or data and select **Get answer**. Answers are saved in the shared workspace. Optionally attach a saved record by ID.

To populate a structured software module instead, enter information, select a destination (or Auto), and click **Fill software form from input**. The assistant opens the matching form and populates known fields. Missing data is flagged and left blank; review and complete the draft before saving. This deliberately does not automatically create invoices, write records, or run website health checks. Free-form extraction uses the selected AI model; offline supports simple calculation/comparison phrases and explicit `field: value` lines for a selected module.

- **Auto:** answers recognized numerical questions locally, and uses Ollama for general questions. No external API requests.
- **Offline:** supports arithmetic, percentages, comparison, cost totals, numerical summaries and displaying a linked record without a model or internet.
- **Ollama:** install/start Ollama on this computer and download a model (e.g. `ollama pull qwen3:8b`). Leave the model field blank to discover an installed model or specify its name. The app connects to `http://127.0.0.1:11434`.
- **OpenAI:** optional, explicit cloud mode. Requires your own `OPENAI_API_KEY` environment variable; API usage is billed separately. The input and explicitly linked record are sent to the API. You can select a model in the app or set `OPENAI_MODEL`. Keys are not stored in the database.

Example inputs: `What is 15% of 240?`, `Compare 120 to 160`, `3 hours at $45`, `Analyze numbers: 10, 20, 30`, or `How do I build a booking website?` (the last requires a model). General answers do not browse the internet and can contain mistakes; verify important details.

### Structured modules

- Data records: save source references and notes, import CSV (`title,notes,source`), and connect any entry to an existing record by ID.
- Calculator: addition, subtraction, multiplication, division and percentage of a number.
- Comparison: absolute difference and percentage change from baseline.
- Scenario planner: low/base/high volume assumptions, revenue, cost, profit and break-even units.
- Product build plan: requirements, resources, constraints, staged implementation and acceptance checklist. Plans are structured templates, not AI-generated engineering advice.
- Quotes, invoices and statements: itemized USD amounts, sales tax, payment and balance, printable browser view and downloadable text.
- Website readiness: one bounded HTTP HEAD check against an explicit local loopback IP and port. No redirects, proxies, concurrent traffic or public targets. This is a health check and defensive checklist, not a DDoS generator or a capacity benchmark.

Select a saved record to view its details (double-click on desktop). Refresh either interface to see new records created in the other. Export records individually as text. Save your database backup in a secure location with both applications closed. The local database contains business data in plaintext.

## Tests

```powershell
python -m unittest discover -v
python -m compileall -q app.py core.py web.py

```
