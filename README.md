# IrradAgent

IrradAgent turns natural-language requests into solar irradiance workflows. It can download observations, model clear-sky irradiance, detect clear-sky periods, separate irradiance into its direct and diffuse components, and generate forecasts. It uses [irradpy2](https://pypi.org/project/irradpy2/) for the scientific calculations.

## 1. Install

IrradAgent requires Python 3.10 or later. Open a terminal in the folder containing `main.py`, activate your Python environment, and run the commands below. The last command should report `Version: 1.2.1`.

```powershell
python --version
python -m pip install -r requirements.txt
python -m pip show irradpy2
```

## 2. Configure `.env`

On first setup, copy `.env.example` to `.env` beside `main.py`. Run the PowerShell command below on Windows, or use `cp .env.example .env` on macOS or Linux. If you already have a `.env` file, open it and edit the relevant values.

```powershell
Copy-Item .env.example .env
```

Choose the settings for your LLM provider and replace the API key placeholder with your own key. Keep one `NAME=value` entry per line and set `LLM_MODEL` to a model ID available to your account.

For **OpenAI**, enter the key from your OpenAI project. The example uses `gpt-5.4-mini`. Leaving `LLM_BASE_URL` empty also selects the default OpenAI endpoint. [OpenAI API keys](https://platform.openai.com/api-keys)

```dotenv
LLM_PROVIDER=openai
LLM_API_KEY=replace-with-your-openai-api-key
LLM_MODEL=gpt-5.4-mini
LLM_BASE_URL=https://api.openai.com/v1
```

For **DeepSeek or another OpenAI-compatible service**, set `LLM_PROVIDER=openai_compatible` and use your provider's API key, model ID, and base URL. The block below shows the DeepSeek settings. For either provider, you can keep the template settings of `LLM_TIMEOUT=180` seconds and `LLM_MAX_OUTPUT_TOKENS=6000` per request. [DeepSeek API keys](https://platform.deepseek.com/api_keys)

```dotenv
LLM_PROVIDER=openai_compatible
LLM_API_KEY=replace-with-your-deepseek-api-key
LLM_MODEL=deepseek-flash
LLM_BASE_URL=https://api.deepseek.com
```

Fill in data-source credentials when your workflow needs them. For MERRA-2 downloads, including automatic retrieval of missing inputs, enter your Earthdata username and password as shown below. Use the fields in the table for BSRN, ERA5, and CAMS. Keep your actual keys and passwords in your local `.env`. [NASA Earthdata Login](https://urs.earthdata.nasa.gov/)

```dotenv
MERRA2_USERNAME=replace-with-your-earthdata-username
MERRA2_PASSWORD="replace-with-your-earthdata-password"
```

| Data source | `.env` fields | Values |
| --- | --- | --- |
| BSRN | `BSRN_USERNAME`, `BSRN_PASSWORD` | Your BSRN login. |
| ERA5 | `ERA5_API_URL`, `ERA5_API_KEY` | The API URL and personal access token from your CDS account. [CDS API setup](https://cds.climate.copernicus.eu/en/how-to-api) |
| CAMS | `CAMS_API_URL`, `CAMS_API_KEY` | The API URL and personal access token from your ADS account. [ADS API setup](https://ads.atmosphere.copernicus.eu/how-to-api) |

## 3. Run

Start IrradAgent in the same Python environment you used for installation.

```powershell
python main.py
```

At the prompt, enter a request in plain language. The example below uses public observations from the MIDC BMS station, so you only need to fill in the LLM settings in `.env` to try it.

> Download MIDC BMS data for 15 Jan 2025. Run TJ and plot.

IrradAgent saves and runs the generated analysis script by default. Start it with `python main.py --generate-only` to prepare the data and save the script for manual execution. Add `--show-code` to print the generated script in the terminal, and type `exit` to close the session. Downloaded files and generated scripts go in `outputs/` by default, and forecasts are saved as CSV.
