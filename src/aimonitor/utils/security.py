from aimonitor.configs.config import get_settings
import json

settings = get_settings()

def redact_sensitive_data(data: dict | str) -> dict:
    """
    Redacts sensitive data from a dictionary by replacing the values of specified keys with a placeholder.

    :param data: The original dictionary containing data.
    :return: A new dictionary with sensitive data redacted.
    """

    loaded_data: dict = {}
    if isinstance(data, str):
        try:
            parsed_data = json.loads(data)
        except json.JSONDecodeError:
            return {}
        if not isinstance(parsed_data, dict):
            return {}
        loaded_data = parsed_data
        
    redacted = data.copy() if isinstance(data, dict) else loaded_data.copy()
    return _redact_nested(redacted)


def _redact_nested(value: dict | list) -> dict | list:
    if isinstance(value, list):
        return [_redact_nested(item) if isinstance(item, (dict, list)) else item for item in value]

    redacted = value.copy()
    for key, item in redacted.items():
        if str(key).lower() in settings.security.sensitive_keys:
            redacted[key] = "********"
        elif isinstance(item, (dict, list)):
            redacted[key] = _redact_nested(item)
    return redacted