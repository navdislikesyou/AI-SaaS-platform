# Performance Analyzer developer checks

Manual checks for the same analytics package used by AXON's background-job
API. These scripts load local CSV data and print diagnostic results; the service
check can generate analysis output. They are not backend pytest tests and do not
involve Ollama or predictive ML.

From `backend/`, activate the virtual environment and install the
[agent dependencies](../../requirements-agents.txt). Supply an authorized
`performance_agent/data/Financials.csv` locally; dataset files are not tracked.
The loader check uses that file directly. The analysis, schema, and service
checks read `Financials_standardized.csv`. Generate it with the included script
when the source CSV has the expected Financials schema:

```bash
python -m performance_agent.create_sample_dataset
python -m performance_agent.checks.check_loader
python -m performance_agent.checks.check_schema
python -m performance_agent.checks.check_service
```

| Check | Component |
| --- | --- |
| `check_loader.py`, `check_schema.py` | Data loading/cleaning and schema detection |
| `check_company_analysis.py`, `check_employee_analysis.py`, `check_department_analysis.py` | Company, employee, and department analyses |
| `check_product_analysis.py`, `check_regional_analysis.py`, `check_customer_analysis.py` | Product, regional, and customer analyses |
| `check_channel_analysis.py`, `check_target_analysis.py`, `check_time_analysis.py` | Channel, target, and time analyses |
| `check_service.py` | Analysis service end to end on the local file |

The browser workflow uploads a dataset and submits its ID to
`POST /api/v1/performance/jobs`; it does not run these scripts or require the
sample CSV. The optional server sample requires a file at the configured
`PERFORMANCE_SAMPLE_DATASET_PATH`. The job store is in process; do not assume
durable or multi-worker job polling. See the
[backend job guide](../../README.md#performance-jobs).

Keep input datasets and generated outputs out of Git. Use the
[backend test suite](../../tests/) for model-free automated coverage of the API
and job wiring.
