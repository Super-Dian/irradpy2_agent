"""Data rules shared by meteorological application agents."""

TIME_COLUMNS = ["UTC", "UTC_time", "UTC_Time", "Timestamp", "datetime", "date", "time"]

# Auxiliary MERRA-2 pressure downloads are stored separately so they cannot
# replace the reference MERRA-2 time series that supplies GHI and history.
MERRA2_PRESSURE_SOURCE = "merra2_pressure"

SOURCE_COLUMNS = {
    "bsrn": {
        "datetime": ["UTC_time", "UTC"],
        "ghi": ["ghi"],
        "dni": ["dni"],
        "dhi": ["dhi"],
        "pressure": ["pressure"],
        "temp_air": ["temp_air"],
        "relative_humidity": ["rh", "relative_humidity"],
    },

    "midc": {
        "datetime": ["UTC_time", "UTC"],
        "ghi": ["ghi"],
        "dni": ["dni_chp1", "dni_nip", "dni"],
        "dhi": ["dhi"],
        "temp_air": ["temp_air"],
        "relative_humidity": ["relative_humidity", "rh"],
        "wind_speed": ["wind_speed"],
        "cloud_fraction": ["cloud_fraction"],
        "opaque_cloud_fraction": ["opaque_cloud_fraction"],
    },

    "solrad": {
        "datetime": ["UTC_Time", "UTC_time", "UTC"],
        "ghi": ["dw_psp", "ghi"],
        "dni": ["direct", "dni"],
        "dhi": ["diffuse", "dhi"],
        "uvb": ["uvb"],
    },

    "srml": {
        "datetime": ["UTC_time", "UTC"],
        "ghi": ["ghi"],
        "dni": ["dni"],
        "dhi": ["dhi", "dhi_1"],
        "temp_air": ["temp_air"],
    },

    "surfrad": {
        "datetime": ["UTC_time", "UTC"],
        "ghi": ["ghi"],
        "dni": ["dni"],
        "dhi": ["dhi"],
        "pressure": ["pressure"],
        "temp_air": ["temp_air"],
        "relative_humidity": ["rh", "relative_humidity"],
        "wind_speed": ["wind_speed"],
        "wind_dir": ["wind_dir"],
    },

    "merra2": {
        "datetime": ["UTC_time", "UTC", "time"],
        "ghi": ["ghi"],
        "ghi_clear": ["ghi_clear"],
        "pressure": ["pressure", "PS"],
        "temp_air": ["temp_air", "T2M"],
        "water_vapour": ["water_vapour"],
        "ozone": ["ozone"],
        "albedo": ["albedo"],
        "aod550": ["aod550"],
        "angstrom_exponent": ["angstrom_exponent"],
        "cloud_fraction": ["cloud_fraction"],
        "cloud_optical_thickness": ["cloud_optical_thickness"],
        "aod_scattering": ["aod_scattering"],
    },

    MERRA2_PRESSURE_SOURCE: {
        "datetime": ["UTC_time", "UTC", "time"],
        "pressure": ["pressure", "PS"],
    },

    "era5": {
        "datetime": ["UTC_time", "UTC", "time"],
        "ghi": ["ghi"],
        "pressure": ["pressure", "sp", "surface_pressure"],
        "temp_air": ["temp_air"],
        "cloud_fraction": ["cloud_fraction"],
        "precipitation": ["precipitation"],
        "longwave_down": ["longwave_down"],
    },

    "cams": {
        "datetime": ["UTC_time", "UTC", "time"],
        "ghi": ["ghi"],
        "dni": ["dni"],
        "dhi": ["dhi"],
        "ghi_clear": ["Clear sky GHI", "ghi_clear"],
        "dni_clear": ["Clear sky BNI", "dni_clear"],
        "dhi_clear": ["Clear sky DHI", "dhi_clear"],
        "toa": ["TOA", "toa"],
        "reliability": ["Reliability", "reliability"],
    },
}


SOURCE_UNITS = {
    "bsrn": {
        "ghi": "W/m2",
        "dni": "W/m2",
        "dhi": "W/m2",
        "pressure": "hPa",
    },

    "midc": {
        "ghi": "W/m2",
        "dni": "W/m2",
        "dhi": "W/m2",
    },

    "solrad": {
        "ghi": "W/m2",
        "dni": "W/m2",
        "dhi": "W/m2",
    },

    "srml": {
        "ghi": "W/m2",
        "dni": "W/m2",
        "dhi": "W/m2",
    },

    "surfrad": {
        "ghi": "W/m2",
        "dni": "W/m2",
        "dhi": "W/m2",
        "pressure": "hPa",
    },

    "merra2": {
        "ghi": "W/m2",
        "ghi_clear": "W/m2",
        "pressure": "hPa",
        "temp_air": "degC",
        "water_vapour": "kg/m2",
        "ozone": "DU",
    },

    MERRA2_PRESSURE_SOURCE: {
        "pressure": "hPa",
    },

    "era5": {
        "ghi": "W/m2",
        "pressure": "hPa",
        "temp_air": "degC",
        "precipitation": "mm",
    },

    "cams": {
        "ghi": "W/m2",
        "dni": "W/m2",
        "dhi": "W/m2",
        "ghi_clear": "W/m2",
        "dni_clear": "W/m2",
        "dhi_clear": "W/m2",
    },
}


SOURCE_MISSING_VALUES = {
    "solrad": [-999.9, -999.99],
    "srml": [-999.9, -999.99],
    "surfrad": [-999.9, -999.99],
}


SOURCE_VALID_RANGES = {
    "merra2": {
        "albedo": (0.0, 1.0),
        "cloud_fraction": (0.0, 1.0),
        "aod550": (0.0, None),
    },

    "era5": {
        "cloud_fraction": (0.0, 1.0),
    },

    "midc": {
        "cloud_fraction": (0.0, 1.0),
        "opaque_cloud_fraction": (0.0, 1.0),
    },
}


GROUND_SOURCES = ["bsrn", "midc", "surfrad", "srml", "solrad"]

GROUND_PRIORITY = GROUND_SOURCES + ["cams", "merra2", "era5"]

PRESSURE_PRIORITY = [
    "bsrn",
    "surfrad",
    "merra2",
    MERRA2_PRESSURE_SOURCE,
    "era5",
    "midc",
    "cams",
    "srml",
    "solrad",
]

ATMOSPHERE_PRIORITY = [
    "merra2",
    "era5",
    "cams",
    "bsrn",
    "surfrad",
    "midc",
    "srml",
    "solrad",
]

CLEAR_SKY_PRIORITY = ["cams", "merra2"]


PARAMETER_ALIASES = {
    "datetime": "datetime",

    "ghi": "ghi",
    "dni": "dni",
    "dif": "dhi",

    "ghics": "ghi_clear",
    "dnics": "dni_clear",
    "difcs": "dhi_clear",

    "press": "pressure",
    "pressure": "pressure",

    "wv": "water_vapour",
    "ozone": "ozone",
    "albedo": "albedo",

    "ang_alpha": "angstrom_exponent",
    "ang_beta": "ang_beta",

    "aod": "aod550",
    "aod500": "aod500",
    "aod550": "aod550",
    "aod700": "aod700",
    "broadbandaod": "broadbandaod",

    "sza": "sza",
    "zsa": "sza",
    "zen": "zen",
    "exth": "exth",
    "Dayth": "Dayth",
    "Year": "Year",
    "decli": "decli",

    "latitude": "latitude",
    "lat": "latitude",
    "lon": "longitude",
    "altitude": "altitude",

    "TL2_series": "TL2_series",
    "NO2": "NO2",
}


MODEL_DEFAULTS = {
    "NO2": 2e-4,
    "broadbandaod": 0.1,
}


IGNORED_VARIABLES = {
    "TL2_series",
}


CONTROL_PARAMETERS = {
    "plot_figure",
    "averaging_period",
    "horizon",
    "forecast_duration",
    "as_of",
    "order",
    "seq_len",
    "epochs",
    "batch_size",
    "lr",
    "hidden",
    "d_model",
    "nhead",
    "num_layers",
}


DERIVED_VARIABLES = {
    "sza": {
        "requires": ["datetime", "latitude", "longitude"],
        "function": "irradpy2.tool._cal_sza",
        "output": "sza",
    },

    "zen": {
        "requires": ["datetime", "latitude", "longitude"],
        "function": "irradpy2.tool.cal_zen",
        "output": "zen",
    },

    "Dayth": {
        "requires": ["datetime"],
        "function": "irradpy2.tool.cal_doy_year",
        "output": "doy",
    },

    "Year": {
        "requires": ["datetime"],
        "function": "irradpy2.tool.cal_doy_year",
        "output": "year",
    },

    "ang_beta": {
        "requires": ["aod550", "angstrom_exponent"],
        "function": "irradpy2.tool._convert_clearsky",
        "output": "ang_beta",
    },

    "aod700": {
        "requires": ["aod550", "angstrom_exponent"],
        "function": "irradpy2.tool._convert_clearsky",
        "output": "aod700",
    },

    "aod500": {
        "requires": ["aod550", "angstrom_exponent"],
        "function": "angstrom_aod",
        "output": "aod500",
    },

    "decli": {
        "requires": ["datetime", "latitude", "longitude"],
        "function": "irradpy2.separation.engerer2 solar geometry",
        "output": "decli",
    },

    "exth": {
        "requires": ["datetime", "zen"],
        "function": "irradpy2.tool.cal_exth",
        "output": "exth",
    },
}


MODEL_TARGET_UNITS = {
    "pressure": "hPa",
    "water_vapour": "cm",
    "ozone": "atm-cm",
    "sza": "rad",
    "zen": "degree",
    "aod500": "1",
    "aod550": "1",
    "aod700": "1",
    "angstrom_exponent": "1",
    "ang_beta": "1",
    "albedo": "1",
}


VARIABLE_SOURCE_HINTS = {
    "ghi": ["bsrn", "midc", "surfrad", "srml", "solrad", "cams", "merra2", "era5"],
    "dni": ["bsrn", "midc", "surfrad", "srml", "solrad", "cams"],
    "dhi": ["bsrn", "midc", "surfrad", "srml", "solrad", "cams"],

    "pressure": ["bsrn", "surfrad", "merra2", "era5"],
    "water_vapour": ["merra2"],
    "ozone": ["merra2"],
    "albedo": ["merra2"],
    "aod500": ["merra2"],
    "aod550": ["merra2"],
    "angstrom_exponent": ["merra2"],

    "ghi_clear": ["cams", "merra2", "clear_sky_result"],
    "dni_clear": ["cams", "clear_sky_result"],
    "dhi_clear": ["cams", "clear_sky_result"],

    "latitude": ["download_request", "stations.csv"],
    "longitude": ["download_request", "stations.csv"],
    "altitude": ["stations.csv"],
}


PREPARE_CLEARSKY_OUTPUTS = {
    "sza": "sza",
    "pressure": "press",
    "water_vapour": "wv",
    "ozone": "ozone_input",
    "albedo": "albedo",
    "angstrom_exponent": "ang_alpha",
    "ang_beta": "ang_beta",
    "aod700": "aod700",
}
