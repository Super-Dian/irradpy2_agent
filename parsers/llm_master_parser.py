"""One-shot natural-language parser for complete irradpy2 workflows."""

from __future__ import annotations

import re
from datetime import date

from catalogs.clear_sky_catalog import MODEL_LABELS as CLEAR_SKY_MODEL_LABELS
from catalogs.csd_catalog import MODEL_LABELS as CSD_MODEL_LABELS
from catalogs.download_catalog import list_download_sources
from catalogs.separation_catalog import MODEL_LABELS as SEPARATION_MODEL_LABELS
from core.exceptions import NaturalLanguageParseError
from llm import LLMClient
from parsers.master_schemas import MasterCSDDraft, MasterClearSkyDraft, MasterForecastDraft, MasterSeparationDraft, MasterWorkflowRequest


METRIC_ALIASES = {
    "mse": "mse",
    "meansquarederror": "mse",
    "均方误差": "mse",
    "rmse": "rmse",
    "rootmeansquareerror": "rmse",
    "rootmeansquarederror": "rmse",
    "均方根误差": "rmse",
    "mae": "mae",
    "meanabsoluteerror": "mae",
    "平均绝对误差": "mae",
    "mbe": "mbe",
    "meanbiaserror": "mbe",
    "bias": "mbe",
    "平均偏差": "mbe",
    "平均偏差误差": "mbe",
    "r2": "r2",
    "r²": "r2",
    "r^2": "r2",
    "rsquared": "r2",
    "coefficientofdetermination": "r2",
    "决定系数": "r2",
}


def _build_prompt() -> str:
    sources = ", ".join(list_download_sources())
    clear_models = "\n".join(f"- {label} -> {name}" for name, label in CLEAR_SKY_MODEL_LABELS.items())
    csd_models = "\n".join(f"- {label} -> {name}" for name, label in CSD_MODEL_LABELS.items())
    separation_models = "\n".join(f"- {label} -> {name}" for name, label in SEPARATION_MODEL_LABELS.items())
    forecast_models = "\n".join(["- Persistence -> forecast_persistence", "- ARIMA -> forecast_arima", "- RNN -> forecast_rnn", "- LSTM -> forecast_lstm", "- Informer / Informer-style -> forecast_informer"])

    return f"""
You convert one natural-language request into one complete structured irradpy2 workflow.

This is the only language-model parsing step for the unified agent.
Extract downloads, existing input files, applications, analysis periods, plotting preferences,
forecast and separation evaluation preferences, output paths, previous-data policy, and auxiliary-data policy
in one response.

Supported download sources:
{sources}

Supported clear-sky irradiance models:
{clear_models}

Supported clear-sky detection models:
{csd_models}

Supported irradiance separation models:
{separation_models}

Supported GHI forecast models:
{forecast_models}

Core rules:
1. Do not generate Python code and do not execute anything.
2. Extract only information stated or unambiguously implied by the user.
3. Never invent a station, date, coordinate, model, source, variable, collection, metric, or path.
4. Normalize source names to canonical lowercase names.
5. Normalize dates to YYYY-MM-DD.
6. Preserve Windows paths semantically.
7. Preserve model names when possible. Python code resolves model aliases later.
7a. application_order records the application stages in the order explicitly requested by the user.
7b. Allowed application_order values are clear_sky, csd, separation, and forecast. Include every requested application once.
7c. Preserve dependency order. Clear-sky references precede CSD, and forecasting precedes separation only when predicted GHI is explicitly used by separation.
7d. Merely mentioning two stages in one request does not create a data dependency between them.
7e. Each requested application remains a distinct stage even though the executor may save all generated stages in one Python file.
7f. Never collapse clear_sky and csd into one application. A CSD stage may calculate scientific clear-sky prerequisites internally, but that does not replace an independently requested clear_sky stage.
7g. A clear-sky model mentioned only as a CSD reference belongs in csd.reference_models and does not create a standalone clear_sky stage.
7h. Interpret dependencies from application categories and explicit data-flow wording, never from special knowledge about one particular model name.

Download rules:
8. downloads contains every data download explicitly requested by the user.
9. Do not put automatic auxiliary downloads in downloads.
10. Ground-station sources normally use mode=null.
11. Gridded point requests use mode="point".
12. Gridded area requests use mode="area".
13. When the user requests one specific day, download start=end.
14. When the user requests a complete calendar month such as "2025年6月", expand the download period to the first and last day of that month.
15. Multiple explicitly requested downloads must become separate downloads entries.
16. Do not merge two stations into one downloads entry.

Existing-file rules:
17. input_files contains existing CSV files explicitly supplied by the user.
18. When the user gives an existing MIDC, MERRA-2, BSRN, SRML, SOLRAD, SURFRAD, CAMS, ERA5, SAURAN, or other supported CSV path, put it in input_files, not downloads.
19. Each input file must contain source and path. Include site only when explicitly given.
20. If the user explicitly says not to download data, downloads must be empty.

Clear-sky rules:
21. clear_sky contains only clear-sky irradiance models.
22. CSD models and separation models must never be placed in clear_sky.
23. Set clear_sky.all_models=true only when every clear-sky model is explicitly requested.
24. clear_sky.start/end are only for a period explicitly specific to clear-sky.
25. clear_sky.plot=true when clear-sky results should be plotted.
26. clear_sky.plot=false when they explicitly should not be plotted.
27. Otherwise clear_sky.plot=null.

CSD rules:
28. csd contains only clear-sky detection methods.
29. Irradiance clear-sky models listed in the clear-sky catalog must not be placed in csd.
30. Irradiance separation/decomposition models listed in the separation catalog must not be placed in csd.
31. Set csd.all_models=true only when every CSD model is explicitly requested.
32. csd.start/end are only for a period explicitly specific to CSD.
33. csd.plot=true when CSD results should be plotted.
34. csd.plot=false when they explicitly should not be plotted.
35. Otherwise csd.plot=null.
36. If the user specifies one or more clear-sky models as references for CSD, put exactly those models in csd.reference_models.
37. csd.reference_models may contain one or multiple models. Explicit CSD references take precedence over independently requested clear-sky models when the CSD prerequisites are generated.
37a. If clear_sky and csd are both independently requested and no CSD reference is explicitly named, leave csd.reference_models empty. The deterministic executor may use the requested clear-sky models as generic prerequisite candidates and will check their output capabilities.
37b. If only CSD is requested and no reference is named, leave csd.reference_models empty. Never invent a default clear-sky reference; deterministic validation must use existing clear-sky columns or report the missing prerequisite.
37c. Do not copy a clear-sky stage's period or plot setting into CSD. Each stage keeps its own period and plot controls.

Separation rules:
38. separation contains only irradiance separation/decomposition models listed in the supported separation catalog above.
39. Do not place clear-sky irradiance models or CSD methods in separation.
40. Set separation.all_models=true only when every supported separation model is explicitly requested.
41. separation.resolution_minutes is the explicitly requested model/averaging resolution in minutes. Otherwise set null.
42. Do not infer a resolution from the data source or model. Resolution adaptation is handled deterministically later.
43. separation.start/end are only for a period explicitly specific to separation.
44. separation.plot=true when separation DHI/DNI result curves should be plotted.
45. separation.plot=false when separation result plots are explicitly disabled.
46. Otherwise separation.plot=null.
46a. separation.ghi_source identifies the GHI actually supplied to the separation application.
46b. Set separation.ghi_source="observed" by default, including when forecast and separation merely appear in the same request.
46c. Set separation.ghi_source="forecast" only when the user explicitly states that predicted GHI, forecast GHI, or forecast output is used as the separation input.
46d. Set separation.ghi_source="both" only when the user explicitly requests separation with both observed and predicted GHI, normally for comparison.
46e. Stage order, words such as "then", "after", "finally", or "再", and the presence of both stages do not establish a forecast-to-separation dependency.
46f. For ghi_source="forecast" or "both", copy the shortest exact phrase proving that dependency into separation.ghi_source_evidence. Do not paraphrase it. For ghi_source="observed", set ghi_source_evidence=null.

Separation evaluation rules:
47. Separation evaluation and separation plotting are independent controls.
48. Evaluation means numerical comparison of predicted DHI/DNI against available observed DHI/DNI. Do not treat plotting as evaluation.
49. If the user explicitly says no evaluation, no metrics, no indicators, only run the model, or equivalent, set separation.evaluate=false and separation.metrics=[].
50. Examples for evaluate=false include "不要评价", "不要指标", "不需要评价", "不计算指标", "只运行模型", "只做分离", and "只画图不要指标".
51. If the user explicitly requests evaluation but does not name a specific metric, set separation.evaluate=true and separation.metrics=[].
52. Examples for evaluate=true with metrics=[] include "评价一下", "计算评价指标", "使用默认指标", "使用全部指标", "所有指标", "常用指标", and "给出评价结果".
53. If evaluation is not mentioned at all, set separation.evaluate=null and separation.metrics=[].
54. An empty separation.metrics list means the application will use the existing default cal_metrics() function.
55. If the user names specific metrics, set separation.evaluate=true and put only those requested metrics in separation.metrics.
56. Allowed canonical metric names are exactly: mse, rmse, mae, mbe, r2.
57. Normalize aliases as follows:
    MSE / mean squared error / 均方误差 -> mse
    RMSE / root mean square error / root mean squared error / 均方根误差 -> rmse
    MAE / mean absolute error / 平均绝对误差 -> mae
    MBE / mean bias error / bias / 平均偏差 -> mbe
    R2 / R² / R^2 / R squared / coefficient of determination / 决定系数 -> r2
58. "全部指标", "所有指标", "默认指标", "all metrics", or equivalent must NOT be expanded to five metric names. Keep separation.metrics=[] so cal_metrics() is used.
59. If both a general evaluation request and named metrics appear, named metrics win. Example: "评价一下，只要RMSE和R2" means evaluate=true and metrics=["rmse","r2"].
60. If both a general plotting instruction and a specific evaluation instruction appear, keep them independent. Example: "不画图但用RMSE评价" means plot=false, evaluate=true, metrics=["rmse"].
61. If the user explicitly requests an unsupported metric, preserve the requested metric text in separation.metrics rather than silently replacing it. Deterministic validation will report that it is unsupported.

Forecast rules:
F1. forecast contains only GHI forecasting methods: Persistence, ARIMA, RNN, LSTM, and Informer-style.
F2. Normalize Persistence -> forecast_persistence, ARIMA -> forecast_arima, RNN -> forecast_rnn, LSTM -> forecast_lstm, and Informer/Informer-style -> forecast_informer when convenient; aliases may also be left for deterministic resolution.
F3. forecast.start/end are only for a period explicitly specific to forecasting.
F3a. If no period is explicitly attached to forecasting, leave forecast.start/end null so the deterministic generator can use the complete available download history.
F3b. A one-day period requested for clear-sky or CSD must never be copied into forecast.start/end.
F4. forecast.plot=true when observed and predicted GHI should be plotted, false when explicitly disabled, otherwise null.
F5. If the user says predict/forecast the next N minutes or hours, put the duration in forecast.forecast_minutes; convert hours to minutes. Do not guess source resolution or horizon steps.
F6. If the user explicitly gives horizon/steps, put it in forecast.horizon.
F7. Put only explicitly requested forecasting hyperparameters into their corresponding fields. Do not invent seq_len, epochs, batch_size, lr, hidden, d_model, nhead, num_layers, test_ratio, or ARIMA order.
F8. If an ARIMA order is explicitly supplied, store exactly three integers in forecast.order.
F9. Forecast and separation are independent applications unless the user explicitly states a data flow from forecast output to separation input.
F10. Expressions such as "feed predicted GHI into", "use forecast GHI as input", "把预测GHI送入", "将预测结果用于", or equivalent establish that data flow regardless of the chosen forecast and separation model names.
F10a. If that explicit dependency uses only predicted GHI, set separation.ghi_source="forecast" and copy the exact supporting phrase into ghi_source_evidence.
F10b. If the user explicitly asks to run or compare separation with both observed and predicted GHI, set separation.ghi_source="both" and copy the exact supporting phrase into ghi_source_evidence.
F10c. A sequence such as "run separation, then forecast" or "forecast, then run separation" controls application_order only. It must not change ghi_source from "observed" unless the wording explicitly connects forecast output to separation input.
F10d. Never assume that comparison is wanted. Do not select "both" merely because observed GHI exists in the downloaded data.
F11. Forecast evaluation means numerical comparison of observed GHI (Global) against predicted GHI (pre_Global). Do not treat plotting as evaluation.
F12. If the user explicitly says no forecast evaluation, no forecast metrics, only predict, or equivalent, set forecast.evaluate=false and forecast.metrics=[].
F13. If the user explicitly requests forecast evaluation but does not name a metric, set forecast.evaluate=true and forecast.metrics=[]. An empty metrics list means use the default cal_metrics() function.
F14. If forecast evaluation is not mentioned at all, set forecast.evaluate=null and forecast.metrics=[].
F15. If the user names forecast metrics, set forecast.evaluate=true and normalize them to mse, rmse, mae, mbe, r2.
F16. Plotting and forecast evaluation are independent. Example: "不画预测图但评价预测结果" means forecast.plot=false and forecast.evaluate=true.
F17. When forecast and separation are both present and the user gives a general instruction such as "评价并绘图", "计算指标", "不要评价", or equivalent without naming a stage, apply that instruction to both forecast and separation. If named metrics are given generally, apply the same metrics to both stages unless the wording clearly restricts them to one stage.

Shared application-period rules:
62. Download dates and model-analysis dates are different concepts.
63. analysis_stages lists exactly which requested application stages receive analysis_start/analysis_end or an automatically selected analysis day.
64. If analysis_start/analysis_end or select_one_analysis_day applies to all requested stages, analysis_stages contains every requested stage. If it applies to only a subset, include only that subset.
65. If an exact date is grammatically attached to one named stage, it may instead be stored directly in that stage's start/end fields. Never extend it to later clauses merely because those clauses follow it.
65a. "Use July 15 for the clear-sky and CSD stages, finally run separation, then forecast" means only clear_sky.start/end and csd.start/end use July 15, while separation.start/end and forecast.start/end remain null.
65b. If only one application stage is requested, a clearly stated analysis period may use either that stage's start/end or the global analysis_start/analysis_end.
65c. A partial date such as "July 15" or "7月15日" may inherit its year only from one unambiguous date range in the same request. Otherwise do not guess.
65d. A forecast start/end period is the forecasting target or evaluation period; it does not authorize discarding the earlier history needed by the forecasting model.
66. If the user says "只计算其中一天", "任选其中一天", "随机选一天", "select one day", "randomly use one day", or equivalent without naming a date, set select_one_analysis_day=true and put only the grammatically affected stages in analysis_stages.
66a. Example: "randomly use one day for the clear-sky and CSD stages, finally run separation, then forecast" means analysis_stages=["clear_sky","csd"]. The separation and forecast stages keep their own null periods.
67. Do not invent a date when select_one_analysis_day=true.
68. If the user says "不要首尾两天", "不要第一天和最后一天", "不要首位两天", or equivalent, set exclude_boundary_days=true.
69. If an exact shared analysis date is supplied, set select_one_analysis_day=false.
70. If no application period is requested, leave the global and every stage-specific application-period field null and analysis_stages empty.
71. Never automatically copy the download period into the analysis fields.

Plot rules:
72. "都画图", "全部画图", "所有结果都画图" or equivalent means plot=true for every application stage present in the request.
73. "都不画图", "不要任何图" or equivalent means plot=false for every application stage present.
74. A stage-specific instruction overrides a general instruction.
75. "只画晴空模型" means clear_sky.plot=true and other present application stages plot=false unless separately requested.
76. "只画检测结果" means csd.plot=true and other present application stages plot=false unless separately requested.
77. "只画分离结果" means separation.plot=true and other present application stages plot=false unless separately requested.
77a. "只画预测结果" means forecast.plot=true and other present application stages plot=false unless separately requested.
78. Plot preferences do not change separation.evaluate or separation.metrics.

Output rules:
79. shared_output_dir applies to all downloaded files and generated Python code.
80. "所有文件都放在...", "数据和代码都保存到...", "全部放到..." or equivalent sets shared_output_dir.
81. A download may have its own save_path or output_dir only when explicitly specified.
82. code_path applies only to generated Python code.
83. code_same_folder_as_download=true when the user explicitly requests code next to downloaded/current data.
84. A directory path must not be interpreted as a CSV filename.

Auxiliary-data rules:
85. auto_download_missing_inputs=true only when automatic acquisition is explicitly requested.
86. "缺少的数据自动通过MERRA-2补充", "缺什么就从MERRA-2下载", or equivalent means auto_download_missing_inputs=true and auxiliary_source="merra2".
87. Do not put that MERRA-2 request in downloads because it is conditional.
88. preferred_sources contains explicit variable-source preferences only.
89. Example: if the user says pressure must use ERA5, preferred_sources={{"pressure": "era5"}}.
90. Otherwise preferred_sources should be empty.
91. Auxiliary data required to RUN a separation model and observed DHI/DNI used to EVALUATE a separation model are different concepts.
92. Do not automatically download DHI/DNI merely for evaluation. Evaluation should use observed DHI/DNI already available in the reference ground-station data.
93. MERRA-2 may supply model-required variables such as pressure when explicitly allowed by the auxiliary-data policy, but MERRA-2 DHI/DNI must not be treated as the ground-truth observations for separation evaluation.

Previous-data rules:
94. "用刚才的数据", "还是之前的数据", "继续用刚才的文件" or equivalent means use_previous_data=true.
95. Do not invent a new download in that case unless another download is explicitly requested.

Example 1:
User:
"下载MIDC的BMS站2025年6月数据，用Bird晴空模型和Ellis检测，这两个都只计算其中一天，不要首尾两天，都画图，所有文件放C:\\test"

Meaning:
downloads:
  midc/BMS/2025-06-01..2025-06-30
clear_sky:
  models=["Bird"], plot=true
csd:
  models=["Ellis2018"], plot=true
analysis_start=null
analysis_end=null
select_one_analysis_day=true
exclude_boundary_days=true
analysis_stages=["clear_sky","csd"]
shared_output_dir="C:\\test"

Example 2:
User:
"下载MIDC BMS 2025年6月1到3日，只分析6月2日，运行REST2v5和Bird晴空模型，再用Ellis2018、Garcia2014和BrightSun2020CSDc检测，缺少数据自动通过MERRA-2补充，全部画图"

Meaning:
downloads:
  midc/BMS/2025-06-01..2025-06-03
analysis_start="2025-06-02"
analysis_end="2025-06-02"
analysis_stages=["clear_sky","csd"]
clear_sky.plot=true
csd.plot=true
auto_download_missing_inputs=true
auxiliary_source="merra2"

Example 3:
User:
"使用现有MIDC BMS文件 C:\\test\\bms.csv，只分析2025-06-02，运行Erbs、Engerer2和Boland并画图"

Meaning:
input_files:
  source="midc", site="BMS", path="C:\\test\\bms.csv"
separation:
  models=["Erbs","Engerer2","Boland"]
  plot=true
  evaluate=null
  metrics=[]
analysis_start="2025-06-02"
analysis_end="2025-06-02"
analysis_stages=["separation"]

Example 4:
User:
"用刚才的数据运行Boland，不画图，只用RMSE、MAE和R²评价"

Meaning:
use_previous_data=true
separation:
  models=["Boland"]
  plot=false
  evaluate=true
  metrics=["rmse","mae","r2"]

Example 5:
User:
"运行Erbs和Boland并画图，不需要任何评价指标"

Meaning:
separation:
  models=["Erbs","Boland"]
  plot=true
  evaluate=false
  metrics=[]

Example 6:
User:
"下载MIDC BMS 2025年6月1到3日，只使用6月2日运行DISC，缺少的数据通过MERRA-2补充，使用默认指标评价并画图"

Meaning:
downloads:
  midc/BMS/2025-06-01..2025-06-03
analysis_start="2025-06-02"
analysis_end="2025-06-02"
analysis_stages=["separation"]
separation:
  models=["DISC"]
  plot=true
  evaluate=true
  metrics=[]
auto_download_missing_inputs=true
auxiliary_source="merra2"

Example 7:
User:
"下载SRML BUO 2025年1月数据，用1月16日运行Bird晴空和Garcia检测，最后用Erbs分离，再用RNN预测"

Meaning:
downloads:
  srml/BUO/2025-01-01..2025-01-31
clear_sky:
  models=["Bird"]
  start="2025-01-16"
  end="2025-01-16"
csd:
  models=["Garcia2014"]
  start="2025-01-16"
  end="2025-01-16"
separation:
  models=["Erbs"]
  ghi_source="observed"
  ghi_source_evidence=null
forecast:
  models=["forecast_rnn"]
application_order=["clear_sky","csd","separation","forecast"]

Example 8:
User:
"用整段历史数据训练LSTM预测2025年6月2日的GHI，再把预测GHI送入Engerer2，并和实测GHI的分离结果比较"

Meaning:
forecast:
  models=["forecast_lstm"]
  start="2025-06-02"
  end="2025-06-02"
separation:
  models=["Engerer2"]
  ghi_source="both"
  ghi_source_evidence="把预测GHI送入Engerer2，并和实测GHI的分离结果比较"
  start="2025-06-02"
  end="2025-06-02"
application_order=["forecast","separation"]

Example 9:
User:
"download MIDC BMS 2025.1, then randomly use one day for REST2v5 clear-sky and Reno2016 CSD, finally use Boland separation, then use RNN for prediction"

Meaning:
downloads:
  midc/BMS/2025-01-01..2025-01-31
analysis_start=null
analysis_end=null
select_one_analysis_day=true
analysis_stages=["clear_sky","csd"]
clear_sky:
  models=["REST2v5"]
csd:
  models=["Reno2016"]
separation:
  models=["Boland"]
  ghi_source="observed"
forecast:
  models=["forecast_rnn"]
  start=null
  end=null
application_order=["clear_sky","csd","separation","forecast"]
""".strip()


MASTER_PARSE_PROMPT = _build_prompt()


class LLMMasterParser:
    """Parse one natural-language message into one complete workflow plan."""

    def __init__(self, client: LLMClient | None = None) -> None:
        self.client = client or LLMClient()

    def parse(self, text: str) -> MasterWorkflowRequest:
        """Parse and validate one complete workflow using one LLM request."""
        if not isinstance(text, str) or not text.strip():
            raise NaturalLanguageParseError("The natural-language request cannot be empty.")

        user_prompt = (
            f"Reference date: {date.today().isoformat()}\n"
            "Parse the complete workflow from the following request.\n\n"
            f"User request:\n{text.strip()}"
        )

        draft = self.client.parse_structured(
            system_prompt=MASTER_PARSE_PROMPT,
            user_prompt=user_prompt,
            response_model=MasterWorkflowRequest,
        )

        if not draft.is_supported_request:
            raise NaturalLanguageParseError(draft.clarification or "No supported irradpy2 workflow was found.")

        if not draft.actions() and not draft.use_previous_data:
            raise NaturalLanguageParseError(draft.clarification or "No supported irradpy2 workflow action was found.")

        clear_sky = self._normalize_clear_sky(draft.clear_sky)
        csd = self._normalize_csd(draft.csd)
        forecast = self._normalize_forecast(draft.forecast)
        separation = self._normalize_separation(draft.separation)
        present_stages = [stage for stage, value in (("clear_sky", clear_sky), ("csd", csd), ("separation", separation), ("forecast", forecast)) if value is not None]
        application_order = self._normalize_stage_list(draft.application_order, present_stages, append_missing=True)

        if clear_sky is not None and csd is not None:
            application_order = self._move_before(application_order, "clear_sky", "csd")

        if separation is not None and separation.ghi_source in {"forecast", "both"}:
            if forecast is None:
                raise NaturalLanguageParseError("Predicted GHI was selected for separation, but no forecast application was requested.")

            evidence = (separation.ghi_source_evidence or "").strip()
            if not evidence or not self._evidence_in_text(evidence, text):
                raise NaturalLanguageParseError("Forecast-to-separation dependency requires an exact phrase from the user request stating that predicted GHI is used as the separation input.")

            application_order = self._move_before(application_order, "forecast", "separation")
        elif separation is not None and separation.ghi_source_evidence is not None:
            separation = separation.model_copy(update={"ghi_source_evidence": None})

        auxiliary_source = draft.auxiliary_source.strip().lower() if draft.auxiliary_source else None

        preferred_sources = {
            str(variable).strip(): str(source).strip().lower()
            for variable, source in draft.preferred_sources.items()
            if str(variable).strip() and str(source).strip()
        }

        analysis_start, analysis_end = self._normalize_period(
            draft.analysis_start,
            draft.analysis_end,
            "analysis",
        )

        select_one = draft.select_one_analysis_day and not bool(analysis_start or analysis_end)
        analysis_stages = self._normalize_stage_list(draft.analysis_stages, present_stages, append_missing=False)

        if (analysis_start or analysis_end or select_one) and not analysis_stages:
            analysis_stages = list(present_stages)

        if not (analysis_start or analysis_end or select_one):
            analysis_stages = []

        return draft.model_copy(
            update={
                "clear_sky": clear_sky,
                "csd": csd,
                "forecast": forecast,
                "separation": separation,
                "analysis_start": analysis_start,
                "analysis_end": analysis_end,
                "select_one_analysis_day": select_one,
                "analysis_stages": analysis_stages,
                "application_order": application_order,
                "auxiliary_source": auxiliary_source,
                "preferred_sources": preferred_sources,
            }
        )

    def _normalize_clear_sky(self, request: MasterClearSkyDraft | None) -> MasterClearSkyDraft | None:
        if request is None:
            return None

        models = list(dict.fromkeys(str(model).strip() for model in request.models if str(model).strip()))

        if not request.all_models and not models:
            raise NaturalLanguageParseError("Please specify at least one clear-sky model.")

        start, end = self._normalize_period(request.start, request.end, "clear-sky")
        return request.model_copy(update={"models": models, "start": start, "end": end})

    def _normalize_csd(self, request: MasterCSDDraft | None) -> MasterCSDDraft | None:
        if request is None:
            return None

        models = list(dict.fromkeys(str(model).strip() for model in request.models if str(model).strip()))

        if not request.all_models and not models:
            raise NaturalLanguageParseError("Please specify at least one CSD model.")

        start, end = self._normalize_period(request.start, request.end, "CSD")
        reference_models = list(dict.fromkeys(str(model).strip() for model in request.reference_models if str(model).strip()))

        return request.model_copy(
            update={
                "models": models,
                "reference_models": reference_models,
                "start": start,
                "end": end,
            }
        )

    def _normalize_forecast(self, request: MasterForecastDraft | None) -> MasterForecastDraft | None:
        if request is None: return None
        models = list(dict.fromkeys(str(model).strip() for model in request.models if str(model).strip()))
        if not request.all_models and not models: raise NaturalLanguageParseError("Please specify at least one forecast model.")
        if request.order is not None and len(request.order) != 3: raise NaturalLanguageParseError("ARIMA order must contain exactly three integers.")
        if request.forecast_minutes is not None and request.horizon is not None: raise NaturalLanguageParseError("Specify either a forecast duration or horizon steps, not both.")
        start, end = self._normalize_period(request.start, request.end, "forecast")
        metrics = self._normalize_metrics(request.metrics, "forecast")
        evaluate = request.evaluate
        if evaluate is False: metrics = []
        elif metrics: evaluate = True
        return request.model_copy(update={"models": models, "start": start, "end": end, "evaluate": evaluate, "metrics": metrics})

    def _normalize_separation(self, request: MasterSeparationDraft | None) -> MasterSeparationDraft | None:
        if request is None:
            return None

        models = list(dict.fromkeys(str(model).strip() for model in request.models if str(model).strip()))

        if not request.all_models and not models:
            raise NaturalLanguageParseError("Please specify at least one separation model.")

        if request.resolution_minutes is not None and request.resolution_minutes <= 0:
            raise NaturalLanguageParseError("The separation resolution must be greater than zero minutes.")

        start, end = self._normalize_period(request.start, request.end, "separation")
        metrics = self._normalize_metrics(request.metrics, "separation")
        evaluate = request.evaluate

        if evaluate is False:
            metrics = []
        elif metrics:
            evaluate = True

        return request.model_copy(
            update={
                "models": models,
                "start": start,
                "end": end,
                "evaluate": evaluate,
                "metrics": metrics,
            }
        )

    @staticmethod
    def _normalize_stage_list(values, present_stages, append_missing=False):
        present = set(present_stages)
        normalized = []
        for value in values or []:
            stage = str(value).strip().lower()
            if stage in present and stage not in normalized:
                normalized.append(stage)
        if append_missing:
            for stage in ("clear_sky", "csd", "separation", "forecast"):
                if stage in present and stage not in normalized:
                    normalized.append(stage)
        return normalized

    @staticmethod
    def _move_before(order, first, second):
        order = list(order)
        if first not in order or second not in order or order.index(first) < order.index(second):
            return order
        order.remove(first)
        order.insert(order.index(second), first)
        return order

    @staticmethod
    def _normalize_metrics(metrics: list[str], label: str) -> list[str]:
        normalized = []
        for metric in metrics or []:
            raw = str(metric).strip()
            if not raw: continue
            key = raw.lower().replace(" ", "").replace("-", "").replace("_", "")
            value = METRIC_ALIASES.get(key)
            if value is None:
                raise NaturalLanguageParseError(f"Unsupported {label} metric: {raw}. Supported metrics: MSE, RMSE, MAE, MBE, R2.")
            if value not in normalized: normalized.append(value)
        return normalized

    @staticmethod
    def _normalize_period(
        start: str | None,
        end: str | None,
        label: str,
    ) -> tuple[str | None, str | None]:
        if not start and not end:
            return None, None

        start = start or end
        end = end or start

        try:
            start_date = date.fromisoformat(str(start))
            end_date = date.fromisoformat(str(end))
        except ValueError as exc:
            raise NaturalLanguageParseError(f"The {label} dates must use YYYY-MM-DD.") from exc

        if end_date < start_date:
            raise NaturalLanguageParseError(f"The {label} end date cannot be earlier than the start date.")

        return start_date.isoformat(), end_date.isoformat()

    @staticmethod
    def _evidence_in_text(evidence: str, text: str) -> bool:
        """Verify that dependency evidence was copied from the user request."""
        normalized_evidence = re.sub(r"\s+", "", evidence).casefold()
        normalized_text = re.sub(r"\s+", "", text).casefold()
        return bool(normalized_evidence and normalized_evidence in normalized_text)