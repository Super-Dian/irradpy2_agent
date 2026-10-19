"""Custom exceptions for irradpy_agent."""


class IrradpyAgentError(Exception):
    """Base exception for predictable Agent errors."""


class UnsupportedSourceError(IrradpyAgentError):
    """Raised when a requested data source is not supported."""


class UnsupportedModeError(IrradpyAgentError):
    """Raised when a source does not support the requested download mode."""


class MissingParametersError(IrradpyAgentError):
    """Raised when required request parameters are missing."""

    def __init__(self, missing_parameters: list[str]) -> None:
        self.missing_parameters = missing_parameters
        super().__init__(f"Missing parameters: {', '.join(missing_parameters)}")


class MissingCredentialsError(IrradpyAgentError):
    """Raised when required credentials are not configured."""

    def __init__(self, source: str, missing_credentials: list[str]) -> None:
        self.source = source
        self.missing_credentials = missing_credentials
        super().__init__(f"Missing credentials for {source}: {', '.join(missing_credentials)}")


class ToolNotRegisteredError(IrradpyAgentError):
    """Raised when a requested tool is not registered."""


class DownloadVerificationError(IrradpyAgentError):
    """Raised when a download does not produce a usable output."""


class WorkspaceError(IrradpyAgentError):
    """Raised when workspace data cannot be read or written."""

class LLMConfigurationError(IrradpyAgentError):
    """Raised when language-model configuration is incomplete."""


class LLMRequestError(IrradpyAgentError):
    """Raised when a language-model request fails."""


class NaturalLanguageParseError(IrradpyAgentError):
    """Raised when natural language cannot be converted into a request."""