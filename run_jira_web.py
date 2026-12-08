"""Run the Jira web BFF and serve the built React SPA."""
from jira_common.config import web_config
from jira_common.logging_setup import setup_logging
from jira_web.app import create_app

if __name__ == "__main__":
    config = web_config()
    setup_logging("jira-web", config.log_dir)
    create_app().run(host=config.host, port=config.port)
