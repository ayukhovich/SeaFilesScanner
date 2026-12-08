"""Fetch one Jira issue and store it through jira_rest."""
from jira_common.config import scanner_config
from jira_common.logging_setup import setup_logging
from jira_scanner.scan import run_scan

if __name__ == "__main__":
    config = scanner_config()
    setup_logging("jira-scan", config.log_dir)
    print(run_scan(config))
