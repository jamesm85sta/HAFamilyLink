import logging.config

# The base package name matching your directory structure
PACKAGE_ROOT = "custom_components.familylink"

LOGGING_CONFIG = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "detailed",
            "level": "DEBUG",
        },
    },
    "loggers": {
        # Target specific files by appending them to your package root
        # f"{PACKAGE_ROOT}.sensor": {
        #     "level": "DEBUG",
        #     "handlers": ["console"],
        #     "propagate": False,
        # },
        # f"{PACKAGE_ROOT}.switch": {
        #     "level": "INFO",
        #     "handlers": ["console"],
        #     "propagate": False,
        # },
        # f"{PACKAGE_ROOT}.button": {
        #     "level": "WARNING",
        #     "handlers": ["console"],
        #     "propagate": False,
        # },
    },
    # Optional: Catch-all for any module you didn't explicitly define above
    "root": {
        "handlers": ["console"],
        "level": "DEBUG",
    },
}


def setup_logging():
    logging.config.dictConfig(LOGGING_CONFIG)
