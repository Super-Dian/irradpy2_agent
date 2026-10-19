"""Specialized agents provided by irradpy2_agent."""

from .download_agent import DownloadAgent
from .data_agent import DataAgent
from .clear_sky_agent import ClearSkyAgent
from .csd_agent import CSDAgent
from .irradpy2_agent import Irradpy2Agent
from .forecast_agent import ForecastAgent
from .separation_agent import SeparationAgent
__all__ = [
    "DownloadAgent",
    "DataAgent",
    "ClearSkyAgent",
    "CSDAgent",
    "Irradpy2Agent",
    "ForecastAgent",
    "SeparationAgent",
]