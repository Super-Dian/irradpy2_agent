# IrradAgent

IrradAgent provides a natural-language interface to
[**irradpy2**](https://github.com/Super-Dian/irradpy2), the Python
library used for data downloads, clear-sky modeling, clear-sky detection,
irradiance separation, and forecasting. The agent interprets requests and
constructs workflows; **irradpy2 performs the scientific calculations**.

## 1. Install irradpy2 and the agent dependencies

Use Python 3.10 or later. Open a terminal in the project folder containing
`main.py`, then install **irradpy2** and the remaining dependencies:

```bash
python -m pip install "irradpy2==1.1.0"
python -m pip install -r requirements.txt
```

Keep irradpy2 and IrradAgent in the same Python environment. This project is
configured for irradpy2 1.1.0. `irradpy2` is available on
[PyPI](https://pypi.org/project/irradpy2/); its source is at
[github.com/Super-Dian/irradpy2](https://github.com/Super-Dian/irradpy2).

## 2. Configure the API

Create or edit `.env` beside `main.py`, or rename `.env.example` to `.env`.
The program reads `.env`; `.env.example` is only a template.
Use the **official OpenAI API**:

```dotenv
LLM_PROVIDER=openai
LLM_API_KEY=your-openai-api-key
LLM_BASE_URL=https://api.openai.com/v1
LLM_MODEL=gpt-5.4-mini
LLM_TIMEOUT=180
LLM_MAX_OUTPUT_TOKENS=6000
```

Fill `LLM_API_KEY` and use a model available to your account in `LLM_MODEL`;
neither may be empty. Keep the numeric settings above, or omit their lines to
use the code defaults (`60` seconds and `2000` tokens). Do not write
`LLM_TIMEOUT=` or `LLM_MAX_OUTPUT_TOKENS=` with empty values, because startup
will fail. Restart the program after changing `.env`.

**DeepSeek is also supported.** To use its official API, replace the first four
settings above with:

```dotenv
LLM_PROVIDER=openai_compatible
LLM_API_KEY=your-deepseek-api-key
LLM_BASE_URL=https://api.deepseek.com
LLM_MODEL=deepseek-flash
```

`openai_compatible` refers to the API format. Both examples use the providers'
own official services, and each requires its own API key.

## 3. Run the example

```bash
python example.py
```

The example downloads MIDC BMS data for 15 Jan 2025, generates a TJ clear-sky
workflow, and executes it using irradpy2 to calculate results and plot.
MIDC does not require a data-source account.

To change the task, edit the `task` string in `example.py`, for example:

```python
task = "Download MIDC BMS data for 15 Jan 2025. Run TJ and plot."
```

## 4. Submit your own requests

Start an interactive session:

```bash
python main.py
```

Enter a request such as `Download MIDC BMS data for 15 Jan 2025.`
Type `exit` or `quit` to stop.

Or submit one request and display the generated code:

```bash
python main.py --text "Download MIDC BMS data for 15 Jan 2025. Run TJ and plot." --show-code
```

**`main.py` downloads data and saves analysis scripts; it does not execute the
analysis scripts.** Run the generated Python file at the path printed in the
result, replacing the placeholder below with its actual filename:

```bash
python "outputs/<generated_workflow>.py"
```

`example.py` includes this execution step automatically.

## Outputs and data-source credentials

Downloaded data, generated scripts, and `workspace.json` are saved in
`outputs/`. The directory is created automatically. Clearing it also removes
the previous-download history.

Fill only the credentials for the data sources you actually use. Unused
credential fields may be empty or omitted:

| Data source | Settings in `.env` |
|---|---|
| BSRN | `BSRN_USERNAME`, `BSRN_PASSWORD` |
| MERRA-2 | `EARTHDATA_USERNAME` / `EARTHDATA_PASSWORD`, or `MERRA2_USERNAME` / `MERRA2_PASSWORD` |
| ERA5 | `ERA5_API_URL`, `ERA5_API_KEY` |
| CAMS | `CAMS_API_URL`, `CAMS_API_KEY` |
| MIDC, SOLRAD, SRML, SURFRAD | No data-source credentials |

For BSRN-only downloads, fill the LLM API settings and the BSRN pair; other
accounts are not required. Some downstream models need additional atmospheric
inputs. Provide those data locally or configure their source; requesting
automatic MERRA-2 downloads also requires MERRA-2 credentials.

The output-path defaults normally need no changes. Keep `.env` private;
use `.env.example` as the shareable template.

## Documentation

Module and function documentation lives in the source docstrings. Use
Python's `help()` to inspect any agent module or function:

```python
from agents import Irradpy2Agent

help(Irradpy2Agent)
```
