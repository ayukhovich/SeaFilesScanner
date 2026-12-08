"""Run the standalone Jira REST service."""
from jira_common.config import rest_config
from jira_common.logging_setup import setup_logging
from jira_rest.app import create_app

if __name__ == "__main__":
    config = rest_config()
    setup_logging("jira-rest", config.log_dir)
    create_app().run(host=config.host, port=config.port)
